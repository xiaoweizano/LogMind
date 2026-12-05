<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDialog,
  ElMessage,
  ElSkeleton,
  ElTabPane,
  ElTable,
  ElTableColumn,
  ElTag,
  ElTabs,
} from "element-plus";
import { onMounted, ref } from "vue";
import { ApiError } from "@/api/client";
import {
  getIncidentRelations,
  getIncidentTimeline,
  listAnomalyGroups,
  listIncidents,
  updateGroupStatus,
  updateIncidentStatus,
} from "@/api/anomalies";
import { getEvent } from "@/api/logs";
import type { AnomalyGroup, Incident, IncidentRelation } from "@/api/anomalies";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const groups = ref<AnomalyGroup[]>([]);
const groupTotal = ref(0);
const incidents = ref<Incident[]>([]);
const incidentTotal = ref(0);
const loading = ref(true);
const errorText = ref<string | null>(null);

const detailVisible = ref(false);
const detailIncident = ref<Incident | null>(null);
const relations = ref<IncidentRelation[]>([]);
const timelineEvents = ref<
  Array<{ event_id: string; event_time: string | null; level: string; message: string }>
>([]);

// A8: 异常组样本事件下钻
const samplesVisible = ref(false);
const samplesGroup = ref<AnomalyGroup | null>(null);
const sampleEvents = ref<Array<{ event_id: string; event_time: string | null; level: string; message: string }>>([]);
const samplesLoading = ref(false);

const SEVERITY_TYPES: Record<string, "danger" | "warning" | "info"> = {
  critical: "danger",
  high: "danger",
  medium: "warning",
  low: "info",
  info: "info",
};

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    const [g, i] = await Promise.all([
      listAnomalyGroups(projectId, { limit: 100 }),
      listIncidents(projectId, { limit: 100 }),
    ]);
    groups.value = g.items;
    groupTotal.value = g.total;
    incidents.value = i.items;
    incidentTotal.value = i.total;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载异常数据失败";
  } finally {
    loading.value = false;
  }
}

async function setGroupStatus(group: AnomalyGroup, status: string): Promise<void> {
  try {
    await updateGroupStatus(group.id, status);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "操作失败");
  }
}

async function setIncidentStatus(incident: Incident, status: string): Promise<void> {
  try {
    await updateIncidentStatus(incident.id, status);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "操作失败");
  }
}

async function openSamples(group: AnomalyGroup): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  samplesGroup.value = group;
  samplesVisible.value = true;
  sampleEvents.value = [];
  const events: typeof sampleEvents.value = [];
  for (const evId of group.sample_event_ids.slice(0, 5)) {
    try {
      const ev = await getEvent(projectId, evId);
      events.push(ev);
    } catch {
      // 单个样本 401/404 时跳过（例如索引重建后事件不存在）
    }
  }
  sampleEvents.value = events;
}

async function openIncident(incident: Incident): Promise<void> {
  detailIncident.value = incident;
  detailVisible.value = true;
  relations.value = [];
  timelineEvents.value = [];
  try {
    relations.value = await getIncidentRelations(incident.id);
  } catch {
    relations.value = [];
  }
  try {
    const timeline = await getIncidentTimeline(incident.id);
    timelineEvents.value = timeline.events;
  } catch {
    timelineEvents.value = [];
  }
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString();
}

const canOperate = (): boolean => {
  const role = auth.roleIn(auth.currentProjectId ?? "");
  return role === "analyst" || role === "project_admin" || auth.isSystemAdmin;
};

onMounted(refresh);
</script>

