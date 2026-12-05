import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const reportsApiMock = vi.hoisted(() => ({
  listReports: vi.fn(),
  createReport: vi.fn(),
  deleteReport: vi.fn(),
}));

vi.mock("@/api/reports", () => reportsApiMock);

import ReportsView from "@/views/ReportsView.vue";

function mountView() {
  return mount(ReportsView, {
    global: {
      plugins: [
        createTestingPinia({
          createSpy: vi.fn,
          initialState: {
            auth: { currentProjectId: "p-1", loaded: true, user: null, isSystemAdmin: false },
          },
        }),
      ],
    },
  });
}

const reportFixture = {
  id: "r-1",
  project_id: "p-1",
  title: "窗口报告",
  window_start: "2026-06-01T00:00:00Z",
  window_end: "2026-06-02T00:00:00Z",
  formats: ["html", "json", "csv"],
  status: "ready",
  created_at: "2026-06-02T00:00:00Z",
};

describe("ReportsView", () => {
  beforeEach(() => {
    Object.values(reportsApiMock).forEach((fn) => fn.mockReset());
  });

  it("空报告展示提示", async () => {
    reportsApiMock.listReports.mockResolvedValue([]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("还没有报告");
  });

  it("渲染报告行与下载链接（随机文件名路径）", async () => {
    reportsApiMock.listReports.mockResolvedValue([reportFixture]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("窗口报告");
    const hrefs = wrapper.findAll("a").map((a) => a.attributes("href"));
    expect(hrefs.some((h) => h?.includes("/api/v1/reports/r-1/download?fmt=html"))).toBe(true);
    expect(hrefs.some((h) => h?.includes("fmt=json"))).toBe(true);
  });

  it("加载失败展示错误", async () => {
    reportsApiMock.listReports.mockRejectedValue(new Error("加载失败：权限不足"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("加载失败：权限不足");
  });
});