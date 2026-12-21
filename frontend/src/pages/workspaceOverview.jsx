import { useState, useEffect } from "react";
import { Alert, Button, Pagination, Spin, Typography } from "antd";
import { ArrowRightOutlined, DownOutlined, FileTextOutlined, LinkOutlined, NodeIndexOutlined } from "@ant-design/icons";
import { Link, useLocation, useOutletContext, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useWorkspaceRead } from "../providers/workspaceRuntime";
import { EvidenceButton } from "../components/evidence/EvidenceInspector";
import { short } from "../components/graph/views/graphData";
import { CopyAction, Verdict } from "./decisionEvidence";
import { condition } from "./decisionSummary";
import WorkspaceReviews from "./workspaceReviews";
import NativeChanges from "./nativeChanges";
import "./workspaceCatalog.css";

const decisionPageSize = 5;
const overviewPath = (params) => "/workspace/overview?" + new URLSearchParams(params);
const graphPath = (pins, view, extra) => "/graph?" + new URLSearchParams({ ...pins, view, ...extra });

function Unavailable({ zh, retry, current }) {
  return <Alert type="warning"
    title={current ? (zh ? "无法打开此快照，未切换到当前版本。" : "Snapshot unavailable. No other version was loaded.")
      : (zh ? "工作区不可用或链接不完整。" : "Workspace unavailable or link incomplete.")}
    description={<div className="ov-tools">
      {retry && <Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>}
      {current && <Link to={current}>{zh ? "查看当前版本" : "View current version"}</Link>}
      <Link to="/workspace">{zh ? "返回本体工作区" : "Back to workspace"}</Link>
    </div>} />;
}

export default function WorkspaceOverview() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const [params] = useSearchParams();
  const { shared } = useOutletContext();
  const catalog = useWorkspaceRead("/runtime/graph-ontologies");
  const name = params.get("workspace");
  const entry = shared.data?.workspaces.find(row => row.workspace === name);
  const native = catalog.data?.ontologies.includes(name);
  const view = params.get("view") || "overview";
  const allowed = ["workspace", "view", "snapshot_id", ...(!native ? ["evaluation_version"] : []),
    ...(view === "changes" ? native ? ["compare_to", "filter", "offset"] : ["review", "impact", "tab"] : [])];
  if (shared.pending || catalog.pending) return <Spin />;
  if (shared.error || catalog.error) return <Unavailable zh={zh} retry={shared.error ? shared.retry : catalog.retry} />;
  if (!name || Boolean(entry) === Boolean(native) || entry?.error || !["overview", "changes"].includes(view)
    || [...params.keys()].some(key => !allowed.includes(key) || params.getAll(key).length !== 1 || !params.get(key))
    || (entry && params.has("snapshot_id") !== params.has("evaluation_version"))) return <Unavailable zh={zh} />;
  return <WorkspaceContent key={name} {...{ workspace: name, zh, entry, params, view }} />;
}

