import { useMemo, useState } from 'react';
import { Alert, Button, Card, Descriptions, Drawer, Empty, Input, Space, Table, Tag, Typography } from 'antd';
import { BranchesOutlined, FilterOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { useRetailWorkspace, workspacePath } from '../providers/workspaceContext';

const { Title, Text } = Typography;

export const EVIDENCE_TYPE_COLORS = {
  Order: '#5c70e8', OrderLine: '#159a88', FulfillmentEvent: '#3a9fc3', PolicyVersion: '#bc9853',
};

const typeLabels = {
  Order: ['订单', 'Order'],
  OrderLine: ['订单明细', 'Order line'],
  FulfillmentEvent: ['履约事件', 'Fulfillment event'],
  PolicyVersion: ['政策版本', 'Policy version'],
};

const relationLabels = {
  contains: ['包含明细', 'Contains line'],
  delivery: ['签收事件', 'Delivery event'],
  policy: ['适用政策（按下单时间选取）', 'Policy at purchase (derived)'],
};

export function evidenceTypeLabel(type, zh) {
  return typeLabels[type]?.[zh ? 0 : 1] || type;
}

export function projectEvidence(cases, zh) {
  const nodes = new Map();
  const links = new Map();
  cases.forEach(decision => {
    const addNode = (objectType, source, properties) => {
      if (!source) return null;
      const id = JSON.stringify([objectType, source.record_id]);
      if (!nodes.has(id)) {
        nodes.set(id, {
          id, objectType, label: source.record_id, source, properties, decision,
        });
      }
      return id;
    };
    const addLink = (relation, source, target) => {
      if (!source || !target) return;
      const id = JSON.stringify([relation, source, target]);
      links.set(id, { id, source, target, relation, linkType: relationLabels[relation][zh ? 0 : 1] });
    };

    const order = addNode('Order', decision.evidence.order, {
      ordered_at: decision.ordered_at,
    });
    const line = addNode('OrderLine', decision.evidence.order_line, {
      product_name: decision.product_name, sku: decision.sku, final_sale_at_purchase: decision.final_sale_at_purchase,
    });
    const delivery = addNode('FulfillmentEvent', decision.evidence.delivery, {
      event_type: 'delivered', event_at: decision.delivered_at,
    });
    const policy = addNode('PolicyVersion', decision.evidence.policy, {
      effective_from: decision.policy.effective_from,
      return_window_days: decision.policy.return_window_days,
      final_sale_excluded: decision.policy.final_sale_excluded,
    });
    addLink('contains', order, line);
    addLink('delivery', line, delivery);
    addLink('policy', order, policy);
  });
  return { nodes: [...nodes.values()], links: [...links.values()] };
}

export function evidencePath(path, context, node, decision = node.decision) {
  return workspacePath(path, context, {
    snapshot_id: decision.snapshot_id,
    evaluation_version: decision.evaluation_version,
    order_line_id: decision.order_line_id,
    requested_at: decision.requested_at,
    node: node.label,
    node_type: node.objectType,
  });
}

export function evidenceScope(scope, zh) {
  if (scope === 'decision') return zh ? '当前退货判定引用的对象' : 'Objects cited by this return decision';
  return zh ? '两单对比引用的对象' : 'Objects cited by the order comparison';
}

export function evidenceError(error, zh) {
  if (error === 400) return zh ? '此链接缺少读取快照所需的参数。' : 'This link is missing parameters needed to read the snapshot.';
  if (error === 404) return zh ? '此快照中找不到该订单明细。' : 'This order line was not found in the snapshot.';
  if (error === 409 || error === 410) return zh ? '此快照或判定版本已不可用。' : 'This snapshot or evaluation version is unavailable.';
  return zh ? '无法读取此工作区的判定证据。' : 'Decision evidence for this workspace could not be loaded.';
}

export function EvidenceProperties({ node, zh }) {
  return <Descriptions
    column={1}
    size="small"
    items={[
      { key: 'source', label: zh ? '来源文件' : 'Source file', children: <Text code>{node.source.file}</Text> },
      ...Object.entries(node.properties).map(([key, value]) => ({
        key, label: key, children: typeof value === 'boolean'
          ? (value ? (zh ? '是' : 'Yes') : (zh ? '否' : 'No'))
          : String(value ?? '—'),
      })),
    ]}
  />;
}

export function WorkspaceObjects({ context, nodeId, nodeType }) {
  const { t, i18n } = useTranslation();
  const zh = i18n.language.startsWith('zh');
  const navigate = useNavigate();
  const { capsule, loading, error, scope, reload } = useRetailWorkspace(context);
  const graph = useMemo(() => projectEvidence(capsule?.cases || [], zh), [capsule, zh]);
  const [type, setType] = useState(nodeType || '');
  const [query, setQuery] = useState('');
  const [selection, setSelection] = useState({ label: nodeId, objectType: nodeType });
  const selected = graph.nodes.find(node => node.label === selection?.label &&
    (!selection.objectType || node.objectType === selection.objectType));
  const selectedNodeIsMissing = !loading && error === null && nodeId && !graph.nodes.some(node =>
    node.label === nodeId && (!nodeType || node.objectType === nodeType));
  const types = [...new Set(graph.nodes.map(node => node.objectType))];
  const keyword = query.trim().toLowerCase();
  const rows = graph.nodes.filter(node => (!type || node.objectType === type) &&
    (!keyword || [node.label, ...Object.values(node.properties)].some(value => String(value).toLowerCase().includes(keyword))));
  const columns = [
    { title: t('common.id'), dataIndex: 'label', key: 'label', render: (_, node) => (
      <Button type="link" size="small" style={{ paddingInline: 0 }}
        onClick={() => setSelection(node)}>{node.label}</Button>
    ) },
    { title: t('common.type'), dataIndex: 'objectType', key: 'type', render: value => <Tag>{evidenceTypeLabel(value, zh)}</Tag> },
    { title: zh ? '来源文件' : 'Source file', key: 'source', responsive: ['md'], render: (_, node) => <Text code>{node.source.file}</Text> },
    { title: t('common.actions'), key: 'actions', render: (_, node) => (
      <Button type="text" size="small" icon={<BranchesOutlined />}
        onClick={() => navigate(evidencePath('/graph', context, node))}>{zh ? '查看图谱' : 'View graph'}</Button>
    ) },
  ];

  return <>
    <div className="page-heading">
      <div>
        <Title level={3}>{t('objects.title')}</Title>
        <Text type="secondary">{evidenceScope(scope, zh)}</Text>
      </div>
      <Button icon={<ReloadOutlined />} onClick={reload}>{t('common.refresh')}</Button>
    </div>
    <div className="workspace-toolbar">
      <FilterOutlined aria-hidden="true" />
      <Button type={!type ? 'primary' : 'text'} size="small" aria-pressed={!type}
        onClick={() => setType('')}>{zh ? '全部类型' : 'All types'}</Button>
      {types.map(item => <Button key={item} type={type === item ? 'primary' : 'text'} size="small"
        aria-pressed={type === item} onClick={() => setType(item)}>{evidenceTypeLabel(item, zh)}</Button>)}
      <Input value={query} onChange={event => setQuery(event.target.value)} allowClear prefix={<SearchOutlined />}
        size="small" style={{ width: 240, maxWidth: '100%' }}
        aria-label={t('objects.searchPlaceholder')} placeholder={t('objects.searchPlaceholder')} />
    </div>
    {selectedNodeIsMissing && <Alert showIcon type="warning" style={{ marginBottom: 16 }}
      title={zh ? '当前判定证据中没有此对象。' : 'This object is absent from the current decision evidence.'} />}
    {error !== null && !loading ? <Alert type="error" showIcon title={evidenceError(error, zh)} /> : (
      <Card styles={{ body: { padding: 0 } }}>
        <Table rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns} pagination={false}
          locale={{ emptyText: <Empty description={zh ? '当前证据中没有匹配对象' : 'No matching objects in this evidence'} /> }} />
      </Card>
    )}
    {selected && <Drawer title={<Space><span>{selected.label}</span><Tag>{evidenceTypeLabel(selected.objectType, zh)}</Tag></Space>}
      open onClose={() => setSelection(null)} size="min(480px, 100vw)"
      extra={<Button icon={<BranchesOutlined />}
        onClick={() => navigate(evidencePath('/graph', context, selected))}>{zh ? '查看图谱' : 'View graph'}</Button>}>
      <EvidenceProperties node={selected} zh={zh} />
      <Space wrap style={{ marginTop: 16 }}>
        <Button onClick={() => navigate(evidencePath('/rule-studio', context, selected))}>{zh ? '查看规则' : 'View rules'}</Button>
        <Button type="link" onClick={() => navigate(evidencePath('/schema', context, selected))}>{zh ? '查看模型' : 'View model'}</Button>
      </Space>
    </Drawer>}
  </>;
}
