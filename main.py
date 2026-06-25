#!/usr/bin/env python3
"""Probate Lead Engine — CLI entry point.

Usage examples
--------------
  python main.py run                    # Scrape all enabled counties and export
  python main.py run --county pasco     # Single county
  python main.py run --no-export        # Scrape only, skip Sheets export
  python main.py export                 # Export unexported leads to Sheets
  python main.py stats                  # Show database summary dashboard
  python main.py leads                  # Print all leads to terminal
  python main.py leads --score A        # Filter by lead score
  python main.py discover --county pasco  # Capture page HTML + screenshot for selector debugging
"""

import argparse
import asyncio
import logging
import sys
from datetime import datetime
from pathlib import Path


def _setup_logging(level: str, log_file: str | None) -> None:
    handlers = [logging.StreamHandler(sys.stdout)]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file))
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    # Suppress noisy third-party loggers
    for noisy in ("playwright", "urllib3", "googleapiclient", "google"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _load_engine():
    from probate_engine.config import Config
    from probate_engine.database import Database
    from probate_engine.orchestrator import Orchestrator

    cfg = Config()
    db = Database(cfg.db_path)
    return cfg, db, Orchestrator(cfg, db)


# ── Subcommands ────────────────────────────────────────────────────────────────

def cmd_run(args) -> int:
    from probate_engine import dashboard
    cfg, db, orchestrator = _load_engine()

    warnings = cfg.validate()
    for w in warnings:
        dashboard.print_warning(w)

    counties = [args.county] if args.county else None
    if counties:
        invalid = [c for c in counties if c not in cfg.counties]
        if invalid:
            dashboard.print_error(f"Unknown county key(s): {', '.join(invalid)}")
            dashboard.print_info(f"Available: {', '.join(cfg.counties)}")
            return 1

    if counties:
        original_enabled = {k: v for k, v in cfg.counties.items()}
        for k in list(cfg.counties.keys()):
            cfg.counties[k]["enabled"] = k in counties

    start = datetime.now()
    dashboard.print_info(f"Starting scrape — {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    results = asyncio.run(orchestrator.run_all())
    end = datetime.now()

    dashboard.render_run_summary(results, 0, start, end)

    exported = 0
    if not args.no_export:
        dashboard.print_info("Exporting to Google Sheets…")
        exported = orchestrator.export_to_sheets()
        if exported:
            dashboard.print_success(f"Exported {exported} lead(s) to Sheets")
        else:
            dashboard.print_info("No new leads to export")

    dashboard.render_stats(db.stats())
    return 0


def cmd_export(args) -> int:
    from probate_engine import dashboard
    cfg, db, orchestrator = _load_engine()
    warnings = cfg.validate()
    for w in warnings:
        dashboard.print_warning(w)
    count = orchestrator.export_to_sheets()
    if count:
        dashboard.print_success(f"Exported {count} lead(s) to Google Sheets")
    else:
        dashboard.print_info("No unexported leads found")
    return 0


def cmd_stats(args) -> int:
    from probate_engine import dashboard
    cfg, db, _ = _load_engine()
    dashboard.render_stats(db.stats())
    return 0


def cmd_leads(args) -> int:
    from probate_engine import dashboard
    cfg, db, _ = _load_engine()
    leads = db.get_all_leads()
    if args.score:
        leads = [l for l in leads if l.get("lead_score") == args.score.upper()]
    title = f"All Leads" if not args.score else f"{args.score.upper()} Leads"
    dashboard.render_leads_table(leads, title)
    return 0


async def _discover(county_key: str, cfg, screenshot_dir: str) -> None:
    """Navigate to each county URL and dump HTML + screenshot for selector debugging."""
    import json
    from pathlib import Path
    from playwright.async_api import async_playwright
    from probate_engine.utils.rate_limiter import RateLimiter

    out_dir = Path(screenshot_dir) / "discover" / county_key
    out_dir.mkdir(parents=True, exist_ok=True)
    county_cfg = cfg.counties[county_key]
    urls = {
        "clerk_search": county_cfg["clerk"]["search_url"],
        "pa_search": county_cfg["property_appraiser"]["search_url"],
    }

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=False)
        ctx = await browser.new_context(user_agent=cfg.user_agent, viewport={"width": 1280, "height": 900})
        rl = RateLimiter(5)
        for name, url in urls.items():
            page = await ctx.new_page()
            print(f"  → {name}: {url}")
            await rl.wait(name, 5)
            try:
                await page.goto(url, wait_until="networkidle", timeout=30_000)
                await page.screenshot(path=str(out_dir / f"{name}.png"))
                html = await page.content()
                (out_dir / f"{name}.html").write_text(html)
                print(f"     Saved screenshot and HTML to {out_dir}")
            except Exception as exc:
                print(f"     ERROR: {exc}")
            await page.close()
        await ctx.close()
        await browser.close()


def cmd_discover(args) -> int:
    from probate_engine import dashboard
    cfg, db, _ = _load_engine()
    county = args.county
    if county not in cfg.counties:
        dashboard.print_error(f"Unknown county: {county}")
        return 1
    dashboard.print_info(f"Discovery mode for {county} — browser will open visibly")
    asyncio.run(_discover(county, cfg, cfg.screenshot_dir))
    dashboard.print_success(f"Done — check {cfg.screenshot_dir}/discover/{county}/")
    return 0


# ── Argument parser ────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="probate-engine",
        description="Probate Lead Engine — automated probate discovery for real estate wholesaling",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Scrape counties and export leads")
    run_p.add_argument("--county", help="Limit to a single county key (e.g. pasco)")
    run_p.add_argument("--no-export", action="store_true", help="Skip Google Sheets export")
    run_p.set_defaults(func=cmd_run)

    exp_p = sub.add_parser("export", help="Export pending leads to Google Sheets")
    exp_p.set_defaults(func=cmd_export)

    stats_p = sub.add_parser("stats", help="Print database summary dashboard")
    stats_p.set_defaults(func=cmd_stats)

    leads_p = sub.add_parser("leads", help="Print leads table")
    leads_p.add_argument("--score", help="Filter by score: A, B, or C")
    leads_p.set_defaults(func=cmd_leads)

    disc_p = sub.add_parser("discover", help="Open browser and dump page HTML for selector debugging")
    disc_p.add_argument("--county", required=True, help="County key (e.g. pasco)")
    disc_p.set_defaults(func=cmd_discover)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    # Bootstrap logging before loading config so early errors are visible
    from probate_engine.config import Config
    try:
        _cfg = Config()
        _setup_logging(_cfg.log_level, _cfg.log_file)
    except Exception:
        _setup_logging("INFO", None)

    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
