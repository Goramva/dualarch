"""Pasco County, FL — probate clerk + property appraiser connector.

Clerk portal  : https://www.pascoclerk.com  (public case search)
Property PA   : https://www.pascopa.com     (owner name search)

Selector notes
--------------
If the site is redesigned, update the CSS selectors under
counties.pasco in counties_config.yaml — no Python changes needed.
Run `python main.py discover --county pasco` to capture a
screenshot + HTML dump of each page to help identify new selectors.
"""

import logging
import re

from fuzzywuzzy import fuzz
from playwright.async_api import Page, TimeoutError as PWTimeout

from probate_engine.counties.base_connector import BaseCountyConnector, ProbateCase, PropertyMatch

logger = logging.getLogger(__name__)

_CLERK_DOMAIN = "www.pascoclerk.com"
_PA_DOMAIN = "www.pascopa.com"


class PascoConnector(BaseCountyConnector):

    # ── Probate case search ────────────────────────────────────────────────────

    async def search_probate_cases(self, page: Page, days_back: int) -> list[ProbateCase]:
        cfg = self.cfg["clerk"]
        sel = cfg["selectors"]
        start_date, end_date = self.date_range(days_back)

        search_url = cfg["search_url"]
        if not await self._check_robots(search_url):
            return []

        await self.rate_limiter.wait(_CLERK_DOMAIN, cfg["rate_limit_seconds"])
        try:
            await page.goto(search_url, wait_until="networkidle")
        except Exception as exc:
            logger.error("[Pasco] Could not load search page: %s", exc)
            await self._screenshot(page, "clerk_load_error")
            return []

        # Try to set the case-type search mode to "Probate" or equivalent
        try:
            await page.select_option(sel["case_type_select"], label="Probate")
        except Exception:
            try:
                await page.select_option(sel["case_type_select"], value=cfg["case_type_code"])
            except Exception:
                logger.debug("[Pasco] case_type_select not found — trying direct date search")

        # Fill date range
        try:
            await page.fill(sel["date_from"], start_date)
            await page.fill(sel["date_to"], end_date)
        except Exception as exc:
            logger.error("[Pasco] Could not fill date range: %s", exc)
            await self._screenshot(page, "clerk_date_error")
            return []

        await self.rate_limiter.wait(_CLERK_DOMAIN, 1)
        await page.click(sel["submit_btn"])
        try:
            await page.wait_for_selector(sel["results_table"], timeout=20_000)
        except PWTimeout:
            logger.warning("[Pasco] Results table not found — no cases or selector changed")
            await self._screenshot(page, "clerk_no_results")
            return []

        return await self._parse_case_rows(page, sel)

    async def _parse_case_rows(self, page: Page, sel: dict) -> list[ProbateCase]:
        rows = await page.query_selector_all(sel["case_row"])
        cases: list[ProbateCase] = []
        for row in rows:
            try:
                cn_cell = await row.query_selector(sel["case_number_cell"])
                date_cell = await row.query_selector(sel["filing_date_cell"])
                party_cell = await row.query_selector(sel["party_name_cell"])
                if not cn_cell:
                    continue
                case_number = (await cn_cell.inner_text()).strip()
                filing_date = (await date_cell.inner_text()).strip() if date_cell else None
                party_raw = (await party_cell.inner_text()).strip() if party_cell else None
                decedent = _clean_decedent_name(party_raw)
                # Store the detail-page link href for later enrichment
                link_el = await row.query_selector(sel.get("case_detail_link", "td:nth-child(1) a"))
                detail_href = await link_el.get_attribute("href") if link_el else None
                case = ProbateCase(
                    case_number=case_number,
                    county=self.county_name,
                    filing_date=filing_date,
                    decedent_name=decedent,
                )
                case._detail_href = detail_href  # type: ignore[attr-defined]
                cases.append(case)
            except Exception as exc:
                logger.debug("[Pasco] Row parse error: %s", exc)
        return cases

    # ── Case detail ────────────────────────────────────────────────────────────

    async def fetch_case_detail(self, page: Page, case: ProbateCase) -> ProbateCase:
        href = getattr(case, "_detail_href", None)
        if not href:
            return case
        base = self.cfg["clerk"]["base_url"]
        detail_url = href if href.startswith("http") else f"{base}{href}"

        if not await self._check_robots(detail_url):
            return case

        await self.rate_limiter.wait(_CLERK_DOMAIN, self.cfg["clerk"]["rate_limit_seconds"])
        try:
            await page.goto(detail_url, wait_until="networkidle")
        except Exception as exc:
            logger.warning("[Pasco] Detail page load failed for %s: %s", case.case_number, exc)
            return case

        page_text = await page.inner_text("body")
        case.personal_rep = _extract_field(page_text, r"Personal Representative[:\s]+([^\n]+)")
        case.attorney_name = _extract_field(page_text, r"Attorney[:\s]+([^\n]+)")
        case.probate_status = _extract_field(page_text, r"Status[:\s]+([^\n]+)")
        return case

    # ── Property matching ──────────────────────────────────────────────────────

    async def match_property(self, page: Page, case: ProbateCase) -> PropertyMatch:
        cfg = self.cfg["property_appraiser"]
        sel = cfg["selectors"]
        result = PropertyMatch(case_number=case.case_number)

        search_url = cfg["search_url"]
        if not await self._check_robots(search_url):
            return result

        if not case.decedent_name:
            return result

        await self.rate_limiter.wait(_PA_DOMAIN, cfg["rate_limit_seconds"])
        try:
            await page.goto(search_url, wait_until="networkidle")
        except Exception as exc:
            logger.error("[Pasco PA] Could not load search page: %s", exc)
            return result

        try:
            await page.fill(sel["owner_name_input"], _last_name_first(case.decedent_name))
            await page.click(sel["search_btn"])
            await page.wait_for_selector(sel["results_table"], timeout=20_000)
        except PWTimeout:
            logger.debug("[Pasco PA] No property results for %s", case.decedent_name)
            return result
        except Exception as exc:
            logger.warning("[Pasco PA] Search error for %s: %s", case.decedent_name, exc)
            await self._screenshot(page, "pa_search_error")
            return result

        return await self._pick_best_match(page, sel, case)

    async def _pick_best_match(self, page: Page, sel: dict, case: ProbateCase) -> PropertyMatch:
        result = PropertyMatch(case_number=case.case_number)
        cfg = self.cfg["property_appraiser"]
        threshold = self.cfg.get("property_match_threshold", 65)  # fallback

        rows = await page.query_selector_all(f"{sel['results_table']} tr")
        best_score = 0
        for row in rows[1:]:  # skip header
            try:
                owner_el = await row.query_selector(sel["owner_cell"])
                addr_el = await row.query_selector(sel["address_cell"])
                val_el = await row.query_selector(sel["value_cell"])
                parcel_el = await row.query_selector(sel["parcel_link"])

                if not owner_el:
                    continue
                owner_text = (await owner_el.inner_text()).strip()
                score = fuzz.token_set_ratio(
                    case.decedent_name.upper() if case.decedent_name else "",
                    owner_text.upper(),
                )
                if score > best_score and score >= threshold:
                    best_score = score
                    result.property_address = (await addr_el.inner_text()).strip() if addr_el else None
                    result.assessed_value = (await val_el.inner_text()).strip() if val_el else None
                    result.match_confidence = float(score)
                    if parcel_el:
                        result.parcel_id = (await parcel_el.inner_text()).strip()
                        # Follow parcel link to get mailing address
                        result.mailing_address = await self._fetch_mailing_address(
                            page, parcel_el, cfg
                        )
            except Exception as exc:
                logger.debug("[Pasco PA] Row parse error: %s", exc)

        return result

    async def _fetch_mailing_address(self, page: Page, parcel_el, cfg: dict) -> str | None:
        try:
            href = await parcel_el.get_attribute("href")
            if not href:
                return None
            parcel_url = href if href.startswith("http") else f"{cfg['base_url']}{href}"
            await self.rate_limiter.wait(_PA_DOMAIN, cfg["rate_limit_seconds"])
            await page.goto(parcel_url, wait_until="networkidle")
            page_text = await page.inner_text("body")
            mailing = _extract_field(page_text, r"Mailing Address[:\s]+([^\n]+)")
            await page.go_back()
            return mailing
        except Exception as exc:
            logger.debug("[Pasco PA] Mailing address fetch failed: %s", exc)
            return None


# ── Helpers ────────────────────────────────────────────────────────────────────

def _clean_decedent_name(raw: str | None) -> str | None:
    if not raw:
        return None
    # Clerk portals often show "ESTATE OF JOHN DOE" or "DOE, JOHN (DEC)"
    name = re.sub(r"(?i)\bestate\s+of\b", "", raw)
    name = re.sub(r"(?i)\(dec(eased)?\)", "", name)
    name = re.sub(r"(?i)\bthe\s+estate\s+of\b", "", name)
    return " ".join(name.split()).title() or None


def _last_name_first(name: str) -> str:
    """Convert 'John Doe' → 'DOE JOHN' for property appraiser search."""
    parts = name.strip().split()
    if len(parts) >= 2:
        return f"{parts[-1]} {' '.join(parts[:-1])}".upper()
    return name.upper()


def _extract_field(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text, re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        return val if val.lower() not in ("none", "n/a", "") else None
    return None
