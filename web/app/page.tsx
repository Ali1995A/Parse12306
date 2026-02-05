"use client";

import { useEffect, useMemo, useState } from "react";

type StationItem = {
  telecode: string;
  name: string;
  pinyin?: string | null;
  py?: string | null;
  cityName?: string | null;
};

type TrainItem = {
  date: string;
  from: string;
  to: string;
  trainNo: string;
  trainCode: string;
  startTime?: string | null;
  arriveTime?: string | null;
  duration?: string | null;
};

function todayCN(): string {
  const d = new Date();
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

async function fetchJSON<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export default function HomePage() {
  const [date, setDate] = useState<string>(todayCN());
  const [fromText, setFromText] = useState<string>("");
  const [toText, setToText] = useState<string>("");
  const [fromCode, setFromCode] = useState<string>("");
  const [toCode, setToCode] = useState<string>("");

  const [fromOptions, setFromOptions] = useState<StationItem[]>([]);
  const [toOptions, setToOptions] = useState<StationItem[]>([]);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>("");
  const [items, setItems] = useState<TrainItem[]>([]);

  const canQuery = useMemo(() => !!date && !!fromCode && !!toCode, [date, fromCode, toCode]);

  useEffect(() => {
    const t = setTimeout(async () => {
      const q = fromText.trim();
      if (!q) {
        setFromOptions([]);
        return;
      }
      try {
        const data = await fetchJSON<{ items: StationItem[] }>(`/api/stations?q=${encodeURIComponent(q)}&limit=20`);
        setFromOptions(data.items);
      } catch {
        setFromOptions([]);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [fromText]);

  useEffect(() => {
    const t = setTimeout(async () => {
      const q = toText.trim();
      if (!q) {
        setToOptions([]);
        return;
      }
      try {
        const data = await fetchJSON<{ items: StationItem[] }>(`/api/stations?q=${encodeURIComponent(q)}&limit=20`);
        setToOptions(data.items);
      } catch {
        setToOptions([]);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [toText]);

  async function runQuery() {
    if (!canQuery) return;
    setLoading(true);
    setError("");
    setItems([]);
    try {
      const data = await fetchJSON<{ items: TrainItem[] }>(
        `/api/query?date=${encodeURIComponent(date)}&from=${encodeURIComponent(fromCode)}&to=${encodeURIComponent(toCode)}`
      );
      setItems(data.items);
    } catch (e: any) {
      setError(e?.message || "查询失败");
    } finally {
      setLoading(false);
    }
  }

  async function exportCSV() {
    if (!canQuery) return;
    const url = `/api/export.csv?date=${encodeURIComponent(date)}&from=${encodeURIComponent(fromCode)}&to=${encodeURIComponent(toCode)}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      setError((await res.text().catch(() => "")) || `HTTP ${res.status}`);
      return;
    }
    const blob = await res.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `trains_${fromCode}_${toCode}_${date}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(a.href);
  }

  const cardStyle: React.CSSProperties = {
    maxWidth: 980,
    margin: "24px auto",
    padding: 16
  };

  const inputStyle: React.CSSProperties = {
    width: "100%",
    padding: "10px 12px",
    borderRadius: 10,
    border: "1px solid #ddd",
    outline: "none"
  };

  return (
    <main style={cardStyle}>
      <h1 style={{ margin: "8px 0 16px 0" }}>Parse12306</h1>
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap: 12,
          alignItems: "start"
        }}
      >
        <div>
          <div style={{ fontSize: 12, color: "#555", marginBottom: 6 }}>日期</div>
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} style={inputStyle} />
        </div>
        <div>
          <div style={{ fontSize: 12, color: "#555", marginBottom: 6 }}>出发</div>
          <input
            value={fromText}
            onChange={(e) => {
              setFromText(e.target.value);
              setFromCode("");
            }}
            placeholder="输入站名/拼音/电报码"
            style={inputStyle}
          />
          {fromOptions.length > 0 && !fromCode ? (
            <div style={{ border: "1px solid #eee", borderRadius: 10, marginTop: 8, overflow: "hidden" }}>
              {fromOptions.map((s) => (
                <button
                  key={s.telecode}
                  onClick={() => {
                    setFromText(`${s.name} (${s.telecode})`);
                    setFromCode(s.telecode);
                    setFromOptions([]);
                  }}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "10px 12px",
                    border: "none",
                    background: "white",
                    cursor: "pointer"
                  }}
                >
                  {s.name} ({s.telecode}){s.cityName ? ` - ${s.cityName}` : ""}
                </button>
              ))}
            </div>
          ) : null}
          <div style={{ fontSize: 12, color: fromCode ? "#0a7" : "#999", marginTop: 6 }}>
            {fromCode ? `已选择：${fromCode}` : "未选择站点"}
          </div>
        </div>
        <div>
          <div style={{ fontSize: 12, color: "#555", marginBottom: 6 }}>到达</div>
          <input
            value={toText}
            onChange={(e) => {
              setToText(e.target.value);
              setToCode("");
            }}
            placeholder="输入站名/拼音/电报码"
            style={inputStyle}
          />
          {toOptions.length > 0 && !toCode ? (
            <div style={{ border: "1px solid #eee", borderRadius: 10, marginTop: 8, overflow: "hidden" }}>
              {toOptions.map((s) => (
                <button
                  key={s.telecode}
                  onClick={() => {
                    setToText(`${s.name} (${s.telecode})`);
                    setToCode(s.telecode);
                    setToOptions([]);
                  }}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "10px 12px",
                    border: "none",
                    background: "white",
                    cursor: "pointer"
                  }}
                >
                  {s.name} ({s.telecode}){s.cityName ? ` - ${s.cityName}` : ""}
                </button>
              ))}
            </div>
          ) : null}
          <div style={{ fontSize: 12, color: toCode ? "#0a7" : "#999", marginTop: 6 }}>
            {toCode ? `已选择：${toCode}` : "未选择站点"}
          </div>
        </div>
      </div>

      <div style={{ display: "flex", gap: 10, marginTop: 16 }}>
        <button
          onClick={runQuery}
          disabled={!canQuery || loading}
          style={{
            padding: "10px 14px",
            borderRadius: 10,
            border: "1px solid #111",
            background: !canQuery || loading ? "#ddd" : "#111",
            color: !canQuery || loading ? "#666" : "white",
            cursor: !canQuery || loading ? "not-allowed" : "pointer"
          }}
        >
          {loading ? "查询中…" : "查询"}
        </button>
        <button
          onClick={exportCSV}
          disabled={!canQuery || loading}
          style={{
            padding: "10px 14px",
            borderRadius: 10,
            border: "1px solid #ddd",
            background: "white",
            color: "#111",
            cursor: !canQuery || loading ? "not-allowed" : "pointer"
          }}
        >
          导出 CSV
        </button>
      </div>

      {error ? (
        <div style={{ marginTop: 14, padding: 12, border: "1px solid #f3c2c2", background: "#fff5f5", borderRadius: 10 }}>
          <div style={{ color: "#b00020", fontSize: 13, whiteSpace: "pre-wrap" }}>{error}</div>
        </div>
      ) : null}

      <div style={{ marginTop: 18 }}>
        <div style={{ fontSize: 12, color: "#555", marginBottom: 8 }}>
          结果：{items.length} 条
        </div>
        <div style={{ overflowX: "auto", border: "1px solid #eee", borderRadius: 12 }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr style={{ background: "#fafafa" }}>
                {["车次", "train_no", "出发", "到达", "发时", "到时", "历时"].map((h) => (
                  <th key={h} style={{ textAlign: "left", padding: "10px 12px", fontSize: 12, color: "#444", borderBottom: "1px solid #eee" }}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {items.map((t) => (
                <tr key={`${t.trainNo}-${t.trainCode}`} style={{ borderBottom: "1px solid #f2f2f2" }}>
                  <td style={{ padding: "10px 12px", fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace" }}>
                    {t.trainCode}
                  </td>
                  <td style={{ padding: "10px 12px", fontSize: 12, color: "#666" }}>{t.trainNo}</td>
                  <td style={{ padding: "10px 12px" }}>{t.from}</td>
                  <td style={{ padding: "10px 12px" }}>{t.to}</td>
                  <td style={{ padding: "10px 12px" }}>{t.startTime || ""}</td>
                  <td style={{ padding: "10px 12px" }}>{t.arriveTime || ""}</td>
                  <td style={{ padding: "10px 12px" }}>{t.duration || ""}</td>
                </tr>
              ))}
              {items.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ padding: "14px 12px", color: "#777", fontSize: 13 }}>
                    请输入日期与出发/到达站点后点击查询
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>

      <div style={{ marginTop: 14, fontSize: 12, color: "#888" }}>
        后端数据由你的 VPS 提供；本站仅用于查询与导出。
      </div>
    </main>
  );
}

