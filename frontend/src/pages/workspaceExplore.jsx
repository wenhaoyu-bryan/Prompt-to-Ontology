import { useMemo, useState } from 'react';
import { Alert, Button, Card, Descriptions, Drawer, Empty, Input, Space, Table, Tag, Typography } from 'antd';
import { BranchesOutlined, FilterOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { hasRetailDecisionContext, useRetailOntology } from '../providers/retailOntology';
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
  shipment: ['发货事件', 'Shipment event'],
  delivery: ['签收事件', 'Delivery event'],
  policy: ['适用政策（按下单时间选取）', 'Policy at purchase (derived)'],
};

export function evidenceTypeLabel(type, zh) {
  return typeLabels[type]?.[zh ? 0 : 1] || type;
}

function nodeKey(type, recordId) {
  return JSON.stringify([type, recordId]);
}

function putRelation(links, zh, relation, source, target) {
  if (!source || !target) return;
  const id = JSON.stringify([relation, source, target]);
  links.set(id, { id, source, target, relation, linkType: relationLabels[relation][zh ? 0 : 1] });
}

function projectEvidence(cases, zh) {
  const nodes = new Map();
  const links = new Map();
  cases.forEach(decision => {
    const addNode = (objectType, source, properties) => {
      if (!source) return null;
      const id = nodeKey(objectType, source.record_id);
      if (!nodes.has(id)) {
        nodes.set(id, {
          id, objectType, label: source.record_id, source, properties, decision,
        });
      }
      return id;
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
    putRelation(links, zh, 'contains', order, line);
    putRelation(links, zh, 'delivery', line, delivery);
    putRelation(links, zh, 'policy', order, policy);
  });
  return { nodes: [...nodes.values()], links: [...links.values()] };
}

function projectOntology(data, zh) {
  const nodes = new Map();
  const links = new Map();
  for (const type of data?.types ?? []) {
    for (const record of type.records) {
      const label = record[type.id_field];
      const id = nodeKey(type.name, label);
      const source = { file: type.source_file, record_id: label };
      const properties = Object.fromEntries(Object.entries(record).filter(([field]) => field !== type.id_field));
      nodes.set(id, { id, objectType: type.name, label, source, properties });
    }
  }

  for (const node of nodes.values()) {
    if (node.objectType === 'OrderLine') {
      const order = nodeKey('Order', node.properties.order_id);
      if (nodes.has(order)) putRelation(links, zh, 'contains', order, node.id);
    }
    if (node.objectType === 'FulfillmentEvent') {
      const line = nodeKey('OrderLine', node.properties.order_line_id);
      const relation = node.properties.event_type === 'delivered' ? 'delivery' : 'shipment';
      if (nodes.has(line)) putRelation(links, zh, relation, line, node.id);
    }
  }
  for (const [orderId, policyId] of Object.entries(data?.policy_at_purchase ?? {})) {
    const order = nodeKey('Order', orderId);
    const policy = nodeKey('PolicyVersion', policyId);
    if (nodes.has(order) && nodes.has(policy)) putRelation(links, zh, 'policy', order, policy);
  }
  return { nodes: [...nodes.values()], links: [...links.values()] };
}

export function useRetailBrowse(context, zh) {
  const hasDecision = hasRetailDecisionContext(context);
  const decision = useRetailWorkspace(context, hasDecision);
  const current = useRetailOntology(!hasDecision);
  const { loading, error, reload } = hasDecision ? decision : current;
  const graph = useMemo(() => hasDecision
    ? projectEvidence(decision.capsule?.cases ?? [], zh)
    : projectOntology(current.data, zh), [hasDecision, decision.capsule, current.data, zh]);
  return { graph, loading, error, reload, scope: hasDecision ? 'decision' : 'current' };
}

export function evidencePath(path, context, node, decision = node.decision) {
  return workspacePath(path, context, {
    ...(decision ? {
      snapshot_id: decision.snapshot_id,
      evaluation_version: decision.evaluation_version,
      order_line_id: decision.order_line_id,
      requested_at: decision.requested_at,
    } : {}),
    node: node.label,
    node_type: node.objectType,
  });
}

export function evidenceScope(scope, zh) {
  if (scope === 'decision') return zh ? '当前退货判定引用的对象' : 'Objects cited by this return decision';
  return zh ? '当前快照中的对象' : 'Objects in the current snapshot';
}

export function evidenceMissingObject(scope, zh) {
  return scope === 'decision'
    ? (zh ? '当前判定证据中没有此对象。' : 'This object is absent from the current decision evidence.')
    : (zh ? '当前快照中没有此对象。' : 'This object is absent from the current snapshot.');
}

export function evidenceError(error, scope, zh) {
  if (scope === 'current') return zh ? '无法加载当前快照。' : 'Could not load the current snapshot.';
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
  const { graph, loading, error, scope, reload } = useRetailBrowse(context, zh);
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
      title={evidenceMissingObject(scope, zh)} />}
    {error !== null && !loading ? <Alert type="error" showIcon title={evidenceError(error, scope, zh)} /> : (
      <Card styles={{ body: { padding: 0 } }}>
        <Table rowKey="id" size="small" loading={loading} dataSource={rows} columns={columns} pagination={false}
          locale={{ emptyText: <Empty description={zh ? '没有匹配的对象' : 'No matching objects'} /> }} />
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
