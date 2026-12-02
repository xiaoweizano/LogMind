<script setup lang="ts">
import { ElAlert, ElButton, ElMessage, ElSkeleton, ElTag } from "element-plus";
import { onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { cancelTask, getTask, retryTask } from "@/api/files";
import { ApiError } from "@/api/client";
import type { TaskOut } from "@/types/api";

const route = useRoute();
const router = useRouter();
const taskId = String(route.params.taskId);

const task = ref<TaskOut | null>(null);
const loading = ref(true);
const errorText = ref<string | null>(null);
const acting = ref(false);

const STATUS_TYPES: Record<string, "success" | "warning" | "danger" | "info"> = {
  queued: "info",
  running: "warning",
  succeeded: "success",
  partial: "warning",
  failed: "danger",
  cancelled: "info",
  cancel_requested: "warning",
  paused: "info",
};

async function refresh(): Promise<void> {
  loading.value = true;
  try {
    task.value = await getTask(taskId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载任务失败";
  } finally {
    loading.value = false;
  }
}

async function onCancel(): Promise<void> {
  if (!task.value) return;
  acting.value = true;
  try {
    task.value = await cancelTask(task.value.id);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "取消失败");
  } finally {
    acting.value = false;
  }
}

async function onRetry(): Promise<void> {
  if (!task.value) return;
  acting.value = true;
  try {
    const newTask = await retryTask(task.value.id);
    await router.push(`/tasks/${newTask.id}`);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "重试失败");
  } finally {
    acting.value = false;
  }
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

onMounted(() => {
  refresh();
  // SSE 实时进度（终态自动关闭，见后端 /tasks/{id}/events）
  const source = new EventSource(`/api/v1/tasks/${taskId}/events`);
  source.addEventListener("progress", (ev: MessageEvent) => {
    try {
      const snapshot = JSON.parse(ev.data as string) as Partial<TaskOut>;
      if (task.value) {
        task.value = { ...task.value, ...snapshot };
      }
      const status = snapshot.status;
      if (
        status === "succeeded" ||
        status === "failed" ||
        status === "cancelled" ||
        status === "partial"
      ) {
        source.close();
        void refresh();
      }
    } catch {
      source.close();
    }
  });
  source.onerror = () => source.close();
});
</script>

<template>
  <section class="task-detail">
    <h2>导入任务详情</h2>
    <el-skeleton
      v-if="loading"
      :rows="4"
      animated
    />
    <el-alert
      v-else-if="errorText"
      type="error"
      :title="errorText"
      :closable="false"
      show-icon
    />
    <template v-else-if="task">
      <el-tag :type="STATUS_TYPES[task.status] ?? 'info'">
        {{ task.status }}
      </el-tag>
      <ul class="kv">
        <li>任务 ID：{{ task.id }}</li>
        <li>文件 ID：{{ task.log_file_id }}</li>
        <li>总字节：{{ task.bytes_total }} / 已处理：{{ task.bytes_processed }}</li>
        <li>解析事件：{{ task.events_parsed }} / 写入：{{ task.events_written }} / 解析失败行：{{ task.parse_errors }}</li>
        <li>当前阶段：{{ task.current_stage ?? "—" }}</li>
        <li>开始：{{ formatTime(task.started_at) }} · 结束：{{ formatTime(task.finished_at) }}</li>
        <li
          v-if="task.error_message"
          class="error-line"
        >
          错误：[{{ task.error_code }}] {{ task.error_message }}
        </li>
      </ul>
      <div class="actions">
        <el-button
          v-if="task.status === 'queued' || task.status === 'running'"
          type="warning"
          :loading="acting"
          @click="onCancel"
        >
          取消任务
        </el-button>
        <el-button
          v-if="task.status === 'failed' || task.status === 'cancelled' || task.status === 'partial'"
          type="primary"
          :loading="acting"
          @click="onRetry"
        >
          重试
        </el-button>
        <el-button @click="router.back()">
          返回
        </el-button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.kv {
  list-style: none;
  padding: 0;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.kv li {
  padding: 4px 0;
}

.error-line {
  color: var(--el-color-danger);
}

.actions {
  margin-top: 12px;
}
</style>
