import { useState } from "react";
import { Alert, Button, Input, Modal, Select, Space, Spin, Typography } from "antd";
import { Link, useLocation } from "react-router-dom";
import { api } from "../providers/dataProvider";
import { useWorkspaceRead } from "../providers/workspaceRuntime";
import { CopyAction, Verdict } from "./decisionEvidence";
import { condition, fieldName, outcome, pick, reasonLabel } from "./decisionSummary";

const { Text } = Typography;
const statusNames = {
  approved: ["Approved · awaiting CLI", "已批准 · 待 CLI 应用"],
  rejected: ["Rejected", "已驳回"], applied: ["Applied", "已应用"],
  pending: ["Pending review", "待审核"], stale: ["Outdated", "已失效"],
};
const actions = {
  install: ["Installed", "已安装"], replace: ["Replaced", "已替换"],
  apply: ["Applied", "已应用"], rollback: ["Rolled back", "已回滚"],
};
const utc = (value) => value.replace("T", " ").replace(/(\.\d+)?Z$/, " UTC");
const short = (value) => value.slice(0, 10);
const rules = (definition) => definition?.rules || [];

function Rule({ rule, zh }) {
  if (!rule) return "—";
  return <><small>{zh ? "条件" : "When"} · {condition(rule.when, zh)}</small>
    <div>{condition(rule.require, zh)}</div></>;
}

function RuleDiff({ before, after, left, right, zh }) {
  const old = rules(before), next = rules(after);
  const ids = [...new Set([...next, ...old].map((r) => r.id))];
  if (!ids.length) return <p>{zh ? "两个版本都没有附加规则。" : "Neither revision has additional rules."}</p>;
  return <table className="decision-diff">
    <thead><tr><th>{zh ? "规则" : "Rule"}</th><th>{left}</th><th>{right}</th></tr></thead>
    <tbody>{ids.map((id) => {
      const a = old.findIndex((r) => r.id === id), b = next.findIndex((r) => r.id === id);
      const changed = a !== b || JSON.stringify(old[a]) !== JSON.stringify(next[b]);
      return <tr key={id} className={changed ? "decision-changed" : ""}>
        <th scope="row">{id}
          <small style={{ display: "block" }}>{a < 0 ? (zh ? "新增" : "Added") : b < 0 ? (zh ? "移除" : "Removed")
            : a !== b ? "#" + (a + 1) + " → #" + (b + 1) : changed ? (zh ? "已修改" : "Edited") : ""}</small>
        </th>
        <td><Rule rule={old[a]} zh={zh} /></td><td><Rule rule={next[b]} zh={zh} /></td>
      </tr>;
    })}</tbody>
  </table>;
}

function Acceptance({ item, entry, version, zh }) {
  const { cases, tests } = item;
  const { search } = useLocation();
  const changes = cases.filter((c) => c.before !== c.after).length;
  const result = tests.status === "passed"
    ? (zh ? tests.asserted + " 条断言通过" : tests.asserted + (tests.asserted === 1 ? " assertion passed" : " assertions passed"))
    : tests.status === "failed"
      ? (zh ? tests.failures.length + " 条验收失败" : tests.failures.length + (tests.failures.length === 1 ? " failed case" : " failed cases"))
      : (zh ? "仅通过格式校验，缺少验收断言" : "Validation only, no acceptance assertions");
  return <section>
    <h2>{zh ? "验收结果" : "Acceptance"} · {result}</h2>
    {tests.failures?.map((failure, index) => <p key={index}>
      <strong>{failure.question_id || failure.commit} {failure.order_line_id}</strong>
      {" · "}{failure.error || failure.fields.map((field) => zh ? ({ status: "判定结果", reason_code: "判定原因" }[field] || field) : field.replaceAll("_", " ")).join(", ")}
    </p>)}
    {cases.length > 0 && <table className="decision-diff">
      <caption>{zh ? "验收范围内 " + cases.length + " 条记录，" + changes + " 条结论变化"
        : changes + (changes === 1 ? " outcome changed across " : " outcomes changed across ") + cases.length + (cases.length === 1 ? " acceptance record" : " acceptance records")}</caption>
      <thead><tr><th>{zh ? "验收依据" : "Test case"}</th><th>{zh ? "原判定" : "Baseline"}</th>
        <th>{zh ? "试算 · 未写入" : "Preview only"}</th></tr></thead>
      <tbody>{cases.map((c, index) => {
        const path = "/workspace/check?" + new URLSearchParams({
          workspace: entry.workspace, capability: entry.capability, subject_id: c.subject, requested_at: c.requested_at,
          snapshot_id: item.base_snapshot, evaluation_version: version,
        });
        return <tr key={index} className={c.before !== c.after || c.before_reason !== c.after_reason ? "decision-changed" : ""}>
          <th scope="row"><small>{c.question}</small><div><Link state={{ reviewSearch: search }} to={path}>{c.subject} ↗</Link></div></th>
          <td>{outcome(c.before, zh)}<div><small title={c.before_reason}>{reasonLabel(c.before_reason, zh)}</small></div></td>
          <td>{outcome(c.after, zh)}<div><small title={c.after_reason}>{reasonLabel(c.after_reason, zh)}</small></div>
            {c.missing_evidence.length > 0 && <small>{zh ? "缺失" : "Missing"} · {c.missing_evidence.map((key) => fieldName(key, zh)).join(", ")}</small>}</td>
        </tr>;
      })}</tbody>
    </table>}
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
  const current = data.history.find((revision) => revision.revision === data.active);
  const previous = data.history.filter((revision) => revision !== current);
  const [id, setId] = useState(previous[0]?.revision);
  const target = previous.find((revision) => revision.revision === id);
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
    {!data.activations.length && <small>{zh ? "尚未记录版本切换。旧版本没有操作时间记录。" : "No recorded transitions. Older revisions have no recorded activation time."}</small>}
    {data.activations.map((event, index) => <div className="decision-source" key={index}>
      <strong>{pick(actions[event.kind], zh, event.kind)}</strong>
      <code>{event.previous && short(event.previous) + " → "}{short(event.revision)}</code>
      <small>{utc(event.created_at)}</small>
    </div>)}
  </section>;
}

