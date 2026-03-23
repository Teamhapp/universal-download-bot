"""Direct URL download via aiohttp with progress."""
import asyncio
import logging
import os
import re
from urllib.parse import unquote, urlparse

import aiohttp

from . import config
from .progress import format_size

logger = logging.getLogger(__name__)


def _filename_from_url(url: str, content_disposition: str = None) -> str:
    """Extract filename from Content-Disposition or URL."""
    if content_disposition:
        match = re.search(r'filename[*]?=["\']?(?:UTF-\d["\']*)?([^;\n"\']+)', content_disposition)
        if match:
            return unquote(match.group(1).strip().strip('"').strip("'"))

    path = urlparse(url).path
    name = os.path.basename(path)
    if name:
        return unquote(name)
    return "download"


async def download_url(
    url: str,
    output_dir: str = None,
    filename: str = None,
    progress_callback=None,
) -> str | None:
    """Download a file from a direct URL. Returns file path or None."""
    if not output_dir:
        output_dir = os.path.join(config.DOWNLOAD_DIR, "direct")
    os.makedirs(output_dir, exist_ok=True)

    timeout = aiohttp.ClientTimeout(total=3600)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.warning("HTTP %d for %s", resp.status, url)
                    return None

                total = int(resp.headers.get("Content-Length", 0))
                content_type = resp.headers.get("Content-Type", "")

                # Skip HTML responses
                if "text/html" in content_type and total < 1000:
                    logger.warning("Got HTML response for %s", url)
                    return None

                if not filename:
                    filename = _filename_from_url(
                        url, resp.headers.get("Content-Disposition")
                    )

                file_path = os.path.join(output_dir, filename)
                downloaded = 0

                with open(file_path, "wb") as f:
                    async for chunk in resp.content.iter_chunked(1024 * 1024):  # 1MB chunks
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback:
                            await progress_callback(downloaded, total)

                if downloaded == 0:
                    os.remove(file_path)
                    return None

                return file_path

    except Exception as e:
        logger.error("Direct download failed: %s", e)
        return None
