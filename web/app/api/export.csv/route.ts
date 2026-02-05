import type { NextRequest } from "next/server";
import { urlFromReq, vpsHeaders } from "../_proxy";

export async function GET(req: NextRequest) {
  const url = urlFromReq(req, "/api/export.csv");
  if (!url) return new Response("Missing env: PARSE12306_VPS_BASE", { status: 500 });
  const res = await fetch(url, { headers: vpsHeaders(), cache: "no-store" });
  const body = await res.arrayBuffer();
  const headers = new Headers();
  headers.set("content-type", res.headers.get("content-type") || "text/csv; charset=utf-8");
  const cd = res.headers.get("content-disposition");
  if (cd) headers.set("content-disposition", cd);
  return new Response(body, { status: res.status, headers });
}
