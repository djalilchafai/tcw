#!/bin/sh
# Usage: tcw-cron.sh /path/to/website-root [--offline]
set -eu

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ] || { [ "$#" -eq 2 ] && [ "$2" != "--offline" ]; }; then
    echo "Usage: $0 SITE_ROOT [--offline]" >&2
    exit 2
fi

app=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
site=$(CDPATH= cd -- "$1" && pwd -P)
htdocs=$(CDPATH= cd -- "$site/htdocs" && pwd -P)
private=$(CDPATH= cd -- "$site/tcw-private" && pwd -P)

case "$private/" in
    "$htdocs/"*) echo "TCW private directory must be outside htdocs." >&2; exit 1 ;;
esac
case "$htdocs/" in
    "$private/"*) echo "TCW htdocs directory must be outside private storage." >&2; exit 1 ;;
esac
if [ -L "$htdocs/tcw" ]; then
    echo "TCW public output directory cannot be a symbolic link." >&2
    exit 1
fi

offline=${2-}
printf 'TCW refresh %s\n' "$(date --iso-8601=seconds)"
status=0
if [ "$offline" = "--offline" ]; then
    /usr/bin/python3 "$app/tcw.py" public --offline --output "$htdocs/tcw/index.html" || status=1
    /usr/bin/python3 "$app/tcw.py" personal --config "$private/settings.json" --state-dir "$private" || status=1
else
    /usr/bin/python3 "$app/tcw.py" public --output "$htdocs/tcw/index.html" || status=1
    /usr/bin/python3 "$app/tcw.py" personal --refresh --config "$private/settings.json" --state-dir "$private" || status=1
fi
exit "$status"
