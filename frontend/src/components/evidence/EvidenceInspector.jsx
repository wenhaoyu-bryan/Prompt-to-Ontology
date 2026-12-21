import { useState } from "react";
import { Button, Drawer, Select, Spin, theme } from "antd";
import { ArrowRightOutlined, CodeOutlined, CopyOutlined, FileSearchOutlined, FileTextOutlined } from "@ant-design/icons";
import { Link, useSearchParams } from "react-router-dom";
import { change, display, focusOn, queryFor } from "../graph/views/graphData";
import { useWorkspaceRead } from "../../providers/workspaceRuntime";
import { fieldName, outcome } from "../../pages/decisionSummary";
import CopyAction from "./CopyAction";
import "./evidence.css";

// Rebuild from the inspected graph, including the comparison side of a trace.
// Never mix the currently selected revision or a UI filter into a citation.
function pinnedGraph(data, item, workspace, ontology) {
  const focus = item.source ? data.nodes.find((node) => node.id === item.source) : item;
  const subject = data.decision && data.nodes.find((node) => node.id === data.decision.subject);
  if (!focus || !data.snapshot_id || (!workspace && !(ontology && subject))) return null;
  const params = new URLSearchParams(workspace ? { workspace } : { ontology });
  return "/graph?" + change(params, {
    ...focusOn(focus),
    edge: item.source ? item.id : null,
    snapshot_id: data.snapshot_id,
    evaluation_version: data.evaluation_version,
    capability: workspace && subject ? data.capability : null,
    subject_id: workspace ? subject?.record_id : null,
    order_line_id: workspace ? null : subject?.record_id,
    requested_at: data.decision?.result.requested_at,
  });
}

function Source({ entry, zh }) {
  const verified = entry.verified === true;
  const status = verified
    ? (zh ? "原文已校验" : "Verified source")
    : entry.verified === false
      ? (zh ? "原文不可用或校验失败，已隐藏内容。" : "Source unavailable or digest mismatch. Text withheld.")
      : (zh ? "仅有来源定位，未校验原文。" : "Source reference only. Original text not verified.");
  return <div className="ei-source">
    <div><FileTextOutlined /> <code>{entry.source}</code> · <code>{entry.locator}</code></div>
    <small>{status}</small>
    {verified && entry.excerpt && <blockquote>{entry.excerpt}{entry.truncated ? "…" : ""}</blockquote>}
    {entry.sha256 && <details>
      <summary>SHA-256</summary>
      <code>{entry.sha256}</code>
    </details>}
  </div>;
}

function Fields({ rows }) {
  return <dl>
    {rows.map(([key, value], i) =>
      <div key={key + i}><dt>{key}</dt><dd><code>{display(value)}</code></dd></div>)}
  </dl>;
}

function Record({ data, item, workspace, graphPath, sourceRef, zh, onClose }) {
  const [params] = useSearchParams();
  const scope = workspace || data.workspace || params.get("workspace");
  const ontology = scope ? null : params.get("ontology");
  const link = graphPath ?? pinnedGraph(data, item, scope, ontology);
  const relationship = Boolean(item.source);
  const join = relationship && data.schema.link_types.find((t) => t.name === item.type)?.join;
  const title = (zh && item.label_zh) || item.properties?.name || item.properties?.title || item.label;
  const { decision } = data;
  const checks = decision && !relationship ? decision.checks.filter((c) => c.refs.includes(item.id)) : [];
  const cited = !relationship && decision?.cited.includes(item.id);
  const refs = item.evidence || [];
  const sources = sourceRef && refs.includes(sourceRef) ? [sourceRef, ...refs.filter((ref) => ref !== sourceRef)] : refs;
  const fields = Object.entries(item.properties || {});
  const versions = [
    [zh ? "工作区" : "Workspace", scope || ontology],
    [zh ? "快照" : "Snapshot", data.snapshot_id],
    [zh ? "映射" : "Mapping", data.mapping_version],
    [zh ? "判定版本" : "Evaluator", data.evaluation_version],
    [zh ? "判定时间" : "Requested at", decision?.result.requested_at],
  ].filter(([, value]) => value);
  const reference = [
    item.id, ...sources.map(({ source, locator }) => source + " · " + locator),
    link ? window.location.origin + link : [scope || ontology, data.snapshot_id].filter(Boolean).join(" · "),
  ].join("\n");
  const context = {
    ...(scope ? { workspace: scope } : { ontology }),
    snapshot_id: data.snapshot_id, mapping_version: data.mapping_version, evaluation_version: data.evaluation_version,
    id: item.id, type: item.type, record_id: item.record_id, properties: item.properties,
    ...(relationship ? { source: item.source, target: item.target, join } : {}),
    evidence: sources.map(({ excerpt, truncated, ...entry }) =>
      entry.verified === true ? { ...entry, excerpt, truncated } : entry),
    ...(decision && !relationship ? {
      subject: decision.subject, capability: data.capability, requested_at: decision.result.requested_at,
      outcome: decision.result.status, cited, checks: checks.map(({ id, outcome }) => ({ id, outcome })),
    } : {}),
    graph_path: link,
  };

  return <div className="ei-record">
    <header>
      <small>{scope || ontology} · {(zh && item.type_zh) || item.type}</small>
      <h3>{display(title || item.record_id || item.type)}</h3>
      {title && item.record_id && <code>{item.record_id}</code>}
      {relationship && <code>{item.source} → {item.target}</code>}
    </header>
    <section>
      <h4>{zh ? "来源记录" : "Source records"}</h4>
      {sources.map((entry, i) => <Source key={i} entry={entry} zh={zh} />)}
      {!sources.length && <small>{zh ? "此快照没有为该条记录提供直接来源。" : "No direct source was recorded in this snapshot."}</small>}
      {join && <Fields rows={[[zh ? "关联条件" : "Join", join]]} />}
    </section>
    {decision && !relationship && <section>
      <h4>{cited ? (zh ? "本次判定已引用" : "Cited by this decision") : (zh ? "本次判定未引用" : "Not cited by this decision")}</h4>
      <small>{decision.subject} · {outcome(decision.result.status, zh)}</small>
      {checks.length > 0 && <Fields rows={checks.map((check) => [
        fieldName(check.id, zh).replace(/^(rule|check):/, ""), outcome(check.outcome, zh),
      ])} />}
    </section>}
    {fields.length > 0 && <section>
      <h4>{zh ? "快照字段" : "Snapshot fields"}</h4>
      <Fields rows={fields} />
    </section>}
    <details className="ei-versions">
      <summary>{zh ? "快照与版本" : "Snapshot and versions"} · <code>{data.snapshot_id?.slice(0, 10)}</code></summary>
      <Fields rows={versions} />
    </details>
    <footer>
      <CopyAction icon={<CopyOutlined aria-hidden="true" />} text={reference} zh={zh}>{zh ? "复制引用" : "Copy reference"}</CopyAction>
      <CopyAction icon={<CodeOutlined aria-hidden="true" />} text={JSON.stringify(context, null, 2)} zh={zh}>{zh ? "复制给 Agent" : "Copy for agent"}</CopyAction>
      {link && <Link to={link} onClick={onClose}>{zh ? "在图谱中查看" : "View in graph"} <ArrowRightOutlined aria-hidden="true" /></Link>}
    </footer>
  </div>;
}

