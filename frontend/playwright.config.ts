import { defineConfig, devices } from "@playwright/test";

/**
 * E2E 配置：需要先手动启动依赖（便携 PG + uvicorn 后端 + vite 前端），
 * 并完成 bootstrap-admin。 baseURL 走 vite 代理（/api → :8000）。
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: "http://localhost:5173",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
