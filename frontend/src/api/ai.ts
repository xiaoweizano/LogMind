import { apiFetch } from "@/api/client";

export interface ProviderConfig {
  id: string;
  name: string;
  provider_type: string;
  base_url: string;
  model: string;
  enabled: boolean;
  is_local: boolean;
  max_tokens: number;
  timeout_seconds: number;
  api_key_set: boolean;
}

export interface AnalysisResult {
  summary?: string;
  observations?: Array<{ statement: string; evidence_refs: string[] }>;
  hypotheses?: Array<{ statement: string; confidence: string; reasoning: string; evidence_refs: string[] }>;
  alternative_causes?: string[];
  unknowns?: string[];
  recommendations?: Array<{ action: string; reason: string; risk: string }>;
  dropped_evidence_refs?: string[];
  omitted_summary?: string;
  redaction_mapping?: Record<string, string>;
}

export interface AiAnalysis {
  id: string;
  analysis_type: string;
  provider: string;
  model: string;
  prompt_version: string;
  redaction_policy_version: string;
  status: string;
  result: AnalysisResult;
  chat: Array<{ question: string; answer: string }>;
  token_input: number;
  token_output: number;
  estimated_cost: number | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
}

export function listProviders(): Promise<ProviderConfig[]> {
  return apiFetch<ProviderConfig[]>("/api/v1/admin/ai/providers");
}

export function upsertProvider(
  providerId: string,
  payload: {
    name: string;
    provider_type: string;
    base_url: string;
    api_key?: string;
    model: string;
    enabled: boolean;
  },
): Promise<ProviderConfig> {
  return apiFetch<ProviderConfig>(`/api/v1/admin/ai/providers/${providerId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function getAiPolicy(projectId: string): Promise<{ cloud_enabled?: boolean }> {
  return apiFetch(`/api/v1/projects/${projectId}/ai-policy`);
}

export function putAiPolicy(projectId: string, cloudEnabled: boolean): Promise<unknown> {
  return apiFetch(`/api/v1/projects/${projectId}/ai-policy`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ cloud_enabled: cloudEnabled }),
  });
}

export function previewAnalysis(
  projectId: string,
  payload: { provider_id: string; incident_id?: string | null; anomaly_group_id?: string | null },
): Promise<{
  evidence_count: number;
  evidence_index: Record<string, string>;
  redacted_preview: string;
  redaction_mapping: Record<string, string>;
  omitted_summary: string;
  cloud_allowed: boolean | null;
  provider_is_local: boolean | null;
}> {
  return apiFetch(`/api/v1/projects/${projectId}/ai-analyses/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createAnalysis(
  projectId: string,
  payload: {
    provider_id: string;
    analysis_type: string;
    incident_id?: string | null;
    anomaly_group_id?: string | null;
    question: string;
    confirmed: boolean;
  },
): Promise<AiAnalysis> {
  return apiFetch<AiAnalysis>(`/api/v1/projects/${projectId}/ai-analyses`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function chatAnalysis(analysisId: string, question: string): Promise<{ answer: string }> {
  return apiFetch<{ answer: string }>(`/api/v1/ai-analyses/${analysisId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}
