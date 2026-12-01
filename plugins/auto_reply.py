import time
from telethon import events
from telethon.tl.functions.account import UpdateStatusRequest
from telethon.tl.functions.users import GetUsersRequest
from telethon.tl.types import InputUserSelf, UserStatusOffline
import config
from utils import ai_client

_last_replied: dict[int, float] = {}
_sending_to: set[int] = set()
_bot_sent_ids: set[int] = set()

_offline_reply_enabled = config.AUTO_REPLY_ENABLED
_afk_active = False
_afk_reason = ""
_afk_since: float = 0.0


def _format_duration(seconds: float) -> str:
    mins = int(seconds // 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {mins}m"
    if mins > 0:
        return f"{mins}m"
    return "just now"


def register(client):
    # /afk [reason]  or  /afk off
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/afk(?:\s+([\s\S]+))?$"))
    async def set_afk(event):
        global _afk_active, _afk_reason, _afk_since
        arg = (event.pattern_match.group(1) or "").strip()

        if arg.lower() == "off":
            _afk_active = False
            _afk_reason = ""
            _last_replied.clear()
            await event.edit("AFK mode **OFF**.")
            return

        _afk_active = True
        _afk_reason = arg
        _afk_since = time.monotonic()
        _last_replied.clear()

        if _afk_reason:
            await event.edit(f"AFK mode **ON**.\n**Reason:** {_afk_reason}")
        else:
            await event.edit("AFK mode **ON** (using default message).")

    # /unafk shortcut
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/unafk$"))
    async def unset_afk(event):
        global _afk_active, _afk_reason
        _afk_active = False
        _afk_reason = ""
        _last_replied.clear()
        await event.edit("AFK mode **OFF**.")

    # /autoreply [on|off] for automatic offline replies
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/autoreply(?:\s+(on|off))?$"))
    async def toggle_auto_reply(event):
        global _offline_reply_enabled
        arg = event.pattern_match.group(1)
        if arg == "on":
            _offline_reply_enabled = True
        elif arg == "off":
            _offline_reply_enabled = False
        else:
            _offline_reply_enabled = not _offline_reply_enabled

        status = "ON" if _offline_reply_enabled else "OFF"
        await event.edit(f"Automatic offline reply is now **{status}**.")

    # Reset cooldown for a specific chat once you manually reply to them
    @client.on(events.NewMessage(outgoing=True, func=lambda e: e.is_private))
    async def reset_cooldown_on_manual_reply(event):
        if event.chat_id in _sending_to or event.id in _bot_sent_ids:
            _bot_sent_ids.discard(event.id)
            return
        if event.raw_text and event.raw_text.startswith(("/afk", "/unafk", "/autoreply")):
            return
        _last_replied.pop(event.chat_id, None)

    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def handle_incoming_dm(event):
        if ai_client.is_aichat_active(event.chat_id):
            return
        
        if not _afk_active and not _offline_reply_enabled:
            return

        sender = await event.get_sender()
        if not sender or getattr(sender, "bot", False):
            return

        sender_id = sender.id
        if sender_id in config.AUTO_REPLY_IGNORED_IDS:
            return

        now = time.monotonic()
        if now - _last_replied.get(sender_id, 0) < config.AUTO_REPLY_COOLDOWN_SECONDS:
            return

        me_list = await client(GetUsersRequest([InputUserSelf()]))
        if not me_list:
            return
        me = me_list[0]

        if sender_id == me.id:
            return

        is_offline = isinstance(me.status, UserStatusOffline)

        if _afk_active:
            elapsed = _format_duration(now - _afk_since)
            if _afk_reason:
                reply_text = (
                    f"My Master is currently AFK ({elapsed}).\n"
                    f"**Reason:** {_afk_reason}"
                )
            else:
                reply_text = f"{config.AUTO_REPLY_TEXT} (AFK: {elapsed})"
        elif is_offline:
            reply_text = config.AUTO_REPLY_TEXT
        else:
            return

        _last_replied[sender_id] = now
        _sending_to.add(sender_id)
        try:
            sent = await event.reply(reply_text)
            _bot_sent_ids.add(sent.id)
        finally:
            _sending_to.discard(sender_id)

        if is_offline:
            try:
                await client(UpdateStatusRequest(offline=True))
            except Exception:
                pass