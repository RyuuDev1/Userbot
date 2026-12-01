import asyncio
from collections import deque
import openai
from openai import AsyncOpenAI
import config

_client: AsyncOpenAI | None = None

ChatKey = tuple[int, int]  # (chat_id, target_user_id)

# Shared state for DM and per-user Group chatbot mode
active_ai_chats: set[ChatKey] = set()
chat_personas: dict[ChatKey, str] = {}
chat_histories: dict[ChatKey, deque[dict[str, str]]] = {}

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
]


def _key(chat_id: int, user_id: int | None = None) -> ChatKey:
    return (chat_id, user_id if user_id is not None else chat_id)


def _get_client() -> AsyncOpenAI:
    global _client
    if not config.AI_API_KEY or config.AI_API_KEY == "your_api_key_here":
        raise RuntimeError("Set AI_API_KEY in config.py or Railway Variables first.")
    if _client is None:
        _client = AsyncOpenAI(
            api_key=config.AI_API_KEY,
            base_url=config.AI_BASE_URL,
            timeout=12.0,
            max_retries=0,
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
        extra_kwargs = {}
        if "googleapis.com" in config.AI_BASE_URL and model in (
            "gemini-3.5-flash-lite",
            "gemini-3.1-flash-lite",
        ):
            extra_kwargs["reasoning_effort"] = "minimal"

        for attempt in range(2):
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=messages,
                    **extra_kwargs,
                )
                return (resp.choices[0].message.content or "").strip()
            except (
                openai.InternalServerError,
                openai.RateLimitError,
                openai.APITimeoutError,
            ) as e:
                last_err = e
                await asyncio.sleep(1.0 * (attempt + 1))

    raise last_err or RuntimeError("AI service temporarily unavailable.")


def is_aichat_active(chat_id: int, user_id: int | None = None) -> bool:
    return _key(chat_id, user_id) in active_ai_chats


def enable_aichat(chat_id: int, user_id: int | None = None):
    active_ai_chats.add(_key(chat_id, user_id))


def disable_aichat(chat_id: int, user_id: int | None = None):
    active_ai_chats.discard(_key(chat_id, user_id))


def disable_chat_all(chat_id: int) -> int:
    targets = [k for k in active_ai_chats if k[0] == chat_id]
    for k in targets:
        active_ai_chats.discard(k)
    return len(targets)


def get_history(chat_id: int, user_id: int | None = None) -> deque[dict[str, str]]:
    k = _key(chat_id, user_id)
    if k not in chat_histories:
        chat_histories[k] = deque(maxlen=config.AI_MAX_HISTORY)
    return chat_histories[k]


def clear_history(chat_id: int, user_id: int | None = None):
    chat_histories.pop(_key(chat_id, user_id), None)


def clear_chat_all_histories(chat_id: int):
    for k in [k for k in chat_histories if k[0] == chat_id]:
        chat_histories.pop(k, None)


def set_persona(chat_id: int, persona: str, user_id: int | None = None):
    chat_personas[_key(chat_id, user_id)] = persona


def reset_persona(chat_id: int, user_id: int | None = None):
    chat_personas.pop(_key(chat_id, user_id), None)


def record_message(chat_id: int, role: str, content: str, user_id: int | None = None):
    if content:
        get_history(chat_id, user_id).append({"role": role, "content": content})


async def ask_once(prompt: str, context: str = "") -> str:
    user_content = f"Context message:\n{context}\n\nRequest:\n{prompt}" if context else prompt
    reply = await _complete_with_retry(
        [
            {"role": "system", "content": config.AI_ASK_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
    )
    return reply or "(Empty response)"


async def generate_reply(
    chat_id: int,
    incoming_text: str,
    user_id: int | None = None,
    sender_name: str = "",
    is_group: bool = False,
) -> str:
    k = _key(chat_id, user_id)
    persona = chat_personas.get(k, config.AI_CHATBOT_DEFAULT_PERSONA)
    if is_group:
        who = f" ({sender_name})" if sender_name else ""
        persona = (
            f"{persona}\n"
            f"Context: You are replying directly to this person{who} inside a Telegram group chat."
        )

    history = get_history(chat_id, user_id)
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


# Backwards-compatible alias
generate_dm_reply = generate_reply
