import { useEffect, useState } from "react";
import { Alert, Button, Drawer, Input, Skeleton, Tag } from "antd";
import {
  ArrowLeftOutlined,
  ArrowRightOutlined,
  ApartmentOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  QuestionCircleOutlined,
} from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../providers/dataProvider";
import { RETAIL_ONTOLOGY, workspacePath } from "../providers/workspaceContext";
import { DraftPolicyImpact, RuleCoverage, useRuleCoverage } from "./retailReturnsPolicy";
import "./retailReturns.css";

const COMPARISON_URL = "/retail-returns/comparison";
const ELIGIBILITY_URL = "/retail-returns/eligibility";

function dateFormatter(zh, detailed = false) {
  return new Intl.DateTimeFormat(zh ? "zh-CN" : "en-US", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
    ...(detailed && { year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }),
  });
}

export function DateValue({ value, zh, detailed = false }) {
  return value ? (
    <time dateTime={value} title={detailed ? value : undefined}>
      {dateFormatter(zh, detailed).format(new Date(value))}{detailed && " UTC"}
    </time>
  ) : "—";
}

function formatDays(days, zh) {
  const number = new Intl.NumberFormat(zh ? "zh-CN" : "en-US", { maximumFractionDigits: 2 }).format(days);
  return zh ? `${number} 天` : `${number} ${days === 1 ? "day" : "days"}`;
}

function outcome(decision, zh) {
  if (decision.status === "eligible") {
    return { label: zh ? "可退货" : "Eligible", icon: <CheckCircleOutlined />, color: "success" };
  }
  if (decision.reason_code === "outside_window") {
    return { label: zh ? "已超期" : "Expired", icon: <ClockCircleOutlined />, color: "warning" };
  }
  if (decision.status === "ineligible") {
    return { label: zh ? "不可退货" : "Ineligible", icon: <ClockCircleOutlined />, color: "warning" };
  }
  return { label: zh ? "无法判定" : "Undetermined", icon: <QuestionCircleOutlined />, color: "default" };
}

function explanation(decision, zh) {
  const window = formatDays(decision.policy.return_window_days, zh);
  const elapsed = Number.isFinite(decision.elapsed_days) ? formatDays(decision.elapsed_days, zh) : null;
  switch (decision.reason_code) {
    case "within_window":
      return zh ? `在 ${window}的退货窗口内提交了申请。` : `The request falls within the ${decision.policy.return_window_days}-day return window.`;
    case "outside_window":
      return elapsed
        ? zh
          ? `买家签收后 ${elapsed}才申请退货，超过了 ${decision.policy.policy_id} 规定的 ${window}。`
          : `The buyer requested a return ${elapsed} after delivery. ${decision.policy.policy_id} allowed ${window}.`
        : zh ? `提交申请时，${window}的退货窗口已经结束。` : `The ${decision.policy.return_window_days}-day return window had closed before the request.`;
    case "final_sale":
      return zh ? "这条订单明细在购买时已标记为售出不退。" : "This order line was marked final sale at purchase.";
    case "before_delivery":
      return zh ? "申请时间早于签收时间。" : "The request was received before delivery.";
    case "missing_delivery":
      return zh ? "缺少签收记录，无法计算退货截止时间。" : "There is no delivery record to calculate a return deadline.";
    default:
      return zh ? "现有来源记录不足以得出退货结论。" : "The available source records are insufficient to decide eligibility.";
  }
}

export function StatusTag({ decision, zh }) {
  const status = outcome(decision, zh);
  return <Tag icon={status.icon} className={`rr-status rr-status--${status.color}`}>{status.label}</Tag>;
}

function ComparedFact({ label, children }) {
  return <div className="rr-fact"><dt>{label}</dt><dd>{children}</dd></div>;
}

