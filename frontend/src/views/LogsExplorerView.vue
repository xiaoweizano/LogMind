<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElCol,
  ElDatePicker,
  ElDrawer,
  ElInput,
  ElMessage,
  ElOption,
  ElRow,
  ElSelect,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
  ElTooltip,
} from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import { exportLogs, getEventContext, searchLogs } from "@/api/logs";
import type { SearchEvent } from "@/api/logs";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const form = reactive({
  query: "",
  level: "" as string,
  service: "",
  host: "",
  range: [new Date(Date.now() - 24 * 3600 * 1000), new Date()] as [Date, Date] | null,
});
const events = ref<SearchEvent[]>([]);
const nextCursor = ref<string | null>(null);
const loading = ref(false);
const errorText = ref<string | null>(null);
const searched = ref(false);

const selected = ref<SearchEvent | null>(null);
const drawerVisible = ref(false);
const contextEvents = ref<SearchEvent[]>([]);
const contextLoading = ref(false);

// 导出（PRODUCT_SPEC 扩展：检索结果 CSV/JSONL）
const exportFormat = ref<"csv" | "jsonl">("csv");
const exporting = ref(false);

const LEVEL_COLORS: Record<string, string> = {
  ERROR: "danger",
  CRITICAL: "danger",
  FATAL: "danger",
  WARNING: "warning",
  INFO: "info",
  DEBUG: "info",
};

function toIso(d: Date): string {
  return d.toISOString();
}

async function doSearch(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !form.range) return;
  loading.value = true;
  errorText.value = null;
  try {
    const resp = await searchLogs({
      projectId,
      query: form.query,
      level: form.level || null,
      service: form.service || null,
      host: form.host || null,
      time_start: toIso(form.range[0]),
      time_end: toIso(form.range[1]),
      limit: 50,
    });
    events.value = resp.events;
    nextCursor.value = resp.next_cursor;
    searched.value = true;
  } catch (err) {
    errorText.value = err instanceof ApiError || err instanceof Error ? err.message : "搜索失败";
  } finally {
    loading.value = false;
  }
}

