import { apiFetch } from "@/api/client";

export interface SystemMetrics {
  requests: {
    uptime_seconds: number;
    total: number;
    by_status: Record<string, number>;
    error_rate: number;
    latency_avg_ms: number;
    latency_max_ms: number;
    latency_buckets: Record<string, number>;
  };
  ingestion_tasks: Record<string, number | string> | { error?: string };
  celery_queue_depth: number | { error?: string };
  process: { rss_mb?: number; cpu_percent?: number; error?: string };
  disk: {
    path?: string;
    total_gb?: number;
    used_gb?: number;
    free_gb?: number;
    error?: string;
  };
  scheduler?: {
    last_heartbeat_at?: string | null;
    age_seconds?: number | null;
    stale?: boolean;
    error?: string;
  };
  data_sources?: Record<string, number | string>;
  notifications?: Record<string, number | string>;
  ai_24h: {
    analyses?: number;
    tokens_input?: number;
    tokens_output?: number;
    error?: string;
  };
}

export function getSystemMetrics(): Promise<SystemMetrics> {
  return apiFetch<SystemMetrics>("/api/v1/admin/metrics");
}
