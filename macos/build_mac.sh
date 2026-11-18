#!/usr/bin/env bash
# Build both slices and merge them under the target directory.
# Usage: bash macos/build_mac.sh [ffmpeg-source] [target-directory] [build options]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
for arg in "$@"; do
    if [[ "$arg" == --help || "$arg" == -h ]]; then
        exec python3 "$here/make_compile.py" --help
    fi
done
source_dir="$here/../ffmpeg-8.1.3"
target_dir="$here/../ffmpeg-build"
if [[ ${1:-} && $1 != --* ]]; then source_dir="$1"; shift; fi
if [[ ${1:-} && $1 != --* ]]; then target_dir="$1"; shift; fi
python3 "$here/make_compile.py" --ffmpeg_dir "$source_dir" --target_dir "$target_dir" "$@"
python3 "$here/make_universal.py" --dir "$target_dir"
