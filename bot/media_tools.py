"""FFmpeg-based media tools: extract audio, compress video, screenshots."""
import asyncio
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)


async def _run_ffmpeg(*args, timeout: int = 3600) -> bool:
    """Run ffmpeg command. Returns True on success."""
    cmd = ["ffmpeg", "-y"] + list(args)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        if proc.returncode != 0:
            logger.warning("ffmpeg failed: %s", stderr.decode()[:300])
            return False
        return True
    except FileNotFoundError:
        logger.error("ffmpeg not found. Install ffmpeg to use media tools.")
        return False
    except asyncio.TimeoutError:
        proc.kill()
        logger.error("ffmpeg timed out")
        return False


async def extract_audio(input_path: str, output_format: str = "mp3", bitrate: str = "192k") -> Optional[str]:
    """Extract audio track from video. Returns output path or None."""
    base = os.path.splitext(input_path)[0]
    output_path = f"{base}.{output_format}"

    success = await _run_ffmpeg(
        "-i", input_path,
        "-vn",
        "-acodec", "libmp3lame" if output_format == "mp3" else "aac",
        "-ab", bitrate,
        output_path,
    )
    return output_path if success and os.path.exists(output_path) else None


async def compress_video(
    input_path: str,
    target_mb: int = 50,
    resolution: Optional[str] = None,
) -> Optional[str]:
    """Compress video to target size. Returns output path or None."""
    base, ext = os.path.splitext(input_path)
    output_path = f"{base}_compressed{ext}"

    # Get duration for bitrate calculation
    duration = await _get_duration(input_path)
    if duration <= 0:
        duration = 300  # fallback 5 minutes

    # Target bitrate: (target_MB * 8192) / duration_sec kbps, minus audio ~128k
    target_bitrate = max(100, int((target_mb * 8192) / duration) - 128)

    args = ["-i", input_path]

    if resolution:
        args.extend(["-vf", f"scale=-2:{resolution}"])

    args.extend([
        "-c:v", "libx264",
        "-preset", "medium",
        "-b:v", f"{target_bitrate}k",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        output_path,
    ])

    success = await _run_ffmpeg(*args)
    return output_path if success and os.path.exists(output_path) else None


async def take_screenshot(input_path: str, timestamp: str = "00:00:03") -> Optional[str]:
    """Take a single screenshot at timestamp. Returns image path or None."""
    output_path = f"{input_path}.screenshot.jpg"
    success = await _run_ffmpeg(
        "-i", input_path,
        "-ss", timestamp,
        "-vframes", "1",
        "-q:v", "2",
        output_path,
    )
    return output_path if success and os.path.exists(output_path) else None


async def take_screenshots(input_path: str, count: int = 4) -> list[str]:
    """Take evenly-spaced screenshots from video. Returns list of paths."""
    duration = await _get_duration(input_path)
    if duration <= 0:
        return []

    interval = duration / (count + 1)
    paths = []

    for i in range(1, count + 1):
        ts = int(interval * i)
        h, m, s = ts // 3600, (ts % 3600) // 60, ts % 60
        timestamp = f"{h:02d}:{m:02d}:{s:02d}"

        output_path = f"{input_path}.ss_{i}.jpg"
        success = await _run_ffmpeg(
            "-i", input_path,
            "-ss", timestamp,
            "-vframes", "1",
            "-q:v", "2",
            output_path,
        )
        if success and os.path.exists(output_path):
            paths.append(output_path)

    return paths


async def convert_format(input_path: str, output_ext: str) -> Optional[str]:
    """Convert media to different format. Returns output path or None."""
    base = os.path.splitext(input_path)[0]
    output_path = f"{base}.{output_ext.lstrip('.')}"

    if output_path == input_path:
        return input_path

    args = ["-i", input_path]
    if output_ext.lstrip(".") in ("mkv", "mp4", "ts"):
        args.extend(["-c", "copy"])
    args.append(output_path)
    success = await _run_ffmpeg(*args)
    return output_path if success and os.path.exists(output_path) else None


async def _get_duration(file_path: str) -> float:
    """Get media duration in seconds using ffprobe."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "quiet",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await proc.communicate()
        return float(stdout.decode().strip())
    except Exception:
        return 0.0
