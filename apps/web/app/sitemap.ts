import type { MetadataRoute } from "next";

import { fetchIndustries } from "@/lib/api";
import { categories } from "@/lib/mock";

export const revalidate = 86400;

const SITE_URL = "https://stock.iamlay.com";
const SITEMAP_REVALIDATE_SECONDS = 86400;
const API_BASE =
  process.env.API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://127.0.0.1:8000";

type StockPage = {
  code: string;
  updated_at: string | null;
};

async function fetchStockCodes(): Promise<StockPage[]> {
  const items: StockPage[] = [];
  try {
    const first = await fetch(`${API_BASE}/api/v1/stocks?page=1&page_size=100`, {
      next: { revalidate: SITEMAP_REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(10000),
    });
    if (!first.ok) return items;
    const firstBody = (await first.json()) as {
      items: StockPage[];
      total: number;
    };
    items.push(...firstBody.items);
    const pages = Math.min(60, Math.ceil(firstBody.total / 100));
    const concurrency = 6;
    for (let start = 2; start <= pages; start += concurrency) {
      const batch = Array.from(
        { length: Math.min(concurrency, pages - start + 1) },
        (_, idx) => start + idx,
      );
      const responses = await Promise.all(
        batch.map(async (page) => {
          try {
            const response = await fetch(
              `${API_BASE}/api/v1/stocks?page=${page}&page_size=100`,
              {
                next: { revalidate: SITEMAP_REVALIDATE_SECONDS },
                signal: AbortSignal.timeout(10000),
              },
            );
            if (!response.ok) return null;
            const body = (await response.json()) as { items: StockPage[] };
            return body.items;
          } catch {
            return null;
          }
        }),
      );
      let stopped = false;
      for (const pageItems of responses) {
        if (!pageItems) {
          stopped = true;
          break;
        }
        items.push(...pageItems);
      }
      if (stopped) break;
    }
  } catch {
    return items;
  }
  return items;
}

async function fetchEtfCodes(): Promise<string[]> {
  try {
    const response = await fetch(`${API_BASE}/api/v1/etfs`, {
      next: { revalidate: SITEMAP_REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(10000),
    });
    if (!response.ok) return [];
    const body = (await response.json()) as { code: string }[];
    return body.map((item) => item.code);
  } catch {
    return [];
  }
}

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const stocks = await fetchStockCodes();
  const etfs = await fetchEtfCodes();
  const industries = (await fetchIndustries(SITEMAP_REVALIDATE_SECONDS)) ?? [];
  const now = new Date();

  return [
    {
      url: SITE_URL,
      lastModified: now,
      changeFrequency: "daily",
      priority: 1,
    },
    {
      url: `${SITE_URL}/dashboard`,
      lastModified: now,
      changeFrequency: "daily",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/etf`,
      lastModified: now,
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${SITE_URL}/stocks`,
      lastModified: now,
      changeFrequency: "daily",
      priority: 0.9,
    },
    {
      url: `${SITE_URL}/stocks/industry`,
      lastModified: now,
      changeFrequency: "weekly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/etf/category`,
      lastModified: now,
      changeFrequency: "weekly",
      priority: 0.8,
    },
    {
      url: `${SITE_URL}/pricing`,
      lastModified: now,
      changeFrequency: "monthly",
      priority: 0.4,
    },
    {
      url: `${SITE_URL}/app`,
      lastModified: now,
      changeFrequency: "monthly",
      priority: 0.7,
    },
    {
      url: `${SITE_URL}/legal/privacy`,
      lastModified: now,
      changeFrequency: "yearly",
      priority: 0.2,
    },
    ...stocks.map((stock) => ({
      url: `${SITE_URL}/stocks/${stock.code}`,
      lastModified: stock.updated_at ? new Date(stock.updated_at) : now,
      changeFrequency: "daily" as const,
      priority: 0.7,
    })),
    ...industries.map((industry) => ({
      url: `${SITE_URL}/stocks/industry/${encodeURIComponent(industry.name)}`,
      lastModified: now,
      changeFrequency: "weekly" as const,
      priority: 0.6,
    })),
    ...categories.map((category) => ({
      url: `${SITE_URL}/etf/category/${encodeURIComponent(category)}`,
      lastModified: now,
      changeFrequency: "weekly" as const,
      priority: 0.6,
    })),
    ...etfs.map((code) => ({
      url: `${SITE_URL}/etf/${code}`,
      lastModified: now,
      changeFrequency: "daily" as const,
      priority: 0.6,
    })),
  ];
}
