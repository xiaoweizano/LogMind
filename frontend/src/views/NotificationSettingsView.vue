<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDialog,
  ElDrawer,
  ElForm,
  ElFormItem,
  ElInput,
  ElMessage,
  ElMessageBox,
  ElOption,
  ElSelect,
  ElSkeleton,
  ElSwitch,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { computed, onMounted, ref } from "vue";
import { ApiError } from "@/api/client";
import {
  createChannel,
  deleteChannel,
  listChannels,
  listDeliveries,
  testChannel,
  updateChannel,
  type ChannelOut,
  type ChannelType,
  type DeliveryOut,
  type MinSeverity,
  type NotificationEvent,
} from "@/api/notifications";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const channels = ref<ChannelOut[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);

const projectRole = computed(() => auth.roleIn(auth.currentProjectId ?? ""));
const canManage = computed(
  () => projectRole.value === "project_admin" || auth.isSystemAdmin,
);

const TYPE_LABELS: Record<ChannelType, string> = {
  slack: "Slack",
  wecom: "企业微信",
  dingtalk: "钉钉",
  feishu: "飞书",
  custom: "自定义",
};
const EVENT_LABELS: Record<NotificationEvent, string> = {
  "anomaly_group.created": "新异常组",
  "incident.created": "新问题事件",
  "incident.status_changed": "问题状态变更",
};
const SEVERITY_LABELS: Record<MinSeverity, string> = {
  critical: "严重及以上",
  high: "高及以上",
  medium: "中及以上",
  low: "低及以上",
  info: "全部",
};
interface SelectOption<T extends string> {
  value: T;
  label: string;
}
const TYPE_OPTIONS: SelectOption<ChannelType>[] = [
  { value: "slack", label: TYPE_LABELS.slack },
  { value: "wecom", label: TYPE_LABELS.wecom },
  { value: "dingtalk", label: TYPE_LABELS.dingtalk },
  { value: "feishu", label: TYPE_LABELS.feishu },
  { value: "custom", label: TYPE_LABELS.custom },
];
const EVENT_OPTIONS: SelectOption<NotificationEvent>[] = [
  { value: "anomaly_group.created", label: EVENT_LABELS["anomaly_group.created"] },
  { value: "incident.created", label: EVENT_LABELS["incident.created"] },
  { value: "incident.status_changed", label: EVENT_LABELS["incident.status_changed"] },
];
const SEVERITY_OPTIONS: { value: MinSeverity; label: string }[] = [
  { value: "critical", label: SEVERITY_LABELS.critical },
  { value: "high", label: SEVERITY_LABELS.high },
  { value: "medium", label: SEVERITY_LABELS.medium },
  { value: "low", label: SEVERITY_LABELS.low },
  { value: "info", label: SEVERITY_LABELS.info },
];

// ---- 新建 / 编辑 ----
const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const editing = ref<ChannelOut | null>(null);
const formName = ref("");
const formType = ref<ChannelType>("slack");
const formUrl = ref("");
const formSecret = ref("");
const formEvents = ref<NotificationEvent[]>(["anomaly_group.created"]);
const formMinSeverity = ref<MinSeverity | null>(null);
const formEnabled = ref(true);

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !canManage.value) {
    loading.value = false;
    return;
  }
  loading.value = true;
  try {
    channels.value = await listChannels(projectId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

function openCreate(): void {
  editing.value = null;
  formName.value = "";
  formType.value = "slack";
  formUrl.value = "";
  formSecret.value = "";
  formEvents.value = ["anomaly_group.created"];
  formMinSeverity.value = null;
  formEnabled.value = true;
  formError.value = null;
  dialogVisible.value = true;
}

function openEdit(channel: ChannelOut): void {
  editing.value = channel;
  formName.value = channel.name;
  formType.value = channel.channel_type;
  formUrl.value = channel.url;
  formSecret.value = ""; // 不回显；留空表示不修改
  formEvents.value = [...channel.events];
  formMinSeverity.value = channel.min_severity;
  formEnabled.value = channel.enabled;
  formError.value = null;
  dialogVisible.value = true;
}

async function submit(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  if (!formName.value || !formUrl.value) {
    formError.value = "请填写名称与 Webhook URL";
    return;
  }
  submitting.value = true;
  formError.value = null;
  try {
    const base = {
      name: formName.value,
      channel_type: formType.value,
      url: formUrl.value,
      events: formEvents.value,
      min_severity: formMinSeverity.value,
      enabled: formEnabled.value,
    };
    if (editing.value) {
      const payload: Record<string, unknown> = { ...base };
      if (formSecret.value) payload.secret = formSecret.value;
      await updateChannel(projectId, editing.value.id, payload);
      ElMessage.success("通道已更新");
    } else {
      await createChannel(projectId, { ...base, secret: formSecret.value });
      ElMessage.success("通道已创建");
    }
    dialogVisible.value = false;
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError || err instanceof Error ? err.message : "保存失败";
  } finally {
    submitting.value = false;
  }
}

async function remove(channel: ChannelOut): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    await ElMessageBox.confirm(`确定删除通道「${channel.name}」？`, "删除确认", {
      type: "warning",
    });
  } catch {
    return;
  }
  try {
    await deleteChannel(projectId, channel.id);
    ElMessage.success("已删除");
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "删除失败");
  }
}

