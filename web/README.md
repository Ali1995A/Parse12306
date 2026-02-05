# Parse12306 Web (Vercel)

This is a Next.js app that proxies requests to your VPS Parse12306 API, so the browser never needs the VPS API key.

## Env (Vercel / local)

Set these **server-side** env vars:

- `PARSE12306_VPS_BASE` e.g. `https://api.example.com` (must point to your VPS FastAPI)
- `PARSE12306_API_KEY` optional, if your VPS enables `PARSE12306_API_KEY`

## Local dev

```bash
cd web
npm i
PARSE12306_VPS_BASE="https://api.example.com" PARSE12306_API_KEY="..." npm run dev
```

## Deploy

In Vercel, set **Root Directory** to `web/`.

