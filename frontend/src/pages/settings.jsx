import { useState, useEffect, useCallback } from 'react';
import { Card, Row, Col, Typography, Space, Radio, Divider, Tag, Descriptions, List, Button, Modal, message, Statistic, Spin, theme } from 'antd';
import {
  BulbOutlined,
  GlobalOutlined,
  BgColorsOutlined,
  InfoCircleOutlined,
  SafetyOutlined,
  KeyOutlined,
  ApiOutlined,
  DeleteOutlined,
  ExclamationCircleOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  ExperimentOutlined,
  SunOutlined,
  MoonOutlined,
  CheckOutlined,
} from '@ant-design/icons';
import { useTranslation } from 'react-i18next';
import { useThemeContext } from '../providers/ThemeProvider';
import { api } from '../providers/dataProvider';
import frontendPackage from '../../package.json';

const { Title, Text, Link } = Typography;

const COLOR_OPTIONS = [
  { key: 'indigo', labelKey: 'settings.colorIndigo', color: '#5667D8' },
  { key: 'blue',   labelKey: 'settings.colorBlue',   color: '#2869D8' },
  { key: 'cyan',   labelKey: 'settings.colorCyan',   color: '#158A9A' },
  { key: 'green',  labelKey: 'settings.colorGreen',  color: '#28845C' },
  { key: 'purple', labelKey: 'settings.colorPurple', color: '#7655C7' },
  { key: 'orange', labelKey: 'settings.colorOrange', color: '#C47A2B' },
];

const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api';

