#!/bin/bash
set -e

d3d12va=false
srt=false
build_profile=tools
features=()
transport_srtp=0
transport_rtmp_tunnel=0
transport_rist=0

# -- locate script directory (follows symlinks) --
SCRIPT_DIR=$(dirname "$(realpath "$0")")

# -- default paths (relative to script directory) --
SRC_DIR="${SCRIPT_DIR}/ffmpeg"
BUILD_DIR=""
PREFIX=""   # set after BUILD_DIR is finalised (see below)
X264_PREFIX="${SCRIPT_DIR}/build-x264/install"  # default: sibling build-x264/install
X265_PREFIX="${SCRIPT_DIR}/build-x265/install"  # default: sibling build-x265/install
OPUS_PREFIX="${SCRIPT_DIR}/build-opus/install"  # default: sibling build-opus/install

# -- parse command-line arguments --

while [[ $# -gt 0 ]]; do
    case "$1" in
        --profile)
            build_profile="$2"; shift 2 ;;
        --qsv)
            features+=("qsv"); shift ;;
        --svt-av1)
            features+=("svt-av1"); shift ;;
        --rubberband)
            features+=("rubberband"); shift ;;
        --srtp) transport_srtp=1; shift ;;
        --rtmp-tunnel) transport_rtmp_tunnel=1; shift ;;
        --rist) transport_rist=1; shift ;;

        --src-dir)
            SRC_DIR="$2"; shift 2 ;;
        --build-dir)
            BUILD_DIR="$2"; shift 2 ;;
        --prefix)
            PREFIX="$2"; shift 2 ;;
        --x264-prefix)
            X264_PREFIX="$2"; shift 2 ;;
        --x265-prefix)
            X265_PREFIX="$2"; shift 2 ;;
        --opus-prefix)
            OPUS_PREFIX="$2"; shift 2 ;;
        --d3d12va)
            d3d12va=true; shift ;;
        --srt)
            srt=true; shift ;;
        -h|--help)
            echo "Usage: $0 [--src-dir DIR] [--build-dir DIR] [--prefix DIR] [--x264-prefix DIR] [--x265-prefix DIR] [--opus-prefix DIR] [--d3d12va] [--srt] [--profile tools|sdk]"
            echo "  --src-dir      FFmpeg source directory  (default: \${SCRIPT_DIR}/ffmpeg)"
            echo "  --build-dir    Build output directory   (default depends on the profile)"
            echo "  --prefix       Install prefix           (default: \${BUILD_DIR}/install)"
            echo "  --x264-prefix  x264 install prefix      (default: \${SCRIPT_DIR}/build-x264/install)"
            echo "  --x265-prefix  x265 install prefix      (default: \${SCRIPT_DIR}/build-x265/install)"
            echo "  --opus-prefix  opus install prefix      (default: \${SCRIPT_DIR}/build-opus/install)"
            echo "  --d3d12va      Include D3D12VA hardware decoders"
            echo "  --srt          Include SRT (requires mingw-w64-x86_64-srt)"
            echo "  --profile      tools (GPL) or sdk (LGPL and libraries only)"
            echo "  --qsv          Enable Intel oneVPL encoders (tools profile)"
            echo "  --svt-av1      Enable the SVT-AV1 encoder (tools profile)"
            echo "  --rubberband   Enable the Rubber Band filter (tools profile)"

            echo "  --srtp  Enable the direct SRTP protocol"
            echo "  --rtmp-tunnel  Enable RTMPT and certificate-verified RTMPTS"
            echo "  --rist  Enable RIST using the target librist development package"

            exit 0 ;;
        *)
            echo "[WARN] Unknown argument: $1"; shift ;;
    esac
done

