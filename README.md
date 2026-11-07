# FFmpeg-macOS

Cross-platform FFmpeg 8.1.x build toolchain, organized per target. Despite
the historical name this repo now builds version-matched FFmpeg packages for
every platform the mediaplayer workspace needs (the workspace pins
`ffmpeg-next` 8.1 / libavcodec 62, so Homebrew's current major does not work
there).

```
macos/     shared universal (arm64 + x86_64) two-pass cross build -> ~/ffmpeg
ios/       static per-destination (iPhoneOS + Simulator) -> ~/ffmpeg-ios
android/   shared per-ABI (arm64-v8a, x86_64) -> ~/ffmpeg-android
windows/   shared build with x264/x265/opus extras
```

## macOS (host player package)

```bash
git clone https://github.com/FFmpeg/FFmpeg.git ffmpeg-8.1.3
(cd ffmpeg-8.1.3 && git checkout n8.1.3)

python3 macos/make_compile.py --ffmpeg_dir ffmpeg-8.1.3 --target_dir ffmpeg-build
python3 macos/make_universal.py  --dir ffmpeg-build
bash    macos/install_to_prefix.sh            # deploys to ~/ffmpeg (backs up)
python3 macos/package.py --dir ffmpeg-build --tag n8.1.3   # zip artifact
```

`make_compile.py` runs a two-pass cross compile (arm64, then x86_64) into
per-arch install trees; `make_universal.py` lipo-merges them;
`install_to_prefix.sh` copies to `~/ffmpeg`, repairs install names
(@rpath/@executable_path) and pkgconfig prefixes, and verifies the result.

## iOS (device + simulator, static)

```bash
python3 ios/build_ffmpeg.py build-all          # fetch + iphoneos/arm64 + simulator/arm64
python3 ios/build_ffmpeg.py build --destination iphonesimulator-x86_64
```

Installs into `~/ffmpeg-ios/<platform>/<arch>/{include,lib}`. VideoToolbox
and AudioToolbox stay off (the first iOS milestone decodes in software and
the final link stays free of unused frameworks); SecureTransport keeps
https working.

## Android (per-ABI shared)

```bash
python3 android/build_ffmpeg.py build-all      # arm64-v8a + x86_64
python3 android/build_ffmpeg.py build --abi arm64-v8a
```

Installs into `~/ffmpeg-android/<abi>/{include,lib}` using the NDK clang
toolchain (API 31). `ANDROID_HOME` defaults to `~/Android/sdk`.

## Windows

See `windows/` (ffmpeg + x264/x265/opus/nv-codec-headers build scripts).

## CI

`.github/workflows/build.yml` builds the macOS universal zip via the
`macos/` scripts and attaches it to tag releases.

## Source trees and artifacts

`ffmpeg-8.1.3/` (source) and `ffmpeg-build/` (per-arch install trees) are
local, gitignored working directories.
