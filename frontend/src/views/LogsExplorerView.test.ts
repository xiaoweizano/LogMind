import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const logsApiMock = vi.hoisted(() => ({
  searchLogs: vi.fn(),
  getEventContext: vi.fn(),
  getEvent: vi.fn(),
  exportLogs: vi.fn(),
}));

vi.mock("@/api/logs", () => logsApiMock);

import LogsExplorerView from "@/views/LogsExplorerView.vue";

function mountView() {
  return mount(LogsExplorerView, {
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

describe("LogsExplorerView（检索导出）", () => {
  beforeEach(() => {
    logsApiMock.searchLogs.mockReset();
    logsApiMock.exportLogs.mockReset();
  });

  it("渲染导出格式选择与导出按钮", () => {
    const wrapper = mountView();
    const buttons = wrapper.findAll("button").map((b) => b.text());
    expect(buttons.some((t) => t.includes("导出全部结果"))).toBe(true);
    expect(wrapper.text()).toContain("按当前查询条件导出");
  });

  it("点击导出调用 exportLogs 并携带当前格式", async () => {
    logsApiMock.exportLogs.mockResolvedValue({
      blob: new Blob(["a,b\n"], { type: "text/csv" }),
      filename: "logmind-export.csv",
    });
    const wrapper = mountView();
    const exportButton = wrapper
      .findAll("button")
      .find((b) => b.text().includes("导出全部结果"));
    expect(exportButton).toBeTruthy();
    await exportButton!.trigger("click");
    await flushPromises();
    expect(logsApiMock.exportLogs).toHaveBeenCalledTimes(1);
    const [projectId, params] = logsApiMock.exportLogs.mock.calls[0]!;
    expect(projectId).toBe("p-1");
    expect(params.format).toBe("csv");
    expect(params.time_start).toBeTruthy();
  });
});
