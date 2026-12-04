#!/usr/bin/env python3
import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import csv
import io
import os
import sqlite3
import urllib.parse
import requests

DB_PATH = os.path.join(_HERE, "foreverticker.db")
ENV_PATH = os.path.join(_HERE, ".env")
DEFAULT_SHEET_ID = "1T55FcVg0vNNgVVzKPWw0hfmlV3heyacuFXjQZ_HNb_E"


def load_env(path: str) -> None:
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def parse_int(raw: str) -> int:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def parse_float(raw: str) -> float:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_sale_rate(raw: str) -> float:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0.0
    is_pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        val = float(s)
    except ValueError:
        return 0.0
    if is_pct or val > 1.0:
        val = val / 100.0
    return round(max(0.0, min(1.0, val)), 4)


def main() -> None:
    load_env(ENV_PATH)
    sheet_id = os.environ.get("MASTER_SHEET_ID", DEFAULT_SHEET_ID).strip()

    url = (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={urllib.parse.quote('TSM_Region')}"
    )
    resp = requests.get(url, timeout=45)
    resp.raise_for_status()
    rows = list(csv.reader(io.StringIO(resp.text)))

    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tsm_region (
            item_id        INTEGER PRIMARY KEY,
            name           TEXT,
            market_value   INTEGER DEFAULT 0,
            historical     INTEGER DEFAULT 0,
            avg_sale_price INTEGER DEFAULT 0,
            sale_rate      REAL DEFAULT 0.0,
            sold_per_day   REAL DEFAULT 0.0,
            updated_at     TEXT
        )
    """)

    batch = []
    for row in rows[1:]:
        if len(row) < 8:
            continue
        iid = parse_int(row[0])
        if iid <= 0:
            continue
        batch.append((
            iid,
            row[1].strip(),
            parse_int(row[2]),
            parse_int(row[3]),
            parse_int(row[4]),
            parse_sale_rate(row[5]),
            round(parse_float(row[6]), 2),
            row[7].strip(),
        ))

    conn.executemany(
        """INSERT OR REPLACE INTO tsm_region
           (item_id, name, market_value, historical, avg_sale_price, sale_rate, sold_per_day, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        batch,
    )
    conn.commit()

    print(f"Synced {len(batch)} TSM_Region items into {DB_PATH}")
    for sample in ("Flask of the Titans", "Mithril Tube", "Black Lotus"):
        rec = conn.execute(
            "SELECT item_id, sale_rate, sold_per_day, avg_sale_price FROM tsm_region WHERE lower(name) = lower(?)",
            (sample,),
        ).fetchone()
        if rec:
            print(f"  -> {sample} (#{rec[0]}): {rec[2]} sold/day | {rec[1]*100:.1f}% sale rate | avg sale {rec[3]/10000:.2f}g")
    conn.close()


if __name__ == "__main__":
    main()
