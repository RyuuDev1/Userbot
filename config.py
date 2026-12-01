import os

# Telegram API credentials (set in Railway Variables)
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
SESSION_NAME = os.getenv("SESSION_NAME", "my_userbot")
STRING_SESSION = os.getenv("STRING_SESSION", "")

# Persistent storage directory ("backups" locally, "/data" on Railway if volume attached)
DATA_DIR = os.getenv("DATA_DIR", "backups")

# Optional custom font paths
FONT_REGULAR_PATH = os.getenv("FONT_REGULAR_PATH") or None
FONT_BOLD_PATH = os.getenv("FONT_BOLD_PATH") or None

# Quote sticker theme
BUBBLE_BG = (28, 22, 41, 255)
BUBBLE_BORDER = (56, 46, 76, 255)
TEXT_COLOR = (242, 242, 247, 255)
NAME_COLORS = [
    (168, 130, 221, 255),
    (118, 199, 240, 255),
    (242, 139, 130, 255),
    (129, 201, 149, 255),
    (253, 214, 99, 255),
    (246, 152, 198, 255),
]

# Offline DM auto-reply settings
AUTO_REPLY_ENABLED = os.getenv("AUTO_REPLY_ENABLED", "true").lower() == "true"
AUTO_REPLY_TEXT = os.getenv(
    "AUTO_REPLY_TEXT",
    "My Master is busy right now, he will reply to you in some time.",
)
AUTO_REPLY_COOLDOWN_SECONDS = int(os.getenv("AUTO_REPLY_COOLDOWN_SECONDS", "1800"))
AUTO_REPLY_IGNORED_IDS = {777000}

# Auto-managed sticker pack titles
QUOTES_PACK_TITLE = os.getenv("QUOTES_PACK_TITLE", "quotes")
STICKERS_PACK_TITLE = os.getenv("STICKERS_PACK_TITLE", "stickers_")

# AI Assistant settings
AI_API_KEY = os.getenv("AI_API_KEY", "")
AI_BASE_URL = os.getenv(
    "AI_BASE_URL",
    "https://generativelanguage.googleapis.com/v1beta/openai/",
)
AI_MODEL = os.getenv("AI_MODEL", "gemini-3.5-flash-lite")

AI_ASK_SYSTEM_PROMPT = (
    "You are a concise, helpful assistant inside Telegram. "
    "Keep answers clear, direct, and easy to read on a phone screen."
)

AI_CHATBOT_DEFAULT_PERSONA = (
    "You are replying to a friend's Telegram DM on behalf of the user. "
    "Keep replies natural, casual, and short (1-2 sentences) like normal texting. "
    "Match the sender's language/vibe (English or Hinglish). "
    "Never mention you are an AI unless explicitly asked."
)

AI_MAX_HISTORY = 16