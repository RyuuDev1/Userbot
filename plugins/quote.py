from telethon import events
from utils.quote_renderer import create_quote_sticker


def register(client):
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/q(?:\s+([\s\S]+))?$"))
    async def make_quote_sticker(event):
        if not event.is_reply:
            return

        replied = await event.get_reply_message()
        if not replied:
            return

        custom_text = (event.pattern_match.group(1) or "").strip()
        quote_text = custom_text or (replied.raw_text or "").strip()
        if not quote_text:
            return

        sender = await replied.get_sender()
        if sender:
            first = getattr(sender, "first_name", "") or ""
            last = getattr(sender, "last_name", "") or ""
            name = f"{first} {last}".strip() or getattr(sender, "title", "Unknown")
            sender_id = sender.id
            pfp_bytes = await client.download_profile_photo(sender, file=bytes)
        else:
            name = "Unknown"
            sender_id = 0
            pfp_bytes = None

        sticker_buf = create_quote_sticker(name, quote_text, pfp_bytes, sender_id)
        await event.delete()
        await client.send_file(event.chat_id, sticker_buf)