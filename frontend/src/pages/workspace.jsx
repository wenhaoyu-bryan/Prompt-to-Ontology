import { useRef, useState } from "react";
import { Alert, Button, Empty, Form, Input, Modal, Space, Spin, Table, Tag, Typography } from "antd";
import { ApartmentOutlined, ArrowLeftOutlined, ArrowRightOutlined, DatabaseOutlined, PlusOutlined, SearchOutlined, CodeOutlined, FileTextOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useOutletContext, useSearchParams } from "react-router-dom";
import { hasRetailDecisionContext, useRetailOntology } from "../providers/retailOntology";
import { ontologyName, useOntologyCatalog } from "../providers/ontologyCatalog";
import {
  readWorkspaceContext, RETAIL_ONTOLOGY, useRetailWorkspace, workspacePath, workspaceReturnLocation,
} from "../providers/workspaceContext";

import { useWorkspaceRead } from "../providers/workspaceRuntime";
import "./decisionEvidence.css";
import "./workspaceCatalog.css";

const { Text, Title } = Typography;

function openOntology(ontology) {
  return workspacePath(ontology.kind === "retail" ? "/objects" : "/schema", { ontology: ontology.id });
}

function ontologyDescription(ontology, zh) {
  if (!zh) return ontology.description;
  if (ontology.kind === "retail") return "订单、履约事件、政策版本和判定规则";
  if (ontology.kind === "reference") return "产品、成分、营养信息和适用对象";
  return ontology.description;
}

