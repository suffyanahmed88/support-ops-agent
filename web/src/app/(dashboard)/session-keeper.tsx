"use client";

import { useEffect } from "react";

const INTERVAL_MS = 4 * 60 * 1000;

/**
 * Keeps the session alive while the page is in view, so that somebody who reads for a long
 * time does not lose what they typed. The request passes src/proxy.ts, which renews the
 * token. In a hidden tab nothing is sent and the session ends with the token.
 */
export function SessionKeeper() {
  useEffect(() => {
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      fetch("/api/session", { method: "POST" }).catch(() => undefined);
    }, INTERVAL_MS);
    return () => clearInterval(timer);
  }, []);
  return null;
}
