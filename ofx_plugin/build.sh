#!/bin/sh
# Cross-compile with MinGW-w64 (posix threads). In MSYS2 on Windows, set CXX=g++.
set -e
cd "$(dirname "$0")"
${PYTHON:-python3} ../tools/gen_looks.py
OUT=../build/GurtColor.ofx.bundle/Contents/Win64
mkdir -p "$OUT"
CXX=${CXX:-x86_64-w64-mingw32-g++-posix}
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
F="-std=c++17 -O3 -fno-math-errno -D_USE_MATH_DEFINES -DNOMINMAX -DWINDOWS -Iinclude -I../native -Wall -Wno-psabi -Wno-misleading-indentation"
"$CXX" $F -msse4.1 -c -o "$TMP/a.o" GurtColor.cpp
"$CXX" $F -mavx2 -mfma -fno-trapping-math -Wa,-muse-unaligned-vector-move -c -o "$TMP/wide.o" wide.cpp
# wide.o goes last: for shared bits of the standard library the linker keeps the first copy it sees, and that one must run everywhere
"$CXX" -shared -static -s -o "$OUT/GurtColor.ofx" "$TMP/a.o" "$TMP/wide.o"
