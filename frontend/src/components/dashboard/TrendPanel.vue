<script setup lang="ts">
import { computed } from "vue";
import type { DashboardData } from "@/api/reports";

const props = defineProps<{ dashboard: DashboardData }>();

const maxTrend = computed(() => Math.max(...props.dashboard.trend.map((t) => t.count), 1));

function barHeight(count: number): string {
  return `${Math.round((count / maxTrend.value) * 100)}%`;
}
</script>

<template>
  <h3>事件趋势（小时）</h3>
  <div class="trend">
    <div
      v-for="point in dashboard.trend"
      :key="point.bucket"
      class="trend-bar"
      :title="`${point.bucket}: ${point.count}`"
      :style="{ height: barHeight(point.count) }"
    />
    <span
      v-if="dashboard.trend.length === 0"
      class="meta"
    >窗口内无事件</span>
  </div>
</template>

<style scoped>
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
