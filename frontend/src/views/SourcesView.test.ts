import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const sourcesApiMock = vi.hoisted(() => ({
  listSources: vi.fn(),
  listAllowlist: vi.fn(),
  createDirectorySource: vi.fn(),
  createDockerSource: vi.fn(),
  createTailSource: vi.fn(),
  updateSource: vi.fn(),
  deleteSource: vi.fn(),
  watchStart: vi.fn(),
  watchStop: vi.fn(),
  triggerScan: vi.fn(),
  addAllowlist: vi.fn(),
  removeAllowlist: vi.fn(),
}));

vi.mock("@/api/sources", () => sourcesApiMock);

import SourcesView from "@/views/SourcesView.vue";

function mountView(isSystemAdmin = false) {
  const wrapper = mount(SourcesView, {
    global: {
      plugins: [
        createTestingPinia({
          createSpy: vi.fn,
          initialState: {
            auth: {
              currentProjectId: "p-1",
              loaded: true,
              user: isSystemAdmin
                ? {
                    id: "u-1",
                    email: "admin@test.local",
                    display_name: "admin",
                    global_role: "system_admin",
                    status: "active",
                    memberships: [],
                  }
                : null,
            },
          },
        }),
      ],
    },
  });
  return wrapper;
}

const dirSource = {
  id: "s-1",
  project_id: "p-1",
  name: "app-logs",
  source_type: "directory" as const,
  config: { path: "/var/log/app", pattern: "*.log" },
  status: "active" as const,
};

const uploadSource = {
  id: "s-2",
  project_id: "p-1",
  name: "uploaded.log",
  source_type: "upload" as const,
  config: {},
  status: "active" as const,
};

describe("SourcesView", () => {
  beforeEach(() => {
    Object.values(sourcesApiMock).forEach((fn) => fn.mockReset());
    sourcesApiMock.listAllowlist.mockResolvedValue([]);
  });

  it("空数据源展示提示", async () => {
    sourcesApiMock.listSources.mockResolvedValue([]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("暂无数据源");
  });

  it("渲染目录源路径与上传源标签", async () => {
    sourcesApiMock.listSources.mockResolvedValue([dirSource, uploadSource]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("app-logs");
    expect(wrapper.text()).toContain("/var/log/app · *.log");
    expect(wrapper.text()).toContain("目录采集");
    expect(wrapper.text()).toContain("上传");
  });

  it("非系统管理员看不到 allowlist 区块", async () => {
    sourcesApiMock.listSources.mockResolvedValue([dirSource]);
    const wrapper = mountView(false);
    await flushPromises();
    expect(wrapper.text()).not.toContain("允许扫描目录（allowlist）");
  });

  it("系统管理员可见 allowlist 区块", async () => {
    sourcesApiMock.listSources.mockResolvedValue([]);
    sourcesApiMock.listAllowlist.mockResolvedValue([
      { id: "a-1", path: "/var/log", enabled: true },
    ]);
    const wrapper = mountView(true);
    await flushPromises();
    expect(wrapper.text()).toContain("允许扫描目录（allowlist）");
    expect(wrapper.text()).toContain("/var/log");
  });

  it("Docker 与 tail 源显示对应类型与配置摘要", async () => {
    sourcesApiMock.listSources.mockResolvedValue([
      {
        id: "s-3",
        project_id: "p-1",
        name: "docker-app",
        source_type: "docker_json_file" as const,
        config: { container_log_dir: "/host/docker/containers" },
        status: "active" as const,
      },
      {
        id: "s-4",
        project_id: "p-1",
        name: "app-tail",
        source_type: "file_tail" as const,
        config: { path: "/var/log/app/app.log" },
        status: "disabled" as const,
      },
    ]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("Docker 日志");
    expect(wrapper.text()).toContain("/host/docker/containers");
    expect(wrapper.text()).toContain("单文件 tail");
    expect(wrapper.text()).toContain("/var/log/app/app.log");
  });

  it("加载失败展示错误", async () => {
    sourcesApiMock.listSources.mockRejectedValue(new Error("加载失败"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("加载失败");
  });
});