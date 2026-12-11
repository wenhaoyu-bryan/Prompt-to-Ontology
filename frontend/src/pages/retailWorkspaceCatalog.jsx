import {
  Alert,
  Button,
  Card,
  Empty,
  Skeleton,
  Space,
  Table,
  Tabs,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { workspacePath, useRetailWorkspace } from "../providers/workspaceContext";
import { DateValue, StatusTag } from "./retailReturns";
import { DraftPolicyImpact, RuleCoverage } from "./retailReturnsPolicy";

const { Title, Text } = Typography;

export function RetailModelCatalog({ context }) {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");

  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={3}>{zh ? "本体管理器" : "Ontology Manager"}</Title>
          <Text type="secondary">
            {zh ? "在此维护对象类型、属性和关系定义。" : "Manage object types, properties, and relationships."}
          </Text>
        </div>
      </div>
      <section className="page-section" aria-label={zh ? "对象和关系定义" : "Object and relationship definitions"}>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={
            <Space orientation="vertical" size={4}>
              <Text strong>{zh ? "这个本体尚未绑定模型定义" : "This ontology has no bound model definitions"}</Text>
              <Text type="secondary">
                {zh
                  ? "可以查看判定涉及的来源记录和对象。编辑对象类型和关系需要先绑定本体模型。"
                  : "Source records and objects are available for the recorded decisions. Editing types and relationships requires a bound model."}
              </Text>
            </Space>
          }
        >
          <Space wrap>
            <Link to={workspacePath("/workspace/sources", context)}>{zh ? "查看数据源与映射" : "View sources and mappings"}</Link>
            <Link to={workspacePath("/objects", context)}>{zh ? "查看证据对象" : "Explore evidence objects"}</Link>
          </Space>
        </Empty>
      </section>
    </>
  );
}

export function RetailRulesWorkspace({ context }) {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const { capsule, loading, error, reload, scope } = useRetailWorkspace(context);
  const [params, setParams] = useSearchParams();

  const cases = capsule?.cases ?? [];
  const pinnedContext = capsule && scope === "decision" ? {
    ...context,
    snapshot_id: capsule.snapshot_id,
    evaluation_version: capsule.evaluation_version,
  } : context;
  const draftKey = [
    capsule?.snapshot_id,
    capsule?.evaluation_version,
    context.order_line_id,
    context.requested_at,
  ].join(":");

  const columns = [
    { title: zh ? "订单明细" : "Order line", dataIndex: "order_line_id", render: value => <Text code>{value}</Text> },
    { title: zh ? "适用政策" : "Applicable policy", dataIndex: "policy", render: value => <Text code>{value.policy_id}</Text> },
    { title: zh ? "判定结果" : "Decision", render: (_, decision) => <StatusTag decision={decision} zh={zh} /> },
    { title: zh ? "原始证据" : "Decision evidence", render: (_, decision) => <Link to={decision.web_path}>{zh ? "查看依据" : "View evidence"}</Link> },
  ];

  const loadState = loading ? <Skeleton active paragraph={{ rows: 2 }} /> : error != null ? (
    <Alert
      showIcon
      type="error"
      title={error === 409 || error === 410
        ? (zh ? "此链接的快照或判定版本不可用" : "The linked snapshot or evaluator version is unavailable")
        : (zh ? "无法加载此上下文的判定" : "Could not load this decision context")}
      action={error === 0 || error >= 500 ? (
        <Button size="small" onClick={reload}>{zh ? "重试" : "Retry"}</Button>
      ) : undefined}
    />
  ) : !cases.length ? (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={zh ? "该上下文没有可验证的判定" : "No decisions are available in this context"} />
  ) : null;

  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={3}>{zh ? "规则与验证" : "Rules and validation"}</Title>
          <Text type="secondary">
            {zh ? "查看规则来源，核对判定结果并预览政策变更。" : "Inspect rule sources, verify decisions, and preview policy changes."}
          </Text>
        </div>
        <Link to={workspacePath("/workspace/sources", pinnedContext)}>{zh ? "查看来源" : "View sources"}</Link>
      </div>
      <Tabs
        activeKey={params.get("tab") === "preview" ? "preview" : "rules"}
        onChange={(tab) => {
          const next = new URLSearchParams(params);
          if (tab === "preview") next.set("tab", tab);
          else next.delete("tab");
          setParams(next, { replace: true });
        }}
        items={[
          {
            key: "rules",
            label: zh ? "规则与验收题" : "Rules and acceptance cases",
            children: (
              <Space orientation="vertical" size={16} style={{ width: "100%" }}>
                {loadState || (
                  <Card size="small" title={zh ? "当前上下文的判定" : "Decisions in this context"}>
                    <Table
                      size="small"
                      rowKey="order_line_id"
                      pagination={false}
                      columns={columns}
                      dataSource={cases}
                      scroll={{ x: 450 }}
                    />
                  </Card>
                )}
                <Card size="small" title={zh ? "规则目录" : "Rule catalog"} styles={{ body: { padding: 0 } }}>
                  <RuleCoverage zh={zh} />
                </Card>
              </Space>
            ),
          },
          {
            key: "preview",
            label: zh ? "试算草稿" : "Preview policy draft",
            children: loadState || (
              <>
                <Text type="secondary">
                  {zh ? "使用此快照上的样例验收题试算草稿。" : "Preview the draft using the sample acceptance cases on this snapshot."}
                </Text>
                <DraftPolicyImpact key={draftKey} comparison={capsule} zh={zh} StatusTag={StatusTag} DateValue={DateValue} />
              </>
            ),
          },
        ]}
      />
    </>
  );
}
