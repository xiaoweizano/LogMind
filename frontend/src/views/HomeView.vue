<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElInput,
  ElMessage,
  ElOption,
  ElSelect,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { computed, onMounted, ref } from "vue";
import { ApiError } from "@/api/client";
import { getDashboard, getDashboardLayout, queryPanelData, saveDashboardLayout } from "@/api/reports";
import type { DashboardData, PanelKind, PanelSize, PanelSpec } from "@/api/reports";
import { getSystemMetrics } from "@/api/metrics";
import type { SystemMetrics } from "@/api/metrics";
import { getHealth } from "@/api/health";
import type { HealthResponse } from "@/types/api";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const dashboard = ref<DashboardData | null>(null);
const loading = ref(true);
const errorText = ref<string | null>(null);

// 布局（服务端按 用户 × 项目 保存）
const panels = ref<PanelSpec[]>([]);
const editing = ref(false);
const draft = ref<PanelSpec[]>([]);
const savingLayout = ref(false);

const PANEL_LABELS: Record<PanelKind, string> = {
  totals: "事件计数",
  trend: "事件趋势",
  counts: "异常与任务计数",
  tasks: "最近导入任务",
  health: "系统健康（管理员）",
  custom_query: "自定义查询",
};
const SIZE_LABELS: Record<PanelSize, string> = { sm: "窄", md: "中", lg: "宽" };

// 系统健康（仅 System Admin）
const health = ref<HealthResponse | null>(null);
const metrics = ref<SystemMetrics | null>(null);

// 自定义查询面板的数据（按查询串缓存）
const panelData = ref<Record<string, { events: Array<{ event_id: string; level: string; message: string }>; has_more: boolean; loading: boolean; error: string | null }>>({});

async function refreshSystem(): Promise<void> {
  if (!auth.isSystemAdmin) return;
  try {
    health.value = await getHealth();
  } catch {
    health.value = null;
  }
  try {
    metrics.value = await getSystemMetrics();
  } catch {
    metrics.value = null;
  }
}

async function loadPanelData(query: string | null | undefined): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !query) return;
  if (panelData.value[query]?.loading) return;
  panelData.value = {
    ...panelData.value,
    [query]: { events: [], has_more: false, loading: true, error: null },
  };
  try {
    const resp = await queryPanelData(projectId, { query, hours: 24 });
    panelData.value = {
      ...panelData.value,
      [query]: { events: resp.events, has_more: resp.has_more, loading: false, error: null },
    };
  } catch (err) {
    panelData.value = {
      ...panelData.value,
      [query]: {
        events: [],
        has_more: false,
        loading: false,
        error: err instanceof Error ? err.message : "查询失败",
      },
    };
  }
}

async function refreshLayout(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    const layout = await getDashboardLayout(projectId);
    panels.value = layout.panels;
  } catch {
    // 布局接口失败时退回默认展示，不影响主数据
    panels.value = [
      { panel: "totals", size: "sm" },
      { panel: "trend", size: "lg" },
      { panel: "counts", size: "sm" },
      { panel: "tasks", size: "md" },
    ];
  }
  for (const p of panels.value) {
    if (p.panel === "custom_query" && p.query) void loadPanelData(p.query);
  }
}

