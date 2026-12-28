import { useQuery } from "@tanstack/react-query";
import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Spinner } from "./components/ui";
import { get } from "./lib/api";
import { useAuth } from "./lib/auth";
import { AdminPage } from "./pages/Admin";
import { CatalogPage } from "./pages/Catalog";
import { ComputePage } from "./pages/Compute";
import { DashboardsPage, DashboardView } from "./pages/Dashboards";
import { HistoryPage } from "./pages/History";
import { HomePage } from "./pages/Home";
import { IngestPage } from "./pages/Ingest";
import { LoginPage } from "./pages/Login";
import { MLPage } from "./pages/ML";
import { NotebookPage } from "./pages/Notebook";
import { QualityPage } from "./pages/Quality";
import { SettingsPage } from "./pages/Settings";
import { SetupPage } from "./pages/Setup";
import { SqlEditorPage } from "./pages/SqlEditor";
import { JobDetailPage, WorkflowsPage } from "./pages/Workflows";
import { WorkspacePage } from "./pages/Workspace";

export function App() {
  const { user, ready, refresh } = useAuth();
  const setup = useQuery({ queryKey: ["setup-status"], queryFn: () => get<{ needs_setup: boolean; requires_token: boolean; default_storage_path: string }>("/api/setup/status"), enabled: ready && !user });
  if (!ready || (!user && setup.isLoading)) return <Spinner label="Abrindo o Lakeforge…" />;
  if (!user && setup.data?.needs_setup) return <SetupPage requiresToken={setup.data.requires_token} defaultPath={setup.data.default_storage_path} onDone={refresh} />;
  if (!user) return <LoginPage />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="catalog/*" element={<CatalogPage />} />
        <Route path="ingest" element={<IngestPage />} />
        <Route path="workspace" element={<WorkspacePage />} />
        <Route path="workspace/:id" element={<NotebookPage />} />
        <Route path="sql" element={<SqlEditorPage />} />
        <Route path="history" element={<HistoryPage />} />
        <Route path="workflows" element={<WorkflowsPage />} />
        <Route path="workflows/:id" element={<JobDetailPage />} />
        <Route path="compute" element={<ComputePage />} />
        <Route path="quality" element={<QualityPage />} />
        <Route path="dashboards" element={<DashboardsPage />} />
        <Route path="dashboards/:id" element={<DashboardView />} />
        <Route path="ml" element={<MLPage />} />
        <Route path="admin" element={user.role === "admin" ? <AdminPage /> : <Navigate to="/" />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" />} />
      </Route>
    </Routes>
  );
}
