"""SQLite persistence layer — deduplication, caching, and run history."""

import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def _dict_row_factory(cursor, row):
    return {col[0]: row[i] for i, col in enumerate(cursor.description)}


class Database:
    def __init__(self, db_path: str = "./data/probate.db"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._init_schema()

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = _dict_row_factory
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self):
        with self._conn() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS probate_cases (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number     TEXT    NOT NULL UNIQUE,
                    county          TEXT    NOT NULL,
                    filing_date     TEXT,
                    decedent_name   TEXT,
                    personal_rep    TEXT,
                    attorney_name   TEXT,
                    probate_status  TEXT,
                    created_at      TEXT    NOT NULL,
                    updated_at      TEXT    NOT NULL
                );

                CREATE TABLE IF NOT EXISTS property_matches (
                    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number             TEXT    NOT NULL REFERENCES probate_cases(case_number),
                    property_address        TEXT,
                    mailing_address         TEXT,
                    parcel_id               TEXT,
                    assessed_value          TEXT,
                    match_confidence        REAL    DEFAULT 0,
                    created_at              TEXT    NOT NULL
                );

                CREATE TABLE IF NOT EXISTS leads (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_number     TEXT    NOT NULL UNIQUE REFERENCES probate_cases(case_number),
                    lead_score      TEXT,
                    notes           TEXT,
                    exported_at     TEXT,
                    created_at      TEXT    NOT NULL,
                    updated_at      TEXT    NOT NULL
                );

                CREATE TABLE IF NOT EXISTS run_history (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at          TEXT    NOT NULL,
                    county          TEXT    NOT NULL,
                    cases_found     INTEGER DEFAULT 0,
                    new_cases       INTEGER DEFAULT 0,
                    exported        INTEGER DEFAULT 0,
                    errors          TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_cases_county    ON probate_cases(county);
                CREATE INDEX IF NOT EXISTS idx_cases_filing    ON probate_cases(filing_date);
                CREATE INDEX IF NOT EXISTS idx_leads_score     ON leads(lead_score);
                CREATE INDEX IF NOT EXISTS idx_pm_case         ON property_matches(case_number);
            """)

    # ── Cases ──────────────────────────────────────────────────────────────────

    def case_exists(self, case_number: str) -> bool:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT 1 FROM probate_cases WHERE case_number = ?", (case_number,)
            ).fetchone()
            return row is not None

    def upsert_case(self, case: dict) -> bool:
        """Insert case; skip if duplicate. Returns True if new."""
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            try:
                conn.execute(
                    """
                    INSERT INTO probate_cases
                        (case_number, county, filing_date, decedent_name,
                         personal_rep, attorney_name, probate_status, created_at, updated_at)
                    VALUES (:case_number, :county, :filing_date, :decedent_name,
                            :personal_rep, :attorney_name, :probate_status, :now, :now)
                    """,
                    {**case, "now": now},
                )
                return True
            except sqlite3.IntegrityError:
                return False

    def get_case(self, case_number: str) -> dict | None:
        with self._conn() as conn:
            return conn.execute(
                "SELECT * FROM probate_cases WHERE case_number = ?", (case_number,)
            ).fetchone()

    def get_all_cases(self, county: str | None = None) -> list[dict]:
        with self._conn() as conn:
            if county:
                return conn.execute(
                    "SELECT * FROM probate_cases WHERE county = ? ORDER BY filing_date DESC", (county,)
                ).fetchall()
            return conn.execute(
                "SELECT * FROM probate_cases ORDER BY filing_date DESC"
            ).fetchall()

    # ── Property matches ───────────────────────────────────────────────────────

    def upsert_property_match(self, match: dict) -> None:
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute("DELETE FROM property_matches WHERE case_number = ?", (match["case_number"],))
            conn.execute(
                """
                INSERT INTO property_matches
                    (case_number, property_address, mailing_address, parcel_id,
                     assessed_value, match_confidence, created_at)
                VALUES (:case_number, :property_address, :mailing_address, :parcel_id,
                        :assessed_value, :match_confidence, :now)
                """,
                {**match, "now": now},
            )

    def get_property_match(self, case_number: str) -> dict | None:
        with self._conn() as conn:
            return conn.execute(
                "SELECT * FROM property_matches WHERE case_number = ?", (case_number,)
            ).fetchone()

    # ── Leads ──────────────────────────────────────────────────────────────────

    def upsert_lead(self, lead: dict) -> None:
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO leads (case_number, lead_score, notes, created_at, updated_at)
                VALUES (:case_number, :lead_score, :notes, :now, :now)
                ON CONFLICT(case_number) DO UPDATE SET
                    lead_score = excluded.lead_score,
                    notes      = excluded.notes,
                    updated_at = excluded.updated_at
                """,
                {**lead, "now": now},
            )

    def mark_exported(self, case_numbers: list[str]) -> None:
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.executemany(
                "UPDATE leads SET exported_at = ? WHERE case_number = ?",
                [(now, cn) for cn in case_numbers],
            )

    def get_unexported_leads(self) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                """
                SELECT pc.*, pm.property_address, pm.mailing_address, pm.parcel_id,
                       pm.assessed_value, pm.match_confidence,
                       l.lead_score, l.notes
                FROM   leads l
                JOIN   probate_cases pc ON pc.case_number = l.case_number
                LEFT JOIN property_matches pm ON pm.case_number = l.case_number
                WHERE  l.exported_at IS NULL
                ORDER  BY l.lead_score, pc.filing_date DESC
                """
            ).fetchall()

    def get_all_leads(self) -> list[dict]:
        with self._conn() as conn:
            return conn.execute(
                """
                SELECT pc.*, pm.property_address, pm.mailing_address, pm.parcel_id,
                       pm.assessed_value, pm.match_confidence,
                       l.lead_score, l.notes, l.exported_at
                FROM   leads l
                JOIN   probate_cases pc ON pc.case_number = l.case_number
                LEFT JOIN property_matches pm ON pm.case_number = l.case_number
                ORDER  BY l.lead_score, pc.filing_date DESC
                """
            ).fetchall()

    # ── Run history ────────────────────────────────────────────────────────────

    def record_run(self, county: str, cases_found: int, new_cases: int,
                   exported: int, errors: str | None = None) -> None:
        now = datetime.utcnow().isoformat()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO run_history (run_at, county, cases_found, new_cases, exported, errors)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, county, cases_found, new_cases, exported, errors),
            )

    def stats(self) -> dict:
        with self._conn() as conn:
            total = conn.execute("SELECT COUNT(*) as n FROM probate_cases").fetchone()["n"]
            by_county = conn.execute(
                "SELECT county, COUNT(*) as n FROM probate_cases GROUP BY county"
            ).fetchall()
            by_score = conn.execute(
                "SELECT lead_score, COUNT(*) as n FROM leads GROUP BY lead_score"
            ).fetchall()
            unexported = conn.execute(
                "SELECT COUNT(*) as n FROM leads WHERE exported_at IS NULL"
            ).fetchone()["n"]
            return {
                "total_cases": total,
                "by_county": {r["county"]: r["n"] for r in by_county},
                "by_score": {r["lead_score"]: r["n"] for r in by_score},
                "unexported_leads": unexported,
            }
