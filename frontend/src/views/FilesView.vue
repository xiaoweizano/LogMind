<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElMessage,
  ElMessageBox,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
  ElUpload,
} from "element-plus";
import type { UploadFile } from "element-plus";
import { onMounted, reactive, ref } from "vue";
import {
  completeUpload,
  deleteFile,
  initUpload,
  listFiles,
  putPart,
  splitParts,
} from "@/api/files";
import { ApiError } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import type { FileOut } from "@/types/api";

interface QueueItem {
  file: File;
  status: "waiting" | "uploading" | "done" | "error";
  progress: number;
  error?: string;
  duplicate?: boolean;
}

const auth = useAuthStore();
const files = ref<FileOut[]>([]);
const total = ref(0);
const loading = ref(true);
const errorText = ref<string | null>(null);
const queue = reactive<QueueItem[]>([]);
const uploading = ref(false);

const STATUS_LABELS: Record<string, { label: string; type: "success" | "warning" | "info" | "danger" }> = {
  importing: { label: "待解析", type: "warning" },
  ready: { label: "就绪", type: "success" },
  failed: { label: "失败", type: "danger" },
  archived: { label: "归档", type: "info" },
};

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    const page = await listFiles(projectId, { limit: 100 });
    files.value = page.items;
    total.value = page.total;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载文件列表失败";
  } finally {
    loading.value = false;
  }
}

function onFileChange(uploadFiles: UploadFile[]): void {
  for (const uf of uploadFiles) {
    if (uf.raw && !queue.some((q) => q.file === uf.raw)) {
      queue.push({ file: uf.raw, status: "waiting", progress: 0 });
    }
  }
}

async function startUpload(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || queue.length === 0) return;
  uploading.value = true;
  for (const item of queue) {
    if (item.status === "done") continue;
    item.status = "uploading";
    try {
      const session = await initUpload(projectId, item.file.name, item.file.size);
      const ranges = splitParts(item.file.size, session.part_size);
      const partNumbers: number[] = [];
      for (let i = 0; i < ranges.length; i++) {
        const [start, end] = ranges[i]!;
        const blob = item.file.slice(start, end);
        await putPart(session.upload_id, i + 1, blob, (loaded) => {
          const base = (i / ranges.length) * 100;
          item.progress = Math.round(base + (loaded / Math.max(blob.size, 1)) * (100 / ranges.length));
        });
        partNumbers.push(i + 1);
      }
      const result = await completeUpload(session.upload_id, partNumbers);
      item.duplicate = result.duplicate;
      item.progress = 100;
      item.status = "done";
    } catch (err) {
      item.status = "error";
      item.error = err instanceof ApiError || err instanceof Error ? err.message : "上传失败";
    }
  }
  uploading.value = false;
  await refresh();
}

async function remove(file: FileOut): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除文件 ${file.original_name}？`, "删除文件", {
      confirmButtonText: "删除",
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await deleteFile(file.id);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "删除失败");
  }
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

onMounted(refresh);
</script>

<template>
  <section>
    <h2>文件与导入</h2>

    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <template v-else>
      <el-upload
        :auto-upload="false"
        :show-file-list="false"
        multiple
        :on-change="(file: UploadFile) => onFileChange([file])"
      >
        <el-button type="primary">
          选择文件（支持多选 / zip / gz）
        </el-button>
      </el-upload>

      <div
        v-if="queue.length > 0"
        class="queue"
      >
        <div
          v-for="(item, idx) in queue"
          :key="idx"
          class="queue-item"
        >
          <span class="queue-name">{{ item.file.name }}</span>
          <el-progress
            :percentage="item.progress"
            :status="item.status === 'error' ? 'exception' : item.status === 'done' ? 'success' : undefined"
            class="queue-progress"
          />
          <el-tag
            v-if="item.duplicate"
            size="small"
            type="info"
          >
            重复内容已去重
          </el-tag>
          <el-tag
            :type="item.status === 'error' ? 'danger' : item.status === 'done' ? 'success' : 'info'"
            size="small"
          >
            {{ item.status === "waiting" ? "等待" : item.status === "uploading" ? "上传中" : item.status === "done" ? "完成" : "失败" }}
          </el-tag>
          <span
            v-if="item.error"
            class="queue-error"
          >{{ item.error }}</span>
        </div>
        <el-button
          type="primary"
          :loading="uploading"
          @click="startUpload"
        >
          开始上传
        </el-button>
      </div>

      <el-skeleton
        v-if="loading"
        :rows="5"
        animated
      />
      <el-alert
        v-else-if="errorText"
        type="error"
        :title="errorText"
        :closable="false"
        show-icon
      />
      <template v-else>
        <el-table :data="files">
          <el-table-column
            prop="original_name"
            label="文件名"
            min-width="220"
          />
          <el-table-column
            label="大小"
            width="110"
          >
            <template #default="{ row }">
              {{ formatSize(row.size_bytes) }}
            </template>
          </el-table-column>
          <el-table-column
            label="状态"
            width="100"
          >
            <template #default="{ row }">
              <el-tag
                :type="STATUS_LABELS[row.status as string]?.type ?? 'info'"
                size="small"
              >
                {{ STATUS_LABELS[row.status as string]?.label ?? row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            label="操作"
            width="90"
          >
            <template #default="{ row }">
              <el-button
                link
                size="small"
                type="danger"
                @click="remove(row as FileOut)"
              >
                删除
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <p class="meta">
          共 {{ total }} 个文件
        </p>
      </template>
    </template>
  </section>
</template>

<style scoped>
.queue {
  margin: 12px 0;
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
}

.queue-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 6px 0;
}

.queue-name {
  min-width: 200px;
  font-size: 13px;
}

.queue-progress {
  flex: 1;
}

.queue-error {
  color: var(--el-color-danger);
  font-size: 12px;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
