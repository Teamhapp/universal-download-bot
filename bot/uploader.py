"""Unified Pyrogram uploader with media type detection, thumbnails, captions, progress."""
import asyncio
import logging
import os
import time
from typing import Optional

from pyrogram import Client
from pyrogram.types import Message
from pyrogram.errors import FloodWait
from PIL import Image

from . import config, database
from .progress import format_size

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v"}
AUDIO_EXTENSIONS = {".mp3", ".flac", ".aac", ".ogg", ".opus", ".wav", ".m4a", ".wma"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}


def detect_media_type(file_path: str) -> str:
    ext = os.path.splitext(file_path)[1].lower()
    if ext in VIDEO_EXTENSIONS:
        return "video"
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return "document"


def _get_media_metadata(file_path: str) -> dict:
    """Extract duration, width, height using hachoir."""
    try:
        from hachoir.metadata import extractMetadata
        from hachoir.parser import createParser
        parser = createParser(file_path)
        if not parser:
            return {}
        metadata = extractMetadata(parser)
        if not metadata:
            return {}
        result = {}
        if metadata.has("duration"):
            result["duration"] = int(metadata.get("duration").total_seconds())
        if metadata.has("width"):
            result["width"] = metadata.get("width")
        if metadata.has("height"):
            result["height"] = metadata.get("height")
        return result
    except Exception as e:
        logger.debug("Metadata extraction failed: %s", e)
        return {}


async def _get_thumbnail_path(
    app: Client, user_id: int, file_path: str
) -> Optional[str]:
    """Get thumbnail: user-saved (downloaded from Telegram) > auto-generated from video > None."""
    user = await database.get_user(user_id)

    # Try user's saved thumbnail (stored as Telegram file_id)
    if user and user.get("thumbnail"):
        thumb_path = file_path + ".user_thumb.jpg"
        try:
            await app.download_media(user["thumbnail"], file_name=thumb_path)
            if os.path.exists(thumb_path):
                # Resize to 320px width for Telegram thumbnail spec
                img = Image.open(thumb_path)
                img = img.convert("RGB")
                ratio = 320 / img.width
                img = img.resize((320, int(img.height * ratio)), Image.LANCZOS)
                img.save(thumb_path, "JPEG")
                return thumb_path
        except Exception as e:
            logger.debug("Failed to download user thumbnail: %s", e)

    # Auto-generate from video using ffmpeg
    media_type = detect_media_type(file_path)
    if media_type == "video":
        thumb_path = file_path + ".thumb.jpg"
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-i", file_path, "-ss", "00:00:03",
                "-vframes", "1", "-vf", "scale=320:-1",
                "-y", thumb_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            if os.path.exists(thumb_path):
                return thumb_path
        except FileNotFoundError:
            pass  # ffmpeg not installed
    return None


def _make_progress_func(message: Message, start_time: float, name: str):
    """Create a progress callback for Pyrogram uploads."""
    from . import ui
    last_edit = [0.0]
    last_text = [""]

    async def progress(current: int, total: int):
        now = time.monotonic()
        if now - last_edit[0] < 5:
            return

        pct = current / total * 100 if total else 0
        elapsed = now - start_time
        speed = current / elapsed if elapsed > 0 else 0

        text = ui.upload_progress_text(
            name=name,
            pct=pct,
            size_done=format_size(current),
            size_total=format_size(total),
            speed=f"{format_size(int(speed))}/s",
        )

        if text == last_text[0]:
            return

        try:
            await message.edit_text(text, parse_mode="html")
            last_text[0] = text
            last_edit[0] = now
        except FloodWait as e:
            await asyncio.sleep(e.value * 1.3)
            last_edit[0] = time.monotonic()
        except Exception:
            pass

    return progress


