import { apiFetch } from "@/api/client";
import type { HealthResponse } from "@/types/api";

export function getHealth(): Promise<HealthResponse> {
  return apiFetch<HealthResponse>("/api/v1/health");
}

export function getLiveness(): Promise<{ status: string }> {
  return apiFetch<{ status: string }>("/api/v1/health/live");
}
