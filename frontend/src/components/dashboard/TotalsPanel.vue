<script setup lang="ts">
import type { DashboardData } from "@/api/reports";

defineProps<{ dashboard: DashboardData }>();
</script>

<template>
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

.card-num.error { color: var(--el-color-danger); }
.card-num.warn { color: var(--el-color-warning); }

.card-label {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
