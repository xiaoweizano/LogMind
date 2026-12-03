import { expect, test } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";

const ADMIN = { email: "admin@test.local", password: "Admin-pass-1234" };
// 每次运行生成唯一后缀：E2E 数据持久在 dev PG 中，保证可重复执行
const RUN = Date.now();
const NEW_USER_EMAIL = `e2e-user-${RUN}@test.local`;
const NEW_PROJECT_NAME = `E2E 项目 ${RUN}`;

test.describe.serial("核心流程 E2E（登录 → 用户管理 → 成员 → 上传）", () => {
  let projectName: string;

  test("管理员登录成功并进入工作台", async ({ page }) => {
    await page.goto("/login");
    await page.getByPlaceholder("name@company.com").fill(ADMIN.email);
    await page.locator('input[name="password"]').fill(ADMIN.password);
    await page.getByRole("button", { name: "登录" }).click();
    await expect(page).toHaveURL("/");
    await expect(page.getByText("工作台")).toBeVisible();
    await expect(page.getByRole("button", { name: "退出登录" })).toBeVisible();
  });

  test("创建普通用户与项目", async ({ page }) => {
    await login(page);
    // 创建项目
    await page.goto("/");
    // 管理员建项目走 API（UI 入口在系统管理员视角，这里直接用页面不可达则调 API）
    const resp = await apiJson(page, "POST", "/api/v1/projects", {
      name: NEW_PROJECT_NAME,
      description: "端到端测试项目",
    });
    expect(resp.status).toBe(201);
    projectName = (resp.data as { name: string }).name;

    // 创建普通用户
    await page.goto("/admin/users");
    await page.getByRole("button", { name: "新建用户" }).click();
    await page.getByPlaceholder("name@company.com").fill(NEW_USER_EMAIL);
    await page.locator(".el-dialog input").nth(1).fill("E2E 用户");
    await page.locator(".el-dialog input").nth(2).fill("E2E-pass-1234");
    await page.getByRole("button", { name: "创建" }).click();
    await expect(page.getByText(NEW_USER_EMAIL)).toBeVisible();
  });

  test("把用户加入项目并切换成员可见", async ({ page }) => {
    await login(page);
    const me = await apiJson(page, "GET", "/api/v1/auth/me");
    const projectId = (me.data as { memberships: Array<{ project_id: string }> })
      .memberships[0].project_id;
    // 用户入组
    const added = await apiJson(page, "POST", `/api/v1/projects/${projectId}/members`, {
      email: NEW_USER_EMAIL,
      role: "analyst",
    });
    expect(added.status).toBe(201);
    // 成员管理页可见
    await page.goto(`/projects/${projectId}/members`);
    await expect(page.getByText(NEW_USER_EMAIL)).toBeVisible();
  });

  test("文件上传产生任务并出现在列表", async ({ page }) => {
    await login(page);
    const me = await apiJson(page, "GET", "/api/v1/auth/me");
    const projectId = (me.data as { memberships: Array<{ project_id: string }> })
      .memberships[0].project_id;
    // 通过浏览器内 fetch 完成一次完整上传（与 UI 相同的 cookie/CSRF 通道）
    const content = "2026-12-03 10:00:00 INFO e2e upload line\n".repeat(50);
    const init = await apiJson(page, "POST", `/api/v1/projects/${projectId}/uploads/init`, {
      original_name: "e2e.log",
      total_size: content.length,
    });
    expect(init.status).toBe(201);
    const { upload_id } = init.data as { upload_id: string };
    const putStatus = await page.evaluate(
      async ({ url, body }) => {
        const pair = document.cookie
          .split("; ")
          .find((c) => c.startsWith("logmind_csrf="));
        const csrf = pair ? pair.slice("logmind_csrf=".length) : "";
        const resp = await fetch(url, {
          method: "PUT",
          headers: { "Content-Type": "application/octet-stream", "X-CSRF-Token": csrf },
          body,
        });
        return resp.status;
      },
      { url: `/api/v1/uploads/${upload_id}/parts/1`, body: content },
    );
    expect(putStatus).toBe(204);
    const done = await apiJson(page, "POST", `/api/v1/uploads/${upload_id}/complete`, {
      parts: [1],
    });
    expect(done.status).toBe(201);

    // 文件页展示
    await page.goto("/files");
    await expect(page.getByText("e2e.log")).toBeVisible();
    await expect(page.getByText("共 1 个文件")).toBeVisible();

    // 留一个样例文件供后续手动核验
    mkdirSync("e2e-out", { recursive: true });
    writeFileSync("e2e-out/e2e-sample.log", content);
  });

  test("登出后受保护页面跳转登录", async ({ page }) => {
    await login(page);
    await page.getByRole("button", { name: "退出登录" }).click();
    // 等 logout API + 路由跳转完成（204 → push /login）
    await expect(page).toHaveURL(/login/, { timeout: 10_000 });
    await page.goto("/files");
    // 未登录访问受保护页 → 重定向登录页（带 redirect 参数）
    await expect(page).toHaveURL(/login/, { timeout: 20_000 });
  });
});

/** 浏览器内 fetch：自动带 cookie；写请求自动补 CSRF 头。 */
async function apiJson(
  page: import("@playwright/test").Page,
  method: string,
  url: string,
  body?: unknown,
): Promise<{ status: number; data: unknown }> {
  return page.evaluate(
    async ({ method, url, body }) => {
      const pair = document.cookie
        .split("; ")
        .find((c) => c.startsWith("logmind_csrf="));
      const csrf = pair ? pair.slice("logmind_csrf=".length) : "";
      const resp = await fetch(url, {
        method,
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrf,
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const data = (await resp.json().catch(() => null)) as unknown;
      return { status: resp.status, data };
    },
    { method, url, body },
  );
}

async function login(page: import("@playwright/test").Page): Promise<void> {
  await page.goto("/login");
  await page.getByPlaceholder("name@company.com").fill(ADMIN.email);
  await page.locator('input[name="password"]').fill(ADMIN.password);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page).toHaveURL("/");
}
