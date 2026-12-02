/** API 类型定义。与后端 Pydantic schema 对应（OpenAPI 为准）。 */

export type ProjectRole = "project_admin" | "analyst" | "viewer";
export type GlobalRole = "system_admin" | "user";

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

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface Membership {
  project_id: string;
  project_name: string;
  role: ProjectRole;
}

export interface CurrentUser {
  id: string;
  email: string;
  display_name: string;
  global_role: GlobalRole;
  status: string;
  memberships: Membership[];
}

export interface UserOut {
  id: string;
  email: string;
  display_name: string;
  global_role: GlobalRole;
  status: "active" | "disabled";
  created_at: string;
  last_login_at: string | null;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetail extends Project {
  my_role: ProjectRole | null;
  member_count: number;
}

export interface MemberOut {
  user_id: string;
  email: string;
  display_name: string;
  role: ProjectRole;
  added_at: string;
}
