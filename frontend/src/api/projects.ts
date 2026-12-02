import { apiFetch } from "@/api/client";
import type { MemberOut, Page, Project, ProjectDetail, ProjectRole } from "@/types/api";

export function listProjects(params?: { limit?: number; offset?: number }): Promise<Page<Project>> {
  const query = new URLSearchParams();
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch<Page<Project>>(`/api/v1/projects${qs ? `?${qs}` : ""}`);
}

export function createProject(name: string, description = ""): Promise<ProjectDetail> {
  return apiFetch<ProjectDetail>("/api/v1/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, description }),
  });
}

export function getProject(projectId: string): Promise<ProjectDetail> {
  return apiFetch<ProjectDetail>(`/api/v1/projects/${projectId}`);
}

export function listMembers(projectId: string): Promise<MemberOut[]> {
  return apiFetch<MemberOut[]>(`/api/v1/projects/${projectId}/members`);
}

export function addMember(
  projectId: string,
  payload: { email?: string; user_id?: string; role: ProjectRole },
): Promise<MemberOut> {
  return apiFetch<MemberOut>(`/api/v1/projects/${projectId}/members`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function removeMember(projectId: string, userId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/projects/${projectId}/members/${userId}`, {
    method: "DELETE",
  });
}