export default function WorkspaceReviews({ entry, view, zh }) {
  const { search, state } = useLocation();
  const id = new URLSearchParams(search).get("review");
  const { data, pending, retry, error } = useWorkspaceRead("/runtime/reviews?workspace=" + encodeURIComponent(entry.workspace));
  if (pending) return <Spin />;
  if (error) return <Alert type="error" title={zh ? "无法读取审核记录。" : "Review records unavailable."}
    action={<Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>} />;
  const item = data.reviews.find((r) => r.review_id === id);
  const count = data.reviews.filter((r) => r.status === "pending").length;
  return <>
    <div className="decision-heading">
      <h1>{entry.workspace} · {view === "versions" ? (zh ? "版本记录" : "Revisions") : (zh ? "规则审核" : "Rule reviews")}</h1>
      <Space>
        {id && <Link state={state} to={"?workspace=" + entry.workspace + "&view=reviews"}>{zh ? "全部提案" : "All proposals"}</Link>}
        <Button onClick={retry}>{zh ? "刷新" : "Refresh"}</Button>
      </Space>
    </div>
    {data.approved_revision && <p className="workspace-note">
      {zh ? "对外查询使用已审核版本" : "Shared checks use approved revision"} <code>{short(data.approved_revision)}</code>
      {data.active !== data.approved_revision && (zh ? "。本地版本尚未同步到共享查询。" : ". Local changes have not been shared.")}
    </p>}
    {view === "versions" ? <Versions data={data} zh={zh} /> : id ? (!item
      ? <Alert title={zh ? "未找到该提案。" : "Proposal not found."} type="warning" />
      : <>
        <div className="decision-heading">
          <strong>{pick(statusNames[item.status], zh)}</strong>
          <small>{short(item.base)} → {short(item.candidate)} · {utc(item.created_at)}</small>
        </div>
        <RuleDiff before={item.before} after={item.after} left={zh ? "提交时的规则" : "Rules at submission"}
          right={zh ? "提案" : "Proposal"} zh={zh} />
        <Acceptance item={item} entry={entry} version={data.evaluation_version} zh={zh} />
        {item.reviewed_at && <p><strong>{zh ? "本机审核" : "Local review"}</strong> · {utc(item.reviewed_at)} · {item.reason}</p>}
        {item.applied_at && <p>{zh ? "已应用" : "Applied"} · {utc(item.applied_at)}</p>}
        <ReviewAction item={item} data={data} reload={retry} zh={zh} />
      </>) : <>
        <p>{zh ? count + " 条待审核" : count + " pending"}</p>
        {!data.reviews.length && <p>{zh ? "尚无提案。使用 CLI 提交包含 decision-rules.json 的目录。" : "No proposals. Use the CLI with a directory containing decision-rules.json."}</p>}
        {data.reviews.map((proposal) => <div className="shared-workspace-row" key={proposal.review_id}>
          <div><Link state={state} to={proposal.web_path}><strong>{short(proposal.candidate)}</strong>
            {rules(proposal.after).map(r => r.id).join(", ")}</Link>
            <div><small>{utc(proposal.created_at)} · {proposal.tests.status === "validation_only"
              ? (zh ? "未提供断言" : "No assertions") : outcome(proposal.tests.status, zh)}</small></div>
          </div>
          <Text>{pick(statusNames[proposal.status], zh)}</Text>
        </div>)}
        <details><summary>{zh ? "从 CLI 提交规则" : "Propose rules from the CLI"}</summary>
          <pre>p2o package propose ./candidate --workspace {entry.workspace} --json</pre>
          <p>{zh ? "只读取该目录中的 decision-rules.json，沿用生效版本的数据和验收题。" : "Only decision-rules.json is read. The installed inputs and acceptance tests stay fixed."}</p>
        </details>
      </>}
  </>;
}
