import { useMemo } from "react";
import { Alert, Button, Select, Spin } from "antd";
import { CopyOutlined, SwapOutlined } from "@ant-design/icons";
import { useSearchParams } from "react-router-dom";
import { EvidenceButton } from "../components/evidence/EvidenceInspector";
import CopyAction from "../components/evidence/CopyAction";
import { cardinality, change, short } from "../components/graph/views/graphData";
import { useWorkspaceRead } from "../providers/workspaceRuntime";
import { Verdict } from "./decisionEvidence";
import { condition, pick, reasonLabel } from "./decisionSummary";
import "./decisionEvidence.css";
import "./workspaceChanges.css";
import "./nativeChanges.css";

const groups = {
  facts: ["Objects", "对象"], relations: ["Relationships", "关系"],
  object_types: ["Object types", "对象类型"], link_types: ["Relationship types", "关系类型"],
  decisions: ["Decision definitions", "判定定义"],
};
const labels = {
  added: ["Added", "新增"], updated: ["Updated", "修改"], removed: ["Removed", "移除"],
  basis_changed: ["Evidence or reasoning changed", "判定依据变化"], policy_only: ["Definition only", "仅定义变化"],
  unchanged: ["Unchanged", "无变化"], status_changed: ["Outcome changed", "结论变化"],
};
const filterNames = {
  all: ["All", "全部"], changed: ["Changed", "有变化"], status: ["Outcome changed", "结论变化"],
  "new-gaps": ["New gaps", "新增缺口"], gaps: ["With gaps", "存在缺口"],
};
const fieldNames = {
  evidence: ["Source", "来源"], source_id: ["From", "起点"], target_id: ["To", "终点"],
  source_type: ["Source type", "起点类型"], target_type: ["Target type", "终点类型"],
  subject_type: ["Subject type", "判定对象类型"], cardinality: ["Cardinality", "基数"],
  rule_order: ["Rule order", "规则顺序"], label: ["Label", "名称"], description: ["Description", "描述"],
};
const utc = (value) => value.replace("T", " ").replace(/(\.\d+)?(Z|\+00:00)$/, " UTC");

function fieldLabel(name, zh) {
  if (name.startsWith("properties.")) return name.slice(11);
  if (name.startsWith("bindings.")) return (zh ? "绑定 · " : "Binding · ") + name.slice(9);
  if (name.startsWith("rules.")) return (zh ? "规则 · " : "Rule · ") + name.slice(6);
  return pick(fieldNames[name], zh, name);
}

function formatValue(group, field, value, zh) {
  if (value == null) return "—";
  if (typeof value === "boolean") return value ? (zh ? "是" : "True") : (zh ? "否" : "False");
  if (field === "cardinality") return cardinality(value);
  if (field === "evidence" || group === "facts" || group === "relations") return String(value);
  // The API returns bounded previews of nested schema definitions. Never interpret fact strings as JSON.
  if (typeof value !== "string" || !["{", "["].includes(value[0])) return String(value);
  let parsed;
  try {
    parsed = JSON.parse(value);
  } catch {
    return value;
  }
  if (field === "rule_order") return parsed.join(" → ");
  if (field.startsWith("rules.")) return [parsed.when && condition(parsed.when, zh), condition(parsed.require, zh)].filter(Boolean).join(" ⇒ ");
  if (field.startsWith("bindings.")) {
    const path = (parsed.path || []).map((step) => (step.direction === "in" ? "← " : "→ ") + step.link);
    const property = parsed.edge_property ? (zh ? "关系属性 " : "Edge ") + parsed.edge_property : parsed.property;
    const selection = typeof parsed.select === "object"
      ? condition({ ...parsed.select, field: parsed.select.mode }, zh) : parsed.select;
    return [path.join(" "), property, selection].filter(Boolean).join(" · ");
  }
  if (field.startsWith("properties.")) return [
    parsed.type, parsed.required ? (zh ? "必填" : "required") : (zh ? "可选" : "optional"),
    parsed.enum_values?.join(", "), parsed.description,
  ].filter(Boolean).join(" · ");
  return value;
}

