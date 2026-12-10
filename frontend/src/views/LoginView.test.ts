import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";

const authApiMock = vi.hoisted(() => ({
  login: vi.fn(),
  logout: vi.fn(),
  fetchMe: vi.fn(),
  changePassword: vi.fn(),
}));

vi.mock("@/api/auth", () => authApiMock);

import { ApiError } from "@/api/client";
import LoginView from "@/views/LoginView.vue";

function makeRouter(): ReturnType<typeof createRouter> {
  return createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/", name: "home", component: { template: "<div>home</div>" } },
      { path: "/login", name: "login", component: LoginView },
    ],
  });
}

async function mountView() {
  const router = makeRouter();
  await router.push("/login");
  await router.isReady();
  const wrapper = mount(LoginView, {
    global: {
      plugins: [createTestingPinia({ stubActions: false, createSpy: vi.fn }), router],
    },
  });
  return { wrapper, router };
}

async function submit(wrapper: Awaited<ReturnType<typeof mountView>>["wrapper"]): Promise<void> {
  const inputs = wrapper.findAll("input");
  await inputs[0]!.setValue("admin@test.local");
  await inputs[1]!.setValue("Some-pass-1234");
  await wrapper.find("form").trigger("submit");
  await flushPromises();
}

describe("LoginView", () => {
  it("渲染邮箱与密码输入及登录按钮", async () => {
    const { wrapper } = await mountView();
    expect(wrapper.findAll("input").length).toBeGreaterThanOrEqual(2);
    expect(wrapper.text()).toContain("登录");
  });

  it("渲染品牌 Logo 与标语", async () => {
    const { wrapper } = await mountView();
    const logo = wrapper.find("img.login-logo");
    expect(logo.exists()).toBe(true);
    // Vite 将 src/assets 下的 SVG 内联为 data URL
    expect(logo.attributes("src")).toMatch(/^data:image\/svg\+xml/);
    expect(wrapper.text()).toContain("智能日志分析平台");
  });

  it("空表单提交显示校验提示", async () => {
    const { wrapper } = await mountView();
    await wrapper.find("form").trigger("submit");
    await flushPromises();
    expect(wrapper.text()).toContain("请输入邮箱和密码");
  });

  it("登录失败展示错误信息", async () => {
    authApiMock.login.mockRejectedValue(new ApiError("AUTH_REQUIRED", "邮箱或密码错误"));
    const { wrapper } = await mountView();
    await submit(wrapper);
    expect(wrapper.text()).toContain("邮箱或密码错误");
  });

  it("登录成功调用 store 并跳转首页", async () => {
    authApiMock.login.mockResolvedValue({
      id: "u-1",
      email: "admin@test.local",
      display_name: "管理员",
      global_role: "system_admin",
      status: "active",
      memberships: [],
    });
    const { wrapper, router } = await mountView();
    await submit(wrapper);
    expect(authApiMock.login).toHaveBeenCalledWith("admin@test.local", "Some-pass-1234");
    expect(router.currentRoute.value.name).toBe("home");
  });
});
