<script setup lang="ts">
import { ElTable, ElTableColumn } from "element-plus";
import type { DashboardData } from "@/api/reports";

defineProps<{ dashboard: DashboardData }>();
</script>

<template>
  <h3>最近导入任务</h3>
  <el-table
    v-if="dashboard.recent_tasks.length"
    :data="dashboard.recent_tasks"
    size="small"
  >
    <el-table-column
      prop="id"
      label="任务"
      min-width="220"
    />
    <el-table-column
      prop="status"
      label="状态"
      width="110"
    />
    <el-table-column
      prop="events_written"
      label="写入事件"
      width="110"
    />
  </el-table>
  <p
    v-else
    class="meta"
  >
    暂无导入任务
  </p>
</template>

<style scoped>
.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
