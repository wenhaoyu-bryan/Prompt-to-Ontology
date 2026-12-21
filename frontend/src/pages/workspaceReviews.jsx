import { useState } from "react";
import { Alert, Button, Input, Modal, Select, Space, Spin } from "antd";
import { ArrowLeftOutlined, ArrowRightOutlined, CopyOutlined, ReloadOutlined } from "@ant-design/icons";
import { Link, useLocation } from "react-router-dom";
import { api } from "../providers/dataProvider";
import { useWorkspaceRead } from "../providers/workspaceRuntime";
import { CopyAction, Verdict } from "./decisionEvidence";
import { condition, fieldName, pick, reasonLabel } from "./decisionSummary";
import "./decisionEvidence.css";
import "./workspaceChanges.css";

const statusNames = {
  approved: ["Approved · awaiting CLI", "已批准 · 待 CLI 应用"],
  rejected: ["Rejected", "已驳回"], applied: ["Applied", "已应用"],
  pending: ["Pending review", "待审核"], stale: ["Outdated", "已失效"],
};
const actions = {
  install: ["Installed", "已安装"], replace: ["Replaced", "已替换"],
  apply: ["Applied", "已应用"], rollback: ["Rolled back", "已回滚"],
};
const utc = (value) => value.replace("T", " ").replace(/(\.\d+)?(Z|\+00:00)$/, " UTC");
const short = (value) => value.slice(0, 10);

function ruleChanges(before, after, zh) {
  const old = before?.rules || [], next = after?.rules || [];
  const ids = [...new Set([...next, ...old].map((r) => r.id))];
  return ids.map((id) => {
    const a = old.findIndex((r) => r.id === id), b = next.findIndex((r) => r.id === id);
    const change = a < 0 ? (zh ? "新增" : "Added") : b < 0 ? (zh ? "移除" : "Removed")
      : JSON.stringify(old[a]) !== JSON.stringify(next[b]) ? (zh ? "已修改" : "Edited") : "";
    const moved = a >= 0 && b >= 0 && a !== b ? "#" + (a + 1) + " → #" + (b + 1) : "";
    return { id, from: old[a], to: next[b], label: [change, moved].filter(Boolean).join(" · ") };
  });
}

function Rule({ rule, zh }) {
  if (!rule) return "—";
  return <><small>{zh ? "条件" : "When"} · {condition(rule.when, zh)}</small>
    <div>{condition(rule.require, zh)}</div></>;
}

function RuleDiff({ before, after, left, right, zh }) {
  const rows = ruleChanges(before, after, zh);
  if (!rows.length) return <p>{zh ? "两个版本都没有附加规则。" : "Neither revision has additional rules."}</p>;
  return <table className="decision-diff">
    <thead><tr><th>{zh ? "规则" : "Rule"}</th><th>{left}</th><th>{right}</th></tr></thead>
    <tbody>{rows.map(({ id, from, to, label }) =>
      <tr key={id} className={label ? "decision-changed" : ""}>
        <th scope="row">{id}<div><small>{label}</small></div></th>
        <td><Rule rule={from} zh={zh} /></td><td><Rule rule={to} zh={zh} /></td>
      </tr>)}</tbody>
  </table>;
}

// Missing evidence describes the proposed result. It can overlap either kind of change.
function impactGroups(cases) {
  return {
    all: cases,
    outcomes: cases.filter((c) => c.before !== c.after),
    reasons: cases.filter((c) => c.before === c.after && c.before_reason !== c.after_reason),
    gaps: cases.filter((c) => c.missing_evidence?.length),
  };
}

const impactLabels = {
  all: ["All cases", "全部用例"], outcomes: ["Outcome changed", "结论变化"],
  reasons: ["Reason only", "仅原因变化"], gaps: ["Missing evidence", "证据缺失"],
};

