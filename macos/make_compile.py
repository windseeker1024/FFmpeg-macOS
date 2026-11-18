"""
Configure & Make & Install FFmpeg (two-pass cross compile for macOS, per-arch install trees).

Full pipeline example (build a universal ~/ffmpeg; macOS floor defaults to 12.0):

    # 1. Two-pass compile (arm64 -> x86_64); omit --macos-min for the 12.0
    #    default, or pass e.g. 13.0 to raise the floor.
    python3 make_compile.py --ffmpeg_dir ffmpeg-8.1.3 --target_dir ffmpeg-build --macos-min 13.0

    # 2. Merge into universal binaries with lipo.
    python3 make_universal.py --dir ffmpeg-build

    # 3. One-shot deploy: copy to ~/ffmpeg (backs up any existing install),
    #    fix install names + pkgconfig prefixes, and verify. Optional args:
    #    [source_dir] [prefix_dir] (defaults shown below).
    bash install_to_prefix.sh   # ffmpeg-build/install_universal  $HOME/ffmpeg
"""
from argparse import ArgumentParser
from multiprocessing import cpu_count
import pathlib
import shutil
import subprocess
import sys
import os

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import dav1d
import playback_profile as profile


def static_pkgconfigs(root: pathlib.Path, arch: str, library: str, package: str) -> pathlib.Path:
    libdir = root / arch / "lib"
    archive = libdir / f"{library}.a"
    pc = libdir / "pkgconfig" / f"{package}.pc"
    if not archive.is_file() or not pc.is_file():
        raise SystemExit(f"Static {package} requires {archive} and {pc}")
    subprocess.run(["lipo", "-verify_arch", arch, str(archive)], check=True)
    return pc.parent


def verify_static_linkage(prefix: pathlib.Path) -> None:
    for library in (prefix / "lib").glob("libavformat.*.dylib"):
        if library.is_symlink():
            continue
        linked = subprocess.check_output(["otool", "-L", str(library)], text=True)
        for line in linked.splitlines()[2:]:
            name = line.split(" (compatibility version", 1)[0].strip()
            if name and not name.startswith(("/usr/lib/", "/System/Library/", str(prefix) + "/")):
                raise SystemExit(f"Optional transports require static third-party dependencies, but {library.name} links {name}")


if __name__ == "__main__":
    parser = ArgumentParser(description="Configure & Make & Install FFmpeg.")
    parser.add_argument("--ffmpeg_dir", type=str, default=os.getcwd(), help='indicate FFmpeg dir.')
    parser.add_argument("--target_dir", type=str, default=os.getcwd(), help='indicate target dir.')
    parser.add_argument("--macos-min", type=str, default="12.0",
                        help='minimum supported macOS version (default: 12.0); '
                             'passed as -mmacosx-version-min and MACOSX_DEPLOYMENT_TARGET.')
    parser.add_argument("--srt-root", type=pathlib.Path,
                        help="enable SRT using static libraries and pkg-config files under <root>/<arch>/lib")
    parser.add_argument("--x86-asm", choices=("auto", "on", "off"), default="auto",
                        help="use NASM to optimize the Intel slice and dav1d (default: auto)")
    parser.add_argument("--rist-root", type=pathlib.Path,
                        help="enable RIST using static librist and pkg-config files under <root>/<arch>/lib")
    profile.add_transport_options(parser, exclude=("rist",))
    args = parser.parse_args()
    nasm = shutil.which("nasm")
    if args.x86_asm == "on" and not nasm:
        parser.error("--x86-asm=on requires NASM on PATH")
    intel_asm = args.x86_asm != "off" and bool(nasm)
    print(f"Intel assembly: {'enabled' if intel_asm else 'disabled'}")
    ffmpeg_dir = pathlib.Path(args.ffmpeg_dir).absolute()
    target_dir = pathlib.Path(args.target_dir).absolute()
    print(f"Compile... {ffmpeg_dir}")

    # Pin the macOS floor for both slices: the env var covers configure
    # probes and make, the explicit cc flag pins compile AND link deterministically.
    os.environ["MACOSX_DEPLOYMENT_TARGET"] = args.macos_min

    sdk = subprocess.check_output(["xcrun", "--sdk", "macosx", "--show-sdk-path"],
                                  text=True).strip()
    clang = subprocess.check_output(["xcrun", "--sdk", "macosx", "--find", "clang"], text=True).strip()
    ar = subprocess.check_output(["xcrun", "--sdk", "macosx", "--find", "ar"], text=True).strip()
    transports = profile.selected_transports(args)
    if args.rist_root:
        transports += ("rist",)
    profile.prepare_source(ffmpeg_dir, transports)
    srt = args.srt_root is not None
    transport_dependencies = [
        (root.expanduser().resolve(), library, package)
        for root, library, package in (
            (args.srt_root, "libsrt", "srt"),
            (args.rist_root, "librist", "librist"),
        ) if root
    ]
    static_configs = {
        arch: [static_pkgconfigs(root, arch, library, package)
               for root, library, package in transport_dependencies]
        for arch in ("arm64", "x86_64")
    }
    for arch in ("arm64", "x86_64"):
        if (ffmpeg_dir / "ffbuild/config.mak").is_file():
            subprocess.run(["make", "distclean"], cwd=ffmpeg_dir, check=True)
        deps = target_dir / "deps" / arch
        dav1d.build(target_dir, deps / "dav1d-build", deps, system="darwin", arch=arch,
                    cc=[clang], ar=[ar],
                    flags=["-arch", arch, "-isysroot", sdk, f"-mmacosx-version-min={args.macos_min}"],
                    x86_asm=intel_asm)
        pkgconfigs = [deps / "lib/pkgconfig", *static_configs[arch]]
        env = profile.apple_sdk_env(sdk, target_dir, *pkgconfigs)
        prefix = target_dir / ("install_" + arch)
        x86_asm = arch == "x86_64" and intel_asm
        subprocess.run([
            "./configure", "--enable-cross-compile",
            f"--prefix={prefix}",
            "--enable-shared", "--disable-static", f"--arch={arch}",
            f"--cc=clang -arch {arch} -mmacosx-version-min={args.macos_min}",
            f"--sysroot={sdk}", "--pkg-config=pkg-config", "--pkg-config-flags=--static",
            "--enable-x86asm" if x86_asm else "--disable-x86asm",
            "--disable-doc", "--disable-debug", "--disable-ffplay", "--disable-devices",
            "--disable-xlib", "--disable-libxcb", "--enable-videotoolbox",
            "--enable-audiotoolbox", "--enable-securetransport", *profile.configure_flags(),
            *profile.srt_flags(srt), *profile.optional_transport_flags(transports),
        ], cwd=ffmpeg_dir, env=env, check=True)
        required = []
        disabled = []
        (required if srt else disabled).append(profile.SRT_SYMBOL)
        (required if x86_asm else disabled).append("HAVE_X86ASM")
        profile.verify(ffmpeg_dir, required=required, disabled=disabled, transports=transports)
        subprocess.run(["make", f"-j{cpu_count()}"], cwd=ffmpeg_dir, env=env, check=True)
        subprocess.run(["make", "install"], cwd=ffmpeg_dir, env=env, check=True)
        if transport_dependencies:
            verify_static_linkage(prefix)
