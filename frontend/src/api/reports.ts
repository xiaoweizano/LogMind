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
