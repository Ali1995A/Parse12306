#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = ROOT / "output"


STATION_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"
LEFTTICKET_INIT_URL = "https://kyfw.12306.cn/otn/leftTicket/init"
LEFTTICKET_QUERY_FALLBACK = "leftTicket/queryG"
TIMETABLE_URL = "https://kyfw.12306.cn/otn/czxx/queryByTrainNo"


UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
]


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def _parse_date(value: str) -> str:
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"Invalid date: {value} (expected YYYY-MM-DD)") from exc
    return value


@dataclass(frozen=True)
class Station:
    py_code: str
    name: str
    telecode: str
    pinyin: str
    py: str
    sid: int | None
    city_code: str | None
    city_name: str | None
    raw_fields: list[str]


@dataclass(frozen=True)
class TicketTrain:
    date: str
    from_code: str
    to_code: str
    train_no: str
    train_code: str
    start_time: str | None
    arrive_time: str | None
    duration: str | None
    raw: str


class Parse12306Error(RuntimeError):
    pass


class HttpClient:
    def __init__(
        self,
        *,
        cache_dir: Path,
        timeout_s: float = 20.0,
        sleep_s: float = 0.2,
        jitter_s: float = 0.2,
        retries: int = 3,
        verify_tls: bool = True,
    ) -> None:
        self.cache_dir = cache_dir
        self.timeout_s = timeout_s
        self.sleep_s = sleep_s
        self.jitter_s = jitter_s
        self.retries = retries
        self.verify_tls = verify_tls
        self.session = requests.Session()
        self.left_ticket_path: str | None = None

    def _headers(self, *, referer: str | None = None) -> dict[str, str]:
        headers = {
            "User-Agent": random.choice(UA_POOL),
            "Accept": "application/json, text/plain, */*",
        }
        if referer:
            headers["Referer"] = referer
        return headers

    def _sleep(self) -> None:
        time.sleep(max(0.0, self.sleep_s + random.random() * self.jitter_s))

    def get_text(self, url: str, *, referer: str | None = None, use_cache: bool = True) -> str:
        cache_key = _sha256(f"GET:text:{url}")
        cache_path = self.cache_dir / f"{cache_key}.txt"
        if use_cache and cache_path.exists():
            return cache_path.read_text(encoding="utf-8", errors="replace")

        last_err: Exception | None = None
        for attempt in range(self.retries + 1):
            self._sleep()
            try:
                resp = self.session.get(
                    url,
                    headers=self._headers(referer=referer),
                    timeout=self.timeout_s,
                    verify=self.verify_tls,
                    allow_redirects=True,
                )
                resp.raise_for_status()
                text = resp.text
                _ensure_dir(self.cache_dir)
                cache_path.write_text(text, encoding="utf-8")
                return text
            except Exception as exc:
                last_err = exc
                if attempt >= self.retries:
                    break
                time.sleep(0.5 * (2**attempt))
        raise Parse12306Error(f"GET failed: {url}") from last_err

    def get_json(self, url: str, *, referer: str | None = None, use_cache: bool = True) -> Any:
        cache_key = _sha256(f"GET:json:{url}")
        cache_path = self.cache_dir / f"{cache_key}.json"
        if use_cache and cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))

        last_err: Exception | None = None
        for attempt in range(self.retries + 1):
            self._sleep()
            try:
                resp = self.session.get(
                    url,
                    headers=self._headers(referer=referer),
                    timeout=self.timeout_s,
                    verify=self.verify_tls,
                    allow_redirects=True,
                )
                resp.raise_for_status()
                data = resp.json()
                _ensure_dir(self.cache_dir)
                cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                return data
            except Exception as exc:
                last_err = exc
                if attempt >= self.retries:
                    break
                time.sleep(0.5 * (2**attempt))
        raise Parse12306Error(f"GET JSON failed: {url}") from last_err

    def ensure_left_ticket_path(self) -> str:
        if self.left_ticket_path:
            return self.left_ticket_path
        html = self.get_text(LEFTTICKET_INIT_URL, referer=None, use_cache=False)
        # Example: var CLeftTicketUrl = 'leftTicket/queryG';
        m = re.search(r"CLeftTicketUrl\s*=\s*'([^']+)'", html)
        self.left_ticket_path = m.group(1) if m else LEFTTICKET_QUERY_FALLBACK
        return self.left_ticket_path


