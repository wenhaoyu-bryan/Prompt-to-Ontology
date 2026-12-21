import { useEffect, useState } from "react";
import { api } from "./dataProvider";

export const RETAIL_ONTOLOGY = "retail-returns";
const DATA_FIELDS = ["snapshot_id", "evaluation_version", "order_line_id", "requested_at", "node", "node_type", "selection_at"];
// These tools all operate on the reference runtime until they support workspace bindings.
export const TOOL_ROUTES = [
  "/dashboard", "/agent", "/verified-qa", "/review", "/graph-governance", "/agent-traces",
];
const WORK_PAGES = new Set([
  "/schema", "/workspace/overview", "/workspace/check", "/workspace/sources", "/pipeline", "/objects", "/graph", "/rule-studio", "/returns",
  ...TOOL_ROUTES,
]);

export function workspaceReturnLocation(location) {
  const remembered = location.state?.workspaceReturn;
  const isToolWithOrigin = TOOL_ROUTES.includes(location.pathname) && WORK_PAGES.has(remembered?.pathname);
  const previous = WORK_PAGES.has(location.pathname) && !isToolWithOrigin ? location : remembered;
  if (!WORK_PAGES.has(previous?.pathname)) return null;
  return { pathname: previous.pathname, search: previous.search || "" };
}


export function readWorkspaceContext(params) {
  return {
    ontology: params.get("ontology"),
    ...Object.fromEntries(DATA_FIELDS.map((key) => [key, params.get(key)])),
  };
}

export function workspacePath(path, context, extra = {}) {
  const params = new URLSearchParams();
  const values = { ...context, ...extra };
  for (const key of ["ontology", ...DATA_FIELDS, ...Object.keys(extra)]) {
    if (values[key] != null) params.set(key, values[key]);
  }
  return params.size ? `${path}?${params}` : path;
}

export function useRetailWorkspace(context, enabled = true) {
  const { snapshot_id, evaluation_version, order_line_id, requested_at, node, node_type, selection_at } = context;
  const [result, setResult] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const hasDecision = [snapshot_id, evaluation_version, order_line_id, requested_at].some((value) => value !== null);
  const validQuery = !hasDecision || (order_line_id && requested_at &&
    ((snapshot_id === null && evaluation_version === null) || (snapshot_id && evaluation_version)));
  const scope = hasDecision ? "decision" : node != null || node_type != null ? "selection" : "comparison";
  const requestKey = JSON.stringify([snapshot_id, evaluation_version, order_line_id, requested_at, node, node_type, selection_at, attempt]);

  useEffect(() => {
    if (!enabled || !validQuery) return;
    const controller = new AbortController();
    const url = hasDecision ? "/retail-returns/eligibility" : "/retail-returns/comparison";
    api.get(url, {
      params: hasDecision ? { snapshot_id, evaluation_version, order_line_id, requested_at }
        : { node, node_type, requested_at: node ? selection_at : null },
      signal: controller.signal,
    }).then(({ data }) => {
      if (controller.signal.aborted) return;
      const capsule = hasDecision ? { ...data, cases: [data] } : data;
      const readable = Array.isArray(capsule?.cases) && capsule.cases.every((decision) => decision?.order_line_id && decision.evidence);
      setResult({ requestKey, capsule: readable ? capsule : null, error: readable ? null : 0 });
    }).catch((error) => {
      if (!controller.signal.aborted) setResult({ requestKey, capsule: null, error: error.response?.status ?? 0 });
    });
    return () => controller.abort();
  }, [enabled, evaluation_version, hasDecision, order_line_id, requestKey, requested_at, snapshot_id, node, node_type, selection_at, validQuery]);

  const current = enabled && result?.requestKey === requestKey ? result : null;
  return {
    capsule: current?.capsule ?? null,
    error: enabled && !validQuery ? 400 : current?.error ?? null,
    loading: Boolean(enabled && validQuery && !current),
    scope,
    reload: () => setAttempt((value) => value + 1),
  };
}
