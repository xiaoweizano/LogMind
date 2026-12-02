import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

const authApiMock = vi.hoisted(() => ({
  login: vi.fn(),
  logout: vi.fn(),
  fetchMe: vi.fn(),
  changePassword: vi.fn(),
}));

vi.mock("@/api/auth", () => authApiMock);

import { useAuthStore } from "@/stores/auth";
import type { CurrentUser } from "@/types/api";

const fixtureUser: CurrentUser = {
  id: "u-1",
  email: "admin@test.local",
  display_name: "管理员",
  global_role: "system_admin",
  status: "active",
  memberships: [
    { project_id: "p-1", project_name: "演示项目", role: "project_admin" },
    { project_id: "p-2", project_name: "另一项目", role: "viewer" },
  ],
};

describe("auth store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    authApiMock.login.mockReset();
    authApiMock.logout.mockReset();
    authApiMock.fetchMe.mockReset();
  });

  it("login 成功后写入用户并定位首个项目", async () => {
    authApiMock.login.mockResolvedValue(fixtureUser);
    const store = useAuthStore();
    await store.login("admin@test.local", "whatever");
    expect(store.user?.email).toBe("admin@test.local");
    expect(store.loaded).toBe(true);
    expect(store.currentProjectId).toBe("p-1");
    expect(store.isSystemAdmin).toBe(true);
    expect(store.roleIn("p-2")).toBe("viewer");
    expect(store.roleIn("p-x")).toBeNull();
  });

  it("logout 清空会话状态", async () => {
    authApiMock.login.mockResolvedValue(fixtureUser);
    authApiMock.logout.mockResolvedValue(undefined);
    const store = useAuthStore();
    await store.login("admin@test.local", "whatever");
    await store.logout();
    expect(store.user).toBeNull();
    expect(store.currentProjectId).toBeNull();
    expect(store.isSystemAdmin).toBe(false);
  });

  it("fetchMe 失败时用户置空且标记已加载", async () => {
    authApiMock.fetchMe.mockRejectedValue(new Error("401"));
    const store = useAuthStore();
    await store.fetchMe();
    expect(store.user).toBeNull();
    expect(store.loaded).toBe(true);
    expect(store.isSystemAdmin).toBe(false);
  });
});
