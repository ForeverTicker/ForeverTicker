#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/root/foreverticker"
CS_FILE="$APP_DIR/addon/ForeverTickerApp.cs"
TOC_FILE="$APP_DIR/addon/ForeverTicker.toc"
API_FILE="$APP_DIR/api.py"
OUT_EXE="$APP_DIR/addon/ForeverTicker.exe"

"$APP_DIR/venv/bin/python" - <<'PY'
import re
from pathlib import Path

cs_path = Path("/root/foreverticker/addon/ForeverTickerApp.cs")
toc_path = Path("/root/foreverticker/addon/ForeverTicker.toc")
api_path = Path("/root/foreverticker/api.py")

cs = cs_path.read_text(encoding="utf-8")
m_comp = re.search(r'public const string CompanionVersion = "(\d+\.\d+\.\d+-alpha\.)(\d+)";', cs)
if not m_comp:
    raise SystemExit("CompanionVersion constant not found in ForeverTickerApp.cs")
new_comp = f"{m_comp.group(1)}{int(m_comp.group(2)) + 1}"
cs = re.sub(
    r'(public const string CompanionVersion = ")\d+\.\d+\.\d+-alpha\.\d+(";)',
    rf'\g<1>{new_comp}\g<2>',
    cs,
    count=1,
)
cs_path.write_text(cs, encoding="utf-8")

toc = toc_path.read_text(encoding="utf-8")
m_toc = re.search(r'(## Version:\s*\d+\.\d+\.\d+-alpha\.)(\d+)', toc)
if not m_toc:
    raise SystemExit("## Version: not found in ForeverTicker.toc")
new_toc = f"{m_toc.group(1)}{int(m_toc.group(2)) + 1}"
toc = re.sub(r'(## Version:\s*\d+\.\d+\.\d+-alpha\.)\d+', new_toc, toc, count=1)
toc_path.write_text(toc, encoding="utf-8")

api = api_path.read_text(encoding="utf-8")
api = re.sub(
    r'("version":\s*")[^"]+(")',
    rf'\g<1>{new_comp}\g<2>',
    api,
    count=1,
)
api_path.write_text(api, encoding="utf-8")

print(f"Bumped CompanionVersion -> {new_comp} | ForeverTicker.toc -> {new_toc}")
PY

mcs -target:winexe -optimize+ \
  -out:"$OUT_EXE" \
  -r:System.Windows.Forms.dll \
  -r:System.Drawing.dll \
  -r:System.dll \
  "$CS_FILE"

systemctl restart foreverticker-web.service
sleep 1
systemctl is-active foreverticker-web.service
curl -s https://foreverticker.com/api/companion/version
echo ""
