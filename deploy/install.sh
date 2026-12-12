#!/bin/bash
# Install or update ForeverTicker v2 on the server from this checkout.
#   cd /opt/foreverticker/src && git pull && sudo deploy/install.sh
# Copies code into place, reloads systemd and restarts the website. Database
# schema changes are never applied here; they are run by hand, one at a time.
set -euo pipefail
cd "$(dirname "$0")/.."
OPT=/opt/foreverticker

install -d -m 755 "$OPT/collector" "$OPT/engine" "$OPT/gamesync" "$OPT/floor" "$OPT/web" "$OPT/sql" "$OPT/bin"
install -m 755 server/collect.py  "$OPT/collector/collect.py"
install -m 755 server/engine.py   "$OPT/engine/engine.py"
install -m 755 server/gamesync.py "$OPT/gamesync/gamesync.py"
install -m 755 server/import_vendor_items.py "$OPT/gamesync/import_vendor_items.py"
install -m 755 server/recipe_watch.py "$OPT/gamesync/recipe_watch.py"
install -m 755 server/floor_ingest.py "$OPT/floor/floor_ingest.py"
install -m 700 server/backup.sh   "$OPT/bin/backup.sh"
install -m 644 sql/schema.sql sql/retention.sql "$OPT/sql/"
install -m 644 web/*.py "$OPT/web/"
rm -rf "$OPT/web/static.new"
cp -r web/static "$OPT/web/static.new"
# Stamp app.js / styles.css with their content hash so browsers and Cloudflare
# fetch the new files after every deploy (index.html itself is sent no-cache).
for f in app.js styles.css; do
  h=$(sha256sum "$OPT/web/static.new/$f" | cut -c1-10)
  sed -i "s#/static/$f\"#/static/$f?v=$h\"#" "$OPT/web/static.new/index.html" "$OPT/web/static.new/legal.html" 2>/dev/null || true
done
chmod -R a+rX "$OPT/web/static.new"
rm -rf "$OPT/web/static.old"
[ -d "$OPT/web/static" ] && mv "$OPT/web/static" "$OPT/web/static.old"
mv "$OPT/web/static.new" "$OPT/web/static"
rm -rf "$OPT/web/static.old"

install -m 644 deploy/systemd/ft-*.service deploy/systemd/ft-*.timer /etc/systemd/system/
systemctl daemon-reload
# pick up changed schedules on timers that are already running
for t in /etc/systemd/system/ft-*.timer; do
  n=$(basename "$t"); systemctl is-active --quiet "$n" && systemctl restart "$n"
done
systemctl restart ft-web

echo "installed $(git rev-parse --short HEAD)"
sha256sum "$OPT/collector/collect.py" "$OPT/engine/engine.py" "$OPT/gamesync/gamesync.py" "$OPT/web/api.py" "$OPT/web/leveling.py" | cut -c1-12
sleep 2
systemctl is-active ft-web
