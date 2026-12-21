import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Input, Segmented, Select, Spin } from "antd";
import { BranchesOutlined, UnorderedListOutlined, ArrowRightOutlined } from "@ant-design/icons";
import { useWorkspaceRead } from "../../../providers/workspaceRuntime";
import { outcome, explain, fieldName, condition } from "../../../pages/decisionSummary";
import { Verdict } from "../../../pages/decisionEvidence";
import { Blank, Panel, Fields, Sources } from "./Shared";
import { display, focusOn, short, change } from "./graphData";
import Canvas from "./Canvas";
import { EvidenceButton } from "../../evidence/EvidenceInspector";

const record = (data, id) => data.nodes.find((n) => n.id === id);
const compactTime = (value) => value?.replace("T", " ").replace(/(:00)?(Z|\+00:00)$/, " UTC");
const valueText = (value, zh) =>
  typeof value === "boolean"
    ? value
      ? zh
        ? "是"
        : "Yes"
      : zh
        ? "否"
        : "No"
    : typeof value === "string" && /^\d{4}-\d\d-\d\dT/.test(value)
      ? compactTime(value)
      : display(value);
const label = (id, zh) => fieldName(id, zh).replace(/^(rule|check):/, "");
const statusText = (check, zh) => (check ? outcome(check.outcome, zh) : "—");
const summary = (check, zh) =>
  check.require
    ? condition(check.require, zh)
    : Object.entries(check.facts)
        .map(([key, value]) => fieldName(key, zh) + " " + valueText(value, zh))
        .join(" · ");

function Question({ data, params, go, zh }) {
  const [id, setId] = useState(
    () => data.nodes.find((n) => n.type === data.subject_type && n.record_id === params.get("node"))?.record_id,
  );
  const [time, setTime] = useState("");
  const subjects = data.nodes.filter((n) => n.type === data.subject_type);
  if (!data.capability && params.has("workspace") && data.snapshot_id) {
    const scope = new URLSearchParams({ workspace: params.get("workspace"), snapshot_id: data.snapshot_id });
    return (
      <Blank action={<Link to={"/workspace/overview?" + scope}>{zh ? "查看本体概览" : "Open ontology overview"} <ArrowRightOutlined /></Link>}>
        {zh
          ? "此图谱暂不支持判定追踪。可在本体概览中查看该快照的决策定义和来源证据。"
          : "Decision traces are unavailable for this graph. Review definitions and sources in the snapshot overview."}
      </Blank>
    );
  }
  if (!data.capability)
    return (
      <Blank
        action={
          <Button onClick={() => go({ view: "objects" })}>{zh ? "查看对象关系" : "Browse objects"}</Button>
        }
      >
        {zh ? "此本体尚未配置判定能力。" : "This ontology has no configured decision capability."}
      </Blank>
    );
  return (
    <form
      className="gv-question"
      onSubmit={(e) => {
        e.preventDefault();
        if (!id || !time) return;
        go({
          subject_id: id,
          capability: data.capability,
          requested_at: time + (time.length === 16 ? ":00Z" : "Z"),
          node: null,
          node_type: null,
          pick: null,
          edge: null,
          expanded: null,
          compare: null,
          check: null,
        });
      }}
    >
      <h3>{zh ? "选择要核对的对象和时间" : "Choose the subject and time to evaluate"}</h3>
      <small>
        {data.capability} · {short(data.snapshot_id)}
      </small>
      <label>
        {data.subject_type}
        <Select
          showSearch
          value={id}
          aria-label={data.subject_type}
          onChange={setId}
          options={subjects.map((n) => ({ value: n.record_id }))}
        />
      </label>
      <label>
        {zh ? "判定时间" : "Requested at"} · UTC
        <Input type="datetime-local" required step="1" value={time} onChange={(e) => setTime(e.target.value)} />
      </label>
      <Button htmlType="submit" type="primary" disabled={!id || !time}>
        {zh ? "查看判定依据" : "Trace decision"}
      </Button>
    </form>
  );
}

