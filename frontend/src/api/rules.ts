import { apiFetch } from "@/api/client";

export type MatchType = "level" | "keyword" | "exception";
export type RuleSeverity = "info" | "low" | "medium" | "high" | "critical";

export interface RuleOut {
  id: string;
  project_id: string | null;
  name: string;
  match_type: MatchType;
  pattern: string;
  severity: RuleSeverity;
  enabled: boolean;
  version: number;
}

export interface RuleCreatePayload {
  name: string;
  match_type: MatchType;
  pattern: string;
  severity: RuleSeverity;
}

export function listProjectRules(
  projectId: string,
  includeGlobal = true,
): Promise<RuleOut[]> {
  return apiFetch<RuleOut[]>(
    `/api/v1/projects/${projectId}/detection-rules?include_global=${includeGlobal}`,
  );
}

export function createProjectRule(
  projectId: string,
  payload: RuleCreatePayload,
): Promise<RuleOut> {
  return apiFetch<RuleOut>(`/api/v1/projects/${projectId}/detection-rules`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function updateProjectRule(
  projectId: string,
  ruleId: string,
  payload: Partial<{ pattern: string; severity: RuleSeverity; enabled: boolean; name: string }>,
): Promise<RuleOut> {
  return apiFetch<RuleOut>(`/api/v1/projects/${projectId}/detection-rules/${ruleId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function deleteProjectRule(projectId: string, ruleId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/projects/${projectId}/detection-rules/${ruleId}`, {
    method: "DELETE",
  });
}

/** 全局规则（System Admin）：列表/新建/更新/删除 */
export function listGlobalRules(): Promise<RuleOut[]> {
  return apiFetch<RuleOut[]>("/api/v1/detection-rules");
}

export function createGlobalRule(payload: RuleCreatePayload): Promise<RuleOut> {
  return apiFetch<RuleOut>("/api/v1/detection-rules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function updateGlobalRule(
  ruleId: string,
  payload: Partial<{ pattern: string; severity: RuleSeverity; enabled: boolean; name: string }>,
): Promise<RuleOut> {
  return apiFetch<RuleOut>(`/api/v1/detection-rules/${ruleId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function deleteGlobalRule(ruleId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/detection-rules/${ruleId}`, { method: "DELETE" });
}