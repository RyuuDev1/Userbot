import io
from PIL import Image
from telethon import events
from telethon.errors import ChatForwardsRestrictedError


def register(client):
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/(?:s|save)$"))
    async def save_media(event):
        if not event.is_reply:
            return

        replied = await event.get_reply_message()
        if not replied or (not replied.photo and not replied.sticker):
            return

        await event.delete()

        # 1. Regular photo -> save as photo
        if replied.photo:
            raw = await client.download_media(replied, bytes)
            if not raw:
                return
            buf = io.BytesIO(raw)
            buf.name = "saved_photo.jpg"
            await client.send_file("me", buf, force_document=False)
            return

        # 2. Sticker handling
        sticker = replied.sticker
        mime = getattr(sticker, "mime_type", "") or ""

        # Static WebP sticker -> convert to JPEG photo
        if mime == "image/webp":
            raw = await client.download_media(replied, bytes)
            if not raw:
                return
            sticker_img = Image.open(io.BytesIO(raw)).convert("RGBA")
            bg = Image.new("RGB", sticker_img.size, (24, 24, 28))
            bg.paste(sticker_img, mask=sticker_img.split()[3])
            buf = io.BytesIO()
            bg.save(buf, format="JPEG", quality=95)
            buf.name = "sticker_photo.jpg"
            buf.seek(0)
            await client.send_file("me", buf, force_document=False)
            return

        # Animated (.tgs) or video (.webm) sticker -> preserve as animated sticker in Saved Messages
        try:
            await client.send_file("me", sticker)
        except ChatForwardsRestrictedError:
            raw = await client.download_media(replied, bytes)
            if not raw:
                return
            buf = io.BytesIO(raw)
            ext = "tgs" if "tgsticker" in mime else "webm"
            buf.name = f"saved_sticker.{ext}"
            await client.send_file("me", buf, attributes=sticker.attributes)