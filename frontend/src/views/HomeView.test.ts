import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DashboardData } from "@/api/reports";

const reportsApiMock = vi.hoisted(() => ({
  getDashboard: vi.fn(),
  getDashboardLayout: vi.fn(),
  saveDashboardLayout: vi.fn(),
  queryPanelData: vi.fn(),
}));

vi.mock("@/api/reports", () => reportsApiMock);

const metricsApiMock = vi.hoisted(() => ({ getSystemMetrics: vi.fn() }));
const healthApiMock = vi.hoisted(() => ({ getHealth: vi.fn() }));
vi.mock("@/api/metrics", () => metricsApiMock);
vi.mock("@/api/health", () => healthApiMock);

import HomeView from "@/views/HomeView.vue";

const dashboardFixture: DashboardData = {
  window: { start: "2026-06-01T00:00:00Z", end: "2026-06-02T00:00:00Z" },
  totals: { total: 120, error: 18, warning: 9 },
  trend: [
    { bucket: "2026-06-01T10:00:00Z", count: 80 },
    { bucket: "2026-06-01T11:00:00Z", count: 40 },
  ],
  open_anomalies: 3,
  open_incidents: 1,
  queued_tasks: 0,
  recent_tasks: [],
};

const layoutFixture = {
  panels: [
    { panel: "totals", size: "sm" },
    { panel: "trend", size: "lg" },
    { panel: "counts", size: "sm" },
    { panel: "tasks", size: "md" },
  ],
  available: ["totals", "trend", "counts", "tasks", "health", "custom_query"],
  sizes: ["sm", "md", "lg"],
  is_default: true,
};

function mountView() {
  return mount(HomeView, {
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

describe("HomeView（工作台）", () => {
  beforeEach(() => {
    reportsApiMock.getDashboard.mockReset();
    reportsApiMock.getDashboardLayout.mockReset().mockResolvedValue(layoutFixture);
    reportsApiMock.saveDashboardLayout.mockReset();
    reportsApiMock.queryPanelData.mockReset();
    metricsApiMock.getSystemMetrics.mockReset();
    healthApiMock.getHealth.mockReset();
    metricsApiMock.getSystemMetrics.mockRejectedValue(new Error("not admin"));
    healthApiMock.getHealth.mockRejectedValue(new Error("skip"));
  });

  it("加载态渲染骨架屏", () => {
    reportsApiMock.getDashboard.mockReturnValue(new Promise(() => {}));
    const wrapper = mountView();
    expect(wrapper.find(".el-skeleton").exists()).toBe(true);
  });

  it("数据加载后展示统计卡片与趋势", async () => {
    reportsApiMock.getDashboard.mockResolvedValue(dashboardFixture);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("120");
    expect(wrapper.text()).toContain("18");
    expect(wrapper.text()).toContain("待处理异常组");
    expect(wrapper.findAll(".trend-bar").length).toBe(2);
  });

  it("请求失败展示错误信息", async () => {
    reportsApiMock.getDashboard.mockRejectedValue(new Error("网络错误，无法连接服务"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("网络错误，无法连接服务");
  });

  it("按服务端布局顺序渲染面板", async () => {
    reportsApiMock.getDashboard.mockResolvedValue(dashboardFixture);
    reportsApiMock.getDashboardLayout.mockResolvedValue({
      ...layoutFixture,
      panels: [
        { panel: "counts", size: "sm" },
        { panel: "totals", size: "sm" },
      ],
    });
    const wrapper = mountView();
    await flushPromises();
    const text = wrapper.text();
    expect(text.indexOf("待处理异常组")).toBeLessThan(text.indexOf("近 24h 事件"));
    expect(reportsApiMock.getDashboardLayout).toHaveBeenCalledWith("p-1");
  });

  it("编辑布局并保存调用 saveDashboardLayout", async () => {
    reportsApiMock.getDashboard.mockResolvedValue(dashboardFixture);
    const wrapper = mountView();
    await flushPromises();
    const editButton = wrapper.findAll("button").find((b) => b.text() === "自定义布局");
    expect(editButton).toBeTruthy();
    await editButton!.trigger("click");
    const saveButton = wrapper.findAll("button").find((b) => b.text() === "保存");
    expect(saveButton).toBeTruthy();
    await saveButton!.trigger("click");
    await flushPromises();
    expect(reportsApiMock.saveDashboardLayout).toHaveBeenCalledTimes(1);
    const [projectId, panels] = reportsApiMock.saveDashboardLayout.mock.calls[0]!;
    expect(projectId).toBe("p-1");
    expect(panels.length).toBe(4);
  });
});
