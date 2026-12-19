import { RETAIL_ONTOLOGY } from "../../../providers/workspaceContext";

export const standalone = (params) => params.get("ontology") === RETAIL_ONTOLOGY;

// Older standalone routes identify a decision by the order line and time together.
// Their catalog routes read the current data and cannot consume a partial link.
export function updateQuery(params, patch, data) {
  if (!standalone(params) || !("subject_id" in patch)) return change(params, patch);
  const { subject_id } = patch;
  return change(params, {
    ...patch,
    order_line_id: subject_id,
    subject_id: null,
    capability: null,
    snapshot_id: subject_id ? data.snapshot_id : null,
    evaluation_version: subject_id ? data.evaluation_version : null,
  });
}

// A URL owns a single scope. UI state never participates in an execution request.
const fields = ["workspace", "capability", "subject_id", "requested_at", "snapshot_id", "evaluation_version"];
export function queryFor(params) {
  const result = new URLSearchParams();
  const legacy = standalone(params);
  for (const key of [...fields, "ontology", "order_line_id"]) {
    const values = params.getAll(key);
    if (values.length > 1) return null;
    if (values.length) result.set(key, values[0]);
  }
  if (
    legacy &&
    !result.has("order_line_id") &&
    ["requested_at", "subject_id", "snapshot_id", "evaluation_version", "capability"].some((key) =>
      result.has(key),
    )
  )
    return null;
  if (result.has("order_line_id")) {
    if (!legacy || result.has("subject_id") || result.has("capability")) return null;
    result.set("subject_id", result.get("order_line_id"));
    result.delete("order_line_id");
    result.set("capability", "return-eligibility");
  }
  return result;
}

export function change(params, patch) {
  const next = new URLSearchParams(params);
  for (const [key, value] of Object.entries(patch)) {
    if (Array.isArray(value)) {
      next.delete(key);
      value.forEach((item) => next.append(key, item));
    } else if (value == null) next.delete(key);
    else next.set(key, value);
  }
  return next;
}

export const focusOn = (node) => ({
  view: "objects",
  type: node.type,
  relationship: null,
  node: node.record_id,
  node_type: node.type,
  expanded: null,
  edge: null,
  pick: null,
  scope: null,
});
export const short = (id) => id?.slice(0, 8);
export const display = (value) =>
  value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);
export const cardinality = (value) =>
  ({ ONE_TO_ONE: "1 ∶ 1", ONE_TO_MANY: "1 ∶ N", MANY_TO_ONE: "N ∶ 1", MANY_TO_MANY: "N ∶ N" })[value] || value;
export const opposite = (edge, id) => (edge.source === id ? edge.target : edge.source);

export function referenceGraph(schema, graph) {
  const types = Object.entries(schema.objectTypes || {}).map(([name, item]) => {
    const constraints = schema.constraints?.[name] || {};
    return {
      name,
      description: item.description,
      properties: (item.properties || []).map((field) => ({
        name: field,
        required: constraints.required_fields?.includes(field),
        enum_values: constraints.enums?.[field],
        non_negative: constraints.non_negative_fields?.includes(field),
      })),
    };
  });
  return {
    schema: {
      object_types: types,
      link_types: Object.entries(schema.linkTypes || {}).map(([name, item]) => ({
        name,
        source_type: item.from,
        target_type: item.to,
        description: item.description,
      })),
    },
    nodes: (graph.nodes || []).map(({ id, label, objectType, type, color, size, ...properties }) => ({
      id,
      record_id: id,
      label,
      type: objectType || type,
      properties,
    })),
    links: (graph.links || []).map(({ id, source, target, linkType, relationship }) => ({
      id,
      source,
      target,
      type: linkType || relationship,
    })),
  };
}
