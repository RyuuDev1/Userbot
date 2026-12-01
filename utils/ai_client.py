import asyncio
from collections import deque
import openai
from openai import AsyncOpenAI
import config

_client: AsyncOpenAI | None = None

# Shared state for DM chatbot mode
active_ai_chats: set[int] = set()
chat_personas: dict[int, str] = {}
chat_histories: dict[int, deque[dict[str, str]]] = {}

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
]


def _get_client() -> AsyncOpenAI:
    global _client
    if not config.AI_API_KEY or config.AI_API_KEY == "your_api_key_here":
        raise RuntimeError("Set AI_API_KEY in config.py first.")
    if _client is None:
        _client = AsyncOpenAI(
            api_key=config.AI_API_KEY,
            base_url=config.AI_BASE_URL,
        )
    return _client


def _candidate_models() -> list[str]:
    models = [config.AI_MODEL]
    for m in FALLBACK_MODELS:
        if m not in models:
            models.append(m)
    return models


async def _complete_with_retry(messages: list[dict[str, str]]) -> str:
    client = _get_client()
    last_err: Exception | None = None

    for model in _candidate_models():
        for attempt in range(3):
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                )
                return (resp.choices[0].message.content or "").strip()
            except (openai.InternalServerError, openai.RateLimitError) as e:
                last_err = e
                await asyncio.sleep(1.5 * (attempt + 1))

    raise last_err or RuntimeError("AI service temporarily unavailable.")


def is_aichat_active(chat_id: int) -> bool:
    return chat_id in active_ai_chats


def get_history(chat_id: int) -> deque[dict[str, str]]:
    if chat_id not in chat_histories:
        chat_histories[chat_id] = deque(maxlen=config.AI_MAX_HISTORY)
    return chat_histories[chat_id]


def clear_history(chat_id: int):
    chat_histories.pop(chat_id, None)


def record_message(chat_id: int, role: str, content: str):
    if content:
        get_history(chat_id).append({"role": role, "content": content})


async def ask_once(prompt: str, context: str = "") -> str:
    user_content = f"Context message:\n{context}\n\nRequest:\n{prompt}" if context else prompt
    reply = await _complete_with_retry(
        [
            {"role": "system", "content": config.AI_ASK_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
    )
    return reply or "(Empty response)"


async def generate_dm_reply(chat_id: int, incoming_text: str) -> str:
    persona = chat_personas.get(chat_id, config.AI_CHATBOT_DEFAULT_PERSONA)
    history = get_history(chat_id)

    messages = [
        {"role": "system", "content": persona},
        *history,
        {"role": "user", "content": incoming_text},
    ]
    reply = await _complete_with_retry(messages)
    if reply:
        history.append({"role": "user", "content": incoming_text})
        history.append({"role": "assistant", "content": reply})
    return reply