import os
from dotenv import load_dotenv

load_dotenv()

# Telegram
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
AUTHORIZED_USERS = [
    int(uid.strip())
    for uid in os.getenv("AUTHORIZED_USERS", "").split(",")
    if uid.strip()
]

# MongoDB
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "torrent_bot")

# qBittorrent
QB_HOST = os.getenv("QB_HOST", "localhost")
QB_PORT = int(os.getenv("QB_PORT", "8080"))
QB_USERNAME = os.getenv("QB_USERNAME", "admin")
QB_PASSWORD = os.getenv("QB_PASSWORD", "adminadmin")

# Downloads
DOWNLOAD_DIR = os.getenv("DOWNLOAD_DIR", "downloads")
MAX_FILE_SIZE = int(os.getenv("MAX_FILE_SIZE", str(2 * 1024 * 1024 * 1024)))  # 2GB
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "3"))
SPEED_LIMIT = int(os.getenv("SPEED_LIMIT", "0"))
STALL_TIMEOUT = int(os.getenv("STALL_TIMEOUT", "600"))

# Seeding
SEED_RATIO = float(os.getenv("SEED_RATIO", "0"))
SEED_TIME = int(os.getenv("SEED_TIME", "0"))

# ZIP
ZIP_THRESHOLD = int(os.getenv("ZIP_THRESHOLD", "5"))

# Prowlarr
PROWLARR_URL = os.getenv("PROWLARR_URL", "http://localhost:9696")
PROWLARR_API_KEY = os.getenv("PROWLARR_API_KEY", "")

# Rate limiting (token bucket)
RATE_LIMIT = int(os.getenv("RATE_LIMIT", "20"))      # downloads per window
RATE_WINDOW = int(os.getenv("RATE_WINDOW", "3600"))   # window in seconds (1 hour)

# Tag prefix
TAG_PREFIX = "tgbot"
