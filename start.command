#!/bin/bash
# Starts Photo Curator on macOS or Linux and opens it in your browser.
# Mac: double-click this file. Linux: ./start.command  (or: bash start.command)
cd "$(dirname "$0")" || exit 1
export HF_HUB_DISABLE_SYMLINKS_WARNING=1
if [ ! -x .venv/bin/python ]; then
  echo "  Run setup.command first."
  if [ -t 0 ]; then read -r -p "  Press Return to close this window. " _; fi
  exit 1
fi
.venv/bin/python -m photocurator "$@"
status=$?
if [ "$status" -ne 0 ] && [ -t 0 ]; then read -r -p "  Press Return to close this window. " _; fi
exit "$status"