// Index both snapshots separately. Removed records can only be inspected on the baseline.
function useRecords(data, snapshot) {
  return useMemo(() => {
    if (!data || data.snapshot_id !== snapshot) return null;
    return {
      data,
      facts: new Map(data.nodes.map((item) => [item.id, item])),
      relations: new Map(data.links.map((item) => [item.id, item])),
    };
  }, [data, snapshot]);
}

function RecordFields({ item, group, before, after, workspace, zh }) {
  const key = item.type + ":" + item.id;
  const name = ["facts", "relations"].includes(group) ? item.type + " · " + item.id : item.id;
  return <tbody>
    <tr className="nc-record">
      <th scope="rowgroup"><strong>{name}</strong> <small>{pick(labels[item.change], zh)}</small></th>
      <td><EvidenceButton data={before?.data} item={before?.[group]?.get(key)} zh={zh} workspace={workspace}>
        {zh ? "变更前证据" : "Before evidence"}</EvidenceButton></td>
      <td><EvidenceButton data={after?.data} item={after?.[group]?.get(key)} zh={zh} workspace={workspace}>
        {zh ? "变更后证据" : "After evidence"}</EvidenceButton></td>
    </tr>
    {item.fields.map(({ name, before, after }) => <tr key={name}>
      <th scope="row">{fieldLabel(name, zh)}</th>
      <td>{formatValue(group, name, before, zh)}</td>
      <td>{formatValue(group, name, after, zh)}</td>
    </tr>)}
    {item.truncated && <tr><td colSpan={3}>{zh ? "仅显示前 20 个字段。" : "Showing the first 20 fields."}</td></tr>}
  </tbody>;
}

function RecordChanges({ delta, before, after, workspace, zh }) {
  const changed = Object.entries(delta).filter(([, row]) => row.items.length);
  return <section>
    <h2>{zh ? "字段变更" : "Field changes"}</h2>
    {!changed.length && <small>{zh ? "模型、数据和判定定义均未变化。" : "No changes to the model, records or decision definitions."}</small>}
    {changed.map(([group, rows]) => <details key={group} open={changed.length <= 2 && rows.items.length <= 5}>
      <summary>{pick(groups[group], zh, group)} <small>{["added", "updated", "removed"].filter((k) => rows[k])
        .map((k) => pick(labels[k], zh) + " " + rows[k]).join(" · ")}</small></summary>
      <table className="decision-diff nc-fields">
        <thead><tr><th>{zh ? "记录与字段" : "Record and field"}</th>
          <th>{zh ? "变更前" : "Before"}</th><th>{zh ? "变更后" : "After"}</th></tr></thead>
        {rows.items.map((item) => <RecordFields key={item.type + ":" + item.id} {...{ item, group, before, after, workspace, zh }} />)}
      </table>
      {rows.truncated && <small>{zh ? "仅显示前 50 条变更。" : "Showing the first 50 changes in this group."}</small>}
    </details>)}
  </section>;
}

function ImpactSide({ row, zh }) {
  if (!row) return "—";
  const reason = row.reason_code === "requirements_met" ? (zh ? "满足全部要求" : "Requirements met") : reasonLabel(row.reason_code, zh);
  return <>
    <Verdict value={row.status} zh={zh} />
    <div><small>{reason}</small></div>
    {row.gaps?.map((gap, i) => <div key={i}>
      {gap.state === "new" && (zh ? "新增缺口 · " : "New gap · ")}
      {gap.at && gap.at.type + " · " + gap.at.id + " · "}
      {gap.reason.startsWith("missing_link:") ? (zh ? "缺少关系 " : "Missing link ") + gap.reason.slice(13) : gap.reason}
    </div>)}
  </>;
}

