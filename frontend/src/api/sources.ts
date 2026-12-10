import { apiFetch } from "@/api/client";

export type SourceType = "upload" | "directory" | "docker_json_file" | "file_tail";

export interface SourceOut {
  id: string;
  project_id?: string;
  name: string;
  source_type: SourceType;
  config: { path?: string; pattern?: string; recursive?: boolean; container_log_dir?: string };
  status: "active" | "disabled";
}

export interface AllowlistEntry {
  id: string;
  path: string;
  enabled: boolean;
}

export function listSources(projectId: string): Promise<SourceOut[]> {
  return apiFetch<SourceOut[]>(`/api/v1/projects/${projectId}/sources?limit=100`);
}

export function createDirectorySource(
  projectId: string,
  payload: { name: string; path: string; pattern: string; recursive?: boolean },
): Promise<SourceOut> {
  return apiFetch<SourceOut>(`/api/v1/projects/${projectId}/sources`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createDockerSource(
  projectId: string,
  payload: { name: string; container_log_dir: string },
): Promise<SourceOut> {
  return apiFetch<SourceOut>(`/api/v1/projects/${projectId}/sources/docker`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createTailSource(
  projectId: string,
  payload: { name: string; path: string },
): Promise<SourceOut> {
  return apiFetch<SourceOut>(`/api/v1/projects/${projectId}/sources/tail`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function updateSource(
  sourceId: string,
  payload: { name?: string; pattern?: string; status?: "active" | "disabled" },
): Promise<SourceOut> {
  return apiFetch<SourceOut>(`/api/v1/sources/${sourceId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function deleteSource(sourceId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/sources/${sourceId}`, { method: "DELETE" });
}

export function watchStart(sourceId: string): Promise<{ source_id: string; status: string }> {
  return apiFetch(`/api/v1/sources/${sourceId}/watch/start`, { method: "POST" });
}

export function watchStop(sourceId: string): Promise<{ source_id: string; status: string }> {
  return apiFetch(`/api/v1/sources/${sourceId}/watch/stop`, { method: "POST" });
}

export function triggerScan(sourceId: string): Promise<{ files: unknown[] }> {
  return apiFetch(`/api/v1/sources/${sourceId}/scan`, { method: "POST" });
}

export function listAllowlist(): Promise<AllowlistEntry[]> {
  return apiFetch<AllowlistEntry[]>("/api/v1/admin/scan-allowlist");
}

export function addAllowlist(path: string): Promise<{ id: string; path: string }> {
  return apiFetch("/api/v1/admin/scan-allowlist", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export function removeAllowlist(entryId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/admin/scan-allowlist/${entryId}`, { method: "DELETE" });
}