from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from . import db as dbmod
from .parse12306_client import (
    HttpClient,
    MemoryCache,
    Parse12306Error,
    export_trains_csv,
    left_ticket_cache_key,
    parse_left_ticket_trains,
    parse_station_js,
    query_left_ticket,
    query_timetable,
    stations_cache_key,
    timetable_cache_key,
    _now_iso,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = Path(os.environ.get("PARSE12306_DATA_DIR", str(ROOT / "output")))
DEFAULT_DB_PATH = Path(os.environ.get("PARSE12306_DB_PATH", str(DEFAULT_DATA_DIR / "parse12306.sqlite")))
DEFAULT_CACHE_DIR = Path(os.environ.get("PARSE12306_HTTP_CACHE_DIR", str(DEFAULT_DATA_DIR / "http_cache")))

API_KEY = os.environ.get("PARSE12306_API_KEY") or ""
ALLOWED_ORIGINS = [o.strip() for o in (os.environ.get("PARSE12306_CORS_ORIGINS") or "").split(",") if o.strip()]

TIMEOUT_S = float(os.environ.get("PARSE12306_TIMEOUT_S") or "20")
SLEEP_S = float(os.environ.get("PARSE12306_SLEEP_S") or "0.2")
JITTER_S = float(os.environ.get("PARSE12306_JITTER_S") or "0.2")
RETRIES = int(os.environ.get("PARSE12306_RETRIES") or "3")
VERIFY_TLS = (os.environ.get("PARSE12306_VERIFY_TLS") or "true").lower() not in {"0", "false", "no"}

STATIONS_TTL_S = int(os.environ.get("PARSE12306_STATIONS_TTL_S") or str(24 * 3600))
QUERY_TTL_S = int(os.environ.get("PARSE12306_QUERY_TTL_S") or str(60))
TIMETABLE_TTL_S = int(os.environ.get("PARSE12306_TIMETABLE_TTL_S") or str(24 * 3600))


app = FastAPI(title="Parse12306 API", version="0.1.0")

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
        max_age=600,
    )

_mem_cache = MemoryCache()


def require_key(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> None:
    if not API_KEY:
        return
    if not x_api_key or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")


def get_db() -> Generator:
    conn = dbmod.open_db(DEFAULT_DB_PATH)
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:
            pass


def get_http() -> HttpClient:
    DEFAULT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return HttpClient(
        cache_dir=DEFAULT_CACHE_DIR,
        timeout_s=TIMEOUT_S,
        sleep_s=SLEEP_S,
        jitter_s=JITTER_S,
        retries=RETRIES,
        verify_tls=VERIFY_TLS,
    )


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True}


@app.get("/api/stations")
def stations(
    q: str = Query(default="", description="search text (name/telecode/pinyin)"),
    limit: int = Query(default=30, ge=1, le=200),
    _: None = Depends(require_key),
    conn=Depends(get_db),
):
    rows = dbmod.station_search(conn, q=q, limit=limit)
    if rows:
        return {"items": rows, "source": "db"}

    http = get_http()
    cache_key = stations_cache_key()
    cached = _mem_cache.get(cache_key)
    if cached:
        return {"items": cached[:limit], "source": "memory"}

    try:
        js = http.get_text("https://kyfw.12306.cn/otn/resources/js/framework/station_name.js", referer="https://kyfw.12306.cn/otn/leftTicket/init", use_cache=True)
        sts = parse_station_js(js)
        dbmod.upsert_stations(conn, sts)
        items = [{"telecode": s.telecode, "name": s.name, "pinyin": s.pinyin, "py": s.py, "cityName": s.city_name} for s in sts]
        _mem_cache.set(cache_key, items, ttl_s=STATIONS_TTL_S)
        return {"items": [i for i in items if (not q or q in i["name"] or q.upper() in i["telecode"])][:limit], "source": "remote"}
    except Parse12306Error as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/query")
def query(
    date: str = Query(..., description="YYYY-MM-DD"),
    from_code: str = Query(..., alias="from", description="from station telecode, e.g. BJP"),
    to_code: str = Query(..., alias="to", description="to station telecode, e.g. SHH"),
    purpose: str = Query(default="ADULT"),
    refresh: bool = Query(default=False, description="bypass memory cache"),
    _: None = Depends(require_key),
    conn=Depends(get_db),
):
    cache_key = left_ticket_cache_key(date=date, from_code=from_code, to_code=to_code, purpose=purpose)
    if not refresh:
        cached = _mem_cache.get(cache_key)
        if cached:
            return {"items": cached, "source": "memory"}

    http = get_http()
    try:
        data = query_left_ticket(http, date=date, from_code=from_code, to_code=to_code, purpose_codes=purpose, use_cache=True)
        trains = parse_left_ticket_trains(data, date=date, from_code=from_code, to_code=to_code)
        dbmod.insert_trains(conn, trains, fetched_at=_now_iso())
        items = [
            {
                "date": t.date,
                "from": t.from_code,
                "to": t.to_code,
                "trainNo": t.train_no,
                "trainCode": t.train_code,
                "startTime": t.start_time,
                "arriveTime": t.arrive_time,
                "duration": t.duration,
            }
            for t in trains
        ]
        _mem_cache.set(cache_key, items, ttl_s=QUERY_TTL_S)
        return {"items": items, "source": "remote"}
    except Parse12306Error as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/export.csv", response_class=PlainTextResponse)
def export_csv(
    date: str = Query(...),
    from_code: str = Query(..., alias="from"),
    to_code: str = Query(..., alias="to"),
    purpose: str = Query(default="ADULT"),
    _: None = Depends(require_key),
):
    http = get_http()
    try:
        data = query_left_ticket(http, date=date, from_code=from_code, to_code=to_code, purpose_codes=purpose, use_cache=True)
        trains = parse_left_ticket_trains(data, date=date, from_code=from_code, to_code=to_code)
        return export_trains_csv(trains)
    except Parse12306Error as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/timetable")
def timetable(
    date: str = Query(..., description="YYYY-MM-DD"),
    train_no: str = Query(..., alias="trainNo"),
    from_code: str = Query(..., alias="from"),
    to_code: str = Query(..., alias="to"),
    refresh: bool = Query(default=False),
    _: None = Depends(require_key),
):
    key = timetable_cache_key(date=date, train_no=train_no)
    if not refresh:
        cached = _mem_cache.get(key)
        if cached:
            return {"data": cached, "source": "memory"}

    http = get_http()
    try:
        data = query_timetable(http, date=date, train_no=train_no, from_code=from_code, to_code=to_code, use_cache=True)
        _mem_cache.set(key, data, ttl_s=TIMETABLE_TTL_S)
        return {"data": data, "source": "remote"}
    except Parse12306Error as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
