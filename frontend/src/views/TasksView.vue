<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { onMounted, ref } from "vue";
import { listTasks } from "@/api/files";
import { ApiError } from "@/api/client";
import { useAuthStore } from "@/stores/auth";
import type { TaskOut } from "@/types/api";

const auth = useAuthStore();
const tasks = ref<TaskOut[]>([]);
const total = ref(0);
const loading = ref(true);
const errorText = ref<string | null>(null);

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
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    const page = await listTasks(projectId, { limit: 100 });
    tasks.value = page.items;
    total.value = page.total;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof ApiError || err instanceof Error ? err.message : "加载任务失败";
  } finally {
    loading.value = false;
  }
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

onMounted(refresh);
</script>

<template>
  <section>
    <h2>导入任务</h2>
    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <el-skeleton
      v-else-if="loading"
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
    <el-alert
      v-else-if="tasks.length === 0"
      type="info"
      title="暂无导入任务"
      :closable="false"
      show-icon
    />
    <el-table
      v-else
      :data="tasks"
      size="small"
    >
      <el-table-column
        label="状态"
        width="130"
      >
        <template #default="{ row }">
          <el-tag
            :type="(STATUS_TYPES[row.status] ?? 'info') as never"
            size="small"
          >
            {{ row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="字节（处理/总量）"
        width="200"
      >
        <template #default="{ row }">
          {{ row.bytes_processed }} / {{ row.bytes_total }}
        </template>
      </el-table-column>
      <el-table-column
        label="事件"
        width="160"
      >
        <template #default="{ row }">
          {{ row.events_written }}（解析失败 {{ row.parse_errors }}）
        </template>
      </el-table-column>
      <el-table-column
        label="开始时间"
        width="170"
      >
        <template #default="{ row }">
          {{ formatTime(row.started_at) }}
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
            tag="a"
            :href="`/tasks/${row.id}`"
          >
            详情
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <p class="meta">
      共 {{ total }} 个任务
    </p>
  </section>
</template>

<style scoped>
.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