function assertionResult(tests, zh) {
  if (tests.status === "passed") return zh ? tests.asserted + " 条断言通过"
    : tests.asserted + (tests.asserted === 1 ? " assertion passed" : " assertions passed");
  if (tests.status === "failed") return zh ? tests.failures.length + " 条验收失败"
    : tests.failures.length + (tests.failures.length === 1 ? " failed case" : " failed cases");
  return zh ? "仅校验格式，未提供断言" : "Validation only, no assertions";
}

function CaseRow({ record, entry, snapshot, version, zh }) {
  const { search } = useLocation();
  const path = snapshot && version && "/workspace/check?" + new URLSearchParams({
    workspace: entry.workspace, capability: entry.capability, subject_id: record.subject,
    requested_at: record.requested_at, snapshot_id: snapshot, evaluation_version: version,
  });
  const difference = record.before !== record.after ? "outcomes" : record.before_reason !== record.after_reason ? "reasons" : null;
  return <tr className={difference ? "decision-changed" : ""}>
    <th scope="row">
      <small>{record.question}</small>
      <div>{path ? <Link state={{ reviewSearch: search }} to={path}
        title={zh ? "查看基准判定依据" : "Inspect baseline evidence"}>{record.subject} ↗</Link> : record.subject}</div>
      <small>{utc(record.requested_at)}</small>
    </th>
    <td><Verdict value={record.before} zh={zh} />
      <div><small title={record.before_reason}>{reasonLabel(record.before_reason, zh)}</small></div></td>
    <td><Verdict value={record.after} zh={zh} />
      {difference && <span className="change-label">{pick(impactLabels[difference], zh)}</span>}
      <div><small title={record.after_reason}>{reasonLabel(record.after_reason, zh)}</small></div>
      {record.missing_evidence?.length > 0 &&
        <div>{zh ? "缺少" : "Missing"} · {record.missing_evidence.map((key) => fieldName(key, zh)).join(", ")}</div>}</td>
  </tr>;
}

function Acceptance({ item, entry, version, zh, inWorkspace }) {
  const { cases, tests } = item;
  const { search, state } = useLocation();
  const [filter, setFilter] = useState("all");
  const params = new URLSearchParams(search);
  const selected = inWorkspace ? params.get("impact") : filter;
  const groups = impactGroups(cases);
  const active = Object.hasOwn(groups, selected) ? selected : "all";
  return <section>
    <div className="decision-heading">
      <h2>{zh ? "验收影响" : "Acceptance impact"}</h2>
      <small>{assertionResult(tests, zh)}</small>
    </div>
    {tests.failures?.map((failure, index) => <p key={index}>
      <strong>{failure.question_id || failure.commit} {failure.order_line_id}</strong>
      {" · "}{failure.error || failure.fields.map((field) => zh ? ({ status: "判定结果", reason_code: "判定原因" }[field] || field) : field.replaceAll("_", " ")).join(", ")}
    </p>)}
    {!cases.length ? <p>{zh ? "这份提案没有可对比的验收用例，无法判断影响范围。" : "No acceptance cases were recorded for this proposal. Its impact is unknown."}</p> : <>
      <div className="change-options" role="group" aria-label={zh ? "按验收影响筛选" : "Filter by impact"}>
        {Object.entries(groups).map(([key, rows]) => {
          const label = <>{pick(impactLabels[key], zh)} <span>{rows.length}</span></>;
          if (!inWorkspace) return <button key={key} type="button" aria-pressed={active === key}
            onClick={() => setFilter(key)}>{label}</button>;
          const next = new URLSearchParams(search);
          if (key === "all") next.delete("impact");
          else next.set("impact", key);
          return <Link key={key} aria-current={active === key ? "true" : undefined}
            to={"?" + next} state={state}>{label}</Link>;
        })}
      </div>
      {!groups[active].length ? <p role="status">{zh ? "没有符合此条件的验收用例。" : "No acceptance cases match this filter."}</p> :
        <table className="decision-diff change-cases">
          <caption>{item.base_snapshot && version
            ? (zh ? "点开对象，查看提交时的判定依据。试算使用相同输入，仅覆盖验收用例。"
              : "Open a subject to inspect its baseline evidence. The preview uses the same inputs and covers only these cases.")
            : (zh ? "缺少快照或判定版本，无法查看历史依据。" : "Baseline evidence requires both a snapshot and an evaluator version.")}</caption>
          <thead><tr><th>{zh ? "验收用例" : "Test case"}</th><th>{zh ? "提交时的判定" : "Baseline"}</th>
            <th>{zh ? "提案试算" : "Proposal preview"}</th></tr></thead>
          <tbody>{groups[active].map((record, index) => <CaseRow key={index} record={record} entry={entry}
            snapshot={item.base_snapshot} version={version} zh={zh} />)}</tbody>
        </table>}
    </>}
  </section>;
}

