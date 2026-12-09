#!/bin/sh
# Builds docs/slides/relay-slides.pdf from deck.html with headless Chrome (16:9, one slide per page).
set -e
cd "$(dirname "$0")"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
python3 figures/make_figures.py
"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer --print-to-pdf=relay-slides.pdf "file://$PWD/deck.html" 2>/dev/null
echo "wrote docs/slides/relay-slides.pdf"
