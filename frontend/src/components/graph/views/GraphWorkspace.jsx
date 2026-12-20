import { useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Button, Spin, theme } from "antd";
import {
  ApartmentOutlined,
  BranchesOutlined,
  LinkOutlined,
  NodeIndexOutlined,
  PushpinOutlined,
} from "@ant-design/icons";
import { useWorkspaceRead } from "../../../providers/workspaceRuntime";
import { getDomainConfig } from "../../../domainConfig";
import { CopyAction } from "../../../pages/decisionEvidence";
import { queryFor, change, referenceGraph, short, standalone, updateQuery } from "./graphData";
import { Blank } from "./Shared";
import Model from "./Model";
import Objects from "./Objects";
import Trace from "./Trace";
import "./views.css";

export function GraphTabs({ zh, view, go }) {
  return (
    <nav className="gv-tabs" aria-label={zh ? "图谱视图" : "Graph views"}>
      {[
        ["model", <ApartmentOutlined />, zh ? "模型" : "Model"],
        ["objects", <NodeIndexOutlined />, zh ? "对象关系" : "Objects"],
        ["trace", <BranchesOutlined />, zh ? "判定依据" : "Decision trace"],
      ].map(([key, icon, title]) => (
        <button
          aria-label={title}
          key={key}
          aria-current={view === key ? "page" : undefined}
          onClick={() => go({ view: key })}
        >
          {icon}
          {title}
        </button>
      ))}
      {!view && <small>{zh ? "全图浏览" : "Network explorer"}</small>}
    </nav>
  );
}

const errors = {
  snapshot_unavailable: ["Snapshot unavailable", "此快照不可用"],
  evaluator_unavailable: ["Evaluator unavailable", "指定的判定版本不可用"],
  invalid_request: ["Check the subject, UTC time and version pair.", "请核对对象、UTC 时间和版本组合。"],
  subject_not_found: ["Subject not found in this snapshot", "在此快照中找不到该对象"],
  workspace_unavailable: ["Workspace not available for graph browsing", "此工作区未开放图谱浏览"],
  approval_required: ["Awaiting CLI approval", "等待 CLI 审核"],
};
export default function GraphWorkspace() {
  const [params, setParams] = useSearchParams();
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const { token } = theme.useToken();
  const view = ["model", "trace"].includes(params.get("view")) ? params.get("view") : "objects";
  const query = queryFor(params);
  const legacy = standalone(params);
  const reference = !params.has("workspace") && !legacy;
  const invalid = !query || (reference && Array.from(query.keys()).some((k) => k !== "ontology"));
  const model = useWorkspaceRead(
    reference && !invalid ? getDomainConfig().schemaEndpoint.replace(/^\/api/, "") : null,
  );
  const facts = useWorkspaceRead(reference && !invalid ? "/graph" : null);
  const runtime = useWorkspaceRead(!reference && !invalid ? "/runtime/graph?" + query : null);
  const data = useMemo(
    () => (reference ? model.data && facts.data && referenceGraph(model.data, facts.data) : runtime.data),
    [reference, model.data, facts.data, runtime.data],
  );
  const error = invalid ? "invalid_request" : model.error || facts.error || runtime.error;
  const pin =
    data?.snapshot_id && (!legacy || data.decision)
      ? { snapshot_id: data.snapshot_id, evaluation_version: data.evaluation_version }
      : {};
  const pinned = change(params, pin);
  const go = (patch) => setParams(updateQuery(pinned, patch, data));
  const props = { data, params, query, go, zh };
  return (
    <div
      className="gv"
      style={{
        "--gv-fg": token.colorText,
        "--gv-sub": token.colorTextSecondary,
        "--gv-bg": token.colorBgContainer,
        "--gv-line": token.colorBorderSecondary,
        "--gv-soft": token.colorFillQuaternary,
        "--gv-border": token.colorBorder,
      }}
    >
      <div className="gv-heading">
        <h1>{zh ? "图谱浏览器" : "Graph Explorer"}</h1>
        {data?.snapshot_id && (
          <small title={data.snapshot_id}>
            <PushpinOutlined /> {zh ? "快照" : "Snapshot"} <code>{short(data.snapshot_id)}</code>
          </small>
        )}
        <div className="gv-end" />
        {!params.has("workspace") && (
          <Button type="text" onClick={() => setParams(change(params, { view: null }))}>
            {zh ? "全图浏览" : "Network explorer"}
          </Button>
        )}
        {data?.decision && params.has("workspace") && (
          <Link to={"/workspace/check?" + change(query, pin)}>{zh ? "判定结果" : "Decision result"}</Link>
        )}
        {data && (
          <CopyAction zh={zh} icon={<LinkOutlined />} text={window.location.origin + "/graph?" + pinned}>
            {zh ? "复制链接" : "Copy link"}
          </CopyAction>
        )}
      </div>
      <GraphTabs {...{ zh, view, go }} />
      {error ? (
        <Blank
          action={
            <>
              {query && !reference && (params.has("snapshot_id") || params.has("requested_at")) && (
                <Button
                  onClick={() =>
                    setParams(
                      new URLSearchParams({
                        [legacy ? "ontology" : "workspace"]: params.get(legacy ? "ontology" : "workspace"),
                        view: "trace",
                      }),
                    )
                  }
                >
                  {zh ? "另查当前版本" : "New query on current inputs"}
                </Button>
              )}
              <Link to="/workspace">{zh ? "返回本体工作区" : "Back to workspace"}</Link>
            </>
          }
        >
          <span role="alert">
            {errors[error]?.[zh ? 1 : 0] ||
              (zh ? "无法读取图谱，请检查数据源。" : "Cannot read graph. Check the data source.")}
          </span>
        </Blank>
      ) : !data ? (
        <Spin className="gv-blank" />
      ) : view === "trace" ? (
        <Trace {...props} />
      ) : view === "model" ? (
        <Model {...props} />
      ) : (
        <Objects {...props} />
      )}
    </div>
  );
}
