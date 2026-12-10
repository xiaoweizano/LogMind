<script setup lang="ts">
import type { DashboardData } from "@/api/reports";

defineProps<{ dashboard: DashboardData }>();
</script>

<template>
  <div class="cards">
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
</template>

<style scoped>
.cards {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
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

.card-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