function ReturnWindow({ decision, maxDays, zh }) {
  const windowDays = decision.policy.return_window_days;
  const elapsed = decision.elapsed_days;
  const hasDelivery = decision.delivered_at && Number.isFinite(elapsed);
  let requestLabel = zh ? "缺少可用签收记录" : "Delivery record unavailable";
  if (hasDelivery) {
    const days = formatDays(Math.abs(elapsed), zh);
    requestLabel = elapsed < 0
      ? zh ? `签收前 ${days}申请` : `Requested ${days} before delivery`
      : zh ? `签收后 ${days}申请` : `Requested ${days} after delivery`;
  }
  const canPlot = hasDelivery && elapsed >= 0;

  return (
    <div className="rr-window">
      <div className="rr-window-head">
        <span>{zh ? "签收后的退货窗口" : "Return window after delivery"}</span>
        <strong>{formatDays(windowDays, zh)}</strong>
      </div>
      {canPlot && (
        <div
          aria-hidden="true"
          className={`rr-window-track${elapsed > windowDays ? " rr-window-track--expired" : ""}`}
          style={{
            "--rr-window-end": `${windowDays / maxDays * 100}%`,
            "--rr-request-day": `${elapsed / maxDays * 100}%`,
          }}
        >
          <span className="rr-window-open" />
          <span className="rr-window-limit" />
          <span className="rr-window-request" />
        </div>
      )}
      <div className="rr-window-caption">
        {canPlot && <span className="rr-request-key" aria-hidden="true" />}
        {requestLabel}
      </div>
    </div>
  );
}

function OrderCard({ decision, maxDays, onDetails, zh }) {
  return (
    <article className="rr-order" aria-label={decision.order_id}>
      <div className="rr-order-head">
        <div>
          <span className="rr-order-label">{zh ? "订单" : "Order"}</span>
          <h2>{decision.order_id}</h2>
        </div>
        <StatusTag decision={decision} zh={zh} />
      </div>
      <dl className="rr-order-facts">
        <ComparedFact label={zh ? "下单时间" : "Purchased"}>
          <DateValue value={decision.ordered_at} zh={zh} />
        </ComparedFact>
        <ComparedFact label={zh ? "政策版本" : "Policy version"}>
          <span className="rr-code">{decision.policy.policy_id}</span>
        </ComparedFact>
        <ComparedFact label={zh ? "退货截止" : "Return deadline"}>
          <DateValue value={decision.deadline_at} zh={zh} />
        </ComparedFact>
      </dl>
      <ReturnWindow decision={decision} maxDays={maxDays} zh={zh} />
      <div className="rr-order-footer">
        <Button
          type="text"
          icon={<ArrowRightOutlined />}
          iconPlacement="end"
          aria-label={zh ? `查看 ${decision.order_id} 判定依据` : `View decision evidence for ${decision.order_id}`}
          onClick={() => onDetails(decision)}
        >
          {zh ? "查看判定依据" : "View decision evidence"}
        </Button>
      </div>
    </article>
  );
}

function SourceRef({ source }) {
  if (!source) return null;
  return (
    <p className="rr-source-ref">
      <FileTextOutlined aria-hidden="true" />
      <code>{source.file}</code>
      <span aria-hidden="true">·</span>
      <code>{source.record_id}</code>
    </p>
  );
}

function EvidenceStep({ label, source, children }) {
  return (
    <li className="rr-evidence-step">
      <h3>{label}</h3>
      {children}
      <SourceRef source={source} />
    </li>
  );
}

