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
import subprocess
import sys
import os

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import dav1d
import playback_profile as profile


if __name__ == "__main__":
    parser = ArgumentParser(description="Configure & Make & Install FFmpeg.")
    parser.add_argument("--ffmpeg_dir", type=str, default=os.getcwd(), help='indicate FFmpeg dir.')
    parser.add_argument("--target_dir", type=str, default=os.getcwd(), help='indicate target dir.')
    parser.add_argument("--macos-min", type=str, default="12.0",
                        help='minimum supported macOS version (default: 12.0); '
                             'passed as -mmacosx-version-min and MACOSX_DEPLOYMENT_TARGET.')
    args = parser.parse_args()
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
    for arch in ("arm64", "x86_64"):
        if (ffmpeg_dir / "ffbuild/config.mak").is_file():
            subprocess.run(["make", "distclean"], cwd=ffmpeg_dir, check=True)
        deps = target_dir / "deps" / arch
        dav1d.build(target_dir, deps / "dav1d-build", deps, system="darwin", arch=arch,
                    cc=[clang], ar=[ar],
                    flags=["-arch", arch, "-isysroot", sdk, f"-mmacosx-version-min={args.macos_min}"])
        env = profile.apple_sdk_env(sdk, target_dir, deps / "lib/pkgconfig")
        subprocess.run([
            "./configure", "--enable-cross-compile",
            f"--prefix={target_dir / ('install_' + arch)}",
            "--enable-shared", "--disable-static", f"--arch={arch}",
            f"--cc=clang -arch {arch} -mmacosx-version-min={args.macos_min}",
            f"--sysroot={sdk}", "--pkg-config=pkg-config", "--pkg-config-flags=--static", "--disable-x86asm",
            "--disable-doc", "--disable-debug", "--disable-ffplay", "--disable-devices",
            "--disable-xlib", "--disable-libxcb", "--enable-videotoolbox",
            "--enable-audiotoolbox", "--enable-securetransport", *profile.configure_flags(),
        ], cwd=ffmpeg_dir, env=env, check=True)
        profile.verify(ffmpeg_dir)
        subprocess.run(["make", f"-j{cpu_count()}"], cwd=ffmpeg_dir, env=env, check=True)
        subprocess.run(["make", "install"], cwd=ffmpeg_dir, env=env, check=True)
