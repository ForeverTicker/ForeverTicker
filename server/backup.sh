#!/bin/bash
# Nightly backup: database dump plus code and config, encrypted with restic to Cloudflare R2.
# Secrets live in /etc/foreverticker/backup.env (mode 600), never in this repo.
set -euo pipefail
set -a; . /etc/foreverticker/backup.env; set +a
DUMP=/var/backups/foreverticker/forever.dump
runuser -u postgres -- pg_dump -Fc -d forever > "$DUMP"
restic backup --tag nightly --host foreverticker-v2 "$DUMP" /opt/foreverticker /etc/foreverticker
restic forget --tag nightly --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
echo "backup ok $(date -u +%FT%TZ)"
