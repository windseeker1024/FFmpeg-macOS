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


def verify_text_subtitles(ffmpeg: Path, generator: str) -> None:
    with tempfile.TemporaryDirectory(prefix="ffmpeg-subtitles-") as directory:
        source = Path(directory) / "cue.srt"
        cue = "Playback subtitle fixture"
        source.write_text(f"1\n00:00:00,100 --> 00:00:01,000\n{cue}\n\n", encoding="utf-8")
        cases = [(source, ()), (source, ("-c:s", "text"))]
        for filename, codec, format_name in (
            ("cue.ass", "ass", "ass"),
            ("cue.vtt", "webvtt", "webvtt"),
            ("cue.mp4", "mov_text", "mp4"),
        ):
            path = Path(directory) / filename
            subprocess.run([
                generator, "-nostdin", "-v", "error", "-i", str(source),
                "-c:s", codec, "-f", format_name, str(path),
            ], check=True)
            cases.append((path, ()))
        for path, options in cases:
            output = subprocess.check_output([
                str(ffmpeg), "-nostdin", "-v", "error", "-xerror", *options, "-i", str(path),
                "-map", "0:s:0", "-c:s", "srt", "-f", "srt", "pipe:1",
            ], text=True)
            if cue not in output or "00:00:00,100 --> 00:00:01,000" not in output:
                raise SystemExit(f"{path.name} {options}: expected a timed text cue")
        print("SubRip, raw text, ASS, WebVTT and MP4 timed text: decoded and timed")


def verify_bitmap_subtitles(ffmpeg: Path, generator: str, pgs: Path, dvb: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="ffmpeg-bitmap-subtitles-") as directory:
        dvd = Path(directory) / "dvd.mks"
        subprocess.run([
            generator, "-nostdin", "-v", "error", "-i", str(pgs), "-map", "0:s:0",
            "-c:s", "dvdsub", "-frames:s", "1", "-f", "matroska", str(dvd),
        ], check=True)
        for name, path, encoder in (("PGS", pgs, "dvdsub"), ("DVD", dvd, "dvdsub"), ("DVB", dvb, "dvbsub")):
            output = subprocess.check_output([
                str(ffmpeg), "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-map", "0:s:0",
                "-c:s", encoder, "-frames:s", "3", "-f", "framecrc", "pipe:1",
            ], text=True)
            if not any(line.startswith("0,") and int(line.split(",")[4]) > 100 for line in output.splitlines()):
                raise SystemExit(f"{name}: expected a decoded bitmap subtitle")
            print(f"{name}: decoded bitmap subtitle")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffmpeg", type=Path, help="FFmpeg executable in the package under test")
    parser.add_argument("--fixture-ffmpeg", default="ffmpeg", help="FFmpeg with lavfi and audio encoders")
    parser.add_argument("--ape-fixture", type=Path, help="Monkey's Audio input fixture")
    parser.add_argument("--av1-annex-b", type=Path, help="AV1 Annex B input fixture")
    parser.add_argument("--editing-codecs", action="store_true", help="check ProRes, DNxHD, DNxHR and FFV1")
    parser.add_argument("--text-subtitles", action="store_true", help="check text subtitle decoding and timing")
    parser.add_argument("--bitmap-subtitles", type=Path, nargs=2, metavar=("PGS_SUP", "DVB_TS"),
                        help="check bitmap subtitle decoding with PGS and DVB fixtures")
    args = parser.parse_args()
    executable = args.ffmpeg.expanduser().resolve()
    verify(executable, args.fixture_ffmpeg, args.ape_fixture)
    if args.av1_annex_b:
        verify_av1(executable, args.fixture_ffmpeg, args.av1_annex_b)
    if args.editing_codecs:
        verify_editing_codecs(executable, args.fixture_ffmpeg)
    if args.text_subtitles:
        verify_text_subtitles(executable, args.fixture_ffmpeg)
    if args.bitmap_subtitles:
        verify_bitmap_subtitles(executable, args.fixture_ffmpeg, *args.bitmap_subtitles)
