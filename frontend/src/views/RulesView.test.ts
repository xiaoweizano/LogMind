import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const rulesApiMock = vi.hoisted(() => ({
  listProjectRules: vi.fn(),
  createProjectRule: vi.fn(),
  updateProjectRule: vi.fn(),
  deleteProjectRule: vi.fn(),
  listGlobalRules: vi.fn(),
  createGlobalRule: vi.fn(),
  updateGlobalRule: vi.fn(),
  deleteGlobalRule: vi.fn(),
}));

vi.mock("@/api/rules", () => rulesApiMock);

import RulesView from "@/views/RulesView.vue";

function mountView() {
  return mount(RulesView, {
    global: {
      plugins: [
        createTestingPinia({
          createSpy: vi.fn,
          initialState: {
            auth: { currentProjectId: "p-1", loaded: true, isSystemAdmin: false, user: null },
          },
        }),
      ],
    },
  });
}

const globalRule = {
  id: "r-1",
  project_id: null,
  name: "error-level",
  match_type: "level" as const,
  pattern: "ERROR",
  severity: "high" as const,
  enabled: true,
  version: 3,
};

const projectRule = {
  id: "r-2",
  project_id: "p-1",
  name: "proj-timeout",
  match_type: "keyword" as const,
  pattern: "Timeout",
  severity: "medium" as const,
  enabled: false,
  version: 1,
};

describe("RulesView", () => {
  beforeEach(() => {
    Object.values(rulesApiMock).forEach((fn) => fn.mockReset());
  });

  it("渲染全局与项目规则（作用域/版本）", async () => {
    rulesApiMock.listProjectRules.mockResolvedValue([globalRule, projectRule]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("error-level");
    expect(wrapper.text()).toContain("全局");
    expect(wrapper.text()).toContain("proj-timeout");
    expect(wrapper.text()).toContain("项目");
    expect(wrapper.text()).toContain("v3");
    expect(wrapper.text()).toContain("v1");
  });

  it("查看者视角：规则只读（无编辑/删除按钮）", async () => {
    rulesApiMock.listProjectRules.mockResolvedValue([projectRule]);
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("只读");
    expect(wrapper.text()).not.toContain("新建规则");
  });

  it("加载失败展示错误", async () => {
    rulesApiMock.listProjectRules.mockRejectedValue(new Error("网络错误"));
    const wrapper = mountView();
    await flushPromises();
    expect(wrapper.text()).toContain("网络错误");
  });
});