<template>
  <section>
    <h2>异常中心</h2>
    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <el-skeleton
      v-else-if="loading"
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
    <el-tabs v-else>
      <el-tab-pane :label="`异常组（${groupTotal}）`">
        <el-table
          :data="groups"
          size="small"
        >
          <el-table-column
            label="严重级"
            width="90"
          >
            <template #default="{ row }">
              <el-tag
                :type="(SEVERITY_TYPES[row.severity] ?? 'info') as never"
                size="small"
              >
                {{ row.severity }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            prop="title"
            label="标题"
            min-width="320"
            show-overflow-tooltip
          />
          <el-table-column
            prop="detector_type"
            label="检测器"
            width="100"
          />
          <el-table-column
            prop="occurrence_count"
            label="次数"
            width="80"
          />
          <el-table-column
            label="最近出现"
            width="170"
          >
            <template #default="{ row }">
              {{ formatTime(row.last_seen_at) }}
            </template>
          </el-table-column>
          <el-table-column
            prop="status"
            label="状态"
            width="110"
          />
          <el-table-column
            label="操作"
            width="240"
          >
            <template #default="{ row }">
              <el-button
                link
                size="small"
                @click="openSamples(row as AnomalyGroup)"
              >
                样本
              </el-button>
              <template v-if="canOperate() && row.status === 'open'">
                <el-button
                  link
                  size="small"
                  @click="setGroupStatus(row as AnomalyGroup, 'acknowledged')"
                >
                  确认
                </el-button>
                <el-button
                  link
                  size="small"
                  @click="setGroupStatus(row as AnomalyGroup, 'resolved')"
                >
                  解决
                </el-button>
                <el-button
                  link
                  size="small"
                  @click="setGroupStatus(row as AnomalyGroup, 'ignored')"
                >
                  忽略
                </el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane :label="`问题事件（${incidentTotal}）`">
        <el-alert
          type="info"
          title="问题关联为启发式推断（时间窗重叠），非确定因果"
          :closable="false"
          show-icon
          class="hint"
        />
        <el-table
          :data="incidents"
          size="small"
        >
          <el-table-column
            label="严重级"
            width="90"
          >
            <template #default="{ row }">
              <el-tag
                :type="(SEVERITY_TYPES[row.severity] ?? 'info') as never"
                size="small"
              >
                {{ row.severity }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column
            prop="title"
            label="标题"
            min-width="300"
            show-overflow-tooltip
          />
          <el-table-column
            label="时间窗"
            width="320"
          >
            <template #default="{ row }">
              {{ formatTime(row.first_seen_at) }} ~ {{ formatTime(row.last_seen_at) }}
            </template>
          </el-table-column>
          <el-table-column
            prop="status"
            label="状态"
            width="110"
          />
          <el-table-column
            label="操作"
            width="240"
          >
            <template #default="{ row }">
              <el-button
                link
                size="small"
                @click="openIncident(row as Incident)"
              >
                详情/时间线
              </el-button>
              <template v-if="canOperate() && row.status === 'open'">
                <el-button
                  link
                  size="small"
                  @click="setIncidentStatus(row as Incident, 'acknowledged')"
                >
                  确认
                </el-button>
                <el-button
                  link
                  size="small"
                  @click="setIncidentStatus(row as Incident, 'resolved')"
                >
                  解决
                </el-button>
                <el-button
                  link
                  size="small"
                  @click="setIncidentStatus(row as Incident, 'ignored')"
                >
                  忽略
                </el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <el-dialog
      v-model="detailVisible"
      :title="detailIncident?.title"
      width="720"
    >
      <p
        v-if="detailIncident"
        class="meta"
      >
        {{ detailIncident.summary }}
      </p>
      <h4>关联异常组（{{ relations.length }}）</h4>
      <ul class="relation-list">
        <li
          v-for="rel in relations"
          :key="rel.anomaly_group_id"
        >
          {{ rel.anomaly_group_id }} — {{ rel.relation_type }}（置信 {{ rel.confidence_label }}）：
          {{ rel.relation_reason }}
        </li>
      </ul>
      <h4>时间线（{{ timelineEvents.length }}）</h4>
      <div class="timeline">
        <div
          v-for="ev in timelineEvents"
          :key="ev.event_id"
          class="timeline-row"
        >
          <span class="tl-time">{{ ev.event_time ? formatTime(ev.event_time) : "—" }}</span>
          <el-tag
            :type="(SEVERITY_TYPES[ev.level] ?? 'info') as never"
            size="small"
          >
            {{ ev.level }}
          </el-tag>
          <span class="tl-msg">{{ ev.message }}</span>
        </div>
      </div>
    </el-dialog>
  
    <el-dialog
      v-model="samplesVisible"
      :title="samplesGroup?.title"
      width="720"
    >
      <p
        v-if="samplesGroup"
        class="meta"
      >
        检测器 {{ samplesGroup.detector_type }} · 出现 {{ samplesGroup.occurrence_count }} 次 ·
        采样 {{ sampleEvents.length }}/{{ samplesGroup.sample_event_ids.length }}
      </p>
      <div
        v-if="samplesLoading"
        class="samples"
      >
        加载样本中…
      </div>
      <div
        v-else
        class="samples"
      >
        <div
          v-for="ev in sampleEvents"
          :key="ev.event_id"
          class="sample-row"
        >
          <span class="sample-time">{{ ev.event_time ? formatTime(ev.event_time) : "—" }}</span>
          <el-tag size="small">
            {{ ev.level }}
          </el-tag>
          <span class="sample-msg">{{ ev.message }}</span>
        </div>
      </div>
    </el-dialog>
  </section>
</template>

<style scoped>
.hint {
  margin-bottom: 8px;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.relation-list {
  font-size: 12px;
  color: var(--el-text-color-regular);
  padding-left: 16px;
}

.timeline {
  max-height: 320px;
  overflow: auto;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  padding: 4px;
}

.timeline-row {
  display: flex;
  gap: 8px;
  font-size: 12px;
  padding: 3px 6px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.tl-time {
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.tl-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.samples {
  max-height: 400px;
  overflow: auto;
}

.sample-row {
  display: flex;
  gap: 8px;
  font-size: 12px;
  padding: 4px 6px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.sample-time {
  color: var(--el-text-color-secondary);
  white-space: nowrap;
}

.sample-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
