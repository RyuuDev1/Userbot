import io
from telethon import events
from telethon.tl.types import MessageMediaPhoto, MessageMediaDocument


def register(client):
    @client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
    async def auto_save_timer_media(event):
        media = event.message.media
        ttl = getattr(media, "ttl_seconds", None)
        if not ttl:
            return

        data = await client.download_media(event.message, bytes)
        if not data:
            return

        sender = await event.get_sender()
        first = getattr(sender, "first_name", "") or ""
        last = getattr(sender, "last_name", "") or ""
        sender_name = f"{first} {last}".strip() or "Unknown"
        username = f" (@{sender.username})" if getattr(sender, "username", None) else ""

        buf = io.BytesIO(data)
        if isinstance(media, MessageMediaPhoto):
            buf.name = "timer_photo.jpg"
        elif isinstance(media, MessageMediaDocument):
            mime = getattr(media.document, "mime_type", "") or ""
            ext = "mp4" if "video" in mime else "jpg"
            buf.name = f"timer_media.{ext}"
        else:
            buf.name = "timer_media.jpg"

        ttl_label = "View Once" if ttl >= 2_000_000_000 else f"{ttl}s timer"
        caption = f"Saved {ttl_label} media from **{sender_name}**{username}"
        await client.send_file("me", buf, caption=caption, force_document=False)