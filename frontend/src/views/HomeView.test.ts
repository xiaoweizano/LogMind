import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DashboardData } from "@/api/reports";

const reportsApiMock = vi.hoisted(() => ({
  getDashboard: vi.fn(),
}));

vi.mock("@/api/reports", () => ({
  getDashboard: (...args: unknown[]) => reportsApiMock.getDashboard(...args),
}));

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
});
