# Probate Lead Engine — Deployment Guide

## Option A: Local machine (recommended for first run)

```bash
cd dualarch
source .venv/bin/activate
python main.py run
```

### Schedule with cron (runs every weekday at 7 AM)

```bash
crontab -e
```

Add this line (adjust paths):

```cron
0 7 * * 1-5 cd /path/to/dualarch && /path/to/dualarch/.venv/bin/python main.py run >> data/logs/cron.log 2>&1
```

---

## Option B: Linux / Ubuntu VPS (headless)

### 1. Server dependencies

```bash
sudo apt-get update
sudo apt-get install -y python3.11 python3.11-venv python3-pip \
    libnss3 libnspr4 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 \
    libxfixes3 libxrandr2 libgbm1 libasound2
```

### 2. Clone and setup

```bash
git clone https://github.com/goramva/dualarch
cd dualarch
bash setup.sh
```

### 3. Copy credentials

```bash
scp credentials/google_service_account.json user@server:/path/to/dualarch/credentials/
scp .env user@server:/path/to/dualarch/
```

### 4. Schedule with systemd timer (recommended over cron)

Create `/etc/systemd/system/probate-engine.service`:

```ini
[Unit]
Description=Probate Lead Engine
After=network.target

[Service]
Type=oneshot
User=ubuntu
WorkingDirectory=/path/to/dualarch
ExecStart=/path/to/dualarch/.venv/bin/python main.py run
StandardOutput=append:/path/to/dualarch/data/logs/engine.log
StandardError=append:/path/to/dualarch/data/logs/engine.log
```

Create `/etc/systemd/system/probate-engine.timer`:

```ini
[Unit]
Description=Run Probate Engine daily

[Timer]
OnCalendar=Mon-Fri 07:00
Persistent=true

[Install]
WantedBy=timers.target
```

Enable:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now probate-engine.timer
sudo systemctl status probate-engine.timer
```

---

## Option C: GitHub Actions (cloud, free tier)

Create `.github/workflows/probate_engine.yml`:

```yaml
name: Probate Lead Engine

on:
  schedule:
    - cron: '0 12 * * 1-5'   # 7 AM ET (UTC-5)
  workflow_dispatch:           # Allow manual trigger

jobs:
  run:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: pip

      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          playwright install chromium
          playwright install-deps chromium

      - name: Write credentials
        run: |
          mkdir -p credentials data/logs data/screenshots
          echo '${{ secrets.GOOGLE_CREDENTIALS_JSON }}' > credentials/google_service_account.json

      - name: Download SQLite database (optional persistence)
        uses: actions/download-artifact@v4
        with:
          name: probate-db
          path: data/
        continue-on-error: true   # First run won't have an artifact

      - name: Run engine
        env:
          GOOGLE_CREDENTIALS_PATH: credentials/google_service_account.json
          GOOGLE_SHEET_ID: ${{ secrets.GOOGLE_SHEET_ID }}
          GOOGLE_SHEET_TAB: Probate Leads
          SEARCH_DAYS_BACK: 7
          DB_PATH: ./data/probate.db
          PLAYWRIGHT_HEADLESS: 'true'
          LOG_LEVEL: INFO
        run: python main.py run

      - name: Upload SQLite database
        uses: actions/upload-artifact@v4
        if: always()
        with:
          name: probate-db
          path: data/probate.db
          retention-days: 90
```

### GitHub Secrets to configure

| Secret | Value |
|--------|-------|
| `GOOGLE_CREDENTIALS_JSON` | Full contents of your service account JSON file |
| `GOOGLE_SHEET_ID` | Your Google Sheet ID |

---

## Option D: Docker

Create `Dockerfile`:

```dockerfile
FROM python:3.11-slim

# Install Playwright system dependencies
RUN apt-get update && apt-get install -y \
    libnss3 libnspr4 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 \
    libxfixes3 libxrandr2 libgbm1 libasound2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install chromium && playwright install-deps chromium

COPY . .
RUN mkdir -p data/logs data/screenshots credentials

CMD ["python", "main.py", "run"]
```

Build and run:

```bash
docker build -t probate-engine .
docker run --rm \
  -e GOOGLE_SHEET_ID=your-sheet-id \
  -v $(pwd)/credentials:/app/credentials \
  -v $(pwd)/data:/app/data \
  probate-engine
```

---

## Logs and monitoring

```bash
# Tail live log
tail -f data/logs/engine.log

# View database stats
source .venv/bin/activate
python main.py stats

# Check last few runs
sqlite3 data/probate.db "SELECT * FROM run_history ORDER BY run_at DESC LIMIT 10;"
```
