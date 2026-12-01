#!/bin/bash
# Double-click this file to start Shorts Studio.
# The first time, it sets up the app's private Python folder (.venv), which takes a minute.
# Later, it installs packages again only when requirements.txt has changed.
cd "$(dirname "$0")" || exit 1

if [ ! -x .venv/bin/python ]; then
  echo "First-time setup: installing Shorts Studio's packages..."
  python3.12 -m venv .venv || { echo "Could not find python3.12. Install it with: brew install python@3.12"; exit 1; }
  .venv/bin/pip install --quiet --upgrade pip
fi

if ! cmp -s requirements.txt .venv/installed-requirements.txt; then
  echo "Installing Shorts Studio's packages..."
  .venv/bin/pip install --quiet -r requirements.txt || { echo "Package install failed."; exit 1; }
  cp requirements.txt .venv/installed-requirements.txt
fi

exec .venv/bin/python -m app.main "$@"