async def upload_file(
    app: Client,
    chat_id: int,
    file_path: str,
    status_message: Message,
    user_id: int,
    force_mode: Optional[str] = None,
):
    """Upload a file to Telegram with proper media type, thumbnail, and caption."""
    if not os.path.exists(file_path):
        return

    size = os.path.getsize(file_path)
    if size == 0:
        return
    if size > config.MAX_FILE_SIZE:
        await status_message.edit_text(
            f"File too large: {format_size(size)} (max {format_size(config.MAX_FILE_SIZE)})"
        )
        return

    name = os.path.basename(file_path)
    media_type = detect_media_type(file_path)

    # User settings
    user = await database.get_user(user_id)
    upload_mode = force_mode or (user.get("upload_mode", "document") if user else "document")
    caption = (user.get("caption") if user else None) or name

    # Metadata
    meta = {}
    if media_type in ("video", "audio"):
        meta = _get_media_metadata(file_path)

    # Thumbnail
    thumb_path = await _get_thumbnail_path(app, user_id, file_path)

    progress_func = _make_progress_func(status_message, time.monotonic(), f"Uploading {name}")

    try:
        if upload_mode == "video" and media_type == "video":
            await _send_with_retry(
                app.send_video,
                chat_id=chat_id,
                video=file_path,
                caption=caption,
                duration=meta.get("duration", 0),
                width=meta.get("width", 0),
                height=meta.get("height", 0),
                thumb=thumb_path,
                supports_streaming=True,
                progress=progress_func,
            )
        elif upload_mode == "audio" or media_type == "audio":
            await _send_with_retry(
                app.send_audio,
                chat_id=chat_id,
                audio=file_path,
                caption=caption,
                duration=meta.get("duration", 0),
                thumb=thumb_path,
                progress=progress_func,
            )
        elif media_type == "image" and size < 10 * 1024 * 1024:
            await _send_with_retry(
                app.send_photo,
                chat_id=chat_id,
                photo=file_path,
                caption=caption,
            )
        else:
            await _send_with_retry(
                app.send_document,
                chat_id=chat_id,
                document=file_path,
                caption=caption,
                thumb=thumb_path,
                progress=progress_func,
            )
    except Exception as e:
        # Fallback to document
        if upload_mode != "document":
            logger.warning("Upload as %s failed, falling back to document: %s", upload_mode, e)
            await _send_with_retry(
                app.send_document,
                chat_id=chat_id,
                document=file_path,
                caption=caption,
                progress=progress_func,
            )
        else:
            raise
    finally:
        if thumb_path and os.path.exists(thumb_path):
            try:
                os.remove(thumb_path)
            except OSError:
                pass


async def _send_with_retry(func, max_retries=3, **kwargs):
    for attempt in range(max_retries):
        try:
            return await func(**kwargs)
        except FloodWait as e:
            wait = e.value * 1.3
            logger.warning("FloodWait: sleeping %.1fs", wait)
            await asyncio.sleep(wait)
        except Exception as e:
            if attempt == max_retries - 1:
                raise
            logger.warning("Upload attempt %d failed: %s", attempt + 1, e)
            await asyncio.sleep(2 ** attempt)


async def upload_files(
    app: Client,
    chat_id: int,
    file_paths: list[str],
    status_message: Message,
    user_id: int,
):
    """Upload multiple files. ZIP if threshold met."""
    valid = [fp for fp in file_paths if os.path.exists(fp) and os.path.getsize(fp) > 0]
    if not valid:
        return

    if config.ZIP_THRESHOLD > 0 and len(valid) >= config.ZIP_THRESHOLD:
        import zipfile
        dir_path = os.path.dirname(valid[0])
        folder = os.path.basename(dir_path) or "files"
        zip_path = os.path.join(dir_path, f"{folder}.zip")

        await status_message.edit_text(f"Zipping {len(valid)} files...")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for fp in valid:
                zf.write(fp, os.path.basename(fp))

        await upload_file(app, chat_id, zip_path, status_message, user_id, force_mode="document")
        try:
            os.remove(zip_path)
        except OSError:
            pass
    else:
        for fp in valid:
            await upload_file(app, chat_id, fp, status_message, user_id)
            await asyncio.sleep(1)
