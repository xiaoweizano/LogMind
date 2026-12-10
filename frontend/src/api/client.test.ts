import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch, apiFetchBlob } from "@/api/client";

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

  it("状态变更请求自动携带与 cookie 一致的 CSRF 头", async () => {
    document.cookie = "logmind_csrf=csrfvalue.deadbeef; path=/";
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => new Response("{}", { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("/api/v1/projects", { method: "POST", body: "{}" });
    const headers = (fetchMock.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("csrfvalue.deadbeef");
  });

  it("GET 请求不携带 CSRF 头", async () => {
    document.cookie = "logmind_csrf=csrfvalue.deadbeef; path=/";
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) => new Response("{}", { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await apiFetch("/api/v1/projects");
    const headers = (fetchMock.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBeUndefined();
  });
});

describe("apiFetchBlob", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("返回 Blob 并从 Content-Disposition 提取文件名", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response("a,b\n1,2\n", {
            status: 200,
            headers: {
              "Content-Type": "text/csv; charset=utf-8",
              "Content-Disposition": 'attachment; filename="logmind-export-1.csv"',
            },
          }),
      ),
    );
    const { blob, filename } = await apiFetchBlob("/api/v1/projects/p/logs/export", {
      method: "POST",
      body: "{}",
    });
    expect(filename).toBe("logmind-export-1.csv");
    expect(await blob.text()).toContain("a,b");
  });

  it("错误响应转换为 ApiError（不返回半截 blob）", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({ error: { code: "RATE_LIMITED", message: "too many" } }),
            { status: 429 },
          ),
      ),
    );
    const err = await apiFetchBlob("/api/v1/projects/p/logs/export").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("RATE_LIMITED");
  });

  it("POST 下载携带 CSRF 头", async () => {
    document.cookie = "logmind_csrf=csrfvalue.deadbeef; path=/";
    const fetchMock = vi.fn(
      async (_input: RequestInfo | URL, _init?: RequestInit) =>
        new Response("x", { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await apiFetchBlob("/api/v1/projects/p/logs/export", { method: "POST" });
    const headers = (fetchMock.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("csrfvalue.deadbeef");
  });
});
