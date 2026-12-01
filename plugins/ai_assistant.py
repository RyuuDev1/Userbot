import asyncio
from telethon import events
from telethon.tl.types import User
import config
from utils import ai_client

_chat_locks: dict[tuple[int, int], asyncio.Lock] = {}
_bot_sent_ids: set[int] = set()


def _get_lock(chat_id: int, user_id: int) -> asyncio.Lock:
    key = (chat_id, user_id)
    if key not in _chat_locks:
        _chat_locks[key] = asyncio.Lock()
    return _chat_locks[key]


def _chunk_text(text: str, limit: int = 4000) -> list[str]:
    return [text[i : i + limit] for i in range(0, len(text), limit)]


def _user_label(user: User) -> str:
    return f"{user.first_name or ''} {user.last_name or ''}".strip() or str(user.id)


async def _notify(client, event, text: str):
    """Edit in Saved Messages; delete silently in DMs/groups and log to Saved Messages."""
    me = await client.get_me()
    if event.chat_id == me.id:
        await event.edit(text)
    else:
        await event.delete()
        await client.send_message("me", text)


async def _resolve_target(client, event, token: str | None, me_id: int) -> User | None:
    if event.is_private:
        if event.chat_id == me_id:
            return None
        chat = await event.get_chat()
        return chat if isinstance(chat, User) else None

    if event.is_reply:
        replied = await event.get_reply_message()
        if replied:
            sender = await replied.get_sender()
            if isinstance(sender, User) and not getattr(sender, "bot", False) and sender.id != me_id:
                return sender

    if token:
        query = int(token) if token.isdigit() else token.lstrip("@")
        try:
            ent = await client.get_entity(query)
            if isinstance(ent, User) and not getattr(ent, "bot", False) and ent.id != me_id:
                return ent
        except Exception:
            pass

    return None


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
    # 2. /aichat — DM & Group (tag/reply to user) chatbot toggle
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aichat(?:\s+([\s\S]+))?$"))
    async def toggle_ai_chat(event):
        raw_arg = (event.pattern_match.group(1) or "").strip()
        low = raw_arg.lower()
        me = await client.get_me()

        if low == "list":
            if not ai_client.active_ai_chats:
                await _notify(client, event, "No DMs or group users currently have AI chatbot enabled.")
                return
            lines = ["**Active AI Chatbot Targets:**"]
            for cid, uid in sorted(ai_client.active_ai_chats):
                try:
                    u_ent = await client.get_entity(uid)
                    u_name = getattr(u_ent, "first_name", str(uid))
                except Exception:
                    u_name = str(uid)

                if cid == uid:
                    lines.append(f"- **{u_name}** (`{uid}`) — DM")
                else:
                    try:
                        c_ent = await client.get_entity(cid)
                        c_name = getattr(c_ent, "title", str(cid))
                    except Exception:
                        c_name = str(cid)
                    lines.append(f"- **{u_name}** (`{uid}`) in **{c_name}**")
            await _notify(client, event, "\n".join(lines))
            return

        if low == "off all":
            ai_client.active_ai_chats.clear()
            await _notify(client, event, "AI chatbot turned **OFF** for all DMs and groups.")
            return

        if event.chat_id == me.id:
            await _notify(
                client,
                event,
                "Run `/aichat on` inside a DM, or reply to someone in a group with `/aichat on`.\n"
                "Use `/aichat list` or `/aichat off all` here.",
            )
            return

        # Parse optional action ("on"/"off") and optional target ("@username"/"user_id")
        tokens = raw_arg.split()
        action: str | None = None
        target_token: str | None = None
        for tok in tokens:
            t_low = tok.lower()
            if t_low in ("on", "off") and action is None:
                action = t_low
            elif target_token is None:
                target_token = tok

        # Convenience: "/aichat off" in a group without tagging turns off all active AI targets in that group
        if event.is_group and action == "off" and not event.is_reply and not target_token:
            removed = ai_client.disable_chat_all(event.chat_id)
            chat = await event.get_chat()
            chat_title = getattr(chat, "title", str(event.chat_id))
            if removed:
                await _notify(client, event, f"Turned **OFF** AI chatbot for {removed} user(s) in **{chat_title}**.")
            else:
                await _notify(client, event, f"No active AI chatbot targets in **{chat_title}**.")
            return

        target = await _resolve_target(client, event, target_token, me.id)
        if not target:
            await _notify(
                client,
                event,
                "In a group, reply to someone's message with `/aichat on` (or pass `@username` / ID).",
            )
            return

        chat_id = event.chat_id
        target_name = _user_label(target)

        if action == "on":
            ai_client.enable_aichat(chat_id, target.id)
            enabled = True
        elif action == "off":
            ai_client.disable_aichat(chat_id, target.id)
            enabled = False
        else:
            if ai_client.is_aichat_active(chat_id, target.id):
                ai_client.disable_aichat(chat_id, target.id)
                enabled = False
            else:
                ai_client.enable_aichat(chat_id, target.id)
                enabled = True

        state = "ON" if enabled else "OFF"
        if event.is_group:
            chat = await event.get_chat()
            chat_title = getattr(chat, "title", str(chat_id))
            await _notify(
                client,
                event,
                f"AI chatbot for **{target_name}** in **{chat_title}** is now **{state}**.",
            )
        else:
            await _notify(client, event, f"AI chatbot for **{target_name}** is now **{state}**.")

    # ============================================================
    # 3. /aipersona <instructions> — custom style for DM or tagged group user
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aipersona(?:\s+([\s\S]+))?$"))
    async def set_persona(event):
        me = await client.get_me()
        if event.chat_id == me.id:
            await _notify(client, event, "Run `/aipersona <instructions>` inside a DM, or reply to a user in a group.")
            return

        persona = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, None, me.id)
        if not target:
            await _notify(client, event, "In a group, reply to the target user's message with `/aipersona <instructions>`.")
            return

        target_name = _user_label(target)
        where = ""
        if event.is_group:
            chat = await event.get_chat()
            where = f" in **{getattr(chat, 'title', str(event.chat_id))}**"

        if not persona or persona.lower() == "reset":
            ai_client.reset_persona(event.chat_id, target.id)
            await _notify(client, event, f"Persona for **{target_name}**{where} reset to default.")
            return

        ai_client.set_persona(event.chat_id, persona, target.id)
        await _notify(client, event, f"Updated AI persona for **{target_name}**{where}:\n`{persona}`")

    # ============================================================
    # 4. /aiclear — wipe conversation memory for DM or tagged group user
    # ============================================================
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/aiclear$"))
    async def clear_chat_memory(event):
        me = await client.get_me()
        if event.is_group:
            target = await _resolve_target(client, event, None, me.id)
            if target:
                ai_client.clear_history(event.chat_id, target.id)
                await _notify(client, event, f"Cleared AI memory for **{_user_label(target)}** in this group.")
            else:
                ai_client.clear_chat_all_histories(event.chat_id)
                await _notify(client, event, "Cleared all AI memory for this group.")
            return

        ai_client.clear_history(event.chat_id)
        await _notify(client, event, "Cleared AI memory for this chat.")

    # ============================================================
    # 5. Keep memory synced when YOU reply manually
    # ============================================================
    @client.on(events.NewMessage(outgoing=True))
    async def sync_manual_messages(event):
        if event.id in _bot_sent_ids:
            _bot_sent_ids.discard(event.id)
            return

        text = (event.raw_text or "").strip()
        if not text or text.startswith("/"):
            return

        if event.is_private:
            if ai_client.is_aichat_active(event.chat_id):
                ai_client.record_message(event.chat_id, "assistant", text)
        elif event.is_group and event.is_reply:
            replied = await event.get_reply_message()
            if replied:
                sender = await replied.get_sender()
                if isinstance(sender, User) and ai_client.is_aichat_active(event.chat_id, sender.id):
                    ai_client.record_message(event.chat_id, "assistant", text, user_id=sender.id)

    # ============================================================
    # 6. Auto-reply in AI-enabled DMs & for tagged users in Groups
    # ============================================================
    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private or e.is_group))
    async def handle_ai_chatbot(event):
        sender = await event.get_sender()
        if not isinstance(sender, User) or getattr(sender, "bot", False):
            return
        if sender.id in config.AUTO_REPLY_IGNORED_IDS:
            return

        me = await client.get_me()
        if sender.id == me.id:
            return

        chat_id = event.chat_id
        if not ai_client.is_aichat_active(chat_id, sender.id):
            return

        text = (event.raw_text or "").strip()
        if not text:
            return

        lock = _get_lock(chat_id, sender.id)
        async with lock:
            try:
                async with client.action(chat_id, "typing"):
                    reply = await ai_client.generate_reply(
                        chat_id,
                        text,
                        user_id=sender.id,
                        sender_name=_user_label(sender),
                        is_group=event.is_group,
                    )
            except Exception as e:
                await client.send_message("me", f"AI chatbot error in chat `{chat_id}`: `{e}`")
                return

            if not reply:
                return

            reply_to_id = event.id if event.is_group else None
            for chunk in _chunk_text(reply):
                sent = await client.send_message(chat_id, chunk, reply_to=reply_to_id)
                _bot_sent_ids.add(sent.id)
