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

## 5. Uptime and stale-data alerts

`https://foreverticker.com/api/health` returns **200** when the API, the database and the
price collector are healthy, and **503** with a list of problems otherwise (for example
"price data is 52 minutes old (collector may be stopped)"). The staleness limit is
`HEALTH_MAX_TICK_AGE_S` in `.env` (default 2700 = 45 minutes).

Point a free external monitor at it so you hear about outages you aren't watching for:

1. Create a free account at an uptime service such as UptimeRobot or Better Stack.
2. Add an **HTTP(s)** monitor for `https://foreverticker.com/api/health`, checking every
   5 minutes, alerting when the status is not 200.
3. Add your email (and the phone app, if you want push alerts) as the alert contact.

Run the monitor from outside your network so it also catches the tunnel or the server being down.

## 6. Check that backups restore

A backup you've never restored isn't proven. Once a month (and after any change to
`backup_db.py`):

```bash
cd /srv/foreverticker
sudo -u foreverticker venv/bin/python verify_backup.py              # newest local backup
# and the off-site copy, downloaded as root since rclone's config lives there:
sudo rclone copy <remote>:<path>/<newest>.db.gz /tmp/ && sudo -u foreverticker venv/bin/python verify_backup.py /tmp/<newest>.db.gz
```

It restores into a temporary folder (never the live database), runs SQLite's integrity
check, confirms the core tables have rows, and loads the API against the copy.

## 7. Upgrading Python packages

Package versions are pinned in `requirements.txt`. Never run `pip install -U` on the
server. To upgrade, change the pin in a pull request, wait for CI to pass, merge, then:

```bash
cd /srv/foreverticker && sudo -u foreverticker git pull
sudo -u foreverticker venv/bin/pip install -r requirements.txt
sudo systemctl restart foreverticker-web.service
curl -fsS https://foreverticker.com/api/health
```
