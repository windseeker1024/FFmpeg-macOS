"""Build a pinned static dav1d against the target compiler and SDK."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

VERSION = "1.5.4"
ARCHIVE = f"dav1d-{VERSION}.tar.xz"
URL = f"https://downloads.videolan.org/pub/videolan/dav1d/{VERSION}/{ARCHIVE}"
SHA256 = "686616b7c69eb88d44459391ab25cac13b6647a3b288835c5784e71c1514a5c5"


def source_dir(work: Path) -> Path:
    archive = work / "downloads" / ARCHIVE
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.is_file():
        with tempfile.TemporaryDirectory(dir=archive.parent) as staging:
            staged = Path(staging) / ARCHIVE
            with urllib.request.urlopen(URL, timeout=60) as response, staged.open("wb") as output:
                shutil.copyfileobj(response, output)
            if hashlib.sha256(staged.read_bytes()).hexdigest() != SHA256:
                raise SystemExit(f"Checksum mismatch for {URL}")
            staged.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise SystemExit(f"Checksum mismatch for {archive}")
    source = work / f"dav1d-{VERSION}"
    if not (source / "meson.build").is_file():
        with tempfile.TemporaryDirectory(dir=work) as staging:
            subprocess.run(["tar", "-xf", str(archive), "-C", staging], check=True)
            try:
                (Path(staging) / source.name).rename(source)
            except OSError:
                if not (source / "meson.build").is_file():
                    raise
    return source


def meson_array(values: list[str]) -> str:
    return "[" + ", ".join("'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'" for value in values) + "]"


def build(
    work: Path,
    build_dir: Path,
    prefix: Path,
    *,
    system: str,
    arch: str,
    cc: list[str],
    ar: list[str],
    flags: list[str],
    x86_asm: bool = True,
) -> None:
    if not shutil.which("meson") or not shutil.which("ninja"):
        raise SystemExit("Install Meson and Ninja to build the target's static dav1d library")
    work, build_dir, prefix = (path.resolve() for path in (work, build_dir, prefix))
    source = source_dir(work)
    cpu = {"arm64": "aarch64", "arm64-v8a": "aarch64"}.get(arch, arch)
    cross = build_dir.with_suffix(".ini")
    cross.parent.mkdir(parents=True, exist_ok=True)
    cross.write_text(
        "[binaries]\n"
        f"c = {meson_array(cc)}\n"
        f"ar = {meson_array(ar)}\n"
        "[host_machine]\n"
        f"system = '{system}'\n"
        f"cpu_family = '{cpu}'\n"
        f"cpu = '{cpu}'\n"
        "endian = 'little'\n"
        "[properties]\n"
        "needs_exe_wrapper = true\n"
        "[built-in options]\n"
        f"c_args = {meson_array(flags)}\n"
        f"c_link_args = {meson_array(flags)}\n",
        encoding="utf-8",
    )
    options = [
        "meson", "setup", str(build_dir), str(source),
        "--cross-file", str(cross), "--prefix", str(prefix), "--libdir", "lib",
        "--buildtype", "release", "--default-library", "static",
        "-Db_staticpic=true", "-Denable_tools=false", "-Denable_tests=false",
    ]
    if (build_dir / "meson-private/coredata.dat").is_file():
        options.append("--wipe")
    if cpu == "x86_64" and (not x86_asm or not shutil.which("nasm")):
        options.append("-Denable_asm=false")
    subprocess.run(options, check=True)
    subprocess.run(["meson", "install", "-C", str(build_dir)], check=True)
