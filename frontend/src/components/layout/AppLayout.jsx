import { useState, useEffect } from "react";
import {
  Layout,
  Menu,
  Dropdown,
  Space,
  Button,
  Drawer,
  Empty,
  Grid,
  Avatar,
  theme,
} from "antd";
import {
  DashboardOutlined,
  DownOutlined,
  SwapOutlined,
  AppstoreOutlined,
  NodeIndexOutlined,
  ApartmentOutlined,
  RobotOutlined,
  AuditOutlined,
  SettingOutlined,
  UserOutlined,
  LogoutOutlined,
  MoonOutlined,
  SunOutlined,
  LeftOutlined,
  RightOutlined,
  GlobalOutlined,
  ApiOutlined,
  SafetyOutlined,
  ExperimentOutlined,
  EyeOutlined,
  RocketOutlined,
  FileSearchOutlined,
  FolderOpenOutlined,
  FolderOutlined,
  MenuOutlined,
  ControlOutlined,
} from "@ant-design/icons";
import { useNavigate, useLocation, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useThemeContext } from "../../providers/ThemeProvider";
import {
  readWorkspaceContext,
  RETAIL_ONTOLOGY,
  workspacePath,
} from "../../providers/workspaceContext";
import AppLogo from "../common/AppLogo";

const { Sider, Header, Content } = Layout;
const { useBreakpoint } = Grid;
const TOOL_ROUTES = [
  "/dashboard",
  "/agent",
  "/verified-qa",
  "/review",
  "/graph-governance",
  "/agent-traces",
];
const RESOURCE_ROUTES = ["/models", "/demo-center", "/settings"];
const WORKSPACE_ROUTES = [
  "/schema",
  "/workspace/sources",
  "/objects",
  "/graph",
  "/rule-studio",
];
const REFERENCE_ONTOLOGY = "pet-food";

function defaultOpenKeys(route) {
  const keys = [];
  if (TOOL_ROUTES.includes(route)) keys.push("tools");
  if (RESOURCE_ROUTES.includes(route)) keys.push("resources");
  return keys;
}

