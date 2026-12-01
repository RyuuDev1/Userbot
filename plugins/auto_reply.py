import json
import os
import time
from telethon import events
import config

try:
    from utils import ai_client
except ImportError:
    ai_client = None

STATE_FILE = os.path.join(config.DATA_DIR, "afk_state.json")
_last_replied: dict[int, float] = {}


def _load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {
                    "enabled": bool(data.get("enabled", False)),
                    "message": data.get("message") or "",
                }
        except Exception:
            pass
    return {
        "enabled": bool(getattr(config, "AUTO_REPLY_ENABLED", False)),
        "message": "",
    }


def _save_state(enabled: bool, message: str = ""):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {"enabled": enabled, "message": message},
            f,
            ensure_ascii=False,
            indent=2,
        )


def _is_afk_enabled() -> tuple[bool, str]:
    state = _load_state()
    msg = (state.get("message") or "").strip() or config.AUTO_REPLY_TEXT
    return state["enabled"], msg


async def _notify(client, event, text: str):
    me = await client.get_me()
    if event.chat_id == me.id:
        await event.edit(text)
    else:
        await event.delete()
        await client.send_message("me", text)


def register(client):
    # /afk [on | off | status | custom reason] (also accepts /autoreply)
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/(?:afk|autoreply)(?:\s+([\s\S]+))?$"))
    async def control_afk(event):
        raw_arg = (event.pattern_match.group(1) or "").strip()
        low = raw_arg.lower()

        if low == "status":
            enabled, msg = _is_afk_enabled()
            status = "ON" if enabled else "OFF"
            await _notify(client, event, f"AFK auto-reply is currently **{status}**.\nMessage: `{msg}`")
            return

        if low == "off":
            _save_state(False, "")
            _last_replied.clear()
            await _notify(client, event, "AFK auto-reply is now **OFF**.")
            return

        if low == "on" or low.startswith("on "):
            custom_msg = raw_arg[2:].strip()
            _save_state(True, custom_msg)
            _last_replied.clear()
            active_msg = custom_msg or config.AUTO_REPLY_TEXT
            await _notify(client, event, f"AFK auto-reply is now **ON**.\nReply: `{active_msg}`")
            return

        # No argument -> toggle current ON/OFF state
        if not raw_arg:
            currently_on, _ = _is_afk_enabled()
            if currently_on:
                _save_state(False, "")
                _last_replied.clear()
                await _notify(client, event, "AFK auto-reply is now **OFF**.")
            else:
                _save_state(True, "")
                _last_replied.clear()
                await _notify(client, event, f"AFK auto-reply is now **ON**.\nReply: `{config.AUTO_REPLY_TEXT}`")
            return

        # Any other text -> turn ON with that text as the away message
        _save_state(True, raw_arg)
        _last_replied.clear()
        await _notify(client, event, f"AFK auto-reply is now **ON**.\nReply: `{raw_arg}`")

    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def handle_incoming_dm(event):
        enabled, reply_text = _is_afk_enabled()
        if not enabled:
            return

        if ai_client and ai_client.is_aichat_active(event.chat_id):
            return

        sender = await event.get_sender()
        if not sender or getattr(sender, "bot", False):
            return
        if sender.id in config.AUTO_REPLY_IGNORED_IDS:
            return

        me = await client.get_me()
        if sender.id == me.id:
            return

        now = time.time()
        last_time = _last_replied.get(event.chat_id, 0)
        if now - last_time < config.AUTO_REPLY_COOLDOWN_SECONDS:
            return

        _last_replied[event.chat_id] = now
        await event.reply(reply_text)
