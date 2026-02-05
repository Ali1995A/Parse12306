import type { NextRequest } from "next/server";
import { urlFromReq, vpsHeaders } from "../_proxy";

export async function GET(req: NextRequest) {
  const url = urlFromReq(req, "/api/stations");
  if (!url) return new Response("Missing env: PARSE12306_VPS_BASE", { status: 500 });
  const res = await fetch(url, { headers: vpsHeaders(), cache: "no-store" });
  const body = await res.text();
  return new Response(body, {
    status: res.status,
    headers: {
      "content-type": res.headers.get("content-type") || "application/json; charset=utf-8"
    }
  });
}
