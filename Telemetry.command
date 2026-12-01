#!/bin/bash
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Create the project Python environment first. See docs/setup.md."
  read -r -p "Press Enter to close. "
  exit 1
fi
exec .venv/bin/python scripts/telemetry-gui.py
