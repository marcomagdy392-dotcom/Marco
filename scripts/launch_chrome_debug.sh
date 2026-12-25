#!/usr/bin/env bash
# Launch Chrome/Chromium with remote debugging enabled on port 9222 (macOS / Linux)
set -euo pipefail

PORT="${1:-9222}"

if [[ "$OSTYPE" == "darwin"* ]]; then
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
    --remote-debugging-port="$PORT" >/dev/null 2>&1 &
else
  CHROME_BIN="$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)"
  if [[ -z "$CHROME_BIN" ]]; then
    echo "Could not find google-chrome or chromium on PATH." >&2
    exit 1
  fi
  "$CHROME_BIN" --remote-debugging-port="$PORT" >/dev/null 2>&1 &
fi

echo "Started Chrome with remote debugging on http://127.0.0.1:${PORT}"
