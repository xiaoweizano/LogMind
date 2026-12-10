import { apiFetch, apiFetchBlob } from "@/api/client";
import type { BlobResult } from "@/api/client";

export interface SearchEvent {
  event_id: string;
  event_time: string | null;
  level: string;
  service: string;
  host: string;
  logger: string | null;
  trace_id: string | null;
  message: string;
  parser_name: string;
  parse_status: string;
  raw_preview: string | null;
  file_id: string;
  byte_start: number;
  byte_end: number;
  line_start: number;
  line_end: number;
}

export interface SearchResponse {
  events: SearchEvent[];
  next_cursor: string | null;
}

export function searchLogs(payload: {
  query: string;
  level?: string | null;
  service?: string | null;
  host?: string | null;
  trace_id?: string | null;
  time_start: string;
  time_end: string;
  limit?: number;
  cursor?: string | null;
  projectId: string;
}): Promise<SearchResponse> {
  const { projectId, ...body } = payload;
  return apiFetch<SearchResponse>(`/api/v1/projects/${projectId}/logs/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getEvent(projectId: string, eventId: string): Promise<SearchEvent> {
  return apiFetch<SearchEvent>(
    `/api/v1/events/${eventId}?project_id=${projectId}`,
  );
}

export function getEventContext(
  projectId: string,
  eventId: string,
  before = 10,
  after = 10,
): Promise<{ events: SearchEvent[]; anchor_event_id: string }> {
  return apiFetch(
    `/api/v1/events/${eventId}/context?project_id=${projectId}&before=${before}&after=${after}`,
  );
}

export interface ExportParams {
  query: string;
  level?: string | null;
  service?: string | null;
  host?: string | null;
  trace_id?: string | null;
  time_start: string;
  time_end: string;
  format: "csv" | "jsonl";
}

/** 检索结果导出（CSV/JSONL）：服务端分页循环，流式返回。 */
export function exportLogs(projectId: string, params: ExportParams): Promise<BlobResult> {
  return apiFetchBlob(`/api/v1/projects/${projectId}/logs/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}
