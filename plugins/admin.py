import asyncio
from datetime import timedelta
import re
from telethon import events
from telethon.errors import ChatAdminRequiredError, FloodWaitError, UserAdminInvalidError
from telethon.tl.types import ChannelParticipantAdmin, ChannelParticipantCreator, User

_DURATION_RE = re.compile(r"^(\d+)([smhd])$", re.IGNORECASE)


def _parse_duration(token: str) -> tuple[timedelta | None, str]:
    match = _DURATION_RE.match(token.strip())
    if not match:
        return None, "forever"

    amount = int(match.group(1))
    unit = match.group(2).lower()
    if amount <= 0:
        return None, "forever"

    if unit == "s":
        delta = timedelta(seconds=max(35, amount))
    elif unit == "m":
        delta = timedelta(minutes=amount)
    elif unit == "h":
        delta = timedelta(hours=amount)
    else:
        delta = timedelta(days=amount)

    return delta, f"{amount}{unit}"


async def _check_ban_rights(client, event) -> bool:
    if not event.is_group:
        await event.edit("This command only works inside groups.")
        return False

    try:
        perms = await client.get_permissions(event.chat_id, "me")
    except Exception:
        await event.edit("Could not verify your admin permissions in this group.")
        return False

    if not perms.is_admin or not perms.ban_users:
        await event.edit("You need admin **Ban Users** permission to run this command.")
        return False

    return True


async def _resolve_target(client, event, token: str | None) -> User | None:
    if event.is_reply:
        replied = await event.get_reply_message()
        if replied:
            sender = await replied.get_sender()
            if isinstance(sender, User):
                return sender

    if token:
        query = int(token) if token.isdigit() else token.lstrip("@")
        try:
            ent = await client.get_entity(query)
            if isinstance(ent, User):
                return ent
        except Exception:
            pass

    return None


def _display_name(user: User) -> str:
    return f"{user.first_name or ''} {user.last_name or ''}".strip() or str(user.id)


def register(client):
    # /ban [optional @username or user_id]
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/ban(?:\s+(\S+))?$"))
    async def ban_user(event):
        if not await _check_ban_rights(client, event):
            return

        arg = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, arg)
        if not target:
            await event.edit("Reply to a user's message with `/ban` or pass `@username` / ID.")
            return

        me = await client.get_me()
        if target.id == me.id:
            await event.edit("You cannot ban yourself.")
            return

        try:
            await client.edit_permissions(event.chat_id, target.id, view_messages=False)
            await event.edit(f"Banned **{_display_name(target)}** (`{target.id}`).")
        except (ChatAdminRequiredError, UserAdminInvalidError):
            await event.edit("Cannot ban this user (they may be another admin or creator).")
        except Exception as e:
            await event.edit(f"Ban failed: `{e}`")

    # /unban [optional @username or user_id]
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/unban(?:\s+(\S+))?$"))
    async def unban_user(event):
        if not await _check_ban_rights(client, event):
            return

        arg = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, arg)
        if not target:
            await event.edit("Reply to a message with `/unban` or pass `@username` / ID.")
            return

        try:
            await client.edit_permissions(event.chat_id, target.id, view_messages=True)
            await event.edit(f"Unbanned **{_display_name(target)}** (`{target.id}`).")
        except (ChatAdminRequiredError, UserAdminInvalidError):
            await event.edit("Missing permissions to unban this user.")
        except Exception as e:
            await event.edit(f"Unban failed: `{e}`")

    # /mute [optional @username] [optional duration: 10m, 2h, 1d]
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/mute(?:\s+(.+))?$"))
    async def mute_user(event):
        if not await _check_ban_rights(client, event):
            return

        args = (event.pattern_match.group(1) or "").strip().split()
        target_token = None if event.is_reply else (args[0] if args else None)
        dur_token = (args[0] if event.is_reply and args else (args[1] if len(args) > 1 else ""))

        target = await _resolve_target(client, event, target_token)
        if not target:
            await event.edit("Reply with `/mute [10m|2h|1d]` or use `/mute @username [10m|2h|1d]`.")
            return

        me = await client.get_me()
        if target.id == me.id:
            await event.edit("You cannot mute yourself.")
            return

        until_delta, dur_label = _parse_duration(dur_token)
        try:
            await client.edit_permissions(
                event.chat_id,
                target.id,
                until_date=until_delta,
                send_messages=False,
            )
            await event.edit(f"Muted **{_display_name(target)}** (`{target.id}`) for **{dur_label}**.")
        except (ChatAdminRequiredError, UserAdminInvalidError):
            await event.edit("Cannot mute this user (they may be another admin or creator).")
        except Exception as e:
            await event.edit(f"Mute failed: `{e}`")

    # /unmute [optional @username or user_id]
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/unmute(?:\s+(\S+))?$"))
    async def unmute_user(event):
        if not await _check_ban_rights(client, event):
            return

        arg = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, arg)
        if not target:
            await event.edit("Reply with `/unmute` or pass `@username` / ID.")
            return

        try:
            await client.edit_permissions(event.chat_id, target.id, send_messages=True)
            await event.edit(f"Unmuted **{_display_name(target)}** (`{target.id}`).")
        except (ChatAdminRequiredError, UserAdminInvalidError):
            await event.edit("Missing permissions to unmute this user.")
        except Exception as e:
            await event.edit(f"Unmute failed: `{e}`")

    # /banall -> ban all non-admin members in the current group
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/banall$"))
    async def ban_all_members(event):
        if not await _check_ban_rights(client, event):
            return

        me = await client.get_me()
        banned = 0
        skipped = 0
        await event.edit("Scanning and banning non-admin members...")

        async for member in client.iter_participants(event.chat_id):
            if member.id == me.id or getattr(member, "deleted", False):
                skipped += 1
                continue

            if isinstance(
                getattr(member, "participant", None),
                (ChannelParticipantAdmin, ChannelParticipantCreator),
            ):
                skipped += 1
                continue

            try:
                await client.edit_permissions(event.chat_id, member.id, view_messages=False)
                banned += 1
                if banned % 10 == 0:
                    await event.edit(f"Banning members... (**{banned}** banned so far)")
                await asyncio.sleep(0.35)
            except FloodWaitError as fw:
                await asyncio.sleep(fw.seconds + 1)
                try:
                    await client.edit_permissions(event.chat_id, member.id, view_messages=False)
                    banned += 1
                except Exception:
                    skipped += 1
            except (ChatAdminRequiredError, UserAdminInvalidError):
                skipped += 1
            except Exception:
                skipped += 1

        await event.edit(f"Finished: banned **{banned}** members (skipped **{skipped}** admins/self).")