import { expect, test } from "@playwright/test";

test.describe("品牌与图标", () => {
  test("登录页展示品牌标记与标语", async ({ page }) => {
    await page.goto("/login");
    const logo = page.locator("img.login-logo");
    await expect(logo).toBeVisible();
    await expect(logo).toHaveAttribute("src", /data:image\/svg\+xml|\.svg/);
    await expect(page.getByText("智能日志分析平台").first()).toBeVisible();
  });

  test("站点图标与 manifest 可访问", async ({ page, request }) => {
    await page.goto("/login");
    for (const path of [
      "/favicon.ico",
      "/favicon.svg",
      "/apple-touch-icon.png",
      "/icons/icon-192.png",
      "/site.webmanifest",
    ]) {
      const res = await request.get(path);
      expect(res.status(), path).toBe(200);
    }
    const manifest = await (await request.get("/site.webmanifest")).json();
    expect(manifest.short_name).toBe("LogMind");
    expect(manifest.icons.length).toBeGreaterThanOrEqual(3);
  });
});
