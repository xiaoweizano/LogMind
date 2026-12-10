import type { ErrorEnvelope } from "@/types/api";

const DEFAULT_TIMEOUT_MS = 30_000;

/** 统一 API 错误：code 对应后端 ErrorCode 枚举。 */
export class ApiError extends Error {
  readonly code: string;
  readonly requestId?: string;
  readonly status?: number;

  constructor(code: string, message: string, requestId?: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.requestId = requestId;
    this.status = status;
  }
}

async function parseErrorResponse(resp: Response): Promise<ApiError> {
  // 后端统一错误信封：{"error": {code, message, request_id}}
  try {
    const body = (await resp.json()) as Partial<ErrorEnvelope>;
    if (body.error?.code) {
      return new ApiError(body.error.code, body.error.message, body.error.request_id, resp.status);
    }
  } catch {
    // 信封解析失败时回退到通用错误
  }
  return new ApiError("HTTP_ERROR", `请求失败（HTTP ${resp.status}）`, undefined, resp.status);
}

/** 从 cookie 读取 CSRF 值（登录后由服务端下发 logmind_csrf，可读 cookie）。 */
function getCookie(name: string): string | null {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

/** 供 XHR 上传通道复用（fetch 无上传进度回调）。 */
export function getCsrfToken(): string | null {
  return getCookie(CSRF_COOKIE);
}

const CSRF_COOKIE = "logmind_csrf";
const STATE_CHANGING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/** 统一 fetch 封装：JSON 解析、超时、CSRF 头与错误信封转换。 */
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const method = init?.method ?? "GET";
  const headers: Record<string, string> = {
    Accept: "application/json",
    ...((init?.headers as Record<string, string>) ?? {}),
  };
  if (STATE_CHANGING_METHODS.has(method.toUpperCase())) {
    headers["X-CSRF-Token"] = getCookie(CSRF_COOKIE) ?? "";
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  let resp: Response;
  try {
    resp = await fetch(path, { ...init, headers, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("TIMEOUT", "请求超时", undefined, undefined);
    }
    throw new ApiError("NETWORK_ERROR", "网络错误，无法连接服务", undefined, undefined);
  } finally {
    clearTimeout(timer);
  }

  if (!resp.ok) {
    throw await parseErrorResponse(resp);
  }
  if (resp.status === 204) {
    // 204 无 body（logout 等），json() 会抛错
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export interface BlobResult {
  blob: Blob;
  filename: string | null;
}

function filenameFromDisposition(header: string | null): string | null {
  if (!header) return null;
  const match = /filename="?([^";]+)"?/i.exec(header);
  return match ? match[1] : null;
}

/** 二进制下载封装：与 apiFetch 同样带 CSRF、超时与错误信封解析；用于 CSV/JSONL 导出。 */
export async function apiFetchBlob(path: string, init?: RequestInit): Promise<BlobResult> {
  const method = init?.method ?? "GET";
  const headers: Record<string, string> = {
    ...((init?.headers as Record<string, string>) ?? {}),
  };
  if (STATE_CHANGING_METHODS.has(method.toUpperCase())) {
    headers["X-CSRF-Token"] = getCookie(CSRF_COOKIE) ?? "";
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  let resp: Response;
  try {
    resp = await fetch(path, { ...init, headers, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError("TIMEOUT", "请求超时", undefined, undefined);
    }
    throw new ApiError("NETWORK_ERROR", "网络错误，无法连接服务", undefined, undefined);
  } finally {
    clearTimeout(timer);
  }
  if (!resp.ok) {
    throw await parseErrorResponse(resp);
  }
  return {
    blob: await resp.blob(),
    filename: filenameFromDisposition(resp.headers.get("Content-Disposition")),
  };
}