case "$build_profile" in
    tools) BUILD_DIR="${BUILD_DIR:-${SCRIPT_DIR}/build-ffmpeg}" ;;
    sdk)
        BUILD_DIR="${BUILD_DIR:-${SCRIPT_DIR}/build-ffmpeg-sdk}"
        if (( ${#features[@]} )); then
            echo "[ERROR] QSV, SVT-AV1 and Rubber Band require the tools profile" >&2
            exit 1
        fi ;;
    *)
        echo "[ERROR] Unknown build profile: $build_profile" >&2
        exit 1 ;;
esac
PREFIX="${PREFIX:-${BUILD_DIR}/install}"
if [[ "$build_profile" == sdk && -f "$PREFIX/bin/ffmpeg.exe" ]]; then
    echo "[ERROR] Choose an SDK prefix without a prior tools install" >&2
    exit 1
fi

# -- use MinGW-w64 toolchain (not Cygwin GCC) --
# Required packages (install once inside any MSYS2 shell):
#   pacman -S --needed mingw-w64-x86_64-gcc mingw-w64-x86_64-nasm mingw-w64-x86_64-make
#   pacman -S --needed mingw-w64-x86_64-pkg-config
# Third-party libraries used by this build:
#   pacman -S --needed mingw-w64-x86_64-dav1d       # AV1 software decoder
#   pacman -S --needed mingw-w64-x86_64-libxml2     # DASH
#   pacman -S --needed mingw-w64-x86_64-lame        # libmp3lame  (--enable-libmp3lame)
#   pacman -S --needed mingw-w64-x86_64-libvpx      # libvpx      (--enable-libvpx)
#   pacman -S --needed mingw-w64-x86_64-libvorbis   # libvorbis   (--enable-libvorbis)
#   pacman -S --needed mingw-w64-x86_64-amf-headers # AMD AMF     (--enable-amf)
# Hardware encoding SDK headers (headers only, no runtime needed):
#   make install PREFIX=/mingw64 -C /c/ffmpeg-build/nv-codec-headers  # NVENC (--enable-nvenc)
# (x264 is built separately via build-x264.sh)
# (x265 is built separately via build-x265.sh)
# (opus is built separately via build-opus.sh)
export PATH="/mingw64/bin:$PATH"


echo "===== FFmpeg slim build (MSYS2/MinGW-w64) ====="
echo "[INFO] Profile     : $build_profile"
echo "[INFO] Source dir  : $SRC_DIR"
echo "[INFO] Build dir   : $BUILD_DIR"
echo "[INFO] Install dir : $PREFIX"
echo "[INFO] x264 prefix : $X264_PREFIX"
echo "[INFO] x265 prefix : $X265_PREFIX"
echo "[INFO] opus prefix : $OPUS_PREFIX"

# -- check gcc --
if ! command -v gcc &>/dev/null; then
    echo "[ERROR] gcc not found. Install the MinGW-w64 toolchain:"
    echo "  pacman -S --needed mingw-w64-x86_64-gcc mingw-w64-x86_64-nasm mingw-w64-x86_64-make"
    exit 1
fi

echo "[INFO] Compiler : $(gcc --version | head -1)"

# -- verify source directory --
if [[ ! -f "$SRC_DIR/configure" ]]; then
    echo "[ERROR] FFmpeg source not found: $SRC_DIR/configure"
    exit 1
fi

if [[ "$build_profile" == tools ]]; then
    # -- verify x264 prefix --
    if [[ ! -f "$X264_PREFIX/include/x264.h" ]]; then
        echo "[ERROR] x264 headers not found: $X264_PREFIX/include/x264.h"
        echo "        Build x264 first:  bash ${SCRIPT_DIR}/build-x264.sh"
        echo "        Or specify:        --x264-prefix /path/to/x264/install"
        exit 1
    fi

    echo "[INFO] x264 found  : $(ls $X264_PREFIX/bin/libx264-*.dll 2>/dev/null | head -1 || echo '(import lib only)')"

    # -- verify x265 prefix --
    if [[ ! -f "$X265_PREFIX/include/x265.h" ]]; then
        echo "[ERROR] x265 headers not found: $X265_PREFIX/include/x265.h"
        echo "        Build x265 first:  bash ${SCRIPT_DIR}/build-x265.sh"
        echo "        Or specify:        --x265-prefix /path/to/x265/install"
        exit 1
    fi

    echo "[INFO] x265 found  : $(ls $X265_PREFIX/bin/libx265*.dll 2>/dev/null | head -1 || echo '(import lib only)')"

    # -- verify opus prefix --
    if [[ ! -f "$OPUS_PREFIX/include/opus/opus.h" ]]; then
        echo "[ERROR] opus headers not found: $OPUS_PREFIX/include/opus/opus.h"
        echo "        Build opus first:  bash ${SCRIPT_DIR}/build-opus.sh"
        echo "        Or specify:        --opus-prefix /path/to/opus/install"
        exit 1
    fi

    echo "[INFO] opus found  : $(ls $OPUS_PREFIX/bin/libopus-*.dll 2>/dev/null | head -1 || echo '(import lib only)')"

    # -- add x264, x265 and opus to pkg-config search path --
    export PKG_CONFIG_PATH="${X264_PREFIX}/lib/pkgconfig:${X265_PREFIX}/lib/pkgconfig:${OPUS_PREFIX}/lib/pkgconfig:${PKG_CONFIG_PATH}"
fi

# -- create and enter the out-of-tree build directory --
mkdir -p "$BUILD_DIR"
cd "$BUILD_DIR"

d3d12va_options=(--disable-d3d12va)
if [[ "$d3d12va" == true ]]; then
    d3d12va_options=(--enable-d3d12va --enable-hwaccel=h264_d3d12va --enable-hwaccel=hevc_d3d12va --enable-hwaccel=vp9_d3d12va --enable-hwaccel=av1_d3d12va --enable-hwaccel=mpeg2_d3d12va --enable-hwaccel=vc1_d3d12va --enable-hwaccel=wmv3_d3d12va)
fi
srt_options=(--disable-libsrt)
if [[ "$srt" == true ]]; then
    srt_options=(--enable-libsrt --enable-protocol=libsrt)
fi

case "$build_profile" in
    tools) profile_options=(
        --enable-gpl
        --enable-version3
        --disable-ffplay
        "--extra-cflags=-O2 -I${X264_PREFIX}/include -I${X265_PREFIX}/include -I${OPUS_PREFIX}/include"
        "--extra-ldflags=-L${X264_PREFIX}/lib -L${X265_PREFIX}/lib -L${OPUS_PREFIX}/lib"
        --enable-libx264
        --enable-libx265
        --enable-libvpx
        --enable-libopus
        --enable-libmp3lame
        --enable-libvorbis
        --enable-nvenc
        --enable-amf
        --enable-mediafoundation
        --enable-encoder=libx264
        --enable-encoder=libx265
        --enable-encoder=libvpx_vp8
        --enable-encoder=libvpx_vp9
        --enable-encoder=mpeg4
        --enable-encoder=mpeg2video
        --enable-encoder=mjpeg
        --enable-encoder=png
        --enable-encoder=gif
        --enable-encoder=bmp
        --enable-encoder=tiff
        --enable-encoder=rawvideo
        --enable-encoder=h264_amf
        --enable-encoder=hevc_amf
        --enable-encoder=h264_nvenc
        --enable-encoder=hevc_nvenc
        --enable-encoder=av1_nvenc
        --enable-encoder=libmp3lame
        --enable-encoder=libopus
        --enable-encoder=libvorbis
        --enable-encoder=flac
        --enable-encoder=alac
        --enable-encoder=ac3
        --enable-encoder=eac3
        --enable-encoder=pcm_s16le
        --enable-encoder=pcm_s24le
        --enable-encoder=pcm_s32le
        --enable-encoder=pcm_f32le
        --enable-encoder=mp2
        --enable-encoder=wmav2
        --enable-filter=scale
        --enable-filter=crop
        --enable-filter=pad
        --enable-filter=trim
        --enable-filter=overlay
        --enable-filter=concat
        --enable-filter=fps
        --enable-filter=setpts
        --enable-filter=eq
        --enable-filter=hflip
        --enable-filter=vflip
        --enable-filter=rotate
        --enable-filter=transpose
        --enable-filter=hue
        --enable-filter=colorchannelmixer
        --enable-filter=curves
        --enable-filter=unsharp
        --enable-filter=boxblur
        --enable-filter=noise
        --enable-filter=yadif
        --enable-filter=bwdif
        --enable-filter=thumbnail
        --enable-filter=select
        --enable-filter=drawtext
        --enable-filter=drawbox
        --enable-filter=subtitles
        --enable-filter=format
        --enable-filter=colorspace
        --enable-filter=split
        --enable-filter=null
        --enable-filter=copy
        --enable-filter=setsar
        --enable-filter=setdar
        --enable-filter=setfield
        --enable-filter=negate
        --enable-filter=waveform
        --enable-filter=histogram
        --enable-filter=vectorscope
        --enable-filter=showinfo
        --enable-filter=signalstats
        --enable-filter=idet
        --enable-filter=blackdetect
        --enable-filter=scdet
        --enable-filter=fade
        --enable-filter=zoompan
        --enable-filter=hstack
        --enable-filter=vstack
        --enable-filter=blend
        --enable-filter=alphaextract
        --enable-filter=alphamerge
        --enable-filter=premultiply
        --enable-filter=colorkey
        --enable-filter=chromakey
        --enable-filter=lut
        --enable-filter=lut3d
        --enable-filter=hwdownload
        --enable-filter=hwupload
        --enable-filter=hwupload_cuda
        --enable-filter=scale_cuda
        --enable-filter=scale_qsv
        --enable-filter=atrim
        --enable-filter=volume
        --enable-filter=loudnorm
        --enable-filter=dynaudnorm
        --enable-filter=aecho
        --enable-filter=afade
        --enable-filter=amix
        --enable-filter=amerge
        --enable-filter=pan
        --enable-filter=channelmap
        --enable-filter=channelsplit
        --enable-filter=aformat
        --enable-filter=asplit
        --enable-filter=anull
        --enable-filter=asetpts
        --enable-filter=adelay
        --enable-filter=agate
        --enable-filter=compand
        --enable-filter=highpass
        --enable-filter=lowpass
        --enable-filter=equalizer
        --enable-filter=treble
        --enable-filter=bass
        --enable-filter=flanger
        --enable-filter=chorus
        --enable-filter=silencedetect
        --enable-filter=silenceremove
        --enable-filter=apad
        --enable-filter=concat
        --enable-filter=acopy
        --enable-filter=areverse
        --enable-filter=asetrate
    ) ;;
    sdk) profile_options=(
        --disable-gpl
        --disable-version3
        --disable-autodetect
        --disable-programs
        --disable-avdevice
    ) ;;