async function refresh(): Promise<void> {
  void refreshSystem();
  void refreshLayout();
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

// ---- 布局编辑 ----
function startEdit(): void {
  draft.value = panels.value.map((p) => ({ ...p }));
  editing.value = true;
}

function cancelEdit(): void {
  editing.value = false;
}

function movePanel(index: number, delta: number): void {
  const target = index + delta;
  if (target < 0 || target >= draft.value.length) return;
  const next = [...draft.value];
  [next[index], next[target]] = [next[target]!, next[index]!];
  draft.value = next;
}

function removePanel(index: number): void {
  draft.value = draft.value.filter((_, i) => i !== index);
}

function addPanel(kind: PanelKind): void {
  if (draft.value.some((p) => p.panel === kind && kind !== "custom_query")) return;
  draft.value = [
    ...draft.value,
    { panel: kind, size: kind === "trend" ? "lg" : "md", query: null, title: null },
  ];
}

async function saveLayout(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  if (draft.value.length === 0) {
    ElMessage.warning("至少保留一个面板");
    return;
  }
  savingLayout.value = true;
  try {
    await saveDashboardLayout(projectId, draft.value);
    panels.value = draft.value.map((p) => ({ ...p }));
    editing.value = false;
    ElMessage.success("布局已保存");
    for (const p of panels.value) {
      if (p.panel === "custom_query" && p.query) void loadPanelData(p.query);
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "保存失败");
  } finally {
    savingLayout.value = false;
  }
}

function visiblePanels(): PanelSpec[] {
  return panels.value.filter((p) => p.panel !== "health" || auth.isSystemAdmin);
}

// ---- 自定义查询面板内联编辑 ----
const queryDrafts = ref<Record<number, string>>({});

function editQuery(index: number, value: string | null | undefined): void {
  queryDrafts.value = { ...queryDrafts.value, [index]: value ?? "" };
}

function applyQuery(index: number): void {
  const q = (queryDrafts.value[index] ?? "").trim();
  if (!q) return;
  const next = panels.value.map((p, i) =>
    i === index && p.panel === "custom_query" ? { ...p, query: q } : p,
  );
  panels.value = next;
}

const gridClass = computed(() => (editing.value ? "panel-grid editing" : "panel-grid"));

onMounted(() => {
  void refresh();
});
</script>

<template>
  <section class="home">
    <div class="home-head">
      <h2>工作台</h2>
      <div
        v-if="auth.currentProjectId && dashboard"
        class="layout-actions"
      >
        <template v-if="!editing">
          <el-button
            size="small"
            @click="startEdit"
          >
            自定义布局
          </el-button>
        </template>
        <template v-else>
          <el-select
            size="small"
            placeholder="添加面板"
            class="add-panel"
            @change="(v: unknown) => addPanel(v as PanelKind)"
          >
            <el-option
              v-for="(label, value) in PANEL_LABELS"
              :key="value"
              :label="label"
              :value="value"
            />
          </el-select>
          <el-button
            size="small"
            @click="cancelEdit"
          >
            取消
          </el-button>
          <el-button
            type="primary"
            size="small"
            :loading="savingLayout"
            @click="saveLayout"
          >
            保存
          </el-button>
        </template>
      </div>
    </div>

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
      <!-- 编辑态：排序/移除面板 -->
      <div
        v-if="editing"
        class="edit-list"
      >
        <div
          v-for="(panel, index) in draft"
          :key="`${panel.panel}-${index}`"
          class="edit-row"
        >
          <span class="edit-label">{{ PANEL_LABELS[panel.panel] }}</span>
          <el-select
            v-model="panel.size"
            size="small"
            class="size-select"
          >
            <el-option
              v-for="(label, value) in SIZE_LABELS"
              :key="value"
              :label="label"
              :value="value"
            />
          </el-select>
          <el-button
            size="small"
            :disabled="index === 0"
            @click="movePanel(index, -1)"
          >
            上移
          </el-button>
          <el-button
            size="small"
            :disabled="index === draft.length - 1"
            @click="movePanel(index, 1)"
          >
            下移
          </el-button>
          <el-button
            size="small"
            type="danger"
            link
            @click="removePanel(index)"
          >
            移除
          </el-button>
        </div>
        <p
          v-if="draft.length === 0"
          class="meta"
        >
          已移除全部面板，请添加至少一个。
        </p>
      </div>

      <!-- 展示态：按布局渲染 -->
      <div
        v-else
        :class="gridClass"
      >
        <template
          v-for="(panel, index) in visiblePanels()"
          :key="`${panel.panel}-${index}`"
        >
          <div
            class="panel"
            :class="`panel-${panel.size}`"
          >
            <template v-if="panel.panel === 'totals'">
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

            <template v-else-if="panel.panel === 'counts'">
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

            <template v-else-if="panel.panel === 'trend'">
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
            </template>

            <template v-else-if="panel.panel === 'tasks'">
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

            <template v-else-if="panel.panel === 'health'">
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
                      <span
                        :class="metrics.scheduler.stale ? 'bad' : 'ok'"
                      >{{ metrics.scheduler.stale ? "停摆" : "正常" }}</span>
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

            <template v-else-if="panel.panel === 'custom_query'">
              <h3>{{ panel.title || "自定义查询" }}</h3>
              <div class="custom-query-bar">
                <el-input
                  size="small"
                  placeholder="level:ERROR service:pay"
                  :model-value="panel.query ?? ''"
                  @update:model-value="(v: string) => editQuery(index, v)"
                />
                <el-button
                  size="small"
                  :disabled="!panel.query"
                  @click="loadPanelData(panel.query)"
                >
                  刷新
                </el-button>
                <el-button
                  size="small"
                  @click="applyQuery(index)"
                >
                  应用
                </el-button>
              </div>
              <el-skeleton
                v-if="panel.query && panelData[panel.query]?.loading"
                :rows="2"
                animated
              />
              <el-alert
                v-else-if="panel.query && panelData[panel.query]?.error"
                type="error"
                :title="panelData[panel.query]?.error ?? ''"
                :closable="false"
                show-icon
              />
              <el-table
                v-else-if="panel.query && panelData[panel.query]?.events.length"
                :data="panelData[panel.query]?.events ?? []"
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
          </div>
        </template>
      </div>

      <p class="meta">
        统计口径：近 24 小时，按事件时间（UTC）统计。
      </p>
    </template>
  </section>
</template>

<style scoped>
.home-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}

.layout-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.add-panel {
  width: 150px;
}

.edit-list {
  border: 1px dashed var(--el-border-color);
  border-radius: 6px;
  padding: 12px;
  margin-bottom: 16px;
}

.edit-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
}

.edit-label {
  min-width: 140px;
  font-size: 13px;
}

.size-select {
  width: 90px;
}

.panel-grid {
  display: grid;
  grid-template-columns: repeat(12, 1fr);
  gap: 12px;
  margin-bottom: 16px;
}

.panel-sm { grid-column: span 4; }
.panel-md { grid-column: span 6; }
.panel-lg { grid-column: span 12; }

@media (max-width: 900px) {
  .panel-sm, .panel-md, .panel-lg { grid-column: span 12; }
}

.custom-query-bar {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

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
