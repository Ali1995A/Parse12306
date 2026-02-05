#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from server import db as dbmod
from server.parse12306_client import HttpClient, STATION_URL, parse_station_js


def main() -> int:
    p = argparse.ArgumentParser(description="Sync 12306 station list into SQLite.")
    p.add_argument("--db", default="output/parse12306.sqlite", help="SQLite path")
    p.add_argument("--cache-dir", default="output/http_cache", help="HTTP cache dir")
    p.add_argument("--no-cache", action="store_true", help="bypass HTTP cache")
    args = p.parse_args()

    conn = dbmod.open_db(Path(args.db))
    http = HttpClient(cache_dir=Path(args.cache_dir))
    js = http.get_text(STATION_URL, use_cache=not args.no_cache)
    stations = parse_station_js(js)
    n = dbmod.upsert_stations(conn, stations)
    print(f"stations upserted: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

