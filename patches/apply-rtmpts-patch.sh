#!/usr/bin/env bash
set -eu

if ! command -v patch >/dev/null; then
    echo "Install patch to enable RTMPT and RTMPTS" >&2
    exit 1
fi

patch_dir=$(cd -- "$(dirname -- "$0")" && pwd)
patch_args=(--batch --silent -F 0 -p1 -d "$1" -i "$patch_dir/rtmpts-verify-tls.patch")

# Reuse an already patched source tree on repeat builds.
if patch "${patch_args[@]}" --reverse --forward --dry-run </dev/null >/dev/null 2>&1; then
    exit 0
fi
patch "${patch_args[@]}" --forward --dry-run </dev/null
patch "${patch_args[@]}" --forward </dev/null