export default function SettingsPage() {
  const { t, i18n } = useTranslation();
  const { token } = theme.useToken();
  const { mode, setMode, color, setColor } = useThemeContext();
  const [demoState, setDemoState] = useState(null);
  const [demoLoading, setDemoLoading] = useState(false);

  const loadDemoState = useCallback(async () => {
    try {
      const { data } = await api.get('/demo/state');
      setDemoState(data);
    } catch (err) { console.warn('[Settings] failed to load demo state', err); }
  }, []);

  useEffect(() => { loadDemoState(); }, [loadDemoState]);

  const handleDemoReset = (resetMode) => {
    if (demoState?.reset_enabled !== true) return;
    const msg = resetMode === 'seeded'
      ? t('settings.demoResetSeededConfirm')
      : t('settings.demoResetCleanConfirm');
    Modal.confirm({
      title: t('settings.demoResetTitle', { mode: resetMode }),
      icon: <ExclamationCircleOutlined />,
      content: msg,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      onOk: async () => {
        setDemoLoading(true);
        try {
          await api.post('/demo/reset', { mode: resetMode, confirm: true });
          message.success(t('settings.demoResetSuccess'));
          await loadDemoState();
        } catch (e) {
          message.error(e?.response?.data?.detail || t('settings.demoResetFailed'));
        } finally {
          setDemoLoading(false);
        }
      },
    });
  };

  const handleResetDemo = () => {
    Modal.confirm({
      title: t('settings.resetConfirmTitle'),
      icon: <ExclamationCircleOutlined />,
      content: t('settings.resetConfirmDesc'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: () => {
        localStorage.removeItem('pto-auth');
        localStorage.removeItem('pto-theme-mode');
        localStorage.removeItem('pto-theme-color');
        localStorage.removeItem('pto-lang');
        message.success(t('settings.resetSuccess'));
        setTimeout(() => window.location.reload(), 500);
      },
    });
  };

  return (
    <Space direction="vertical" size={24} style={{ width: '100%', maxWidth: 720 }}>
      <div>
        <Title level={3} style={{ margin: 0 }}>{t('settings.title')}</Title>
        <Text type="secondary">{t('settings.subtitle')}</Text>
      </div>

      {/* Theme */}
      <Card title={<><BulbOutlined /> {t('settings.theme')}</>}>
        <div className="theme-mode-options" role="group" aria-label={t('settings.theme')}>
          {['light', 'dark'].map(option => (
            <button
              key={option}
              type="button"
              className={`theme-mode-option ${mode === option ? 'is-active' : ''}`}
              aria-pressed={mode === option}
              onClick={() => setMode(option)}
            >
              <span className={`theme-mode-preview theme-mode-preview-${option}`} aria-hidden="true">
                <span className="theme-mode-preview-rail" />
                <span className="theme-mode-preview-content">
                  <span className="theme-mode-preview-heading" />
                  <span className="theme-mode-preview-card" />
                </span>
              </span>
              <span className="theme-mode-option-label">
                {option === 'light' ? <SunOutlined /> : <MoonOutlined />}
                {t(option === 'light' ? 'settings.lightMode' : 'settings.darkMode')}
                {mode === option && <CheckOutlined className="theme-mode-selected" />}
              </span>
            </button>
          ))}
        </div>
      </Card>

      {/* Primary Color */}
      <Card title={<><BgColorsOutlined /> {t('settings.primaryColor')}</>}>
        <div className="theme-color-options" role="group" aria-label={t('settings.primaryColor')}>
          {COLOR_OPTIONS.map(opt => (
            <button
              key={opt.key}
              type="button"
              aria-label={t(opt.labelKey)}
              aria-pressed={color === opt.key}
              className={`theme-color-option ${color === opt.key ? 'is-active' : ''}`}
              onClick={() => setColor(opt.key)}
              style={{ '--swatch': opt.color }}
            >
              {color === opt.key && <CheckOutlined />}
            </button>
          ))}
        </div>
        <Text type="secondary" style={{ marginTop: 8, display: 'block' }}>
          {t('settings.selected')}{t(COLOR_OPTIONS.find(c => c.key === color)?.labelKey || 'settings.colorIndigo')}
        </Text>
      </Card>

      {/* Language */}
      <Card title={<><GlobalOutlined /> {t('settings.language')}</>}>
        <Radio.Group
          value={i18n.language}
          onChange={e => {
            i18n.changeLanguage(e.target.value);
            localStorage.setItem('pto-lang', e.target.value);
          }}
        >
          <Radio.Button value="en">English</Radio.Button>
          <Radio.Button value="zh">{t('settings.chinese')}</Radio.Button>
        </Radio.Group>
      </Card>

      {/* API Configuration */}
      <Card title={<><ApiOutlined /> {t('settings.apiConfig')}</>}>
        <Descriptions column={1} size="small">
          <Descriptions.Item label={t('settings.apiBaseUrl')}>
            <Text code>{API_BASE}</Text>
          </Descriptions.Item>
          <Descriptions.Item label={t('settings.proxyTarget')}>
            <Text code>http://localhost:8765</Text>
          </Descriptions.Item>
          <Descriptions.Item label={t('settings.status')}>
            <Tag color="green">{t('settings.connected')}</Tag>
          </Descriptions.Item>
        </Descriptions>
      </Card>

      {/* Auth info */}
      <Card title={<><SafetyOutlined /> {t('settings.authPermissions')}</>}>
        <Descriptions column={1} size="small">
          <Descriptions.Item label={t('settings.authProvider')}>{t('settings.mockAuth')}</Descriptions.Item>
          <Descriptions.Item label={t('settings.currentRole')}>admin</Descriptions.Item>
          <Descriptions.Item label={t('settings.permissions')}>{t('settings.fullAccess')}</Descriptions.Item>
        </Descriptions>
        <Divider />
        <Text type="secondary" style={{ fontSize: 12 }}>
          {t('settings.rolesHint')}
        </Text>
      </Card>

      {/* About */}
      <Card title={<><InfoCircleOutlined /> {t('settings.about')}</>}>
        <Descriptions column={1} size="small">
          <Descriptions.Item label={t('settings.productLabel')}>Prompt-to-Ontology</Descriptions.Item>
          <Descriptions.Item label={t('settings.demoLabel')}>{t('app.demo')}</Descriptions.Item>
          <Descriptions.Item label={t('settings.version')}>{frontendPackage.version}</Descriptions.Item>
          <Descriptions.Item label={t('settings.stack')}>React + Refine + Ant Design + FastAPI + Neo4j</Descriptions.Item>
          <Descriptions.Item label={t('settings.repository')}>
            <Link href="https://github.com/wenhaoyu-bryan/Prompt-to-Ontology" target="_blank">
              GitHub
            </Link>
          </Descriptions.Item>
        </Descriptions>
      </Card>

      {/* Demo Mode */}
      <Card
        title={<><PlayCircleOutlined /> {t('settings.demoMode')}</>}
        extra={<Button type="link" size="small" icon={<ReloadOutlined />} onClick={loadDemoState}>{t('settings.demoRefresh')}</Button>}
      >
        {demoState ? (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
              <Tag color={demoState.mode === 'seeded' ? 'green' : demoState.mode === 'clean' ? 'blue' : 'default'} style={{ fontSize: 14, padding: '4px 12px' }}>
                {t(`dashboard.demoMode.${demoState.mode}`, demoState.mode)}
              </Tag>
              <Text type="secondary">{t('settings.demoCurrentMode')}</Text>
            </div>
            <Descriptions column={2} size="small">
              <Descriptions.Item label={t('dashboard.totalNodes')}>{demoState.graph?.node_count || 0}</Descriptions.Item>
              <Descriptions.Item label={t('dashboard.graphEdges')}>{demoState.graph?.relationship_count || 0}</Descriptions.Item>
              <Descriptions.Item label={t('review.pending')}>{demoState.review_queue?.pending_count || 0}</Descriptions.Item>
              <Descriptions.Item label={t('review.applied')}>{demoState.review_queue?.applied_count || 0}</Descriptions.Item>
            </Descriptions>
            <Divider />
            <Row gutter={12}>
              <Col>
                <Button
                  type="primary"
                  icon={<ExperimentOutlined />}
                  disabled={demoState.reset_enabled !== true}
                  loading={demoLoading}
                  onClick={() => handleDemoReset('seeded')}
                >
                  {t('settings.demoResetSeeded')}
                </Button>
              </Col>
              <Col>
                <Button
                  icon={<DeleteOutlined />}
                  disabled={demoState.reset_enabled !== true}
                  loading={demoLoading}
                  onClick={() => handleDemoReset('clean')}
                >
                  {t('settings.demoResetClean')}
                </Button>
              </Col>
            </Row>
            {demoState.reset_enabled !== true && (
              <Text type="secondary">{t('settings.demoResetDisabled')}</Text>
            )}
          </Space>
        ) : (
          <Text type="secondary">{t('common.loading')}</Text>
        )}
      </Card>

      {/* Demo Reset (local storage) */}
      <Card title={<><DeleteOutlined /> {t('settings.dangerZone')}</>}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <Text>{t('settings.resetDemo')}</Text>
            <br />
            <Text type="secondary" style={{ fontSize: 12 }}>{t('settings.resetDemoHint')}</Text>
          </div>
          <Button danger icon={<DeleteOutlined />} onClick={handleResetDemo}>
            {t('settings.reset')}
          </Button>
        </div>
      </Card>
    </Space>
  );
}