function ReviewAction({ item, data, reload, zh }) {
  const [decision, setDecision] = useState(null);
  const [reason, setReason] = useState("");
  const [posting, setPosting] = useState(false);
  const [error, setError] = useState(null);
  const approve = decision === "approved";
  const confirm = approve ? (zh ? "确认批准" : "Confirm approval") : (zh ? "确认驳回" : "Confirm rejection");
  async function record() {
    if (posting || !reason.trim()) return;
    setPosting(true);
    setError(null);
    try {
      await api.post("/runtime/reviews", { workspace: data.workspace, review_id: item.review_id, decision, reason },
        { headers: { "X-P2O-Review": "1" } });
      setDecision(null);
      reload();
    } catch (err) {
      setError(err.response?.status || 500);
    } finally {
      setPosting(false);
    }
  }
  if (item.status === "stale") return <p>{zh ? "生效版本已切换。请基于当前版本重新提交。" : "The active revision changed. Submit a fresh proposal."}</p>;
  if (item.status === "approved") {
    const command = "p2o package apply --workspace " + data.workspace + " --review " + item.review_id;
    return <><p>{zh ? "已批准，尚未生效。请在原工作区用 CLI 应用。" : "Approved. Use the CLI in this workspace to activate the reviewed revision."}</p>
      <pre>{command}</pre><CopyAction text={command} zh={zh}>{zh ? "复制应用命令" : "Copy apply command"}</CopyAction></>;
  }
  if (item.status !== "pending") return null;
  if (!data.can_review) return <p>{zh ? "先在 CLI 确认本地工作区与已审核版本一致。" : "Check the local and approved revisions with the CLI before reviewing."}</p>;
  return <>
    <div className="decision-toolbar review-actions">
      <small>{item.tests.status === "passed"
        ? (zh ? "批准后仍需 CLI 应用。" : "Activation requires a separate CLI command.")
        : (zh ? "需通过验收断言才能批准。" : "Approval requires passing assertions.")}</small>
      <Space>
        <Button onClick={() => setDecision("rejected")}>{zh ? "驳回" : "Reject"}</Button>
        <Button type="primary" disabled={item.tests.status !== "passed"} onClick={() => setDecision("approved")}>
          {zh ? "批准提案" : "Approve proposal"}
        </Button>
      </Space>
    </div>
    <Modal title={confirm} okText={confirm} open={Boolean(decision)} confirmLoading={posting}
      okButtonProps={{ disabled: !reason.trim() || error === 409 }} onOk={record}
      onCancel={() => { if (!posting) { setDecision(null); setReason(""); setError(null); } }}>
      <p>{data.workspace} · {short(item.base)} → {short(item.candidate)}</p>
      <p>{zh ? "只记录本次审核意见，生效规则保持不变。" : "This records your review. Active rules stay unchanged."}</p>
      <label>{zh ? "审核意见" : "Review reason"}
        <Input.TextArea maxLength={1000} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {error && <Alert type="error" title={error === 409
        ? (zh ? "审核状态或生效版本已改变。" : "The review or active revision changed.")
        : (zh ? "无法保存审核意见。" : "Unable to save the review.")}
        action={<Button onClick={reload}>{zh ? "重新加载" : "Reload"}</Button>} />}
    </Modal>
  </>;
}

