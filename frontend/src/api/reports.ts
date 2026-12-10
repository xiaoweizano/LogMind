import { apiFetch } from "@/api/client";

export interface ReportOut {
  id: string;
  project_id: string;
  title: string;
  window_start: string;
  window_end: string;
  formats: string[];
  status: string;
  created_at: string;
}

export interface DashboardData {
  window: { start: string; end: string };
  totals: Record<string, number>;
  trend: Array<{ bucket: string; count: number }>;
  open_anomalies: number;
  open_incidents: number;
  queued_tasks: number;
  recent_tasks: Array<{
    id: string;
    status: string;
    bytes_processed: number;
    events_written: number;
  }>;
}

export function createReport(
  projectId: string,
  payload: { title: string; window_start: string; window_end: string; formats: string[] },
): Promise<ReportOut> {
  return apiFetch<ReportOut>(`/api/v1/projects/${projectId}/reports`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function listReports(projectId: string): Promise<ReportOut[]> {
  return apiFetch<ReportOut[]>(`/api/v1/projects/${projectId}/reports?limit=100`);
}

export function deleteReport(reportId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/reports/${reportId}`, { method: "DELETE" });
}

export function getDashboard(projectId: string): Promise<DashboardData> {
  return apiFetch<DashboardData>(`/api/v1/projects/${projectId}/dashboard`);
}

// ---- 仪表盘自定义面板（V1.1 扩展） ----

export type PanelKind = "totals" | "trend" | "counts" | "tasks" | "health" | "custom_query";
export type PanelSize = "sm" | "md" | "lg";

export interface PanelSpec {
  panel: PanelKind;
  size: PanelSize;
  title?: string | null;
  query?: string | null;
}

export interface DashboardLayout {
  panels: PanelSpec[];
  available: PanelKind[];
  sizes: PanelSize[];
  is_default: boolean;
}

export function getDashboardLayout(projectId: string): Promise<DashboardLayout> {
  return apiFetch<DashboardLayout>(`/api/v1/projects/${projectId}/dashboard-layout`);
}

export function saveDashboardLayout(
  projectId: string,
  panels: PanelSpec[],
): Promise<{ panels: PanelSpec[] }> {
  return apiFetch(`/api/v1/projects/${projectId}/dashboard-layout`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ panels }),
  });
}

export function queryPanelData(
  projectId: string,
  payload: { query: string; hours: number },
): Promise<{ events: Array<{ event_id: string; event_time: string | null; level: string; message: string }>; has_more: boolean }> {
  return apiFetch(`/api/v1/projects/${projectId}/dashboard/panel-data`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
