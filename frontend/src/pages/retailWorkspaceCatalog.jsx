import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Skeleton,
  Space,
  Table,
  Tabs,
  Typography,
} from "antd";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router-dom";
import { hasRetailDecisionContext, useRetailOntology } from "../providers/retailOntology";
import { evidenceTypeLabel } from "./workspaceExplore";
import { workspacePath, useRetailWorkspace } from "../providers/workspaceContext";
import { DateValue, StatusTag } from "./retailReturns";
import { DraftPolicyImpact, RuleCoverage, useRuleCoverage } from "./retailReturnsPolicy";

const { Title, Text } = Typography;

export function RetailModelCatalog({ context }) {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");

  const pinned = hasRetailDecisionContext(context);
  const { data, loading, error, reload } = useRetailOntology(!pinned);
  const types = data?.types || [];

  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={3}>{zh ? "本体管理器" : "Ontology Manager"}</Title>
          <Text type="secondary">
            {zh ? "查看数据中已绑定的对象类型、属性和关系。" : "Inspect object types, fields, and relationships bound to the data."}
          </Text>
        </div>
        <Link to={workspacePath("/objects", context)}>{zh ? "查看对象" : "View objects"}</Link>
      </div>
      {pinned ? (
        <Alert showIcon type="info"
          title={zh ? "当前链接固定在一条判定上。" : "This link is scoped to one decision."}
          description={zh ? "可查看该判定的对象，或另行打开当前数据的模型。" : "View that decision’s objects or open the model for the current dataset separately."}
          action={<Link to={workspacePath("/schema", { ontology: context.ontology })}>{zh ? "查看当前模型" : "View current model"}</Link>} />
      ) : loading ? <Skeleton active /> : error != null ? (
        <Alert showIcon type="error" title={zh ? "无法读取模型。" : "The model could not be loaded."}
          action={<Button onClick={reload}>{zh ? "重试" : "Retry"}</Button>} />
      ) : (
        <Space orientation="vertical" size={16} style={{ width: "100%" }}>
          <Card size="small" title={zh ? "对象类型" : "Object types"} styles={{ body: { padding: 0 } }}>
            <Table size="small" rowKey="name" dataSource={types} pagination={false} columns={[
              { title: zh ? "类型" : "Type", dataIndex: "name", render: (name) => <Text strong>{evidenceTypeLabel(name, zh)}</Text> },
              { title: zh ? "实例" : "Instances", key: "count", render: (_, type) => type.records.length },
              { title: zh ? "数据源" : "Source", key: "source", responsive: ["sm"], render: (_, type) => <Text code>{type.source_file}</Text> },
            ]} expandable={{ expandedRowRender: (type) => (
              <Table size="small" rowKey="name" dataSource={type.fields} pagination={false} columns={[
                { title: zh ? "属性" : "Field", dataIndex: "name", render: (name) => <Text code>{name}</Text> },
                { title: zh ? "类型" : "Type", dataIndex: "type" },
                { title: zh ? "主键" : "Primary key", key: "key", render: (_, field) => field.name === type.id_field ? "✓" : null },
              ]} />
            ) }} />
          </Card>
          <Card size="small" title={zh ? "关系" : "Relationships"}>
            <ul style={{ margin: 0, paddingInlineStart: 20 }}>
              <li>{zh ? "订单包含订单明细" : "Orders contain order lines"}</li>
              <li>{zh ? "订单明细关联发货和签收事件" : "Order lines have shipment and delivery events"}</li>
              <li>{zh ? "订单关联下单时适用的政策版本" : "Orders link to the applicable policy version at purchase"}</li>
            </ul>
          </Card>
        </Space>
      )}
    </>
  );
}

export function RetailRulesWorkspace({ context }) {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const { capsule, loading, error, reload, scope } = useRetailWorkspace(context);
  const [params, setParams] = useSearchParams();
  const review = useRuleCoverage(capsule);

  const cases = capsule?.cases ?? [];
  const canPreview = Boolean(cases.length && review.coverage?.rules.length);
  const pinnedContext = capsule && scope === "decision" ? {
    ...context,
    snapshot_id: capsule.snapshot_id,
    evaluation_version: capsule.evaluation_version,
  } : context;
  const draftKey = [
    capsule?.snapshot_id,
    capsule?.evaluation_version,
    context.node_type,
    context.node,
    context.selection_at,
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
      title={error === 422 && scope === "selection"
        ? (zh ? "请输入不早于下单时间的 UTC 时间，并确认所选记录类型。" : "Check the record type and enter a UTC time on or after purchase.")
        : error === 404 && scope === "selection"
        ? (zh ? "当前快照中找不到此记录。" : "This record is not in the current snapshot.")
        : error === 409 || error === 410
        ? (zh ? "此链接的快照或判定版本不可用" : "The linked snapshot or evaluator version is unavailable")
        : (zh ? "无法加载此上下文的判定" : "Could not load this decision context")}
      action={error === 0 || error >= 500 ? (
        <Button size="small" onClick={reload}>{zh ? "重试" : "Retry"}</Button>
      ) : undefined}
    />
  ) : !cases.length && scope !== "selection" ? (
    <Link to="/returns">{zh ? "按订单明细查询退货资格" : "Check an order line"}</Link>
  ) : !cases.length && capsule?.requested_at ? (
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
        <Space wrap>
          {scope === "comparison" && cases.length > 0 && <Link to="/returns">{zh ? "对比判定" : "Compare decisions"}</Link>}
          <Link to={workspacePath("/workspace/sources", pinnedContext)}>{zh ? "查看来源" : "View sources"}</Link>
        </Space>
      </div>
      <Tabs
        activeKey={params.get("tab") === "preview" && canPreview ? "preview" : "rules"}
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
                {scope === "selection" && (capsule || error === 422) && (
                  <form key={draftKey} onSubmit={(event) => {
                    event.preventDefault();
                    const next = new URLSearchParams(params);
                    next.set("selection_at", new FormData(event.currentTarget).get("time").trim());
                    setParams(next);
                  }}>
                    <Space wrap>
                      <Text code>{context.node}</Text>
                      <label htmlFor="selection-time">{zh ? "申请时间（UTC）" : "Requested at (UTC)"}</label>
                      <Input id="selection-time" name="time" required defaultValue={context.selection_at || capsule?.requested_at || ""}
                        placeholder="2026-12-06T12:00:00Z" />
                      <Button htmlType="submit">{zh ? "查询退货资格" : "Check eligibility"}</Button>
                    </Space>
                  </form>
                )}
                {loadState || (cases.length > 0 && (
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
                ))}
                {capsule && <Card size="small" title={zh ? "规则目录" : "Rule catalog"} styles={{ body: { padding: 0 } }}>
                  <RuleCoverage zh={zh} review={review} />
                </Card>}
              </Space>
            ),
          },
          {
            key: "preview",
            disabled: !canPreview,
            label: zh ? "试算草稿" : "Preview policy draft",
            children: canPreview && (
              <>
                <Text type="secondary">
                  {zh ? "使用此快照上的验收题试算草稿。" : "Preview the draft using the acceptance cases on this snapshot."}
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
