import { apiFetch } from "@/api/client";

export interface AnomalyGroup {
  id: string;
  project_id: string;
  fingerprint: string;
  title: string;
  severity: string;
  status: string;
  first_seen_at: string;
  last_seen_at: string;
  occurrence_count: number;
  detector_type: string;
  sample_event_ids: string[];
}

export interface Incident {
  id: string;
  project_id: string;
  title: string;
  severity: string;
  status: string;
  first_seen_at: string;
  last_seen_at: string;
  summary: string;
}

export interface IncidentRelation {
  anomaly_group_id: string;
  relation_type: string;
  relation_reason: string;
  confidence_label: string;
}

export interface TimelineResponse {
  window: { start: string; end: string };
  anomaly_groups: AnomalyGroup[];
  events: Array<{ event_id: string; event_time: string | null; level: string; message: string }>;
}

export function listAnomalyGroups(
  projectId: string,
  params?: { status?: string; limit?: number; offset?: number },
): Promise<{ items: AnomalyGroup[]; total: number }> {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch(`/api/v1/projects/${projectId}/anomaly-groups${qs ? `?${qs}` : ""}`);
}

export function updateGroupStatus(groupId: string, status: string): Promise<AnomalyGroup> {
  return apiFetch(`/api/v1/anomaly-groups/${groupId}/status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export function listIncidents(
  projectId: string,
  params?: { status?: string; limit?: number; offset?: number },
): Promise<{ items: Incident[]; total: number }> {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch(`/api/v1/projects/${projectId}/incidents${qs ? `?${qs}` : ""}`);
}

export function updateIncidentStatus(incidentId: string, status: string): Promise<Incident> {
  return apiFetch(`/api/v1/incidents/${incidentId}/status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export function getIncidentRelations(incidentId: string): Promise<IncidentRelation[]> {
  return apiFetch(`/api/v1/incidents/${incidentId}/events`);
}

export function getIncidentTimeline(incidentId: string): Promise<TimelineResponse> {
  return apiFetch(`/api/v1/incidents/${incidentId}/timeline`);
}