function WorkspaceContent({ workspace, zh, entry, params, view }) {
  const snapshot = params.get("snapshot_id");
  const request = { workspace };
  if (snapshot) request.snapshot_id = snapshot;
  if (entry && snapshot) request.evaluation_version = params.get("evaluation_version");
  const summary = useWorkspaceRead(entry ? null : "/runtime/ontology-overview?" + new URLSearchParams({ ...request, limit: decisionPageSize }));
  const overview = summary.data;
  const matches = !overview || (overview.workspace === workspace && (!snapshot || overview.snapshot_id === snapshot));
  if (matches && overview) request.snapshot_id = overview.snapshot_id;
  const model = useWorkspaceRead(entry || (overview && matches) ? "/runtime/graph?" + new URLSearchParams(request) : null);
  const graph = model.data;
  const { key } = useLocation();
  const { setOverviewScope } = useOutletContext();
  useEffect(() => {
    if (!graph || (snapshot && snapshot !== graph.snapshot_id)) return;
    const scope = new URLSearchParams({ workspace, snapshot_id: graph.snapshot_id });
    if (entry) scope.set("evaluation_version", graph.evaluation_version);
    setOverviewScope({ key, search: "?" + scope });
  }, [key, graph, entry, workspace, snapshot, setOverviewScope]);
  if (summary.pending || model.pending) return <Spin />;
  if (!graph || (request.snapshot_id && graph.snapshot_id !== request.snapshot_id)
    || (entry && graph.capability !== entry.capability) || (entry && snapshot && graph.evaluation_version !== request.evaluation_version)) {
    return <Unavailable zh={zh} retry={summary.error || !matches ? summary.retry : model.retry}
      current={snapshot && overviewPath({ workspace })} />;
  }
  const pins = { workspace, snapshot_id: graph.snapshot_id };
  if (entry) pins.evaluation_version = graph.evaluation_version;
  const changes = view === "changes";
  const canReview = !entry || entry.reviews_enabled;
  const current = overview ? overview.active_snapshot === graph.snapshot_id : !snapshot;
  const link = overviewPath(pins);
  // Proposals belong to the workspace. A native diff always compares a specific snapshot.
  const changesLink = overviewPath({ ...(entry ? { workspace } : pins), view: "changes" });
  return <div className="ontology-overview">
    <div className="ov-heading">
      <div>
        <Typography.Title level={1}>{workspace}</Typography.Title>
        <div className="ov-metadata">
          <span>{entry ? entry.capability : (zh ? "CLI 本体" : "CLI ontology")}</span>
          {(!entry || !changes) && <span title={graph.snapshot_id}>
            {current ? (zh ? "当前快照" : "Current snapshot") : (zh ? "固定快照" : "Pinned snapshot")} <code>{short(graph.snapshot_id)}</code>
          </span>}
          {snapshot && !current && !changes && <Link to={overviewPath({ workspace })}>{zh ? "查看当前版本" : "View current version"}</Link>}
        </div>
      </div>
      <div className="ov-tools">
        {!changes && <CopyAction zh={zh} icon={<LinkOutlined />} text={window.location.origin + link}>
          {zh ? "复制快照链接" : "Copy snapshot link"}
        </CopyAction>}
        <Link className="ov-graph" to={graphPath(pins, "model")}><NodeIndexOutlined />{zh ? "查看图谱" : "Open graph"}</Link>
      </div>
    </div>
    <nav className="ov-tabs" aria-label={zh ? "工作区视图" : "Workspace views"}>
      <Link to={snapshot && !(entry && changes) ? link : overviewPath({ workspace })} aria-current={changes ? undefined : "page"}>
        {zh ? "概览" : "Overview"}
      </Link>
      {canReview && <Link to={changesLink} aria-current={changes ? "page" : undefined}>{zh ? "变更" : "Changes"}</Link>}
    </nav>
    {changes ? !canReview ? <Unavailable zh={zh} /> : entry
      ? <WorkspaceReviews entry={entry} zh={zh} inWorkspace />
      : <NativeChanges {...{ zh, workspace, overview, graph }} />
      : <OverviewBody key={graph.snapshot_id} {...{ zh, entry, overview, graph, pins, changesLink }} />}
  </div>;
}

function OverviewBody({ zh, entry, overview, graph, pins, changesLink }) {
  const { object_types: types, link_types: links } = graph.schema;
  const stats = [
    [types.length, zh ? "对象类型" : "object types"], [links.length, zh ? "关系类型" : "link types"],
    [graph.nodes.length, zh ? "对象" : "objects"], [graph.links.length, zh ? "关系" : "links"],
  ];
  return <>
    <div className="ov-metrics">{stats.map(([amount, label]) =>
      <span key={label}><strong>{amount}</strong> {label}</span>)}</div>
    <div className="ov-columns">
      <div>
        <SchemaList {...{ graph, zh, pins, types, links }} />
        <Sources {...{ graph, zh, pins, overview }} />
      </div>
      <div>
        {entry ? <PackageSummary {...{ zh, entry, changesLink }} /> :
          <Decisions {...{ zh, graph, overview, pins, changesLink }} />}
        <section>
          <div className="ov-section-heading"><h2>{zh ? "版本信息" : "Version details"}</h2></div>
          <dl className="ov-version">
            {overview && <><dt>{zh ? "修订" : "Revision"}</dt><dd title={overview.revision}><code>{short(overview.revision)}</code></dd></>}
            <dt>{zh ? "数据映射" : "Mapping"}</dt><dd>{graph.mapping_version}</dd>
            <dt>{zh ? "判定引擎" : "Evaluator"}</dt><dd>{entry ? graph.evaluation_version : overview.evaluation_version}</dd>
          </dl>
        </section>
      </div>
    </div>
  </>;
}

function SchemaList({ zh, graph, pins, types, links }) {
  const groups = new Map(types.map(t => [t.name, { records: [], links: [] }]));
  for (const n of graph.nodes) groups.get(n.type)?.records.push(n);
  for (const l of links) groups.get(l.source_type)?.links.push(l);
  return <section>
    <div className="ov-section-heading">
      <h2>{zh ? "本体模型" : "Ontology model"}</h2>
      <Link to={graphPath(pins, "objects")}>{zh ? "浏览对象" : "Browse objects"} <ArrowRightOutlined /></Link>
    </div>
    {!types.length && <p className="ov-muted">{zh ? "此快照没有对象类型。" : "No object types in this snapshot."}</p>}
    {types.map(type => {
      const group = groups.get(type.name);
      return <div className="ov-record" key={type.name}>
        <div>
          <Link to={graphPath(pins, "model", { type: type.name })}><strong>{type.name}</strong></Link>
          {group.links.map(l => <small key={l.name}>{l.name} → {l.target_type}</small>)}
          {!group.links.length && <small>{type.properties?.map(p => p.name).join(" · ")}</small>}
        </div>
        {group.records.length ? <Link className="ov-count" to={graphPath(pins, "objects", {
          node_type: type.name, node: group.records[0].record_id,
        })}>{group.records.length} <ArrowRightOutlined /></Link> : <small>0</small>}
      </div>;
    })}
  </section>;
}

