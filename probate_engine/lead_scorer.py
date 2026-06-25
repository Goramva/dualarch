"""Lead scoring — assigns A / B / C tier to each probate case."""

import logging
from datetime import date, datetime

logger = logging.getLogger(__name__)


def _parse_date(date_str: str | None) -> date | None:
    if not date_str:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    return None


def score_lead(case: dict, property_match: dict | None, lead_a_max_days: int = 30) -> str:
    """
    A — filed ≤ lead_a_max_days ago, property matched, mailing ≠ property, personal rep found
    B — property matched or filing within threshold but not all A criteria met
    C — no property match found
    """
    has_property = bool(property_match and property_match.get("property_address"))
    has_pr = bool(case.get("personal_rep"))

    mailing = (property_match or {}).get("mailing_address", "")
    prop_addr = (property_match or {}).get("property_address", "")
    mailing_differs = bool(mailing and prop_addr and mailing.strip().lower() != prop_addr.strip().lower())

    filing_date = _parse_date(case.get("filing_date"))
    if filing_date:
        days_old = (date.today() - filing_date).days
        recent = days_old <= lead_a_max_days
    else:
        days_old = None
        recent = False

    if not has_property:
        score = "C"
    elif recent and mailing_differs and has_pr:
        score = "A"
    else:
        score = "B"

    logger.debug(
        "Scored %s → %s (property=%s, recent=%s, mailing_differs=%s, pr=%s)",
        case.get("case_number"), score, has_property, recent, mailing_differs, has_pr,
    )
    return score
