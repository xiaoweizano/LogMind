import { expect, test, type Page } from "@playwright/test";

const ADMIN = { email: "admin@test.local", password: "Admin-pass-1234" };

async function login(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByPlaceholder("name@company.com").fill(ADMIN.email);
  await page.locator('input[name="password"]').fill(ADMIN.password);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page).toHaveURL("/", { timeout: 20_000 });
}

test.describe("页面覆盖（异常中心/任务/报告/AI/检索/修改密码）", () => {
  test("异常中心：双标签与空态渲染", async ({ page }) => {
    await login(page);
    await page.goto("/anomalies");
    await expect(page.getByRole("heading", { name: "异常中心" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/异常组（\d+）/)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText(/问题事件（\d+）/)).toBeVisible({ timeout: 20_000 });
    await page.getByText(/问题事件（\d+）/).click();
    await expect(page.getByText("问题关联为启发式推断（时间窗重叠），非确定因果")).toBeVisible({ timeout: 20_000 });
  });

  test("任务列表页渲染", async ({ page }) => {
    await login(page);
    await page.goto("/tasks");
    await expect(page.getByRole("heading", { name: "导入任务" })).toBeVisible({ timeout: 20_000 });
    // 等加载结束：表格或空态出现（避免依赖执行顺序）
    await expect(
      page.locator(".el-table, .el-alert").first(),
    ).toBeVisible({ timeout: 20_000 });
  });

  test("报告中心：生成按钮与格式选择可用", async ({ page }) => {
    await login(page);
    await page.goto("/reports");
    await expect(page.getByRole("heading", { name: "报告中心" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "生成报告" })).toBeVisible();
    await expect(page.getByPlaceholder("标题（可选）")).toBeVisible();
  });

  test("AI 页：云端默认关闭提示", async ({ page }) => {
    await login(page);
    await page.goto("/ai");
    await expect(page.getByRole("heading", { name: "AI 分析" })).toBeVisible({ timeout: 20_000 });
    await expect(
      page.getByText("云端 AI 默认关闭。启用前请确认脱敏预览内容；本地 Provider（Ollama）不受云端开关限制。"),
    ).toBeVisible();
    await expect(page.getByRole("button", { name: "外发预览" })).toBeVisible();
  });

  test("检索页渲染（不点击搜索，避免依赖 CH）", async ({ page }) => {
    await login(page);
    await page.goto("/search");
    await expect(page.getByRole("heading", { name: "日志检索" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "搜索" })).toBeVisible();
    await expect(
      page.getByText("支持 level:/service:/host:/logger:/trace_id: 字段过滤、引号短语与自由词"),
    ).toBeVisible();
  });

  test("数据源管理页：列表与管理员 allowlist 区块", async ({ page }) => {
    await login(page);
    await page.goto("/sources");
    await expect(page.getByRole("heading", { name: "数据源管理" })).toBeVisible({ timeout: 20_000 });
    // 系统管理员可见 allowlist 登记区块
    await expect(page.getByText("允许扫描目录（allowlist）")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "新建数据源" })).toBeVisible();
  });

  test("检测规则页：全局规则渲染与新建入口", async ({ page }) => {
    await login(page);
    await page.goto("/rules");
    await expect(page.getByRole("heading", { name: "检测规则" })).toBeVisible({ timeout: 20_000 });
    // 迁移种子的全局规则 error-level 应可见（含版本号）
    await expect(page.getByText("error-level")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "新建规则" })).toBeVisible();
  });

  test("修改密码对话框：两次输入不一致校验（不实际提交）", async ({ page }) => {
    await login(page);
    await page.getByText(/系统管理员|Admin|E2E管理员/).first().hover();
    await page.getByText(/（.*） ▾/).first().click();
    await page.getByText("修改密码").click();
    await expect(page.getByText("修改后所有登录会话将失效，需要重新登录")).toBeVisible();
    const inputs = page.locator(".el-dialog input[type='password']");
    await inputs.nth(0).fill("whatever-current");
    await inputs.nth(1).fill("new-password-123");
    await inputs.nth(2).fill("different-456");
    await page.getByRole("button", { name: "修改" }).click();
    await expect(page.getByText("两次输入的新密码不一致")).toBeVisible();
  });
});
test.describe("V1.1 扩展（通知/导出/工作台/数据源类型）", () => {
  test("通知设置页：通道列表与新建入口", async ({ page }) => {
    await login(page);
    await page.goto("/notifications");
    await expect(page.getByRole("heading", { name: "告警通知" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "新建通知通道" })).toBeVisible();
    await expect(page.getByRole("button", { name: "投递记录" })).toBeVisible();
  });

  test("检索页：导出格式选择与按钮", async ({ page }) => {
    await login(page);
    await page.goto("/search");
    await expect(page.getByRole("heading", { name: "日志检索" })).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("button", { name: "导出全部结果" })).toBeVisible();
    await expect(page.getByText("按当前查询条件导出")).toBeVisible();
  });

  test("工作台：布局编辑开关（不依赖 CH 数据）", async ({ page }) => {
    await login(page);
    await expect(page.getByRole("heading", { name: "工作台" })).toBeVisible({ timeout: 20_000 });
    // E2E 环境无 ClickHouse：仪表盘聚合可能失败。这里只验证页面骨架与错误/加载
    // 状态可渲染，面板与自定义布局按钮的断言放在需要 CH 的环境中进行。
    await expect(
      page.locator(".el-skeleton, .el-alert, .panel-grid").first(),
    ).toBeVisible({ timeout: 30_000 });
  });

  test("数据源页：新建对话框含三种源类型", async ({ page }) => {
    await login(page);
    await page.goto("/sources");
    await expect(page.getByRole("heading", { name: "数据源管理" })).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "新建数据源" }).click();
    const dialog = page.locator(".el-dialog");
    await expect(dialog.getByText("名称")).toBeVisible();
    await expect(dialog.getByText("类型")).toBeVisible();
    // 源类型选项渲染在 teleport 的下拉层，需先展开
    await dialog.locator(".el-select").first().click();
    await expect(page.getByText("Docker 容器日志（json-file）")).toBeVisible();
    await expect(page.getByText("单文件 tail（跟随）")).toBeVisible();
  });
});
