import { lazy } from "react";
import { Refine, Authenticated } from "@refinedev/core";
import { notificationProvider } from "@refinedev/antd";
import routerBindings from "@refinedev/react-router-v6";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { App as AntdApp } from "antd";

import "@refinedev/antd/dist/reset.css";

import ThemeProvider from "./providers/ThemeProvider";
import authProvider from "./providers/authProvider";
import dataProvider from "./providers/dataProvider";

import AppLayout from "./components/layout/AppLayout";
import LoginPage from "./pages/login";
import WorkspaceHome, { WorkspaceSources } from "./pages/workspace";

import "./i18n";

// Keep login and the default landing page on the initial path.
const WorkspaceOverview = lazy(() => import("./pages/workspaceOverview"));
const WorkspaceCheck = lazy(() => import("./pages/workspaceCheck"));
const DashboardPage = lazy(() => import("./pages/dashboard"));
const ObjectsPage = lazy(() => import("./pages/objects"));
const GraphPage = lazy(() => import("./pages/graph"));
const SchemaPage = lazy(() => import("./pages/schema"));
const AgentPage = lazy(() => import("./pages/agent"));
const ReviewQueuePage = lazy(() => import("./pages/review"));
const SettingsPage = lazy(() => import("./pages/settings"));
const ModelsPage = lazy(() => import("./pages/models"));
const PipelinePage = lazy(() => import("./pages/pipeline"));
const GraphGovernancePage = lazy(() => import("./pages/graphGovernance"));
const RuleStudioPage = lazy(() => import("./pages/ruleStudio"));
const AgentTracePage = lazy(() => import("./pages/agentTrace"));
const RetailReturnsPage = lazy(() => import("./pages/retailReturns"));
const VerifiedQAPage = lazy(() => import("./pages/verifiedQA"));

function ProtectedLayout() {
  const { pathname, search, hash } = useLocation();
  // Refine decodes "to" after the query parser. Keep the inner query escaped
  // through both steps, including UTC offsets and punctuation in record IDs.
  const target = pathname + search + hash;
  const login = target === "/" ? "/login" : "/login?to=" + encodeURIComponent(encodeURIComponent(target));
  return (
    <Authenticated
      v3LegacyAuthProviderCompatible={false}
      fallback={<Navigate replace to={login} />}
    >
      <AppLayout />
    </Authenticated>
  );
}

function AppInner() {
  return (
    <Refine
      dataProvider={dataProvider}
      authProvider={authProvider}
      routerProvider={routerBindings}
      notificationProvider={notificationProvider}
      resources={[
        { name: "returns", list: "/returns", meta: { label: "Retail returns" } },
        { name: "dashboard", list: "/dashboard", meta: { label: "Dashboard" } },
        { name: "objects", list: "/objects", meta: { label: "Objects" } },
        { name: "graph", list: "/graph", meta: { label: "Graph" } },
        { name: "schema", list: "/schema", meta: { label: "Schema" } },
        { name: "agent", list: "/agent", meta: { label: "Agent" } },
        { name: "review", list: "/review", meta: { label: "Review Queue" } },
        { name: "settings", list: "/settings", meta: { label: "Settings" } },
      ]}
      options={{
        syncWithLocation: true,
        warnWhenUnsavedChanges: false,
        projectId: "pto-demo",
      }}
    >
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<ProtectedLayout />}>
          <Route index element={<Navigate to="/workspace" replace />} />
          <Route path="/returns" element={<RetailReturnsPage />} />
          <Route path="/workspace" element={<WorkspaceHome />} />
          <Route path="/workspace/overview" element={<WorkspaceOverview />} />
          <Route path="/workspace/check" element={<WorkspaceCheck />} />
          <Route path="/workspace/sources" element={<WorkspaceSources />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/objects" element={<ObjectsPage />} />
          <Route path="/graph" element={<GraphPage />} />
          <Route path="/schema" element={<SchemaPage />} />
          <Route path="/agent" element={<AgentPage />} />
          <Route path="/verified-qa" element={<VerifiedQAPage />} />
          <Route path="/review" element={<ReviewQueuePage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/models" element={<ModelsPage />} />
          <Route path="/pipeline" element={<PipelinePage />} />
          <Route path="/graph-governance" element={<GraphGovernancePage />} />
          <Route path="/rule-studio" element={<RuleStudioPage />} />
          <Route path="/agent-traces" element={<AgentTracePage />} />
          <Route path="/demo-center" element={<Navigate to="/workspace" replace />} />
          <Route path="*" element={<Navigate to="/workspace" replace />} />
        </Route>
      </Routes>
    </Refine>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <BrowserRouter>
        <AntdApp>
          <AppInner />
        </AntdApp>
      </BrowserRouter>
    </ThemeProvider>
  );
}
