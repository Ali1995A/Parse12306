from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import requests


STATION_URL = "https://kyfw.12306.cn/otn/resources/js/framework/station_name.js"
LEFTTICKET_INIT_URL = "https://kyfw.12306.cn/otn/leftTicket/init"
LEFTTICKET_QUERY_FALLBACK = "leftTicket/queryG"
TIMETABLE_URL = "https://kyfw.12306.cn/otn/czxx/queryByTrainNo"


UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:122.0) Gecko/20100101 Firefox/122.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
]


class Parse12306Error(RuntimeError):
    pass


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def validate_date(value: str) -> str:
    try:
        dt.date.fromisoformat(value)
    except ValueError as exc:
        raise Parse12306Error(f"Invalid date: {value} (expected YYYY-MM-DD)") from exc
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

    def ensure_left_ticket_path(self, *, use_cache: bool = False) -> str:
        if self.left_ticket_path:
            return self.left_ticket_path
        html = self.get_text(LEFTTICKET_INIT_URL, referer=None, use_cache=use_cache)
        m = re.search(r"CLeftTicketUrl\s*=\s*'([^']+)'", html)
        self.left_ticket_path = m.group(1) if m else LEFTTICKET_QUERY_FALLBACK
        return self.left_ticket_path


def parse_station_js(text: str) -> list[Station]:
    text = text.strip()
    m = re.search(r"station_names\s*=\s*'(.+?)'\s*;", text, re.DOTALL)
    if not m:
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

        sid: int | None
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


def left_ticket_query_url(path: str, *, date: str, from_code: str, to_code: str, purpose_codes: str) -> str:
    validate_date(date)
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


def query_left_ticket(
    http: HttpClient,
    *,
    date: str,
    from_code: str,
    to_code: str,
    purpose_codes: str = "ADULT",
    use_cache: bool = True,
) -> dict[str, Any]:
    path = http.ensure_left_ticket_path(use_cache=False)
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
    validate_date(date)
    url = (
        f"{TIMETABLE_URL}?train_no={train_no}"
        f"&from_station_telecode={from_code}"
        f"&to_station_telecode={to_code}"
        f"&depart_date={date}"
    )
    return http.get_json(url, referer=LEFTTICKET_INIT_URL, use_cache=use_cache)


@dataclass(frozen=True)
class CachedValue:
    value: Any
    expires_at: float


class MemoryCache:
    def __init__(self) -> None:
        self._cache: dict[str, CachedValue] = {}

    def get(self, key: str) -> Any | None:
        item = self._cache.get(key)
        if not item:
            return None
        if time.time() >= item.expires_at:
            self._cache.pop(key, None)
            return None
        return item.value

    def set(self, key: str, value: Any, ttl_s: float) -> None:
        self._cache[key] = CachedValue(value=value, expires_at=time.time() + ttl_s)


def stations_cache_key() -> str:
    return "stations:v1"


def left_ticket_cache_key(*, date: str, from_code: str, to_code: str, purpose: str) -> str:
    return f"leftTicket:{date}:{from_code}:{to_code}:{purpose}"


def timetable_cache_key(*, date: str, train_no: str) -> str:
    return f"timetable:{date}:{train_no}"


def export_trains_csv(trains: Iterable[TicketTrain]) -> str:
    lines = ["date,from,to,train_no,train_code,start_time,arrive_time,duration"]
    for t in trains:
        def esc(v: str | None) -> str:
            if v is None:
                return ""
            if any(ch in v for ch in [",", "\"", "\n", "\r"]):
                return "\"" + v.replace("\"", "\"\"") + "\""
            return v
        lines.append(
            ",".join(
                [
                    esc(t.date),
                    esc(t.from_code),
                    esc(t.to_code),
                    esc(t.train_no),
                    esc(t.train_code),
                    esc(t.start_time),
                    esc(t.arrive_time),
                    esc(t.duration),
                ]
            )
        )
    return "\n".join(lines) + "\n"

