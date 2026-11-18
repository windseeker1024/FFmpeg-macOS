#!/usr/bin/env python3
"""Decode playback fixtures headlessly with the FFmpeg package under test."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import tempfile


def decode_audio(ffmpeg: Path, path: Path) -> None:
    samples = subprocess.check_output([
        str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-i", str(path),
        "-t", "0.2", "-af", "atempo=1.25", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
    ])
    if not samples.startswith(b"RIFF") or len(samples) < 4096:
        raise SystemExit(f"{path.name}: no decoded audio")
    print(f"{path.name}: decoded and time-stretched")


def verify(ffmpeg: Path, fixture_ffmpeg: str, ape: Path | None) -> None:
    cases = (
        ("big-endian-16.aiff", "pcm_s16be", ()),
        ("big-endian-24.aiff", "pcm_s24be", ()),
        ("little-endian-24.wav", "pcm_s24le", ()),
        ("float-32.wav", "pcm_f32le", ()),
        ("float-64.wav", "pcm_f64le", ()),
        ("latm.ts", "aac", ("-mpegts_flags", "+latm")),
        ("lossless.wv", "wavpack", ()),
        ("apple.caf", "pcm_s24be", ()),
        ("lossless.tta", "tta", ()),
    )
    with tempfile.TemporaryDirectory(prefix="ffmpeg-audio-") as directory:
        for name, encoder, muxer_options in cases:
            path = Path(directory) / name
            subprocess.run([
                fixture_ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi",
                "-i", "sine=frequency=440:sample_rate=48000:duration=0.25",
                "-c:a", encoder, *muxer_options, str(path),
            ], check=True)
            decode_audio(ffmpeg, path)
    if ape:
        decode_audio(ffmpeg, ape)


def verify_av1(ffmpeg: Path, fixture_ffmpeg: str, annex_b: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="ffmpeg-av1-") as directory:
        sources = [(annex_b, "av1")]
        for format_name in ("ivf", "obu", "mp4"):
            path = Path(directory) / f"sample.{format_name}"
            subprocess.run([
                fixture_ffmpeg, "-nostdin", "-v", "error", "-f", "av1", "-c:v", "libdav1d",
                "-i", str(annex_b), "-map", "0:v:0", "-c:v", "copy", "-frames:v", "8",
                "-f", format_name, str(path),
            ], check=True)
            sources.append((path, format_name))
        for path, format_name in sources:
            decode_video(ffmpeg, path, "-f", "mov" if format_name == "mp4" else format_name,
                         "-c:v", "libdav1d")
            print(f"{format_name}: decoded three AV1 frames with libdav1d")


def decode_video(ffmpeg: Path, path: Path, *options: str) -> None:
    progress = subprocess.check_output([
        str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-progress", "pipe:1",
        *options, "-i", str(path), "-frames:v", "3", "-f", "null", "-",
    ], text=True)
    if "frame=3" not in progress.splitlines():
        raise SystemExit(f"{path.name}: expected three decoded video frames")


def verify_editing_codecs(ffmpeg: Path, generator: str) -> None:
    cases = (
        ("prores.mov", "192x108", ("-c:v", "prores")),
        ("dnxhd.mxf", "1920x1080", ("-c:v", "dnxhd", "-b:v", "36M")),
        ("dnxhr.mov", "320x180", ("-c:v", "dnxhd", "-profile:v", "dnxhr_lb")),
        ("ffv1.mkv", "192x108", ("-c:v", "ffv1")),
    )
    with tempfile.TemporaryDirectory(prefix="ffmpeg-video-") as directory:
        for name, size, encoder in cases:
            path = Path(directory) / name
            subprocess.run([
                generator, "-nostdin", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size={size}:rate=25", "-frames:v", "3", "-pix_fmt", "yuv422p",
                *encoder, "-threads", "2", str(path),
            ], check=True)
            decode_video(ffmpeg, path)
            print(f"{name}: decoded three video frames")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffmpeg", type=Path, help="FFmpeg executable in the package under test")
    parser.add_argument("--fixture-ffmpeg", default="ffmpeg", help="FFmpeg with lavfi and audio encoders")
    parser.add_argument("--ape-fixture", type=Path, help="Monkey's Audio input fixture")
    parser.add_argument("--av1-annex-b", type=Path, help="AV1 Annex B input fixture")
    parser.add_argument("--editing-codecs", action="store_true", help="check ProRes, DNxHD, DNxHR and FFV1")
    args = parser.parse_args()
    executable = args.ffmpeg.expanduser().resolve()
    verify(executable, args.fixture_ffmpeg, args.ape_fixture)
    if args.av1_annex_b:
        verify_av1(executable, args.fixture_ffmpeg, args.av1_annex_b)
    if args.editing_codecs:
        verify_editing_codecs(executable, args.fixture_ffmpeg)
