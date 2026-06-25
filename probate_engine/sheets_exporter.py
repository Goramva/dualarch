"""Google Sheets exporter — appends new leads to the configured spreadsheet."""

import logging
from datetime import datetime

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

HEADER_ROW = [
    "County",
    "Filing Date",
    "Case Number",
    "Decedent",
    "Personal Representative",
    "Attorney",
    "Probate Status",
    "Property Address",
    "Mailing Address",
    "Parcel ID",
    "Assessed Value",
    "Lead Score",
    "Notes",
    "Exported At",
]


def _lead_to_row(lead: dict) -> list:
    return [
        lead.get("county", ""),
        lead.get("filing_date", ""),
        lead.get("case_number", ""),
        lead.get("decedent_name", ""),
        lead.get("personal_rep", ""),
        lead.get("attorney_name", ""),
        lead.get("probate_status", ""),
        lead.get("property_address", ""),
        lead.get("mailing_address", ""),
        lead.get("parcel_id", ""),
        lead.get("assessed_value", ""),
        lead.get("lead_score", ""),
        lead.get("notes", ""),
        datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
    ]


class SheetsExporter:
    def __init__(self, credentials_path: str, sheet_id: str, tab_name: str = "Probate Leads"):
        self.sheet_id = sheet_id
        self.tab_name = tab_name
        self._service = self._build_service(credentials_path)

    def _build_service(self, credentials_path: str):
        creds = Credentials.from_service_account_file(credentials_path, scopes=SCOPES)
        return build("sheets", "v4", credentials=creds, cache_discovery=False)

    def _sheet(self):
        return self._service.spreadsheets()

    def _ensure_tab(self) -> None:
        """Create the worksheet tab if it doesn't exist yet."""
        meta = self._sheet().get(spreadsheetId=self.sheet_id).execute()
        existing = [s["properties"]["title"] for s in meta.get("sheets", [])]
        if self.tab_name not in existing:
            body = {"requests": [{"addSheet": {"properties": {"title": self.tab_name}}}]}
            self._sheet().batchUpdate(spreadsheetId=self.sheet_id, body=body).execute()
            logger.info("Created worksheet tab '%s'", self.tab_name)

    def _ensure_header(self) -> None:
        """Write header row if A1 is empty."""
        range_name = f"'{self.tab_name}'!A1:Z1"
        resp = self._sheet().values().get(
            spreadsheetId=self.sheet_id, range=range_name
        ).execute()
        if not resp.get("values"):
            self._sheet().values().update(
                spreadsheetId=self.sheet_id,
                range=range_name,
                valueInputOption="RAW",
                body={"values": [HEADER_ROW]},
            ).execute()
            logger.info("Wrote header row to '%s'", self.tab_name)

    def _next_empty_row(self) -> int:
        range_name = f"'{self.tab_name}'!A:A"
        resp = self._sheet().values().get(
            spreadsheetId=self.sheet_id, range=range_name
        ).execute()
        return len(resp.get("values", [])) + 1

    def export(self, leads: list[dict]) -> int:
        """Append leads to the sheet. Returns the number of rows written."""
        if not leads:
            return 0
        try:
            self._ensure_tab()
            self._ensure_header()
            next_row = self._next_empty_row()
            rows = [_lead_to_row(lead) for lead in leads]
            range_name = f"'{self.tab_name}'!A{next_row}"
            self._sheet().values().append(
                spreadsheetId=self.sheet_id,
                range=range_name,
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": rows},
            ).execute()
            logger.info("Exported %d leads to Google Sheets", len(rows))
            return len(rows)
        except HttpError as exc:
            logger.error("Google Sheets API error: %s", exc)
            raise
