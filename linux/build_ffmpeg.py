#!/usr/bin/env python3
"""Build shared FFmpeg 8.1 libraries for Linux, with optional VA-API and DRM PRIME."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import playback_profile as profile

VAAPI_HWACCELS = ("h264_vaapi", "hevc_vaapi", "vp9_vaapi", "av1_vaapi", "mpeg2_vaapi")
VAAPI_SYMBOLS = (
    "CONFIG_LIBDRM", "CONFIG_VAAPI", "HAVE_VAAPI_DRM",
    *(f"CONFIG_{name.upper()}_HWACCEL" for name in VAAPI_HWACCELS),
)


def build(source: Path, build_dir: Path, prefix: Path, jobs: int, vaapi: bool, srt: bool, transports: tuple[str, ...]) -> None:
    build_dir.mkdir(parents=True, exist_ok=True)
    profile.prepare_source(source, transports)
    configure = [
        str(source / "configure"), f"--prefix={prefix}",
        "--enable-shared", "--disable-static", "--disable-autodetect",
        "--disable-doc", "--disable-debug", "--disable-ffplay", "--disable-avdevice",
        "--enable-openssl", *profile.configure_flags(), *profile.srt_flags(srt),
        *profile.optional_transport_flags(transports),
    ]
    if vaapi:
        configure.extend(("--enable-vaapi", "--enable-libdrm", "--enable-hwaccel=" + ",".join(VAAPI_HWACCELS)))
    else:
        configure.extend(("--disable-vaapi", "--disable-libdrm"))

    subprocess.run(configure, cwd=build_dir, check=True)
    required = list(VAAPI_SYMBOLS if vaapi else ())
    disabled = list(() if vaapi else VAAPI_SYMBOLS)
    (required if srt else disabled).append(profile.SRT_SYMBOL)
    profile.verify(build_dir, required=required, disabled=disabled, transports=transports)
    subprocess.run(["make", f"-j{jobs}"], cwd=build_dir, check=True)
    subprocess.run(["make", "install"], cwd=build_dir, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Install the development packages for OpenSSL, libxml2 and dav1d. "
               "Install libva and libdrm for VA-API, or the SRT development package for SRT.",
    )
    parser.add_argument("--source", type=Path, required=True, help="unconfigured FFmpeg 8.1 source tree")
    parser.add_argument("--prefix", type=Path, default=Path("~/ffmpeg-linux"), help="installation directory")
    parser.add_argument("--build-dir", type=Path, help="out-of-tree build directory")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="parallel make jobs")
    parser.add_argument("--vaapi", action="store_true", help="enable VA-API decode and DRM PRIME frame export")
    parser.add_argument("--srt", action="store_true", help="enable the SRT transport protocol")
    profile.add_transport_options(parser)
    args = parser.parse_args()

    if sys.platform != "linux":
        parser.error("this builder requires a native Linux toolchain")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    source = args.source.expanduser().resolve()
    if not (source / "configure").is_file():
        parser.error(f"no FFmpeg configure script in {source}")
    transports = profile.selected_transports(args)
    mode = "vaapi" if args.vaapi else "software"
    if args.srt:
        mode += "-srt"
    for transport in transports:
        mode += f"-{transport}"
    build_dir = (args.build_dir or source.parent / "build-linux" / mode).expanduser().resolve()
    if build_dir == source:
        parser.error("--build-dir must differ from the FFmpeg source directory")
    build(source, build_dir, args.prefix.expanduser().resolve(), args.jobs, args.vaapi, args.srt, transports)


if __name__ == "__main__":
    main()
