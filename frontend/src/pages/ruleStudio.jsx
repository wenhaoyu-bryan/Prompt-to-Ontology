import React, { useEffect, useState, useCallback } from 'react';
import {
  Card,
  Table,
  Tag,
  Button,
  Checkbox,
  Drawer,
  Collapse,
  Row,
  Col,
  Select,
  InputNumber,
  Space,
  Typography,
  Alert,
  Spin,
  Divider,
  Descriptions,
  Result,
  Tooltip,
  theme,
} from 'antd';
import {
  ReloadOutlined,
  SafetyCertificateOutlined,
  ExperimentOutlined,
  EyeOutlined,
  PlayCircleOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  MinusCircleOutlined,
  QuestionCircleOutlined,
  ThunderboltOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons';
import SeverityLabel from '../components/common/SeverityLabel';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { api } from '../providers/dataProvider';
import { readWorkspaceContext, RETAIL_ONTOLOGY } from '../providers/workspaceContext';
import { RetailRulesWorkspace } from './retailWorkspaceCatalog';

const { Title, Text } = Typography;

const STATUS_ICONS = {
  triggered: <CloseCircleOutlined />,
  passed: <CheckCircleOutlined />,
  not_evaluable: <QuestionCircleOutlined />,
  not_applicable: <MinusCircleOutlined />,
};

export default function RuleStudioPage() {
  const [params] = useSearchParams();
  const context = readWorkspaceContext(params);
  return context.ontology === RETAIL_ONTOLOGY
    ? <RetailRulesWorkspace context={context} />
    : <ReferenceRuleStudioPage />;
}

function ReferenceRuleStudioPage() {
  const { t } = useTranslation();
  const { token } = theme.useToken();
  const [rules, setRules] = useState([]);
  const [summary, setSummary] = useState(null);
  const [byRule, setByRule] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  // Detail drawer state
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [ruleDetail, setRuleDetail] = useState(null);

  // Simulation state
  const [simRuleId, setSimRuleId] = useState(null);
  const [simFields, setSimFields] = useState({
    target_species: undefined,
    life_stage: undefined,
    protein_100g: undefined,
    fat_100g: undefined,
    phosphorus_100g: undefined,
    taurine_mg_kg: undefined,
  });
  const [simResult, setSimResult] = useState(null);
  const [simLoading, setSimLoading] = useState(false);
  const [simIngredients, setSimIngredients] = useState([]);
  const [simIngredientsComplete, setSimIngredientsComplete] = useState(false);
  const simCondition = rules.find((rule) => rule.id === simRuleId)?.condition_type;
  const simUsesIngredients = simCondition === 'ingredient_match' || simCondition === 'ingredient_absence';
  const simMissingInputs = [...(simResult?.missing_fields ?? []), ...(simResult?.missing_relations ?? [])];

  const loadAll = async () => {
    setLoading(true);
    setError(false);
    try {
      const [rulesRes, summaryRes] = await Promise.all([
        api.get('/rule-studio/rules').catch((err) => { console.warn('[RuleStudio] failed to load rules', err); return null; }),
        api.get('/rule-studio/evaluation-summary').catch((err) => { console.warn('[RuleStudio] failed to load evaluation summary', err); return null; }),
      ]);
      if (!rulesRes) {
        setError(true);
        return;
      }
      setRules(rulesRes.data?.rules || []);
      setSummary(summaryRes?.data?.summary ?? null);
      setByRule(summaryRes?.data?.by_rule ?? []);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  // Build coverage lookup by rule_id
  const coverageByRuleId = {};
  byRule.forEach((r) => {
    coverageByRuleId[r.rule_id] = r;
  });

  // ── Section A: Rule Overview columns ──
  const ruleColumns = [
    {
      title: t('ruleStudio.columns.ruleName'),
      dataIndex: 'name',
      key: 'name',
      width: 210,
      render: (text) => <Text strong>{text}</Text>,
    },
    {
      title: t('ruleStudio.columns.severity'),
      dataIndex: 'severity',
      key: 'severity',
      width: 100,
      render: (sev) => <SeverityLabel value={sev} />,
    },
    {
      title: t('ruleStudio.columns.targetType'),
      dataIndex: 'target_type',
      key: 'target_type',
      width: 140,
      render: (text) => <Text type="secondary">{text}</Text>,
    },
    {
      title: t('ruleStudio.columns.condition'),
      dataIndex: 'condition_type',
      key: 'condition_type',
      width: 140,
      ellipsis: true,
      render: (text, record) => (
        <Tooltip title={record.condition_desc}>
          <Text style={{ fontSize: 13 }} ellipsis>{text}</Text>
        </Tooltip>
      ),
    },
    {
      title: t('ruleStudio.columns.evidence'),
      dataIndex: 'generated_link_type',
      key: 'generated_link_type',
      width: 150,
      render: (text) => <Text code style={{ fontSize: 12 }}>{text || '-'}</Text>,
    },
    {
      title: t('ruleStudio.columns.coverage'),
      key: 'coverage',
      width: 164,
      render: (_, record) => {
        const counts = coverageByRuleId[record.id];
        const results = Object.keys(STATUS_ICONS).filter(key => counts?.[key] > 0);
        if (!results.length) return <Text type="secondary">—</Text>;
        return (
          <Space size={12} wrap>
            {results.map(key => {
              const label = t('ruleStudio.exampleStatus.' + key);
              return (
                <Tooltip key={key} title={label}>
                  <span className="rule-coverage-count" role="img" aria-label={label + ' ' + counts[key]}>
                    {STATUS_ICONS[key]} {counts[key]}
                  </span>
                </Tooltip>
              );
            })}
          </Space>
        );
      },
    },
    {
      title: t('ruleStudio.columns.actions'),
      key: 'actions',
      width: 160,
      render: (_, record) => (
        <Space size={2} wrap={false}>
          <Button
            size="small"
            type="link"
            icon={<EyeOutlined />}
            onClick={() => openDetail(record.id)}
            style={{ padding: '0 2px', fontSize: 12 }}
          >
            {t('ruleStudio.actions.viewDetail')}
          </Button>
          <Button
            size="small"
            type="link"
            icon={<ExperimentOutlined />}
            onClick={() => {
              setSimRuleId(record.id);
              setSimResult(null);
              setTimeout(() => {
                document.getElementById('rule-sim-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
              }, 100);
            }}
            style={{ padding: '0 2px', fontSize: 12 }}
          >
            {t('ruleStudio.actions.simulate')}
          </Button>
        </Space>
      ),
    },
  ];

  // ── Section C: Rule Detail Drawer ──
  const openDetail = async (ruleId) => {
    setDrawerOpen(true);
    setDetailLoading(true);
    setRuleDetail(null);
    try {
      const res = await api.get(`/rule-studio/rules/${ruleId}`);
      setRuleDetail(res.data);
    } catch (err) {
      console.warn('[RuleStudio] failed to load rule detail', err);
      setRuleDetail(null);
    } finally {
      setDetailLoading(false);
    }
  };

  const renderExampleCollapse = () => {
    if (!ruleDetail?.examples) return null;
    const { examples } = ruleDetail;
    const panels = [];

    if (examples.triggered) {
      panels.push({
        key: 'triggered',
        label: (
          <Space size={6}>
            <Tag icon={STATUS_ICONS.triggered}>{t('ruleStudio.exampleStatus.triggered')}</Tag>
            <Text type="secondary" style={{ fontSize: 12 }}>{t('ruleStudio.examples.triggeredDesc')}</Text>
          </Space>
        ),
        children: (
          <Descriptions size="small" column={1} bordered>
            {examples.triggered.product_name && (
              <Descriptions.Item label={t('ruleStudio.detail.product')}>{examples.triggered.product_name}</Descriptions.Item>
            )}
            {examples.triggered.reason && (
              <Descriptions.Item label={t('ruleStudio.detail.reason')}>{examples.triggered.reason}</Descriptions.Item>
            )}
            {examples.triggered.evidence && (
              <Descriptions.Item label={t('ruleStudio.detail.evidence')}>
                <Text code style={{ fontSize: 12 }}>{JSON.stringify(examples.triggered.evidence)}</Text>
              </Descriptions.Item>
            )}
          </Descriptions>
        ),
      });
    }
    if (examples.passed) {
      panels.push({
        key: 'passed',
        label: (
          <Space size={6}>
            <Tag icon={STATUS_ICONS.passed}>{t('ruleStudio.exampleStatus.passed')}</Tag>
            <Text type="secondary" style={{ fontSize: 12 }}>{t('ruleStudio.examples.passedDesc')}</Text>
          </Space>
        ),
        children: (
          <Descriptions size="small" column={1} bordered>
            {examples.passed.product_name && (
              <Descriptions.Item label={t('ruleStudio.detail.product')}>{examples.passed.product_name}</Descriptions.Item>
            )}
            {examples.passed.reason && (
              <Descriptions.Item label={t('ruleStudio.detail.reason')}>{examples.passed.reason}</Descriptions.Item>
            )}
          </Descriptions>
        ),
      });
    }
    if (examples.not_evaluable) {
      panels.push({
        key: 'not_evaluable',
        label: (
          <Space size={6}>
            <Tag icon={STATUS_ICONS.not_evaluable}>{t('ruleStudio.exampleStatus.not_evaluable')}</Tag>
            <Text type="secondary" style={{ fontSize: 12 }}>{t('ruleStudio.examples.notEvaluableDesc')}</Text>
          </Space>
        ),
        children: (
          <Descriptions size="small" column={1} bordered>
            {examples.not_evaluable.product_name && (
              <Descriptions.Item label={t('ruleStudio.detail.product')}>{examples.not_evaluable.product_name}</Descriptions.Item>
            )}
            {examples.not_evaluable.reason && (
              <Descriptions.Item label={t('ruleStudio.detail.reason')}>{examples.not_evaluable.reason}</Descriptions.Item>
            )}
          </Descriptions>
        ),
      });
    }
    if (examples.not_applicable) {
      panels.push({
        key: 'not_applicable',
        label: (
          <Space size={6}>
            <Tag icon={STATUS_ICONS.not_applicable}>{t('ruleStudio.exampleStatus.not_applicable')}</Tag>
            <Text type="secondary" style={{ fontSize: 12 }}>{t('ruleStudio.examples.notApplicableDesc')}</Text>
          </Space>
        ),
        children: (
          <Descriptions size="small" column={1} bordered>
            {examples.not_applicable.product_name && (
              <Descriptions.Item label={t('ruleStudio.detail.product')}>{examples.not_applicable.product_name}</Descriptions.Item>
            )}
            {examples.not_applicable.reason && (
              <Descriptions.Item label={t('ruleStudio.detail.reason')}>{examples.not_applicable.reason}</Descriptions.Item>
            )}
          </Descriptions>
        ),
      });
    }

    if (panels.length === 0) return null;
    return <Collapse items={panels} defaultActiveKey={['triggered']} />;
  };

  // ── Section D: Simulation ──
  const handleSimulate = async () => {
    if (!simRuleId) return;
    setSimLoading(true);
    setSimResult(null);
    try {
      const payload = { rule_id: simRuleId, properties: {} };
      // Only include fields with values
      Object.entries(simFields).forEach(([key, val]) => {
        if (val !== undefined && val !== null && val !== '') {
          payload.properties[key] = val;
        }
      });
      if (simUsesIngredients) {
        payload.ingredient_names = simIngredients;
        payload.ingredients_complete = simIngredientsComplete;
      }
      const res = await api.post('/rule-studio/simulate', payload);
      setSimResult(res.data);
    } catch (err) {
      console.warn('[RuleStudio] simulation failed', err);
      setSimResult(null);
    } finally {
      setSimLoading(false);
    }
  };

  const updateSimField = (key, value) => {
    setSimFields((prev) => ({ ...prev, [key]: value }));
  };

  // ── Loading / Error states ──
  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: '60vh' }}>
        <Spin size="large" />
      </div>
    );
  }

  if (error) {
    return (
      <Result
        status="warning"
        title={t('common.loadFailed')}
        extra={
          <Button type="primary" icon={<ReloadOutlined />} onClick={loadAll}>
            {t('common.retry')}
          </Button>
        }
      />
    );
  }

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div className="page-heading">
        <div>
          <Title level={3} style={{ margin: 0 }}>{t('ruleStudio.title')}</Title>
          <Text type="secondary">{t('ruleStudio.subtitle')}</Text>
        </div>
      </div>

      {/* Section A: Rule Overview */}
      <Card
        title={
          <>
            <ThunderboltOutlined /> {t('ruleStudio.sectionA.title')}
          </>
        }
        size="small"
        extra={
          <Text type="secondary" style={{ fontSize: 12 }}>
            {t('ruleStudio.sectionA.totalRules', { count: rules.length })}
          </Text>
        }
      >
        <Table
          dataSource={rules}
          columns={ruleColumns}
          rowKey="id"
          size="small"
          pagination={{ pageSize: 10, showSizeChanger: true }}
          scroll={{ x: 1080 }}
        />
      </Card>

      {/* Section B: Rule Coverage */}
      <Card
        title={
          <>
            <CheckCircleOutlined /> {t('ruleStudio.sectionB.title')}
          </>
        }
        size="small"
      >
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          <div className="stat-strip rule-summary">
            {Object.entries(STATUS_ICONS).map(([key, icon]) => (
              <div className="stat-item" key={key}>
                <Text type="secondary">{icon} {t('ruleStudio.exampleStatus.' + key)}</Text>
                <strong>{summary?.[key] ?? '—'}</strong>
              </div>
            ))}
          </div>

          {/* Per-rule coverage table */}
          <Table
            dataSource={byRule}
            rowKey="rule_id"
            size="small"
            pagination={false}
            scroll={{ x: 700 }}
            columns={[
              {
                title: t('ruleStudio.columns.ruleName'),
                dataIndex: 'rule_name',
                key: 'rule_name',
                render: (text) => <Text strong>{text}</Text>,
              },
              {
                title: t('ruleStudio.columns.severity'),
                dataIndex: 'severity',
                key: 'severity',
                width: 100,
                render: (sev) => <SeverityLabel value={sev} />,
              },
              {
                title: t('ruleStudio.coverage.triggered'),
                dataIndex: 'triggered',
                key: 'triggered',
                width: 100,
                align: 'center',
                render: value => <Text type={value ? undefined : 'secondary'}>{value ?? '—'}</Text>,
              },
              {
                title: t('ruleStudio.coverage.passed'),
                dataIndex: 'passed',
                key: 'passed',
                width: 100,
                align: 'center',
                render: value => <Text type={value ? undefined : 'secondary'}>{value ?? '—'}</Text>,
              },
              {
                title: t('ruleStudio.coverage.notEvaluable'),
                dataIndex: 'not_evaluable',
                key: 'not_evaluable',
                width: 120,
                align: 'center',
                render: value => <Text type={value ? undefined : 'secondary'}>{value ?? '—'}</Text>,
              },
              {
                title: t('ruleStudio.coverage.notApplicable'),
                dataIndex: 'not_applicable',
                key: 'not_applicable',
                width: 120,
                align: 'center',
                render: (v) => <Text type="secondary">{v ?? '—'}</Text>,
              },
            ]}
          />
        </Space>
      </Card>

      {/* Section C: Rule Detail Drawer */}
      <Drawer
        title={
          ruleDetail?.rule ? (
            <Space>
              <SafetyCertificateOutlined />
              <span>{ruleDetail.rule.name}</span>
              <SeverityLabel value={ruleDetail.rule.severity} />
            </Space>
          ) : (
            t('ruleStudio.detail.title')
          )
        }
        open={drawerOpen}
        onClose={() => {
          setDrawerOpen(false);
          setRuleDetail(null);
        }}
        width={640}
        destroyOnClose
      >
        {detailLoading ? (
          <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}>
            <Spin size="large" />
          </div>
        ) : ruleDetail ? (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            {/* Basic info */}
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label={t('ruleStudio.detail.description')}>
                {ruleDetail.rule?.description || '-'}
              </Descriptions.Item>
              <Descriptions.Item label={t('ruleStudio.columns.targetType')}>
                <Tag>{ruleDetail.rule?.target_type}</Tag>
              </Descriptions.Item>
              <Descriptions.Item label={t('ruleStudio.columns.condition')}>
                {ruleDetail.rule?.condition_type} — {ruleDetail.rule?.condition_desc}
              </Descriptions.Item>
              <Descriptions.Item label={t('ruleStudio.columns.evidence')}>
                <Text code style={{ fontSize: 12 }}>{ruleDetail.rule?.generated_link_type || '-'}</Text>
              </Descriptions.Item>
            </Descriptions>

            {/* Plain-language explanation */}
            {ruleDetail.logic_explanation && (
              <>
                <Divider style={{ margin: '8px 0' }} />
                <Title level={5}>{t('ruleStudio.detail.explanation')}</Title>
                {ruleDetail.logic_explanation.plain_english && (
                  <p className="workspace-note">
                    <strong>{t('ruleStudio.detail.plainEnglish')}</strong>
                    {ruleDetail.logic_explanation.plain_english}
                  </p>
                )}
                {ruleDetail.logic_explanation.plain_chinese && (
                  <p className="workspace-note">
                    <strong>{t('ruleStudio.detail.plainChinese')}</strong>
                    {ruleDetail.logic_explanation.plain_chinese}
                  </p>
                )}
                <Descriptions column={1} size="small" bordered>
                  {ruleDetail.logic_explanation.required_fields && (
                    <Descriptions.Item label={t('ruleStudio.detail.requiredFields')}>
                      <Space size={4} wrap>
                        {(Array.isArray(ruleDetail.logic_explanation.required_fields)
                          ? ruleDetail.logic_explanation.required_fields
                          : [ruleDetail.logic_explanation.required_fields]
                        ).map((f) => (
                          <Tag key={f}>{f}</Tag>
                        ))}
                      </Space>
                    </Descriptions.Item>
                  )}
                  {ruleDetail.logic_explanation.applicability && (
                    <Descriptions.Item label={t('ruleStudio.detail.applicability')}>
                      {ruleDetail.logic_explanation.applicability}
                    </Descriptions.Item>
                  )}
                  {ruleDetail.logic_explanation.trigger_condition && (
                    <Descriptions.Item label={t('ruleStudio.detail.triggerCondition')}>
                      {ruleDetail.logic_explanation.trigger_condition}
                    </Descriptions.Item>
                  )}
                  {ruleDetail.logic_explanation.pass_condition && (
                    <Descriptions.Item label={t('ruleStudio.detail.passCondition')}>
                      {ruleDetail.logic_explanation.pass_condition}
                    </Descriptions.Item>
                  )}
                  {ruleDetail.logic_explanation.not_evaluable_reason && (
                    <Descriptions.Item label={t('ruleStudio.detail.notEvaluableReason')}>
                      {ruleDetail.logic_explanation.not_evaluable_reason}
                    </Descriptions.Item>
                  )}
                </Descriptions>
              </>
            )}

            {/* Examples */}
            {ruleDetail.examples && (
              <>
                <Divider style={{ margin: '8px 0' }} />
                <Title level={5}>{t('ruleStudio.detail.examples')}</Title>
                {renderExampleCollapse()}
              </>
            )}
          </Space>
        ) : (
          <Alert type="error" message={t('common.loadFailed')} />
        )}
      </Drawer>

      {/* Section D: Rule Simulation Panel */}
      <Card
        id="rule-sim-panel"
        title={
          <>
            <ExperimentOutlined /> {t('ruleStudio.sectionD.title')}
          </>
        }
        size="small"
      >
        <Row gutter={[24, 16]}>
          {/* Input form */}
          <Col xs={24} md={10}>
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <div>
                <Text strong style={{ display: 'block', marginBottom: 4 }}>
                  {t('ruleStudio.simulation.selectRule')}
                </Text>
                <Select
                  style={{ width: '100%' }}
                  placeholder={t('ruleStudio.simulation.selectRulePlaceholder')}
                  value={simRuleId}
                  onChange={(val) => {
                    setSimRuleId(val);
                    setSimResult(null);
                  }}
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  options={rules.map((r) => ({
                    value: r.id,
                    label: `${r.name} (${t('ruleStudio.severity.' + r.severity, r.severity)})`,
                  }))}
                />
              </div>

              <Divider style={{ margin: '4px 0' }} orientation="left">
                <Text type="secondary" style={{ fontSize: 12 }}>{t('ruleStudio.simulation.inputFields')}</Text>
              </Divider>

              <Row gutter={[8, 8]}>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.species')}
                  </Text>
                  <Select
                    style={{ width: '100%' }}
                    placeholder={t('ruleStudio.simulation.selectPlaceholder')}
                    value={simFields.target_species}
                    onChange={(val) => updateSimField('target_species', val)}
                    allowClear
                    options={[
                      { value: 'cat', label: t('ruleStudio.simulation.speciesCat', 'Cat') },
                      { value: 'dog', label: t('ruleStudio.simulation.speciesDog', 'Dog') },
                    ]}
                    size="small"
                  />
                </Col>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.lifeStage')}
                  </Text>
                  <Select
                    style={{ width: '100%' }}
                    placeholder={t('ruleStudio.simulation.selectPlaceholder')}
                    value={simFields.life_stage}
                    onChange={(val) => updateSimField('life_stage', val)}
                    allowClear
                    options={[
                      { value: 'kitten', label: t('ruleStudio.simulation.lifeStageKitten', 'Kitten') },
                      { value: 'adult', label: t('ruleStudio.simulation.lifeStageAdult', 'Adult') },
                      { value: 'senior', label: t('ruleStudio.simulation.lifeStageSenior', 'Senior') },
                    ]}
                    size="small"
                  />
                </Col>
              </Row>

              <Row gutter={[8, 8]}>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.protein')}
                  </Text>
                  <InputNumber
                    style={{ width: '100%' }}
                    placeholder="g/100g"
                    value={simFields.protein_100g}
                    onChange={(val) => updateSimField('protein_100g', val)}
                    min={0}
                    max={100}
                    step={0.1}
                    size="small"
                    addonAfter="g/100g"
                  />
                </Col>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.fat')}
                  </Text>
                  <InputNumber
                    style={{ width: '100%' }}
                    placeholder="g/100g"
                    value={simFields.fat_100g}
                    onChange={(val) => updateSimField('fat_100g', val)}
                    min={0}
                    max={100}
                    step={0.1}
                    size="small"
                    addonAfter="g/100g"
                  />
                </Col>
              </Row>

              <Row gutter={[8, 8]}>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.phosphorus')}
                  </Text>
                  <InputNumber
                    style={{ width: '100%' }}
                    placeholder="%"
                    value={simFields.phosphorus_100g}
                    onChange={(val) => updateSimField('phosphorus_100g', val)}
                    min={0}
                    max={100}
                    step={0.01}
                    size="small"
                    addonAfter="%"
                  />
                </Col>
                <Col span={12}>
                  <Text style={{ fontSize: 12, display: 'block', marginBottom: 2 }}>
                    {t('ruleStudio.simulation.taurine')}
                  </Text>
                  <InputNumber
                    style={{ width: '100%' }}
                    placeholder="mg/kg"
                    value={simFields.taurine_mg_kg}
                    onChange={(val) => updateSimField('taurine_mg_kg', val)}
                    min={0}
                    step={1}
                    size="small"
                    addonAfter="mg/kg"
                  />
                </Col>
              </Row>

              {simUsesIngredients && (
                <Space orientation="vertical" style={{ width: '100%' }}>
                  <Select
                    aria-label={t('ruleStudio.simulation.ingredients')}
                    mode="tags"
                    tokenSeparators={[',', '，']}
                    style={{ width: '100%' }}
                    placeholder={t('ruleStudio.simulation.ingredients')}
                    value={simIngredients}
                    onChange={(names) => {
                      setSimIngredients(names);
                      setSimIngredientsComplete(false);
                      setSimResult(null);
                    }}
                  />
                  <Checkbox
                    checked={simIngredientsComplete}
                    onChange={(event) => {
                      setSimIngredientsComplete(event.target.checked);
                      setSimResult(null);
                    }}
                  >
                    {t('ruleStudio.simulation.ingredientsComplete')}
                  </Checkbox>
                </Space>
              )}

              <Button
                type="primary"
                icon={<PlayCircleOutlined />}
                onClick={handleSimulate}
                loading={simLoading}
                disabled={!simRuleId}
                block
              >
                {t('ruleStudio.simulation.run')}
              </Button>
            </Space>
          </Col>

          {/* Output section */}
          <Col xs={24} md={14}>
            {simResult ? (
              <Card
                size="small"
                title={
                  <Space>
                    {STATUS_ICONS[simResult.status] || <InfoCircleOutlined />}
                    <span>{t('ruleStudio.simulation.resultTitle')}</span>
                  </Space>
                }
                style={{ borderColor: token.colorBorderSecondary }}
              >
                <Space direction="vertical" size={12} style={{ width: '100%' }}>
                  <Row gutter={[16, 8]}>
                    <Col span={8}>
                      <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                        {t('ruleStudio.simulation.outputStatus')}
                      </Text>
                      <Tag
                        icon={STATUS_ICONS[simResult.status]}
                        style={{ fontSize: 13, padding: '2px 10px' }}
                      >
                        {t(`ruleStudio.exampleStatus.${simResult.status}`, simResult.status)}
                      </Tag>
                    </Col>
                    <Col span={8}>
                      <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                        {t('ruleStudio.simulation.outputSeverity')}
                      </Text>
                      <SeverityLabel value={simResult.severity} />
                    </Col>
                    <Col span={8}>
                      <Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                        {t('ruleStudio.simulation.outputEvidence')}
                      </Text>
                      <Tag>
                        {simResult.would_generate_evidence
                          ? t('ruleStudio.simulation.yes')
                          : t('ruleStudio.simulation.no')}
                      </Tag>
                    </Col>
                  </Row>

                  {simResult.reason && (
                    <Alert
                      type={simResult.status === 'triggered' ? 'error' : simResult.status === 'passed' ? 'success' : 'warning'}
                      message={t('ruleStudio.simulation.outputReason')}
                      description={simResult.reason}
                      showIcon
                    />
                  )}

                  {simResult.generated_link_type && (
                    <Descriptions size="small" column={1} bordered>
                      <Descriptions.Item label={t('ruleStudio.simulation.outputLinkType')}>
                        <Text code>{simResult.generated_link_type}</Text>
                      </Descriptions.Item>
                    </Descriptions>
                  )}

                  <Row gutter={16}>
                    {simResult.input_fields && Object.keys(simResult.input_fields).length > 0 && (
                      <Col span={simMissingInputs.length > 0 ? 12 : 24}>
                        <Text strong style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                          {t('ruleStudio.simulation.inputFieldsUsed')}
                        </Text>
                        <Space size={4} wrap>
                          {Object.entries(simResult.input_fields).map(([key, val]) => (
                            <Tag key={key} style={{ fontSize: 12 }}>
                              {key}: {String(val)}
                            </Tag>
                          ))}
                        </Space>
                      </Col>
                    )}
                    {simMissingInputs.length > 0 && (
                      <Col span={simResult.input_fields && Object.keys(simResult.input_fields).length > 0 ? 12 : 24}>
                        <Text strong style={{ fontSize: 12, display: 'block', marginBottom: 4 }}>
                          {t('ruleStudio.simulation.missingFields')}
                        </Text>
                        <Space size={4} wrap>
                          {simMissingInputs.map((f) => (
                            <Tag key={f} style={{ fontSize: 12 }}>
                              {f}
                            </Tag>
                          ))}
                        </Space>
                      </Col>
                    )}
                  </Row>
                </Space>
              </Card>
            ) : (
              <div
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  padding: '40px 20px',
                  borderRadius: 8,
                  border: `1px dashed ${token.colorBorderSecondary}`,
                  minHeight: 200,
                }}
              >
                <ExperimentOutlined style={{ fontSize: 32, opacity: 0.2, marginBottom: 12 }} />
                <Text type="secondary" style={{ fontSize: 13 }}>
                  {t('ruleStudio.simulation.placeholder')}
                </Text>
              </div>
            )}
          </Col>
        </Row>
      </Card>
    </Space>
  );
}
