<script setup lang="ts">
import { ElTag } from "element-plus";
import type { SystemMetrics } from "@/api/metrics";
import type { HealthResponse } from "@/types/api";

defineProps<{
  health: HealthResponse | null;
  metrics: SystemMetrics | null;
}>();
</script>

<template>
  <h3>系统健康（管理员）</h3>
  <div class="health-cards">
    <div
      v-if="health"
      class="health-card"
    >
      <div class="health-title">
        <el-tag
          :type="health.status === 'ok' ? 'success' : 'danger'"
          size="small"
        >
          {{ health.status === "ok" ? "全部正常" : "部分降级" }}
        </el-tag>
      </div>
      <ul class="health-list">
        <li
          v-for="(component, name) in health.components"
          :key="name"
        >
          {{ name }}：
          <span :class="component.status === 'ok' ? 'ok' : 'bad'">
            {{ component.status === "ok" ? "正常" : "不可用" }}
          </span>
          <span
            v-if="component.latency_ms !== null"
            class="meta"
          >
            （{{ component.latency_ms }}ms）
          </span>
        </li>
      </ul>
    </div>
    <div
      v-if="metrics"
      class="health-card"
    >
      <div class="health-title">
        资源
      </div>
      <ul class="health-list">
        <li>API 进程 RSS：{{ metrics.process.rss_mb ?? "—" }} MB</li>
        <li>数据盘剩余：{{ metrics.disk.free_gb ?? "—" }} / {{ metrics.disk.total_gb ?? "—" }} GB</li>
        <li>
          队列深度：
          {{ typeof metrics.celery_queue_depth === "number" ? metrics.celery_queue_depth : "不可用" }}
        </li>
        <li>
          请求：{{ metrics.requests.total }} 次 · 错误率
          {{ (metrics.requests.error_rate * 100).toFixed(2) }}% · 平均
          {{ metrics.requests.latency_avg_ms }}ms
        </li>
        <li v-if="metrics.scheduler">
          调度器：
          <span :class="metrics.scheduler.stale ? 'bad' : 'ok'">{{
            metrics.scheduler.stale ? "停摆" : "正常"
          }}</span>
          <span
            v-if="metrics.scheduler.age_seconds !== null && metrics.scheduler.age_seconds !== undefined"
            class="meta"
          >
            （{{ metrics.scheduler.age_seconds }}s 前）
          </span>
        </li>
        <li v-if="metrics.data_sources">
          数据源：
          <span
            v-for="(count, key) in metrics.data_sources"
            :key="key"
          >{{ key }}={{ count }} </span>
        </li>
        <li v-if="metrics.notifications">
          通知投递：
          <span
            v-for="(count, key) in metrics.notifications"
            :key="key"
          >{{ key }}={{ count }} </span>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.health-cards {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
}

.health-card {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  padding: 12px 16px;
  min-width: 280px;
}

.health-title {
  font-weight: 600;
  margin-bottom: 6px;
}

.health-list {
  list-style: none;
  padding: 0;
  margin: 0;
  font-size: 12px;
  color: var(--el-text-color-regular);
}

.health-list li {
  padding: 2px 0;
}

.ok { color: var(--el-color-success); }
.bad { color: var(--el-color-danger); }

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
