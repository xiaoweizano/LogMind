import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const filesApiMock = vi.hoisted(() => ({
  listTasks: vi.fn(),
}));

vi.mock("@/api/files", () => filesApiMock);

import TasksView from "@/views/TasksView.vue";

function mountView() {
  return mount(TasksView, {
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

const taskFixture = {
  id: "t-1",
  project_id: "p-1",
  source_id: "s-1",
  log_file_id: "f-1",
  status: "succeeded",
  bytes_total: 1000,
  bytes_processed: 1000,
  events_parsed: 42,
  events_written: 42,
  parse_errors: 0,
  current_stage: "done",
  error_code: null,
  error_message: null,
  started_at: "2026-06-01T10:00:00Z",
  finished_at: "2026-06-01T10:01:00Z",
  created_at: "2026-06-01T09:59:00Z",
};

describe("TasksView", () => {
  beforeEach(() => {
    filesApiMock.listTasks.mockReset();
  });

  it("空任务展示提示", async () => {
    filesApiMock.listTasks.mockResolvedValue({ items: [], total: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("暂无导入任务");
  });

  it("渲染任务行（状态/字节/事件）", async () => {
    filesApiMock.listTasks.mockResolvedValue({ items: [taskFixture], total: 1 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("succeeded");
    expect(wrapper.text()).toContain("1000 / 1000");
    expect(wrapper.text()).toContain("共 1 个任务");
  });

  it("加载失败展示错误", async () => {
    filesApiMock.listTasks.mockRejectedValue(new Error("服务不可用"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("服务不可用");
  });
});