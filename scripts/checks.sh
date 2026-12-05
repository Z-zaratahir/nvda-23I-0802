#!/usr/bin/env bash
# data section checks; usage: scripts/checks.sh path/to/all_stocks.csv
set -u
export PYTHONPATH=src
run() { echo "\$ $*"; "$@" 2>&1; echo "exit=$?"; }
run ruff check .
run pytest
run python scripts/extract_nvda.py "$1" data/nvda.csv --check
run sha256sum "$1"
run python -m nvda.validate data/nvda.csv
