import asyncio
import random
from telethon import events
from telethon.errors import FloodWaitError, MessageNotModifiedError
from telethon.tl.types import User

_running_chats: set[int] = set()


async def _resolve_target(client, event, arg: str):
    if event.is_reply:
        replied = await event.get_reply_message()
        if replied:
            sender = await replied.get_sender()
            if isinstance(sender, User):
                return sender

    if arg:
        query = int(arg) if arg.isdigit() else arg.lstrip("@")
        try:
            ent = await client.get_entity(query)
            if isinstance(ent, User):
                return ent
        except Exception:
            pass

    if event.is_private:
        chat = await event.get_chat()
        if isinstance(chat, User):
            return chat

    return None


def register(client):
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/hack(?:\s+(\S+))?$"))
    async def fake_hack(event):
        if event.chat_id in _running_chats:
            await event.delete()
            return

        arg = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, arg)
        if not target:
            await event.edit("Reply to someone's message with `/hack` (or run `/hack` inside a DM).")
            return

        me = await client.get_me()
        if target.id == me.id:
            await event.edit("Nice try, you can't hack yourself.")
            return

        raw_name = f"{target.first_name or ''} {target.last_name or ''}".strip() or "Target"
        safe_name = raw_name.replace("*", "").replace("_", "").replace("`", "")
        username = f"@{target.username}" if target.username else "hidden_handle"
        uid = target.id
        dc_id = getattr(getattr(target, "photo", None), "dc_id", random.randint(1, 5))
        fake_ip = f"103.{random.randint(20, 240)}.{random.randint(1, 254)}.{random.randint(2, 254)}"

        steps = [
            (
                "```bash\n"
                f"$ init-exploit --target {uid}\n"
                f"[*] Target   : {raw_name} ({username})\n"
                f"[*] Node     : TG-DC{dc_id} ({fake_ip})\n"
                "[*] Status   : Handshake established...\n"
                "```"
            ),
            (
                "```bash\n"
                "[+] Bypassing 2FA & MTProto encryption...\n"
                "[██░░░░░░░░] 21%  Cracking session token\n"
                f"[*] Intercepting packets from {username}...\n"
                "```"
            ),
            (
                "```bash\n"
                "[+] Session key extracted: 0x9F4A...E71C\n"
                "[█████░░░░░] 54%  Dumping private chats\n"
                "[!] Alert: Found 142 deleted voice notes...\n"
                "```"
            ),
            (
                "```bash\n"
                "[+] Accessing device gallery & search logs...\n"
                "[████████░░] 83%  Downloading cache\n"
                "[!] Found: 'how_to_act_cool_in_chats.pdf'\n"
                "[!] Found: 3,412 cringe selfies (4.8 GB)\n"
                "```"
            ),
            (
                "```bash\n"
                "[+] Uploading data to remote server...\n"
                "[██████████] 100% COMPLETE\n"
                "[*] Deploying final payload to screen...\n"
                "```"
            ),
            (
                f"**HACK COMPLETE — {safe_name}**\n"
                "```text\n"
                f"User ID   : {uid}\n"
                f"Handle    : {username}\n"
                f"IP Node   : {fake_ip} (DC-{dc_id})\n"
                "Password  : password123\n"
                "Status    : Compromised\n"
                "```\n"
                "Relax, it's just a prank — your account is 100% safe."
            ),
        ]

        _running_chats.add(event.chat_id)
        try:
            for idx, frame in enumerate(steps):
                try:
                    await event.edit(frame)
                except FloodWaitError as fw:
                    await asyncio.sleep(fw.seconds + 1)
                except MessageNotModifiedError:
                    pass

                if idx < len(steps) - 1:
                    await asyncio.sleep(1.5)
        finally:
            _running_chats.discard(event.chat_id)