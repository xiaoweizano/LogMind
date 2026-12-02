import { apiFetch } from "@/api/client";
import type { Page, UserOut } from "@/types/api";

export interface UserCreatePayload {
  email: string;
  display_name: string;
  password: string;
  global_role?: "system_admin" | "user";
}

export interface UserUpdatePayload {
  display_name?: string;
  status?: "active" | "disabled";
  password?: string;
  global_role?: "system_admin" | "user";
}

export function listUsers(params?: { limit?: number; offset?: number }): Promise<Page<UserOut>> {
  const query = new URLSearchParams();
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch<Page<UserOut>>(`/api/v1/users${qs ? `?${qs}` : ""}`);
}

export function createUser(payload: UserCreatePayload): Promise<UserOut> {
  return apiFetch<UserOut>("/api/v1/users", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function updateUser(userId: string, payload: UserUpdatePayload): Promise<UserOut> {
  return apiFetch<UserOut>(`/api/v1/users/${userId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}