function DecisionDrawer({ decision, onClose, zh, lookupLabel, showDetailsLink = false }) {
  return (
    <Drawer
      open={!!decision}
      onClose={onClose}
      size="min(100vw, 480px)"
      title={decision ? `${zh ? "订单" : "Order"} ${decision.order_id}` : ""}
    >
      {decision && (
        <div className="rr-evidence">
          <div className="rr-evidence-verdict">
            <div className="rr-evidence-summary">
              <strong>{decision.product_name}</strong>
              <StatusTag decision={decision} zh={zh} />
            </div>
            <p className="rr-evidence-reason">{explanation(decision, zh)}</p>
            {lookupLabel && <p className="rr-evidence-lookup">{lookupLabel}</p>}
            <div className="rr-evidence-actions">
              {showDetailsLink && decision.web_path && (
                <Link className="rr-decision-link" to={decision.web_path}>
                  {zh ? "打开此判定链接" : "Open this decision"} <ArrowRightOutlined aria-hidden="true" />
                </Link>
              )}
              <Link className="rr-decision-link" to={workspacePath("/graph", { ...decision, ontology: RETAIL_ONTOLOGY }, { view: "trace" })}>
                {zh ? "查看判定依据" : "Trace decision"}
              </Link>
              <Link className="rr-decision-link" to={workspacePath("/graph", { ...decision, ontology: RETAIL_ONTOLOGY }, { node: decision.order_line_id })}>
                <ApartmentOutlined aria-hidden="true" /> {zh ? "在图谱中查看" : "View in graph"}
              </Link>
            </div>
          </div>
          <ol className="rr-evidence-chain">
            <EvidenceStep label={zh ? "下单时适用的政策" : "Policy at purchase"} source={decision.evidence.policy}>
              <div>{decision.policy.policy_id} · {formatDays(decision.policy.return_window_days, zh)}</div>
              <p className="rr-evidence-meta">
                {zh ? "政策生效于 " : "Policy took effect "}<DateValue value={decision.policy.effective_from} zh={zh} detailed />
              </p>
              <p className="rr-evidence-meta">
                {zh ? "下单于 " : "Purchased "}<DateValue value={decision.ordered_at} zh={zh} detailed />
              </p>
              <SourceRef source={decision.evidence.order} />
            </EvidenceStep>
            <EvidenceStep label={zh ? "签收记录" : "Delivery record"} source={decision.evidence.delivery}>
              {decision.delivered_at ? <DateValue value={decision.delivered_at} zh={zh} detailed /> : (zh ? "缺少签收记录" : "Delivery record missing")}
            </EvidenceStep>
            <EvidenceStep label={zh ? "退货截止时间" : "Return deadline"}>
              <DateValue value={decision.deadline_at} zh={zh} detailed />
              <p className="rr-evidence-meta">
                {zh ? "申请时间 " : "Requested at "}<DateValue value={decision.requested_at} zh={zh} detailed />
              </p>
            </EvidenceStep>
          </ol>
          <div className="rr-evidence-line">
            <h3>{zh ? "订单明细" : "Order line"}</h3>
            <span>{decision.sku}</span>
            <span className="rr-evidence-meta">
              {decision.final_sale_at_purchase ? (zh ? "售出不退" : "Final sale") : (zh ? "购买时未标记为售出不退" : "No final-sale flag at purchase")}
            </span>
            <SourceRef source={decision.evidence.order_line} />
          </div>
          {decision.snapshot_id && (
            <details className="rr-evidence-provenance">
              <summary>{zh ? "判定版本" : "Decision versions"}</summary>
              <dl className="rr-evidence-versions">
                <ComparedFact label={zh ? "数据快照" : "Data snapshot"}>
                  <code className="rr-code">{decision.snapshot_id}</code>
                </ComparedFact>
                <ComparedFact label={zh ? "映射版本" : "Mapping version"}>
                  <code className="rr-code">{decision.mapping_version}</code>
                </ComparedFact>
                <ComparedFact label={zh ? "判定逻辑版本" : "Decision logic version"}>
                  <code className="rr-code">{decision.evaluation_version}</code>
                </ComparedFact>
              </dl>
            </details>
          )}
        </div>
      )}
    </Drawer>
  );
}

