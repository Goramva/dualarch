#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
# Probate Lead Engine — one-time local setup
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail

echo "==> Checking Python version (3.11+ required)"
python3 --version

echo "==> Creating virtual environment"
python3 -m venv .venv

echo "==> Activating virtual environment"
# shellcheck disable=SC1091
source .venv/bin/activate

echo "==> Installing Python dependencies"
pip install --upgrade pip
pip install -r requirements.txt

echo "==> Installing Playwright browser (Chromium)"
playwright install chromium
playwright install-deps chromium

echo "==> Creating data directories"
mkdir -p data/screenshots data/logs credentials

echo "==> Copying environment template"
if [ ! -f .env ]; then
    cp .env.template .env
    echo "     Created .env — edit it now to add your credentials"
else
    echo "     .env already exists — skipping"
fi

echo ""
echo "✓  Setup complete!"
echo ""
echo "Next steps:"
echo "  1. Edit .env with your Google credentials path and Sheet ID"
echo "  2. Place your Google service-account JSON in credentials/"
echo "  3. Activate the venv:  source .venv/bin/activate"
echo "  4. Run a discovery to verify selectors:"
echo "       python main.py discover --county pasco"
echo "  5. Run the engine:"
echo "       python main.py run"
