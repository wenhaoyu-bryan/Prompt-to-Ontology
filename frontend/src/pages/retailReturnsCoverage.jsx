import { useEffect, useState } from "react";
import { Alert, Tag } from "antd";
import { Link } from "react-router-dom";
import { api } from "../providers/dataProvider";

const COVERAGE_URL = "/retail-returns/requirement-coverage";

export function coverageBlock(response) {
  const detail = response?.data?.detail;
  return response?.status === 424 && detail?.code === "requirement_not_covered" ? detail : null;
}

export function CoverageBlockAlert({ detail, zh, showIssues = false }) {
  return (
    <Alert
      type="warning"
      showIcon
      title={zh ? "退货判定受配置阻塞" : "Return decision blocked by configuration"}
      description={showIssues ? (
        <ul className="rr-coverage-issues">
          {detail.issues.map((issue) => <li key={issue.id}>{zh ? issue.message_zh : issue.message_en}</li>)}
        </ul>
      ) : (zh ? "请查看需求覆盖校验中的未绑定项。" : "See requirement coverage for missing bindings.")}
    />
  );
}

function CoverageTag({ state, zh }) {
  const labels = {
    covered: zh ? "已绑定" : "Bound",
    missing: zh ? "缺少配置" : "Missing configuration",
    passed: zh ? "已通过" : "Passed",
    failed: zh ? "未通过" : "Failed",
    blocked: zh ? "未运行" : "Not run",
  };
  const color = state === "covered" || state === "passed" ? "success" : state === "blocked" ? "default" : "warning";
  return <Tag className={`rr-status rr-status--${color}`}>{labels[state]}</Tag>;
}

function Acceptance({ acceptance, zh }) {
  const { question_id: questionId, order_line_id: lineId, status, actual_status: actual, reason_code: reason, web_path: path } = acceptance;
  const expectedMissingDelivery = actual === "unknown" && reason === "missing_delivery";

  return (
    <li className="rr-coverage-row">
      <div>
        <strong>{zh ? "验收题" : "Acceptance case"} <code>{questionId}</code> · <code>{lineId}</code></strong>
        {status === "passed" && expectedMissingDelivery && (
          <p>{zh ? "缺少签收记录" : "Delivery record missing"} · <code>unknown</code></p>
        )}
        {status === "blocked" && <p>{zh ? "修复缺失的绑定后才能运行验收题。" : "Restore the missing bindings to run this case."}</p>}
        {status === "missing" && <p>{zh ? "当前配置没有这道验收题。" : "This acceptance case is missing from the current configuration."}</p>}
        {status === "failed" && (
          <p>{zh ? "预期" : "Expected"} <code>{acceptance.expected_status}</code> · {zh ? "实际" : "Actual"} <code>{actual ?? "—"}</code></p>
        )}
        {path && <Link className="rr-decision-link" to={path}>{zh ? `查询 ${lineId}` : `Check ${lineId}`}</Link>}
      </div>
      <CoverageTag state={status} zh={zh} />
    </li>
  );
}

export default function RetailReturnsCoverage({ snapshotId, evaluationVersion, zh }) {
  const [report, setReport] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.get(COVERAGE_URL, {
      params: { snapshot_id: snapshotId, evaluation_version: evaluationVersion },
      signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) setReport(data);
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true);
    });
    return () => controller.abort();
  }, [snapshotId, evaluationVersion]);

  return (
    <section className="rr-policy rr-policy-section" aria-labelledby="rr-requirement-coverage">
      <h2 id="rr-requirement-coverage">{zh ? "需求覆盖校验" : "Requirement coverage"}</h2>
      {failed ? (
        <Alert type="error" title={zh ? "无法加载需求覆盖校验" : "Requirement coverage could not be loaded"} />
      ) : report ? (
        <>
          <div className="rr-coverage-summary">
            <strong>{zh ? report.title_zh : report.title_en} <code>{report.requirement_id}</code></strong>
            <Tag className={`rr-status rr-status--${report.status === "covered" ? "success" : "warning"}`}>
              {report.status === "covered" ? (zh ? "已覆盖" : "Covered") : (zh ? "未覆盖" : "Not covered")}
            </Tag>
          </div>
          <ul className="rr-coverage-checks">
            {report.checks.map((check) => (
              <li key={check.id} className="rr-coverage-row">
                <div>
                  <strong>{zh ? check.message_zh : check.message_en}</strong>
                  {check.sources.length > 0 && (
                    <p className="rr-coverage-sources">
                      {check.status === "missing" && <span>{zh ? "应绑定" : "Expected source"}</span>}
                      {check.sources.map((source) => <code key={source}>{source}</code>)}
                    </p>
                  )}
                </div>
                <CoverageTag state={check.status} zh={zh} />
              </li>
            ))}
            <Acceptance acceptance={report.acceptance} zh={zh} />
          </ul>
        </>
      ) : <p role="status">{zh ? "正在校验需求覆盖" : "Checking requirement coverage"}</p>}
    </section>
  );
}
