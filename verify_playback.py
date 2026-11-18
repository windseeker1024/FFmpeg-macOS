#!/usr/bin/env python3
"""Decode audio fixtures headlessly with the FFmpeg package under test."""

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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffmpeg", type=Path, help="FFmpeg executable in the package under test")
    parser.add_argument("--fixture-ffmpeg", default="ffmpeg", help="FFmpeg with lavfi and audio encoders")
    parser.add_argument("--ape-fixture", type=Path, help="Monkey's Audio input fixture")
    args = parser.parse_args()
    verify(args.ffmpeg.expanduser().resolve(), args.fixture_ffmpeg, args.ape_fixture)
