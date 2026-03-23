import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from . import config

logger = logging.getLogger(__name__)


@dataclass
class QueueItem:
    torrent_hash: str
    chat_id: int
    message_id: int
    user_id: int
    added_at: float = field(default_factory=time.time)


class DownloadQueue:
    """Manages a FIFO queue that auto-promotes items when active slots open."""

    def __init__(self):
        self._queue: list[QueueItem] = []
        self._active: dict[str, QueueItem] = {}  # hash -> item
        self._promote_callback = None  # set by handlers

    @property
    def active_count(self) -> int:
        return len(self._active)

    @property
    def queue_length(self) -> int:
        return len(self._queue)

    def has_slot(self) -> bool:
        return self.active_count < config.MAX_CONCURRENT

    def is_queued(self, torrent_hash: str) -> bool:
        return any(item.torrent_hash == torrent_hash for item in self._queue)

    def is_active(self, torrent_hash: str) -> bool:
        return torrent_hash in self._active

    def enqueue(self, item: QueueItem) -> int:
        """Add to queue. Returns position (0 = will start immediately)."""
        if self.has_slot():
            self._active[item.torrent_hash] = item
            return 0
        self._queue.append(item)
        return len(self._queue)

    def mark_active(self, torrent_hash: str):
        """Move from queue to active (called when download actually starts)."""
        item = None
        for i in self._queue:
            if i.torrent_hash == torrent_hash:
                item = i
                break
        if item:
            self._queue = [i for i in self._queue if i.torrent_hash != torrent_hash]
            self._active[torrent_hash] = item

    def complete(self, torrent_hash: str) -> QueueItem | None:
        """Mark a download as done. Returns the next queued item to promote, or None."""
        self._active.pop(torrent_hash, None)
        if self._queue and self.has_slot():
            next_item = self._queue.pop(0)
            self._active[next_item.torrent_hash] = next_item
            return next_item
        return None

    def cancel(self, torrent_hash: str):
        """Remove from queue or active."""
        self._active.pop(torrent_hash, None)
        self._queue = [i for i in self._queue if i.torrent_hash != torrent_hash]

    def cancel_user(self, user_id: int) -> list[str]:
        """Cancel all downloads for a user. Returns list of cancelled hashes."""
        cancelled = []
        for h, item in list(self._active.items()):
            if item.user_id == user_id:
                del self._active[h]
                cancelled.append(h)
        kept = []
        for item in self._queue:
            if item.user_id == user_id:
                cancelled.append(item.torrent_hash)
            else:
                kept.append(item)
        self._queue = kept
        return cancelled

    def get_all_for_user(self, user_id: int) -> tuple[list[QueueItem], list[QueueItem]]:
        """Returns (active_items, queued_items) for a user."""
        active = [i for i in self._active.values() if i.user_id == user_id]
        queued = [i for i in self._queue if i.user_id == user_id]
        return active, queued

    def get_queue_position(self, torrent_hash: str) -> int:
        """Returns 1-based queue position, or 0 if not queued."""
        for i, item in enumerate(self._queue):
            if item.torrent_hash == torrent_hash:
                return i + 1
        return 0
