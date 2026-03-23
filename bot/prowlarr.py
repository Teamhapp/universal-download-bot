import logging
from typing import Optional
from dataclasses import dataclass

import aiohttp

from . import config

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    title: str
    size: int
    seeders: int
    leechers: int
    magnet_link: str
    indexer: str


async def search_torrents(query: str, limit: int = 10) -> list[SearchResult]:
    """Search Prowlarr for torrents matching query."""
    if not config.PROWLARR_API_KEY:
        raise RuntimeError("Prowlarr API key not configured. Set PROWLARR_API_KEY in .env")

    url = f"{config.PROWLARR_URL}/api/v1/search"
    params = {
        "query": query,
        "type": "search",
    }
    headers = {
        "X-Api-Key": config.PROWLARR_API_KEY,
    }

    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            if resp.status != 200:
                text = await resp.text()
                raise RuntimeError(f"Prowlarr API error {resp.status}: {text[:200]}")

            data = await resp.json()

    results = []
    for item in data:
        magnet = item.get("magnetUrl") or item.get("downloadUrl", "")
        if not magnet:
            continue

        results.append(SearchResult(
            title=item.get("title", "Unknown"),
            size=item.get("size", 0),
            seeders=item.get("seeders", 0),
            leechers=item.get("leechers", 0),
            magnet_link=magnet,
            indexer=item.get("indexer", "Unknown"),
        ))

    # Sort by seeders descending
    results.sort(key=lambda r: r.seeders, reverse=True)
    return results[:limit]
