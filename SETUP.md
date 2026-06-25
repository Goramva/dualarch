# Probate Lead Engine — Setup Guide

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.11+ | `python3 --version` |
| Google Cloud account | For Sheets API |
| Chromium / Playwright | Installed automatically |

---

## 1. Clone and install

```bash
git clone https://github.com/goramva/dualarch
cd dualarch
bash setup.sh
source .venv/bin/activate
```

---

## 2. Google Sheets API credentials

### 2a. Create a service account

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Create a project (or reuse an existing one)
3. Enable the **Google Sheets API**:
   - APIs & Services → Library → search "Google Sheets API" → Enable
4. Create a service account:
   - IAM & Admin → Service Accounts → Create
   - Name: `probate-engine`
   - Role: **Editor** (or Project > Editor)
5. Create a JSON key:
   - Click the service account → Keys → Add Key → JSON
   - Download the file

### 2b. Place the credentials file

```bash
mv ~/Downloads/your-key.json credentials/google_service_account.json
```

### 2c. Create the Google Sheet

1. Create a new Google Sheet at [sheets.google.com](https://sheets.google.com)
2. Copy the Sheet ID from the URL:
   `https://docs.google.com/spreadsheets/d/`**`THIS_IS_THE_ID`**`/edit`
3. Share the sheet with your service account email (shown in credentials JSON as `client_email`)
   - Click Share → paste the email → Editor access

---

## 3. Configure `.env`

```bash
# Edit .env
GOOGLE_CREDENTIALS_PATH=credentials/google_service_account.json
GOOGLE_SHEET_ID=paste-your-sheet-id-here
GOOGLE_SHEET_TAB=Probate Leads
SEARCH_DAYS_BACK=7
DB_PATH=./data/probate.db
PLAYWRIGHT_HEADLESS=true
LOG_LEVEL=INFO
```

---

## 4. Verify county selectors (IMPORTANT)

County clerk and property appraiser websites change over time. Always verify
the CSS selectors before your first production run.

```bash
# Opens a visible browser window; saves screenshots and HTML to data/screenshots/discover/
python main.py discover --county pasco
python main.py discover --county hernando
```

Open the saved HTML files in a browser's dev tools and find the correct
selectors, then update `counties_config.yaml` accordingly.

---

## 5. First run

```bash
# Run all counties and export
python main.py run

# Dry run (scrape only, skip export)
python main.py run --no-export

# Single county
python main.py run --county pasco

# View database summary
python main.py stats

# View all leads
python main.py leads

# View only A-tier leads
python main.py leads --score A
```

---

## Adding a new county

1. Add an entry to `counties_config.yaml` following the `pasco` template
2. Create `probate_engine/counties/<county_key>.py` using `pasco.py` as a template
3. Run `python main.py discover --county <county_key>` to verify selectors
4. Enable the county: `enabled: true` in the YAML
5. Run: `python main.py run --county <county_key>`

No other files need to change.

---

## Selector debugging

When a clerk website updates and scraping breaks:

1. Run `python main.py discover --county <key>` — captures page HTML + screenshot
2. Open `data/screenshots/discover/<county>/<page>.html` in a text editor
3. Find the correct CSS selectors for search form inputs and results table
4. Update `counties_config.yaml` — no Python changes needed
5. Re-run to verify

---

## Compliance notes

- The engine checks `robots.txt` before scraping each URL
- Rate limiting is enforced per domain (default 4 seconds between requests)
- Only publicly available information is collected
- No authentication bypass, CAPTCHA solving, or access controls are circumvented
- Scraped data is stored locally in SQLite; nothing is shared externally except
  the Google Sheet you configure
