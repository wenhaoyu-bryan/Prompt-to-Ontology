import { useMemo } from "react";
import { Button, Select, Segmented } from "antd";
import {
  AimOutlined,
  ApartmentOutlined,
  ArrowRightOutlined,
  FileTextOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import SigmaGraph from "../SigmaGraph";
import Canvas from "./Canvas";
import { EvidenceButton } from "../../evidence/EvidenceInspector";
import { Blank, Fields, Panel, Sources } from "./Shared";
import { display, focusOn, opposite } from "./graphData";

const palette = {};
const empty = [];
function Overview({ data, select, inspect, selected, zh }) {
  const graph = useMemo(
    () => ({
      nodes: data.nodes.map((n) => ({ ...n, objectType: n.type, label: n.label || n.record_id })),
      links: data.links.map((e) => ({ ...e, linkType: e.type })),
    }),
    [data],
  );
  const layout = useMemo(() => Object.fromEntries(data.schema.object_types.map((t) => [t.name, {}])), [data]);
  return (
    <div className="gv-canvas">
      <SigmaGraph
        data={graph}
        mode="global"
        selectedId={selected}
        highlightedEdges={empty}
        layout={layout}
        onNodeSelect={select}
        onEdgeSelect={inspect}
        zh={zh}
        palette={palette}
      />
    </div>
  );
}
function summary(node, zh) {
  const props = node.properties;
  const name = (zh && node.label_zh) || node.label || props.name || props.title;
  const detail = Object.entries(props).find(
    ([, v]) => v != null && v !== name && String(v) !== node.record_id && typeof v !== "object",
  );
  return [
    display(name || node.record_id),
    node.subtitle
      ? display(node.subtitle).replace(/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d):00Z$/, "$1 $2 UTC")
      : detail
        ? detail[0] + " · " + display(detail[1])
        : node.evidence?.[0]?.source || node.type,
  ];
}
function edgeTitle(e, zh) {
  return (zh ? e.label_zh : e.label) || e.label || e.type;
}
export default function Objects({ data, params, go, zh }) {
  const { nodes, links, decision } = data;
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const adjacent = useMemo(() => {
    const index = new Map(nodes.map((node) => [node.id, []]));
    for (const link of links) {
      index.get(link.source)?.push(link);
      if (link.source !== link.target) index.get(link.target)?.push(link);
    }
    return index;
  }, [nodes, links]);
  const global = params.get("scope") === "global";
  const name = params.get("node"),
    kind = params.get("node_type");
  const focus =
    name != null
      ? nodes.find((n) => String(n.record_id) === name && (!kind || n.type === kind))
      : byId.get(decision?.subject) ||
        nodes.find((n) => n.type === (kind || data.subject_type)) ||
        byId.get(links[0]?.source) ||
        nodes[0];
  if (!nodes.length) return <Blank>{zh ? "此快照中没有对象" : "No objects in this snapshot"}</Blank>;
  if (!focus)
    return (
      <Blank
        action={
          <Button onClick={() => go(focusOn(nodes[0]))}>{zh ? "浏览其他对象" : "Browse other objects"}</Button>
        }
      >
        {zh ? "此快照中找不到该对象。" : "Object unavailable in this snapshot."}
      </Blank>
    );

  // Replay expansion in order. A hand-edited URL cannot insert disconnected branches.
  const roots = new Set([focus.id]);
  const shown = new Set([focus.id]);
  function expand(id) {
    adjacent.get(id).forEach((r) => shown.add(opposite(r, id)));
  }
  expand(focus.id);
  for (const id of params.getAll("expanded")) {
    if (shown.has(id) && !roots.has(id)) {
      roots.add(id);
      expand(id);
    }
  }
  const visible = global ? nodes : nodes.filter((n) => shown.has(n.id));
  const relations = global ? links : links.filter((e) => roots.has(e.source) || roots.has(e.target));
  const selected = visible.find((n) => n.id === params.get("pick")) || focus;
  const relation = relations.find((e) => e.id === params.get("edge"));
  const visibleEdges = new Set(relations);
  const select = (id) => go({ pick: id, edge: null });
  const inspect = (id) => go({ edge: id });
  const center = (n) => go(focusOn(n));
  const cards = global
    ? []
    : visible.map((n) => {
        const extra = new Set(
          adjacent
            .get(n.id)
            .filter((r) => !visibleEdges.has(r))
            .map((e) => opposite(e, n.id)),
        );
        const [title, subtitle] = summary(n, zh);
        return {
          id: n.id,
          width: 204,
          height: 108,
          content: (
            <div className={"gv-card gv-object" + (!relation && selected === n ? " active" : "")}>
              <button className="gv-face" onClick={() => select(n.id)} title={n.id}>
                <div>
                  <FileTextOutlined />
                  <code>{n.record_id}</code>
                  <small title={n.type}>{(zh && n.type_zh) || n.type}</small>
                </div>
                <strong>{title}</strong>
                <small>{subtitle}</small>
              </button>
              {extra.size > 0 && (
                <button
                  className="gv-expand nodrag"
                  aria-label={(zh ? "展开 " : "Expand ") + n.record_id}
                  onClick={() =>
                    go({ pick: n.id, edge: null, expanded: [...Array.from(roots).slice(1), n.id] })
                  }
                >
                  ＋ {extra.size}
                </button>
              )}
            </div>
          ),
        };
      });
  const edges = relations.map((e) => ({
    source: e.source,
    target: e.target,
    label: edgeTitle(e, zh),
    active: relation ? e === relation : e.source === selected.id || e.target === selected.id,
    action: () => inspect(e.id),
    dashed: data.schema.link_types.find((t) => t.name === e.type)?.derived,
  }));
  const cited = decision?.cited || [];
  const definition = data.schema.link_types.find((t) => t.name === relation?.type);
  const details = relation ? (
    <>
      <h3>{edgeTitle(relation, zh)}</h3>
      <small>
        {relation.type} {relation.record_id}
      </small>
      <section>
        <h4>{zh ? "关系方向" : "Direction"}</h4>
        {[relation.source, relation.target].map((id, i) => (
          <button className="gv-row" key={i} onClick={() => center(byId.get(id))}>
            <span>
              {i ? "→" : "•"} {byId.get(id).type}
            </span>
            <code>{byId.get(id).record_id}</code>
          </button>
        ))}
      </section>
      {definition?.join && (
        <p>
          <code>{definition.join}</code>
        </p>
      )}
      <Fields values={relation.properties} />
      <Sources item={relation} zh={zh} />
      <EvidenceButton data={data} item={relation} zh={zh} />
      <Button block onClick={() => go({ view: "model", relationship: relation.type })}>
        {zh ? "查看关系定义" : "Show relationship definition"}
      </Button>
    </>
  ) : (
    <>
      <h3>{summary(selected, zh)[0]}</h3>
      <small>
        {selected.type} · <code className="graph-inspector-title">{selected.record_id}</code>
      </small>
      {decision && (
        <p>
          {cited.includes(selected.id)
            ? zh
              ? "本次判定已引用"
              : "Cited by this decision"
            : zh
              ? "本次判定未引用"
              : "Not cited by this decision"}
        </p>
      )}
      {(selected !== focus || global) && (
        <Button block onClick={() => center(selected)} icon={<AimOutlined />}>
          {zh ? "以此为中心" : "Center here"}
        </Button>
      )}
      <Sources item={selected} zh={zh} />
      <EvidenceButton data={data} item={selected} zh={zh} />
      <section>
        <h4>{zh ? "属性" : "Properties"}</h4>
        <Fields values={selected.properties} />
      </section>
      <section>
        <h4>{zh ? "直接关系" : "Direct relationships"}</h4>
        {adjacent.get(selected.id).map((r) => {
          const other = byId.get(opposite(r, selected.id));
          return (
            <button className="gv-row" key={r.id} onClick={() => center(other)}>
              <span>
                {r.source === selected.id ? "→ " : "← "}
                {edgeTitle(r, zh)}
              </span>
              <code>{other.record_id}</code>
            </button>
          );
        })}
        {!adjacent.get(selected.id).length && <small>{zh ? "暂无关联记录" : "No adjacent records"}</small>}
      </section>
      <Button block onClick={() => go({ view: "model", type: selected.type, relationship: null })}>
        {zh ? "查看模型定义" : "Show model definition"}
        <ApartmentOutlined />
      </Button>
    </>
  );
  return (
    <Panel
      zh={zh}
      title={relation ? (zh ? "关系详情" : "Relationship details") : zh ? "对象详情" : "Object details"}
      details={details}
      tools={
        <>
          <Select
            showSearch
            optionFilterProp="label"
            aria-label={zh ? "中心对象" : "Center object"}
            suffixIcon={<SearchOutlined />}
            value={focus.id}
            options={nodes.map((n) => ({
              value: n.id,
              label: [n.record_id, n.type, n.label].filter(Boolean).join(" · "),
            }))}
            onChange={(value) => center(byId.get(value))}
          />
          <Segmented
            value={global ? "global" : "local"}
            onChange={(scope) => go({ scope, pick: null, edge: null })}
            options={[
              { value: "local", icon: <AimOutlined />, label: zh ? "局部" : "Local" },
              { value: "global", icon: <ApartmentOutlined />, label: zh ? "全局" : "Global" },
            ]}
          />
          {roots.size > 1 && !global && (
            <Button type="text" onClick={() => center(focus)}>
              {zh ? "重置为一跳" : "Reset to one hop"}
            </Button>
          )}
          <small className="gv-end">
            {visible.length} {zh ? "个对象" : "objects"} · {relations.length} {zh ? "条关系" : "links"}
          </small>
        </>
      }
      footer={
        <>
          <details>
            <summary>{zh ? "节点与关系清单" : "Objects and links"}</summary>
            {visible.map((n) => (
              <button key={n.id} className="gv-row" onClick={() => select(n.id)}>
                {n.type}
                <code>{n.record_id}</code>
              </button>
            ))}
            {relations.map((r) => (
              <button key={r.id} className="gv-row" onClick={() => inspect(r.id)}>
                {byId.get(r.source)?.record_id} → {byId.get(r.target)?.record_id}
                <span>{r.type}</span>
              </button>
            ))}
          </details>
          {decision && (
            <>
              <small>
                {byId.get(decision.subject)?.record_id} · {zh ? "已显示的引用" : "Citations in view"}{" "}
                {visible.filter((n) => cited.includes(n.id)).length}/{cited.length}
              </small>
              <Button className="gv-end" type="text" onClick={() => go({ view: "trace" })}>
                {zh ? "查看判定依据" : "Trace decision"}
                <ArrowRightOutlined />
              </Button>
            </>
          )}
        </>
      }
    >
      {global ? (
        <Overview {...{ data, select, inspect, zh }} selected={selected.id} />
      ) : (
        <Canvas {...{ cards, edges, zh }} />
      )}
    </Panel>
  );
}
