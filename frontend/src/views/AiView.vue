<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElCheckbox,
  ElDialog,
  ElInput,
  ElMessage,
  ElOption,
  ElSelect,
  ElSkeleton,
  ElTag,
} from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import {
  chatAnalysis,
  createAnalysis,
  getAiPolicy,
  listProviders,
  previewAnalysis,
  putAiPolicy,
} from "@/api/ai";
import type { AiAnalysis, ProviderConfig } from "@/api/ai";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const providers = ref<ProviderConfig[]>([]);
const cloudEnabled = ref(false);
const policyLoaded = ref(false);
const loading = ref(true);
const errorText = ref<string | null>(null);

const form = reactive({
  providerId: "" as string,
  targetType: "anomaly_group" as "anomaly_group" | "incident",
  targetId: "",
  question: "",
  confirmed: false,
});

const previewVisible = ref(false);
const preview = reactive<{
  evidence_count: number;
  redacted_preview: string;
  redaction_mapping: Record<string, string>;
  omitted_summary: string;
  cloud_allowed: boolean | null;
}>({ evidence_count: 0, redacted_preview: "", redaction_mapping: {}, omitted_summary: "", cloud_allowed: null });

const result = ref<AiAnalysis | null>(null);
const running = ref(false);
const chatQuestion = ref("");
const chatting = ref(false);

const isAdmin = computed(() => auth.isSystemAdmin);

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    providers.value = await listProviders();
    try {
      const policy = await getAiPolicy(projectId);
      cloudEnabled.value = Boolean(policy.cloud_enabled);
    } catch {
      cloudEnabled.value = false; // 无管理权限时按未开启展示
    }
    policyLoaded.value = true;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

async function togglePolicy(value: boolean): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    await putAiPolicy(projectId, value);
    ElMessage.success("策略已更新");
  } catch (err) {
    cloudEnabled.value = false;
    ElMessage.error(err instanceof ApiError ? err.message : "策略更新失败");
  }
}

async function doPreview(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !form.providerId || !form.targetId) {
    ElMessage.warning("请填写 Provider 与目标 ID");
    return;
  }
  try {
    const resp = await previewAnalysis(projectId, {
      provider_id: form.providerId,
      anomaly_group_id: form.targetType === "anomaly_group" ? form.targetId : null,
      incident_id: form.targetType === "incident" ? form.targetId : null,
    });
    Object.assign(preview, resp);
    previewVisible.value = true;
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "预览失败");
  }
}

async function doRun(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId || !form.confirmed) return;
  running.value = true;
  try {
    result.value = await createAnalysis(projectId, {
      provider_id: form.providerId,
      analysis_type: "incident_rca",
      anomaly_group_id: form.targetType === "anomaly_group" ? form.targetId : null,
      incident_id: form.targetType === "incident" ? form.targetId : null,
      question: form.question,
      confirmed: true,
    });
    previewVisible.value = false;
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "分析失败");
  } finally {
    running.value = false;
  }
}

async function doChat(): Promise<void> {
  if (!result.value || !chatQuestion.value) return;
  chatting.value = true;
  try {
    const resp = await chatAnalysis(result.value.id, chatQuestion.value);
    result.value.chat.push({ question: chatQuestion.value, answer: resp.answer });
    chatQuestion.value = "";
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "追问失败");
  } finally {
    chatting.value = false;
  }
}

onMounted(refresh);
</script>

