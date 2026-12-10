<script setup lang="ts">
import { ElAlert, ElButton, ElInput, ElSkeleton, ElTable, ElTableColumn } from "element-plus";
import type { PanelSpec } from "@/api/reports";

export interface CustomPanelData {
  events: Array<{ event_id: string; level: string; message: string }>;
  has_more: boolean;
  loading: boolean;
  error: string | null;
}

const props = defineProps<{
  panel: PanelSpec;
  data: CustomPanelData | undefined;
  draftQuery: string;
}>();

const emit = defineEmits<{
  (e: "edit-query", value: string): void;
  (e: "refresh"): void;
  (e: "apply"): void;
}>();

function onInput(value: string): void {
  emit("edit-query", value);
}

function placeholderText(): string {
  return props.draftQuery || "level:ERROR service:pay";
}
</script>

<template>
  <h3>{{ panel.title || "自定义查询" }}</h3>
  <div class="custom-query-bar">
    <el-input
      size="small"
      :placeholder="placeholderText()"
      :model-value="draftQuery"
      @update:model-value="onInput"
    />
    <el-button
      size="small"
      :disabled="!panel.query"
      @click="emit('refresh')"
    >
      刷新
    </el-button>
    <el-button
      size="small"
      @click="emit('apply')"
    >
      应用
    </el-button>
  </div>
  <el-skeleton
    v-if="panel.query && data?.loading"
    :rows="2"
    animated
  />
  <el-alert
    v-else-if="panel.query && data?.error"
    type="error"
    :title="data?.error ?? ''"
    :closable="false"
    show-icon
  />
  <el-table
    v-else-if="panel.query && data && data.events.length"
    :data="data.events"
    size="small"
  >
    <el-table-column
      prop="level"
      label="级别"
      width="90"
    />
    <el-table-column
      prop="message"
      label="消息"
    />
  </el-table>
  <p
    v-else-if="panel.query"
    class="meta"
  >
    近 24 小时无命中
  </p>
  <p
    v-else
    class="meta"
  >
    输入查询条件后点击「应用」，保存布局会记住查询。
  </p>
</template>

<style scoped>
.custom-query-bar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
