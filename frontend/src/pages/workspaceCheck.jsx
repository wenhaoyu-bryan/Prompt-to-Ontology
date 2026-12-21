import { useEffect, useState } from "react";
import { Alert, Button, Col, Form, Input, Row, Select, Space, Spin, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useOutletContext } from "react-router-dom";
import { useWorkspaceRead } from "../providers/workspaceRuntime";
import WorkspaceReviews from "./workspaceReviews";
import { workspaceReturnLocation } from "../providers/workspaceContext";
import DecisionEvidence, { ResultComparison } from "./decisionEvidence";
import "./decisionEvidence.css";

const { Text } = Typography;

function CheckError({ error, zh, retry }) {
  const labels = {
    approval_required: ["No revision has been approved for this workspace.", "此工作区尚无已审核版本。"],
    workspace_unavailable: ["Workspace unavailable or not shared for this capability.", "该工作区不可用，或未开放这项能力。"],
    subject_not_found: ["Record not found in this snapshot.", "此快照里找不到这条记录。"],
    snapshot_unavailable: ["This snapshot is unavailable. No other snapshot was used.", "此快照不可用，未切换到其他版本。"],
    evaluator_unavailable: ["This evaluator version is unavailable.", "此判定版本不可用。"],
    invalid_request: ["Check the record ID, UTC time and version pair.", "请检查记录 ID、UTC 时间和版本参数。"],
    duplicate_parameter: ["Remove duplicate query parameters.", "请移除重复的查询参数。"],
    local_only: ["Use the local web app on this computer.", "请在本机打开工作台。"],
  };
  const message = labels[Array.isArray(error) ? "invalid_request" : error] ||
    ["Cannot load the shared workspace.", "无法读取共享工作区。"];
  return <Alert showIcon type="error" title={message[zh ? 1 : 0]}
    action={<Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>} />;
}

function CompareActive({ data, zh, search }) {
  const [compare, setCompare] = useState(false);
  const params = new URLSearchParams(search);
  params.delete("snapshot_id");
  params.delete("evaluation_version");
  const active = useWorkspaceRead(compare ? "/runtime/check?" + params : null);
  const navigate = useNavigate();
  return <>
    <Space wrap>
      <Button onClick={() => setCompare(!compare)} aria-expanded={compare}>
        {compare ? (zh ? "收起对比" : "Hide comparison") : (zh ? "对比已审核版本" : "Compare with approved")}
      </Button>
      <Button type="text" onClick={() => navigate({ search: params.toString() })}>
        {zh ? "查询已审核版本" : "Check approved version"}
      </Button>
      {active.pending && <Spin size="small" />}
    </Space>
    {active.error && <CheckError zh={zh} error={active.error} retry={active.retry} />}
    {active.data && <ResultComparison pinned={data} active={active.data} zh={zh} />}
  </>;
}

function CheckForm({ entries, search, zh, refresh }) {
  const { key: locationKey } = useLocation();
  const navigate = useNavigate();
  const params = new URLSearchParams(search);
  const name = params.get("workspace") ?? (search ? undefined : entries.find((e) => !e.error)?.workspace);
  const [edited, setEdited] = useState(false);
  const selected = entries.find((entry) => entry.workspace === name);
  const pinned = params.has("snapshot_id") || params.has("evaluation_version");
  const hasQuery = search && !(params.size === 1 && params.has("workspace"));
  const result = useWorkspaceRead(!edited && hasQuery ? "/runtime/check" + search : null);
  const [form] = Form.useForm();
  const { setRecentChecks } = useOutletContext();
  useEffect(() => {
    if (!result.data) return;
    const { web_path: path, workspace, decisions: [row] } = result.data;
    const next = { path, locationKey, workspace, subject: row.order_line_id || row.commit.slice(0, 10), snapshot: row.snapshot_id.slice(0, 8) };
    setRecentChecks((previous) => [next, ...previous.filter((item) => item.path !== path)].slice(0, 5));
  }, [result.data, setRecentChecks, locationKey]);

  function submit({ subject_id, requested_at }) {
    if (!selected?.capability) return;
    const next = new URLSearchParams({ workspace: name, capability: selected.capability, subject_id, requested_at });
    setEdited(false);
    if ("?" + next.toString() === search) result.retry();
    else navigate({ search: next.toString() });
  }

  return (
    <>
      {!hasQuery && (!selected?.capability && (name || entries.every((e) => e.error))) &&
        <CheckError error={selected?.error || entries[0]?.error || "workspace_unavailable"} zh={zh} retry={refresh} />}
      {result.pending && <Spin />}
      {result.error && <CheckError error={result.error} zh={zh} retry={result.retry} />}
      {result.data && <DecisionEvidence data={result.data} pinned={pinned} zh={zh}>
        {pinned && <CompareActive data={result.data} zh={zh} search={search} />}
      </DecisionEvidence>}
      <details open={!result.data}>
        <summary>{zh ? "新查询" : "New query"}</summary>
        {pinned && <p className="workspace-note">{zh ? "新查询使用最新已审核版本，原固定链接保持不变。" : "A new query uses the latest approved revision. Your pinned link stays unchanged."}</p>}
        <Form layout="vertical" form={form} onFinish={submit} onValuesChange={() => setEdited(true)}
          initialValues={{ workspace: name, subject_id: params.get("subject_id"), requested_at: params.get("requested_at") }}>
          <Row gutter={16} align="bottom">
            <Col xs={24} md={12} xl={7}>
              <Form.Item name="workspace" label={zh ? "共享工作区" : "Shared workspace"} rules={[{ required: true }]}>
                <Select options={entries.map((entry) => ({
                  value: entry.workspace, disabled: Boolean(entry.error),
                  label: entry.workspace + " · " + (entry.capability || (entry.error === "approval_required"
                    ? (zh ? "待审核" : "awaiting approval") : (zh ? "不可用" : "unavailable"))),
                }))} onChange={(value) => {
                  navigate({ search: new URLSearchParams({ workspace: value }).toString() });
                }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12} xl={5}>
              <Form.Item name="subject_id" label={selected?.subject_type === "GitCommit" ? "Commit SHA" : (zh ? "记录 ID" : "Record ID")}
                rules={[{ required: true, whitespace: true }]}><Input /></Form.Item>
            </Col>
            <Col xs={24} md={12} xl={7}>
              <Form.Item name="requested_at" label={zh ? "查询时间 (UTC)" : "Requested at (UTC)"} rules={[{ required: true }]}>
                <Input placeholder="2026-12-06T12:00:00Z" />
              </Form.Item>
            </Col>
            <Col xs={24} md={12} xl={5}>
              <Form.Item>
                <Button type="primary" htmlType="submit" disabled={!selected?.capability} loading={result.pending}>
                  {zh ? "查询已审核版本" : "Check approved version"}
                </Button>
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </details>
    </>
  );
}