<template>
  <section>
    <h2>AI 分析</h2>
    <el-alert
      v-if="!auth.currentProjectId"
      type="info"
      title="请先在顶部选择项目"
      :closable="false"
      show-icon
    />
    <el-skeleton
      v-else-if="loading"
      :rows="4"
      animated
    />
    <template v-else>
      <el-alert
        type="warning"
        title="云端 AI 默认关闭。启用前请确认脱敏预览内容；本地 Provider（Ollama）不受云端开关限制。"
        :closable="false"
        show-icon
      />

      <div
        v-if="isAdmin"
        class="policy-row"
      >
        <span>本项目云端外发授权：</span>
        <el-checkbox
          :model-value="cloudEnabled"
          @change="(v: unknown) => togglePolicy(Boolean(v))"
        >
          允许云端调用（{{ providers.filter((p) => p.enabled && !p.is_local).length }} 个已启用云端 Provider）
        </el-checkbox>
      </div>

      <div class="form">
        <el-select
          v-model="form.providerId"
          placeholder="Provider"
          class="w220"
        >
          <el-option
            v-for="p in providers.filter((p) => p.enabled)"
            :key="p.id"
            :value="p.id"
            :label="`${p.name}（${p.is_local ? '本地' : '云端'}）`"
          />
        </el-select>
        <el-select
          v-model="form.targetType"
          class="w160"
        >
          <el-option
            label="异常组"
            value="anomaly_group"
          />
          <el-option
            label="问题事件"
            value="incident"
          />
        </el-select>
        <el-input
          v-model="form.targetId"
          placeholder="目标 ID（从异常中心复制）"
          class="flex1"
        />
        <el-input
          v-model="form.question"
          placeholder="问题（可选，默认根因分析）"
          class="flex1"
        />
        <el-button @click="doPreview">
          外发预览
        </el-button>
      </div>

      <template v-if="result">
        <el-alert
          v-if="result.status !== 'succeeded'"
          :type="result.status === 'invalid_output' ? 'warning' : 'error'"
          :title="`分析状态：${result.status}`"
          :description="result.error_message ?? ''"
          :closable="false"
          show-icon
        />
        <template v-else>
          <h3>摘要</h3>
          <p>{{ result.result.summary }}</p>
          <h3>事实（observations）</h3>
          <ul>
            <li
              v-for="(obs, i) in result.result.observations"
              :key="i"
            >
              {{ obs.statement }}
              <el-tag
                v-for="evRef in obs.evidence_refs"
                :key="evRef"
                size="small"
                class="ev-tag"
              >
                {{ evRef }}
              </el-tag>
            </li>
          </ul>
          <h3>推断（hypotheses）</h3>
          <ul>
            <li
              v-for="(hyp, i) in result.result.hypotheses"
              :key="i"
            >
              {{ hyp.statement }} <el-tag size="small">
                {{ hyp.confidence }}
              </el-tag>
              <div class="reason">
                {{ hyp.reasoning }}
              </div>
            </li>
          </ul>
          <h3>未知（unknowns）</h3>
          <ul>
            <li
              v-for="(u, i) in result.result.unknowns"
              :key="i"
            >
              {{ u }}
            </li>
          </ul>
          <h3>建议（recommendations）</h3>
          <ul>
            <li
              v-for="(rec, i) in result.result.recommendations"
              :key="i"
            >
              {{ rec.action }}（风险 {{ rec.risk }}）
            </li>
          </ul>
          <p
            v-if="result.result.dropped_evidence_refs?.length"
            class="meta"
          >
            已丢弃无效证据引用：{{ result.result.dropped_evidence_refs.join(", ") }}
          </p>
          <p class="meta">
            {{ result.provider }} / {{ result.model }} · tokens
            {{ result.token_input }}→{{ result.token_output }} ·
            prompt v{{ result.prompt_version }} · 脱敏 v{{ result.redaction_policy_version }}
          </p>
          <div class="chat-box">
            <el-input
              v-model="chatQuestion"
              placeholder="追问…"
              @keyup.enter="doChat"
            />
            <el-button
              :loading="chatting"
              @click="doChat"
            >
              追问
            </el-button>
          </div>
          <div
            v-for="(c, i) in result.chat"
            :key="i"
            class="chat-item"
          >
            <b>问：</b>{{ c.question }}<br><b>答：</b>{{ c.answer }}
          </div>
        </template>
      </template>

      <el-dialog
        v-model="previewVisible"
        title="外发预览（脱敏后）"
        width="680"
      >
        <p class="meta">
          证据 {{ preview.evidence_count }} 条{{ preview.omitted_summary ? `；${preview.omitted_summary}` : "" }}
        </p>
        <p
          v-if="preview.cloud_allowed === false"
          class="meta"
        >
          ⚠️ 当前策略不允许云端调用，执行将被拒绝。
        </p>
        <pre class="preview">{{ preview.redacted_preview }}</pre>
        <p class="meta">
          脱敏映射（不含原值）：{{ Object.keys(preview.redaction_mapping).join(", ") || "无" }}
        </p>
        <el-checkbox v-model="form.confirmed">
          我已确认以上脱敏内容可以发送
        </el-checkbox>
        <template #footer>
          <el-button @click="previewVisible = false">
            取消
          </el-button>
          <el-button
            type="primary"
            :loading="running"
            :disabled="!form.confirmed"
            @click="doRun"
          >
            确认并执行分析
          </el-button>
        </template>
      </el-dialog>
    </template>
  </section>
</template>

<style scoped>
.policy-row {
  margin: 12px 0;
}

.form {
  display: flex;
  gap: 8px;
  margin: 12px 0;
  flex-wrap: wrap;
}

.w220 { width: 220px; }
.w160 { width: 160px; }
.flex1 { flex: 1; }

.ev-tag { margin-left: 4px; }
.reason { color: var(--el-text-color-secondary); font-size: 12px; }
.meta { color: var(--el-text-color-secondary); font-size: 12px; }
.chat-box { display: flex; gap: 8px; margin: 12px 0; flex: 1; }
.chat-item { font-size: 13px; padding: 6px 0; border-bottom: 1px dashed var(--el-border-color-lighter); }
.preview { background: var(--el-fill-color-light); padding: 12px; border-radius: 4px; white-space: pre-wrap; font-size: 12px; max-height: 300px; overflow: auto; }
</style>
