import type { MetadataRoute } from "next";

const SITE_URL = "https://stock.iamlay.com";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: "/",
        disallow: [
          "/admin",
          "/admin/",
          "/account",
          "/notifications",
          "/portfolio",
          "/portfolio/",
          "/watchlist",
          "/income",
          "/stocks/bollinger",
          "/stocks/grid",
          "/stocks/financial",
          "/etf/compare",
          "/strategies/history",
          "/login",
          "/forgot-password",
          "/verify-email",
          "/api/",
        ],
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