function Side({ data, check, zh, title, go, counterpart }) {
  return (
    <section>
      <h4>
        {title} · <code>{short(data.snapshot_id)}</code>
      </h4>
      {!check ? (
        <small>{zh ? "此版本没有这项检查" : "No such check in this version"}</small>
      ) : (
        <>
          <Verdict value={check.outcome} zh={zh} />
          {check.require && (
            <>
              <p>
                <code>
                  {check.source} · {label(check.id, zh)}
                </code>
              </p>
              <Fields
                values={{
                  [zh ? "适用条件" : "When"]: condition(check.when, zh),
                  [zh ? "要求" : "Requires"]: condition(check.require, zh),
                }}
              />
            </>
          )}
          <Fields values={check.facts} label={(key) => fieldName(key, zh)} />
          {check.refs.map((id) => {
            const node = record(data, id);
            if (!node) return <code key={id}>{id}</code>;
            return (
              <div className="gv-citation" key={id}>
                <button
                  className="gv-row"
                  onClick={() =>
                    go({
                      ...focusOn(node),
                      snapshot_id: data.snapshot_id,
                      evaluation_version: data.evaluation_version,
                      compare: counterpart?.snapshot_id,
                    })
                  }
                >
                  <span>
                    {node.type} · {node.record_id}
                  </span>
                  <ArrowRightOutlined />
                </button>
                <Sources item={node} zh={zh} />
                <EvidenceButton data={data} item={node} zh={zh} />
                <details>
                  <summary>{zh ? "原始字段" : "Raw fields"}</summary>
                  <Fields values={node.properties} />
                </details>
              </div>
            );
          })}
        </>
      )}
      <details>
        <summary>{zh ? "快照与版本" : "Snapshot and versions"}</summary>
        <Fields
          values={{
            snapshot_id: data.snapshot_id,
            mapping_version: data.mapping_version,
            evaluation_version: data.evaluation_version,
          }}
        />
      </details>
    </section>
  );
}
function compareChecks(primary, other) {
  const before = primary.decision.checks,
    after = other?.decision.checks || [];
  const signature = (data, check) =>
    check && JSON.stringify([check, check.refs.map((id) => record(data, id)?.properties)]);
  return [...new Set([...before, ...after].map((c) => c.id))].map((id) => {
    const a = before.find((c) => c.id === id),
      b = after.find((c) => c.id === id);
    return { id, a, b, changed: !!other && signature(primary, a) !== signature(other, b) };
  });
}

function TraceMap({ data, other, rows, selected, zh, go }) {
  const cards = new Map(),
    edges = [];
  const active = [selected];
  // When a check is new or removed, show one common check as context on both paths.
  if (other && (!selected.a || !selected.b)) {
    const context = rows.filter((r) => !r.changed && r.a?.outcome !== "skipped").at(-1);
    if (context) active.unshift(context);
  }
  function add(id, caption, title, detail, style = "", action) {
    const Tag = action ? "button" : "div";
    cards.set(id, {
      id,
      width: 190,
      height: 82,
      content: (
        <Tag
          className={"gv-card gv-step " + style}
          onClick={action}
          title={[caption, title, detail].join(" · ")}
        >
          <small>{caption}</small>
          <strong>{title}</strong>
          <small>{detail}</small>
        </Tag>
      ),
    });
  }
  for (const [side, run] of [
    ["a", data],
    ["b", other],
  ]) {
    if (!run) continue;
    const result = run.decision.result;
    const version = short(run.snapshot_id);
    const name = side === "a" ? (zh ? "原快照" : "Original") : zh ? "对比快照" : "Comparison";
    add(
      side,
      name + " · " + version,
      outcome(result.status, zh),
      result.reason_code,
      side === "b" ? "gv-inverse" : "active",
    );
    for (const row of active) {
      const check = row[side];
      if (!check) continue;
      const shared = other && !row.changed;
      const checkId = (shared ? "common" : side) + ":" + row.id;
      if (check.outcome !== "skipped") {
        edges.push({ source: checkId, target: side, active: row === selected });
      }
      if (cards.has(checkId)) continue;
      const caption = shared ? (zh ? "两版共用" : "Both snapshots") : name;
      add(
        checkId,
        caption + " · " + statusText(check, zh),
        label(check.id, zh),
        summary(check, zh),
        row === selected ? "active" : "",
        () => go({ check: row.id }),
      );
      for (const ref of check.refs) {
        const node = record(run, ref);
        if (!node) continue;
        const id = JSON.stringify([ref, node.properties, node.evidence]);
        if (!cards.has(id)) {
          add(
            id,
            (zh && node.type_zh) || node.type,
            node.record_id,
            (zh && node.label_zh) || node.label || node.evidence?.[0]?.source || "",
            "",
            () =>
              go({
                ...focusOn(node),
                ...(side === "b" ? { snapshot_id: run.snapshot_id, compare: data.snapshot_id } : {}),
              }),
          );
        }
        edges.push({ source: id, target: checkId, active: row === selected });
      }
      if (check.outcome === "unknown") {
        const gap = "missing:" + checkId;
        add(
          gap,
          zh ? "证据不足" : "Evidence gap",
          label(check.id, zh),
          Object.keys(check.facts)
            .filter((k) => check.facts[k] == null)
            .map((key) => fieldName(key, zh))
            .join(", "),
          "gap",
        );
        edges.push({ source: gap, target: checkId, dashed: true });
      }
    }
  }
  return <Canvas cards={[...cards.values()]} edges={edges} direction="TB" zh={zh} />;
}

