import { useState } from "react";
import { Button } from "antd";
import { CheckOutlined } from "@ant-design/icons";

export default function CopyAction({ text, children, icon, zh }) {
  const [state, setState] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
      setTimeout(() => setState(""), 2400);
    } catch {
      setState("manual");
    }
  }
  return <div className="decision-copy">
    <Button type="text" size="small" onClick={copy} icon={state === "copied" ? <CheckOutlined /> : icon}>
      <span aria-live="polite">{state === "copied" ? (zh ? "已复制" : "Copied") : children}</span>
    </Button>
    {state === "manual" && <textarea readOnly onFocus={(event) => event.target.select()}
      aria-label={zh ? "手动复制" : "Copy manually"} value={text} />}
  </div>;
}
