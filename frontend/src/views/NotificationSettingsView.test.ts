import { createTestingPinia } from "@pinia/testing";
import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const notifyApiMock = vi.hoisted(() => ({
  listChannels: vi.fn(),
  createChannel: vi.fn(),
  updateChannel: vi.fn(),
  deleteChannel: vi.fn(),
  testChannel: vi.fn(),
  listDeliveries: vi.fn(),
}));

vi.mock("@/api/notifications", () => notifyApiMock);

import NotificationSettingsView from "@/views/NotificationSettingsView.vue";

const channelFixture = {
  id: "ch-1",
  project_id: "p-1",
  name: "运维群",
  channel_type: "slack" as const,
  url: "https://hooks.slack.com/x",
  has_secret: true,
  events: ["anomaly_group.created" as const],
  min_severity: null,
  enabled: true,
  last_sent_at: null,
  last_error: null,
  created_at: "2026-12-10T00:00:00Z",
};

function mountView(opts: { role?: string; isSystemAdmin?: boolean } = {}) {
  return mount(NotificationSettingsView, {
    global: {
      plugins: [
        createTestingPinia({
          createSpy: vi.fn,
          initialState: {
            auth: {
              currentProjectId: "p-1",
              loaded: true,
              user: opts.isSystemAdmin
                ? {
                    id: "u-1",
                    email: "a@t.l",
                    display_name: "admin",
                    global_role: "system_admin",
                    memberships: [
                      { project_id: "p-1", project_name: "p", role: opts.role ?? "project_admin" },
                    ],
                  }
                : null,
              isSystemAdmin: opts.isSystemAdmin ?? false,
            },
          },
        }),
      ],
    },
  });
}

describe("NotificationSettingsView（告警通知）", () => {
  beforeEach(() => {
    notifyApiMock.listChannels.mockReset().mockResolvedValue([channelFixture]);
    notifyApiMock.testChannel.mockReset().mockResolvedValue({ ok: true, error: null });
    notifyApiMock.createChannel.mockReset();
    notifyApiMock.deleteChannel.mockReset();
    notifyApiMock.updateChannel.mockReset();
    notifyApiMock.listDeliveries.mockReset().mockResolvedValue({ total: 0, items: [] });
  });

  it("项目管理员看到通道列表与新建按钮", async () => {
    const wrapper = mountView({ isSystemAdmin: true });
    await flushPromises();
    expect(wrapper.text()).toContain("告警通知");
    expect(wrapper.text()).toContain("新建通知通道");
    expect(notifyApiMock.listChannels).toHaveBeenCalledWith("p-1");
    expect(wrapper.text()).toContain("运维群");
  });

  it("非管理员看到权限提示", async () => {
    const wrapper = mountView({ role: "viewer" });
    await flushPromises();
    expect(wrapper.text()).toContain("仅项目管理员可配置告警通知");
    expect(notifyApiMock.listChannels).not.toHaveBeenCalled();
  });

  it("点击测试调用 testChannel 并提示成功", async () => {
    const wrapper = mountView({ isSystemAdmin: true });
    await flushPromises();
    const testButton = wrapper.findAll("button").find((b) => b.text() === "测试");
    expect(testButton).toBeTruthy();
    await testButton!.trigger("click");
    await flushPromises();
    expect(notifyApiMock.testChannel).toHaveBeenCalledWith("p-1", "ch-1");
  });

  it("打开投递记录抽屉拉取分页数据", async () => {
    const wrapper = mountView({ isSystemAdmin: true });
    await flushPromises();
    const drawerButton = wrapper.findAll("button").find((b) => b.text() === "投递记录");
    await drawerButton!.trigger("click");
    await flushPromises();
    expect(notifyApiMock.listDeliveries).toHaveBeenCalled();
    const [, params] = notifyApiMock.listDeliveries.mock.calls[0]!;
    expect(params.limit).toBe(50);
  });
});
