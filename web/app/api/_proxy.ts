import type { NextRequest } from "next/server";

export type ProxyConfig = {
  base: string | null;
  apiKey: string | null;
};

export function getProxyConfig(): ProxyConfig {
  const base = (process.env.PARSE12306_VPS_BASE || "").trim().replace(/\/+$/, "");
  const apiKey = (process.env.PARSE12306_API_KEY || "").trim();
  return {
    base: base ? base : null,
    apiKey: apiKey ? apiKey : null
  };
}

export function vpsHeaders(): HeadersInit {
  const { apiKey } = getProxyConfig();
  const headers: Record<string, string> = {};
  if (apiKey) headers["X-API-Key"] = apiKey;
  return headers;
}

export function urlFromReq(req: NextRequest, upstreamPath: string): string | null {
  const { base } = getProxyConfig();
  if (!base) return null;
  const u = new URL(req.url);
  const qs = u.searchParams.toString();
  return qs ? `${base}${upstreamPath}?${qs}` : `${base}${upstreamPath}`;
}

