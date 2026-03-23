import asyncio
import logging
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

import qbittorrentapi

from . import config

logger = logging.getLogger(__name__)


@dataclass
class TorrentStatus:
    name: str
    hash: str
    progress: float
    download_speed: int
    upload_speed: int
    num_seeds: int
    num_peers: int
    eta: int
    state: str
    size: int
    ratio: float = 0.0

    @property
    def is_complete(self) -> bool:
        return self.state in (
            "uploading", "stalledUP", "pausedUP",
            "queuedUP", "forcedUP", "checkingUP",
        )

    @property
    def is_error(self) -> bool:
        return self.state in ("error", "missingFiles")

    @property
    def is_stalled(self) -> bool:
        return self.state in ("stalledDL", "metaDL")

    @property
    def is_paused(self) -> bool:
        return self.state in ("pausedDL",)


@dataclass
class StallTracker:
    last_progress: float = 0.0
    stall_start: float = 0.0
    recheck_attempted: bool = False


class TorrentClient:
    def __init__(self):
        self._client = qbittorrentapi.Client(
            host=config.QB_HOST,
            port=config.QB_PORT,
            username=config.QB_USERNAME,
            password=config.QB_PASSWORD,
        )
        self._connected = False
        self._stall_trackers: dict[str, StallTracker] = {}

    def connect(self):
        self._client.auth_log_in()
        self._connected = True
        ver = self._client.app.version
        logger.info("Connected to qBittorrent %s", ver)
        # Apply global speed limit if configured
        if config.SPEED_LIMIT > 0:
            self.set_speed_limit(config.SPEED_LIMIT)

    def make_tag(self, chat_id: int, message_id: int) -> str:
        return f"{config.TAG_PREFIX}_{chat_id}_{message_id}"

    # ─── Speed control ────────────────────────────────────────────────

    def set_speed_limit(self, limit_kb: int):
        """Set global download speed limit in KB/s. 0 = unlimited."""
        limit_bytes = limit_kb * 1024 if limit_kb > 0 else 0
        self._client.transfer_set_download_limit(limit_bytes)
        logger.info("Download speed limit set to %d KB/s", limit_kb)

    def get_speed_limit(self) -> int:
        """Get current global download speed limit in KB/s."""
        limit = self._client.transfer_download_limit()
        return limit // 1024 if limit else 0

    def get_global_transfer_info(self) -> dict:
        """Get overall transfer stats."""
        info = self._client.transfer_info()
        return {
            "dl_speed": info.get("dl_info_speed", 0),
            "up_speed": info.get("up_info_speed", 0),
            "dl_total": info.get("dl_info_data", 0),
            "up_total": info.get("up_info_data", 0),
        }

    # ─── Torrent management ───────────────────────────────────────────

    def add_magnet(self, magnet_link: str, tag: str = "", save_path: Optional[str] = None) -> str:
        params = {"urls": magnet_link, "is_paused": True}
        if tag:
            params["tags"] = tag
        if save_path:
            params["savepath"] = save_path
        elif config.DOWNLOAD_DIR:
            params["savepath"] = config.DOWNLOAD_DIR

        self._client.torrents_add(**params)

        # Parse hash from magnet
        for part in magnet_link.split("&"):
            if "xt=urn:btih:" in part:
                hash_val = part.split(":")[-1].lower()
                if len(hash_val) == 40:
                    return hash_val
                break

        if tag:
            torrents = self._client.torrents_info(tag=tag)
            if torrents:
                return torrents[0].hash

        torrents = self._client.torrents_info(sort="added_on", reverse=True, limit=1)
        if torrents:
            return torrents[0].hash
        raise RuntimeError("Failed to get torrent hash after adding magnet")

    def add_torrent_file(self, file_path: str, tag: str = "", save_path: Optional[str] = None) -> str:
        params = {"torrent_files": file_path, "is_paused": True}
        if tag:
            params["tags"] = tag
        if save_path:
            params["savepath"] = save_path
        elif config.DOWNLOAD_DIR:
            params["savepath"] = config.DOWNLOAD_DIR

        self._client.torrents_add(**params)

        if tag:
            torrents = self._client.torrents_info(tag=tag)
            if torrents:
                return torrents[0].hash

        torrents = self._client.torrents_info(sort="added_on", reverse=True, limit=1)
        if torrents:
            return torrents[0].hash
        raise RuntimeError("Failed to get torrent hash after adding .torrent file")

    def resume(self, torrent_hash: str):
        try:
            self._client.torrents_start(torrent_hashes=torrent_hash)
        except Exception:
            self._client.torrents_resume(torrent_hashes=torrent_hash)

    def pause(self, torrent_hash: str):
        try:
            self._client.torrents_stop(torrent_hashes=torrent_hash)
        except Exception:
            self._client.torrents_pause(torrent_hashes=torrent_hash)

    def set_sequential(self, torrent_hash: str, enabled: bool = True):
        """Enable/disable sequential download (useful for video streaming)."""
        self._client.torrents_set_sequential_download(
            enable=enabled, torrent_hashes=torrent_hash
        )

    def get_status(self, torrent_hash: str) -> TorrentStatus:
        torrents = self._client.torrents_info(torrent_hashes=torrent_hash)
        if not torrents:
            raise RuntimeError(f"Torrent {torrent_hash} not found")
        t = torrents[0]
        return TorrentStatus(
            name=t.name,
            hash=t.hash,
            progress=t.progress,
            download_speed=t.dlspeed,
            upload_speed=t.upspeed,
            num_seeds=t.num_seeds,
            num_peers=t.num_leechs,
            eta=t.eta if t.eta != 8640000 else -1,
            state=t.state,
            size=t.total_size,
            ratio=t.ratio,
        )

    def get_file_list(self, torrent_hash: str) -> list[dict]:
        files = self._client.torrents_files(torrent_hash)
        return [
            {"index": f.index, "name": f.name, "size": f.size, "priority": f.priority}
            for f in files
        ]

    def set_file_priorities(self, torrent_hash: str, file_ids: list[int], priority: int = 7):
        all_files = self._client.torrents_files(torrent_hash)
        all_ids = [f.index for f in all_files]
        self._client.torrents_file_priority(torrent_hash=torrent_hash, file_ids=all_ids, priority=0)
        if file_ids:
            self._client.torrents_file_priority(torrent_hash=torrent_hash, file_ids=file_ids, priority=priority)

    # ─── Stall detection ──────────────────────────────────────────────

    def _check_stall(self, torrent_hash: str, status: TorrentStatus):
        tracker = self._stall_trackers.setdefault(torrent_hash, StallTracker())
        now = time.monotonic()

        if status.progress > tracker.last_progress:
            tracker.last_progress = status.progress
            tracker.stall_start = 0.0
            tracker.recheck_attempted = False
            return

        if status.is_stalled or (status.download_speed == 0 and status.progress < 1.0):
            if tracker.stall_start == 0.0:
                tracker.stall_start = now
            elif now - tracker.stall_start > config.STALL_TIMEOUT:
                if status.progress > 0.9999 and not tracker.recheck_attempted:
                    logger.info("Torrent %s stuck at %.2f%%, forcing recheck", torrent_hash, status.progress * 100)
                    self._client.torrents_recheck(torrent_hashes=torrent_hash)
                    tracker.recheck_attempted = True
                    tracker.stall_start = now
                elif not tracker.recheck_attempted:
                    logger.info("Torrent %s stalled, reannouncing", torrent_hash)
                    self._client.torrents_reannounce(torrent_hashes=torrent_hash)
                    tracker.stall_start = now
        else:
            tracker.stall_start = 0.0

    # ─── Seeding ──────────────────────────────────────────────────────

    async def wait_seed_goal(self, torrent_hash: str):
        """Wait until seed ratio or time target is met. Returns immediately if both are 0."""
        if config.SEED_RATIO <= 0 and config.SEED_TIME <= 0:
            return

        seed_start = time.monotonic()
        logger.info("Seeding %s (ratio target: %.1f, time target: %d min)", torrent_hash, config.SEED_RATIO, config.SEED_TIME)

        while True:
            status = await asyncio.to_thread(self.get_status, torrent_hash)

            ratio_met = config.SEED_RATIO <= 0 or status.ratio >= config.SEED_RATIO
            elapsed_min = (time.monotonic() - seed_start) / 60
            time_met = config.SEED_TIME <= 0 or elapsed_min >= config.SEED_TIME

            if ratio_met and time_met:
                logger.info("Seed goal reached for %s (ratio: %.2f, time: %.0f min)", torrent_hash, status.ratio, elapsed_min)
                return

            await asyncio.sleep(10)

    # ─── Download loop ────────────────────────────────────────────────

    async def wait_for_completion(
        self,
        torrent_hash: str,
        progress_callback: Optional[Callable] = None,
        poll_interval: float = 3.0,
        timeout: float = 86400,
    ) -> TorrentStatus:
        elapsed = 0.0
        while elapsed < timeout:
            status = await asyncio.to_thread(self.get_status, torrent_hash)

            if status.is_error:
                if status.state == "missingFiles":
                    logger.info("Missing files for %s, rechecking", torrent_hash)
                    await asyncio.to_thread(self._client.torrents_recheck, torrent_hashes=torrent_hash)
                    await asyncio.sleep(5)
                    elapsed += 5
                    continue
                raise RuntimeError(f"Torrent error: {status.state}")

            await asyncio.to_thread(self._check_stall, torrent_hash, status)

            if progress_callback:
                await progress_callback(status)

            if status.is_complete:
                self._stall_trackers.pop(torrent_hash, None)
                return status

            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

        raise TimeoutError("Torrent download timed out")

    def get_files(self, torrent_hash: str) -> list[str]:
        torrents = self._client.torrents_info(torrent_hashes=torrent_hash)
        if not torrents:
            return []
        t = torrents[0]
        save_path = t.save_path
        files = self._client.torrents_files(torrent_hash)
        return [os.path.join(save_path, f.name) for f in files if f.priority > 0]

    def remove(self, torrent_hash: str, delete_files: bool = True):
        self._stall_trackers.pop(torrent_hash, None)
        self._client.torrents_delete(torrent_hashes=torrent_hash, delete_files=delete_files)

    def cancel(self, torrent_hash: str):
        self.remove(torrent_hash, delete_files=True)

    def wait_for_metadata(self, torrent_hash: str, timeout: int = 120) -> bool:
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            torrents = self._client.torrents_info(torrent_hashes=torrent_hash)
            if torrents and torrents[0].state not in ("metaDL", "unknown"):
                return True
            time.sleep(2)
        return False