function DecisionImpact({ impact, filter, offset, go, zh }) {
  if (!impact) return <p role="alert">{zh ? "暂时无法计算判定影响，仍可查看字段变更。" : "Decision impact unavailable. Field changes are shown below."}</p>;
  const { summary, items, matched, next_offset: next } = impact;
  const counts = { all: summary.total, changed: summary.total - summary.unchanged,
    status: summary.status_changed, gaps: summary.after.with_gaps };
  return <section>
    <div className="decision-heading">
      <h2>{zh ? "判定影响" : "Decision impact"}</h2>
      <small>{zh ? "同一时间重算" : "Re-evaluated together"} · {utc(impact.requested_at)}</small>
    </div>
    {!summary.total ? <p>{zh ? "两个快照都没有可判定的对象。" : "Neither snapshot contains subjects for evaluation."}</p> : <>
      <div className="change-options" role="group" aria-label={zh ? "按判定影响筛选" : "Filter decision impact"}>
        {Object.entries(filterNames).map(([key, label]) => {
          return <button key={key} type="button" aria-pressed={key === filter}
            onClick={() => go({ filter: key, offset: null })}>
            {pick(label, zh)} {counts[key] != null && <span>{counts[key]}</span>}
          </button>;
        })}
      </div>
      {!items.length ? <p>{zh ? "此条件下没有判定结果。" : "No results match this filter."}</p> :
        <table className="decision-diff nc-impact">
          <thead><tr><th>{zh ? "判定与对象" : "Decision and subject"}</th>
            <th>{zh ? "变更前" : "Before"}</th><th>{zh ? "变更后" : "After"}</th><th>{zh ? "影响范围" : "What changed"}</th></tr></thead>
          <tbody>{items.map((row) => <tr key={JSON.stringify([row.decision, row.subject_type, row.subject_id])}>
            <th scope="row"><strong>{row.decision}</strong><div>{row.subject_type} · {row.subject_id}</div></th>
            <td><ImpactSide row={row.before} zh={zh} /></td>
            <td><ImpactSide row={row.after} zh={zh} /></td>
            <td>{pick(labels[row.change], zh, row.change)}
              {row.changed_rules.length > 0 && <div><small>{zh ? "规则" : "Rules"} · {row.changed_rules.join(", ")}</small></div>}
              {row.changed_fields?.length > 0 && <div><small>{zh ? "字段" : "Fields"} · {row.changed_fields.join(", ")}</small></div>}
              {row.edited_records.length > 0 && <div><small>{row.edited_records.map((r) => r.type + " · " + r.id).join(", ")}</small></div>}
            </td>
          </tr>)}</tbody>
        </table>}
      {(offset > 0 || next != null) && <div className="nc-pages">
        <Button size="small" disabled={!offset} onClick={() => go({ offset: Math.max(0, offset - 50) })}>{zh ? "上一页" : "Previous"}</Button>
        <small>{items.length > 0 ? (offset + 1) + "–" + (offset + items.length) + " / " + matched : matched}</small>
        <Button size="small" disabled={next == null} onClick={() => go({ offset: next })}>{zh ? "下一页" : "Next"}</Button>
      </div>}
    </>}
  </section>;
}

function Comparison({ workspace, graph, target, base, filter, offset, go, zh }) {
  const query = new URLSearchParams({ workspace, snapshot_id: target, compare_to: base, filter, offset });
  const { data, pending, error, retry } = useWorkspaceRead("/runtime/ontology-overview?" + query);
  const previous = useWorkspaceRead("/runtime/graph?" + new URLSearchParams({ workspace, snapshot_id: base }));
  const before = useRecords(previous.data, base);
  const after = useRecords(graph, target);
  if (pending) return <Spin />;
  if (error || data.snapshot_id !== target || !data.delta ||
    (data.impact && (data.impact.base_snapshot_id !== base || data.impact.snapshot_id !== target))) return <Alert type="error"
    title={zh ? "无法读取指定的快照对，未切换到其他版本。" : "The selected comparison is unavailable. No other snapshots were used."}
    action={<Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>} />;
  const { impact } = data;
  const command = "p2o ontology impact --workspace " + workspace + " --snapshot-id " + base + " --compare-to " + target
    + (impact ? " --at " + impact.requested_at : "") + " --filter " + filter + " --offset " + offset + " --json";
  return <>
    <DecisionImpact {...{ impact, filter, offset, go, zh }} />
    {previous.error && <Alert type="warning" title={zh ? "无法读取变更前的证据。" : "Baseline evidence is unavailable."}
      action={<Button onClick={previous.retry}>{zh ? "重试" : "Retry"}</Button>} />}
    <RecordChanges delta={data.delta} {...{ before, after, workspace, zh }} />
    <details>
      <summary>{zh ? "用 CLI 复现对比" : "Reproduce comparison in the CLI"}</summary>
      <pre>{command}</pre>
      <CopyAction zh={zh} text={command} icon={<CopyOutlined />}>{zh ? "复制命令" : "Copy command"}</CopyAction>
    </details>
  </>;
}

