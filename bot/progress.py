"""Progress tracking utilities."""
import time
import logging

from pyrogram.errors import FloodWait, MessageNotModified

from . import ui

logger = logging.getLogger(__name__)

THROTTLE_SECONDS = 3.0


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def format_speed(bytes_per_sec: int) -> str:
    if bytes_per_sec < 1024:
        return f"{bytes_per_sec} B/s"
    elif bytes_per_sec < 1024 * 1024:
        return f"{bytes_per_sec / 1024:.1f} KB/s"
    else:
        return f"{bytes_per_sec / (1024 * 1024):.1f} MB/s"


def format_eta(seconds: int) -> str:
    if seconds < 0:
        return ""
    if seconds < 60:
        return f"{seconds}s"
    elif seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    else:
        h = seconds // 3600
        m = (seconds % 3600) // 60
        return f"{h}h {m}m"


def format_duration(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    elif s < 3600:
        return f"{s // 60}m {s % 60}s"
    else:
        return f"{s // 3600}h {(s % 3600) // 60}m"


class TorrentProgressUpdater:
    """Edits a Pyrogram message with torrent progress, throttled."""

    def __init__(self, message, torrent_hash: str):
        self.message = message
        self.torrent_hash = torrent_hash
        self._last_update = 0.0
        self._last_text = ""

    async def update(self, status):
        import asyncio
        now = time.monotonic()
        if now - self._last_update < THROTTLE_SECONDS:
            return

        state = ""
        if status.is_stalled:
            state = "stalled"
        elif status.is_paused:
            state = "paused"

        text = ui.torrent_progress_text(
            name=status.name,
            pct=status.progress * 100,
            dl_speed=format_speed(status.download_speed),
            ul_speed=format_speed(status.upload_speed),
            seeds=status.num_seeds,
            peers=status.num_peers,
            size_done=format_size(int(status.size * status.progress)),
            size_total=format_size(status.size),
            ratio=status.ratio,
            eta=format_eta(status.eta),
            state=state,
        )

        if text == self._last_text:
            return

        keyboard = ui.torrent_buttons(self.torrent_hash[:8], status.is_paused)

        try:
            await self.message.edit_text(text, reply_markup=keyboard)
            self._last_text = text
            self._last_update = now
        except MessageNotModified:
            pass
        except FloodWait as e:
            wait = e.value * 1.3
            logger.warning("FloodWait: sleeping %.1fs", wait)
            self._last_update = now + wait
        except Exception as e:
            logger.debug("Progress update error: %s", e)
