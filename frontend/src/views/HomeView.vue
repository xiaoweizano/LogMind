<script setup lang="ts">
import { ElAlert, ElSkeleton, ElTable, ElTableColumn } from "element-plus";
import { onMounted, ref } from "vue";
import { ApiError } from "@/api/client";
import { getDashboard } from "@/api/reports";
import type { DashboardData } from "@/api/reports";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const dashboard = ref<DashboardData | null>(null);
const loading = ref(true);
const errorText = ref<string | null>(null);

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) {
    loading.value = false;
    return;
  }
  loading.value = true;
  try {
    dashboard.value = await getDashboard(projectId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof ApiError || err instanceof Error ? err.message : "加载失败";
    dashboard.value = null;
  } finally {
    loading.value = false;
  }
}

const maxTrend = (): number => {
  const counts = dashboard.value?.trend.map((t) => t.count) ?? [1];
  return Math.max(...counts, 1);
};

onMounted(() => {
  void refresh();
});
</script>

<template>
  <section class="home">
    <h2>工作台</h2>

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
    <template v-else-if="dashboard">
      <div class="cards">
        <div class="card">
          <div class="card-num">
            {{ dashboard.totals.total ?? 0 }}
          </div>
          <div class="card-label">
            近 24h 事件
          </div>
        </div>
        <div class="card">
          <div class="card-num error">
            {{ dashboard.totals.error ?? 0 }}
          </div>
          <div class="card-label">
            错误
          </div>
        </div>
        <div class="card">
          <div class="card-num warn">
            {{ dashboard.totals.warning ?? 0 }}
          </div>
          <div class="card-label">
            警告
          </div>
        </div>
        <div class="card">
          <div class="card-num">
            {{ dashboard.open_anomalies }}
          </div>
          <div class="card-label">
            待处理异常组
          </div>
        </div>
        <div class="card">
          <div class="card-num">
            {{ dashboard.open_incidents }}
          </div>
          <div class="card-label">
            待处理问题
          </div>
        </div>
        <div class="card">
          <div class="card-num">
            {{ dashboard.queued_tasks }}
          </div>
          <div class="card-label">
            排队任务
          </div>
        </div>
      </div>

      <h3>事件趋势（小时）</h3>
      <div class="trend">
        <div
          v-for="point in dashboard.trend"
          :key="point.bucket"
          class="trend-bar"
          :title="`${point.bucket}: ${point.count}`"
          :style="{ height: `${Math.round((point.count / maxTrend()) * 100)}%` }"
        />
        <span
          v-if="dashboard.trend.length === 0"
          class="meta"
        >窗口内无事件</span>
      </div>

      <h3>最近导入任务</h3>
      <el-table
        v-if="dashboard.recent_tasks.length"
        :data="dashboard.recent_tasks"
        size="small"
      >
        <el-table-column
          prop="id"
          label="任务"
          min-width="280"
        />
        <el-table-column
          prop="status"
          label="状态"
          width="120"
        />
        <el-table-column
          prop="bytes_processed"
          label="已处理字节"
          width="140"
        />
        <el-table-column
          prop="events_written"
          label="写入事件"
          width="120"
        />
      </el-table>
      <p
        v-else
        class="meta"
      >
        暂无导入任务
      </p>
      <p class="meta">
        统计口径：近 24 小时，按事件时间（UTC）统计。
      </p>
    </template>
  </section>
</template>

<style scoped>
.cards {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}

.card {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 12px 20px;
  min-width: 130px;
}

.card-num {
  font-size: 26px;
  font-weight: 600;
}

.card-num.error { color: var(--el-color-danger); }
.card-num.warn { color: var(--el-color-warning); }

.card-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.trend {
  display: flex;
  align-items: flex-end;
  gap: 3px;
  height: 100px;
  padding: 8px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  overflow-x: auto;
}

.trend-bar {
  min-width: 8px;
  background: var(--el-color-primary);
  border-radius: 2px 2px 0 0;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
