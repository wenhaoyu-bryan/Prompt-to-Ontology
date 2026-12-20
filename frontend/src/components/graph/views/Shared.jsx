import { useState } from "react";
import { Button, Empty } from "antd";
import { CloseOutlined, MenuFoldOutlined, MenuUnfoldOutlined, FileTextOutlined } from "@ant-design/icons";
import { display } from "./graphData";

export function Fields({ values, label = (k) => k }) {
  return (
    <dl className="gv-fields">
      {Object.entries(values || {}).map(([k, v]) => (
        <div key={k}>
          <dt>{label(k)}</dt>
          <dd>{display(v)}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Sources({ item, zh }) {
  return (
    item?.evidence?.length > 0 && (
      <section>
        <h4>{zh ? "来源记录" : "Source records"}</h4>
        {item.evidence.map((ref, i) => (
          <div className="gv-ref" key={i}>
            <code>
              <FileTextOutlined /> {ref.source} · {ref.locator}
            </code>
            {ref.verified && (
              <blockquote>
                {ref.excerpt}
                {ref.truncated ? "…" : ""}
              </blockquote>
            )}
            {ref.verified === false && (
              <small>
                {zh
                  ? "原文不可用或校验失败，未显示内容。"
                  : "Source unavailable or digest mismatch. Text withheld."}
              </small>
            )}
            {ref.sha256 && (
              <details>
                <summary>SHA-256</summary>
                <code>{ref.sha256}</code>
              </details>
            )}
          </div>
        ))}
      </section>
    )
  );
}
export function Panel({ children, tools, title, details, zh, footer }) {
  const [visible, set] = useState(true);
  const label = visible ? (zh ? "收起详情" : "Hide details") : zh ? "显示详情" : "Show details";
  return (
    <>
      <div className="gv-tools">
        {tools}
        <Button
          type="text"
          aria-label={label}
          title={label}
          onClick={() => set(!visible)}
          icon={visible ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
        />
      </div>
      <div className={"gv-stage" + (visible ? " gv-open" : "")}>
        <div className="gv-primary">
          {children}
          {footer && <div className="gv-foot">{footer}</div>}
        </div>
        {visible && (
          <aside aria-label={title} className="gv-aside">
            <header>
              <FileTextOutlined />
              {title}
              <Button
                className="gv-end"
                type="text"
                aria-label={label}
                onClick={() => set(false)}
                icon={<CloseOutlined />}
              />
            </header>
            {details}
          </aside>
        )}
      </div>
    </>
  );
}
export function Blank({ children, action }) {
  return (
    <div className="gv-blank">
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={children}>
        {action}
      </Empty>
    </div>
  );
}
