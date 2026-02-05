# Parse12306 API (VPS)

## Run (dev)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r server/requirements.txt

export PARSE12306_DB_PATH="$PWD/output/parse12306.sqlite"
export PARSE12306_CORS_ORIGINS="https://your-vercel-domain.vercel.app"
export PARSE12306_API_KEY="change-me"   # optional but recommended

uvicorn server.app:app --host 0.0.0.0 --port 8000
```

## Endpoints

- `GET /health`
- `GET /api/stations?q=北京&limit=30`
- `GET /api/query?date=2026-02-05&from=BJP&to=SHH`
- `GET /api/export.csv?date=2026-02-05&from=BJP&to=SHH`
- `GET /api/timetable?date=2026-02-05&trainNo=240000T10918&from=BJP&to=SHH`

If `PARSE12306_API_KEY` is set, include header: `X-API-Key: <value>`.

