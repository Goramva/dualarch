"""Main orchestrator — ties counties, database, scoring, and export together."""

import asyncio
import logging
from datetime import datetime

from probate_engine.config import Config
from probate_engine.database import Database
from probate_engine.lead_scorer import score_lead
from probate_engine.notes_generator import generate_notes
from probate_engine.utils.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class Orchestrator:
    def __init__(self, config: Config, db: Database):
        self.config = config
        self.db = db
        self.rate_limiter = RateLimiter(default_delay=4.0)

    async def run_county(self, county_key: str) -> dict:
        cfg = self.config.counties[county_key]
        county_name = cfg["name"]
        result = {
            "county": county_name,
            "cases_found": 0,
            "new_cases": 0,
            "errors": None,
        }
        try:
            ConnectorClass = self.config.load_connector(county_key)
            connector = ConnectorClass(
                county_key=county_key,
                county_cfg=cfg,
                rate_limiter=self.rate_limiter,
                headless=self.config.headless,
                screenshot_dir=self.config.screenshot_dir,
                user_agent=self.config.user_agent,
            )
            cases, property_matches = await connector.run(self.config.search_days_back)
            result["cases_found"] = len(cases)

            pm_by_case = {m.case_number: m for m in property_matches}

            for case in cases:
                case_dict = case.to_dict()
                is_new = self.db.upsert_case(case_dict)
                if not is_new:
                    continue
                result["new_cases"] += 1

                pm = pm_by_case.get(case.case_number)
                pm_dict = pm.to_dict() if pm else {"case_number": case.case_number}
                if pm and pm.property_address:
                    self.db.upsert_property_match(pm_dict)

                lead_score = score_lead(
                    case_dict,
                    pm_dict if pm else None,
                    self.config.lead_a_max_days,
                )
                notes = generate_notes(case_dict, pm_dict if pm else None, lead_score)
                self.db.upsert_lead({"case_number": case.case_number, "lead_score": lead_score, "notes": notes})

        except Exception as exc:
            logger.error("[%s] Run failed: %s", county_name, exc, exc_info=True)
            result["errors"] = str(exc)

        self.db.record_run(
            county=result["county"],
            cases_found=result["cases_found"],
            new_cases=result["new_cases"],
            exported=0,
            errors=result["errors"],
        )
        return result

    async def run_all(self) -> list[dict]:
        enabled = self.config.enabled_counties()
        if not enabled:
            logger.warning("No counties are enabled — check counties_config.yaml")
            return []

        sem = asyncio.Semaphore(self.config.max_concurrent_counties)

        async def bounded_run(key: str) -> dict:
            async with sem:
                return await self.run_county(key)

        results = await asyncio.gather(*[bounded_run(k) for k in enabled], return_exceptions=False)
        return list(results)

    def export_to_sheets(self) -> int:
        from pathlib import Path
        from probate_engine.sheets_exporter import SheetsExporter

        creds = self.config.google_credentials_path
        sheet_id = self.config.google_sheet_id
        if not creds or not sheet_id:
            logger.warning("Sheets export skipped — credentials or sheet ID not configured")
            return 0
        if not Path(creds).exists():
            logger.error("Google credentials file not found: %s", creds)
            return 0

        leads = self.db.get_unexported_leads()
        if not leads:
            logger.info("No unexported leads — nothing to export")
            return 0

        exporter = SheetsExporter(creds, sheet_id, self.config.google_sheet_tab)
        count = exporter.export(leads)
        self.db.mark_exported([l["case_number"] for l in leads])
        self.db.record_run(
            county="ALL",
            cases_found=0,
            new_cases=0,
            exported=count,
        )
        return count
