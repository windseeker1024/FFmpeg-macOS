#!/usr/bin/env python3
"""Cross-compile version-matched shared FFmpeg for the Android frontends.

The workspace pins ffmpeg-next 8.1.x (libavcodec 62), so Android shared
libraries are built from the FFmpeg 8.1 release branch with the NDK clang
toolchain (API 31 to match the app's minSdk).

Layout written for consumers that stage per-ABI trees (the mediaplayer
workspace's Kotlin and Flutter frontends are the reference consumers):

    <install-root>/arm64-v8a/{include,lib/libavcodec.so, ...}
    <install-root>/x86_64/{include,lib/...}

Requires CMake, pkg-config and make. CMake builds static libxml2 (DASH) and
Mbed TLS (HTTPS/RTMPS) for each ABI and caches the verified source archives
under <work>/downloads. This FFmpeg configuration enables LGPL version 3.

Usage (from this repo root):
    python3 android/build_ffmpeg.py build-all
    python3 android/build_ffmpeg.py build --abi arm64-v8a
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dav1d
import playback_profile as profile

FFMPEG_VERSION = "8.1.3"
FFMPEG_URL = (
    "https://github.com/FFmpeg/FFmpeg/archive/refs/tags/"
    f"n{FFMPEG_VERSION}.tar.gz"
)
WORK_DEFAULT = Path("~/mpc-ffmpeg-src").expanduser()  # shared source tree with the other platform builders
INSTALL_DEFAULT = Path("~/ffmpeg-android").expanduser()
ANDROID_API = 31
ABIS = ("arm64-v8a", "x86_64")


def fail(message: str) -> None:
    raise SystemExit(f"error: {message}")


def run(command: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(str(part) for part in command), flush=True)
    subprocess.check_call(command, cwd=cwd)


def find_ndk() -> Path:
    sdk = Path(os.environ.get("ANDROID_HOME")
               or Path("~/Android/sdk").expanduser())
    ndk_root = sdk / "ndk"
    if not ndk_root.is_dir():
        fail(f"no NDK under {ndk_root}")
    versions = sorted(p for p in ndk_root.iterdir() if p.is_dir())
    return versions[-1]


def toolchain_bin(ndk: Path) -> Path:
    # The NDK ships a single darwin-x86_64 toolchain (runs on Apple Silicon
    # via Rosetta); Linux hosts use linux-x86_64.
    host = "darwin-x86_64" if sys.platform == "darwin" else "linux-x86_64"
    prebuilt = ndk / "toolchains" / "llvm" / "prebuilt" / host / "bin"
    if not prebuilt.is_dir():
        fail(f"NDK prebuilt toolchain not found at {prebuilt}")
    return prebuilt


def fetch(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    source = work / f"ffmpeg-{FFMPEG_VERSION}"
    if (source / "configure").is_file():
        return source
    archive = work / f"ffmpeg-{FFMPEG_VERSION}.tar.gz"
    if not archive.is_file():
        print(f"Downloading {FFMPEG_URL}")
        urllib.request.urlretrieve(FFMPEG_URL, archive)
    print(f"Extracting {archive.name}")
    with tarfile.open(archive) as tar:
        member_root = tar.getnames()[0].split("/")[0]
        tar.extractall(work)
    extracted = work / member_root
    if extracted != source:
        extracted.rename(source)
    return source


def build_one(abi: str, work: Path, install_root: Path, ndk: Path,
              source: Path, transports: tuple[str, ...]) -> Path:
    arch = {"arm64-v8a": "aarch64", "x86_64": "x86_64"}[abi]
    profile.prepare_source(source, transports)
    bin_dir = toolchain_bin(ndk)
    cc = bin_dir / f"{arch}-linux-android{ANDROID_API}-clang"
    if not cc.is_file():
        fail(f"NDK compiler missing: {cc}")
    prefix = install_root / abi
    build_dir = work / f"build-android-{abi}"
    build_dir.mkdir(parents=True, exist_ok=True)

    deps = (build_dir / "deps").resolve()
    deps_build = (build_dir / "deps-build").resolve()
    jobs = os.cpu_count() or 4
    run(["cmake", "-S", str(Path(__file__).resolve().parent), "-B", str(deps_build),
         f"-DCMAKE_TOOLCHAIN_FILE={ndk.resolve()}/build/cmake/android.toolchain.cmake",
         f"-DANDROID_ABI={abi}", f"-DANDROID_PLATFORM=android-{ANDROID_API}",
         f"-DARCHIVE_CACHE={work.resolve()}/downloads", f"-DCMAKE_INSTALL_PREFIX={deps}"])
    run(["cmake", "--build", str(deps_build), "--parallel", str(jobs)])
    dav1d.build(work, build_dir / "dav1d-build", deps, system="android", arch=arch,
                cc=[str(cc)], ar=[str(bin_dir / "llvm-ar")], flags=[])
    configure = [
        str(source.resolve() / "configure"),
        f"--prefix={prefix}",
        f"--cc={cc}",
        f"--cross-prefix={bin_dir / 'llvm-'}",
        "--target-os=android",
        f"--arch={arch}",
        "--enable-cross-compile",
        "--enable-shared",
        "--disable-static",
        "--disable-programs",
        "--disable-doc",
        "--disable-avdevice",
        "--disable-debug",
        "--enable-version3", "--enable-mbedtls", "--pkg-config=pkg-config", "--pkg-config-flags=--static",
        f"--extra-cflags=-I{deps}/include", f"--extra-ldflags=-L{deps}/lib",
        *profile.configure_flags(), *profile.optional_transport_flags(transports),
    ]
    if arch == "x86_64" and not shutil.which("nasm"):
        configure.append("--disable-x86asm")
    subprocess.run(configure, cwd=build_dir, env=profile.pkg_config_env(deps / "lib/pkgconfig"),
                   check=True)
    profile.verify(build_dir, transports=transports)
    run(["make", f"-j{jobs}"], cwd=build_dir)
    run(["make", "install"], cwd=build_dir)
    libraries = sorted(p.name for p in (prefix / "lib").glob("*.so"))
    if not libraries:
        fail(f"no shared libraries installed into {prefix / 'lib'}")
    print(f"Installed {abi}: {', '.join(libraries)}")
    return prefix


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=WORK_DEFAULT,
                        help="source download/build directory")
    parser.add_argument("--install-root", type=Path, default=INSTALL_DEFAULT)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch")
    build = sub.add_parser("build")
    build.add_argument("--abi", required=True, choices=ABIS)
    build_all = sub.add_parser("build-all")

    profile.add_transport_options(build, exclude=("rist",))
    profile.add_transport_options(build_all, exclude=("rist",))
    args = parser.parse_args()
    ndk = find_ndk()
    print(f"NDK: {ndk}")
    if args.command == "fetch":
        fetch(args.work)
        return 0
    source = fetch(args.work.resolve())
    transports = profile.selected_transports(args)
    if args.command == "build":
        build_one(args.abi, args.work.resolve(), args.install_root.resolve(), ndk, source, transports)
        return 0
    for abi in ABIS:
        build_one(abi, args.work.resolve(), args.install_root.resolve(), ndk, source, transports)
    print(f"All Android FFmpeg ABIs installed under {args.install_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