esac

feature_options=()
feature_required=()
for feature in "${features[@]}"; do
    case "$feature" in
        qsv)
            feature_options+=(--enable-libvpl --enable-encoder=h264_qsv --enable-encoder=hevc_qsv)
            feature_required+=(CONFIG_LIBVPL CONFIG_H264_QSV_ENCODER CONFIG_HEVC_QSV_ENCODER) ;;
        svt-av1)
            feature_options+=(--enable-libsvtav1 --enable-encoder=libsvtav1)
            feature_required+=(CONFIG_LIBSVTAV1 CONFIG_LIBSVTAV1_ENCODER) ;;
        rubberband)
            feature_options+=(--enable-librubberband --enable-filter=rubberband)
            feature_required+=(CONFIG_LIBRUBBERBAND CONFIG_RUBBERBAND_FILTER) ;;
    esac
done

transport_options=()
transport_required=()
transport_disabled=()
if [[ $transport_srtp == 1 ]]; then
    transport_options+=(--enable-protocol=srtp)
    transport_required+=(CONFIG_SRTP_PROTOCOL)
else
    transport_options+=(--disable-protocol=srtp)
    transport_disabled+=(CONFIG_SRTP_PROTOCOL)
fi
if [[ $transport_rtmp_tunnel == 1 ]]; then
    transport_options+=(--enable-protocol=rtmpt,rtmpts)
    transport_required+=(CONFIG_RTMPT_PROTOCOL CONFIG_RTMPTS_PROTOCOL)
