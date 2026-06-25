"""Auto-generate concise acquisition notes for each lead."""

from datetime import date, datetime


def _parse_date(date_str: str | None) -> date | None:
    if not date_str:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt).date()
        except ValueError:
            continue
    return None


def generate_notes(case: dict, property_match: dict | None, lead_score: str) -> str:
    parts: list[str] = []

    filing_date = _parse_date(case.get("filing_date"))
    if filing_date:
        days_old = (date.today() - filing_date).days
        if days_old <= 7:
            parts.append(f"Fresh filing ({days_old}d old) — act quickly.")
        elif days_old <= 30:
            parts.append(f"Recent filing ({days_old}d old).")
        else:
            parts.append(f"Older filing ({days_old}d ago).")
    else:
        parts.append("Filing date unknown.")

    if property_match and property_match.get("property_address"):
        conf = property_match.get("match_confidence", 0)
        parts.append(f"Property matched ({conf:.0f}% confidence): {property_match['property_address']}.")
        mailing = property_match.get("mailing_address", "")
        prop = property_match.get("property_address", "")
        if mailing and mailing.strip().lower() != prop.strip().lower():
            parts.append(f"Mail goes to {mailing} — possible absentee heir.")
        val = property_match.get("assessed_value")
        if val:
            parts.append(f"Assessed value: {val}.")
    else:
        parts.append("No property match found — skip-trace required.")

    pr = case.get("personal_rep")
    if pr:
        parts.append(f"Personal representative: {pr}.")
    else:
        parts.append("No personal representative identified yet.")

    atty = case.get("attorney_name")
    if atty:
        parts.append(f"Attorney: {atty}.")

    priority_map = {"A": "HIGH priority — contact PR immediately.", "B": "MEDIUM priority.", "C": "LOW priority — needs property research first."}
    parts.append(priority_map.get(lead_score, ""))

    return " ".join(p for p in parts if p)
