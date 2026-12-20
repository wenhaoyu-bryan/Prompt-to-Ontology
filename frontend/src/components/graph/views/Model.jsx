import { Button, Select } from "antd";
import { TableOutlined, ArrowRightOutlined } from "@ant-design/icons";
import { useState } from "react";
import { cardinality, focusOn } from "./graphData";
import { Panel, Fields, Blank } from "./Shared";
import Canvas from "./Canvas";

function fieldsOf(type) {
  const props = type.properties || [];
  return !type.id_field || props.some((p) => p.name === type.id_field)
    ? props
    : [{ name: type.id_field, required: true }, ...props];
}

export default function Model({ data, params, go, zh }) {
  const [expanded, setExpanded] = useState([]);
  const { object_types: types, link_types: relations } = data.schema;
  if (!types.length) return <Blank>{zh ? "尚未定义对象类型" : "No object types defined"}</Blank>;
  const matches = (r, name) => r.source_type === name || r.target_type === name;
  const link = relations.find((r) => r.name === params.get("relationship"));
  const type =
    types.find((t) => t.name === (params.get("type") || params.get("node_type") || data.subject_type)) ||
    types[0];
  const active = (t) => (link ? matches(link, t.name) : type.name === t.name);
  const select = (name) => go({ type: name, relationship: null });
  const inspect = (r) => go({ relationship: r.name });
  const fk = (t, f) => relations.some((r) => r.target_type === t.name && r.foreign_key === f.name);
  const key = (t, f) => (f.name === t.id_field ? "PK" : fk(t, f) ? "FK" : f.required ? "•" : "");
  const records = data.nodes.filter((n) => n.type === type.name);
  const counts = new Map();
  for (const node of data.nodes) counts.set(node.type, (counts.get(node.type) || 0) + 1);
  const cards = types.map((t) => {
    const all = fieldsOf(t),
      open = expanded.includes(t.name);
    const visible = open ? all : all.slice(0, 6);
    return {
      id: t.name,
      width: 253,
      height: 45 + visible.length * 27 + (all.length > 6 ? 28 : 0),
      content: (
        <div className={"gv-card gv-model" + (active(t) ? " active" : "")}>
          <button className="gv-face" onClick={() => select(t.name)} title={t.description || t.name}>
            <strong>
              <TableOutlined /> <span>{t.label || t.name}</span>
              <small>{counts.get(t.name) || 0}</small>
            </strong>
            {visible.map((f) => (
              <div key={f.name} title={f.description || f.name}>
                <code>{key(t, f)}</code>
                <span>{f.name}</span>
                <small>{f.type}</small>
              </div>
            ))}
          </button>
          {all.length > 6 && (
            <button
              className="gv-more"
              onClick={() => setExpanded(open ? expanded.filter((n) => n !== t.name) : [...expanded, t.name])}
            >
              {open ? (zh ? "收起" : "Show less") : "＋ " + (all.length - 6) + (zh ? " 个字段" : " fields")}
            </button>
          )}
        </div>
      ),
    };
  });
  const edges = relations.map((r) => ({
    source: r.source_type,
    target: r.target_type,
    label: [r.name, cardinality(r.cardinality)].filter(Boolean).join(" · "),
    active: link ? r === link : matches(r, type.name),
    dashed: r.derived,
    action: () => inspect(r),
  }));
  const relationDetails = (r) => (
    <>
      <h3>{r.name}</h3>
      <small>
        {r.source_type} → {r.target_type}　{cardinality(r.cardinality)}
      </small>
      {r.description && <p>{r.description}</p>}
      <section>
        <h4>{zh ? "关联方式" : "Binding"}</h4>
        {r.derived && <p>{zh ? "按规则推导" : "Derived"}</p>}
        <code>{r.join || (zh ? "显式关系" : "Explicit relationship")}</code>
        <p>
          {data.links.filter((e) => e.type === r.name).length}
          {zh ? " 条实例关系" : " instances"}
        </p>
      </section>
      {r.properties?.length > 0 && (
        <section>
          <h4>{zh ? "关系属性" : "Relationship properties"}</h4>
          <Fields
            values={Object.fromEntries(r.properties.map((p) => [p.name, p.type + (p.required ? " *" : "")]))}
          />
        </section>
      )}
      {[...new Set([r.source_type, r.target_type])].map((n) => (
        <Button block key={n} onClick={() => select(n)}>
          {n}
          <ArrowRightOutlined />
        </Button>
      ))}
    </>
  );
  const properties = fieldsOf(type);
  const objectDetails = (
    <>
      <h3>{type.label || type.name}</h3>
      <small>
        {records.length} {zh ? "个对象" : "objects"} · {properties.length} {zh ? "个字段" : "fields"}
      </small>
      {type.description && <p>{type.description}</p>}
      {records.length > 0 && (
        <Button
          block
          onClick={() =>
            go(
              focusOn(
                records.find((n) => n.id === data.decision?.subject) ||
                  records.find((n) => n.record_id === params.get("node")) ||
                  records[0],
              ),
            )
          }
        >
          {zh ? "浏览实例" : "Browse instances"}
          <ArrowRightOutlined />
        </Button>
      )}
      <section>
        <h4>{zh ? "来源与约束" : "Source and constraints"}</h4>
        {type.source && (
          <p>
            <code>{type.source}</code> · {properties.filter((f) => f.source).length}/{properties.length}{" "}
            {zh ? "已映射" : "mapped"}
          </p>
        )}
        {properties.map((f) => (
          <div key={f.name} className="gv-prop">
            <code>{f.name}</code>
            <small>
              {[
                key(type, f).length === 2 ? key(type, f) : null,
                f.type,
                f.required ? (zh ? "必填" : "Required") : null,
                f.non_negative ? "≥ 0" : null,
                f.enum_values?.join(" | "),
                f.source && "← " + f.source,
                records.length
                  ? records.filter(
                      (row) => (f.name === type.id_field ? row.record_id : row.properties[f.name]) != null,
                    ).length +
                    "/" +
                    records.length +
                    (zh ? " 有值" : " populated")
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </small>
            {f.description && <small>{f.description}</small>}
          </div>
        ))}
      </section>
      <section>
        <h4>{zh ? "关联关系" : "Relationships"}</h4>
        {relations
          .filter((r) => matches(r, type.name))
          .map((r) => (
            <button className="gv-row" key={r.name} onClick={() => inspect(r)}>
              <span>{r.name}</span>
              <span>{r.source_type === type.name ? "→ " + r.target_type : "← " + r.source_type}</span>
            </button>
          ))}
      </section>
    </>
  );
  return (
    <Panel
      zh={zh}
      title={link ? (zh ? "关系定义" : "Relationship") : zh ? "类型定义" : "Object type"}
      details={link ? relationDetails(link) : objectDetails}
      tools={
        <>
          <Select
            showSearch
            aria-label={zh ? "对象类型" : "Object type"}
            value={type.name}
            onChange={select}
            options={types.map((t) => ({ value: t.name }))}
          />
          <small className="gv-end">
            {types.length} {zh ? "个类型" : "types"} · {relations.length} {zh ? "种关系" : "relationships"}
          </small>
        </>
      }
      footer={
        <small>
          {zh
            ? "PK 主键　 FK 外键　 • 必填　 虚线表示推导关系"
            : "PK Primary key　 FK Foreign key　 • Required　 Dashed lines indicate derived relationships"}
        </small>
      }
    >
      <Canvas {...{ cards, edges, zh }} direction="TB" />
    </Panel>
  );
}