function Comparison({ data, other, go, params, zh, tools, notice }) {
  const { result, cited } = data.decision;
  const target = other?.decision.result;
  const rows = compareChecks(data, other);
  const selected =
    rows.find((r) => r.id === params.get("check")) ||
    rows.find(
      (r) =>
        r.changed &&
        r.a?.outcome !== r.b?.outcome &&
        [r.a?.outcome, r.b?.outcome].some((value) => value === "failed" || value === "unknown"),
    ) ||
    rows.find(
      (r) => ["failed", "unknown"].includes(r.a?.outcome) || ["failed", "unknown"].includes(r.b?.outcome),
    ) ||
    rows.find((r) => r.changed) ||
    rows.filter((r) => r.a?.outcome === "passed").at(-1) ||
    rows.at(-1);
  const map = params.get("format") === "map";
  const before = zh ? "原快照" : "Original",
    after = zh ? "对比快照" : "Comparison";
  const gaps = [result, target].flatMap((row, i) =>
    row?.missing_evidence?.length
      ? [
          (target ? (i ? after : before) + " · " : "") +
            row.missing_evidence.map((key) => fieldName(key, zh)).join(", "),
        ]
      : [],
  );
  const subject = record(data, data.decision.subject);
  const refs = [...new Set([...cited, ...(other?.decision.cited || [])])];
  const title = zh ? "判定详情" : "Check details";
  return (
    <Panel
      zh={zh}
      title={title}
      details={
        <>
          <h3>{label(selected.id, zh)}</h3>
          {selected.changed && (
            <small>
              {!selected.a
                ? zh
                  ? "新增检查"
                  : "Added check"
                : !selected.b
                  ? zh
                    ? "已移除检查"
                    : "Removed check"
                  : zh
                    ? "检查或输入有变化"
                    : "Check or input changed"}
            </small>
          )}
          <Side data={data} counterpart={other} check={selected.a} {...{ zh, go }} title={before} />
          {other && <Side data={other} counterpart={data} check={selected.b} {...{ zh, go }} title={after} />}
          {subject && (
            <Button block onClick={() => go(focusOn(subject))}>
              {zh ? "查看对象关系" : "Browse relationships"}
              <ArrowRightOutlined />
            </Button>
          )}
        </>
      }
      tools={
        <>
          {tools}
          <Segmented
            className="gv-end"
            value={map ? "map" : "list"}
            onChange={(format) => go({ format })}
            options={[
              { value: "list", label: zh ? "清单" : "List", icon: <UnorderedListOutlined /> },
              { value: "map", label: zh ? "路径图" : "Paths", icon: <BranchesOutlined /> },
            ]}
          />
        </>
      }
    >
      <div className={"gv-result" + (map ? " gv-path" : "")}>
        <header>
          {notice}
          <div>
            <strong>
              {outcome(result.status, zh)}
              {target && " → " + outcome(target.status, zh)}
            </strong>
            <small>
              {subject?.record_id} · {compactTime(result.requested_at)}
            </small>
          </div>
          <p>
            {target && before + " · "}
            {explain(result, zh)}
          </p>
          {target && (
            <p>
              {after} · {explain(target, zh)}
            </p>
          )}
          {gaps.length > 0 && (
            <p className="gv-gap">
              {zh ? "缺少证据" : "Missing evidence"} · {gaps.join(" / ")}
            </p>
          )}
        </header>
        {map ? (
          <>
            <div className="gv-tools">
              <Select
                aria-label={zh ? "检查项" : "Check"}
                value={selected.id}
                onChange={(check) => go({ check })}
                options={rows.map((r) => ({ value: r.id, label: label(r.id, zh) }))}
              />
              <small>
                {zh
                  ? "所选检查的证据 → 规则 → 最终结论"
                  : "Evidence for the selected check → rule → final outcome"}
              </small>
            </div>
            <TraceMap {...{ data, other, rows, selected, zh, go }} />
          </>
        ) : (
          <div className="gv-list">
            <div className="gv-row">
              <h4>{zh ? "规则与检查" : "Rules and checks"}</h4>
              <small>
                {short(data.snapshot_id)} {target && " → " + short(other.snapshot_id)}
              </small>
            </div>
            {rows.map((r) => (
              <button
                key={r.id}
                aria-pressed={selected === r}
                className="gv-check"
                onClick={() => go({ check: r.id })}
              >
                <span>
                  {label(r.id, zh)}
                  {r.changed && (
                    <small>
                      {!r.a
                        ? zh
                          ? "新增"
                          : "Added"
                        : !r.b
                          ? zh
                            ? "移除"
                            : "Removed"
                          : zh
                            ? "变化"
                            : "Changed"}
                    </small>
                  )}
                </span>
                <small>{summary(r.b || r.a, zh)}</small>
                <span>
                  {target ? (
                    statusText(r.a, zh) + " → " + statusText(r.b, zh)
                  ) : (
                    <Verdict value={r.a.outcome} zh={zh} />
                  )}
                </span>
              </button>
            ))}
            <h4>
              {zh ? "判定引用的记录" : "Cited records"} · {refs.length}
            </h4>
            {refs.map((id) => {
              const node = record(data, id),
                second = other && record(other, id);
              const shared = cited.includes(id) && other?.decision.cited.includes(id);
              const same = shared && JSON.stringify(node?.properties) === JSON.stringify(second?.properties);
              return (
                <div className="gv-row" key={id}>
                  <span>{(node || second)?.type}</span>
                  <small>
                    {shared
                      ? same
                        ? zh
                          ? "两版相同"
                          : "Unchanged"
                        : zh
                          ? "内容变化"
                          : "Record changed"
                      : target
                        ? cited.includes(id)
                          ? before
                          : after
                        : null}
                  </small>
                  {(cited.includes(id) ? node : second) && (
                    <button
                      className="gv-open-record"
                      onClick={() =>
                        go(
                          cited.includes(id)
                            ? focusOn(node)
                            : { ...focusOn(second), snapshot_id: other.snapshot_id, compare: data.snapshot_id },
                        )
                      }
                    >
                      {(node || second).record_id} <ArrowRightOutlined />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Panel>
  );
}

export default function Trace({ data, query, params, go, zh }) {
  const compare = params.get("compare");
  const options = (data.snapshots || []).filter((id) => id !== data.snapshot_id);
  const valid = !!compare && !!data.decision && options.includes(compare);
  const other = useWorkspaceRead(
    valid
      ? "/runtime/graph?" + change(query, { snapshot_id: compare, evaluation_version: data.evaluation_version })
      : null,
  );
  if (!data.decision) return <Question {...{ data, params, go, zh }} key={data.snapshot_id} />;
  const reset = () => go({ compare: null, check: null });
  const notice =
    compare &&
    (other.pending ? (
      <Spin size="small" />
    ) : (
      (!valid || other.error) && (
        <p role="alert">
          {zh ? "对比快照不可用，以下仅显示原快照。" : "Comparison unavailable. Showing only the original."}
          <Button type="text" onClick={reset}>
            {zh ? "取消对比" : "Clear comparison"}
          </Button>
        </p>
      )
    ));
  const tools = (
    <>
      <Button
        onClick={() =>
          go({ subject_id: null, requested_at: null, capability: null, compare: null, check: null })
        }
      >
        {zh ? "切换判定" : "Change query"}
      </Button>
      {options.length > 0 && (
        <Select
          aria-label={zh ? "对比快照" : "Compare snapshot"}
          value={valid ? compare : ""}
          onChange={(value) => go({ compare: value || null, check: null })}
          options={[
            { value: "", label: zh ? "仅看原快照" : "Original only" },
            ...options.map((value) => ({ value, label: (zh ? "对比 " : "Compare ") + short(value) })),
          ]}
        />
      )}
    </>
  );
  return <Comparison {...{ data, go, params, zh, notice, tools }} other={other.data} />;
}
