import { useState } from "react";
import { Button, Space, Typography } from "antd";
import { Link } from "react-router-dom";
import { CheckOutlined, CloseOutlined, QuestionCircleOutlined, MinusOutlined, LinkOutlined, CodeOutlined } from "@ant-design/icons";
import { checks, condition, explain, fieldName, outcome, reproduce } from "./decisionSummary";

const { Text } = Typography;

export function Verdict({ value, zh }) {
  const Icon = {
    eligible: CheckOutlined, ready: CheckOutlined, passed: CheckOutlined, success: CheckOutlined,
    blocked: CloseOutlined, ineligible: CloseOutlined, failed: CloseOutlined, failure: CloseOutlined,
    skipped: MinusOutlined,
  }[value] || QuestionCircleOutlined;
  return <span className="decision-verdict">{outcome(value, zh)}<Icon aria-hidden="true" /></span>;
}

export function CopyAction({ text, children, icon, zh }) {
  const [state, setState] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      setTimeout(() => setState(""), 2400);
    } catch {
      setState("manual");
    }
  }
  return <div className="decision-copy">
    <Button type="text" size="small" onClick={copy} icon={state === "copied" ? <CheckOutlined /> : icon}>
      <span aria-live="polite">{state === "copied" ? (zh ? "已复制" : "Copied") : children}</span>
    </Button>
    {state === "manual" && <textarea readOnly onFocus={(event) => event.target.select()}
      aria-label={zh ? "手动复制" : "Copy manually"} value={text} />}
  </div>;
}

function RuleTrace({ rules, zh }) {
  if (!rules?.length) return null;
  return <section>
    <h2>{zh ? "附加规则" : "Additional rules"}</h2>
    {rules.map((rule) => <div className="decision-rule" key={rule.id}>
      <div><strong>{rule.id}</strong><Verdict value={rule.outcome} zh={zh} /></div>
      <div><small>{zh ? "适用条件" : "When"}</small>{condition(rule.when, zh)}</div>
      <div><small>{zh ? "要求" : "Required"}</small>{condition(rule.require, zh)}</div>
      <div><small>{zh ? "实际值" : "Observed"}</small>
        {Object.entries(rule.facts).map(([key, value]) =>
          <div key={key}>{fieldName(key, zh)} · {value == null ? (zh ? "缺失" : "Missing") : String(value)}</div>)}
      </div>
    </div>)}
  </section>;
}

function utc(value) {
  return value ? value.replace("T", " ").replace("Z", " UTC") : "—";
}

function ReturnSources({ row, zh }) {
  const { evidence, policy } = row;
  const list = [
    [zh ? "下单" : "Order", utc(row.ordered_at), evidence.order],
    [zh ? "订单行" : "Order line", [row.product_name, row.sku].filter(Boolean).join(" · "), evidence.order_line],
    [zh ? "签收" : "Delivery", row.delivered_at ? utc(row.delivered_at) : (zh ? "缺少签收时间" : "No delivery time"), evidence.delivery],
    [zh ? "基础政策截止" : "Base deadline", utc(row.deadline_at) + " · " + policy.return_window_days + (zh ? " 天" : " days"), evidence.policy || { record_id: policy.policy_id }],
    [zh ? "申请" : "Request", utc(row.requested_at), null],
  ];
  return <section>
    <h2>{zh ? "判定依据" : "Decision evidence"}</h2>
    <div className="decision-list">
      {list.map(([label, value, record]) => <div className="decision-source" key={label}>
        <small>{label}</small><span>{value || "—"}</span>
        {record && <span><code>{record.record_id}</code> <small>{record.file}</small></span>}
      </div>)}
    </div>
  </section>;
}

