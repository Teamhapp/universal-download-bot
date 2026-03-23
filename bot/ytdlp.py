"""yt-dlp integration: extract info, present formats, download."""
import asyncio
import json
import logging
import os
import re
import string
import random

from . import config
from .progress import format_size

logger = logging.getLogger(__name__)

# Sites that yt-dlp supports (subset for display)
SUPPORTED_PATTERNS = [
    r"(youtube\.com|youtu\.be)",
    r"(instagram\.com)",
    r"(twitter\.com|x\.com)",
    r"(tiktok\.com)",
    r"(facebook\.com|fb\.watch)",
    r"(reddit\.com)",
    r"(twitch\.tv)",
    r"(vimeo\.com)",
    r"(dailymotion\.com)",
    r"(soundcloud\.com)",
    r"(bilibili\.com)",
    r"(pinterest\.com)",
]


def is_ytdlp_url(url: str) -> bool:
    """Check if URL is likely supported by yt-dlp (vs direct download)."""
    for pattern in SUPPORTED_PATTERNS:
        if re.search(pattern, url, re.IGNORECASE):
            return True
    return False


def _rand_id(length: int = 5) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


async def extract_info(url: str) -> dict | None:
    """Run yt-dlp -j to get video metadata. Returns parsed JSON or None."""
    cmd = [
        "yt-dlp",
        "--no-warnings",
        "--no-check-certificates",
        "-j",
        url,
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()

    if proc.returncode != 0 or not stdout:
        logger.warning("yt-dlp extract failed: %s", stderr.decode()[:200])
        return None

    try:
        return json.loads(stdout.decode())
    except json.JSONDecodeError:
        return None


def parse_formats(info: dict) -> list[dict]:
    """Parse available formats from yt-dlp info JSON."""
    formats = []
    seen = set()

    for fmt in info.get("formats", []):
        fid = fmt.get("format_id", "")
        ext = fmt.get("ext", "")
        height = fmt.get("height")
        filesize = fmt.get("filesize") or fmt.get("filesize_approx") or 0
        vcodec = fmt.get("vcodec", "none")
        acodec = fmt.get("acodec", "none")

        # Skip formats without useful data
        if vcodec == "none" and acodec == "none":
            continue

        has_video = vcodec != "none"
        has_audio = acodec != "none"

        label = ""
        if has_video and height:
            label = f"{height}p"
            if has_audio:
                label += " (video+audio)"
            else:
                label += " (video only)"
        elif has_audio and not has_video:
            abr = fmt.get("abr", 0)
            label = f"Audio {int(abr)}kbps" if abr else "Audio"
        else:
            label = fmt.get("format_note", fid)

        key = f"{label}_{ext}"
        if key in seen:
            continue
        seen.add(key)

        formats.append({
            "format_id": fid,
            "ext": ext,
            "label": label,
            "filesize": filesize,
            "has_video": has_video,
            "has_audio": has_audio,
            "height": height or 0,
        })

    # Sort: video by height desc, then audio
    video_fmts = sorted([f for f in formats if f["has_video"]], key=lambda x: x["height"], reverse=True)
    audio_fmts = sorted([f for f in formats if not f["has_video"]], key=lambda x: x["filesize"], reverse=True)

    return video_fmts[:8] + audio_fmts[:4]  # Limit for UI


async def download(
    url: str,
    format_id: str = "best",
    output_dir: str = None,
    audio_only: bool = False,
    progress_callback=None,
) -> str | None:
    """Download media using yt-dlp with live progress. Returns file path or None."""
    if not output_dir:
        output_dir = os.path.join(config.DOWNLOAD_DIR, f"ytdlp_{_rand_id()}")
    os.makedirs(output_dir, exist_ok=True)

    output_template = os.path.join(output_dir, "%(title).60s.%(ext)s")

    cmd = [
        "yt-dlp",
        "-c",
        "--no-check-certificates",
        "--embed-subs",
        "--max-filesize", str(config.MAX_FILE_SIZE),
        "--geo-bypass",
        "--newline",  # Enable line-by-line progress output
        "-o", output_template,
    ]

    if audio_only:
        cmd.extend(["--extract-audio", "--audio-format", "mp3"])
        if format_id and format_id != "best":
            cmd.extend(["--audio-quality", "0"])
    else:
        cmd.extend(["-f", f"{format_id}+bestaudio/best" if format_id != "best" else "best"])
        cmd.append("--merge-output-format")
        cmd.append("mp4")

    cmd.append(url)

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    # Parse progress from yt-dlp output lines
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="replace").strip()

        if progress_callback and "[download]" in text:
            # Parse: [download]  45.2% of  125.30MiB at  5.23MiB/s ETA 00:15
            pct_match = re.search(r"(\d+\.?\d*)%", text)
            if pct_match:
                pct = float(pct_match.group(1))
                # Extract speed and ETA
                speed = ""
                eta = ""
                speed_match = re.search(r"at\s+(\S+/s)", text)
                eta_match = re.search(r"ETA\s+(\S+)", text)
                if speed_match:
                    speed = speed_match.group(1)
                if eta_match:
                    eta = eta_match.group(1)

                await progress_callback(pct, speed, eta)

    await proc.wait()

    if proc.returncode != 0:
        logger.warning("yt-dlp download failed (exit code %d)", proc.returncode)
        return None

    # Find the downloaded file
    for f in os.listdir(output_dir):
        fpath = os.path.join(output_dir, f)
        if os.path.isfile(fpath) and not f.startswith("."):
            return fpath

    return None
