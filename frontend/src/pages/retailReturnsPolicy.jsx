import { useEffect, useState } from "react";
import { Alert, Button, InputNumber, Select } from "antd";
import { api } from "../providers/dataProvider";
import "./retailReturnsPolicy.css";

function RuleCoverage({ snapshotId, evaluationVersion, zh }) {
  const [coverage, setCoverage] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.get("/retail-returns/rule-coverage", {
      signal: controller.signal,
      params: { snapshot_id: snapshotId, evaluation_version: evaluationVersion },
    }).then(({ data }) => {
      if (!controller.signal.aborted) setCoverage(data);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [snapshotId, evaluationVersion]);

  return (
    <div className="rr-policy-section">
      <h2 id="rr-rule-coverage">{zh ? "规则与验收题" : "Rules and acceptance cases"}</h2>
      {failed ? (
        <Alert type="error" title={zh ? "无法加载规则与验收题" : "Rules and acceptance cases could not be loaded"} />
      ) : coverage ? (
        <>
          <p>{zh ? "需求版本" : "Requirements version"} <code>{coverage.requirements_version}</code></p>
          {coverage.rules.map((rule) => (
            <details key={rule.id} className="rr-rule">
              <summary>
                <strong>{zh ? rule.title_zh : rule.title_en}</strong>
                <code>{rule.id}</code>
                <span>{rule.questions.map(({ id }) => id).join(" · ")}</span>
              </summary>
              <p>{zh ? rule.rationale_zh : rule.rationale_en}</p>
              <ul>
                {rule.sources.map(({ file, fields }) => <li key={file}><code>{file}</code> · {fields.join(", ")}</li>)}
              </ul>
              <dl>
                {rule.questions.map((question) => (
                  <div key={question.id}>
                    <dt><code>{question.id}</code> · {question.order_line_ids.join(", ")}</dt>
                    <dd>{zh ? question.question_zh : question.question_en}</dd>
                  </div>
                ))}
              </dl>
            </details>
          ))}
        </>
      ) : <p role="status">{zh ? "正在加载验收题" : "Loading acceptance cases"}</p>}
    </div>
  );
}

function ImpactDecision({ decision, zh, StatusTag, DateValue }) {
  return (
    <div className="rr-impact-cell">
      <StatusTag decision={decision} zh={zh} />
      <span>{decision.policy_id} · {decision.return_window_days}{zh ? " 天" : " days"}</span>
      {decision.deadline_at && <DateValue value={decision.deadline_at} zh={zh} detailed />}
      {decision.missing_evidence.includes("delivery_event") && (
        <span>{zh ? "缺少签收记录" : "Missing delivery record"}</span>
      )}
    </div>
  );
}

function DraftImpact({ comparison, zh, StatusTag, DateValue }) {
  const defaultPolicy = comparison.cases.at(-1).policy;
  const policies = comparison.policies ?? [...new Map(comparison.cases.map(({ policy }) => [policy.policy_id, policy])).values()];
  const [policyId, setPolicyId] = useState(defaultPolicy.policy_id);
  const [draftDays, setDraftDays] = useState(defaultPolicy.return_window_days);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(false);

  function selectPolicy(id) {
    setPolicyId(id);
    setDraftDays(policies.find((policy) => policy.policy_id === id).return_window_days);
    setPreview(null);
    setError(null);
  }

  async function runPreview(event) {
    event.preventDefault();
    if (!Number.isInteger(draftDays) || draftDays < 0 || loading) return;
    setPreview(null);
    setError(null);
    setLoading(true);
    try {
      const { data } = await api.get("/retail-returns/policy-impact", {
        params: {
          policy_id: policyId,
          return_window_days: draftDays,
          snapshot_id: comparison.snapshot_id,
          evaluation_version: comparison.evaluation_version,
        },
      });
      setPreview(data);
    } catch (requestError) {
      setError(requestError.response?.status ?? 0);
    } finally {
      setLoading(false);
    }
  }

  const changed = preview?.cases.filter(({ before, after }) => before.status !== after.status).length;
  return (
    <div className="rr-policy-section">
      <h2>{zh ? "草稿政策影响预览" : "Draft policy impact"}</h2>
      <p>{zh ? "在同一数据快照上试算验收题。草稿结果只用于此预览。" : "Run the acceptance cases on one snapshot. Draft results are for this preview only."}</p>
      <form className="rr-policy-form" onSubmit={runPreview}>
        <label>
          <span>{zh ? "政策版本" : "Policy version"}</span>
          <Select aria-label={zh ? "政策版本" : "Policy version"} value={policyId} onChange={selectPolicy} disabled={loading}
            options={policies.map((policy) => ({ value: policy.policy_id, label: policy.policy_id }))} />
        </label>
        <label>
          <span>{zh ? "草稿退货天数" : "Draft return window (days)"}</span>
          <InputNumber aria-label={zh ? "草稿退货天数" : "Draft return window (days)"}
            min={0} precision={0} required value={draftDays} disabled={loading}
            onChange={(value) => { setDraftDays(value); setPreview(null); setError(null); }} />
        </label>
        <Button htmlType="submit" loading={loading} disabled={!Number.isInteger(draftDays) || draftDays < 0}>
          {zh ? "预览草稿" : "Preview draft"}
        </Button>
      </form>
      {error !== null && <Alert type="error" title={error === 409 || error === 410
        ? (zh ? "基准快照或判定逻辑已不可用，请刷新页面。" : "The baseline snapshot or evaluation is unavailable. Reload the page.")
        : (zh ? "无法预览此草稿" : "The draft could not be previewed")} />}
      {preview && (
        <>
          <p className="rr-impact-summary" role="status">
            {preview.policy_id} · {preview.current_return_window_days} → {preview.draft_return_window_days}{zh ? " 天" : " days"}
            {zh ? ` · ${changed} 条资格结论变化` : ` · ${changed} eligibility outcomes changed`}
          </p>
          <table className="rr-impact-table" aria-label={zh ? "草稿验收结果" : "Draft acceptance results"}>
            <thead><tr><th scope="col">{zh ? "验收题" : "Acceptance case"}</th><th scope="col">{zh ? "当前" : "Current"}</th><th scope="col">{zh ? "草稿" : "Draft"}</th></tr></thead>
            <tbody>
              {preview.cases.map(({ question_id, order_line_id, before, after }) => (
                <tr key={`${question_id}-${order_line_id}`}>
                  <th scope="row"><code>{order_line_id}</code><span>{question_id}</span></th>
                  <td><ImpactDecision decision={before} zh={zh} StatusTag={StatusTag} DateValue={DateValue} /></td>
                  <td><ImpactDecision decision={after} zh={zh} StatusTag={StatusTag} DateValue={DateValue} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          {preview.unavailable.length > 0 && <Alert type="warning"
            title={zh ? "部分验收题缺少快照中的输入" : "Some cases lack inputs in this snapshot"}
            description={preview.unavailable.map((item) => `${item.question_id} / ${item.order_line_id}`).join(", ")} />}
        </>
      )}
    </div>
  );
}

export default function RetailReturnsPolicy({ comparison, zh, StatusTag, DateValue }) {
  return (
    <section className="rr-policy" aria-labelledby="rr-rule-coverage">
      <RuleCoverage snapshotId={comparison.snapshot_id} evaluationVersion={comparison.evaluation_version} zh={zh} />
      <DraftImpact comparison={comparison} zh={zh} StatusTag={StatusTag} DateValue={DateValue} />
    </section>
  );
}