function CheckOrderForm({ orderLineId, requestedAt, onCheck, zh, usesCurrentData = false }) {
  function submit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    onCheck({
      order_line_id: fields.get("order_line_id").trim(),
      requested_at: fields.get("requested_at").trim(),
    });
  }

  return (
    <form className="rr-check" onSubmit={submit} aria-label={zh ? "查询单条订单明细" : "Check an order line"}>
      <label>
        <span>{zh ? "订单明细 ID" : "Order line ID"}</span>
        <Input name="order_line_id" defaultValue={orderLineId} placeholder="LINE-A" required spellCheck={false} />
      </label>
      <label>
        <span>{zh ? "申请时间（UTC）" : "Requested at (UTC)"}</span>
        <Input name="requested_at" defaultValue={requestedAt} placeholder="2026-12-06T12:00:00Z" required spellCheck={false} />
      </label>
      <Button htmlType="submit">
        {usesCurrentData
          ? (zh ? "按当前数据查询" : "Check current data")
          : (zh ? "查询退货资格" : "Check eligibility")}
      </Button>
    </form>
  );
}

function checkError(status, zh) {
  if (status === 404) return zh ? "未找到该订单明细" : "Order line not found";
  if (status === 409) return zh ? "此链接的判定逻辑版本已无法重放。" : "This decision logic version is no longer available for replay.";
  if (status === 410) return zh ? "此链接的数据快照已不可用。" : "This decision’s data snapshot is no longer available.";
  if (status === 422) {
    return zh
      ? "请填写订单明细 ID，并使用不早于下单时间的 UTC 申请时间，例如 2026-12-06T12:00:00Z。"
      : "Enter an order line ID and a UTC request time on or after purchase, for example 2026-12-06T12:00:00Z.";
  }
  return zh ? "无法加载退货判定" : "Return decision could not be loaded";
}

function SingleReturnDecision({ orderLineId, requestedAt, snapshotId, evaluationVersion, onCheck, zh }) {
  const [decision, setDecision] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [showEvidence, setShowEvidence] = useState(true);
  const replayRequested = snapshotId !== null || evaluationVersion !== null;
  const incompleteReplay = replayRequested && (!snapshotId || !evaluationVersion);
  const hasQuery = Boolean(orderLineId && requestedAt) && !incompleteReplay;
  const lookupLabel = replayRequested
    ? (zh ? "按固定的历史输入重算" : "Recalculated from historical inputs")
    : (zh ? "按当前数据查询的结果" : "Result from current data");

  useEffect(() => {
    if (!hasQuery) return;
    const controller = new AbortController();
    api.get(ELIGIBILITY_URL, {
      params: {
        order_line_id: orderLineId,
        requested_at: requestedAt,
        snapshot_id: snapshotId,
        evaluation_version: evaluationVersion,
      },
      signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) setDecision(data);
    }).catch((err) => {
      if (!controller.signal.aborted) setError(err.response?.status ?? 0);
    });
    return () => controller.abort();
  }, [attempt, hasQuery, orderLineId, requestedAt, snapshotId, evaluationVersion]);

  function retry() {
    setError(null);
    setAttempt((value) => value + 1);
  }

  return (
    <section className="rr-page" aria-labelledby="retail-returns-title">
      <header className="rr-header">
        <Link className="rr-back" to="/returns">
          <ArrowLeftOutlined aria-hidden="true" /> {zh ? "返回退货对比" : "Back to return comparison"}
        </Link>
        <h1 id="retail-returns-title">{zh ? "退货资格" : "Return eligibility"}</h1>
        <CheckOrderForm
          orderLineId={orderLineId ?? ""}
          requestedAt={requestedAt ?? ""}
          onCheck={onCheck}
          zh={zh}
          usesCurrentData={replayRequested}
        />
      </header>

      {!hasQuery || error !== null ? (
        <Alert
          type="error"
          showIcon
          title={incompleteReplay
            ? (zh ? "重放链接需要数据快照和判定逻辑版本。" : "A replay link needs both a data snapshot and a decision logic version.")
            : checkError(hasQuery ? error : 422, zh)}
          action={hasQuery && (error === 0 || error >= 500) ? <Button onClick={retry}>{zh ? "重试" : "Try again"}</Button> : undefined}
        />
      ) : decision ? (
        <div className="rr-single">
          <OrderCard
            decision={decision}
            maxDays={Math.max(1, decision.policy.return_window_days, decision.elapsed_days ?? 0)}
            onDetails={() => setShowEvidence(true)}
            zh={zh}
          />
        </div>
      ) : (
        <div className="rr-single rr-loading" role="status" aria-label={zh ? "正在加载退货判定" : "Loading return decision"}>
          <Skeleton active paragraph={{ rows: 4 }} />
        </div>
      )}
      <DecisionDrawer
        decision={showEvidence ? decision : null}
        onClose={() => setShowEvidence(false)}
        zh={zh}
        lookupLabel={lookupLabel}
        showDetailsLink={!replayRequested}
      />
    </section>
  );
}

