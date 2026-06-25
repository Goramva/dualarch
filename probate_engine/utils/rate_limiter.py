"""Async token-bucket rate limiter to keep requests polite."""

import asyncio
import logging
import time

logger = logging.getLogger(__name__)


class RateLimiter:
    """Per-domain rate limiting: waits `min_delay` seconds between calls."""

    def __init__(self, default_delay: float = 3.0):
        self._default_delay = default_delay
        self._last_call: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, domain: str) -> asyncio.Lock:
        if domain not in self._locks:
            self._locks[domain] = asyncio.Lock()
        return self._locks[domain]

    async def wait(self, domain: str, delay: float | None = None) -> None:
        effective_delay = delay if delay is not None else self._default_delay
        async with self._lock_for(domain):
            now = time.monotonic()
            last = self._last_call.get(domain, 0.0)
            gap = now - last
            if gap < effective_delay:
                sleep_time = effective_delay - gap
                logger.debug("Rate-limiting %s: sleeping %.1fs", domain, sleep_time)
                await asyncio.sleep(sleep_time)
            self._last_call[domain] = time.monotonic()