export default function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const currentKey = location.pathname.replace(/\/+$/, "") || "/returns";
  const isReturns = currentKey === "/returns";
  const isWorkspaceHome = currentKey === "/workspace";
  const isWorkspacePage = WORKSPACE_ROUTES.includes(currentKey) || currentKey === "/pipeline";
  const search = new URLSearchParams(location.search);
  const context = readWorkspaceContext(search);
  const isRetail = context.ontology === RETAIL_ONTOLOGY;
  const unknownOntology = context.ontology !== null && !isRetail && context.ontology !== REFERENCE_ONTOLOGY;
  const hasDecisionScope = [
    context.snapshot_id,
    context.evaluation_version,
    context.order_line_id,
    context.requested_at,
  ].some((value) => value !== null);
  const unsupportedScope = (isRetail && !WORKSPACE_ROUTES.includes(currentKey) && !isReturns) ||
    (isWorkspacePage && !isRetail && hasDecisionScope);
  const [openKeys, setOpenKeys] = useState(() => defaultOpenKeys(currentKey));
  const { t, i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const { mode, setMode } = useThemeContext();
  const { token } = theme.useToken();

  const screens = useBreakpoint();
  const isMobile = !screens.md;
  const isTablet = screens.md && !screens.lg;
  const sidebarCollapsed = !isMobile && (isTablet || collapsed);

  // Expose the destination's section on navigation, including direct links.
  useEffect(() => {
    setDrawerOpen(false);
    setOpenKeys(defaultOpenKeys(currentKey));
  }, [currentKey, context.ontology]);

  const ontologyLabel = isRetail
    ? (zh ? "退货政策" : "Return policies")
    : unknownOntology
      ? (zh ? "未知本体" : "Unknown ontology")
      : (zh ? "Pet Food 参考本体" : "Pet Food reference");
  const ontologyOptions = {
    selectedKeys: unknownOntology ? [] : [context.ontology ?? REFERENCE_ONTOLOGY],
    items: [
      { key: RETAIL_ONTOLOGY, label: zh ? "退货政策" : "Return policies" },
      { key: REFERENCE_ONTOLOGY, label: zh ? "Pet Food 参考本体" : "Pet Food reference" },
    ],
    onClick: ({ key }) => {
      if (key === (context.ontology ?? REFERENCE_ONTOLOGY) && !unsupportedScope) return;
      const isSources = currentKey === "/workspace/sources" || currentKey === "/pipeline";
      const path = isSources
        ? key === REFERENCE_ONTOLOGY ? "/pipeline" : "/workspace/sources"
        : currentKey;
      navigate(workspacePath(path, key === RETAIL_ONTOLOGY ? { ontology: key } : {}));
    },
  };

  function navigateMenu({ key }) {
    setDrawerOpen(false);
    if (key === currentKey) return;
    const selection = { node: search.get("node"), node_type: search.get("node_type") };
    navigate((WORKSPACE_ROUTES.includes(key) || key === "/pipeline") && (isRetail || unknownOntology || hasDecisionScope)
      ? workspacePath(key, context, selection)
      : key);
  }

  const workspaceItems = [
    { key: "/schema", icon: <ApartmentOutlined />, label: zh ? "模型" : "Model" },
    {
      key: isRetail || currentKey === "/workspace/sources" ? "/workspace/sources" : "/pipeline",
      icon: <ApiOutlined />,
      label: zh ? "数据源与映射" : "Sources & mappings",
    },
    { key: "/objects", icon: <AppstoreOutlined />, label: t("nav.objects") },
    { key: "/graph", icon: <NodeIndexOutlined />, label: t("nav.graph") },
    { key: "/rule-studio", icon: <ExperimentOutlined />, label: zh ? "规则与验证" : "Rules & validation" },
  ];
  const toolItems = [
    { key: "/dashboard", icon: <DashboardOutlined />, label: t("nav.dashboard") },
    { key: "/agent", icon: <RobotOutlined />, label: t("nav.agent") },
    { key: "/verified-qa", icon: <FileSearchOutlined />, label: t("nav.verifiedQA") },
    { key: "/review", icon: <AuditOutlined />, label: t("nav.review") },
    { key: "/graph-governance", icon: <SafetyOutlined />, label: t("nav.graphGovernance") },
    { key: "/agent-traces", icon: <EyeOutlined />, label: t("nav.agentTrace") },
  ];
  const menuItems = [
    {
      key: "/workspace",
      icon: <FolderOpenOutlined />,
      label: t("nav.ontologyWorkspace"),
    },
    ...(!isReturns && !isWorkspaceHome ? [
      { key: "workspace-divider", type: "divider" },
      ...workspaceItems,
    ] : []),
    ...(!isRetail && !isReturns && !isWorkspaceHome ? [{
      key: "tools",
      icon: <SafetyOutlined />,
      label: zh ? "治理与调试" : "Governance & tools",
      children: toolItems,
    }] : []),
    {
      key: "group-demo",
      type: "group",
      label: sidebarCollapsed ? null : t("nav.groupDemo"),
      children: [
        { key: "/returns", icon: <SwapOutlined />, label: t("nav.retailReturns") },
      ],
    },
    {
      key: "resources",
      icon: <FolderOutlined />,
      label: i18n.language.startsWith("zh") ? "资源" : "Resources",
      children: [
        {
          key: "/models",
          icon: <ControlOutlined />,
          label: i18n.language.startsWith("zh")
            ? "模型配置"
            : "Model configuration",
        },
        {
          key: "/demo-center",
          icon: <RocketOutlined />,
          label: t("nav.demoCenter"),
        },
        {
          key: "/settings",
          icon: <SettingOutlined />,
          label: t("nav.settings"),
        },
      ],
    },
  ];

  const currentItem = menuItems
    .flatMap((item) => item.children || [item])
    .find((item) => item.key === currentKey);

  const userMenuItems = [
    {
      key: "theme",
      icon: mode === "dark" ? <SunOutlined /> : <MoonOutlined />,
      label: mode === "dark" ? t("settings.lightMode") : t("settings.darkMode"),
      onClick: () => setMode(mode === "dark" ? "light" : "dark"),
    },
    {
      key: "lang",
      icon: <GlobalOutlined />,
      label: i18n.language === "en" ? t("settings.chinese") : "English",
      onClick: () => {
        const next = i18n.language === "en" ? "zh" : "en";
        i18n.changeLanguage(next);
        localStorage.setItem("pto-lang", next);
      },
    },
    { type: "divider" },
    {
      key: "logout",
      icon: <LogoutOutlined />,
      label: t("auth.logout"),
      danger: true,
      onClick: () => {
        localStorage.removeItem("pto-auth");
        window.location.href = "/login";
      },
    },
  ];

  const sidebarContent = (
    <div className="sidebar-shell">
      <Button
        type="text"
        className="sidebar-brand"
        aria-label={t("nav.ontologyWorkspace")}
        onClick={() => navigateMenu({ key: "/workspace" })}
        style={{
          height: 56,
          display: "flex",
          alignItems: "center",
          justifyContent: sidebarCollapsed ? "center" : "flex-start",
          padding: sidebarCollapsed ? "0" : "0 18px",
          gap: 10,
          borderBottom: `1px solid ${token.colorBorderSecondary}`,
          borderRadius: 0,
          width: "100%",
          textAlign: "left",
        }}
      >
        <AppLogo size={30} decorative />
        {!sidebarCollapsed && (
          <div style={{ overflow: "hidden" }}>
            <div
              style={{
                fontSize: 14,
                fontWeight: 650,
                letterSpacing: "-0.02em",
                lineHeight: 1.2,
                whiteSpace: "nowrap",
              }}
            >
              {t("app.name")}
            </div>
            <div
              style={{
                fontSize: 12,
                color: token.colorTextSecondary,
                whiteSpace: "nowrap",
              }}
            >
              {i18n.language.startsWith("zh")
                ? "本体与推理平台"
                : "Ontology & reasoning"}
            </div>
          </div>
        )}
      </Button>

      <Menu
        className="sidebar-menu"
        mode="inline"
        selectedKeys={[currentKey]}
        openKeys={sidebarCollapsed ? undefined : openKeys}
        onOpenChange={sidebarCollapsed ? undefined : setOpenKeys}
        triggerSubMenuAction="click"
        inlineIndent={16}
        items={menuItems}
        onClick={navigateMenu}
        style={{ border: "none" }}
      />

      <div
        className="sidebar-footer"
        style={{ borderTop: `1px solid ${token.colorBorderSecondary}` }}
      >
        <Button
          type="text"
          className="sidebar-theme-button"
          icon={mode === "dark" ? <SunOutlined /> : <MoonOutlined />}
          aria-label={
            mode === "dark"
              ? t("settings.switchToLight")
              : t("settings.switchToDark")
          }
          title={
            mode === "dark"
              ? t("settings.switchToLight")
              : t("settings.switchToDark")
          }
          onClick={() => setMode(mode === "dark" ? "light" : "dark")}
        >
          {!sidebarCollapsed &&
            (mode === "dark"
              ? t("settings.lightMode")
              : t("settings.darkMode"))}
        </Button>
        {!isMobile && !isTablet && (
          <Button
            type="text"
            className="sidebar-collapse-button"
            icon={collapsed ? <RightOutlined /> : <LeftOutlined />}
            aria-label={
              collapsed ? t("nav.expandSidebar") : t("nav.collapseSidebar")
            }
            title={
              collapsed ? t("nav.expandSidebar") : t("nav.collapseSidebar")
            }
            onClick={() => setCollapsed((value) => !value)}
          />
        )}
      </div>
    </div>
  );

  const sidebarWidth = isMobile ? 0 : sidebarCollapsed ? 64 : 224;

  return (
    <Layout style={{ minHeight: "100vh" }}>
      {/* Desktop / Tablet sidebar */}
      {!isMobile && (
        <Sider
          className="app-sider"
          collapsible={!isTablet}
          collapsed={sidebarCollapsed}
          trigger={null}
          width={224}
          collapsedWidth={64}
          style={{
            overflow: "hidden",
            height: "100vh",
            position: "fixed",
            left: 0,
            top: 0,
            bottom: 0,
            borderRight: `1px solid ${token.colorBorderSecondary}`,
          }}
        >
          {sidebarContent}
        </Sider>
      )}

      {/* Mobile drawer sidebar */}
      {isMobile && (
        <Drawer
          placement="left"
          open={drawerOpen}
          onClose={() => setDrawerOpen(false)}
          size={248}
          styles={{ body: { padding: 0 } }}
          closable={false}
        >
          {sidebarContent}
        </Drawer>
      )}

      <Layout
        style={{ marginLeft: sidebarWidth, transition: "margin-left 0.2s" }}
      >
        <Header
          style={{
            padding: "0 24px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: `1px solid ${token.colorBorderSecondary}`,
            background: token.colorBgContainer,
            height: 48,
            lineHeight: "48px",
            position: "sticky",
            top: 0,
            zIndex: 10,
          }}
        >
          <Space size={12}>
            {isMobile && (
              <Button
                type="text"
                icon={<MenuOutlined />}
                aria-label={
                  i18n.language.startsWith("zh")
                    ? "打开导航"
                    : "Open navigation"
                }
                onClick={() => setDrawerOpen(true)}
                style={{ fontSize: 18 }}
              />
            )}
            <span className="workspace-breadcrumb">
              {isWorkspacePage ? (
                <>
                  <Dropdown menu={ontologyOptions} trigger={["click"]}>
                    <Button
                      type="text"
                      size="small"
                      aria-label={zh ? `选择本体，当前为 ${ontologyLabel}` : `Select ontology, current ${ontologyLabel}`}
                      style={{ paddingInline: 4, maxWidth: isMobile ? 150 : 220 }}
                    >
                      <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{ontologyLabel}</span>
                      <DownOutlined style={{ fontSize: 10 }} />
                    </Button>
                  </Dropdown>
                  <span aria-hidden="true">/</span>
                </>
              ) : ((!isReturns && !isWorkspaceHome) || sidebarCollapsed) ? (
                <>
                  <span>{t("app.name")}</span>
                  <span aria-hidden="true">/</span>
                </>
              ) : null}
              <strong>{currentItem?.label || t("app.name")}</strong>
              {isRetail && isWorkspacePage && !isMobile && context.snapshot_id && (
                <span title={context.snapshot_id} style={{ whiteSpace: "nowrap" }}>{zh ? "快照链接" : "Snapshot link"}</span>
              )}
            </span>
          </Space>

          <Space size={16}>
            <Dropdown menu={{ items: userMenuItems }} placement="bottomRight">
              <Button
                type="text"
                size="small"
                aria-label={t("auth.demoUser")}
                style={{ display: "flex", alignItems: "center", gap: 6 }}
              >
                <Space size={6}>
                  <Avatar
                    size={24}
                    icon={<UserOutlined />}
                    style={{
                      backgroundColor: token.colorFillAlter,
                      color: token.colorTextSecondary,
                    }}
                  />
                  {!isMobile && (
                    <span style={{ fontSize: 14 }}>{t("auth.demoUser")}</span>
                  )}
                </Space>
              </Button>
            </Dropdown>
          </Space>
        </Header>

        <Content
          style={{
            padding: isMobile ? 12 : isTablet ? 16 : "20px 24px",
            background: token.colorBgLayout,
          }}
        >
          {unknownOntology || unsupportedScope ? (
            <Empty description={unknownOntology
              ? (zh ? "找不到此本体。" : "This ontology could not be found.")
              : (zh ? "当前页面不支持此本体的快照或查询。" : "This view does not support this ontology or its snapshot.")}>
              <Button onClick={() => navigate("/workspace")}>{t("nav.ontologyWorkspace")}</Button>
            </Empty>
          ) : <Outlet />}
        </Content>
      </Layout>
    </Layout>
  );
}