function ReturnComparison({ onCheck, zh }) {
  const [comparison, setComparison] = useState(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState(null);
  const [showDraft, setShowDraft] = useState(false);

  useEffect(() => {
    if (showDraft) {
      const heading = document.getElementById("rr-draft-title");
      heading?.focus({ preventScroll: true });
      heading?.scrollIntoView({ block: "start" });
    }
  }, [showDraft]);

  useEffect(() => {
    const controller = new AbortController();
    api.get(COMPARISON_URL, { signal: controller.signal }).then(({ data }) => {
      setComparison(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(true);
    });
    return () => controller.abort();
  }, [attempt]);

  const cases = comparison?.cases ?? [];
  const first = cases[0];
  const sameProduct = first && cases.every((item) => item.sku === first.sku);
  const sameDelivery = first?.delivered_at && cases.every((item) => item.delivered_at === first.delivered_at);
  const differingDecisions = new Set(cases.map((item) => item.status)).size > 1;
  const maxDays = Math.max(1, ...cases.map((item) => Math.max(item.policy.return_window_days, item.elapsed_days ?? 0)));
  const review = useRuleCoverage(comparison);
  const canPreview = Boolean(first && review.coverage?.rules.length);

  return (
    <section className="rr-page rr-page--comparison" aria-labelledby="retail-returns-title">
      <header className="rr-header rr-comparison-header">
        <div>
          {comparison?.store && <div className="rr-dataset">{comparison.store}</div>}
          <h1 id="retail-returns-title">
            {comparison && !first
              ? zh ? "查询退货资格" : "Check return eligibility"
              : sameProduct && differingDecisions
              ? zh ? "同款商品，为什么退货判定不同？" : "Same product. Different return decisions."
              : zh ? "退货资格对比" : "Compare return decisions"}
          </h1>
          <p>{zh ? "按下单时间选政策，从签收时间起算退货窗口。" : "Purchase selects the policy version. Delivery starts the return window."}</p>
        </div>
        {canPreview && (
          <Button className="rr-simulate" type="primary" size="large" icon={<ExperimentOutlined />}
            aria-controls="rr-draft-panel" aria-expanded={showDraft} onClick={() => setShowDraft((open) => !open)}>
            {showDraft ? (zh ? "收起试算" : "Hide simulation") : (zh ? "模拟政策变更" : "Simulate policy change")}
          </Button>
        )}
      </header>

      {error ? (
        <Alert
          type="error"
          showIcon
          title={zh ? "无法加载退货判定" : "Return decisions could not be loaded"}
          action={<Button onClick={() => { setError(false); setAttempt((value) => value + 1); }}>{zh ? "重试" : "Try again"}</Button>}
        />
      ) : comparison ? (
        first ? (
          <>
            <section className="rr-live" aria-labelledby="rr-live-title">
              <div className="rr-live-heading">
                <h2 id="rr-live-title"><span aria-hidden="true" />{zh ? "生效政策下的判定" : "Decisions under active policies"}</h2>
                {sameDelivery && <span className="rr-scale-note">{zh ? "同一时间刻度" : "Shared time scale"}</span>}
              </div>
              <dl className="rr-shared-facts" aria-label={zh ? "两单的共同事实" : "Facts shared by both orders"}>
                {sameProduct && <ComparedFact label={zh ? "商品" : "Product"}>{first.product_name} <span className="rr-code rr-fact-sku">{first.sku}</span></ComparedFact>}
                {sameDelivery && <ComparedFact label={zh ? "签收" : "Delivered"}><DateValue value={first.delivered_at} zh={zh} /></ComparedFact>}
                <ComparedFact label={zh ? "退货申请" : "Return requested"}><DateValue value={comparison.requested_at} zh={zh} /></ComparedFact>
              </dl>
              <div className="rr-comparison">
                {cases.map((decision) => <OrderCard key={decision.order_line_id} decision={decision} maxDays={maxDays} onDetails={setSelected} zh={zh} />)}
              </div>
              <Link className="rr-open-workspace" to={workspacePath("/objects", { ontology: RETAIL_ONTOLOGY })}>
                <ApartmentOutlined aria-hidden="true" /> {zh ? "在工作区查看对象" : "View objects in the workspace"} <ArrowRightOutlined aria-hidden="true" />
              </Link>
            </section>
            {canPreview && (
              <div id="rr-draft-panel" className="rr-draft-panel" hidden={!showDraft}>
                <DraftPolicyImpact key={comparison.snapshot_id} comparison={comparison} zh={zh} StatusTag={StatusTag} DateValue={DateValue} />
              </div>
            )}
            <div className="rr-references">
              <details className="rr-reference">
                <summary>{zh ? "按订单明细查询" : "Check an order line"}</summary>
                <CheckOrderForm requestedAt={comparison.requested_at} onCheck={onCheck} zh={zh} />
              </details>
              <details className="rr-reference">
                <summary>{zh ? "规则与验收题" : "Rules and acceptance cases"}</summary>
                <RuleCoverage zh={zh} review={review} />
              </details>
            </div>
          </>
        ) : (
          <section className="rr-live">
            <CheckOrderForm onCheck={onCheck} zh={zh} />
            <Link className="rr-open-workspace" to={workspacePath("/objects", { ontology: RETAIL_ONTOLOGY })}>
              {zh ? "在工作区查看对象" : "View objects in the workspace"} <ArrowRightOutlined aria-hidden="true" />
            </Link>
          </section>
        )
      ) : (
        <div className="rr-comparison rr-loading" role="status" aria-label={zh ? "正在加载退货判定" : "Loading return decisions"}>
          <Skeleton active paragraph={{ rows: 4 }} />
          <Skeleton active paragraph={{ rows: 4 }} />
        </div>
      )}
      <DecisionDrawer decision={selected} onClose={() => setSelected(null)} zh={zh} showDetailsLink />
    </section>
  );
}

export default function RetailReturnsPage() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const [params, setParams] = useSearchParams();
  const orderLineId = params.get("order_line_id");
  const requestedAt = params.get("requested_at");
  const snapshotId = params.get("snapshot_id");
  const evaluationVersion = params.get("evaluation_version");

  if ([orderLineId, requestedAt, snapshotId, evaluationVersion].some((value) => value !== null)) {
    return (
      <SingleReturnDecision
        key={JSON.stringify([orderLineId, requestedAt, snapshotId, evaluationVersion])}
        orderLineId={orderLineId}
        requestedAt={requestedAt}
        snapshotId={snapshotId}
        evaluationVersion={evaluationVersion}
        onCheck={setParams}
        zh={zh}
      />
    );
  }
  return <ReturnComparison onCheck={setParams} zh={zh} />;
}
