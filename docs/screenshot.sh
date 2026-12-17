#!/bin/sh
# Regenerate docs/screenshot.png from the fictional example (needs Chromium or Chrome).
set -eu
app=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
browser=$(command -v chromium || command -v chromium-browser || command -v google-chrome)
install -d -m 0700 "$work/tcw-private"
install -m 0600 "$app/settings.example.json" "$work/tcw-private/settings.json"
"$app/tcw-cron.sh" "$work/tcw-private" --offline >/dev/null
"$browser" --headless=new --disable-gpu --hide-scrollbars --window-size=1200,820 \
  --virtual-time-budget=8000 --screenshot="$app/docs/screenshot.png" "file://$work/htdocs/tcw/index.html" 2>/dev/null
echo "$app/docs/screenshot.png"