function ReleaseSources({ row, zh }) {
  const { evidence, policy } = row;
  const links = [
    [evidence.commit_url, zh ? "查看提交" : "Commit"],
    [evidence.run_url, zh ? "查看运行" : "CI run"],
    [evidence.release_url, zh ? "已发布版本" : "Published release"],
  ];
  return <section>
    <div className="decision-heading">
      <h2>{zh ? "发布依据" : "Release evidence"}</h2>
      <Space wrap>{links.filter(([url]) => url?.startsWith("https://github.com/")).map(([url, label]) =>
        <a key={url} href={url} target="_blank" rel="noreferrer">{label} ↗</a>)}</Space>
    </div>
    <div className="decision-list">
      <div className="decision-source"><small>{zh ? "提交" : "Commit"}</small><code>{row.commit}</code><span>{row.version || "—"}</span></div>
      <div className="decision-source"><small>{zh ? "目标分支" : "Branch"}</small><code>{evidence.main_sha || "—"}</code><span>{policy.branch}</span></div>
      <div className="decision-source"><small>{zh ? "采集时间" : "Captured at"}</small><span>{utc(evidence.captured_at)}</span><span>{policy.workflow}</span></div>
      {checks(row).map(({ name, result }) => <div className="decision-source" key={name}>
        <small>CI</small><span>{name}</span><Verdict value={result || "unknown"} zh={zh} />
      </div>)}
    </div>
    <details open={["version_mismatch", "missing_version_file"].includes(row.reason_code)}>
      <summary>{zh ? "版本文件" : "Version files"}</summary>
      {Object.entries(evidence.versions || {}).map(([file, version]) => <p key={file}><code>{file}</code> · {version || "—"}</p>)}
    </details>
  </section>;
}

function Missing({ row, workspace, zh }) {
  if (!row.missing_evidence.length) return null;
  const subject = row.order_line_id || row.commit;
  const delivery = row.missing_evidence.includes("delivery_event");
  const request = delivery
    ? (zh ? "请补充订单行 " + subject + " 的签收事件、签收时间和来源记录 ID。"
      : "Supply the delivery event, timestamp and source record ID for " + subject + ".")
    : (zh ? "请核对并补充缺失的证据。" : "Verify and supply the missing evidence.");
  return <div className="decision-gap">
    <strong>{zh ? "证据待补充" : "Missing evidence"}</strong> · <code>{row.missing_evidence.join(", ")}</code>
    <div>{request}</div>
    <CopyAction zh={zh} text={[request, workspace, subject, row.requested_at, row.missing_evidence.join(", "), row.snapshot_id].join("\n")}>
      {zh ? "复制补证要求" : "Copy evidence request"}
    </CopyAction>
  </div>;
}

export default function DecisionEvidence({ data, pinned, zh, children }) {
  const row = data.decisions[0];
  const release = data.subject_type === "GitCommit";
  const source = pinned ? (zh ? "固定快照" : "Pinned snapshot") : (zh ? "查询时的已审核版本" : "Approved at query time");
  const command = reproduce(data);
  return <article className="decision-result">
    <header>
      <div className="decision-heading">
        <span className="decision-identity">{data.workspace} <span>/</span> {source} <code>{row.snapshot_id.slice(0, 10)}</code></span>
        <Space wrap size={8}>
          <Link to={data.web_path.replace("/workspace/check?", "/graph?") + "&view=trace"}>{zh ? "查看判定依据" : "Trace decision"}</Link>
          {!pinned && <Link to={data.web_path}>{zh ? "打开固定快照" : "Open pinned result"}</Link>}
          <CopyAction zh={zh} icon={<LinkOutlined />} text={window.location.origin + data.web_path}>{zh ? "复制证据链接" : "Copy evidence link"}</CopyAction>
          <CopyAction zh={zh} icon={<CodeOutlined />} text={command}>{zh ? "复制 CLI 命令" : "Copy CLI command"}</CopyAction>
        </Space>
      </div>
      <h1>{release ? row.repository : row.order_line_id} · <Verdict value={row.status} zh={zh} /></h1>
      <p className="decision-reason">{explain(row, zh)}</p>
      {row.failed_requirements?.length > 0 && <small>{zh ? "未通过" : "Failed requirements"} · {row.failed_requirements.join(", ")}</small>}
      <Missing row={row} workspace={data.workspace} zh={zh} />
    </header>
    {children}
    <RuleTrace rules={row.rule_evaluation?.results} zh={zh} />
    {release ? <ReleaseSources row={row} zh={zh} /> : <ReturnSources row={row} zh={zh} />}
    <details>
      <summary>{zh ? "版本与复现命令" : "Versions and CLI reproduction"}</summary>
      {[
        [zh ? "快照" : "Snapshot", row.snapshot_id], [zh ? "判定版本" : "Evaluator", row.evaluation_version],
        [zh ? "映射" : "Mapping", row.mapping_version], [zh ? "政策" : "Policy", row.policy.policy_id],
        [zh ? "原因代码" : "Reason code", row.reason_code], [zh ? "查询时间" : "Requested at", row.requested_at],
      ].map(([key, value]) => <div className="decision-key" key={key}><small>{key}</small><Text copyable>{value}</Text></div>)}
      <pre>{command}</pre>
    </details>
    <details>
      <summary>{zh ? "完整判定与证据 JSON" : "Decision and evidence JSON"}</summary>
      <pre>{JSON.stringify(data, null, 2)}</pre>
    </details>
  </article>;
}

