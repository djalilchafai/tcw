#!/bin/sh
# Usage: tcw-cron.sh --config /path/to/tcw-private/settings.json
set -eu
app=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
printf 'TCW refresh %s\n' "$(date --iso-8601=seconds)"
exec /usr/bin/python3 "$app/tcw.py" site "$@"
