import { apiFetch } from "@/api/client";

export type ChannelType = "slack" | "wecom" | "dingtalk" | "feishu" | "custom";
export type NotificationEvent =
  | "anomaly_group.created"
  | "incident.created"
  | "incident.status_changed";
export type MinSeverity = "critical" | "high" | "medium" | "low" | "info";

export interface ChannelOut {
  id: string;
  project_id: string;
  name: string;
  channel_type: ChannelType;
  url: string;
  has_secret: boolean;
  events: NotificationEvent[];
  min_severity: MinSeverity | null;
  enabled: boolean;
  last_sent_at: string | null;
  last_error: string | null;
  created_at: string;
}

export interface ChannelPayload {
  name: string;
  channel_type: ChannelType;
  url: string;
  secret?: string;
  events: NotificationEvent[];
  min_severity: MinSeverity | null;
  enabled: boolean;
}

export interface DeliveryOut {
  id: string;
  channel_id: string;
  event_type: string;
  status: "pending" | "sent" | "failed" | "gave_up";
  attempts: number;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
}

export function listChannels(projectId: string): Promise<ChannelOut[]> {
  return apiFetch<ChannelOut[]>(`/api/v1/projects/${projectId}/notification-channels`);
}

export function createChannel(projectId: string, payload: ChannelPayload): Promise<ChannelOut> {
  return apiFetch<ChannelOut>(`/api/v1/projects/${projectId}/notification-channels`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function updateChannel(
  projectId: string,
  channelId: string,
  payload: Partial<ChannelPayload>,
): Promise<ChannelOut> {
  return apiFetch<ChannelOut>(
    `/api/v1/projects/${projectId}/notification-channels/${channelId}`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
}

export function deleteChannel(projectId: string, channelId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/projects/${projectId}/notification-channels/${channelId}`, {
    method: "DELETE",
  });
}

export function testChannel(
  projectId: string,
  channelId: string,
): Promise<{ ok: boolean; error: string | null }> {
  return apiFetch(`/api/v1/projects/${projectId}/notification-channels/${channelId}/test`, {
    method: "POST",
  });
}

export function listDeliveries(
  projectId: string,
  params: { status?: string; limit?: number; offset?: number } = {},
): Promise<{ total: number; items: DeliveryOut[] }> {
  const query = new URLSearchParams();
  if (params.status) query.set("status", params.status);
  query.set("limit", String(params.limit ?? 50));
  query.set("offset", String(params.offset ?? 0));
  return apiFetch(`/api/v1/projects/${projectId}/notification-deliveries?${query}`);
}
