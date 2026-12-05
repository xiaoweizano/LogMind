<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDatePicker,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
  ElSkeleton,
  ElTable,
  ElTableColumn,
} from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import { createReport, deleteReport, listReports } from "@/api/reports";
import type { ReportOut } from "@/api/reports";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const reports = ref<ReportOut[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);
const creating = ref(false);

const form = reactive({
  title: "",
  range: [new Date(Date.now() - 7 * 86400_000), new Date()] as [Date, Date] | null,
  formats: ["html", "json", "csv"] as string[],
});

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    reports.value = await listReports(projectId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载报告失败";
  } finally {
    loading.value = false;
  }
}

async function doCreate(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !form.range) return;
  creating.value = true;
  try {
    await createReport(projectId, {
      title: form.title,
      window_start: form.range[0].toISOString(),
      window_end: form.range[1].toISOString(),
      formats: form.formats,
    });
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "生成失败");
  } finally {
    creating.value = false;
  }
}

async function remove(report: ReportOut): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除「${report.title}」？`, "删除报告", {
      confirmButtonText: "删除",
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await deleteReport(report.id);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "删除失败");
  }
}

function downloadUrl(report: ReportOut, fmt: string): string {
  return `/api/v1/reports/${report.id}/download?fmt=${fmt}`;
}

onMounted(refresh);
</script>

<template>
  <section>
    <h2>报告中心</h2>
    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <template v-else>
      <div class="create-bar">
        <el-input
          v-model="form.title"
          placeholder="标题（可选）"
          class="w240"
        />
        <el-date-picker
          v-model="form.range"
          type="datetimerange"
          start-placeholder="窗口开始"
          end-placeholder="窗口结束"
        />
        <el-select
          v-model="form.formats"
          multiple
          placeholder="格式"
          class="w200"
        >
          <el-option
            label="HTML"
            value="html"
          />
          <el-option
            label="JSON"
            value="json"
          />
          <el-option
            label="CSV"
            value="csv"
          />
          <el-option
            label="PDF（需容器环境）"
            value="pdf"
          />
        </el-select>
        <el-button
          type="primary"
          :loading="creating"
          @click="doCreate"
        >
          生成报告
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
      <el-alert
        v-else-if="reports.length === 0"
        type="info"
        title="还没有报告"
        :closable="false"
        show-icon
      />
      <el-table
        v-else
        :data="reports"
        size="small"
      >
        <el-table-column
          prop="title"
          label="标题"
          min-width="220"
        />
        <el-table-column
          label="窗口"
          width="330"
        >
          <template #default="{ row }">
            {{ new Date(row.window_start).toLocaleString() }} ~
            {{ new Date(row.window_end).toLocaleString() }}
          </template>
        </el-table-column>
        <el-table-column
          label="格式"
          width="180"
        >
          <template #default="{ row }">
            <el-button
              v-for="fmt in row.formats"
              :key="fmt"
              link
              size="small"
              tag="a"
              :href="downloadUrl(row as ReportOut, fmt)"
              target="_blank"
            >
              {{ fmt.toUpperCase() }}
            </el-button>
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
              @click="remove(row as ReportOut)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>
  </section>
</template>

<style scoped>
.create-bar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.w240 { width: 240px; }
.w200 { width: 200px; }
</style>
