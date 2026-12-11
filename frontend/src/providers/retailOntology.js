import { useEffect, useState } from 'react';
import { api } from './dataProvider';

export function hasRetailDecisionContext(context) {
  return [context.snapshot_id, context.evaluation_version, context.order_line_id, context.requested_at]
    .some(value => value != null);
}

export function useRetailOntology(enabled = true) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    api.get('/retail-returns/ontology', { signal: controller.signal }).then(({ data }) => {
      if (controller.signal.aborted) return;
      const valid = Array.isArray(data?.types);
      setResult({ attempt, data: valid ? data : null, error: valid ? null : 0 });
    }).catch(error => {
      if (!controller.signal.aborted) setResult({ attempt, data: null, error: error.response?.status ?? 0 });
    });
    return () => controller.abort();
  }, [attempt, enabled]);

  const current = enabled && result?.attempt === attempt ? result : null;
  return {
    data: current?.data ?? null,
    loading: enabled && !current,
    error: current?.error ?? null,
    reload: () => setAttempt(value => value + 1),
  };
}
