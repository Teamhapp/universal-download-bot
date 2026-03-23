import logging
import os

from pyrogram import Client

from . import config, handlers
from .torrent_client import TorrentClient
from .queue import DownloadQueue

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


def main():
    if not config.BOT_TOKEN:
        logger.error("BOT_TOKEN not set. Copy .env.example to .env and fill in your token.")
        return

    if not config.API_ID or not config.API_HASH:
        logger.error("API_ID and API_HASH required. Get them from https://my.telegram.org")
        return

    # Ensure download directory
    os.makedirs(config.DOWNLOAD_DIR, exist_ok=True)

    # Connect to qBittorrent
    client = TorrentClient()
    try:
        client.connect()
    except Exception as e:
        logger.error("qBittorrent connection failed: %s", e)
        logger.error("Make sure qBittorrent is running with Web UI on %s:%s", config.QB_HOST, config.QB_PORT)
        return

    # Set shared state in handlers module
    handlers.torrent_client = client
    handlers.download_queue = DownloadQueue()

    # Create Pyrogram client
    app = Client(
        "torrent_bot",
        api_id=config.API_ID,
        api_hash=config.API_HASH,
        bot_token=config.BOT_TOKEN,
        workdir=config.DOWNLOAD_DIR,
        parse_mode="html",
    )

    # Register all handlers
    handlers.register(app)

    logger.info("Bot starting...")
    app.run()


if __name__ == "__main__":
    main()
