# Deploying the ForeverTicker server

These steps apply the security changes from the December 2026 audit. Run them
once on the server after merging the `audit-fixes` branch.

## 1. Settings in `.env`

Copy the new keys from `.env.example` into your existing `.env`:

```bash
# A long random secret for hashing visitor IPs (generate once, never share)
echo "STATS_SALT=$(openssl rand -hex 32)" >> .env
# Your own IP(s), so your visits don't count in stats (comma-separated)
echo "ANALYTICS_EXCLUDED_IPS=<your home IP>" >> .env
# Public half of the update-signing key (see docs/RELEASING.md)
echo "UPDATE_PUBLIC_MODULUS=<hex modulus>" >> .env
```

Optional: `VISIT_RETENTION_DAYS` (default 30), `TICK_RETENTION_DAYS` (default 30),
`CROWD_MIN_CONTRIBUTORS` (default 2), `DEFAULT_HOUSE_ID` (default 110).

## 2. Run as an unprivileged user, bound to localhost

The app used to run as root from `/root/foreverticker` and listen on
`0.0.0.0:8484`. Anyone who could reach that port directly could bypass
Cloudflare and spoof client IPs.

```bash
sudo useradd --system --home /srv/foreverticker --shell /usr/sbin/nologin foreverticker
sudo systemctl stop foreverticker-web.service
sudo mkdir -p /srv/foreverticker
sudo rsync -a /root/foreverticker/ /srv/foreverticker/
sudo chown -R foreverticker:foreverticker /srv/foreverticker
sudo cp /srv/foreverticker/deploy/foreverticker-web.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now foreverticker-web.service
```

Point `cloudflared` at `http://127.0.0.1:8484` (it already uses localhost if it
runs on the same machine). Move any cron jobs (collector, TSM sync, backups,
`fetch_release.py`) to the `foreverticker` user's crontab and the new path.

Block the port from outside as a second layer:

```bash
sudo ufw deny 8484
```

## 3. Dependencies

```bash
cd /srv/foreverticker
sudo -u foreverticker venv/bin/pip install -r requirements.txt
```

If the venv was created under `/root`, recreate it in place:
`sudo -u foreverticker python3 -m venv venv`.

## 4. First run after the upgrade

- The first `collector.py` run creates `latest_ticks`, backfills it, and drops a
  duplicate index. The first daily prune deletes raw ticks older than 30 days;
  afterwards run `sqlite3 foreverticker.db "VACUUM;"` once (with the service
  stopped) to reclaim disk space.
- On startup the API rolls up any existing crowd scans into `crowd_item_stats`
  in the background.
- Run `venv/bin/python fetch_release.py` after the first signed release so
  older companions update to the GitHub build.
- Delete the old server-built exe if `fetch_release.py` hasn't replaced it yet:
  `rm addon/ForeverTicker.exe`. Old companions then simply report no update.
