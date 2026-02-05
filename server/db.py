from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from .parse12306_client import Station, TicketTrain


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def open_db(db_path: Path) -> sqlite3.Connection:
    ensure_parent(db_path)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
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


def upsert_stations(conn: sqlite3.Connection, stations: Iterable[Station]) -> int:
    cur = conn.cursor()
    n = 0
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
        n += 1
    conn.commit()
    return n


def insert_trains(conn: sqlite3.Connection, trains: Iterable[TicketTrain], fetched_at: str) -> int:
    cur = conn.cursor()
    n = 0
    for t in trains:
        cur.execute(
            """
            INSERT OR REPLACE INTO trains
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
        n += 1
    conn.commit()
    return n


def station_search(conn: sqlite3.Connection, *, q: str, limit: int = 30) -> list[dict]:
    q = (q or "").strip()
    if not q:
        rows = conn.execute(
            "SELECT telecode, name, pinyin, py, city_name FROM stations ORDER BY sid ASC LIMIT ?",
            (limit,),
        ).fetchall()
    else:
        like = f"%{q}%"
        rows = conn.execute(
            """
            SELECT telecode, name, pinyin, py, city_name
            FROM stations
            WHERE name LIKE ? OR telecode LIKE ? OR pinyin LIKE ? OR py LIKE ? OR city_name LIKE ?
            ORDER BY (name = ?) DESC, sid ASC
            LIMIT ?
            """,
            (like, like, like, like, like, q, limit),
        ).fetchall()
    return [
        {"telecode": r[0], "name": r[1], "pinyin": r[2], "py": r[3], "cityName": r[4]}
        for r in rows
    ]

