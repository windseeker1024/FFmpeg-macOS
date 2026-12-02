"""Shared playback requirements for FFmpeg 8.1 builds."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

AUDIO_COMPAT_DECODERS = (
    "aac_latm pcm_s8 pcm_u8 pcm_s16be pcm_s24be pcm_s32be pcm_s24le pcm_s32le "
    "pcm_f32be pcm_f64be pcm_f32le pcm_f64le pcm_alaw pcm_mulaw ape wavpack tta"
)
VIDEO_COMPAT_DECODERS = "prores dnxhd ffv1"
SUBTITLE_DECODERS = "subrip ass webvtt movtext text pgssub dvdsub dvbsub"
SRT_SYMBOL = "CONFIG_LIBSRT_PROTOCOL"

OPTIONAL_TRANSPORTS = {
    "srtp": ("Enable the direct SRTP protocol", ("srtp",), None),
    "rtmp-tunnel": ("Enable RTMPT and certificate-verified RTMPTS", ("rtmpt", "rtmpts"), None),
    "rist": ("Enable RIST using the target librist development package", ("librist",), "librist"),
}

# Configure names the MP4 text decoder "movtext"; its runtime name is "mov_text".
COMPONENTS = {
    "demuxer": (
        "mov matroska avi flv mpegps mpegts hls dash rtsp rtp sdp aac mp3 flac "
        "wav aiff caf ape wv tta ogg asf srt ass webvtt ivf obu av1 mxf sup vobsub"
    ),
    "decoder": (
        "h264 hevc mpeg2video mpeg4 vp8 vp9 av1 libdav1d mjpeg aac mp3 opus vorbis flac "
        "alac ac3 eac3 dca pcm_s16le "
        + AUDIO_COMPAT_DECODERS + " " + VIDEO_COMPAT_DECODERS + " " + SUBTITLE_DECODERS
    ),
    "encoder": "aac",
    "muxer": "mp4 mov matroska webm flv mpegts hls dash ogg wav rtp rtp_mpegts",
    "protocol": "file pipe http https httpproxy tls tcp udp rtp rtmp rtmps crypto",
    "filter": "atempo aresample",
}


def configure_flags():
    flags = ["--enable-network", "--enable-libxml2", "--enable-libdav1d"]
    for kind, names in COMPONENTS.items():
        flags.append(f"--enable-{kind}={','.join(names.split())}")
    return flags


def required_symbols():
    return [f"CONFIG_{name.upper()}_{kind.upper()}"
            for kind, names in COMPONENTS.items() for name in names.split()]


def srt_flags(enabled: bool) -> list[str]:
    if enabled:
        return ["--enable-libsrt", "--enable-protocol=libsrt"]
    return ["--disable-libsrt"]


def add_transport_options(parser, *, exclude=()):
    for name, (help_text, _, _) in OPTIONAL_TRANSPORTS.items():
        if name not in exclude:
            parser.add_argument(f"--{name}", action="store_true", help=help_text)


def selected_transports(args):
    return tuple(name for name in OPTIONAL_TRANSPORTS if getattr(args, name.replace("-", "_"), False))


def transport_flags(name, enabled):
    _, protocols, library = OPTIONAL_TRANSPORTS[name]
    action = "enable" if enabled else "disable"
    flags = [f"--{action}-protocol={','.join(protocols)}"]
    if library:
        flags.append(f"--{action}-{library}")
    return flags


def optional_transport_flags(selected):
    return [flag for name in OPTIONAL_TRANSPORTS for flag in transport_flags(name, name in selected)]


def prepare_source(source, transports):
    patches = Path(__file__).resolve().parent / "patches"
    source = str(Path(source).resolve())
    subprocess.run(["bash", str(patches / "apply-dash-parser-patch.sh"), source], check=True)
    if "rtmp-tunnel" in transports:
        subprocess.run(["bash", str(patches / "apply-rtmpts-patch.sh"), source], check=True)


def transport_symbols(name):
    _, protocols, _ = OPTIONAL_TRANSPORTS[name]
    return [f"CONFIG_{protocol.upper()}_PROTOCOL" for protocol in protocols]


def verify(build_dir, *, required=(), disabled=(), transports=()):
    build_dir = Path(build_dir)
    header = (build_dir / "config_components.h").read_text() + "\n" + (build_dir / "config.h").read_text()
    enabled = set(re.findall(r"^#define ((?:CONFIG|HAVE)_\w+) 1$", header, re.MULTILINE))
    required = set(required_symbols()) | set(required)
    disabled = set(disabled)
    for name in OPTIONAL_TRANSPORTS:
        (required if name in transports else disabled).update(transport_symbols(name))
    missing = sorted(required - enabled)
    if missing:
        raise SystemExit("Missing FFmpeg playback components: " + ", ".join(missing))
    unexpected = sorted(disabled & enabled)
    if unexpected:
        raise SystemExit("Unexpected FFmpeg playback components: " + ", ".join(unexpected))


def pkg_config_env(*directories):
    # A cross build must not pick up libraries targeting the build host.
    if not shutil.which("pkg-config"):
        raise SystemExit("Install pkg-config to configure FFmpeg playback dependencies")
    return {**os.environ, "PKG_CONFIG_PATH": "", "PKG_CONFIG_LIBDIR": os.pathsep.join(map(str, directories)),
            "PKG_CONFIG_SYSROOT_DIR": ""}


def apple_sdk_env(sdk, build_dir, *target_pkgconfigs):
    # Xcode ships the headers and linker stub without libxml-2.0.pc.
    include = Path(sdk) / "usr/include/libxml2"
    version_header = (include / "libxml/xmlversion.h").read_text()
    version = re.search(r'^#define LIBXML_DOTTED_VERSION "([^"]+)"', version_header, re.M)[1]
    directory = Path(build_dir) / "sdk-pkgconfig"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "libxml-2.0.pc").write_text(
        f"Name: libxml2\nDescription: Apple SDK XML parser\nVersion: {version}\n"
        f'Libs: -lxml2\nCflags: -I"{include}"\n'
    )
    return pkg_config_env(directory, *target_pkgconfigs)