async function sendTest(channel: ChannelOut): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  testingId.value = channel.id;
  try {
    const result = await testChannel(projectId, channel.id);
    if (result.ok) {
      ElMessage.success("测试消息已送达");
    } else {
      ElMessage.error(`测试失败：${result.error ?? "未知错误"}`);
    }
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "测试失败");
  } finally {
    testingId.value = null;
  }
}

async function toggleEnabled(channel: ChannelOut, value: boolean): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    await updateChannel(projectId, channel.id, { enabled: value });
    channel.enabled = value;
  } catch (err) {
    channel.enabled = !value;
    ElMessage.error(err instanceof Error ? err.message : "更新失败");
  }
}

// ---- 投递记录 ----
const testingId = ref<string | null>(null);
const drawerVisible = ref(false);
const deliveries = ref<DeliveryOut[]>([]);
const deliveriesTotal = ref(0);
const deliveriesLoading = ref(false);
const deliveryStatus = ref<string>("");
const DELIVERY_STATUS_LABELS: Record<DeliveryOut["status"], string> = {
  pending: "待投递",
  sent: "已送达",
  failed: "失败",
  gave_up: "已放弃",
};
const DELIVERY_STATUS_OPTIONS: { value: DeliveryOut["status"]; label: string }[] = [
  { value: "pending", label: DELIVERY_STATUS_LABELS.pending },
  { value: "sent", label: DELIVERY_STATUS_LABELS.sent },
  { value: "failed", label: DELIVERY_STATUS_LABELS.failed },
  { value: "gave_up", label: DELIVERY_STATUS_LABELS.gave_up },
];

async function openDeliveries(): Promise<void> {
  drawerVisible.value = true;
  await refreshDeliveries();
}

async function refreshDeliveries(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  deliveriesLoading.value = true;
  try {
    const resp = await listDeliveries(projectId, {
      status: deliveryStatus.value || undefined,
      limit: 50,
    });
    deliveries.value = resp.items;
    deliveriesTotal.value = resp.total;
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "加载投递记录失败");
  } finally {
    deliveriesLoading.value = false;
  }
}

