import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { HealthResponse } from "@/types/api";

const getHealthMock = vi.fn();
vi.mock("@/api/health", () => ({
  getHealth: (...args: unknown[]) => getHealthMock(...args),
}));

import HomeView from "@/views/HomeView.vue";

const degradedHealth: HealthResponse = {
  status: "degraded",
  app_env: "dev",
  version: "0.1.0",
  components: {
    postgres: { status: "ok", error: null, latency_ms: 3 },
    redis: { status: "unavailable", error: "Connection refused", latency_ms: 1 },
    clickhouse: { status: "unavailable", error: "Connection refused", latency_ms: 1 },
    opensearch: { status: "unavailable", error: "Connection refused", latency_ms: 1 },
  },
};

describe("HomeView", () => {
  beforeEach(() => {
    getHealthMock.mockReset();
  });

  it("加载态渲染骨架屏", () => {
    getHealthMock.mockReturnValue(new Promise(() => {}));
    const wrapper = mount(HomeView);
    expect(wrapper.find(".home-loading").exists()).toBe(true);
  });

  it("degraded 状态展示告警与组件标签", async () => {
    getHealthMock.mockResolvedValue(degradedHealth);
    const wrapper = mount(HomeView);
    await flushPromises();
    expect(wrapper.text()).toContain("部分依赖服务不可用");
    expect(wrapper.text()).toContain("PostgreSQL（元数据）");
    expect(wrapper.text()).toContain("不可用");
    expect(getHealthMock).toHaveBeenCalledTimes(1);
  });

  it("请求失败展示错误与重试入口", async () => {
    getHealthMock.mockRejectedValue(new Error("网络错误，无法连接服务"));
    const wrapper = mount(HomeView);
    await flushPromises();
    expect(wrapper.text()).toContain("网络错误，无法连接服务");
    expect(wrapper.find("button").exists()).toBe(true);
  });
});