export default function WorkspaceHome() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const navigate = useNavigate();
  const returnLocation = workspaceReturnLocation(useLocation());
  const { ontologies, loading, error, reload, create } = useOntologyCatalog();
  const [form] = Form.useForm();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const saveInFlight = useRef(false);
  const { shared, recentChecks } = useOutletContext();
  const packages = shared.data?.workspaces || [];
  const graphs = useWorkspaceRead("/runtime/graph-ontologies");
  const [filter, setFilter] = useState("");
  const native = graphs.data?.ontologies || [];
  const rows = [
    ...native.map(name => ({
      key: "native:" + name, name, kind: "native", description: zh ? "CLI 本体" : "CLI ontology",
      icon: <CodeOutlined />, changes: true,
    })),
    ...packages.map(entry => ({
      key: "package:" + entry.workspace, name: entry.workspace, kind: "package",
      description: entry.capability || (zh ? "共享业务包" : "Shared package"),
      icon: <DatabaseOutlined />, changes: entry.reviews_enabled, error: entry.error,
    })),
    ...ontologies.map(item => ({
      key: "catalog:" + item.id, name: ontologyName(item, zh), kind: item.kind,
      description: ontologyDescription(item, zh), path: openOntology(item),
      icon: item.kind === "draft" ? <FileTextOutlined /> : <ApartmentOutlined />,
    })),
  ].filter(row => [row.name, row.description].join(" ").toLowerCase().includes(filter.trim().toLowerCase()));
  const recent = recentChecks.filter(r => packages.some(e => e.workspace === r.workspace && !e.error));
  const createLabel = zh ? "新建本体" : "New ontology";

  function showCreate() {
    setSaveError(false);
    setOpen(true);
  }

  async function save({ name, description }) {
    if (saveInFlight.current) return;
    saveInFlight.current = true;
    setSaving(true);
    setSaveError(false);
    try {
      const ontology = await create({ name: name.trim(), description: description?.trim() ?? "" });
      form.resetFields();
      setOpen(false);
      navigate(openOntology(ontology));
    } catch {
      setSaveError(true);
    } finally {
      saveInFlight.current = false;
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={1}>{zh ? "本体工作区" : "Ontology workspace"}</Title>
          <Text type="secondary">{zh ? "管理本体模型、数据和规则。" : "Manage ontology models, data, and rules."}</Text>
        </div>
        <Space wrap>
          {returnLocation && <Link to={returnLocation}>
            <Space size={6}><ArrowLeftOutlined aria-hidden="true" />{zh ? "返回上次工作页" : "Return to previous view"}</Space>
          </Link>}
          <Button type="primary" icon={<PlusOutlined aria-hidden="true" />} onClick={showCreate} disabled={loading || error}>{createLabel}</Button>
        </Space>
      </div>
      {[
        [shared.error, shared.retry, zh ? "无法获取共享工作区" : "Shared workspaces unavailable"],
        [graphs.error, graphs.retry, zh ? "无法读取 CLI 本体" : "CLI ontologies unavailable"],
        [error, reload, zh ? "无法加载本体列表。" : "The ontology list could not be loaded."],
      ].map(([failed, retry, title]) => failed && <Alert key={title} type="warning" title={title}
        action={<Button onClick={retry}>{zh ? "重试" : "Retry"}</Button>} />)}
      <section className="ontology-directory">
        <div className="directory-toolbar">
          <h2>{zh ? "全部本体" : "All ontologies"} <span>{rows.length}</span></h2>
          <Space wrap>
            {packages.some(e => !e.error) && <Link to="/workspace/check">{zh ? "新查询" : "New query"}</Link>}
            <Input allowClear prefix={<SearchOutlined />} value={filter} onChange={e => setFilter(e.target.value)}
              aria-label={zh ? "搜索本体" : "Search ontologies"} placeholder={zh ? "搜索本体…" : "Search ontologies…"} />
          </Space>
        </div>
        <Spin spinning={Boolean(loading || shared.pending || graphs.pending)}>
          <div className="directory-table" role="table" aria-label={zh ? "本体列表" : "Ontologies"}>
            <div role="row" className="directory-head">
              <span role="columnheader">{zh ? "本体" : "Ontology"}</span>
              <span role="columnheader">{zh ? "状态" : "Status"}</span>
              <span role="columnheader">{zh ? "操作" : "Actions"}</span>
            </div>
            {rows.map(row => {
              const blocked = !row.path && native.includes(row.name) && packages.some(e => e.workspace === row.name);
              const destination = row.path || "/workspace/overview?" + new URLSearchParams({ workspace: row.name });
              const unavailable = row.error || blocked;
              const status = blocked ? (zh ? "CLI 名称冲突" : "CLI name conflict")
                : row.error === "approval_required" ? (zh ? "等待 CLI 审核" : "Awaiting CLI approval")
                : row.error ? (zh ? "不可用" : "Unavailable")
                : row.kind === "draft" ? (zh ? "设计中" : "In design")
                : row.kind === "package" ? (zh ? "已审核" : "Approved")
                : (zh ? "可浏览" : "Available");
              return <div role="row" className="directory-row" key={row.key}>
                <div role="rowheader" className="directory-title">
                  {row.icon}
                  <div>
                    <strong>{unavailable ? row.name : <Link to={destination}>{row.name}</Link>}</strong>
                    {row.description && <small>{row.description}</small>}
                  </div>
                </div>
                <span role="cell" className="directory-state">{status}</span>
                <div role="cell" className="directory-links">{!unavailable && <>
                  {row.changes && <Link to={destination + "&view=changes"}>{zh ? "变更" : "Changes"}</Link>}
                  <Link to={destination} aria-label={(row.path ? (zh ? "打开" : "Open ") : (zh ? "本体概览 " : "Overview of ")) + row.name}>
                    {row.path ? (zh ? "打开" : "Open") : (zh ? "概览" : "Overview")} <ArrowRightOutlined aria-hidden />
                  </Link>
                </>}</div>
              </div>;
            })}
          </div>
          {!rows.length && !loading && !shared.pending && !graphs.pending && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={filter.trim() ? (zh ? "没有匹配的本体" : "No matching ontologies") : (zh ? "还没有本体" : "No ontologies yet")} />}
        </Spin>
        {recent.length > 0 && <div className="shared-workspace-row">
          <small>{zh ? "本次会话查看过" : "Viewed this session"}</small>
          <Space wrap>{recent.map(r =>
            <Link key={r.path} to={r.path}>{r.workspace} · {r.subject} · <code>{r.snapshot}</code></Link>)}</Space>
        </div>}
      </section>
      <Modal title={createLabel} open={open} okText={zh ? "创建" : "Create"}
        cancelText={zh ? "取消" : "Cancel"} onOk={() => form.submit()} confirmLoading={saving}
        cancelButtonProps={{ disabled: saving }} closable={!saving} keyboard={!saving} mask={{ closable: false }}
        onCancel={() => { form.resetFields(); setOpen(false); }} destroyOnHidden>
        {saveError && <Alert showIcon type="error" style={{ marginBottom: 16 }}
          title={zh ? "无法创建本体，请重试。" : "The ontology could not be created. Try again."} />}
        <Form form={form} layout="vertical" onFinish={save} preserve={false} disabled={saving}>
          <Form.Item name="name" label={zh ? "本体名称" : "Ontology name"}
            rules={[{ required: true, whitespace: true, message: zh ? "请输入本体名称。" : "Enter an ontology name." }]}>
            <Input autoFocus maxLength={120} />
          </Form.Item>
          <Form.Item name="description" label={zh ? "描述（可选）" : "Description (optional)"}>
            <Input.TextArea rows={3} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

function RetailSources({ context, zh }) {
  return hasRetailDecisionContext(context)
    ? <RetailDecisionSources context={context} zh={zh} />
    : <RetailOntologySources context={context} zh={zh} />;
}

function RetailOntologySources({ context, zh }) {
  const { data, error, loading, reload } = useRetailOntology();
  return <>
    <div className="page-heading">
      <div>
        <Title level={1}>{zh ? "数据源与映射" : "Sources & mappings"}</Title>
        <Text type="secondary">{zh ? "当前快照中已绑定的来源和记录数。" : "Bound data sources and record counts in the current snapshot."}</Text>
      </div>
      <Link to={workspacePath("/objects", context)}>{zh ? "查看对象" : "View objects"}</Link>
    </div>
    {error != null ? <Alert type="error" showIcon title={zh ? "无法读取数据源。" : "Data sources could not be loaded."}
      action={<Button onClick={reload}>{zh ? "重试" : "Retry"}</Button>} /> : <>
      {data && <div className="workspace-toolbar"><Tag>{zh ? "映射版本" : "Mapping version"} {data.mapping_version}</Tag></div>}
      <Table size="small" rowKey="name" loading={loading} dataSource={data?.types || []} pagination={false}
        columns={[
          { title: zh ? "来源文件" : "Source file", dataIndex: "source_file", render: (file) => <Text code>{file}</Text> },
          { title: zh ? "对象类型" : "Object type", dataIndex: "name", responsive: ["sm"] },
          { title: zh ? "记录数" : "Records", key: "count", render: (_, type) => type.records.length },
        ]} />
    </>}
  </>;
}

function RetailDecisionSources({ context, zh }) {
  const { capsule, error, loading, reload } = useRetailWorkspace(context);
  const sources = new Map();
  for (const decision of capsule?.cases ?? []) {
    for (const reference of Object.values(decision.evidence)) {
      if (!reference) continue;
      if (!sources.has(reference.file)) sources.set(reference.file, new Set());
      sources.get(reference.file).add(reference.record_id);
    }
  }
  const rows = Array.from(sources, ([file, ids]) => ({ file, ids: [...ids] }));
  const currentContext = { ...context, ...capsule };
  const message = error === 409 || error === 410
    ? (zh ? "该历史输入已不可用。" : "The historical inputs are unavailable.")
    : error === 400 ? (zh ? "此链接缺少完整的判定参数。" : "This link is missing required decision parameters.")
      : (zh ? "无法加载来源记录。" : "Source records could not be loaded.");
  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={1}>{zh ? "数据源与映射" : "Sources & mappings"}</Title>
          <Text type="secondary">{zh ? "本条判定引用的来源记录。" : "Source records cited by this decision."}</Text>
        </div>
        {capsule && <Link to={workspacePath("/objects", currentContext)}><Space><DatabaseOutlined />{zh ? "查看对象" : "View objects"}</Space></Link>}
      </div>
      {loading ? <Spin /> : error !== null
        ? <Alert type="warning" showIcon title={message}
            action={error === 0 || error >= 500 ? <Button onClick={reload}>{zh ? "重试" : "Retry"}</Button> : null} />
        : <>
          <div className="workspace-toolbar">
            <Tag>{zh ? "映射版本" : "Mapping version"} {capsule?.mapping_version}</Tag>
            {capsule && <Tag>{capsule.cases[0]?.order_line_id}</Tag>}
          </div>
          <Table size="small" rowKey="file" dataSource={rows} pagination={false}
            columns={[
              { title: zh ? "来源文件" : "Source file", dataIndex: "file", render: (file) => <Text code>{file}</Text> },
              { title: zh ? "引用记录" : "Referenced records", dataIndex: "ids", render: (ids) =>
                <Space wrap>{ids.map((id) => <Text key={id} code>{id}</Text>)}</Space> },
            ]}
          />
        </>}
    </>
  );
}

export function WorkspaceSources() {
  const [params] = useSearchParams();
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const context = readWorkspaceContext(params);
  return context.ontology === RETAIL_ONTOLOGY
    ? <RetailSources context={context} zh={zh} />
    : <Empty description={zh ? "请先选择本体。" : "Select an ontology."}><Link to="/workspace">{zh ? "返回本体列表" : "Back to ontologies"}</Link></Empty>;
}
