import { useEffect, useState } from "react";
import { api } from "./dataProvider";

// Never show the previous workspace's result while a new URL is resolving.
export function useWorkspaceRead(path) {
  const [attempt, setAttempt] = useState(0);
  const [response, setResponse] = useState(null);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    const finish = (values) => {
      if (!controller.signal.aborted) setResponse({ path, attempt, ...values });
    };
    api.get(path, { signal: controller.signal }).then(({ data }) => finish({ data }))
      .catch(({ response }) => finish({ error: response?.data?.detail || "unavailable" }));
    return () => controller.abort();
  }, [path, attempt]);

  const current = response?.path === path && response.attempt === attempt ? response : null;
  return { ...current, pending: Boolean(path && !current), retry: () => setAttempt((n) => n + 1) };
}
