<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElInput,
  ElPagination,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import { apiFetch } from "@/api/client";
import type { Page } from "@/types/api";

interface AuditRow {
  id: string;
  actor_user_id: string | null;
  project_id: string | null;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  outcome: string;
  ip_address: string | null;
  created_at: string;
}

const rows = ref<AuditRow[]>([]);
const total = ref(0);
const loading = ref(true);
const errorText = ref<string | null>(null);
const page = reactive({ limit: 50, offset: 0 });
const filters = reactive({ action: "", range: null as [Date, Date] | null });

const OUTCOME_TYPES: Record<string, "success" | "danger" | "warning"> = {
  success: "success",
  denied: "danger",
  failed: "warning",
};

async function refresh(): Promise<void> {
  loading.value = true;
  try {
    const query = new URLSearchParams({
      limit: String(page.limit),
      offset: String(page.offset),
    });
    if (filters.action) query.set("action", filters.action);
    const result = await apiFetch<Page<AuditRow>>(`/api/v1/audit-logs?${query.toString()}`);
    rows.value = result.items;
    total.value = result.total;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof ApiError || err instanceof Error ? err.message : "加载审计日志失败";
  } finally {
    loading.value = false;
  }
}

function onSearch(): void {
  page.offset = 0;
  void refresh();
}

function onPageChange(p: number): void {
  page.offset = (p - 1) * page.limit;
  void refresh();
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

onMounted(refresh);
</script>

<template>
  <section>
    <h2>审计日志</h2>
    <p class="meta">
      系统管理员可查看全部审计；登录、权限变更、AI 调用、报告下载等操作均留痕。
    </p>

    <div class="filter-bar">
      <el-input
        v-model="filters.action"
        placeholder="操作前缀，如 auth.login / project. / ai_analysis"
        class="w320"
        clearable
        @keyup.enter="onSearch"
      />
      <el-button
        type="primary"
        @click="onSearch"
      >
        查询
      </el-button>
    </div>

    <el-skeleton
      v-if="loading"
      :rows="6"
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
      <el-table
        :data="rows"
        size="small"
      >
        <el-table-column
          label="时间"
          width="170"
        >
          <template #default="{ row }">
            {{ formatTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          prop="action"
          label="操作"
          min-width="220"
          show-overflow-tooltip
        />
        <el-table-column
          label="结果"
          width="90"
        >
          <template #default="{ row }">
            <el-tag
              :type="OUTCOME_TYPES[row.outcome] ?? 'info'"
              size="small"
            >
              {{ row.outcome }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          prop="resource_type"
          label="资源"
          width="130"
        />
        <el-table-column
          label="资源 ID"
          width="200"
        >
          <template #default="{ row }">
            <span class="mono">{{ row.resource_id ?? "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="操作人"
          width="200"
        >
          <template #default="{ row }">
            <span class="mono">{{ row.actor_user_id ?? "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column
          label="来源 IP"
          width="130"
        >
          <template #default="{ row }">
            {{ row.ip_address ?? "—" }}
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        class="pager"
        layout="prev, pager, next, total"
        :total="total"
        :page-size="page.limit"
        :current-page="Math.floor(page.offset / page.limit) + 1"
        @current-change="onPageChange"
      />
    </template>
  </section>
</template>

<style scoped>
.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.filter-bar {
  display: flex;
  gap: 8px;
  margin: 8px 0;
}

.w320 {
  max-width: 420px;
}

.mono {
  font-family: monospace;
  font-size: 12px;
}

.pager {
  margin-top: 8px;
}
</style>