function PolicyDiff({ before, after, zh }) {
  function facts(policies) {
    return new Map(policies.flatMap(({ policy_id, ...fields }) =>
      Object.entries(fields).map(([field, value]) => [policy_id + " · " + fieldName(field, zh), value])));
  }
  function format(value) {
    if (value === undefined) return "—";
    if (typeof value === "boolean") return value ? (zh ? "是" : "Yes") : (zh ? "否" : "No");
    return Array.isArray(value) ? value.join(", ") : String(value);
  }
  const a = facts(before), b = facts(after);
  const labels = [...new Set([...a.keys(), ...b.keys()])].filter(
    (key) => JSON.stringify(a.get(key)) !== JSON.stringify(b.get(key)));
  if (!labels.length) return <p>{zh ? "基础政策相同。" : "Base policies are identical."}</p>;
  return <table className="decision-diff">
    <caption>{zh ? "基础政策变更" : "Base policy changes"}</caption>
    <thead><tr><th>{zh ? "政策与字段" : "Policy and field"}</th><th>{zh ? "历史值" : "Historical"}</th>
      <th>{zh ? "生效值" : "Active"}</th></tr></thead>
    <tbody>{labels.map((label) => <tr key={label} className="decision-changed"><th scope="row">{label}</th>
      <td>{format(a.get(label))}</td><td>{format(b.get(label))}</td></tr>)}</tbody>
  </table>;
}

function RevisionDiff({ workspace, target, current, zh }) {
  const { data, pending, error } = useWorkspaceRead("/runtime/comparison?" + new URLSearchParams({
    workspace, revision: target.revision, active: current.revision,
  }));
  if (pending) return <Spin />;
  if (error) return <Alert type="warning" title={zh ? "无法对比这两个版本。请刷新版本记录。"
    : "Cannot compare these revisions. Refresh the revision list."} />;
  const rollback = "p2o package rollback --workspace " + workspace + " --revision " + target.revision;
  return <>
    <PolicyDiff before={data.previous.policies} after={data.current.policies} zh={zh} />
    <RuleDiff before={data.previous.rules} after={data.current.rules} left={zh ? "历史规则" : "Historical rules"}
      right={zh ? "生效规则" : "Active rules"} zh={zh} />
    <details><summary>{zh ? "查看 CLI 回滚命令" : "Show CLI rollback command"}</summary>
      <p>{zh ? "回滚会恢复本地输入、规则和验收资料。共享版本保持不变，需另行确认。"
        : "Rollback restores the local inputs, rules and tests. The shared version stays unchanged until approved."}</p>
      <pre>{rollback}</pre>
      <CopyAction text={rollback} zh={zh}>{zh ? "复制回滚命令" : "Copy rollback command"}</CopyAction>
    </details>
  </>;
}

function Versions({ data, zh }) {
  const current = data.history?.find((revision) => revision.revision === data.active);
  const previous = (data.history || []).filter((revision) => revision !== current);
  const [id, setId] = useState(previous[0]?.revision);
  const target = previous.find((revision) => revision.revision === id);
  if (!current) return <p>{zh ? "暂无可用的本地版本记录。" : "No local revision history is available."}</p>;
  return <section>
    <h2>{zh ? "本地版本" : "Local revision"} · {current.version} · <code>{short(current.revision)}</code></h2>
    <p><small>{zh ? "数据快照" : "Snapshot"}</small> <code>{current.snapshot_id}</code></p>
    {target ? <>
      <Select aria-label={zh ? "对比版本" : "Compare revision"} style={{ width: "min(100%, 340px)" }}
        value={target.revision} onChange={setId} options={previous.map((r) => ({
          value: r.revision, label: r.version + " · " + short(r.revision),
        }))} />
      <p><small>{zh ? "历史快照" : "Historical snapshot"}</small> <code>{target.snapshot_id}</code></p>
      <RevisionDiff workspace={data.workspace} target={target} current={current} zh={zh} />
    </> : <p>{zh ? "暂无其他版本。" : "No other revisions."}</p>}
    <h2 style={{ marginBlock: 16 }}>{zh ? "启用与回滚记录" : "Activation history"}</h2>
    {!data.activations?.length && <small>{zh ? "尚未记录版本切换。旧版本没有操作时间记录。" : "No recorded transitions. Older revisions have no recorded activation time."}</small>}
    {data.activations?.map((event, index) => <div className="decision-source" key={index}>
      <strong>{pick(actions[event.kind], zh, event.kind)}</strong>
      <code>{event.previous && short(event.previous) + " → "}{short(event.revision)}</code>
      <small>{utc(event.created_at)}</small>
    </div>)}
  </section>;
}

