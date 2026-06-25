"""robots.txt compliance helper."""

import asyncio
import logging
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import aiohttp

logger = logging.getLogger(__name__)

_cache: dict[str, RobotFileParser] = {}
_cache_lock = asyncio.Lock()


async def fetch_robots(base_url: str, user_agent: str = "*") -> RobotFileParser:
    origin = _origin(base_url)
    async with _cache_lock:
        if origin in _cache:
            return _cache[origin]
    robots_url = f"{origin}/robots.txt"
    rp = RobotFileParser(robots_url)
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(robots_url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    text = await resp.text()
                    rp.parse(text.splitlines())
                else:
                    # No robots.txt → assume everything is allowed
                    rp.allow_all = True
    except Exception as exc:
        logger.warning("Could not fetch %s: %s — assuming allowed", robots_url, exc)
        rp.allow_all = True
    async with _cache_lock:
        _cache[origin] = rp
    return rp


async def is_allowed(url: str, user_agent: str = "*") -> bool:
    rp = await fetch_robots(url, user_agent)
    allowed = rp.can_fetch(user_agent, url)
    if not allowed:
        logger.warning("robots.txt disallows scraping %s", url)
    return allowed


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"