export function ResultComparison({ pinned, active, zh }) {
  const rows = [pinned.decisions[0], active.decisions[0]];
  const release = pinned.subject_type === "GitCommit";
  const rules = Array.from(new Set(rows.flatMap((row) => row.rule_evaluation?.results.map((rule) => rule.id) || [])));
  const fields = [
    [zh ? "结论" : "Outcome", (row) => outcome(row.status, zh)],
    [zh ? "原因" : "Reason", (row) => explain(row, zh)],
    [zh ? "政策" : "Policy", (row) => row.policy.policy_id],
    ...(release ? [
      [zh ? "版本" : "Version", (row) => row.version],
      [zh ? "运行" : "CI run", (row) => row.evidence.run?.id],
    ] : [
      [zh ? "基础期限" : "Base window", (row) => row.policy.return_window_days + (zh ? " 天" : " days")],
      [zh ? "基础截止" : "Deadline", (row) => utc(row.deadline_at)],
      [zh ? "签收记录" : "Delivery", (row) => row.evidence.delivery?.record_id],
    ]),
    ...rules.map((id) => [id, (row) => {
      const rule = row.rule_evaluation?.results.find((item) => item.id === id);
      return rule && [condition(rule.when, zh), condition(rule.require, zh), outcome(rule.outcome, zh)].join(" · ");
    }]),
    [zh ? "快照" : "Snapshot", (row) => row.snapshot_id],
    [zh ? "判定版本" : "Evaluator", (row) => row.evaluation_version],
  ];
  return <table className="decision-diff">
    <caption>{zh ? "相同对象和查询时间" : "Same subject and request time"} · {utc(rows[0].requested_at)}{" "}
      {pinned.web_path && rows[0].snapshot_id !== rows[1].snapshot_id &&
        <Link to={pinned.web_path.replace("/workspace/check?", "/graph?") + "&view=trace&compare=" + rows[1].snapshot_id}>{zh ? "对比判定依据" : "Compare decision traces"}</Link>}
    </caption>
    <thead><tr><th>{zh ? "对比项" : "Field"}</th><th>{zh ? "固定快照" : "Pinned snapshot"}</th>
      <th><Link to={active.web_path}>{zh ? "已审核快照" : "Approved at comparison"} ↗</Link></th></tr></thead>
    <tbody>{fields.map(([label, read], index) => {
      const values = rows.map(read);
      return <tr key={index} className={values[0] !== values[1] ? "decision-changed" : ""}>
        <th scope="row">{label}</th>{values.map((value, key) => <td key={key}>{value ?? "—"}</td>)}
      </tr>;
    })}</tbody>
  </table>;
}