function ProposalRow({ item, to, state, zh }) {
  const changed = ruleChanges(item.before, item.after, zh).filter((row) => row.label);
  const first = changed[0];
  const { all, outcomes, reasons, gaps } = impactGroups(item.cases);
  return <li>
    <Link className="change-proposal" to={to} state={state}>
      <div className="change-title">
        <strong>{first?.id || short(item.candidate)}</strong>
        {changed.length > 1 && <small> +{changed.length - 1}</small>}
        <div>{first && <small>{first.label} · {condition((first.to || first.from).require, zh)}</small>}</div>
      </div>
      <div className="change-impact">
        <span>{assertionResult(item.tests, zh)}</span>
        <div><small>{!all.length ? (zh ? "无验收用例" : "No acceptance cases") : zh
          ? all.length + " 条用例中，" + outcomes.length + " 条结论变化，" + reasons.length + " 条仅原因变化"
          : "Cases " + all.length + " · Outcome changed " + outcomes.length + " · Reason only " + reasons.length}
          {gaps.length > 0 && (zh ? " · 缺证 " : " · Missing evidence ") + gaps.length}</small></div>
      </div>
      <div className="change-status">
        <span>{pick(statusNames[item.status], zh, item.status)}</span>
        <div><small>{utc(item.created_at)}</small></div>
      </div>
      <ArrowRightOutlined aria-hidden="true" />
    </Link>
  </li>;
}

function Proposals({ entry, proposals, zh, to }) {
  const [status, setStatus] = useState("all");
  const { state } = useLocation();
  const visible = status === "all" ? proposals : proposals.filter((p) => p.status === status);
  const command = "p2o package propose ./candidate --workspace " + entry.workspace + " --json";
  const options = Object.entries(statusNames).map(([value, pair]) => {
    const count = proposals.filter((p) => p.status === value).length;
    return { value, label: pick(pair, zh) + " (" + count + ")", disabled: !count };
  });
  return <>
    {!proposals.length ? <p>{zh ? "尚无提案。用 CLI 提交后，即可对比规则并审核验收结果。"
      : "No proposals. Submit a rule change from the CLI to review its impact here."}</p> : <>
      <div className="decision-heading">
        <h2>{zh ? "规则提案" : "Rule proposals"}</h2>
        <Select aria-label={zh ? "按状态筛选" : "Filter by status"} variant="borderless" popupMatchSelectWidth={false}
          value={status} onChange={setStatus} options={[
            { value: "all", label: (zh ? "全部状态" : "All statuses") + " (" + proposals.length + ")" }, ...options,
          ]} />
      </div>
      <ul className="change-list">
        {visible.map((item) => <ProposalRow key={item.review_id} item={item} to={to(item)} state={state} zh={zh} />)}
      </ul>
    </>}
    <details open={!proposals.length}>
      <summary>{zh ? "从 CLI 提交规则" : "Propose rules from the CLI"}</summary>
      <p>{zh ? "只读取该目录中的 decision-rules.json，沿用生效版本的数据和验收题。"
        : "Only decision-rules.json is read. The installed inputs and acceptance tests stay fixed."}</p>
      <pre>{command}</pre>
      <CopyAction text={command} icon={<CopyOutlined />} zh={zh}>{zh ? "复制提案命令" : "Copy proposal command"}</CopyAction>
    </details>
  </>;
}

