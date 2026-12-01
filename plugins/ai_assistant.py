import asyncio
from telethon import events
import config
from utils import ai_client

_chat_locks: dict[int, asyncio.Lock] = {}
_bot_sent_ids: set[int] = set()


def _get_lock(chat_id: int) -> asyncio.Lock:
    if chat_id not in _chat_locks:
        _chat_locks[chat_id] = asyncio.Lock()
    return _chat_locks[chat_id]


def _chunk_text(text: str, limit: int = 4000) -> list[str]:
    return [text[i : i + limit] for i in range(0, len(text), limit)]


async def _notify(client, event, text: str):
    """Edit in Saved Messages; delete silently in other chats and log to Saved Messages."""
    me = await client.get_me()
    if event.chat_id == me.id:
        await event.edit(text)
    else:
        await event.delete()
        await client.send_message("me", text)


def register(client):
    # ============================================================
    # 1. /ask <prompt> (works anywhere; supports replying to a message)
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/ask(?:\s+([\s\S]+))?$"))
    async def ask_ai(event):
        prompt = (event.pattern_match.group(1) or "").strip()
        context = ""

        if event.is_reply:
            replied = await event.get_reply_message()
            if replied and replied.raw_text:
                context = replied.raw_text.strip()

        if not prompt and not context:
            await event.edit("Usage: `/ask your question` (or reply to a message with `/ask`).")
            return

        if not prompt and context:
            prompt = "Respond to or explain this message."

        await event.edit("Thinking...")
        try:
            answer = await ai_client.ask_once(prompt, context=context)
        except Exception as e:
            await event.edit(f"AI error: `{e}`")
            return

        chunks = _chunk_text(answer)
        await event.edit(chunks[0])
        for extra in chunks[1:]:
            await client.send_message(event.chat_id, extra)

    # ============================================================
    # 2. /aichat [on|off|list|off all] — per-DM chatbot toggle
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aichat(?:\s+(on|off|list|off all))?$"))
    async def toggle_ai_chat(event):
        arg = (event.pattern_match.group(1) or "").strip().lower()
        me = await client.get_me()

        if arg == "list":
            if not ai_client.active_ai_chats:
                await _notify(client, event, "No DMs currently have AI chatbot enabled.")
                return
            lines = ["**Active AI Chatbot DMs:**"]
            for cid in list(ai_client.active_ai_chats):
                try:
                    ent = await client.get_entity(cid)
                    name = getattr(ent, "first_name", str(cid))
                except Exception:
                    name = str(cid)
                lines.append(f"- {name} (`{cid}`)")
            await _notify(client, event, "\n".join(lines))
            return

        if arg == "off all":
            ai_client.active_ai_chats.clear()
            await _notify(client, event, "AI chatbot turned **OFF** for all DMs.")
            return

        if not event.is_private or event.chat_id == me.id:
            await _notify(
                client,
                event,
                "Run `/aichat on` or `/aichat off` inside a friend's DM. Use `/aichat list` or `/aichat off all` here.",
            )
            return

        chat_id = event.chat_id
        chat = await event.get_chat()
        chat_name = getattr(chat, "first_name", str(chat_id))

        if arg == "on":
            ai_client.active_ai_chats.add(chat_id)
            enabled = True
        elif arg == "off":
            ai_client.active_ai_chats.discard(chat_id)
            enabled = False
        else:
            if chat_id in ai_client.active_ai_chats:
                ai_client.active_ai_chats.discard(chat_id)
                enabled = False
            else:
                ai_client.active_ai_chats.add(chat_id)
                enabled = True

        state = "ON" if enabled else "OFF"
        await _notify(client, event, f"AI chatbot for **{chat_name}** is now **{state}**.")

    # ============================================================
    # 3. /aipersona <instructions> — custom style for the current DM
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aipersona(?:\s+([\s\S]+))?$"))
    async def set_persona(event):
        me = await client.get_me()
        if not event.is_private or event.chat_id == me.id:
            await _notify(client, event, "Run `/aipersona <instructions>` inside a specific DM.")
            return

        persona = (event.pattern_match.group(1) or "").strip()
        chat = await event.get_chat()
        chat_name = getattr(chat, "first_name", str(event.chat_id))

        if not persona or persona.lower() == "reset":
            ai_client.chat_personas.pop(event.chat_id, None)
            await _notify(client, event, f"Persona for **{chat_name}** reset to default.")
            return

        ai_client.chat_personas[event.chat_id] = persona
        await _notify(client, event, f"Updated AI persona for **{chat_name}**:\n`{persona}`")

    # ============================================================
    # 4. /aiclear — wipe conversation memory for the current DM
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aiclear$"))
    async def clear_chat_memory(event):
        ai_client.clear_history(event.chat_id)
        await _notify(client, event, "Cleared AI memory for this chat.")

    # ============================================================
    # 5. Keep memory synced when YOU reply manually in an AI-enabled DM
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, func=lambda e: e.is_private))
    async def sync_manual_messages(event):
        if event.id in _bot_sent_ids:
            _bot_sent_ids.discard(event.id)
            return
        if not ai_client.is_aichat_active(event.chat_id):
            return
        text = (event.raw_text or "").strip()
        if text and not text.startswith("/"):
            ai_client.record_message(event.chat_id, "assistant", text)

    # ============================================================
    # 6. Auto-reply in AI-enabled DMs
    # ============================================================
    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def handle_dm_chatbot(event):
        chat_id = event.chat_id
        if not ai_client.is_aichat_active(chat_id):
            return

        sender = await event.get_sender()
        if not sender or getattr(sender, "bot", False):
            return
        if sender.id in config.AUTO_REPLY_IGNORED_IDS:
            return

        me = await client.get_me()
        if sender.id == me.id:
            return

        text = (event.raw_text or "").strip()
        if not text:
            return

        lock = _get_lock(chat_id)
        async with lock:
            try:
                async with client.action(chat_id, "typing"):
                    reply = await ai_client.generate_dm_reply(chat_id, text)
            except Exception as e:
                await client.send_message("me", f"AI chatbot error in chat `{chat_id}`: `{e}`")
                return

            if not reply:
                return

            for chunk in _chunk_text(reply):
                sent = await client.send_message(chat_id, chunk)
                _bot_sent_ids.add(sent.id)