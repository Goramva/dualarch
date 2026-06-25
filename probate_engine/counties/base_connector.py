"""Abstract base class every county connector must implement."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from probate_engine.utils.rate_limiter import RateLimiter
from probate_engine.utils.robots_checker import is_allowed

logger = logging.getLogger(__name__)


@dataclass
class ProbateCase:
    case_number: str
    county: str
    filing_date: str | None = None
    decedent_name: str | None = None
    personal_rep: str | None = None
    attorney_name: str | None = None
    probate_status: str | None = None

    def to_dict(self) -> dict:
        return {
            "case_number": self.case_number,
            "county": self.county,
            "filing_date": self.filing_date,
            "decedent_name": self.decedent_name,
            "personal_rep": self.personal_rep,
            "attorney_name": self.attorney_name,
            "probate_status": self.probate_status,
        }


@dataclass
class PropertyMatch:
    case_number: str
    property_address: str | None = None
    mailing_address: str | None = None
    parcel_id: str | None = None
    assessed_value: str | None = None
    match_confidence: float = 0.0

    def to_dict(self) -> dict:
        return {
            "case_number": self.case_number,
            "property_address": self.property_address,
            "mailing_address": self.mailing_address,
            "parcel_id": self.parcel_id,
            "assessed_value": self.assessed_value,
            "match_confidence": self.match_confidence,
        }


class BaseCountyConnector(ABC):
    def __init__(
        self,
        county_key: str,
        county_cfg: dict,
        rate_limiter: RateLimiter,
        headless: bool = True,
        screenshot_dir: str = "./data/screenshots",
        user_agent: str = "ProbateLeadEngine/1.0",
    ):
        self.county_key = county_key
        self.cfg = county_cfg
        self.county_name = county_cfg["name"]
        self.rate_limiter = rate_limiter
        self.headless = headless
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None

    # ── Playwright lifecycle ────────────────────────────────────────────────────

    async def _start_browser(self, playwright) -> None:
        self._browser = await playwright.chromium.launch(headless=self.headless)
        self._context = await self._browser.new_context(
            user_agent=self.user_agent,
            viewport={"width": 1280, "height": 900},
        )
        self._context.set_default_timeout(30_000)

    async def _new_page(self) -> Page:
        return await self._context.new_page()

    async def _stop_browser(self) -> None:
        if self._context:
            await self._context.close()
        if self._browser:
            await self._browser.close()

    async def _screenshot(self, page: Page, name: str) -> None:
        path = self.screenshot_dir / f"{self.county_key}_{name}_{datetime.now().strftime('%H%M%S')}.png"
        await page.screenshot(path=str(path))
        logger.debug("Screenshot saved: %s", path)

    # ── robots.txt helper ──────────────────────────────────────────────────────

    async def _check_robots(self, url: str) -> bool:
        allowed = await is_allowed(url, self.user_agent)
        if not allowed:
            logger.warning("robots.txt disallows %s — skipping", url)
        return allowed

    # ── Date helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def date_range(days_back: int) -> tuple[str, str]:
        end = date.today()
        start = end - timedelta(days=days_back)
        return start.strftime("%m/%d/%Y"), end.strftime("%m/%d/%Y")

    # ── Public interface ───────────────────────────────────────────────────────

    @abstractmethod
    async def search_probate_cases(self, page: Page, days_back: int) -> list[ProbateCase]:
        """Search the county clerk portal and return raw probate cases."""

    @abstractmethod
    async def fetch_case_detail(self, page: Page, case: ProbateCase) -> ProbateCase:
        """Enrich a case with detail-page data (PR name, attorney, status)."""

    @abstractmethod
    async def match_property(self, page: Page, case: ProbateCase) -> PropertyMatch:
        """Query the county property appraiser and return a best match."""

    async def run(self, days_back: int = 7) -> tuple[list[ProbateCase], list[PropertyMatch]]:
        """Orchestrate a full county scrape. Returns (cases, property_matches)."""
        cases: list[ProbateCase] = []
        matches: list[PropertyMatch] = []

        async with async_playwright() as pw:
            await self._start_browser(pw)
            try:
                page = await self._new_page()

                logger.info("[%s] Searching probate cases (last %d days)", self.county_name, days_back)
                raw_cases = await self.search_probate_cases(page, days_back)
                logger.info("[%s] Found %d case(s)", self.county_name, len(raw_cases))

                for case in raw_cases:
                    try:
                        enriched = await self.fetch_case_detail(page, case)
                        cases.append(enriched)
                    except Exception as exc:
                        logger.warning("[%s] Detail fetch failed for %s: %s", self.county_name, case.case_number, exc)
                        cases.append(case)

                for case in cases:
                    if not case.decedent_name:
                        matches.append(PropertyMatch(case_number=case.case_number))
                        continue
                    try:
                        match = await self.match_property(page, case)
                        matches.append(match)
                    except Exception as exc:
                        logger.warning("[%s] Property match failed for %s: %s", self.county_name, case.case_number, exc)
                        matches.append(PropertyMatch(case_number=case.case_number))
            finally:
                await self._stop_browser()

        return cases, matches
