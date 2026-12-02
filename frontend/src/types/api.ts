/** API 类型定义。与后端 Pydantic schema 对应（OpenAPI 为准）。 */

export interface HealthComponent {
  status: "ok" | "unavailable";
  error: string | null;
  latency_ms: number | null;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  app_env: string;
  version: string;
  components: Record<string, HealthComponent>;
}

export interface ErrorEnvelope {
  error: {
    code: string;
    message: string;
    request_id: string;
    details?: unknown;
  };
}