function InspectorDrawer({ open, zh, onClose, children }) {
  const { token } = theme.useToken();
  return <Drawer size="min(100vw, 480px)" title={zh ? "证据详情" : "Evidence Inspector"} placement="right"
    open={open} onClose={onClose} destroyOnHidden>
    <div className="ei-inspector" style={{ "--ei-bg": token.colorBgElevated }}>{children}</div>
  </Drawer>;
}

export default function EvidenceInspector({ zh, item, data, onClose, workspace, graphPath, sourceRef }) {
  return <InspectorDrawer open={Boolean(item && data)} zh={zh} onClose={onClose}>
    {item && data && <Record key={data.snapshot_id + item.id} {...{ item, data, zh, workspace, graphPath, sourceRef, onClose }} />}
  </InspectorDrawer>;
}

function Trigger({ zh, onClick, children }) {
  return <Button type="text" size="small" aria-haspopup="dialog" icon={<FileSearchOutlined aria-hidden="true" />} onClick={onClick}>
    {children || (zh ? "查看证据" : "Inspect evidence")}
  </Button>;
}

export function EvidenceButton({ children, ...props }) {
  const [open, setOpen] = useState(false);
  if (!props.data?.snapshot_id || !props.item) return null;
  return <>
    <Trigger zh={props.zh} onClick={() => setOpen(true)}>{children}</Trigger>
    <EvidenceInspector {...props} item={open ? props.item : null} onClose={() => setOpen(false)} />
  </>;
}

// A decision result contains references, not the source rows. Resolve the exact
// permalink only on demand, and never substitute the current approved graph.
function CitedRecords({ result, zh, onClose }) {
  const [selected, setSelected] = useState();
  const row = result.decisions[0];
  const query = queryFor(new URLSearchParams(result.web_path.split("?")[1]));
  const pinned = query?.get("workspace") === result.workspace && query.get("snapshot_id") === row.snapshot_id &&
    query.get("evaluation_version") === row.evaluation_version && query.has("subject_id") && query.has("requested_at");
  const { data, pending, retry } = useWorkspaceRead(pinned ? "/runtime/graph?" + query : null);
  if (pending) return <Spin size="small" />;
  if (!data?.decision || data.snapshot_id !== row.snapshot_id || data.evaluation_version !== row.evaluation_version ||
      data.decision.subject !== result.subject_type + ":" + query.get("subject_id") ||
      data.decision.result.requested_at !== row.requested_at || data.capability !== result.capability) {
    return <div role="alert">
      <p>{zh ? "无法读取此判定的固定快照，未切换到其他版本。" : "This decision’s snapshot is unavailable. No other version was used."}</p>
      {pinned && <Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>}
    </div>;
  }
  const cited = new Set(data.decision.cited);
  const records = data.nodes.filter((n) => cited.has(n.id));
  const item = records.find((n) => n.id === (selected || data.decision.subject)) || records[0];
  if (!item) return <p>{zh ? "此判定没有引用记录。" : "No records cited by this decision."}</p>;
  return <>
    <Select aria-label={zh ? "引用记录" : "Cited record"} value={item.id} onChange={setSelected}
      options={records.map((n) => ({ label: ((zh && n.type_zh) || n.type) + " · " + n.record_id, value: n.id }))} />
    <Record key={item.id} workspace={result.workspace} {...{ data, item, zh, onClose }} />
  </>;
}

export function DecisionEvidenceButton({ result, zh }) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  return <>
    <Trigger zh={zh} onClick={() => setOpen(true)} />
    <InspectorDrawer open={open} zh={zh} onClose={close}>
      {open && <CitedRecords {...{ result, zh }} onClose={close} />}
    </InspectorDrawer>
  </>;
}
