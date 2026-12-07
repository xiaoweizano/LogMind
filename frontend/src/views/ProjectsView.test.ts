import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const projectsApiMock = vi.hoisted(() => ({
  listProjects: vi.fn(),
  createProject: vi.fn(),
}));

vi.mock("@/api/projects", () => projectsApiMock);

import ProjectsView from "@/views/ProjectsView.vue";

function mountView(isSystemAdmin = false) {
  return mount(ProjectsView, {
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
        // row-click 调用 router.push，提供最小 router 桩
        {
          install: () => {},
        },
      ],
      mocks: { $router: { push: vi.fn() } },
    },
  });
}

const projectFixture = {
  id: "p-1",
  name: "演示项目",
  description: "示例",
  status: "active",
  created_at: "2026-06-01T10:00:00Z",
  updated_at: "2026-06-01T10:00:00Z",
};

describe("ProjectsView", () => {
  beforeEach(() => {
    Object.values(projectsApiMock).forEach((fn) => fn.mockReset());
  });

  it("空项目展示提示", async () => {
    projectsApiMock.listProjects.mockResolvedValue({ items: [], total: 0 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("暂无项目");
  });

  it("管理员可见新建入口，普通用户不可见", async () => {
    projectsApiMock.listProjects.mockResolvedValue({ items: [projectFixture], total: 1 });
    const adminView = mountView(true);
    await flushPromises();
    expect(adminView.text()).toContain("新建项目");

    const userView = mountView(false);
    await flushPromises();
    expect(userView.text()).not.toContain("新建项目");
  });

  it("渲染项目行（名称/描述/状态）", async () => {
    projectsApiMock.listProjects.mockResolvedValue({ items: [projectFixture], total: 1 });
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("演示项目");
    expect(wrapper.text()).toContain("示例");
    expect(wrapper.text()).toContain("活跃");
  });

  it("加载失败展示错误", async () => {
    projectsApiMock.listProjects.mockRejectedValue(new Error("加载项目失败：500"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("加载项目失败：500");
  });
});