import { NextResponse } from "next/server";

function symbolFor(code: string): string {
  const prefix = /^[569]/.test(code) ? "sh" : "sz";
  return `${prefix}${code}`;
}

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const code = (searchParams.get("code") ?? "").trim();
  const years = Math.min(20, Math.max(1, Number(searchParams.get("years") ?? "10") || 10));

  if (!/^\d{6}$/.test(code)) {
    return NextResponse.json({ bars: [] }, { status: 400 });
  }

  const end = new Date();
  const start = new Date(end);
  start.setFullYear(end.getFullYear() - years);

  const symbol = symbolFor(code);
  const merged = new Map<string, number>();

  let curYear = start.getFullYear();
  const endYear = end.getFullYear();
  const startIso = start.toISOString().slice(0, 10);
  const endIso = end.toISOString().slice(0, 10);

  try {
    while (curYear <= endYear) {
      const chunkStart = curYear === start.getFullYear() ? startIso : `${curYear}-01-01`;
      const chunkEndYear = Math.min(curYear + 1, endYear);
      const chunkEnd = chunkEndYear === endYear ? endIso : `${chunkEndYear}-12-31`;
      const param = `${symbol},day,${chunkStart},${chunkEnd},800,`;
      const url = `https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=${encodeURIComponent(param)}`;
      const res = await fetch(url, {
        headers: {
          "User-Agent": "Mozilla/5.0 (compatible; StockLabWeb/1.0)",
          Referer: "https://gu.qq.com/",
        },
        next: { revalidate: 1800 },
      });
      if (res.ok) {
        const payload = (await res.json()) as {
          data?: Record<string, { day?: string[][]; qfqday?: string[][] }>;
        };
        const node = payload?.data?.[symbol];
        const rows = node?.day ?? node?.qfqday ?? [];
        for (const row of rows) {
          if (Array.isArray(row) && row.length >= 3) {
            const d = String(row[0]).slice(0, 10);
            const c = Number(row[2]);
            if (d >= startIso && d <= endIso && Number.isFinite(c) && c > 0) {
              merged.set(d, c);
            }
          }
        }
      }
      curYear = chunkEndYear + 1;
    }
  } catch {
    /* Return whatever bars were collected */
  }

  const bars = [...merged.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([date, close]) => ({ date, close }));

  return NextResponse.json(
    { code, bars },
    {
      headers: {
        "Cache-Control":
          bars.length > 0
            ? "public, max-age=300, s-maxage=1800, stale-while-revalidate=86400"
            : "no-store",
      },
    },
  );
}
