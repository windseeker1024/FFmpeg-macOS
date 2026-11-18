#!/usr/bin/env bash
# Build both slices and merge them under the target directory.
# Usage: bash macos/build_mac.sh [ffmpeg-source] [target-directory]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
source_dir="${1:-$here/../ffmpeg-8.1.3}"
target_dir="${2:-$here/../ffmpeg-build}"
python3 "$here/make_compile.py" --ffmpeg_dir "$source_dir" --target_dir "$target_dir"
python3 "$here/make_universal.py" --dir "$target_dir"
