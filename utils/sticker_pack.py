import asyncio
import io
from PIL import Image
from telethon.errors import StickersetInvalidError
from telethon.tl.functions.messages import GetStickerSetRequest
from telethon.tl.types import InputStickerSetShortName

_pack_lock = asyncio.Lock()


def prepare_static_png(raw_bytes: bytes) -> io.BytesIO:
    """Convert any static image/WebP into a 512px-edge PNG required by @Stickers."""
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    w, h = img.size
    scale = 512 / max(w, h)
    new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    img = img.resize(new_size, Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="PNG")
    out.name = "sticker.png"
    out.seek(0)
    return out


async def _find_target_pack(client, base_short_name: str, base_title: str) -> tuple[str, str, bool]:
    """Return (short_name, title, exists) for the first pack with room under 120 stickers."""
    index = 1
    while True:
        short_name = base_short_name if index == 1 else f"{base_short_name}_{index}"
        title = base_title if index == 1 else f"{base_title} {index}"
        try:
            res = await client(
                GetStickerSetRequest(
                    stickerset=InputStickerSetShortName(short_name),
                    hash=0,
                )
            )
            if len(res.documents) < 120:
                return short_name, title, True
            index += 1
        except StickersetInvalidError:
            return short_name, title, False


def _is_bot_error(text: str) -> bool:
    low = (text or "").lower()
    return any(k in low for k in ("sorry", "invalid", "must be", "too big", "can't", "failed"))


async def add_to_pack(
    client,
    base_short_name: str,
    base_title: str,
    file_buf: io.BytesIO,
    emoji: str = "✨",
) -> str:
    """Create the pack if missing, add the sticker, and return its t.me link."""
    async with _pack_lock:
        short_name, title, exists = await _find_target_pack(client, base_short_name, base_title)

        async with client.conversation("@Stickers", timeout=30) as conv:
            await conv.send_message("/cancel")
            try:
                await conv.get_response()
            except asyncio.TimeoutError:
                pass

            if not exists:
                await conv.send_message("/newpack")
                await conv.get_response()

                await conv.send_message(title)
                await conv.get_response()

                file_buf.seek(0)
                await conv.send_file(file_buf, force_document=True)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)

                await conv.send_message(emoji)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)

                await conv.send_message("/publish")
                await conv.get_response()

                await conv.send_message("/skip")
                await conv.get_response()

                await conv.send_message(short_name)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)
            else:
                await conv.send_message("/addsticker")
                await conv.get_response()

                await conv.send_message(short_name)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)

                file_buf.seek(0)
                await conv.send_file(file_buf, force_document=True)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)

                await conv.send_message(emoji)
                resp = await conv.get_response()
                if _is_bot_error(resp.text):
                    raise RuntimeError(resp.text)

                await conv.send_message("/done")
                await conv.get_response()

        try:
            await client.send_read_acknowledge("@Stickers")
        except Exception:
            pass

        return f"https://t.me/addstickers/{short_name}"