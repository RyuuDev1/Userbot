from datetime import datetime, timezone
import html
import os
import sqlite3
from telethon import events
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import UpdateUserName, User

DB_DIR = "backups"
DB_PATH = os.path.join(DB_DIR, "user_history.db")

# Known Telegram User ID -> Unix timestamp milestones (accounts for the 2.1B -> 5B 64-bit jump in early 2022)
_ID_TIMELINE = [
    (1_000_000, 1376438400),      # Aug 2013
    (7_679_610, 1391212800),      # Feb 2014
    (50_000_000, 1406851200),     # Aug 2014
    (100_000_000, 1422748800),    # Feb 2015
    (200_000_000, 1456790400),    # Mar 2016
    (350_000_000, 1491004800),    # Apr 2017
    (550_000_000, 1522540800),    # Apr 2018
    (800_000_000, 1554076800),    # Apr 2019
    (1_150_000_000, 1585699200),  # Apr 2020
    (1_700_000_000, 1614556800),  # Mar 2021
    (2_100_000_000, 1638316800),  # Dec 2021
    (5_000_000_000, 1640995200),  # Jan 2022
    (5_700_000_000, 1667260800),  # Nov 2022
    (6_500_000_000, 1698796800),  # Nov 2023
    (7_400_000_000, 1730419200),  # Nov 2024
    (8_300_000_000, 1761955200),  # Nov 2025
    (9_200_000_000, 1793491200),  # Nov 2026
]