else
    transport_options+=(--disable-protocol=rtmpt,rtmpts)
    transport_disabled+=(CONFIG_RTMPT_PROTOCOL CONFIG_RTMPTS_PROTOCOL)
fi
if [[ $transport_rist == 1 ]]; then
    transport_options+=(--enable-protocol=librist --enable-librist)
    transport_required+=(CONFIG_LIBRIST_PROTOCOL)
else
    transport_options+=(--disable-protocol=librist --disable-librist)
    transport_disabled+=(CONFIG_LIBRIST_PROTOCOL)
fi
bash "$SCRIPT_DIR/../patches/apply-dash-parser-patch.sh" "$SRC_DIR"
if [[ "$transport_rtmp_tunnel" == 1 ]]; then
    bash "$SCRIPT_DIR/../patches/apply-rtmpts-patch.sh" "$SRC_DIR"
fi

echo "[INFO] Running configure ..."
"$SRC_DIR/configure" \
  "--prefix=$PREFIX" \
  --arch=x86_64 \
  --target-os=mingw32 \
  --disable-nonfree \
  --enable-shared \
  --disable-static \
  --disable-everything \
  --enable-network \
  --disable-doc \
  --disable-htmlpages \
  --disable-manpages \
  --disable-podpages \
  --disable-txtpages \
  --disable-debug \
  --disable-indevs \
  --disable-outdevs \
  --enable-optimizations \
  --enable-runtime-cpudetect \
  --enable-libdav1d \
  --enable-libxml2 \
  --enable-schannel \
  --enable-d3d11va \
  --enable-dxva2 \
  --enable-decoder=h264 \
  --enable-decoder=hevc \
  --enable-decoder=vp8 \
  --enable-decoder=vp9 \
  --enable-decoder=av1 \
  --enable-decoder=libdav1d \
  --enable-decoder=mpeg4 \
  --enable-decoder=mpeg2video \
  --enable-decoder=mpeg1video \
  --enable-decoder=mjpeg \
  --enable-decoder=png \
  --enable-decoder=gif \
  --enable-decoder=webp \
  --enable-decoder=bmp \
  --enable-decoder=tiff \
  --enable-decoder=rawvideo \
  --enable-decoder=theora \
  --enable-decoder=wmv1 \
  --enable-decoder=wmv2 \
  --enable-decoder=wmv3 \
  --enable-decoder=msmpeg4v3 \
  --enable-decoder=flv \
  --enable-decoder=h263 \
  --enable-decoder=prores \
  --enable-decoder=dnxhd \
  --enable-decoder=ffv1 \
  --enable-hwaccel=h264_d3d11va \
  --enable-hwaccel=h264_d3d11va2 \
  --enable-hwaccel=hevc_d3d11va \
  --enable-hwaccel=hevc_d3d11va2 \
  --enable-hwaccel=vp9_d3d11va \
  --enable-hwaccel=vp9_d3d11va2 \
  --enable-hwaccel=av1_d3d11va \
  --enable-hwaccel=av1_d3d11va2 \
  --enable-hwaccel=mpeg2_d3d11va \
  --enable-hwaccel=mpeg2_d3d11va2 \
  --enable-hwaccel=vc1_d3d11va \
  --enable-hwaccel=vc1_d3d11va2 \
  --enable-hwaccel=wmv3_d3d11va \
  --enable-hwaccel=wmv3_d3d11va2 \
  --enable-decoder=aac \
  --enable-decoder=aac_latm \
  --enable-decoder=mp3 \
  --enable-decoder=mp3float \
  --enable-decoder=opus \
  --enable-decoder=vorbis \
  --enable-decoder=flac \
  --enable-decoder=alac \
  --enable-decoder=ac3 \
  --enable-decoder=eac3 \
  --enable-decoder=dca \
  --enable-decoder=truehd \
  --enable-decoder=wmav2 \
  --enable-decoder=wmapro \
  --enable-decoder=pcm_s16le \
  --enable-decoder=pcm_s24le \
  --enable-decoder=pcm_s32le \
  --enable-decoder=pcm_f32le \
  --enable-decoder=pcm_u8 \
  --enable-decoder=adpcm_ima_wav \
  --enable-decoder=adpcm_ms \
  --enable-decoder=speex \
  --enable-decoder=amrnb \
  --enable-decoder=amrwb \
  --enable-decoder=mp2 \
  --enable-decoder=mp2float \
  --enable-decoder=pcm_s8 \
  --enable-decoder=pcm_s16be \
  --enable-decoder=pcm_s24be \
  --enable-decoder=pcm_s32be \
  --enable-decoder=pcm_f32be \
  --enable-decoder=pcm_f64be \
  --enable-decoder=pcm_f64le \
  --enable-decoder=pcm_alaw \
  --enable-decoder=pcm_mulaw \
  --enable-decoder=ape \
  --enable-decoder=wavpack \
  --enable-decoder=tta \
  --enable-decoder=subrip \
  --enable-decoder=ass \
  --enable-decoder=webvtt \
  --enable-decoder=movtext \
  --enable-decoder=text \
  --enable-decoder=pgssub \
  --enable-decoder=dvdsub \
  --enable-decoder=dvbsub \
  --enable-encoder=aac \
  --enable-muxer=mp4 \
  --enable-muxer=matroska \
  --enable-muxer=webm \
  --enable-muxer=avi \
  --enable-muxer=mov \
  --enable-muxer=flv \
  --enable-muxer=mpegts \
  --enable-muxer=hls \
  --enable-muxer=dash \
  --enable-muxer=mp3 \
  --enable-muxer=ogg \
  --enable-muxer=opus \
  --enable-muxer=flac \
  --enable-muxer=wav \
  --enable-muxer=adts \
  --enable-muxer=null \
  --enable-muxer=rawvideo \
  --enable-muxer=image2 \
  --enable-muxer=gif \
  --enable-muxer=mp2 \
  --enable-muxer=ac3 \
  --enable-muxer=ass \
  --enable-muxer=srt \
  --enable-muxer=webvtt \
  --enable-muxer=tee \
  --enable-muxer=segment \
  --enable-muxer=stream_segment \
  --enable-muxer=ismv \
  --enable-muxer=latm \
  --enable-muxer=nut \
  --enable-muxer=rtp \
  --enable-muxer=rtp_mpegts \
  --enable-demuxer=mov \
  --enable-demuxer=matroska \
  --enable-demuxer=avi \
  --enable-demuxer=flv \
  --enable-demuxer=mpegts \
  --enable-demuxer=mpegps \
  --enable-demuxer=mp3 \
  --enable-demuxer=ogg \
  --enable-demuxer=flac \
  --enable-demuxer=wav \
  --enable-demuxer=aiff \
  --enable-demuxer=rm \
  --enable-demuxer=asf \
  --enable-demuxer=hls \
  --enable-demuxer=dash \
  --enable-demuxer=image2 \
  --enable-demuxer=gif \
  --enable-demuxer=rawvideo \
  --enable-demuxer=h264 \
  --enable-demuxer=hevc \
  --enable-demuxer=mpegvideo \
  --enable-demuxer=aac \
  --enable-demuxer=ac3 \
  --enable-demuxer=dts \
  --enable-demuxer=truehd \
  --enable-demuxer=eac3 \
  --enable-demuxer=srt \
  --enable-demuxer=ass \
  --enable-demuxer=webvtt \
  --enable-demuxer=sup \
  --enable-demuxer=concat \
  --enable-demuxer=data \
  --enable-demuxer=live_flv \
  --enable-demuxer=amr \
  --enable-demuxer=nut \
  --enable-demuxer=mjpeg \
  --enable-demuxer=loas \
  --enable-demuxer=m4v \
  --enable-demuxer=mxf \
  --enable-demuxer=vc1 \
  --enable-demuxer=rtsp \
  --enable-demuxer=rtp \
  --enable-demuxer=sdp \
  --enable-demuxer=caf \
  --enable-demuxer=ape \
  --enable-demuxer=wv \
  --enable-demuxer=tta \
  --enable-demuxer=ivf \
  --enable-demuxer=obu \
  --enable-demuxer=av1 \
  --enable-demuxer=vobsub \
  --enable-protocol=file \
  --enable-protocol=pipe \
  --enable-protocol=http \
  --enable-protocol=https \
  --enable-protocol=tcp \
  --enable-protocol=udp \
  --enable-protocol=rtmp \
  --enable-protocol=rtmps \
  --enable-protocol=rtp \
  --enable-protocol=hls \
  --enable-protocol=data \
  --enable-protocol=cache \
  --enable-protocol=crypto \
  --enable-protocol=tee \
  --enable-protocol=fd \
  --enable-protocol=ftp \
  --enable-protocol=concat \
  --enable-protocol=subfile \
  --enable-protocol=httpproxy \
  --enable-protocol=tls \
  --enable-parser=h264 \
  --enable-parser=hevc \
  --enable-parser=av1 \
  --enable-parser=vp8 \
  --enable-parser=vp9 \
  --enable-parser=mpeg4video \
  --enable-parser=mpegvideo \
  --enable-parser=aac \
  --enable-parser=aac_latm \
  --enable-parser=mpegaudio \
  --enable-parser=opus \
  --enable-parser=vorbis \
  --enable-parser=flac \
  --enable-parser=ac3 \
  --enable-parser=dca \
  --enable-parser=png \
  --enable-parser=mjpeg \
  --enable-parser=gif \
  --enable-parser=h263 \
  --enable-parser=vc1 \
  --enable-bsf=aac_adtstoasc \
  --enable-bsf=h264_mp4toannexb \
  --enable-bsf=hevc_mp4toannexb \
  --enable-bsf=mpeg4_unpack_bframes \
  --enable-bsf=vp9_superframe \
  --enable-bsf=vp9_superframe_split \
  --enable-bsf=extract_extradata \
  --enable-bsf=dump_extradata \
  --enable-bsf=noise \
  --enable-bsf=null \
  --enable-bsf=remove_extradata \
  --enable-bsf=av1_frame_merge \
  --enable-bsf=av1_frame_split \
  --enable-bsf=av1_metadata \
  --enable-bsf=h264_metadata \
  --enable-bsf=hevc_metadata \
  --enable-bsf=opus_metadata \
  --enable-filter=aresample \
  --enable-filter=atempo \
  "${profile_options[@]}" \
  "${d3d12va_options[@]}" \
  "${srt_options[@]}" \
  "${feature_options[@]}" \
  "${transport_options[@]}"