export default function WorkspaceReviews({ entry, view, zh, inWorkspace = false }) {
  const { search, state } = useLocation();
  const params = new URLSearchParams(search);
  const versions = inWorkspace ? params.get("tab") === "versions" : view === "versions";
  const id = !versions && params.get("review");
  const { data, pending, retry, error } = useWorkspaceRead("/runtime/reviews?workspace=" + encodeURIComponent(entry.workspace));
  if (pending) return <Spin />;
  if (error) return <Alert type="error" title={zh ? "无法读取审核记录。" : "Review records unavailable."}
    action={<Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>} />;
  const item = data.reviews.find((r) => r.review_id === id);
  const count = data.reviews.filter((r) => r.status === "pending").length;
  for (const key of ["review", "impact", "tab"]) params.delete(key);
  const list = "?" + params;
  const proposalPath = (proposal) => inWorkspace ? list + "&review=" + encodeURIComponent(proposal.review_id) : proposal.web_path;
  return <div className={inWorkspace ? "decision-workspace workspace-changes" : "workspace-changes"}>
    <div className="decision-heading">
      {inWorkspace ? <nav className="change-options" aria-label={zh ? "变更视图" : "Change views"}>
        <Link state={state} to={list} aria-current={!versions ? "page" : undefined}>{zh ? "提案" : "Proposals"}
          {count > 0 && <span>{zh ? count + " 条待审核" : count + " pending"}</span>}</Link>
        <Link state={state} to={list + "&tab=versions"} aria-current={versions ? "page" : undefined}>{zh ? "版本记录" : "Revisions"}</Link>
      </nav> : <h1>{entry.workspace} · {versions ? (zh ? "版本记录" : "Revisions") : (zh ? "规则审核" : "Rule reviews")}</h1>}
      <Button type="text" icon={<ReloadOutlined />} onClick={retry}>{zh ? "刷新" : "Refresh"}</Button>
    </div>
    {data.approved_revision && <p className="workspace-note">
      {zh ? "对外查询使用已审核版本" : "Shared checks use approved revision"} <code>{short(data.approved_revision)}</code>
      {data.active !== data.approved_revision && (zh ? "。本地版本尚未同步到共享查询。" : ". Local changes have not been shared.")}
    </p>}
    {versions ? <Versions data={data} zh={zh} /> :
      !id ? <Proposals entry={entry} proposals={data.reviews} zh={zh} to={proposalPath} /> : <>
        <Link className="change-back" state={state} to={list}><ArrowLeftOutlined /> {zh ? "全部提案" : "All proposals"}</Link>
        {!item ? <Alert title={zh ? "未找到该提案。" : "Proposal not found."} type="warning" /> :
          <>
            <div className="decision-heading">
              <h2>{pick(statusNames[item.status], zh)}</h2>
              <small><code>{short(item.base)} → {short(item.candidate)}</code> · {utc(item.created_at)}</small>
            </div>
            <RuleDiff before={item.before} after={item.after} left={zh ? "提交时的规则" : "Rules at submission"}
              right={zh ? "提案" : "Proposal"} zh={zh} />
            <Acceptance key={item.review_id} item={item} entry={entry} version={data.evaluation_version} zh={zh} inWorkspace={inWorkspace} />
            {item.reviewed_at && <p><strong>{zh ? "本机审核" : "Local review"}</strong> · {utc(item.reviewed_at)} · {item.reason}</p>}
            {item.applied_at && <p>{zh ? "已应用" : "Applied"} · {utc(item.applied_at)}</p>}
            <ReviewAction key={"action-" + item.review_id} item={item} data={data} reload={retry} zh={zh} />
          </>}
      </>}
  </div>;
}
