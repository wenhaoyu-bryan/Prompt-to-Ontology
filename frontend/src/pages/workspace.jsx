import { Alert, Button, Empty, Space, Spin, Table, Tag, Typography } from "antd";
import { ApartmentOutlined, ArrowLeftOutlined, ArrowRightOutlined, DatabaseOutlined, RocketOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import {
  readWorkspaceContext, RETAIL_ONTOLOGY, useRetailWorkspace, workspacePath, workspaceReturnLocation,
} from "../providers/workspaceContext";

const { Text, Title } = Typography;

export default function WorkspaceHome() {
  const { i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const returnLocation = workspaceReturnLocation(useLocation());
  const items = [
    {
      key: "returns", name: zh ? "退货政策" : "Return policies",
      description: zh ? "订单、签收记录和政策的判定证据" : "Decision evidence for orders, delivery records, and policies",
      to: workspacePath("/objects", { ontology: RETAIL_ONTOLOGY }),
      demo: "/returns",
    },
    {
      key: "pet-food", name: zh ? "Pet Food 参考本体" : "Pet Food reference",
      description: zh ? "现有对象类型、数据导入和图谱探索" : "Existing object types, data import, and graph exploration",
      to: "/schema",
    },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={1}>{zh ? "本体工作区" : "Ontology workspace"}</Title>
          <Text type="secondary">{zh ? "选择一个本体，查看定义、实例和规则依据。" : "Open an ontology to inspect its definitions, instances, and rule evidence."}</Text>
        </div>
        {returnLocation && <Link to={returnLocation}>
          <Space size={6}><ArrowLeftOutlined aria-hidden="true" />{zh ? "返回上次工作页" : "Return to previous view"}</Space>
        </Link>}
      </div>
      <section className="page-section" aria-labelledby="workspace-samples">
        <Title level={4} id="workspace-samples">{zh ? "可探索的样例" : "Reference ontologies"}</Title>
        <Table size="small" rowKey="key" dataSource={items} pagination={false}
          columns={[
            {
              title: zh ? "本体" : "Ontology",
              key: "name",
              render: (_, item) => <Space align="start"><ApartmentOutlined /><div>
                <Link to={item.to}><Text strong>{item.name}</Text></Link>
                <br /><Text type="secondary">{item.description}</Text>
              </div></Space>,
            },
            {
              key: "action",
              align: "right",
              render: (_, item) => <Space wrap>
                {item.demo && <Link to={item.demo}>{zh ? "查看判定演示" : "View decision demo"}</Link>}
                <Link to={item.to}>{zh ? "打开" : "Open"} <ArrowRightOutlined /></Link>
              </Space>,
            },
          ]}
        />
      </section>
      <Space className="workspace-toolbar" style={{ marginTop: 16 }}>
        <Link to="/demo-center"><RocketOutlined /> {zh ? "演示中心" : "Demo Center"}</Link>
      </Space>
    </>
  );
}

function RetailSources({ context, zh }) {
  const { capsule, error, loading, reload, scope } = useRetailWorkspace(context);
  const sources = new Map();
  for (const decision of capsule?.cases ?? []) {
    for (const reference of Object.values(decision.evidence)) {
      if (!reference) continue;
      if (!sources.has(reference.file)) sources.set(reference.file, new Set());
      sources.get(reference.file).add(reference.record_id);
    }
  }
  const rows = Array.from(sources, ([file, ids]) => ({ file, ids: [...ids] }));
  const currentContext = scope === "decision" ? { ...context, ...capsule } : context;
  const message = error === 409 || error === 410
    ? (zh ? "该历史输入已不可用。" : "The historical inputs are unavailable.")
    : error === 400 ? (zh ? "此链接缺少完整的判定参数。" : "This link is missing required decision parameters.")
      : (zh ? "无法加载来源记录。" : "Source records could not be loaded.");
  return (
    <>
      <div className="page-heading">
        <div>
          <Title level={1}>{zh ? "数据源与映射" : "Sources & mappings"}</Title>
          <Text type="secondary">{scope === "decision"
            ? (zh ? "本条判定引用的来源记录。" : "Source records cited by this decision.")
            : (zh ? "样例判定引用的来源记录。" : "Source records cited by the sample comparison.")}</Text>
        </div>
        {capsule && <Link to={workspacePath("/objects", currentContext)}><Space><DatabaseOutlined />{zh ? "查看对象" : "View objects"}</Space></Link>}
      </div>
      {loading ? <Spin /> : error !== null
        ? <Alert type="warning" showIcon title={message}
            action={error === 0 || error >= 500 ? <Button onClick={reload}>{zh ? "重试" : "Retry"}</Button> : null} />
        : <>
          <div className="workspace-toolbar">
            <Tag>{zh ? "映射版本" : "Mapping version"} {capsule?.mapping_version}</Tag>
            {scope === "decision" && <Tag>{capsule?.cases[0]?.order_line_id}</Tag>}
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