# Configure can silently drop requested components if a dependency is absent.
required_components=(
    CONFIG_MOV_DEMUXER CONFIG_MATROSKA_DEMUXER CONFIG_AVI_DEMUXER CONFIG_FLV_DEMUXER
    CONFIG_MPEGPS_DEMUXER CONFIG_MPEGTS_DEMUXER CONFIG_HLS_DEMUXER CONFIG_DASH_DEMUXER
    CONFIG_RTSP_DEMUXER CONFIG_RTP_DEMUXER CONFIG_SDP_DEMUXER CONFIG_AAC_DEMUXER
    CONFIG_MP3_DEMUXER CONFIG_FLAC_DEMUXER CONFIG_WAV_DEMUXER CONFIG_AIFF_DEMUXER
    CONFIG_CAF_DEMUXER CONFIG_APE_DEMUXER CONFIG_WV_DEMUXER CONFIG_TTA_DEMUXER
    CONFIG_OGG_DEMUXER CONFIG_ASF_DEMUXER CONFIG_SRT_DEMUXER CONFIG_ASS_DEMUXER
    CONFIG_WEBVTT_DEMUXER CONFIG_IVF_DEMUXER CONFIG_OBU_DEMUXER CONFIG_AV1_DEMUXER
    CONFIG_MXF_DEMUXER CONFIG_SUP_DEMUXER CONFIG_VOBSUB_DEMUXER CONFIG_H264_DECODER
    CONFIG_HEVC_DECODER CONFIG_MPEG2VIDEO_DECODER CONFIG_MPEG4_DECODER CONFIG_VP8_DECODER
    CONFIG_VP9_DECODER CONFIG_AV1_DECODER CONFIG_LIBDAV1D_DECODER CONFIG_MJPEG_DECODER
    CONFIG_AAC_DECODER CONFIG_MP3_DECODER CONFIG_OPUS_DECODER CONFIG_VORBIS_DECODER
    CONFIG_FLAC_DECODER CONFIG_ALAC_DECODER CONFIG_AC3_DECODER CONFIG_EAC3_DECODER
    CONFIG_DCA_DECODER CONFIG_PCM_S16LE_DECODER CONFIG_AAC_LATM_DECODER CONFIG_PCM_S8_DECODER
    CONFIG_PCM_U8_DECODER CONFIG_PCM_S16BE_DECODER CONFIG_PCM_S24BE_DECODER CONFIG_PCM_S32BE_DECODER
    CONFIG_PCM_S24LE_DECODER CONFIG_PCM_S32LE_DECODER CONFIG_PCM_F32BE_DECODER CONFIG_PCM_F64BE_DECODER
    CONFIG_PCM_F32LE_DECODER CONFIG_PCM_F64LE_DECODER CONFIG_PCM_ALAW_DECODER CONFIG_PCM_MULAW_DECODER
    CONFIG_APE_DECODER CONFIG_WAVPACK_DECODER CONFIG_TTA_DECODER CONFIG_PRORES_DECODER
    CONFIG_DNXHD_DECODER CONFIG_FFV1_DECODER CONFIG_SUBRIP_DECODER CONFIG_ASS_DECODER
    CONFIG_WEBVTT_DECODER CONFIG_MOVTEXT_DECODER CONFIG_TEXT_DECODER CONFIG_PGSSUB_DECODER
    CONFIG_DVDSUB_DECODER CONFIG_DVBSUB_DECODER CONFIG_AAC_ENCODER CONFIG_MP4_MUXER
    CONFIG_MOV_MUXER CONFIG_MATROSKA_MUXER CONFIG_WEBM_MUXER CONFIG_FLV_MUXER
    CONFIG_MPEGTS_MUXER CONFIG_HLS_MUXER CONFIG_DASH_MUXER CONFIG_OGG_MUXER
    CONFIG_WAV_MUXER CONFIG_RTP_MUXER CONFIG_RTP_MPEGTS_MUXER CONFIG_FILE_PROTOCOL
    CONFIG_PIPE_PROTOCOL CONFIG_HTTP_PROTOCOL CONFIG_HTTPS_PROTOCOL CONFIG_HTTPPROXY_PROTOCOL
    CONFIG_TLS_PROTOCOL CONFIG_TCP_PROTOCOL CONFIG_UDP_PROTOCOL CONFIG_RTP_PROTOCOL
    CONFIG_RTMP_PROTOCOL CONFIG_RTMPS_PROTOCOL CONFIG_CRYPTO_PROTOCOL CONFIG_ATEMPO_FILTER
    CONFIG_ARESAMPLE_FILTER CONFIG_H264_D3D11VA_HWACCEL CONFIG_H264_D3D11VA2_HWACCEL CONFIG_HEVC_D3D11VA_HWACCEL
    CONFIG_HEVC_D3D11VA2_HWACCEL CONFIG_VP9_D3D11VA_HWACCEL CONFIG_VP9_D3D11VA2_HWACCEL CONFIG_AV1_D3D11VA_HWACCEL
    CONFIG_AV1_D3D11VA2_HWACCEL CONFIG_MPEG2_D3D11VA_HWACCEL CONFIG_MPEG2_D3D11VA2_HWACCEL CONFIG_VC1_D3D11VA_HWACCEL
    CONFIG_VC1_D3D11VA2_HWACCEL CONFIG_WMV3_D3D11VA_HWACCEL CONFIG_WMV3_D3D11VA2_HWACCEL
)
if [[ "$d3d12va" == true ]]; then
    if ! grep -Fxq "#define CONFIG_D3D12VA 1" config.h; then
        echo "[ERROR] D3D12VA requires a MinGW-w64 toolchain with D3D12 video headers" >&2
        exit 1
    fi
    required_components+=(CONFIG_H264_D3D12VA_HWACCEL CONFIG_HEVC_D3D12VA_HWACCEL CONFIG_VP9_D3D12VA_HWACCEL CONFIG_AV1_D3D12VA_HWACCEL CONFIG_MPEG2_D3D12VA_HWACCEL CONFIG_VC1_D3D12VA_HWACCEL CONFIG_WMV3_D3D12VA_HWACCEL)