function SnapshotHistory({ history, select, zh }) {
  const actions = { apply: ["Applied", "已应用"], rollback: ["Rolled back", "已回滚"], install: ["Created", "已创建"] };
  return <details>
    <summary>{zh ? "快照历史" : "Snapshot history"} <small>{history.length}</small></summary>
    {history.map((event, index) => <div key={index} className="nc-history">
      <div>{pick(actions[event.kind], zh, event.kind)} · <code>{short(event.snapshot_id)}</code></div>
      <small>{utc(event.created_at)}</small>
      <small>{zh ? event.facts + " 个对象 · " + event.relations + " 条关系"
        : "Objects " + event.facts + " · Relationships " + event.relations}</small>
      {event.previous_snapshot_id && <Button size="small" type="text"
        onClick={() => select(event.previous_snapshot_id, event.snapshot_id)}>{zh ? "与上一次比较" : "Compare with previous"}</Button>}
    </div>)}
  </details>;
}

export default function NativeChanges({ workspace, graph, overview, zh }) {
  const [params, setParams] = useSearchParams();
  const target = overview.snapshot_id;
  const history = overview.history || [];
  const snapshots = new Map();
  for (const event of history) {
    if (!snapshots.has(event.snapshot_id)) snapshots.set(event.snapshot_id, event);
  }
  const base = params.get("compare_to") || snapshots.get(target)?.previous_snapshot_id;
  const filter = Object.hasOwn(filterNames, params.get("filter")) ? params.get("filter") : "changed";
  const start = Number(params.get("offset"));
  const offset = Number.isSafeInteger(start) && start > 0 ? start : 0;
  const options = [...snapshots.values()].map((event) => ({
    value: event.snapshot_id,
    label: short(event.snapshot_id) + " · " + utc(event.created_at) +
      (event.snapshot_id === overview.active_snapshot ? (zh ? " · 生效" : " · Active") : ""),
  }));
  function go(patch) {
    setParams(change(params, { snapshot_id: target, compare_to: base, ...patch }));
  }
  function select(from, to) {
    go({ compare_to: from, snapshot_id: to, filter: null, offset: null });
  }
  return <div className="decision-workspace workspace-changes native-changes">
    <div className="nc-pair">
      <div>
        <small>{zh ? "变更前" : "Before"}</small>
        <Select aria-label={zh ? "变更前快照" : "Before snapshot"} value={base || undefined}
          placeholder={zh ? "选择快照" : "Select a snapshot"}
          options={options.map((o) => ({ ...o, disabled: o.value === target }))}
          onChange={(value) => select(value, target)} />
      </div>
      <Button type="text" icon={<SwapOutlined />} disabled={!base} aria-label={zh ? "交换快照" : "Swap snapshots"}
        onClick={() => select(target, base)} />
      <div>
        <small>{zh ? "变更后" : "After"}</small>
        <Select aria-label={zh ? "变更后快照" : "After snapshot"} value={target}
          options={options.map((o) => ({ ...o, disabled: o.value === base }))}
          onChange={(value) => select(base, value)} />
      </div>
    </div>
    {!base || base === target ? <p>{snapshots.size < 2
      ? (zh ? "目前只有一个快照。用 CLI 应用下一次变更后，即可对比字段与判定结果。"
        : "Only one snapshot is available. Apply a change in the CLI to compare fields and decisions.")
      : (zh ? "请选择两个不同的快照。" : "Select two different snapshots to compare.")}</p>
      : <Comparison key={base + target} {...{ workspace, graph, target, base, filter, offset, go, zh }} />}
    {history.length > 0 && <SnapshotHistory {...{ history, select, zh }} />}
  </div>;
}
