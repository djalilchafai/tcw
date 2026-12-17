#!/bin/sh
# Usage: tcw-cron.sh /absolute/path/to/tcw-private [tcw.py site options]
# Reads tcw-private/settings.json and publishes to its output_dir.
set -eu
app=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
private=${1:?usage: tcw-cron.sh PRIVATE_DIR [tcw.py site options]}
shift
printf 'TCW refresh %s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')"
exec "${PYTHON:-/usr/bin/python3}" "$app/tcw.py" site --config "$private/settings.json" "$@"
