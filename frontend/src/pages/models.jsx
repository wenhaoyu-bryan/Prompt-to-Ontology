import { Button } from "antd";
import { LinkOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import PageHeader from "../components/common/PageHeader";
import ModelConfiguration from "../components/models/ModelConfiguration";

export default function ModelsPage() {
  const { t, i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  return (
    <div>
      <PageHeader
        title={t("nav.agentModels")}
        subtitle={
          zh
            ? "在平台层管理模型连接，为辅助构建和图谱问答分别选择模型。"
            : "Model configuration for assisted build and graph query across the platform."
        }
        extra={
          <Button type="text" icon={<LinkOutlined />}
            href="https://github.com/wenhaoyu-bryan/Prompt-to-Ontology/blob/main/docs/retail-returns-mcp.md"
            target="_blank" rel="noreferrer">
            {zh ? "Coding Agent 接入指南" : "Coding Agent setup"}
          </Button>
        }
      />
      <ModelConfiguration />
    </div>
  );
}
