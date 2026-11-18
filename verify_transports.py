#!/usr/bin/env python3
"""Verify optional FFmpeg transports against loopback fixtures."""

from __future__ import annotations

import argparse
from base64 import b64encode
from pathlib import Path
import socket
import subprocess
import tempfile
from time import monotonic, sleep


def udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


def verify_srtp(ffmpeg: Path, fixture: Path) -> None:
    key = b64encode(bytes(range(30))).decode()
    wrong_key = b64encode(bytes(reversed(range(30)))).decode()
    with tempfile.TemporaryDirectory(prefix="ffmpeg-srtp-") as directory:
        sdp = Path(directory) / "stream.sdp"
        sender = subprocess.Popen([
            str(ffmpeg), "-nostdin", "-v", "error", "-re", "-stream_loop", "-1",
            "-i", str(fixture), "-map", "0:v:0", "-c:v", "copy",
            "-srtp_out_suite", "AES_CM_128_HMAC_SHA1_80", "-srtp_out_params", key,
            "-sdp_file", str(sdp), "-f", "rtp", f"srtp://127.0.0.1:{udp_port()}",
        ])
        try:
            deadline = monotonic() + 5
            while (not sdp.exists() or "inline:" + key not in sdp.read_text()) and monotonic() < deadline:
                if sender.poll() is not None:
                    raise RuntimeError("SRTP sender exited before writing its SDP")
                sleep(0.05)
            description = sdp.read_text()
            command = [
                str(ffmpeg), "-nostdin", "-v", "error", "-progress", "pipe:1",
                "-protocol_whitelist", "file,udp,rtp", "-listen_timeout", "2s",
                "-i", str(sdp), "-frames:v", "3", "-f", "null", "-",
            ]
            output = subprocess.check_output(command, timeout=15, text=True)
            if "frame=3" not in output.splitlines():
                raise RuntimeError("SRTP did not decode three authenticated frames")
            sdp.write_text(description.replace(key, wrong_key))
            try:
                result = subprocess.run(command, capture_output=True, timeout=5, text=True)
                wrong_key_progress = result.stdout.splitlines()
            except subprocess.TimeoutExpired as error:
                wrong_key_progress = (error.stdout or b"").decode().splitlines()
            if any(line.startswith("frame=") and line != "frame=0" for line in wrong_key_progress):
                raise RuntimeError("SRTP decoded frames with the wrong key")
        finally:
            sender.kill()
            sender.wait()
    print("SRTP decoded three authenticated frames and rejected the wrong key")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffmpeg", type=Path)
    parser.add_argument("fixture", type=Path, help="an H.264 MP4 with periodic keyframes")
    parser.add_argument("--srtp", action="store_true", help="verify encrypted RTP playback")
    args = parser.parse_args()
    if args.srtp:
        verify_srtp(args.ffmpeg.expanduser().resolve(), args.fixture.resolve())