def _init_db():
    os.makedirs(DB_DIR, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS name_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                full_name TEXT NOT NULL,
                seen_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS username_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                seen_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_name_uid ON name_history(user_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user_uid ON username_history(user_id);")


def _extract_usernames(user_obj) -> str:
    primary = getattr(user_obj, "username", None)
    extra = [
        u.username
        for u in (getattr(user_obj, "usernames", None) or [])
        if getattr(u, "active", True) and getattr(u, "username", None)
    ]
    all_names = []
    if primary:
        all_names.append(f"@{primary}")
    for u in extra:
        tag = f"@{u}"
        if tag not in all_names:
            all_names.append(tag)
    return ", ".join(all_names) if all_names else "(none)"


def _record_snapshot(user_id: int, full_name: str, username_str: str):
    full_name = full_name.strip() or "(empty)"
    username_str = username_str.strip() or "(none)"
    now_str = datetime.now().strftime("%d %b %Y")

    with sqlite3.connect(DB_PATH) as conn:
        last_name = conn.execute(
            "SELECT full_name FROM name_history WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if not last_name or last_name[0] != full_name:
            conn.execute(
                "INSERT INTO name_history (user_id, full_name, seen_at) VALUES (?, ?, ?)",
                (user_id, full_name, now_str),
            )

        last_user = conn.execute(
            "SELECT username FROM username_history WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if not last_user or last_user[0] != username_str:
            conn.execute(
                "INSERT INTO username_history (user_id, username, seen_at) VALUES (?, ?, ?)",
                (user_id, username_str, now_str),
            )


def _get_history(user_id: int) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    with sqlite3.connect(DB_PATH) as conn:
        names = conn.execute(
            "SELECT full_name, seen_at FROM name_history WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        usernames = conn.execute(
            "SELECT username, seen_at FROM username_history WHERE user_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
    return names, usernames


def _estimate_creation_date(user_id: int) -> str:
    if user_id <= _ID_TIMELINE[0][0]:
        ts = _ID_TIMELINE[0][1]
    elif user_id >= _ID_TIMELINE[-1][0]:
        id1, t1 = _ID_TIMELINE[-2]
        id2, t2 = _ID_TIMELINE[-1]
        ts = t2 + int((user_id - id2) * (t2 - t1) / (id2 - id1))
        ts = min(ts, int(datetime.now(timezone.utc).timestamp()))
    else:
        ts = _ID_TIMELINE[0][1]
        for (id1, t1), (id2, t2) in zip(_ID_TIMELINE, _ID_TIMELINE[1:]):
            if id1 <= user_id <= id2:
                ratio = (user_id - id1) / (id2 - id1)
                ts = int(t1 + ratio * (t2 - t1))
                break

    created = datetime.fromtimestamp(ts, tz=timezone.utc)
    now = datetime.now(timezone.utc)
    total_months = max(0, (now.year - created.year) * 12 + (now.month - created.month))
    years, months = divmod(total_months, 12)

    if years > 0:
        age = f"{years}y {months}m ago" if months else f"{years}y ago"
    elif months > 0:
        age = f"{months}m ago"
    else:
        age = "this month"

    return f"~{created.strftime('%b %Y')} ({age})"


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
    _init_db()

    # Passive tracker 1: Log name/username from cached senders on incoming/outgoing messages
    @client.on(events.NewMessage())
    async def track_message_senders(event):
        sender = event.sender
        if not isinstance(sender, User):
            return
        full_name = f"{sender.first_name or ''} {sender.last_name or ''}".strip()
        _record_snapshot(sender.id, full_name, _extract_usernames(sender))

    # Passive tracker 2: Log real-time profile name/username changes pushed by Telegram
    @client.on(events.Raw(types=UpdateUserName))
    async def track_profile_updates(update):
        full_name = f"{getattr(update, 'first_name', '') or ''} {getattr(update, 'last_name', '') or ''}".strip()
        _record_snapshot(update.user_id, full_name, _extract_usernames(update))

    # Command: /info [optional @username or user_id]
    @client.on(events.NewMessage(outgoing=True, pattern=r"^/info(?:\s+(\S+))?$"))
    async def show_user_info(event):
        arg = (event.pattern_match.group(1) or "").strip()
        target = await _resolve_target(client, event, arg)
        if not target:
            await event.edit("Reply to a message with `/info`, pass `@username` / ID, or use `/info` in a DM.")
            return

        await event.edit("Fetching user info...")

        try:
            full = await client(GetFullUserRequest(target))
            bio = (full.full_user.about or "").strip()
            common_chats = full.full_user.common_chats_count
        except Exception:
            bio = ""
            common_chats = 0

        full_name = f"{target.first_name or ''} {target.last_name or ''}".strip() or "(empty)"
        username_str = _extract_usernames(target)
        _record_snapshot(target.id, full_name, username_str)

        names, usernames = _get_history(target.id)
        created_est = _estimate_creation_date(target.id)
        dc_id = getattr(getattr(target, "photo", None), "dc_id", None)

        badges = []
        if getattr(target, "bot", False):
            badges.append("Bot")
        if getattr(target, "premium", False):
            badges.append("Premium")
        if getattr(target, "verified", False):
            badges.append("Verified")
        if getattr(target, "scam", False):
            badges.append("Scam")
        if getattr(target, "fake", False):
            badges.append("Fake")
        badge_line = f" | {' • '.join(badges)}" if badges else ""

        lines = [
            f"<b>User Info</b>{html.escape(badge_line)}",
            f"• <b>ID:</b> <code>{target.id}</code>",
            f"• <b>Name:</b> {html.escape(full_name)}",
            f"• <b>Username:</b> {html.escape(username_str)}",
            f"• <b>Created:</b> {html.escape(created_est)}",
        ]
        if dc_id:
            lines.append(f"• <b>Datacenter:</b> DC-{dc_id}")
        if common_chats:
            lines.append(f"• <b>Mutual Groups:</b> {common_chats}")
        if bio:
            lines.append(f"• <b>Bio:</b> <i>{html.escape(bio)}</i>")

        # Format recorded name history (latest 15 entries)
        recent_names = names[-15:]
        lines.append(f"\n<b>Name History ({len(names)}):</b>")
        if len(names) > 15:
            lines.append(f"<i>... {len(names) - 15} older entries hidden ...</i>")
        for idx, (n_val, dt_val) in enumerate(recent_names, start=max(1, len(names) - 14)):
            lines.append(f"{idx}. {html.escape(n_val)} <i>({dt_val})</i>")

        # Format recorded username history (latest 15 entries)
        recent_users = usernames[-15:]
        lines.append(f"\n<b>Username History ({len(usernames)}):</b>")
        if len(usernames) > 15:
            lines.append(f"<i>... {len(usernames) - 15} older entries hidden ...</i>")
        for idx, (u_val, dt_val) in enumerate(recent_users, start=max(1, len(usernames) - 14)):
            lines.append(f"{idx}. {html.escape(u_val)} <i>({dt_val})</i>")

        await event.edit("\n".join(lines), parse_mode="html")