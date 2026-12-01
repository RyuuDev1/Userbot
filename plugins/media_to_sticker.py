import asyncio
import io
import json
import os
import shutil
import tempfile
from PIL import Image
from telethon import events
from telethon.tl.types import (
    DocumentAttributeFilename,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    InputStickerSetEmpty,
)


def _image_to_webp_sticker(raw_bytes: bytes) -> io.BytesIO:
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    w, h = img.size
    scale = 512 / max(w, h)
    new_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    img = img.resize(new_size, Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="WEBP", quality=92)
    out.name = "sticker.webp"
    out.seek(0)
    return out


async def _run_cmd(*args: str) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return proc.returncode, stdout, stderr


async def _probe_webm(path: str) -> tuple[int, int, int]:
    if not shutil.which("ffprobe"):
        return 512, 512, 3

    rc, stdout, _ = await _run_cmd(
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-show_entries", "format=duration",
        "-of", "json",
        path,
    )
    if rc != 0:
        return 512, 512, 3

    try:
        info = json.loads(stdout.decode("utf-8", errors="ignore"))
        stream = (info.get("streams") or [{}])[0]
        w = int(stream.get("width", 512))
        h = int(stream.get("height", 512))
        dur = max(1, int(round(float(info.get("format", {}).get("duration", 3)))))
        return w, h, dur
    except Exception:
        return 512, 512, 3


async def _video_to_webm_sticker(in_path: str, out_path: str) -> tuple[int, int, int]:
    vf = "scale='if(gte(iw,ih),512,-2)':'if(gte(iw,ih),-2,512)',fps=30"

    # Try normal bitrate first; re-encode smaller if over Telegram's 256 KB sticker cap
    for bitrate in ("350k", "180k", "100k"):
        rc, _, stderr = await _run_cmd(
            "ffmpeg",
            "-y",
            "-i", in_path,
            "-t", "3",
            "-vf", vf,
            "-c:v", "libvpx-vp9",
            "-pix_fmt", "yuva420p",
            "-b:v", bitrate,
            "-an",
            out_path,
        )
        if rc != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="ignore")[-300:])
        if os.path.exists(out_path) and os.path.getsize(out_path) <= 256 * 1024:
            break

    return await _probe_webm(out_path)


def _is_video_or_gif(msg) -> bool:
    if msg.video or msg.gif:
        return True
    if msg.document:
        mime = getattr(msg.document, "mime_type", "") or ""
        return mime.startswith("video/") or mime == "image/gif"
    return False


def _is_static_image(msg) -> bool:
    if msg.photo:
        return True
    if msg.document:
        mime = getattr(msg.document, "mime_type", "") or ""
        return mime.startswith("image/") and mime != "image/gif"
    return False


def register(client):
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/mm$"))
    async def media_to_sticker(event):
        if not event.is_reply:
            return

        replied = await event.get_reply_message()
        if not replied:
            return

        # 1. Photo -> static .webp sticker
        if _is_static_image(replied):
            raw = await client.download_media(replied, bytes)
            if not raw:
                return
            sticker_buf = _image_to_webp_sticker(raw)
            await event.delete()
            await client.send_file(event.chat_id, sticker_buf, reply_to=replied.id)
            return

        # 2. Video or GIF -> 3s .webm video sticker
        if _is_video_or_gif(replied):
            if not shutil.which("ffmpeg"):
                await event.edit(
                    "FFmpeg is needed for video stickers. Install it in PowerShell with:\n"
                    "`winget install Gyan.FFmpeg`\nThen restart VS Code."
                )
                return

            await event.edit("Converting video to sticker...")
            with tempfile.TemporaryDirectory() as tmpdir:
                in_path = await client.download_media(replied, file=tmpdir)
                if not in_path:
                    await event.edit("Could not download video.")
                    return

                out_path = os.path.join(tmpdir, "sticker.webm")
                try:
                    w, h, dur = await _video_to_webm_sticker(in_path, out_path)
                except Exception as e:
                    await event.edit(f"FFmpeg error: `{e}`")
                    return

                await event.delete()
                await client.send_file(
                    event.chat_id,
                    out_path,
                    reply_to=replied.id,
                    mime_type="video/webm",
                    attributes=[
                        DocumentAttributeSticker(alt="✨", stickerset=InputStickerSetEmpty()),
                        DocumentAttributeVideo(duration=dur, w=w, h=h),
                        DocumentAttributeFilename("sticker.webm"),
                    ],
                )
            return

        await event.edit("Reply to a photo, video, or GIF with `/mm`.")