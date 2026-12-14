import { useEffect, useState } from "react";
import { Alert, Button, InputNumber, Select } from "antd";
import { api } from "../providers/dataProvider";
import "./retailReturnsPolicy.css";

export function useRuleCoverage(snapshot) {
  const [result, setResult] = useState(null);
  const snapshot_id = snapshot?.snapshot_id;
  const evaluation_version = snapshot?.evaluation_version;

  useEffect(() => {
    if (!snapshot_id || !evaluation_version) return;
    const controller = new AbortController();
    api.get("/retail-returns/rule-coverage", {
      params: { snapshot_id, evaluation_version }, signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) setResult({ snapshot_id, evaluation_version, coverage: data });
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ snapshot_id, evaluation_version, failed: true });
    });
    return () => controller.abort();
  }, [snapshot_id, evaluation_version]);
  return result && result.snapshot_id === snapshot_id && result.evaluation_version === evaluation_version ? result : {};
}

export function RuleCoverage({ zh, review }) {
  const { coverage, failed } = review;
  return (
    <div className="rr-policy-section">
      {failed ? (
        <Alert type="error" title={zh ? "无法加载规则与验收题" : "Rules and acceptance cases could not be loaded"} />
      ) : coverage && !coverage.rules.length ? (
        <p>{zh ? "此快照未配置验收题。仍可按订单明细查询。" : "No acceptance cases are configured. You can still check individual order lines."}</p>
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

function impactPriority({ before, after }) {
  if (before.status !== after.status) return 2;
  return Number(before.deadline_at !== after.deadline_at);
}

export function DraftPolicyImpact({ comparison, zh, StatusTag, DateValue }) {
  const policies = [...new Map(comparison.cases.map(({ policy }) => [policy.policy_id, policy])).values()];
  const [policyId, setPolicyId] = useState(policies.at(-1).policy_id);
  const [draftDays, setDraftDays] = useState(policies.at(-1).return_window_days);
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

  const currentPolicy = policies.find((policy) => policy.policy_id === policyId);
  const cases = preview ? [...preview.cases].sort((a, b) => impactPriority(b) - impactPriority(a)) : [];
  const changed = cases.filter(({ before, after }) => before.status !== after.status).length;

  return (
    <section id="rr-draft-policy" className="rr-policy-section rr-draft-policy" aria-labelledby="rr-draft-title">
      <header className="rr-draft-header">
        <h2 id="rr-draft-title" tabIndex={-1}>{zh ? "模拟政策变更" : "Simulate a policy change"}</h2>
        <p>{zh ? "使用同一数据快照试算。生效政策保持原样。" : "Both results use the same data snapshot. The active policy stays in effect."}</p>
      </header>
      <form className="rr-policy-form" onSubmit={runPreview}>
        <div className="rr-policy-control rr-policy-control--active">
          <label>
            <span>{zh ? "生效政策" : "Active policy"}</span>
            <Select aria-label={zh ? "政策版本" : "Policy version"} value={policyId} onChange={selectPolicy} disabled={loading}
              options={policies.map((policy) => ({ value: policy.policy_id, label: policy.policy_id }))} />
          </label>
          <strong>{currentPolicy.return_window_days}{zh ? " 天" : " days"}</strong>
        </div>
        <div className="rr-policy-control rr-policy-control--draft">
          <label>
            <span>{zh ? "草稿退货天数" : "Draft return window (days)"}</span>
            <InputNumber aria-label={zh ? "草稿退货天数" : "Draft return window (days)"}
              min={0} precision={0} required value={draftDays} disabled={loading}
              onChange={(value) => { setDraftDays(value); setPreview(null); setError(null); }} />
          </label>
          <Button type="primary" htmlType="submit" loading={loading} disabled={!Number.isInteger(draftDays) || draftDays < 0}>
            {zh ? "预览草稿" : "Preview draft"}
          </Button>
        </div>
      </form>
      {error !== null && <Alert type="error" title={error === 409 || error === 410
        ? (zh ? "基准快照或判定逻辑已不可用，请刷新页面。" : "The baseline snapshot or evaluation is unavailable. Reload the page.")
        : (zh ? "无法预览此草稿" : "The draft could not be previewed")} />}
      {preview && (
        <>
          <p className="rr-impact-summary" role="status">
            <strong>{preview.policy_id} · {preview.current_return_window_days} → {preview.draft_return_window_days}{zh ? " 天" : " days"}</strong>
            <span>{zh ? `${changed} 条资格结论变化` : `${changed} eligibility ${changed === 1 ? "outcome" : "outcomes"} changed`}</span>
          </p>
          <table className="rr-impact-table" aria-label={zh ? "草稿验收结果" : "Draft acceptance results"}>
            <thead>
              <tr>
                <th scope="col">{zh ? "验收题" : "Acceptance case"}</th>
                <th scope="col" className="rr-impact-active">{zh ? "生效政策" : "Active policy"}</th>
                <th scope="col" className="rr-impact-draft">{zh ? "草稿 · 仅试算" : "Draft · preview only"}</th>
              </tr>
            </thead>
            <tbody>
              {cases.map((impact) => {
                const { question_id, order_line_id, before, after } = impact;
                const priority = impactPriority(impact);
                return (
                  <tr key={`${question_id}-${order_line_id}`} className={priority === 2 ? "rr-impact-row--changed" : undefined}>
                    <th scope="row">
                      <code>{order_line_id}</code>
                      <span>{question_id}</span>
                      {priority > 0 && <span className="rr-impact-delta">
                        {priority === 2
                          ? (zh ? "资格变化" : "Eligibility changed")
                          : (zh ? "期限变化" : "Deadline changed")}
                      </span>}
                    </th>
                    <td className="rr-impact-active"><ImpactDecision decision={before} zh={zh} StatusTag={StatusTag} DateValue={DateValue} /></td>
                    <td className="rr-impact-draft"><ImpactDecision decision={after} zh={zh} StatusTag={StatusTag} DateValue={DateValue} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {preview.unavailable.length > 0 && <Alert type="warning"
            title={zh ? "部分验收题缺少快照中的输入" : "Some cases lack inputs in this snapshot"}
            description={preview.unavailable.map((item) => `${item.question_id} / ${item.order_line_id}`).join(", ")} />}
        </>
      )}
    </section>
  );
}
