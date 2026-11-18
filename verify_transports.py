#!/usr/bin/env python3
"""Verify optional FFmpeg transports against loopback fixtures."""

from __future__ import annotations

import argparse
from base64 import b64encode
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from select import select
import socket
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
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


@contextmanager
def tunnel_endpoint(tls=None, backend_port=None):
    requests = []
    upstream = None

    class TunnelHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def do_POST(self):
            nonlocal upstream
            requests.append(self.path)
            data = self.rfile.read(int(self.headers["Content-Length"]))
            if backend_port is None:
                self.send_error(410)
                return
            if self.path == "/open/1":
                upstream = socket.create_connection(("127.0.0.1", backend_port), timeout=2)
                body = b"fixture\n"
            else:
                body = b"\x01"
                if self.path.startswith("/send/"):
                    upstream.sendall(data)
                if select([upstream], [], [], 0.05)[0]:
                    body += upstream.recv(65536)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class TunnelServer(ThreadingHTTPServer):
        def handle_error(self, request, address):
            if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
                super().handle_error(request, address)

    with TunnelServer(("127.0.0.1", 0), TunnelHandler) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            thread.join()
            if upstream:
                upstream.close()


@contextmanager
def rtmp_sender(ffmpeg: Path, fixture: Path):
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    sender = subprocess.Popen([
        str(ffmpeg), "-nostdin", "-v", "error", "-stream_loop", "-1", "-i", str(fixture),
        "-c", "copy", "-listen", "1", "-f", "flv", f"rtmp://127.0.0.1:{port}/app/stream",
    ], stderr=subprocess.DEVNULL)
    try:
        sleep(0.25)
        yield port
    finally:
        sender.kill()
        sender.wait()


def verify_rtmp_tunnel(ffmpeg: Path, fixture: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="ffmpeg-rtmpt-") as directory:
        def openssl(*options):
            subprocess.run(["openssl", *options], cwd=directory, check=True, capture_output=True)

        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=FFmpeg Test CA", "-addext", "basicConstraints=critical,CA:TRUE",
                "-keyout", "ca.key", "-out", "ca.pem")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
                "-keyout", "server.key", "-out", "server.csr")
        (Path(directory) / "server.ext").write_text(
            "subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\n", encoding="ascii",
        )
        openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key",
                "-CAcreateserial", "-days", "1", "-extfile", "server.ext", "-out", "server.pem")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(Path(directory) / "server.pem", Path(directory) / "server.key")
        def receive(scheme, hostname, port, trust):
            options = ["-ca_file", str(Path(directory) / "ca.pem")] if trust else []
            return subprocess.run([
                str(ffmpeg), "-nostdin", "-v", "error", "-rw_timeout", "2000000", *options,
                "-progress", "pipe:1", "-i", f"{scheme}://{hostname}:{port}/app/stream",
                "-frames:v", "3", "-f", "null", "-",
            ], capture_output=True, text=True, timeout=10)

        for scheme, context in (("rtmpt", None), ("rtmpts", tls)):
            with rtmp_sender(ffmpeg, fixture) as backend, tunnel_endpoint(context, backend) as (port, requests):
                result = receive(scheme, "localhost", port, context is not None)
                if result.returncode or "frame=3" not in result.stdout.splitlines() or len(requests) < 2:
                    raise RuntimeError(f"{scheme}: {requests} {result.stderr}")
        for hostname, trust in (("localhost", False), ("127.0.0.1", True)):
            with tunnel_endpoint(tls) as (port, requests):
                result = receive("rtmpts", hostname, port, trust)
                if requests or not result.returncode or not any(
                    word in result.stderr.lower()
                    for word in ("certificate", "verify", "hostname", "unable to negotiate tls/ssl session")
                ):
                    raise RuntimeError(f"RTMPTS {hostname} trust={trust}: {requests} {result.stderr}")
    print("RTMPT and RTMPTS decoded video. Untrusted certificates and mismatched hostnames were rejected.")


def verify_rist(ffmpeg: Path, fixture: Path) -> None:
    port = udp_port()
    receiver = subprocess.Popen([
        str(ffmpeg), "-nostdin", "-v", "error", "-rw_timeout", "5000000", "-progress", "pipe:1",
        "-i", f"rist://@127.0.0.1:{port}", "-frames:v", "3", "-f", "null", "-",
    ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        sleep(0.25)
        sender = subprocess.Popen([
            str(ffmpeg), "-nostdin", "-v", "error", "-re", "-stream_loop", "-1",
            "-i", str(fixture), "-c", "copy", "-f", "mpegts", f"rist://127.0.0.1:{port}",
        ])
        try:
            output, errors = receiver.communicate(timeout=15)
            if receiver.returncode or "frame=3" not in output.splitlines():
                raise RuntimeError(f"RIST did not decode three video frames: {errors}")
        finally:
            sender.kill()
            sender.wait()
    finally:
        receiver.kill()
        receiver.wait()
    print("RIST decoded three video frames over loopback")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffmpeg", type=Path)
    parser.add_argument("fixture", type=Path, help="an H.264 MP4 with periodic keyframes")
    parser.add_argument("--srtp", action="store_true", help="verify encrypted RTP playback")
    parser.add_argument("--rtmp-tunnel", action="store_true", help="verify RTMPT and RTMPTS TLS trust")
    parser.add_argument("--rist", action="store_true", help="verify RIST playback")
    args = parser.parse_args()
    if args.srtp:
        verify_srtp(args.ffmpeg.expanduser().resolve(), args.fixture.resolve())
    if args.rtmp_tunnel:
        verify_rtmp_tunnel(args.ffmpeg.expanduser().resolve(), args.fixture.resolve())
    if args.rist:
        verify_rist(args.ffmpeg.expanduser().resolve(), args.fixture.resolve())