export default function WorkspaceCheck() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const location = useLocation();
  const { search } = location;
  const { shared: list, pinnedSearch } = useOutletContext();
  const params = new URLSearchParams(search);
  const name = params.get("workspace") ?? (!search && list.data?.workspaces.find((item) => !item.error)?.workspace);
  const entry = list.data?.workspaces.find((item) => item.workspace === name && !item.error);
  const view = params.get("view");
  const isReview = ["reviews", "versions"].includes(view) && params.size === new Set(params.keys()).size &&
    [...params.keys()].every(key => ["view", "workspace", "review"].includes(key));
  const back = location.state?.checkSearch;
  const checkSearch = isReview && typeof back === "string" && new URLSearchParams(back).get("workspace") === name
    ? back : isReview ? "?workspace=" + encodeURIComponent(name || "")
      : pinnedSearch || search;
  const reviewSearch = location.state?.reviewSearch;
  const fromReview = typeof reviewSearch === "string" && new URLSearchParams(reviewSearch).get("workspace") === name;
  const state = { checkSearch };
  const previous = workspaceReturnLocation(location);
  if (!isReview && previous) previous.search = checkSearch;
  const tabs = [
    ["check", zh ? "判定依据" : "Evidence", checkSearch],
    ["reviews", fromReview ? (zh ? "返回提案" : "Back to proposal") : (zh ? "规则审核" : "Rule reviews"), fromReview ? reviewSearch : "?workspace=" + name + "&view=reviews"],
    ["versions", zh ? "版本记录" : "Revisions", "?workspace=" + name + "&view=versions"],
  ];
  return (
    <div className="decision-workspace">
      <div className="decision-toolbar">
        {entry ? <nav className="decision-tabs" aria-label={zh ? "业务包" : "Package"}>
          {tabs.filter(([key]) => key === "check" || entry.reviews_enabled).map(([key, label, target]) => (view || "check") === key
            ? <strong key={key} aria-current="page">{label}</strong>
            : <Link key={key} to={{ pathname: key === "reviews" && fromReview && new URLSearchParams(reviewSearch).get("view") === "changes"
              ? "/workspace/overview" : "/workspace/check", search: target }} state={state}>{label}</Link>)}
        </nav> : <Text strong>{zh ? "业务包判定" : "Package checks"}</Text>}
        <Link to="/workspace" state={{ workspaceReturn: previous }}>{zh ? "返回本体工作区" : "Back to workspace"}</Link>
      </div>
      {list.pending && <Spin />}
      {list.error && <CheckError error={list.error} zh={zh} retry={list.retry} />}
      {list.data && (list.data.workspaces.length
        ? isReview
          ? entry?.reviews_enabled ? <WorkspaceReviews key={search} entry={entry} zh={zh} view={view} />
            : <CheckError error="workspace_unavailable" zh={zh} retry={list.retry} />
          : <CheckForm key={search} search={search} entries={list.data.workspaces} zh={zh} refresh={list.retry} />
        : <Alert type="info" showIcon title={zh ? "尚未开放工作区" : "No shared workspaces"}
          description={zh ? "在后端设置 P2O_HOME 和 P2O_SHARED_WORKSPACES 后重启。" : "Set P2O_HOME and P2O_SHARED_WORKSPACES on the backend and restart it."} />)}
    </div>
  );
}
