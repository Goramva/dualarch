"""Configuration loader — reads .env and counties_config.yaml."""

import importlib
import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class Config:
    def __init__(self, counties_config_path: str | None = None):
        path = counties_config_path or os.getenv("COUNTIES_CONFIG_PATH", "counties_config.yaml")
        with open(path) as f:
            raw = yaml.safe_load(f)

        self.counties: dict = raw.get("counties", {})
        self.global_cfg: dict = raw.get("global", {})

        self.google_credentials_path: str = os.getenv("GOOGLE_CREDENTIALS_PATH", "")
        self.google_sheet_id: str = os.getenv("GOOGLE_SHEET_ID", "")
        self.google_sheet_tab: str = os.getenv("GOOGLE_SHEET_TAB", "Probate Leads")

        self.search_days_back: int = int(os.getenv("SEARCH_DAYS_BACK", self.global_cfg.get("default_search_days", 7)))
        self.db_path: str = os.getenv("DB_PATH", "./data/probate.db")
        self.headless: bool = os.getenv("PLAYWRIGHT_HEADLESS", "true").lower() == "true"
        self.screenshot_dir: str = os.getenv("SCREENSHOT_DIR", "./data/screenshots")
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO")
        self.log_file: str | None = os.getenv("LOG_FILE")

        self.property_match_threshold: int = self.global_cfg.get("property_match_threshold", 65)
        self.lead_a_max_days: int = self.global_cfg.get("lead_a_max_days", 30)
        self.max_concurrent_counties: int = self.global_cfg.get("max_concurrent_counties", 2)
        self.user_agent: str = self.global_cfg.get("user_agent", "ProbateLeadEngine/1.0")

    def enabled_counties(self) -> list[str]:
        return [k for k, v in self.counties.items() if v.get("enabled", False)]

    def load_connector(self, county_key: str):
        """Dynamically import and return a county connector class."""
        cfg = self.counties[county_key]
        module = importlib.import_module(cfg["connector_module"])
        cls = getattr(module, cfg["connector_class"])
        return cls

    def validate(self) -> list[str]:
        """Return a list of configuration warnings."""
        warnings = []
        if not self.google_credentials_path:
            warnings.append("GOOGLE_CREDENTIALS_PATH not set — Sheets export disabled")
        elif not Path(self.google_credentials_path).exists():
            warnings.append(f"Google credentials file not found: {self.google_credentials_path}")
        if not self.google_sheet_id:
            warnings.append("GOOGLE_SHEET_ID not set — Sheets export disabled")
        if not self.enabled_counties():
            warnings.append("No counties enabled in counties_config.yaml")
        return warnings