function Sources({ graph, zh, pins, overview }) {
  const groups = new Map();
  for (const record of [...graph.nodes, ...graph.links]) {
    for (const ref of record.evidence || []) {
      if (!groups.has(ref.source)) groups.set(ref.source, []);
      groups.get(ref.source).push({ record, ref });
    }
  }
  const validation = overview?.validation;
  const total = [...groups.values()].reduce((n, refs) => n + refs.length, 0);
  return <section>
    <div className="ov-section-heading">
      <h2>{zh ? "证据来源" : "Evidence sources"} <span>{groups.size}</span></h2>
      <span>{validation ? (zh ? "已核验 " : "Verified ") + validation.verified + " / " + validation.citations
        : total + (zh ? " 条引用" : " citations")}</span>
    </div>
    {validation && (validation.uncited > 0 || validation.stale > 0 || validation.unverified > 0) &&
      <p className="ov-muted">{zh ? "未引用 " : "Uncited "}{validation.uncited} · {zh ? "来源已变化 " : "Stale "}{validation.stale} · {zh ? "未核验 " : "Unverified "}{validation.unverified}</p>}
    {!groups.size && <p className="ov-muted">{zh ? "此快照没有来源引用。" : "No citations in this snapshot."}</p>}
    {[...groups].map(([name, records]) =>
      <SourceGroup key={name} {...{ name, records, graph, zh, workspace: pins.workspace }} />)}
  </section>;
}

function SourceGroup({ name, records, graph, zh, workspace }) {
  const [open, setOpen] = useState(false);
  const [page, setPage] = useState(1);
  return <details className="ov-source" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>
      <span className="ov-identity"><FileTextOutlined />{name}</span>
      <span className="ov-identity">{records.length} <DownOutlined /></span>
    </summary>
    {open && <div className="ov-citations">
      {records.slice((page - 1) * 8, page * 8).map(({ record, ref }, i) => <div key={i} className="ov-record">
        <div>{record.type} · {record.record_id || record.id} <small>{ref.locator}</small></div>
        <EvidenceButton zh={zh} data={graph} workspace={workspace} item={record} sourceRef={ref} />
      </div>)}
      <Pagination size="small" hideOnSinglePage showSizeChanger={false} total={records.length} current={page}
        onChange={setPage} pageSize={8} />
    </div>}
  </details>;
}

function RuleEvidence({ id, status, zh, graph, pins, inputs, rule }) {
  const fields = inputs?.rules[id] || [];
  const label = <>{id}<Verdict value={status} zh={zh} /></>;
  if (!fields.length) return <div className="ov-rule">{label}</div>;
  return <details className="ov-rule-details" open={status === "failed" || status === "unknown"}>
    <summary className="ov-rule"><DownOutlined />{label}</summary>
    <div className="ov-input">
      {rule && <small>{zh ? "要求 " : "Requires "}{condition(rule.require, zh)}</small>}
      {fields.map(name => {
        const field = inputs.fields[name];
        if (!field) return null;
        return <div key={name}>
          {field.ambiguous && <div>{zh ? "存在多种取值" : "Ambiguous values"}</div>}
          {field.paths.map((path, index) => {
            const record = path.record;
            const item = (path.relationship ? graph.links : graph.nodes)
              .find(r => r.type === record.type && r.record_id === record.id);
            return <div key={index}>
              <div className="ov-observation">
                <span>{record.type} · {record.id}</span>
                {item && <EvidenceButton zh={zh} workspace={pins.workspace} data={graph} item={item} />}
              </div>
              <code>{path.gap || (field.property || name) + " = " + JSON.stringify(path.value)}</code>
              {path.links.length > 0 && <small className="ov-path">{path.links.map(l => l.type).join(" / ")}</small>}
            </div>;
          })}
          {field.total > field.paths.length && <small>{zh ? "仅显示前 20 条路径" : "First 20 paths shown"}</small>}
        </div>;
      })}
    </div>
  </details>;
}

