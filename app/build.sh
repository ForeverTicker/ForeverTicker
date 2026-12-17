#!/bin/sh
# Builds ForeverTickerFloor.exe (Windows, .NET Framework 4.8) on Linux with Mono's mcs,
# or on Windows with the csc.exe that ships with .NET Framework (same arguments).
# Usage: app/build.sh [out dir]   (default: app/dist)
set -e
cd "$(dirname "$0")"
OUT="${1:-dist}"
mkdir -p "$OUT"
R="${FT_REFS:-/usr/lib/mono/4.8-api}"
mcs -nostdlib -noconfig -sdk:4.5 -target:winexe -optimize+ -out:"$OUT/ForeverTickerFloor.exe" \
  -r:$R/mscorlib.dll -r:$R/System.dll -r:$R/System.Core.dll -r:$R/System.Drawing.dll \
  -r:$R/System.Windows.Forms.dll -r:$R/System.Web.Extensions.dll -r:$R/System.IO.Compression.dll \
  -r:$R/System.Xml.dll ForeverTicker/*.cs
echo "built $OUT/ForeverTickerFloor.exe"
