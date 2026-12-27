#!/bin/sh
# Cross-compile with MinGW-w64 (posix threads). In MSYS2 on Windows, set CXX=g++.
set -e
cd "$(dirname "$0")"
${PYTHON:-python3} ../tools/gen_looks.py
OUT=../build/GurtColor.ofx.bundle/Contents/Win64
mkdir -p "$OUT"
${CXX:-x86_64-w64-mingw32-g++-posix} -std=c++17 -O3 -fno-math-errno -msse4.1 -D_USE_MATH_DEFINES -DNOMINMAX -DWINDOWS -Iinclude -I../native -Wall -Wno-psabi -Wno-misleading-indentation -shared -static -s -o "$OUT/GurtColor.ofx" GurtColor.cpp
