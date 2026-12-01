import asyncio
from collections import deque
import re
import time
import openai
from openai import AsyncOpenAI
import config

_gemini_client: AsyncOpenAI | None = None
_groq_client: AsyncOpenAI | None = None
_groq_paused_until: float = 0.0

ChatKey = tuple[int, int]  # (chat_id, target_user_id)

active_ai_chats: set[ChatKey] = set()
chat_personas: dict[ChatKey, str] = {}
chat_histories: dict[ChatKey, deque[dict[str, str]]] = {}

GEMINI_FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
]

# Groq tracks free-tier quotas per model, so secondary models can absorb overflow
GROQ_FALLBACK_MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
]

DEFAULT_PERSONA = (
    "You are texting casually on Telegram on behalf of the user. "
    "Be natural, chill, and direct like a real human."
)


def _key(chat_id: int, user_id: int | None = None) -> ChatKey:
    return (chat_id, user_id if user_id is not None else chat_id)


def _get_gemini_client() -> AsyncOpenAI:
    global _gemini_client
    if not config.AI_API_KEY or config.AI_API_KEY == "your_api_key_here":
        raise RuntimeError("Set AI_API_KEY (Gemini) in config.py or Railway Variables first.")
    if _gemini_client is None:
        _gemini_client = AsyncOpenAI(
            api_key=config.AI_API_KEY,
            base_url=config.AI_BASE_URL,
            timeout=12.0,
            max_retries=0,
        )
    return _gemini_client


def _get_groq_client() -> AsyncOpenAI | None:
    global _groq_client
    if not getattr(config, "GROQ_API_KEY", ""):
        return None
    if _groq_client is None:
        _groq_client = AsyncOpenAI(
            api_key=config.GROQ_API_KEY,
            base_url=getattr(config, "GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
            timeout=10.0,
            max_retries=0,
        )
    return _groq_client


def _is_groq_available() -> bool:
    if not getattr(config, "GROQ_API_KEY", ""):
        return False
    return time.monotonic() >= _groq_paused_until


def _parse_retry_seconds(err: Exception) -> float:
    default_cd = float(getattr(config, "GROQ_COOLDOWN_SECONDS", 300))

    # 1. Check HTTP retry-after header returned on 429 responses
    resp = getattr(err, "response", None)
    if resp is not None:
        header_val = resp.headers.get("retry-after")
        if header_val:
            try:
                return min(3600.0, max(30.0, float(header_val)))
            except ValueError:
                pass

    # 2. Check Groq's "Please try again in XmYs" message text
    msg = str(err)
    m = re.search(r"try again in\s+(?:(\d+)m)?(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
    if m:
        mins = float(m.group(1) or 0)
        secs = float(m.group(2) or 0)
        return min(3600.0, max(30.0, mins * 60.0 + secs))

    return default_cd


def _candidate_models(primary: str, fallbacks: list[str]) -> list[str]:
    models = [primary] if primary else []
    for m in fallbacks:
        if m and m not in models:
            models.append(m)
    return models


def _build_chat_system_prompt(persona: str, is_group: bool = False, sender_name: str = "") -> str:
    group_note = ""
    if is_group:
        who = f" ({sender_name})" if sender_name else ""
        group_note = f"\n- You are replying directly to this person{who} in a group chat."

    return (
        f"CHARACTER & PERSONA:\n{persona}\n\n"
        "STRICT TEXTING RULES:\n"
        "- Stay 100% in this exact persona and tone at all times. Never act like an AI assistant.\n"
        "- Text like a real human: 1 short sentence only (5 to 18 words max).\n"
        "- Never write paragraphs, explanations, or filler.\n"
        "- Reply in English unless the persona or user explicitly writes in another language."
        f"{group_note}"
    )


async def _complete_gemini(
    messages: list[dict[str, str]],
    max_tokens: int = 500,
    temperature: float = 0.85,
) -> str:
    client = _get_gemini_client()
    last_err: Exception | None = None
    is_google = "googleapis.com" in config.AI_BASE_URL
    models = _candidate_models(config.AI_MODEL, GEMINI_FALLBACK_MODELS if is_google else [])

    for model in models:
        extra_kwargs: dict = {
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if is_google and model in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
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

    raise last_err or RuntimeError("Gemini service temporarily unavailable.")


async def _complete_groq(
    messages: list[dict[str, str]],
    max_tokens: int = 75,
    temperature: float = 0.95,
) -> str:
    global _groq_paused_until
    client = _get_groq_client()
    if client is None:
        raise RuntimeError("GROQ_API_KEY not configured.")

    primary = getattr(config, "GROQ_MODEL", "openai/gpt-oss-120b")
    models = _candidate_models(primary, GROQ_FALLBACK_MODELS)
    last_err: Exception | None = None

    for model in models:
        try:
            resp = await client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            _groq_paused_until = 0.0
            return (resp.choices[0].message.content or "").strip()
        except (
            openai.RateLimitError,
            openai.InternalServerError,
            openai.APITimeoutError,
            openai.APIConnectionError,
        ) as e:
            last_err = e

    # All Groq models exhausted or unavailable -> pause Groq and fail over to Gemini
    cooldown = _parse_retry_seconds(last_err) if last_err else float(config.GROQ_COOLDOWN_SECONDS)
    _groq_paused_until = time.monotonic() + cooldown
    raise last_err or RuntimeError("Groq exhausted.")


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
    k = _key(chat_id, user_id)
    chat_personas[k] = persona
    chat_histories.pop(k, None)


def reset_persona(chat_id: int, user_id: int | None = None):
    k = _key(chat_id, user_id)
    chat_personas.pop(k, None)
    chat_histories.pop(k, None)


def record_message(chat_id: int, role: str, content: str, user_id: int | None = None):
    if content:
        get_history(chat_id, user_id).append({"role": role, "content": content})


async def ask_once(prompt: str, context: str = "") -> str:
    """Always uses Gemini for /ask."""
    user_content = f"Context message:\n{context}\n\nRequest:\n{prompt}" if context else prompt
    reply = await _complete_gemini(
        [
            {"role": "system", "content": config.AI_ASK_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        max_tokens=700,
        temperature=0.7,
    )
    return reply or "(Empty response)"


async def generate_reply(
    chat_id: int,
    incoming_text: str,
    user_id: int | None = None,
    sender_name: str = "",
    is_group: bool = False,
) -> str:
    """Uses Groq for /aichat; automatically falls back to Gemini while Groq is exhausted."""
    k = _key(chat_id, user_id)
    raw_persona = chat_personas.get(k, DEFAULT_PERSONA)
    system_prompt = _build_chat_system_prompt(raw_persona, is_group=is_group, sender_name=sender_name)

    history = get_history(chat_id, user_id)
    messages = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": incoming_text},
    ]

    reply = ""
    if _is_groq_available():
        try:
            reply = await _complete_groq(messages, max_tokens=75, temperature=0.95)
        except Exception:
            reply = ""

    if not reply:
        reply = await _complete_gemini(messages, max_tokens=75, temperature=0.95)

    if reply:
        history.append({"role": "user", "content": incoming_text})
        history.append({"role": "assistant", "content": reply})
    return reply


generate_dm_reply = generate_reply
