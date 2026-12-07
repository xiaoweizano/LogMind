import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const clientMock = vi.hoisted(() => ({
  apiFetch: vi.fn(),
}));

vi.mock("@/api/client", () => ({
  ApiError: class ApiError extends Error {
    code: string;
    constructor(code: string, message: string) {
      super(message);
      this.code = code;
    }
  },
  apiFetch: (...args: unknown[]) => clientMock.apiFetch(...args),
}));

import AuditLogView from "@/views/AuditLogView.vue";

function mountView() {
  return mount(AuditLogView);
}

const auditRow = {
  id: "a-1",
  actor_user_id: "u-1",
  project_id: "p-1",
  action: "auth.login",
  resource_type: null,
  resource_id: null,
  outcome: "success",
  ip_address: "10.0.0.1",
  created_at: "2026-06-01T10:00:00Z",
};

describe("AuditLogView", () => {
  beforeEach(() => {
    clientMock.apiFetch.mockReset();
  });

  it("渲染审计行（操作/结果）", async () => {
    clientMock.apiFetch.mockResolvedValue({ items: [auditRow], total: 1, limit: 50, offset: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("auth.login");
    expect(wrapper.text()).toContain("success");
    expect(wrapper.text()).toContain("10.0.0.1");
  });

  it("空结果时表格无数据行", async () => {
    clientMock.apiFetch.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.findAll(".el-table__row").length).toBe(0);
  });

  it("加载失败展示错误", async () => {
    clientMock.apiFetch.mockRejectedValue(new Error("加载审计日志失败：403"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("加载审计日志失败：403");
  });

  it("按操作前缀查询携带 action 参数", async () => {
    clientMock.apiFetch.mockResolvedValue({ items: [], total: 0, limit: 50, offset: 0 });
    const wrapper = mountView();
    await flushPromises();
    await wrapper.find("input").setValue("ai_analysis");
    await wrapper.find("button").trigger("click");
    await flushPromises();
    const lastUrl = String(clientMock.apiFetch.mock.calls.at(-1)?.[0]);
    expect(lastUrl).toContain("action=ai_analysis");
  });
});