fi
if [[ "$srt" == true ]]; then
    required_components+=(CONFIG_LIBSRT_PROTOCOL)
fi
if [[ "$build_profile" == sdk ]]; then
    for symbol in CONFIG_GPL CONFIG_VERSION3 CONFIG_NONFREE; do
        if ! grep -Fxq "#define $symbol 0" config.h; then
            echo "[ERROR] SDK profile must disable $symbol" >&2
            exit 1
        fi
    done
fi
for symbol in "${required_components[@]}" "${feature_required[@]}" "${transport_required[@]}"; do
    if ! grep -Fxq "#define $symbol 1" config_components.h config.h; then
        echo "[ERROR] Missing required FFmpeg component: $symbol" >&2
        exit 1
    fi
done

echo ""
for symbol in "${transport_disabled[@]}"; do
    if ! grep -Fxq "#define $symbol 0" config_components.h; then
        echo "[ERROR] Unexpected FFmpeg component: $symbol" >&2
        exit 1
    fi
done
echo "[INFO] configure done. Building ..."
make -j$(nproc)

echo ""
echo "[INFO] Installing ..."
make install
if [[ "$build_profile" == sdk ]]; then
    # FFmpeg installs MSVC import libraries alongside the DLLs.
    for library in "$PREFIX"/bin/*.lib; do
        [[ -f "$library" ]] || continue
        mv "$library" "$PREFIX/lib/"
    done
    mkdir -p "$PREFIX/share/licenses/ffmpeg"
    cp "$SRC_DIR/COPYING.LGPLv2.1" "$PREFIX/share/licenses/ffmpeg/"
fi

# Stage third-party DLLs and their imports for a relocatable install.
dav1d_prefix=$(pkg-config --variable=prefix dav1d)
xml_prefix=$(pkg-config --variable=prefix libxml-2.0)
dll_dirs=("$dav1d_prefix/bin" "$xml_prefix/bin" "$X264_PREFIX/bin" "$X265_PREFIX/bin" "$OPUS_PREFIX/bin")
if [[ "$srt" == true ]]; then
    srt_prefix=$(pkg-config --variable=prefix srt)
    dll_dirs+=("$srt_prefix/bin")
fi
if [[ "$transport_rist" == 1 ]]; then
    rist_prefix=$(pkg-config --variable=prefix librist)
    dll_dirs+=("$rist_prefix/bin")
fi
dll_dirs+=("/mingw64/bin")
runtime=("$PREFIX"/bin/*.dll "$PREFIX"/bin/*.exe)
for ((index = 0; index < ${#runtime[@]}; index++)); do
    binary="${runtime[index]}"
    [[ -f "$binary" ]] || continue
    imports=$(objdump -p "$binary")
    while read -r dll; do
        [[ -f "$PREFIX/bin/$dll" ]] && continue
        for directory in "${dll_dirs[@]}"; do
            if [[ -f "$directory/$dll" ]]; then
                cp "$directory/$dll" "$PREFIX/bin/"
                runtime+=("$PREFIX/bin/$dll")
                break
            fi
        done
        case "$dll" in
            libdav1d*.dll|libxml2*.dll|libsrt*.dll|librist*.dll)
                if [[ ! -f "$PREFIX/bin/$dll" ]]; then
                    echo "[ERROR] Missing runtime dependency $dll" >&2
                    exit 1
                fi ;;
        esac
    done < <(awk '/DLL Name:/ { print $3 }' <<< "$imports")
done

echo ""
echo "===== Build successful ====="
