import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch } from "@/api/client";

describe("apiFetch", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("解析成功响应 JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(JSON.stringify({ status: "ok" }), { status: 200 }),
      ),
    );
    const data = await apiFetch<{ status: string }>("/api/v1/health/live");
    expect(data.status).toBe("ok");
  });

  it("后端错误信封转换为 ApiError 并保留 code/request_id", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            error: {
              code: "RESOURCE_NOT_FOUND",
              message: "Requested resource was not found",
              request_id: "abc123",
            },
          }),
          { status: 404 },
        ),
      ),
    );
    const err = await apiFetch("/api/v1/none").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("RESOURCE_NOT_FOUND");
    expect((err as ApiError).requestId).toBe("abc123");
    expect((err as ApiError).status).toBe(404);
  });

  it("非信封错误响应回退为通用 HTTP_ERROR", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("gateway error", { status: 502 })),
    );
    const err = await apiFetch("/api/v1/none").catch((e: unknown) => e);
    expect((err as ApiError).code).toBe("HTTP_ERROR");
    expect((err as ApiError).status).toBe(502);
  });
});