async function loadMore(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !nextCursor.value || !form.range) return;
  loading.value = true;
  try {
    const resp = await searchLogs({
      projectId,
      query: form.query,
      level: form.level || null,
      service: form.service || null,
      host: form.host || null,
      time_start: toIso(form.range[0]),
      time_end: toIso(form.range[1]),
      limit: 50,
      cursor: nextCursor.value,
    });
    events.value.push(...resp.events);
    nextCursor.value = resp.next_cursor;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

/** 导出当前查询条件的所有命中（服务端分页循环，不依赖页面已加载的数据）。 */
async function doExport(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !form.range) return;
  exporting.value = true;
  try {
    const { blob, filename } = await exportLogs(projectId, {
      query: form.query,
      level: form.level || null,
      service: form.service || null,
      host: form.host || null,
      time_start: toIso(form.range[0]),
      time_end: toIso(form.range[1]),
      format: exportFormat.value,
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename ?? `logmind-export.${exportFormat.value}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    ElMessage.success("导出已开始下载");
  } catch (err) {
    ElMessage.error(err instanceof ApiError || err instanceof Error ? err.message : "导出失败");
  } finally {
    exporting.value = false;
  }
}

async function openDetail(row: SearchEvent): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  selected.value = row;
  drawerVisible.value = true;
  contextLoading.value = true;
  contextEvents.value = [];
  try {
    const resp = await getEventContext(projectId, row.event_id, 10, 10);
    contextEvents.value = resp.events;
  } catch {
    contextEvents.value = [];
  } finally {
    contextLoading.value = false;
  }
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

/** 从查询串提取需高亮的自由词（PRODUCT_SPEC §5.4 关键词高亮）。 */
function highlightTerms(): string[] {
  const terms: string[] = [];
  const re = /"([^"]+)"|(\S+)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(form.query)) !== null) {
    if (m[1]) {
      terms.push(m[1]); // 引号短语
    } else if (m[2] && !m[2].includes(":")) {
      terms.push(m[2]); // 裸词（跳过 level:xx 这类字段过滤）
    }
  }
  return [...new Set(terms.filter((t) => t.length > 0))].sort((a, b) => b.length - a.length);
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** 返回已转义并高亮的消息 HTML（关键词用 <mark> 包裹；内容全部转义防 XSS）。 */
function highlightedMessage(message: string): string {
  const terms = highlightTerms();
  let html = escapeHtml(message);
  const special = /[.*+?^${}()|[\]\\]/g;
  for (const term of terms) {
    const pattern = escapeHtml(term).replace(special, "\\$&");
    html = html.replace(new RegExp(pattern, "gi"), (hit) => `<mark>${hit}</mark>`);
  }
  return html;
}

async function copyText(text: string, label: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success(`${label}已复制`);
  } catch {
    ElMessage.error("复制失败，请手动选择");
  }
}

function eventQueryLink(row: SearchEvent): string {
  const params = new URLSearchParams({ project_id: auth.currentProjectId ?? "" });
  return `${window.location.origin}/search?event=${row.event_id}&${params.toString()}`;
}

onMounted(() => {
  // 默认时间窗：最近 24 小时
});
</script>

<template>
  <section>
    <h2>日志检索</h2>

    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <template v-else>
      <div class="filter-bar">
        <el-row :gutter="8">
          <el-col :span="10">
            <el-input
              v-model="form.query"
              placeholder="level:ERROR service:pay &quot;connection timeout&quot; free word"
              @keyup.enter="doSearch"
            />
          </el-col>
          <el-col :span="4">
            <el-select
              v-model="form.level"
              placeholder="级别"
              clearable
            >
              <el-option
                label="ERROR"
                value="ERROR"
              />
              <el-option
                label="WARNING"
                value="WARNING"
              />
              <el-option
                label="INFO"
                value="INFO"
              />
              <el-option
                label="DEBUG"
                value="DEBUG"
              />
            </el-select>
          </el-col>
          <el-col :span="4">
            <el-input
              v-model="form.service"
              placeholder="service"
            />
          </el-col>
          <el-col :span="10">
            <el-date-picker
              v-model="form.range"
              type="datetimerange"
              start-placeholder="开始"
              end-placeholder="结束"
              :default-time="[new Date(0, 0, 0, 0, 0), new Date(0, 0, 0, 23, 59)]"
            />
          </el-col>
          <el-col :span="2">
            <el-button
              type="primary"
              :loading="loading"
              @click="doSearch"
            >
              搜索
            </el-button>
          </el-col>
        </el-row>
        <div class="export-bar">
          <el-select
            v-model="exportFormat"
            size="small"
            class="export-format"
          >
            <el-option
              label="CSV"
              value="csv"
            />
            <el-option
              label="JSONL"
              value="jsonl"
            />
          </el-select>
          <el-button
            size="small"
            :loading="exporting"
            :disabled="!form.range"
            @click="doExport"
          >
            导出全部结果
          </el-button>
          <span class="export-hint">按当前查询条件导出（服务端分页取数，单次有行数上限）</span>
        </div>
        <p class="hint">
          支持 level:/service:/host:/logger:/trace_id: 字段过滤、引号短语与自由词
        </p>
      </div>

      <el-skeleton
        v-if="loading && !searched"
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
      <el-alert
        v-else-if="searched && events.length === 0"
        type="info"
        title="没有匹配的日志事件"
        :closable="false"
        show-icon
      />
      <template v-else-if="searched">
        <el-table
          :data="events"
          size="small"
          @row-click="openDetail"
        >
          <el-table-column
            label="时间"
            width="170"
          >
            <template #default="{ row }">
              {{ formatTime(row.event_time) }}
            </template>
          </el-table-column>
          <el-table-column
            label="级别"
            width="90"
          >
            <template #default="{ row }">
              <el-tag
                :type="(LEVEL_COLORS[row.level] ?? 'info') as never"
                size="small"
              >
                {{ row.level }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            prop="service"
            label="服务"
            width="110"
          />
          <el-table-column
            label="消息"
            min-width="400"
            show-overflow-tooltip
          >
            <template #default="{ row }">
              <span v-html="highlightedMessage(row.message)" />
            </template>
          </el-table-column>
          <el-table-column
            label="操作"
            width="120"
          >
            <template #default="{ row }">
              <el-tooltip
                content="复制事件 ID"
                placement="top"
              >
                <el-button
                  link
                  size="small"
                  @click.stop="copyText((row as SearchEvent).event_id, '事件 ID')"
                >
                  ID
                </el-button>
              </el-tooltip>
              <el-tooltip
                content="复制原文"
                placement="top"
              >
                <el-button
                  link
                  size="small"
                  @click.stop="copyText((row as SearchEvent).message, '原文')"
                >
                  原文
                </el-button>
              </el-tooltip>
              <el-tooltip
                content="复制查询链接"
                placement="top"
              >
                <el-button
                  link
                  size="small"
                  @click.stop="copyText(eventQueryLink(row as SearchEvent), '链接')"
                >
                  链接
                </el-button>
              </el-tooltip>
            </template>
          </el-table-column>
        </el-table>
        <div
          v-if="nextCursor"
          class="load-more"
        >
          <el-button
            :loading="loading"
            @click="loadMore"
          >
            加载更多
          </el-button>
        </div>
      </template>

      <el-drawer
        v-model="drawerVisible"
        :with-header="false"
        size="55%"
      >
        <template v-if="selected">
          <h3>{{ formatTime(selected.event_time) }} · {{ selected.level }}</h3>
          <p class="meta">
            service={{ selected.service }} · host={{ selected.host }} ·
            parser={{ selected.parser_name }} · lines {{ selected.line_start }}-{{ selected.line_end }}
          </p>
          <p
            v-if="selected.trace_id"
            class="meta"
          >
            trace_id={{ selected.trace_id }}
          </p>
          <div class="copy-bar">
            <el-button
              size="small"
              @click="copyText(selected.event_id, '事件 ID')"
            >
              复制事件 ID
            </el-button>
            <el-button
              size="small"
              @click="copyText(selected.message, '原文')"
            >
              复制原文
            </el-button>
            <el-button
              size="small"
              @click="copyText(eventQueryLink(selected), '链接')"
            >
              复制查询链接
            </el-button>
          </div>
          <pre class="message">{{ selected.message }}</pre>
          <h4>上下文（同文件 ±10 条）</h4>
          <el-skeleton
            v-if="contextLoading"
            :rows="4"
            animated
          />
          <div
            v-else
            class="context-list"
          >
            <div
              v-for="ev in contextEvents"
              :key="ev.event_id"
              class="context-row"
              :class="{ anchor: ev.event_id === selected.event_id }"
            >
              <span class="context-time">{{ formatTime(ev.event_time) }}</span>
              <span class="context-level">{{ ev.level }}</span>
              <span class="context-msg">{{ ev.message }}</span>
            </div>
          </div>
        </template>
      </el-drawer>
    </template>
  </section>
</template>

<style scoped>
:deep(mark),
mark {
  background: var(--el-color-warning-light-5);
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}

.filter-bar {
  margin-bottom: 12px;
}

.hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
  margin: 4px 0 0;
}

.export-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.export-format {
  width: 96px;
}

.export-hint {
  color: var(--el-text-color-placeholder);
  font-size: 12px;
}

.load-more {
  margin-top: 8px;
  text-align: center;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.message {
  background: var(--el-fill-color-light);
  padding: 12px;
  border-radius: 4px;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 12px;
}

.copy-bar {
  display: flex;
  gap: 8px;
  margin: 8px 0 12px;
}

.context-row {
  display: flex;
  gap: 8px;
  font-size: 12px;
  padding: 3px 6px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.context-row.anchor {
  background: var(--el-color-primary-light-9);
  font-weight: 600;
}

.context-time {
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}
</style>
