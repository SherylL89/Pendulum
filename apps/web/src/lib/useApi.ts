"use client";

import { useEffect, useState } from "react";
import { api } from "./api";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T>();
  const [failed, setFailed] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    setFailed(false);
    setData(undefined);
    if (!path) return;

    const controller = new AbortController();
    const { signal } = controller;
    api<T>(path, { signal })
      .then((result) => { if (!signal.aborted) setData(result); })
      .catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [path, revision]);

  return { data, failed, setData, reload: () => setRevision((n) => n + 1) };
}
