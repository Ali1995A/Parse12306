# 部署建议（VPS + Vercel）

你这个需求（自己用、数据简单、低并发）建议：
- **VPS（Linux，境外）**：跑 `FastAPI + SQLite`，负责和 12306 通信、缓存、落库。
- **Vercel**：只跑网页（Next.js），通过服务端 proxy 调你 VPS（避免在浏览器暴露 API Key）。

> 注意：VPS 在境外仍可能被 12306 风控/限流影响（不稳定属于正常现象）。务必限速、加缓存、避免高频全量抓取。

## 1) VPS：启动 API

在 VPS 上克隆仓库后：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r server/requirements.txt

export PARSE12306_DB_PATH="$PWD/output/parse12306.sqlite"
export PARSE12306_HTTP_CACHE_DIR="$PWD/output/http_cache"
export PARSE12306_API_KEY="change-me"  # 推荐设置

uvicorn server.app:app --host 0.0.0.0 --port 8000
```

验证：
```bash
curl -s http://127.0.0.1:8000/health
```

### 建议：反向代理 + HTTPS
用 Caddy/Nginx 把 `https://api.example.com` 转到 `127.0.0.1:8000`。

## 2) Vercel：部署 Web

Vercel 项目设置：
- **Root Directory**：`web`
- **Environment Variables（Server-side）**：
  - `PARSE12306_VPS_BASE`：例如 `https://api.example.com`
  - `PARSE12306_API_KEY`：如果 VPS 设置了 `PARSE12306_API_KEY`

网页会调用 Vercel 的 `/api/*`，再由 Vercel 服务端转发到 VPS，不会把 key 暴露给浏览器。

## 3) 月度同步（可选）

只同步车站表（推荐）：
```bash
source .venv/bin/activate
python -m server.scripts.sync_stations --db output/parse12306.sqlite
```

示例 crontab（每月 1 号 03:00）：
```bash
0 3 1 * * cd /path/to/parse12306 && . .venv/bin/activate && python -m server.scripts.sync_stations --db output/parse12306.sqlite >> output/sync.log 2>&1
```