function deliveryStatusOf(row: DeliveryOut): string {
  return DELIVERY_STATUS_LABELS[row.status];
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

onMounted(() => {
  void refresh();
});
</script>

<template>
  <section>
    <h2>告警通知</h2>

    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <el-alert
      v-else-if="!canManage"
      type="info"
      title="仅项目管理员可配置告警通知"
      :closable="false"
      show-icon
    />
    <template v-else>
      <div class="toolbar">
        <el-button
          type="primary"
          @click="openCreate"
        >
          新建通知通道
        </el-button>
        <el-button @click="openDeliveries">
          投递记录
        </el-button>
      </div>

      <el-skeleton
        v-if="loading"
        :rows="3"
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
        v-else-if="channels.length === 0"
        type="info"
        title="尚未配置通知通道。新建后，新异常组/问题事件会推送到指定平台。"
        :closable="false"
        show-icon
      />
      <el-table
        v-else
        :data="channels"
        size="small"
      >
        <el-table-column
          prop="name"
          label="名称"
          min-width="140"
        />
        <el-table-column
          label="类型"
          width="110"
        >
          <template #default="{ row }">
            <el-tag size="small">
              {{ TYPE_LABELS[(row as ChannelOut).channel_type] }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="订阅"
          min-width="180"
        >
          <template #default="{ row }">
            {{
              (row as ChannelOut).events.map((e: NotificationEvent) => EVENT_LABELS[e]).join("、")
            }}
            <span
              v-if="(row as ChannelOut).min_severity"
              class="muted"
            >
              · {{ SEVERITY_LABELS[(row as ChannelOut).min_severity as MinSeverity] }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          label="状态"
          width="160"
        >
          <template #default="{ row }">
            <el-switch
              :model-value="(row as ChannelOut).enabled"
              size="small"
              @change="(v: string | number | boolean) => toggleEnabled(row as ChannelOut, Boolean(v))"
            />
            <div
              v-if="(row as ChannelOut).last_error"
              class="error-text"
              :title="(row as ChannelOut).last_error ?? ''"
            >
              最近失败：{{ (row as ChannelOut).last_error }}
            </div>
            <div
              v-else-if="(row as ChannelOut).last_sent_at"
              class="muted"
            >
              最近送达：{{ formatTime((row as ChannelOut).last_sent_at) }}
            </div>
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="220"
        >
          <template #default="{ row }">
            <el-button
              size="small"
              :loading="testingId === (row as ChannelOut).id"
              @click="sendTest(row as ChannelOut)"
            >
              测试
            </el-button>
            <el-button
              size="small"
              @click="openEdit(row as ChannelOut)"
            >
              编辑
            </el-button>
            <el-button
              size="small"
              type="danger"
              link
              @click="remove(row as ChannelOut)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-dialog
      v-model="dialogVisible"
      :title="editing ? '编辑通知通道' : '新建通知通道'"
      width="520px"
    >
      <el-alert
        v-if="formError"
        type="error"
        :title="formError"
        :closable="false"
        show-icon
        class="dialog-error"
      />
      <el-form
        label-position="top"
        @submit.prevent="submit"
      >
        <el-form-item label="名称">
          <el-input
            v-model="formName"
            placeholder="例如：运维值班群"
          />
        </el-form-item>
        <el-form-item label="平台类型">
          <el-select
            v-model="formType"
            class="full"
          >
            <el-option
              v-for="item in TYPE_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="Webhook URL（必须 https）">
          <el-input
            v-model="formUrl"
            placeholder="https://hooks.slack.com/services/..."
          />
        </el-form-item>
        <el-form-item
          v-if="formType === 'dingtalk' || formType === 'custom'"
          :label="formType === 'dingtalk' ? '加签密钥（可选）' : 'HMAC 签名密钥（可选）'"
        >
          <el-input
            v-model="formSecret"
            type="password"
            show-password
            :placeholder="editing?.has_secret ? '已设置；留空表示不修改' : '不填则不带签名'"
          />
        </el-form-item>
        <el-form-item label="订阅事件">
          <el-select
            v-model="formEvents"
            multiple
            class="full"
          >
            <el-option
              v-for="item in EVENT_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="最低严重级">
          <el-select
            v-model="formMinSeverity"
            clearable
            placeholder="不限制"
            class="full"
          >
            <el-option
              v-for="item in SEVERITY_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="formEnabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submit"
        >
          保存
        </el-button>
      </template>
    </el-dialog>

    <el-drawer
      v-model="drawerVisible"
      title="投递记录"
      size="640px"
    >
      <div class="toolbar">
        <el-select
          v-model="deliveryStatus"
          placeholder="全部状态"
          clearable
          size="small"
          class="status-filter"
          @change="refreshDeliveries"
        >
          <el-option
            v-for="item in DELIVERY_STATUS_OPTIONS"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <span class="muted">共 {{ deliveriesTotal }} 条</span>
      </div>
      <el-skeleton
        v-if="deliveriesLoading"
        :rows="4"
        animated
      />
      <el-table
        v-else
        :data="deliveries"
        size="small"
      >
        <el-table-column
          label="时间"
          width="170"
        >
          <template #default="{ row }">
            {{ formatTime((row as DeliveryOut).created_at) }}
          </template>
        </el-table-column>
        <el-table-column
          prop="event_type"
          label="事件"
          width="170"
        />
        <el-table-column
          label="状态"
          width="100"
        >
          <template #default="{ row }">
            <el-tag
              size="small"
              :type="(row as DeliveryOut).status === 'sent' ? 'success'
                : (row as DeliveryOut).status === 'gave_up' ? 'danger' : 'warning'"
            >
              {{ deliveryStatusOf(row as DeliveryOut) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          prop="attempts"
          label="尝试"
          width="70"
        />
        <el-table-column
          label="错误"
          min-width="160"
        >
          <template #default="{ row }">
            <span class="error-text">{{ (row as DeliveryOut).last_error ?? "" }}</span>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>
  </section>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 12px 0;
}

.full {
  width: 100%;
}

.dialog-error {
  margin-bottom: 12px;
}

.status-filter {
  width: 140px;
}

.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.error-text {
  color: var(--el-color-danger);
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
