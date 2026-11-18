#!/usr/bin/env python3
"""Cross-compile version-matched static FFmpeg for the iOS frontends.

The workspace pins ffmpeg-next 8.1.x (libavcodec 62), so the iOS static
libraries are built from the FFmpeg 8.1 release branch instead of Homebrew's
current major.

Layout written for consumers that stage per-destination trees (the
mediaplayer workspace's scripts/build_ios.py is the reference consumer):

    <install-root>/iphoneos/arm64/{include,lib}
    <install-root>/iphonesimulator/arm64/{include,lib}
    <install-root>/iphonesimulator/x86_64/{include,lib}

Device builds enable VideoToolbox. Simulator builds use software video
decoders. SecureTransport TLS handles HTTPS. Static consumers must link
dav1d and the SDK libxml2 alongside the enabled Apple frameworks.

Usage (from this repo root):
    python3 ios/build_ffmpeg.py fetch
    python3 ios/build_ffmpeg.py build --destination iphoneos-arm64
    python3 ios/build_ffmpeg.py build-all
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
WORK_DEFAULT = Path("~/mpc-ffmpeg-ios").expanduser()
INSTALL_DEFAULT = Path("~/ffmpeg-ios").expanduser()
MIN_IOS_VERSION = "17.0"

# destination -> (sdk, llvm target triple, deployment-flag basename)
DESTINATIONS = {
    "iphoneos-arm64": ("iphoneos", "arm64", "-miphoneos-version-min"),
    "iphonesimulator-arm64": ("iphonesimulator", "arm64",
                              "-miphonesimulator-version-min"),
    "iphonesimulator-x86_64": ("iphonesimulator", "x86_64",
                               "-miphonesimulator-version-min"),
}
VIDEOTOOLBOX_HWACCELS = ("h264_videotoolbox", "hevc_videotoolbox")


def fail(message: str) -> None:
    raise SystemExit(f"error: {message}")


def run(command: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(str(part) for part in command), flush=True)
    subprocess.check_call(command, cwd=cwd)


def xcrun(*args: str) -> str:
    return subprocess.check_output(["xcrun", *args], text=True).strip()


def source_dir(work: Path) -> Path:
    return work / f"ffmpeg-{FFMPEG_VERSION}"


def fetch(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    source = source_dir(work)
    if (source / "README.md").is_file():
        print(f"FFmpeg {FFMPEG_VERSION} source already present: {source}")
        return source

    archive = work / f"ffmpeg-{FFMPEG_VERSION}.tar.gz"
    if not archive.is_file():
        print(f"Downloading {FFMPEG_URL}")
        urllib.request.urlretrieve(FFMPEG_URL, archive)

    print(f"Extracting {archive.name}")
    with tarfile.open(archive) as tar:
        # The GitHub tag archive extracts as FFmpeg-n<version>/.
        member_root = tar.getnames()[0].split("/")[0]
        tar.extractall(work)
    extracted = work / member_root
    if extracted != source:
        extracted.rename(source)
    return source


def build_one(destination: str, work: Path, install_root: Path,
              source: Path | None, transports: tuple[str, ...]) -> Path:
    sdk, arch, min_flag = DESTINATIONS[destination]
    device = sdk == "iphoneos"
    if source is None:
        source = fetch(work)
    if not (source / "configure").is_file():
        fail(f"no FFmpeg configure script at {source}; run the fetch command")
    profile.prepare_source(source, transports)

    sdk_path = xcrun("--sdk", sdk, "--show-sdk-path")
    clang = xcrun("--sdk", sdk, "--find", "clang")
    prefix = install_root / sdk / arch
    build_dir = work / f"build-{destination}"
    build_dir.mkdir(parents=True, exist_ok=True)

    # Version-qualified -target keeps device/simulator arm64 unambiguous.
    target_flag = f"--target={arch}-apple-ios{MIN_IOS_VERSION}"
    if sdk == "iphonesimulator":
        target_flag += "-simulator"
    min_version = f"{min_flag}={MIN_IOS_VERSION}"

    dav1d.build(work, build_dir / "dav1d-build", prefix, system="darwin", arch=arch,
                cc=[clang], ar=[xcrun("--sdk", sdk, "--find", "ar")],
                flags=[target_flag, min_version, "-isysroot", sdk_path])
    configure = [
        str(source.resolve() / "configure"),
        f"--prefix={prefix}",
        "--enable-cross-compile",
        f"--arch={arch}",
        "--target-os=darwin",
        f"--sysroot={sdk_path}",
        f"--cc={clang}",
        f"--extra-cflags={target_flag} {min_version}",
        f"--extra-ldflags={target_flag} {min_version}",
        # Libraries only: the app links static archives.
        "--disable-programs", "--disable-doc", "--disable-avdevice",
        "--enable-static", "--disable-shared", "--enable-pic",
        "--disable-audiotoolbox",
        "--enable-securetransport", "--pkg-config=pkg-config", "--pkg-config-flags=--static",
        *profile.configure_flags(), *profile.optional_transport_flags(transports),
        "--disable-coreimage", "--disable-opencl", "--disable-metal",
    ]

    if device:
        configure.extend(("--enable-videotoolbox", "--enable-hwaccel=" + ",".join(VIDEOTOOLBOX_HWACCELS)))
    else:
        configure.append("--disable-videotoolbox")
    if arch == "x86_64" and not shutil.which("nasm"):
        configure.append("--disable-x86asm")
    subprocess.run(configure, cwd=build_dir, env=profile.apple_sdk_env(sdk_path, build_dir.resolve(), prefix.resolve() / "lib/pkgconfig"),
                   check=True)
    hardware = ("CONFIG_VIDEOTOOLBOX", *(f"CONFIG_{name.upper()}_HWACCEL" for name in VIDEOTOOLBOX_HWACCELS))
    profile.verify(build_dir, transports=transports, **({"required": hardware} if device else {"disabled": hardware}))
    jobs = os.cpu_count() or 4
    run(["make", f"-j{jobs}"], cwd=build_dir)
    run(["make", "install"], cwd=build_dir)

    libraries = sorted(p.name for p in (prefix / "lib").glob("*.a"))
    if not libraries:
        fail(f"no static libraries were installed into {prefix / 'lib'}")
    print(f"Installed {destination}: {', '.join(libraries)}")
    return prefix


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=WORK_DEFAULT,
                        help="source download/build directory")
    parser.add_argument("--install-root", type=Path, default=INSTALL_DEFAULT,
                        help="root written as <platform>/<arch>/{include,lib}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch", help="download and extract the FFmpeg source")
    build = sub.add_parser("build", help="build one destination")
    build.add_argument("--destination", required=True,
                       choices=sorted(DESTINATIONS))
    build.add_argument("--source", type=Path,
                       help="existing FFmpeg source tree (skips fetch)")
    build_all = sub.add_parser("build-all", help="build iphoneos + simulator arm64")

    profile.add_transport_options(build, exclude=("rist",))
    profile.add_transport_options(build_all, exclude=("rist",))
    args = parser.parse_args()
    if shutil.which("xcodebuild") is None:
        fail("Xcode command line tools are required (xcodebuild)")

    if args.command == "fetch":
        fetch(args.work)
        return 0
    transports = profile.selected_transports(args)
    if args.command == "build":
        build_one(args.destination, args.work.resolve(), args.install_root.resolve(), args.source, transports)
        return 0
    source = fetch(args.work)
    for destination in ("iphoneos-arm64", "iphonesimulator-arm64"):
        build_one(destination, args.work.resolve(), args.install_root.resolve(), source, transports)
    print(f"All iOS FFmpeg destinations installed under {args.install_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
