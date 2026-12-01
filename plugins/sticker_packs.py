import io
from telethon import events
from telethon.tl.types import DocumentAttributeSticker
import config
from utils.sticker_pack import add_to_pack, prepare_static_png


def _extract_sticker_emoji(sticker, fallback: str) -> str:
    for attr in getattr(sticker, "attributes", []) or []:
        if isinstance(attr, DocumentAttributeSticker) and attr.alt:
            return attr.alt
    return fallback


async def _build_upload_buffer(client, replied) -> io.BytesIO | None:
    raw = await client.download_media(replied, bytes)
    if not raw:
        return None

    if replied.sticker:
        mime = getattr(replied.sticker, "mime_type", "") or ""
        if mime == "image/webp":
            return prepare_static_png(raw)
        buf = io.BytesIO(raw)
        if "tgsticker" in mime:
            buf.name = "sticker.tgs"
        elif "webm" in mime:
            buf.name = "sticker.webm"
        else:
            return prepare_static_png(raw)
        buf.seek(0)
        return buf

    if replied.photo:
        return prepare_static_png(raw)

    return None


def register(client):
    # /qs [optional emoji] -> save replied quote sticker into the "quotes" pack
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/qs(?:\s+(\S+))?$"))
    async def save_quote_to_pack(event):
        if not event.is_reply:
            return

        replied = await event.get_reply_message()
        if not replied or (not replied.sticker and not replied.photo):
            await event.edit("Reply to a quote sticker with `/qs`.")
            return

        await event.edit("Saving to `quotes` pack...")
        buf = await _build_upload_buffer(client, replied)
        if not buf:
            await event.edit("Could not download that sticker.")
            return

        emoji = (event.pattern_match.group(1) or "").strip() or "💬"
        me = await client.get_me()
        short_name = f"quotes_{me.id}"

        try:
            pack_url = await add_to_pack(
                client,
                base_short_name=short_name,
                base_title=config.QUOTES_PACK_TITLE,
                file_buf=buf,
                emoji=emoji,
            )
            await event.edit(f"Saved to [{config.QUOTES_PACK_TITLE}]({pack_url}).", link_preview=False)
        except Exception as e:
            await event.edit(f"Failed to save quote: `{e}`")

    # /ss [optional emoji] -> save replied sticker into the "stickers_" pack
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/ss(?:\s+(\S+))?$"))
    async def save_sticker_to_pack(event):
        if not event.is_reply:
            return

        replied = await event.get_reply_message()
        if not replied or not replied.sticker:
            await event.edit("Reply to a sticker with `/ss`.")
            return

        await event.edit("Saving to `stickers_` pack...")
        buf = await _build_upload_buffer(client, replied)
        if not buf:
            await event.edit("Could not download that sticker.")
            return

        custom_emoji = (event.pattern_match.group(1) or "").strip()
        emoji = custom_emoji or _extract_sticker_emoji(replied.sticker, "✨")
        me = await client.get_me()
        short_name = f"stickers_{me.id}"

        try:
            pack_url = await add_to_pack(
                client,
                base_short_name=short_name,
                base_title=config.STICKERS_PACK_TITLE,
                file_buf=buf,
                emoji=emoji,
            )
            await event.edit(f"Saved to [{config.STICKERS_PACK_TITLE}]({pack_url}).", link_preview=False)
        except Exception as e:
            await event.edit(f"Failed to save sticker: `{e}`")