def open_db(db_path: Path) -> sqlite3.Connection:
    _ensure_dir(db_path.parent)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS stations (
          telecode TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          pinyin TEXT,
          py TEXT,
          py_code TEXT,
          sid INTEGER,
          city_code TEXT,
          city_name TEXT,
          raw_fields TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trains (
          date TEXT NOT NULL,
          from_code TEXT NOT NULL,
          to_code TEXT NOT NULL,
          train_no TEXT NOT NULL,
          train_code TEXT NOT NULL,
          start_time TEXT,
          arrive_time TEXT,
          duration TEXT,
          raw TEXT NOT NULL,
          fetched_at TEXT NOT NULL,
          PRIMARY KEY (date, from_code, to_code, train_no, train_code)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS timetables (
          date TEXT NOT NULL,
          train_no TEXT NOT NULL,
          from_code TEXT NOT NULL,
          to_code TEXT NOT NULL,
          raw_json TEXT NOT NULL,
          fetched_at TEXT NOT NULL,
          PRIMARY KEY (date, train_no)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS timetable_stops (
          date TEXT NOT NULL,
          train_no TEXT NOT NULL,
          station_no INTEGER NOT NULL,
          station_name TEXT NOT NULL,
          arrive_time TEXT,
          start_time TEXT,
          stopover_time TEXT,
          is_enabled INTEGER,
          PRIMARY KEY (date, train_no, station_no)
        )
        """
    )
    conn.commit()
    return conn


def parse_station_js(text: str) -> list[Station]:
    text = text.strip()
    m = re.search(r"station_names\s*=\s*'(.+?)'\s*;", text, re.DOTALL)
    if not m:
        # Some versions have: var station_names ='...';
        m = re.search(r"var\s+station_names\s*=\s*'(.+?)'\s*;", text, re.DOTALL)
    if not m:
        raise Parse12306Error("Unable to locate station_names payload in station_name.js")

    payload = m.group(1)
    stations: list[Station] = []
    for chunk in payload.split("@"):
        chunk = chunk.strip()
        if not chunk:
            continue
        fields = chunk.split("|")
        if len(fields) < 6:
            continue

        py_code = fields[0]
        name = fields[1]
        telecode = fields[2]
        pinyin = fields[3] if len(fields) > 3 else ""
        py = fields[4] if len(fields) > 4 else ""

        sid: int | None = None
        try:
            sid = int(fields[5])
        except Exception:
            sid = None

        city_code = fields[6] if len(fields) > 6 and fields[6] else None
        city_name = fields[7] if len(fields) > 7 and fields[7] else None

        stations.append(
            Station(
                py_code=py_code,
                name=name,
                telecode=telecode,
                pinyin=pinyin,
                py=py,
                sid=sid,
                city_code=city_code,
                city_name=city_name,
                raw_fields=fields,
            )
        )
    return stations


def upsert_stations(conn: sqlite3.Connection, stations: Iterable[Station]) -> int:
    cur = conn.cursor()
    count = 0
    for st in stations:
        cur.execute(
            """
            INSERT INTO stations (telecode, name, pinyin, py, py_code, sid, city_code, city_name, raw_fields)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(telecode) DO UPDATE SET
              name=excluded.name,
              pinyin=excluded.pinyin,
              py=excluded.py,
              py_code=excluded.py_code,
              sid=excluded.sid,
              city_code=excluded.city_code,
              city_name=excluded.city_name,
              raw_fields=excluded.raw_fields
            """,
            (
                st.telecode,
                st.name,
                st.pinyin,
                st.py,
                st.py_code,
                st.sid,
                st.city_code,
                st.city_name,
                json.dumps(st.raw_fields, ensure_ascii=False),
            ),
        )
        count += 1
    conn.commit()
    return count


def export_stations_tsv(stations: Iterable[Station], out_path: Path) -> None:
    _ensure_dir(out_path.parent)
    with out_path.open("w", encoding="utf-8") as f:
        f.write("telecode\tname\tpinyin\tpy\tpy_code\tsid\tcity_code\tcity_name\n")
        for st in stations:
            f.write(
                f"{st.telecode}\t{st.name}\t{st.pinyin}\t{st.py}\t{st.py_code}\t"
                f"{'' if st.sid is None else st.sid}\t{st.city_code or ''}\t{st.city_name or ''}\n"
            )


def left_ticket_query_url(path: str, *, date: str, from_code: str, to_code: str, purpose_codes: str) -> str:
    return (
        f"https://kyfw.12306.cn/otn/{path}"
        f"?leftTicketDTO.train_date={date}"
        f"&leftTicketDTO.from_station={from_code}"
        f"&leftTicketDTO.to_station={to_code}"
        f"&purpose_codes={purpose_codes}"
    )


def parse_left_ticket_trains(data: dict[str, Any], *, date: str, from_code: str, to_code: str) -> list[TicketTrain]:
    if not data.get("status", False):
        raise Parse12306Error(f"leftTicket status=false: {data!r}")
    result = data.get("data", {}).get("result", []) or []

    trains: list[TicketTrain] = []
    for row in result:
        parts = row.split("|")
        if len(parts) < 11:
            continue
        train_no = parts[2]
        train_code = parts[3]
        start_time = parts[8] if len(parts) > 8 else None
        arrive_time = parts[9] if len(parts) > 9 else None
        duration = parts[10] if len(parts) > 10 else None
        trains.append(
            TicketTrain(
                date=date,
                from_code=from_code,
                to_code=to_code,
                train_no=train_no,
                train_code=train_code,
                start_time=start_time,
                arrive_time=arrive_time,
                duration=duration,
                raw=row,
            )
        )
    return trains


def save_trains(conn: sqlite3.Connection, trains: Iterable[TicketTrain]) -> int:
    cur = conn.cursor()
    count = 0
    fetched_at = _now_iso()
    for t in trains:
        cur.execute(
            """
            INSERT OR IGNORE INTO trains
              (date, from_code, to_code, train_no, train_code, start_time, arrive_time, duration, raw, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                t.date,
                t.from_code,
                t.to_code,
                t.train_no,
                t.train_code,
                t.start_time,
                t.arrive_time,
                t.duration,
                t.raw,
                fetched_at,
            ),
        )
        count += 1
    conn.commit()
    return count


def query_left_ticket(
    http: HttpClient,
    *,
    date: str,
    from_code: str,
    to_code: str,
    purpose_codes: str = "ADULT",
    use_cache: bool = True,
) -> dict[str, Any]:
    path = http.ensure_left_ticket_path()
    url = left_ticket_query_url(path, date=date, from_code=from_code, to_code=to_code, purpose_codes=purpose_codes)
    return http.get_json(url, referer=LEFTTICKET_INIT_URL, use_cache=use_cache)


def query_timetable(
    http: HttpClient,
    *,
    date: str,
    train_no: str,
    from_code: str,
    to_code: str,
    use_cache: bool = True,
) -> dict[str, Any]:
    url = (
        f"{TIMETABLE_URL}?train_no={train_no}"
        f"&from_station_telecode={from_code}"
        f"&to_station_telecode={to_code}"
        f"&depart_date={date}"
    )
    return http.get_json(url, referer=LEFTTICKET_INIT_URL, use_cache=use_cache)


def save_timetable(conn: sqlite3.Connection, *, date: str, train_no: str, from_code: str, to_code: str, data: dict[str, Any]) -> None:
    fetched_at = _now_iso()
    conn.execute(
        """
        INSERT INTO timetables (date, train_no, from_code, to_code, raw_json, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(date, train_no) DO UPDATE SET
          from_code=excluded.from_code,
          to_code=excluded.to_code,
          raw_json=excluded.raw_json,
          fetched_at=excluded.fetched_at
        """,
        (date, train_no, from_code, to_code, json.dumps(data, ensure_ascii=False), fetched_at),
    )
    stops = data.get("data", {}).get("data", []) or []
    for stop in stops:
        try:
            station_no = int(stop.get("station_no"))
        except Exception:
            continue
        conn.execute(
            """
            INSERT INTO timetable_stops
              (date, train_no, station_no, station_name, arrive_time, start_time, stopover_time, is_enabled)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date, train_no, station_no) DO UPDATE SET
              station_name=excluded.station_name,
              arrive_time=excluded.arrive_time,
              start_time=excluded.start_time,
              stopover_time=excluded.stopover_time,
              is_enabled=excluded.is_enabled
            """,
            (
                date,
                train_no,
                station_no,
                stop.get("station_name") or "",
                stop.get("arrive_time"),
                stop.get("start_time"),
                stop.get("stopover_time"),
                1 if stop.get("isEnabled", True) else 0,
            ),
        )
    conn.commit()


def pick_city_representatives(stations: list[Station]) -> dict[str, Station]:
    by_city: dict[str, list[Station]] = {}
    for st in stations:
        if not st.city_name:
            continue
        by_city.setdefault(st.city_name, []).append(st)

    reps: dict[str, Station] = {}
    for city, sts in by_city.items():
        # prefer "city" exact station name if exists, else smallest id, else stable sort by telecode
        exact = [s for s in sts if s.name == city]
        if exact:
            reps[city] = sorted(exact, key=lambda s: (s.sid is None, s.sid or 1_000_000, s.telecode))[0]
            continue
        reps[city] = sorted(sts, key=lambda s: (s.sid is None, s.sid or 1_000_000, s.telecode))[0]
    return reps


def iter_city_pairs(reps: dict[str, Station], cities: list[str]) -> Iterable[tuple[str, Station, Station]]:
    for i, from_city in enumerate(cities):
        for j, to_city in enumerate(cities):
            if i == j:
                continue
            yield (f"{from_city}->{to_city}", reps[from_city], reps[to_city])


def cmd_stations(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    cache_dir = out_dir / "cache"
    http = HttpClient(cache_dir=cache_dir, timeout_s=args.timeout, sleep_s=args.sleep, jitter_s=args.jitter, retries=args.retries, verify_tls=not args.insecure)
    js = http.get_text(STATION_URL, referer=LEFTTICKET_INIT_URL, use_cache=not args.no_cache)
    stations = parse_station_js(js)

    db_path = Path(args.db)
    conn = open_db(db_path)
    upsert_stations(conn, stations)
    export_stations_tsv(stations, Path(args.out))
    print(f"stations: {len(stations)} -> {args.out}")
    print(f"db: {db_path}")
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    cache_dir = out_dir / "cache"
    http = HttpClient(cache_dir=cache_dir, timeout_s=args.timeout, sleep_s=args.sleep, jitter_s=args.jitter, retries=args.retries, verify_tls=not args.insecure)
    conn = open_db(Path(args.db))

    data = query_left_ticket(http, date=args.date, from_code=args.from_code, to_code=args.to_code, purpose_codes=args.purpose, use_cache=not args.no_cache)
    trains = parse_left_ticket_trains(data, date=args.date, from_code=args.from_code, to_code=args.to_code)
    save_trains(conn, trains)

    _ensure_dir(Path(args.out).parent)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(f"query: {args.from_code}->{args.to_code} {args.date} trains={len(trains)} -> {args.out}")
    return 0


def cmd_timetable(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    cache_dir = out_dir / "cache"
    http = HttpClient(cache_dir=cache_dir, timeout_s=args.timeout, sleep_s=args.sleep, jitter_s=args.jitter, retries=args.retries, verify_tls=not args.insecure)
    conn = open_db(Path(args.db))

    data = query_timetable(
        http,
        date=args.date,
        train_no=args.train_no,
        from_code=args.from_code,
        to_code=args.to_code,
        use_cache=not args.no_cache,
    )
    save_timetable(conn, date=args.date, train_no=args.train_no, from_code=args.from_code, to_code=args.to_code, data=data)
    _ensure_dir(Path(args.out).parent)
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    stops = data.get("data", {}).get("data", []) or []
    print(f"timetable: {args.train_no} stops={len(stops)} -> {args.out}")
    return 0


def cmd_crawl(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    cache_dir = out_dir / "cache"
    http = HttpClient(
        cache_dir=cache_dir,
        timeout_s=args.timeout,
        sleep_s=args.sleep,
        jitter_s=args.jitter,
        retries=args.retries,
        verify_tls=not args.insecure,
    )
    conn = open_db(Path(args.db))

    # Ensure station cache is ready
    js = http.get_text(STATION_URL, referer=LEFTTICKET_INIT_URL, use_cache=not args.no_cache)
    stations = parse_station_js(js)
    upsert_stations(conn, stations)

    reps = pick_city_representatives(stations)
    city_counts: dict[str, int] = {}
    for st in stations:
        if st.city_name:
            city_counts[st.city_name] = city_counts.get(st.city_name, 0) + 1

    seeds = [c.strip() for c in (args.seed_city or []) if c.strip()]
    for c in seeds:
        if c not in reps:
            print(f"warn: seed city not found in station list: {c}", file=sys.stderr)

    ranked = sorted(reps.keys(), key=lambda c: (-city_counts.get(c, 0), c))
    cities = []
    for c in seeds + ranked:
        if c in reps and c not in cities:
            cities.append(c)

    if args.city_limit is not None:
        cities = cities[: args.city_limit]

    pairs = list(iter_city_pairs(reps, cities))
    if args.max_pairs is not None:
        pairs = pairs[: args.max_pairs]

    print(f"crawl: date={args.date} city_reps={len(reps)} cities_used={len(cities)} pairs={len(pairs)}")

    # Crawl leftTicket for pairs, store trains and remember a representative (train_no -> from/to) for timetable query
    train_segments: dict[str, tuple[str, str]] = {}
    total_trains = 0
    for idx, (label, from_st, to_st) in enumerate(pairs, start=1):
        try:
            data = query_left_ticket(http, date=args.date, from_code=from_st.telecode, to_code=to_st.telecode, purpose_codes=args.purpose, use_cache=not args.no_cache)
            trains = parse_left_ticket_trains(data, date=args.date, from_code=from_st.telecode, to_code=to_st.telecode)
            save_trains(conn, trains)
            total_trains += len(trains)
            for t in trains:
                train_segments.setdefault(t.train_no, (t.from_code, t.to_code))
        except Exception as exc:
            print(f"[{idx}/{len(pairs)}] pair failed {label}: {exc}", file=sys.stderr)
            continue

        if idx % max(1, args.progress_every) == 0:
            print(f"[{idx}/{len(pairs)}] trains_total={total_trains} unique_train_no={len(train_segments)}")

        if args.max_trains is not None and len(train_segments) >= args.max_trains:
            break

    # Fetch timetables (unique train_no)
    out_day_dir = out_dir / args.date
    _ensure_dir(out_day_dir / "timetables")
    train_nos = list(train_segments.keys())
    if args.max_timetables is not None:
        train_nos = train_nos[: args.max_timetables]

    ok = 0
    for i, train_no in enumerate(train_nos, start=1):
        from_code, to_code = train_segments[train_no]
        try:
            data = query_timetable(http, date=args.date, train_no=train_no, from_code=from_code, to_code=to_code, use_cache=not args.no_cache)
            save_timetable(conn, date=args.date, train_no=train_no, from_code=from_code, to_code=to_code, data=data)
            (out_day_dir / "timetables" / f"{train_no}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            ok += 1
        except Exception as exc:
            print(f"[timetable {i}/{len(train_nos)}] failed {train_no}: {exc}", file=sys.stderr)
            continue
        if i % max(1, args.progress_every) == 0:
            print(f"[timetable {i}/{len(train_nos)}] ok={ok}")

    print(f"done: unique_train_no={len(train_segments)} timetables_ok={ok} db={args.db}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="parse12306",
        description="Fetch & parse 12306 train data (best-effort; rate-limited; cached).",
    )
    p.add_argument("--db", default=str(DEFAULT_OUT_DIR / "parse12306.sqlite"), help="SQLite db path")
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help="Output directory (cache + exports)")
    p.add_argument("--timeout", type=float, default=20.0, help="HTTP timeout seconds")
    p.add_argument("--sleep", type=float, default=0.2, help="Sleep seconds between requests")
    p.add_argument("--jitter", type=float, default=0.2, help="Random jitter seconds added to sleep")
    p.add_argument("--retries", type=int, default=3, help="Retry count")
    p.add_argument("--no-cache", action="store_true", help="Disable local HTTP cache")
    p.add_argument("--insecure", action="store_true", help="Disable TLS verification (not recommended)")

    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("stations", help="Download and parse station list")
    s.add_argument("--no-cache", action="store_true", help="Disable local HTTP cache")
    s.add_argument("--insecure", action="store_true", help="Disable TLS verification (not recommended)")
    s.add_argument("--out", default=str(DEFAULT_OUT_DIR / "stations.tsv"), help="TSV output path")
    s.set_defaults(func=cmd_stations)

    q = sub.add_parser("query", help="Query trains for a station pair and date (leftTicket)")
    q.add_argument("--no-cache", action="store_true", help="Disable local HTTP cache")
    q.add_argument("--insecure", action="store_true", help="Disable TLS verification (not recommended)")
    q.add_argument("--date", type=_parse_date, required=True)
    q.add_argument("--from", dest="from_code", required=True, help="from station telecode (e.g. BJP)")
    q.add_argument("--to", dest="to_code", required=True, help="to station telecode (e.g. SHH)")
    q.add_argument("--purpose", default="ADULT", help="purpose_codes (default ADULT)")
    q.add_argument("--out", default=str(DEFAULT_OUT_DIR / "query.json"), help="Raw JSON output path")
    q.set_defaults(func=cmd_query)

    t = sub.add_parser("timetable", help="Query timetable for a train_no and date (czxx/queryByTrainNo)")
    t.add_argument("--no-cache", action="store_true", help="Disable local HTTP cache")
    t.add_argument("--insecure", action="store_true", help="Disable TLS verification (not recommended)")
    t.add_argument("--date", type=_parse_date, required=True)
    t.add_argument("--train-no", dest="train_no", required=True)
    t.add_argument("--from", dest="from_code", required=True, help="from station telecode")
    t.add_argument("--to", dest="to_code", required=True, help="to station telecode")
    t.add_argument("--out", default=str(DEFAULT_OUT_DIR / "timetable.json"), help="Raw JSON output path")
    t.set_defaults(func=cmd_timetable)

    c = sub.add_parser("crawl", help="Best-effort crawl for a date (city representative pairs)")
    c.add_argument("--no-cache", action="store_true", help="Disable local HTTP cache")
    c.add_argument("--insecure", action="store_true", help="Disable TLS verification (not recommended)")
    c.add_argument("--date", type=_parse_date, required=True)
    c.add_argument("--purpose", default="ADULT", help="purpose_codes (default ADULT)")
    c.add_argument("--seed-city", action="append", help="prioritize cities by name (repeatable), e.g. --seed-city 北京 --seed-city 上海")
    c.add_argument("--city-limit", type=int, default=80, help="limit number of cities used to generate pairs (default 80)")
    c.add_argument("--max-pairs", type=int, default=200, help="limit city pairs to query (default 200)")
    c.add_argument("--max-trains", type=int, default=2000, help="stop after collecting N unique train_no (default 2000)")
    c.add_argument("--max-timetables", type=int, default=500, help="limit timetables to fetch (default 500)")
    c.add_argument("--progress-every", type=int, default=20, help="progress print frequency")
    c.set_defaults(func=cmd_crawl)

    return p


def main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
