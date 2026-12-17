#!/bin/sh
# Set TCW_PUBLISH_ROOT to mirror the public page to a separate document root.
set -eu

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    echo "Usage: $0 SITE_ROOT [--offline | --publish-only]" >&2
    exit 2
fi
mode=${2-}
case "$mode" in
    ''|--offline|--publish-only) ;;
    *) echo "Usage: $0 SITE_ROOT [--offline | --publish-only]" >&2; exit 2 ;;
esac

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

publish_page() (
    if [ -z "${TCW_PUBLISH_ROOT:-}" ]; then
        return 0
    fi
    publish_root=$(CDPATH= cd -- "$TCW_PUBLISH_ROOT" && pwd -P) || return 1
    if [ "$publish_root" = "$htdocs" ]; then
        return 0
    fi
    case "$publish_root/" in
        "$private/"*) echo "Cannot publish into private storage." >&2; return 1 ;;
    esac
    case "$private/" in
        "$publish_root/"*) echo "Private storage must be outside the published document root." >&2; return 1 ;;
    esac
    destination="$publish_root/tcw"
    if [ -L "$destination" ]; then
        echo "TCW deployment directory cannot be a symbolic link." >&2
        return 1
    fi
    mkdir -p -m 0755 "$destination" || return 1
    pending=$(mktemp "$destination/.index.XXXXXX") || return 1
    trap 'rm -f -- "$pending"' EXIT
    install -m 0644 "$htdocs/tcw/index.html" "$pending" &&
        mv -fT -- "$pending" "$destination/index.html"
)

printf 'TCW refresh %s\n' "$(date --iso-8601=seconds)"
if [ "$mode" = "--publish-only" ]; then
    if [ -z "${TCW_PUBLISH_ROOT:-}" ]; then
        echo "Set TCW_PUBLISH_ROOT to the Apache document root." >&2
        exit 2
    fi
    publish_page
    exit
fi

status=0
if [ "$mode" = "--offline" ]; then
    { /usr/bin/python3 "$app/tcw.py" public --offline --output "$htdocs/tcw/index.html" && publish_page; } || status=1
    /usr/bin/python3 "$app/tcw.py" personal --config "$private/settings.json" --state-dir "$private" || status=1
else
    { /usr/bin/python3 "$app/tcw.py" public --output "$htdocs/tcw/index.html" && publish_page; } || status=1
    /usr/bin/python3 "$app/tcw.py" personal --refresh --config "$private/settings.json" --state-dir "$private" || status=1
fi
exit "$status"
