"use client";

import { useEffect } from "react";

import { getToken } from "@/lib/auth";

const SYNCED_TOKEN_KEY = "stocklab.session_synced_token";

export function SessionCookieSync() {
  useEffect(() => {
    const token = getToken();
    if (!token) {
      try {
        window.sessionStorage.removeItem(SYNCED_TOKEN_KEY);
      } catch {
        // ignore storage errors
      }
      return;
    }
    try {
      if (window.sessionStorage.getItem(SYNCED_TOKEN_KEY) === token) {
        return;
      }
    } catch {
      // ignore storage errors
    }
    void fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    })
      .then((response) => {
        if (!response.ok) return;
        try {
          window.sessionStorage.setItem(SYNCED_TOKEN_KEY, token);
        } catch {
          // ignore storage errors
        }
      })
      .catch(() => undefined);
  }, []);

  return null;
}
