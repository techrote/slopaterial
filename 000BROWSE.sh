#!/usr/bin/env sh
set -eu
slopaterial_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
slopaterial_page="$slopaterial_dir/gallery/index.html"
if [ ! -f "$slopaterial_page" ]; then
    printf '%s\n' 'The material browser is missing. Extract the complete Slopaterial archive first.' >&2
    exit 1
fi
if command -v xdg-open >/dev/null 2>&1; then
    exec xdg-open "$slopaterial_page"
elif command -v open >/dev/null 2>&1; then
    exec open "$slopaterial_page"
else
    printf 'Open this file in a browser: %s\n' "$slopaterial_page"
fi

