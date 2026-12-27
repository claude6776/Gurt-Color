#!/bin/sh
# Builds the export renderer next to the engine: Linux for tests, Windows with MinGW-w64 (CXX=g++ in MSYS2).
# Two versions, because AVX2 is much faster and not every PC has it. native.py picks one.
set -e
cd "$(dirname "$0")"
OUT=../engine/gurt_engine
F="-std=c++17 -O3 -fno-math-errno -fno-trapping-math -shared -Wall -Wno-psabi"
# Windows only keeps the stack 16-byte aligned, and GCC forgets that when it spills 32-byte values
UA="-Wa,-muse-unaligned-vector-move"
build() { "$1" $F $3 -msse4.1 -o "$OUT/gurt_render.$2" render.cpp $4; "$1" $F $3 -mavx2 -mfma -o "$OUT/gurt_render_avx2.$2" render.cpp $4; }
case "$(uname -s)" in
  Linux) build "${HOSTCXX:-g++}" so "-fPIC -fvisibility=hidden" "-pthread"; WCXX=${CXX:-x86_64-w64-mingw32-g++-posix}; command -v "$WCXX" >/dev/null && build "$WCXX" dll "-DNOMINMAX -static -s $UA" "" ;;
  *) build "${CXX:-g++}" dll "-DNOMINMAX -static -s $UA" "" ;;
esac
ls -l "$OUT"/gurt_render*
