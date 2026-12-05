import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const anomaliesApiMock = vi.hoisted(() => ({
  listAnomalyGroups: vi.fn(),
  listIncidents: vi.fn(),
  updateGroupStatus: vi.fn(),
  updateIncidentStatus: vi.fn(),
  getIncidentRelations: vi.fn(),
  getIncidentTimeline: vi.fn(),
}));

const logsApiMock = vi.hoisted(() => ({
  getEvent: vi.fn(),
}));

vi.mock("@/api/anomalies", () => anomaliesApiMock);
vi.mock("@/api/logs", () => logsApiMock);

import AnomaliesView from "@/views/AnomaliesView.vue";

function mountView() {
  return mount(AnomaliesView, {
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

const groupFixture = {
  id: "g-1",
  project_id: "p-1",
  fingerprint: "fp",
  title: "[规则] error-level: ERROR",
  severity: "high",
  status: "open",
  first_seen_at: "2026-06-01T10:00:00Z",
  last_seen_at: "2026-06-01T11:00:00Z",
  occurrence_count: 12,
  detector_type: "rule",
  sample_event_ids: ["ev-1", "ev-2"],
};

const incidentFixture = {
  id: "i-1",
  project_id: "p-1",
  title: "[推断] 关联异常",
  severity: "high",
  status: "open",
  first_seen_at: "2026-06-01T10:00:00Z",
  last_seen_at: "2026-06-01T11:00:00Z",
  summary: "启发式推断",
};

describe("AnomaliesView", () => {
  beforeEach(() => {
    Object.values(anomaliesApiMock).forEach((fn) => fn.mockReset());
    logsApiMock.getEvent.mockReset();
  });

  it("空数据展示两个标签页计数为 0", async () => {
    anomaliesApiMock.listAnomalyGroups.mockResolvedValue({ items: [], total: 0 });
    anomaliesApiMock.listIncidents.mockResolvedValue({ items: [], total: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("异常组（0）");
    expect(wrapper.text()).toContain("问题事件（0）");
  });

  it("渲染异常组行与问题事件行", async () => {
    anomaliesApiMock.listAnomalyGroups.mockResolvedValue({
      items: [groupFixture],
      total: 1,
    });
    anomaliesApiMock.listIncidents.mockResolvedValue({
      items: [incidentFixture],
      total: 1,
    });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("[规则] error-level: ERROR");
    expect(wrapper.text()).toContain("异常组（1）");
    expect(wrapper.text()).toContain("问题事件（1）");
    expect(wrapper.text()).toContain("启发式推断（时间窗重叠），非确定因果");
  });

  it("加载失败展示错误信息", async () => {
    anomaliesApiMock.listAnomalyGroups.mockRejectedValue(new Error("网络错误，无法连接服务"));
    anomaliesApiMock.listIncidents.mockResolvedValue({ items: [], total: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("网络错误，无法连接服务");
  });
});