function Decisions({ zh, graph, overview, pins, changesLink }) {
  const [page, setPage] = useState(1);
  const number = decisionPageSize;
  const start = (page - 1) * number;
  const extra = useWorkspaceRead(start > 0 ? "/runtime/ontology-overview?" +
    new URLSearchParams({ ...pins, offset: start, limit: number }) : null);
  const totals = overview.impact?.summary;
  const items = start > 0 ? extra.data?.impact?.items : overview.impact?.items;
  return <section>
    <div className="ov-section-heading">
      <h2>{zh ? "判定" : "Decisions"} <span>{overview.definitions.length}</span></h2>
      <Link to={changesLink}>{zh ? "对比版本" : "Compare versions"} <ArrowRightOutlined /></Link>
    </div>
    {!overview.definitions.length ? <p className="ov-muted">{zh ? "此版本尚未定义判定。" : "No decisions defined for this version."}</p> :
      <>
        {overview.definitions.map(d => <div className="ov-record" key={d.name}>
          <div><strong>{d.name}</strong><small>{d.subject_type} · {zh ? d.rules.length + " 条规则" : d.rules.length + " rules"}</small></div>
        </div>)}
        {totals && <p className="ov-muted">
          {zh ? "通过 " : "Passed "}{totals.after.passed} · {zh ? "未通过 " : "Failed "}{totals.after.failed} · {zh ? "无法判定 " : "Unknown "}{totals.after.unknown}
        </p>}
        <Spin spinning={extra.pending}>
          {(!totals || extra.error || extra.data?.impact_error) && <p>{zh ? "无法读取判定结果。" : "Decision results unavailable."}</p>}
          {totals?.total === 0 && <p>{zh ? "此快照中没有适用的对象。" : "No matching subjects in this snapshot."}</p>}
          {items?.map(row => {
            const definition = overview.definitions.find(d => d.name === row.decision);
            return <div className="ov-outcome" key={JSON.stringify([row.decision, row.subject_type, row.subject_id])}>
              <div className="ov-section-heading">
                <Link to={graphPath(pins, "objects", { node_type: row.subject_type, node: row.subject_id })}>
                  <strong>{row.subject_type} · {row.subject_id}</strong>
                </Link>
                <Verdict value={row.after?.status} zh={zh} />
              </div>
              {overview.definitions.length > 1 && <small>{row.decision}</small>}
              {Object.entries(row.after?.rule_outcomes || {}).map(([id, status]) =>
                <RuleEvidence key={id} {...{ id, status, zh, graph, pins }} rule={definition?.rules.find(r => r.id === id)}
                  inputs={row.inputs} />)}
              {row.after?.missing_evidence?.length > 0 && <p>{zh ? "缺失证据 " : "Missing evidence "}{row.after.missing_evidence.join(", ")}</p>}
            </div>;
          })}
        </Spin>
        <Pagination size="small" hideOnSinglePage showSizeChanger={false} onChange={setPage}
          current={page} total={totals?.total || 0} pageSize={number} />
      </>}
  </section>;
}

function PackageSummary({ entry, zh, changesLink }) {
  const reviews = useWorkspaceRead(entry.reviews_enabled ? "/runtime/reviews?" + new URLSearchParams({ workspace: entry.workspace }) : null);
  const pending = reviews.data?.reviews.filter(r => r.status === "pending");
  return <>
    <section>
      <div className="ov-section-heading"><h2>{zh ? "判定" : "Decision"}</h2></div>
      <div className="ov-record">
        <div><strong>{entry.capability}</strong><small>{entry.subject_type}</small></div>
        <Link to={"/workspace/check?" + new URLSearchParams({ workspace: entry.workspace })}>
          {zh ? "新查询" : "New query"} <ArrowRightOutlined />
        </Link>
      </div>
      <p className="ov-muted">{zh ? "新查询使用最新已审核版本。" : "New queries use the latest approved revision."}</p>
    </section>
    {entry.reviews_enabled && <section>
      <div className="ov-section-heading">
        <h2>{zh ? "待审核" : "Pending review"} <span>{pending?.length}</span></h2>
        <Link to={changesLink}>{zh ? "所有变更" : "All changes"} <ArrowRightOutlined /></Link>
      </div>
      {reviews.pending && <Spin size="small" />}
      {reviews.error && <Button onClick={reviews.retry}>{zh ? "重新加载审核记录" : "Reload reviews"}</Button>}
      {pending?.length === 0 && <p className="ov-muted">{zh ? "没有待审核提案。" : "No proposals awaiting review."}</p>}
      {pending?.slice(0, 4).map(r => <Link key={r.review_id} className="ov-record" to={changesLink + "&review=" + encodeURIComponent(r.review_id)}>
        <span>{zh ? "提案" : "Proposal"} <code>{short(r.review_id)}</code></span>
        <small>{zh ? "测试" : "Tests"} <Verdict value={r.tests.status} zh={zh} /></small>
      </Link>)}
    </section>}
  </>;
}
