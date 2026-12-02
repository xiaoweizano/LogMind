import { getCsrfToken, apiFetch } from "@/api/client";
import type { FileOut, Page, ProjectRole, TaskOut } from "@/types/api";

export interface UploadInitResponse {
  upload_id: string;
  status: string;
  original_name: string;
  total_size: number;
  part_size: number;
  received_parts: number[];
}

export interface UploadCompleteResponse {
  files: FileOut[];
  duplicate: boolean;
}

export function initUpload(
  projectId: string,
  originalName: string,
  totalSize: number,
): Promise<UploadInitResponse> {
  return apiFetch<UploadInitResponse>(`/api/v1/projects/${projectId}/uploads/init`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ original_name: originalName, total_size: totalSize }),
  });
}

/** XHR 分块上传（带进度回调）；fetch 无上传进度，故用 XHR。 */
export function putPart(
  uploadId: string,
  partNumber: number,
  data: Blob,
  onProgress?: (loaded: number, total: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/v1/uploads/${uploadId}/parts/${partNumber}`);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    const csrf = getCsrfToken();
    if (csrf) xhr.setRequestHeader("X-CSRF-Token", csrf);
    if (onProgress) {
      xhr.upload.onprogress = (e) => onProgress(e.loaded, e.total);
    }
    xhr.onload = () => {
      if (xhr.status === 204) {
        resolve();
      } else {
        let message = `分块上传失败（HTTP ${xhr.status}）`;
        try {
          const body = JSON.parse(xhr.responseText) as { error?: { message?: string } };
          if (body.error?.message) message = body.error.message;
        } catch {
          // 保留默认消息
        }
        reject(new Error(message));
      }
    };
    xhr.onerror = () => reject(new Error("网络错误，分块上传失败"));
    xhr.send(data);
  });
}

export function completeUpload(
  uploadId: string,
  parts: number[],
): Promise<UploadCompleteResponse> {
  return apiFetch<UploadCompleteResponse>(`/api/v1/uploads/${uploadId}/complete`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ parts }),
  });
}

export function listFiles(
  projectId: string,
  params?: { limit?: number; offset?: number },
): Promise<Page<FileOut>> {
  const query = new URLSearchParams();
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch<Page<FileOut>>(`/api/v1/projects/${projectId}/files${qs ? `?${qs}` : ""}`);
}

export function deleteFile(fileId: string): Promise<void> {
  return apiFetch<void>(`/api/v1/files/${fileId}`, { method: "DELETE" });
}

export function listTasks(
  projectId: string,
  params?: { status?: string; limit?: number; offset?: number },
): Promise<Page<TaskOut>> {
  const query = new URLSearchParams();
  if (params?.status) query.set("status", params.status);
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.offset !== undefined) query.set("offset", String(params.offset));
  const qs = query.toString();
  return apiFetch<Page<TaskOut>>(`/api/v1/projects/${projectId}/tasks${qs ? `?${qs}` : ""}`);
}

export function getTask(taskId: string): Promise<TaskOut> {
  return apiFetch<TaskOut>(`/api/v1/tasks/${taskId}`);
}

export function cancelTask(taskId: string): Promise<TaskOut> {
  return apiFetch<TaskOut>(`/api/v1/tasks/${taskId}/cancel`, { method: "POST" });
}

export function retryTask(taskId: string): Promise<TaskOut> {
  return apiFetch<TaskOut>(`/api/v1/tasks/${taskId}/retry`, { method: "POST" });
}

/** 分块切分（纯函数，便于测试）。返回 [start, end) 区间列表。 */
export function splitParts(totalSize: number, partSize: number): Array<[number, number]> {
  const parts: Array<[number, number]> = [];
  if (totalSize === 0) return [[0, 0]];
  for (let start = 0; start < totalSize; start += partSize) {
    parts.push([start, Math.min(start + partSize, totalSize)]);
  }
  return parts;
}

export type { ProjectRole };
