#!/usr/bin/env bash
# Run with bash on Ubuntu 24.04, with git, make, gcc-mingw-w64-x86-64
# and binutils-mingw-w64-x86-64 installed. Outputs go into a new folder.
set -euo pipefail
revision=74e4393595cf2b5857f0da925c4e0dd74ea306e5
out="$PWD/media-tool"
mkdir "$out"
work=$(mktemp -d)
src="$work/ffmpeg-9.1"
if [[ -d ffmpeg-9.1 && -f ffmpeg-9.1/configure ]]; then
  cp -R ffmpeg-9.1 "$src"
else
  git init -q "$work/upstream"
  git -C "$work/upstream" fetch --depth=1 https://github.com/FFmpeg/FFmpeg.git refs/tags/n9.1
  test "$(git -C "$work/upstream" rev-parse 'FETCH_HEAD^{commit}')" = "$revision"
  git -C "$work/upstream" archive --prefix=ffmpeg-9.1/ "$revision" | tar -xf - -C "$work"
fi
cp "$0" "$work/ffmpeg.sh"
cp "$src/COPYING.LGPLv2.1" "$out/FFmpeg-LGPL-2.1.txt"
tar -C "$work" -czf "$out/FFmpeg-9.1-source.tar.gz" ffmpeg-9.1 ffmpeg.sh
cd "$src"
./configure --arch=x86_64 --target-os=mingw32 --enable-cross-compile \
  --cross-prefix=x86_64-w64-mingw32- --extra-ldflags=-static \
  --disable-autodetect --disable-network --disable-doc --disable-debug \
  --disable-x86asm --disable-pthreads --disable-shared --enable-static \
  --disable-ffprobe --disable-ffplay --disable-everything --enable-ffmpeg \
  --enable-protocol=file --enable-demuxer=mov --enable-muxer=mp4 \
  --enable-parser=aac,h264,hevc,av1,vp9 --enable-bsf=aac_adtstoasc \
  --enable-decoder=aac,h264,hevc,av1,vp9,opus
for option in GPL NONFREE VERSION3 NETWORK; do
  grep -qx "#define CONFIG_${option} 0" config.h
done
make -j"$(nproc)" ffmpeg.exe
cp ffmpeg.exe "$out/ffmpeg.exe"
x86_64-w64-mingw32-objdump -p ffmpeg.exe | grep 'DLL Name' > "$out/imports.txt"
if grep -Ei 'libgcc|libwinpthread|libstdc' "$out/imports.txt"; then
  echo "Unexpected runtime library dependency" >&2
  exit 1
fi
