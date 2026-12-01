import json
import os
from telethon import events
from telethon.errors import AboutTooLongError
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.photos import DeletePhotosRequest, UploadProfilePhotoRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import InputPhoto, InputUserSelf, User

BACKUP_DIR = "backups"
BACKUP_FILE = os.path.join(BACKUP_DIR, "profile_backup.json")


def _load_backup() -> dict | None:
    if not os.path.exists(BACKUP_FILE):
        return None
    with open(BACKUP_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_backup(data: dict):
    os.makedirs(BACKUP_DIR, exist_ok=True)
    with open(BACKUP_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


async def _set_profile(client, first_name: str, last_name: str, bio: str):
    try:
        await client(
            UpdateProfileRequest(
                first_name=first_name or " ",
                last_name=last_name or "",
                about=bio or "",
            )
        )
    except AboutTooLongError:
        # Non-Premium accounts have a 70-character bio limit
        await client(
            UpdateProfileRequest(
                first_name=first_name or " ",
                last_name=last_name or "",
                about=(bio or "")[:70],
            )
        )


def register(client):
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/clone$"))
    async def clone_user(event):
        if event.is_reply:
            replied = await event.get_reply_message()
            target = await replied.get_sender() if replied else None
        elif event.is_private:
            target = await event.get_chat()
        else:
            await event.edit("Reply to someone's message in a group, or use `/clone` inside a DM.")
            return

        if not isinstance(target, User):
            await event.edit("Can only clone user accounts.")
            return

        me = await client.get_me()
        if target.id == me.id:
            await event.delete()
            return

        await event.delete()

        # Save original profile once so chained /clone calls never overwrite your backup
        backup = _load_backup()
        if backup is None:
            my_full = await client(GetFullUserRequest(InputUserSelf()))
            backup = {
                "first_name": me.first_name or "",
                "last_name": me.last_name or "",
                "about": my_full.full_user.about or "",
                "added_photo_ids": [],
            }
            _save_backup(backup)

        target_full = await client(GetFullUserRequest(target))
        target_first = target.first_name or ""
        target_last = target.last_name or ""
        target_bio = target_full.full_user.about or ""

        await _set_profile(client, target_first, target_last, target_bio)

        pfp_bytes = await client.download_profile_photo(target, file=bytes)
        if pfp_bytes:
            uploaded = await client.upload_file(pfp_bytes, file_name="clone_pfp.jpg")
            res = await client(UploadProfilePhotoRequest(file=uploaded))
            if getattr(res, "photo", None):
                backup["added_photo_ids"].append(res.photo.id)
                _save_backup(backup)

        full_name = f"{target_first} {target_last}".strip()
        await client.send_message(
            "me",
            f"Cloned **{full_name}** (DP + name + bio). Send `/revert` anytime to restore your original profile.",
        )

    @client.on(events.NewMessage(outgoing=True, pattern=r"^/revert$"))
    async def revert_profile(event):
        backup = _load_backup()
        if not backup:
            await event.edit("No saved profile backup found.")
            return

        await _set_profile(
            client,
            backup.get("first_name", ""),
            backup.get("last_name", ""),
            backup.get("about", ""),
        )

        # Remove only the profile photo(s) uploaded during /clone
        added_ids = set(backup.get("added_photo_ids", []))
        if added_ids:
            photos = await client.get_profile_photos("me", limit=20)
            to_delete = [
                InputPhoto(
                    id=p.id,
                    access_hash=p.access_hash,
                    file_reference=p.file_reference,
                )
                for p in photos
                if p.id in added_ids
            ]
            if to_delete:
                await client(DeletePhotosRequest(id=to_delete))

        os.remove(BACKUP_FILE)
        await event.edit("Original profile restored.")