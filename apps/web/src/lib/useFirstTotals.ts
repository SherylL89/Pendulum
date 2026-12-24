"use client";

import { useEffect, useRef, useState } from "react";
import { useApi } from "./useApi";

/** Give the small request priority without making it a prerequisite for the report. */
export function useFirstTotals<T>(page: "assortment" | "markdowns") {
  const { data, failed } = useApi<T>(`/${page}/summary`);
  const [released, setReleased] = useState(false);
  const start = useRef(0);
  useEffect(() => {
    start.current = performance.now();
    const timer = window.setTimeout(() => setReleased(true), 450);
    return () => window.clearTimeout(timer);
  }, []);
  useEffect(() => {
    if (data) {
      const name = `pendulum:${page}:first-totals`;
      performance.clearMeasures(name);
      performance.measure(name, { start: start.current });
    }
  }, [data, page]);
  return { data, failed, ready: released || failed || !!data };
}
