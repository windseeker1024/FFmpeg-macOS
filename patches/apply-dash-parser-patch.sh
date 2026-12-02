#!/usr/bin/env bash
set -eu

patch_dir=$(cd -- "$(dirname -- "$0")" && pwd)
patch_args=(--batch --silent -F 0 -p1 -d "$1" -i "$patch_dir/dash-parser-lifetime.patch")

# libxml2's global state can still be in use by another MPD parser.
if patch "${patch_args[@]}" --reverse --forward --dry-run </dev/null >/dev/null 2>&1; then
    exit 0
fi
patch "${patch_args[@]}" --forward --dry-run </dev/null
patch "${patch_args[@]}" --forward </dev/null
