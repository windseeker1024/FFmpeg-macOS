#!/usr/bin/env bash
set -eu

patch_dir=$(cd -- "$(dirname -- "$0")" && pwd)
for name in dash-parser-lifetime dash-read-interrupt; do
    patch_args=(--batch --silent -F 0 -p1 -d "$1" -i "$patch_dir/$name.patch")
    # Reuse an already patched source tree on repeat builds.
    if patch "${patch_args[@]}" --reverse --forward --dry-run </dev/null >/dev/null 2>&1; then
        continue
    fi
    patch "${patch_args[@]}" --forward --dry-run </dev/null
    patch "${patch_args[@]}" --forward </dev/null
done
