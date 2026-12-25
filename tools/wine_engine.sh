#!/bin/sh
# Smoke test: run the bundled Windows engine under Wine. Reads JSON lines on stdin.
exec env -i HOME="$HOME" LANG=C.UTF-8 LC_ALL=C.UTF-8 PATH=/usr/bin:/bin WINEPREFIX="${WINEPREFIX:-$HOME/.wine}" WINEDEBUG=-all wine "$(dirname "$0")/../build/engine/python/python.exe" -u -I -m gurt_engine.server 2>&1
