import { Suspense, useEffect, useRef, useState } from "react";
import {
  Alert,
  Layout,
  Menu,
  Modal,
  Dropdown,
  Button,
  Drawer,
  Empty,
  Spin,
  Grid,
  Avatar,
  theme,
} from "antd";
import {
  DashboardOutlined,
  DownOutlined,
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
  ApiOutlined,
  SafetyOutlined,
  ExperimentOutlined,
  EyeOutlined,
  FileSearchOutlined,
  FolderOpenOutlined,
  MenuOutlined,
} from "@ant-design/icons";
import { Link, useNavigate, useLocation, Outlet } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useWorkspaceRead } from "../../providers/workspaceRuntime";
import { useThemeContext } from "../../providers/ThemeProvider";
import {
  readWorkspaceContext,
  RETAIL_ONTOLOGY,
  TOOL_ROUTES,
  workspacePath,
  workspaceReturnLocation,
} from "../../providers/workspaceContext";
import { OntologyCatalogProvider, REFERENCE_ONTOLOGY, ontologyName, useOntologyCatalog } from "../../providers/ontologyCatalog";
import AppLogo from "../common/AppLogo";
import SettingsPage from "../../pages/settings";

const { Sider, Header, Content } = Layout;
const { useBreakpoint } = Grid;
const WORKSPACE_ROUTES = [
  "/schema",
  "/workspace/sources",
  "/objects",
  "/graph",
  "/rule-studio",
];

function defaultOpenKeys(route) {
  const keys = [];
  if (TOOL_ROUTES.includes(route)) keys.push("tools");
  return keys;
}

export default function AppLayout() {
  return <OntologyCatalogProvider><WorkspaceLayout /></OntologyCatalogProvider>;
}

function WorkspaceLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [chooseFor, setChooseFor] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const openSettingsAfterDrawer = useRef(false);
  const mobileMenuTrigger = useRef(null);
  const navigate = useNavigate();
  const location = useLocation();
  const currentKey = location.pathname.replace(/\/+$/, "") || "/workspace";
  const isReturns = currentKey === "/returns";
  const isPackageCheck = currentKey === "/workspace/check";
  const isOverview = currentKey === "/workspace/overview";
  const isWorkspaceHome = currentKey === "/workspace";
  const isWorkspaceGraph = currentKey === "/graph" && new URLSearchParams(location.search).has("workspace");
  const isWorkspacePage = !isWorkspaceGraph && (WORKSPACE_ROUTES.includes(currentKey) || currentKey === "/pipeline");
  const currentSearch = new URLSearchParams(location.search);
  const currentContext = readWorkspaceContext(currentSearch);
  const [overviewScope, setOverviewScope] = useState(null);
  const [recentChecks, setRecentChecks] = useState([]);
  const path = isPackageCheck && recentChecks[0]?.locationKey === location.key && recentChecks[0].path;
  const pinnedSearch = path ? path.slice(path.indexOf("?")) : null;
  const returnLocation = workspaceReturnLocation(location);
  if (pinnedSearch && returnLocation) returnLocation.search = pinnedSearch;
  const navSearch = returnLocation?.pathname === "/workspace/check" ? new URLSearchParams()
    : returnLocation ? new URLSearchParams(returnLocation.search) : currentSearch;
  const navContext = readWorkspaceContext(navSearch);
  const isRetail = navContext.ontology === RETAIL_ONTOLOGY || returnLocation?.pathname === "/returns";
  const { ontologies, loading: catalogLoading, error: catalogError, reload: reloadCatalog } = useOntologyCatalog();
  const selectedOntology = ontologies.find(({ id }) => id === currentContext.ontology);
  const navigationOntology = ontologies.find(({ id }) => id === navContext.ontology);
  const requiresCatalog = currentContext.ontology !== null &&
    currentContext.ontology !== RETAIL_ONTOLOGY && currentContext.ontology !== REFERENCE_ONTOLOGY &&
    !selectedOntology;
  const unknownOntology = requiresCatalog && !catalogLoading && !catalogError;
  const referenceToolsAvailable = !isOverview && !isWorkspaceGraph && !isPackageCheck && !isRetail && (navContext.ontology === null || navContext.ontology === REFERENCE_ONTOLOGY);
  const draftNavigation = navigationOntology?.kind === "draft";
  const selectedDraft = selectedOntology?.kind === "draft";
  const hasDecisionScope = [
    currentContext.snapshot_id,
    currentContext.evaluation_version,
    currentContext.order_line_id,
    currentContext.requested_at,
  ].some((value) => value !== null);
  const unsupportedScope =
    (isReturns && currentContext.ontology !== null && currentContext.ontology !== RETAIL_ONTOLOGY) ||
    (currentContext.ontology === RETAIL_ONTOLOGY && !WORKSPACE_ROUTES.includes(currentKey) && !isReturns) ||
    ((isPackageCheck || isWorkspaceGraph || isOverview) && currentContext.ontology !== null) ||
    (!isReturns && !isPackageCheck && !isWorkspaceGraph && !isOverview && currentContext.ontology !== RETAIL_ONTOLOGY && hasDecisionScope) ||
    (selectedDraft && currentKey !== "/schema");
  const shared = useWorkspaceRead(unsupportedScope || requiresCatalog ? null : "/runtime/workspaces");
  const sharedEntries = shared.data?.workspaces || [];
  const packageName = currentSearch.get("workspace");
  const navPage = TOOL_ROUTES.includes(currentKey) ? currentKey : returnLocation?.pathname || currentKey;
  const [openKeys, setOpenKeys] = useState(() => defaultOpenKeys(navPage));
  const { t, i18n } = useTranslation();
  const zh = i18n.language.startsWith("zh");
  const { mode, setMode } = useThemeContext();
  const themeAction = t(mode === "dark" ? "settings.switchToLight" : "settings.switchToDark");
  const { token } = theme.useToken();

  const screens = useBreakpoint();
  // The observer publishes after the first render. Read the viewport until it has a value.
  const atLeastMedium = screens.md ?? window.matchMedia(`(min-width: ${token.screenMD}px)`).matches;
  const atLeastLarge = screens.lg ?? window.matchMedia(`(min-width: ${token.screenLG}px)`).matches;
  const isMobile = !atLeastMedium;
  const isTablet = atLeastMedium && !atLeastLarge;
  const sidebarCollapsed = !isMobile && (isTablet || collapsed);

  // Expose the destination's section on navigation, including direct links.
  useEffect(() => {
    setDrawerOpen(false);
    setChooseFor(null);
  }, [currentKey, currentContext.ontology]);

  useEffect(() => {
    setOpenKeys(defaultOpenKeys(navPage));
  }, [navPage, navContext.ontology]);

  function labelFor(id) {
    const ontology = ontologies.find((item) => item.id === id);
    if (ontology) return ontologyName(ontology, zh);
    if (id === RETAIL_ONTOLOGY || id === REFERENCE_ONTOLOGY) {
      return ontologyName({ id }, zh);
    }
    return catalogLoading
      ? (zh ? "正在加载本体…" : "Loading ontology…")
      : (zh ? "未知本体" : "Unknown ontology");
  }

  const activeOntologyId = currentContext.ontology ?? REFERENCE_ONTOLOGY;
  const ontologyLabel = labelFor(activeOntologyId);
  const ontologyOptions = {
    selectedKeys: unknownOntology ? [] : [activeOntologyId],
    items: ontologies.map((ontology) => ({ key: ontology.id, label: ontologyName(ontology, zh) })),
    onClick: ({ key }) => {
      if (key === activeOntologyId && !unsupportedScope) return;
      const destination = ontologies.find((ontology) => ontology.id === key);
      if (!destination) return;
      const isSources = currentKey === "/workspace/sources" || currentKey === "/pipeline";
      const path = destination.kind === "draft" ? "/schema"
        : isSources ? (destination.kind === "retail" ? "/workspace/sources" : "/pipeline") : currentKey;
      navigate(workspacePath(path, { ontology: key }));
    },
  };

  function openSettings() {
    if (currentKey === "/settings") return;
    if (isMobile && drawerOpen) {
      openSettingsAfterDrawer.current = true;
      setDrawerOpen(false);
    } else {
      setSettingsOpen(true);
    }
  }

  function navigateMenu({ key }) {
    setDrawerOpen(false);
    if (key === currentKey) return;
    const overviewOrigin = returnLocation?.pathname === "/workspace/overview";
    const graphOrigin = returnLocation?.pathname === "/graph" && new URLSearchParams(returnLocation.search).has("workspace");
    if ((overviewOrigin || graphOrigin || (isPackageCheck && packageName && key === "/graph")) && ["/graph", "/schema", "/objects"].includes(key)) {
      // Only forward the graph scope. Overview filters and proposal ids are local to their own pages.
      const source = new URLSearchParams(isOverview && overviewScope?.key === location.key
        ? overviewScope.search : returnLocation?.search || location.search);
      const model = key === "/schema";
      if (graphOrigin) {
        if (key !== "/graph") source.set("view", model ? "model" : "objects");
        navigate("/graph?" + source);
      } else if (isPackageCheck && pinnedSearch) {
        source.set("view", model ? "model" : key === "/objects" ? "objects" : "trace");
        navigate("/graph?" + source);
      } else if (source.get("workspace")) {
        const query = new URLSearchParams({ workspace: source.get("workspace"),
          view: model || (overviewOrigin && key === "/graph") ? "model" : "objects" });
        for (const field of ["snapshot_id", "evaluation_version"]) {
          if (source.has(field)) query.set(field, source.get(field));
        }
        navigate("/graph?" + query);
      }
      return;
    }
    if ((isPackageCheck || graphOrigin || overviewOrigin) && (WORKSPACE_ROUTES.includes(key) || key === "/pipeline" || TOOL_ROUTES.includes(key))) {
      setChooseFor(key);
      return;
    }
    if (TOOL_ROUTES.includes(key) && !referenceToolsAvailable) return;
    if (key === "/workspace" || key === "/models" || TOOL_ROUTES.includes(key)) {
      if (isOverview && overviewScope?.key === location.key) {
        const previous = new URLSearchParams(returnLocation.search);
        for (const [field, value] of new URLSearchParams(overviewScope.search)) previous.set(field, value);
        returnLocation.search = "?" + previous;
      }
      navigate(key, { state: { workspaceReturn: returnLocation } });
      return;
    }
    if (WORKSPACE_ROUTES.includes(key) || key === "/pipeline") {
      navigate(workspacePath(
        key,
        isRetail ? { ...navContext, ontology: RETAIL_ONTOLOGY } : navContext,
      ));
      return;
    }
    navigate(key);
  }

  const workspaceItems = [
    { key: "/schema", icon: <ApartmentOutlined />, label: zh ? "模型" : "Model" },
    {
      key: isRetail || currentKey === "/workspace/sources" ? "/workspace/sources" : "/pipeline",
      disabled: draftNavigation,
      icon: <ApiOutlined />,
      label: zh ? "数据源与映射" : "Sources & mappings",
    },
    { key: "/objects", disabled: draftNavigation, icon: <AppstoreOutlined />, label: t("nav.objects") },
    { key: "/graph", disabled: draftNavigation, icon: <NodeIndexOutlined />, label: t("nav.graph") },
    { key: "/rule-studio", disabled: draftNavigation, icon: <ExperimentOutlined />, label: zh ? "规则与验证" : "Rules & validation" },
  ];
  const tools = [
    { key: "/review", icon: <AuditOutlined />, label: t("nav.review") },
    { key: "/agent-traces", icon: <EyeOutlined />, label: t("nav.agentTrace") },
    { key: "/graph-governance", icon: <SafetyOutlined />, label: t("nav.graphGovernance") },
    { key: "/dashboard", icon: <DashboardOutlined />, label: t("nav.dashboard") },
    { key: "/agent", icon: <RobotOutlined />, label: t("nav.agent") },
    { key: "/verified-qa", icon: <FileSearchOutlined />, label: t("nav.verifiedQA") },
  ];
  const modelsItem = { key: "/models", icon: <RobotOutlined />, label: t("nav.agentModels") };
  const menuItems = [
    {
      key: "/workspace",
      icon: <FolderOpenOutlined />,
      label: t("nav.ontologyWorkspace"),
    },
    { key: "workspace-divider", type: "divider" },
    ...workspaceItems,
    {
      key: "tools",
      icon: <SafetyOutlined />,
      label: zh ? "治理与调试" : "Governance & tools",
      children: referenceToolsAvailable ? tools : tools.map((tool) => ({
        ...tool, disabled: true,
        title: zh ? "此工具仅适用于宠物食品本体" : "This tool is only available for Pet Food",
      })),
    },
    {
      key: "group-platform",
      type: "group",
      label: sidebarCollapsed ? null : t("nav.groupPlatform"),
      children: [modelsItem],
    },
  ];

  const currentTool = tools.find((item) => item.key === currentKey);
  const currentLabel = currentTool?.label || {
    "/workspace/overview": currentSearch.get("view") === "changes" ? (zh ? "变更" : "Changes") : (zh ? "本体概览" : "Ontology overview"),
    "/workspace/check": zh ? "业务包判定" : "Package checks",
    "/workspace": t("nav.ontologyWorkspace"),
    "/returns": t("nav.retailReturns"),
    "/settings": t("nav.settings"),
    "/models": modelsItem.label,
  }[currentKey] || workspaceItems.find((item) => item.key === currentKey)?.label || t("app.name");
  // Scope describes the data a tool actually reads, independent of the navigation tree.
  const hasWorkspace = isWorkspaceGraph || isOverview || (isPackageCheck && sharedEntries.some(item => item.workspace === packageName));
  const overviewQuery = new URLSearchParams({ workspace: packageName });
  const scopeParams = pinnedSearch ? new URLSearchParams(pinnedSearch) : currentSearch;
  for (const field of ["snapshot_id", "evaluation_version"]) {
    if (scopeParams.has(field)) overviewQuery.set(field, scopeParams.get(field));
  }
  const breadcrumbScope = hasWorkspace ? packageName : TOOL_ROUTES.includes(currentKey) && !unsupportedScope && !unknownOntology ? labelFor(REFERENCE_ONTOLOGY) :
    (!isMobile && ((!isReturns && !isWorkspaceHome) || sidebarCollapsed) ? t("app.name") : null);

  const userMenuItems = [
    {
      key: "account",
      type: "group",
      label: t("auth.demoUser"),
      children: [{
        key: "logout",
        icon: <LogoutOutlined />,
        label: t("auth.logout"),
        onClick: () => {
          localStorage.removeItem("pto-auth");
          window.location.href = "/login";
        },
      }],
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
        inlineCollapsed={sidebarCollapsed}
        selectedKeys={[isOverview || isPackageCheck ? "/workspace" : currentKey]}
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
          className="sidebar-settings-button"
          icon={<SettingOutlined aria-hidden="true" />}
          aria-label={t("nav.settings")}
          title={t("nav.settings")}
          aria-haspopup="dialog"
          onClick={openSettings}
        >
          {!sidebarCollapsed && t("nav.settings")}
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
          afterOpenChange={(open) => {
            if (!open && openSettingsAfterDrawer.current) {
              openSettingsAfterDrawer.current = false;
              setSettingsOpen(true);
            }
          }}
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
            padding: isMobile ? "0 12px" : "0 24px",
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
          <div className="workspace-header-start">
            {isMobile && (
              <Button
                type="text"
                icon={<MenuOutlined />}
                ref={mobileMenuTrigger}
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
              ) : breadcrumbScope ? (
                <>
                  {hasWorkspace && !isOverview
                    ? <Link className="workspace-heading-scope" title={zh ? "本体概览" : "Ontology overview"}
                        to={"/workspace/overview?" + overviewQuery}>{breadcrumbScope}</Link>
                    : <span className="workspace-heading-scope">{breadcrumbScope}</span>}
                  <span aria-hidden="true">/</span>
                </>
              ) : null}
              <strong>{currentLabel}</strong>
              {isRetail && isWorkspacePage && !isMobile && currentContext.snapshot_id && (
                <span title={currentContext.snapshot_id} style={{ whiteSpace: "nowrap" }}>{zh ? "快照链接" : "Snapshot link"}</span>
              )}
            </span>
          </div>

          <div className="workspace-header-actions">
            <Button
              type="text"
              className="workspace-theme-button"
              icon={mode === "dark" ? <SunOutlined aria-hidden="true" /> : <MoonOutlined aria-hidden="true" />}
              aria-label={themeAction}
              title={themeAction}
              onClick={() => setMode(mode === "dark" ? "light" : "dark")}
            />
            <Dropdown menu={{ items: userMenuItems }} trigger={["click"]} placement="bottomRight">
              <Button type="text" aria-label={t("auth.accountMenu")} title={t("auth.accountMenu")}
                style={{ width: 36, height: 36, padding: 0, borderRadius: "50%" }}
                icon={
                  <Avatar size={26} icon={<UserOutlined />} style={{
                    backgroundColor: token.colorFillAlter,
                    color: token.colorTextSecondary,
                  }} />
                }
              />
            </Dropdown>
          </div>
        </Header>

        <Content
          style={{
            padding: isMobile ? 12 : isTablet ? 16 : "20px 24px",
            background: token.colorBgLayout,
          }}
        >
          {requiresCatalog && catalogLoading ? <Spin /> : requiresCatalog && catalogError ? (
            <Alert type="error" showIcon
              title={zh ? "无法加载本体目录。" : "The ontology catalog could not be loaded."}
              action={<Button onClick={reloadCatalog}>{t("common.retry")}</Button>} />
          ) : unknownOntology || unsupportedScope ? (
            <Empty description={unknownOntology
              ? (zh ? "找不到此本体。" : "This ontology could not be found.")
              : (zh ? "当前页面不支持此本体的快照或查询。" : "This view does not support this ontology or its snapshot.")}>
              <Button onClick={() => navigate("/workspace")}>{t("nav.ontologyWorkspace")}</Button>
            </Empty>
          ) : (
            <Alert.ErrorBoundary
              key={location.pathname}
              title={t("common.pageLoadFailed")}
              description={
                <Button size="small" onClick={() => window.location.reload()}>
                  {t("common.reloadPage")}
                </Button>
              }
            >
              <Suspense
                fallback={
                  <div role="status" style={{ color: token.colorTextSecondary }}>
                    {t("common.loading")}
                  </div>
                }
              >
                <Outlet context={{ shared, recentChecks, setRecentChecks, pinnedSearch, setOverviewScope }} />
              </Suspense>
            </Alert.ErrorBoundary>
          )}
        </Content>
      </Layout>
      <Modal title={zh ? "选择本体" : "Choose ontology"} open={Boolean(chooseFor)}
        onCancel={() => setChooseFor(null)} footer={null} width={460}>
        <p className="workspace-note">{zh ? "此工具读取本体数据。选择要打开的本体，当前工作区保持不变。"
          : "Choose the ontology for this tool. Your CLI workspace stays unchanged."}</p>
        {catalogLoading ? <Spin /> : catalogError ? <Button onClick={reloadCatalog}>{t("common.retry")}</Button> :
          ontologies.filter((ontology) => TOOL_ROUTES.includes(chooseFor)
            ? ontology.id === REFERENCE_ONTOLOGY
            : chooseFor === "/schema" || ontology.kind !== "draft").map((ontology) =>
            <Button key={ontology.id} type="text" block style={{ textAlign: "left", justifyContent: "start" }}
              onClick={() => {
                const route = chooseFor === "/pipeline" && ontology.kind === "retail" ? "/workspace/sources" : chooseFor;
                navigate(workspacePath(route, { ontology: ontology.id }));
              }}>
              {ontologyName(ontology, zh)}
            </Button>)}
      </Modal>
      <Modal
        title={t("settings.title")}
        open={settingsOpen}
        onCancel={() => setSettingsOpen(false)}
        afterClose={() => { if (isMobile) mobileMenuTrigger.current?.focus(); }}
        width={720}
        centered
        footer={null}
        mask={{ closable: false }}
        destroyOnHidden
        styles={{ body: { height: "min(66dvh, 560px)", overflow: "hidden" } }}
      >
        <SettingsPage inDialog />
      </Modal>
    </Layout>
  );
}
