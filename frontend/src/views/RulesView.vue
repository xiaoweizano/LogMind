<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDialog,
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
import { computed, onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import {
  createGlobalRule,
  createProjectRule,
  deleteGlobalRule,
  deleteProjectRule,
  listProjectRules,
  updateGlobalRule,
  updateProjectRule,
  type MatchType,
  type RuleOut,
  type RuleSeverity,
} from "@/api/rules";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const rules = ref<RuleOut[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);
const includeGlobal = ref(true);

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const editing = ref<RuleOut | null>(null);
const form = reactive({
  name: "",
  match_type: "keyword" as MatchType,
  pattern: "",
  severity: "medium" as RuleSeverity,
  scope: "project" as "project" | "global",
});

const MATCH_LABELS: Record<MatchType, string> = {
  level: "级别",
  keyword: "关键词",
  exception: "异常类型",
};
const SEVERITY_TYPES: Record<RuleSeverity, "danger" | "warning" | "info"> = {
  critical: "danger",
  high: "danger",
  medium: "warning",
  low: "info",
  info: "info",
};

const projectRole = computed(() => auth.roleIn(auth.currentProjectId ?? ""));
const canEditProject = computed(
  () => projectRole.value === "project_admin" || auth.isSystemAdmin,
);

function editable(rule: RuleOut): boolean {
  return rule.project_id === null ? auth.isSystemAdmin : canEditProject.value;
}

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    rules.value = await listProjectRules(projectId, includeGlobal.value);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载规则失败";
  } finally {
    loading.value = false;
  }
}

async function toggleIncludeGlobal(value: boolean): Promise<void> {
  includeGlobal.value = value;
  await refresh();
}

function openCreate(): void {
  editing.value = null;
  form.name = "";
  form.match_type = "keyword";
  form.pattern = "";
  form.severity = "medium";
  form.scope = "project";
  formError.value = null;
  dialogVisible.value = true;
}

function openEdit(rule: RuleOut): void {
  editing.value = rule;
  form.name = rule.name;
  form.match_type = rule.match_type;
  form.pattern = rule.pattern;
  form.severity = rule.severity;
  form.scope = rule.project_id === null ? "global" : "project";
  formError.value = null;
  dialogVisible.value = true;
}

async function submit(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  submitting.value = true;
  formError.value = null;
  try {
    if (editing.value) {
      const payload = { pattern: form.pattern, severity: form.severity };
      if (editing.value.project_id === null) {
        await updateGlobalRule(editing.value.id, payload);
      } else {
        await updateProjectRule(projectId, editing.value.id, payload);
      }
    } else if (form.scope === "global") {
      await createGlobalRule({
        name: form.name,
        match_type: form.match_type,
        pattern: form.pattern,
        severity: form.severity,
      });
    } else {
      await createProjectRule(projectId, {
        name: form.name,
        match_type: form.match_type,
        pattern: form.pattern,
        severity: form.severity,
      });
    }
    dialogVisible.value = false;
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "保存失败";
  } finally {
    submitting.value = false;
  }
}

async function toggleEnabled(rule: RuleOut, enabled: boolean): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    if (rule.project_id === null) {
      await updateGlobalRule(rule.id, { enabled });
    } else {
      await updateProjectRule(projectId, rule.id, { enabled });
    }
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "操作失败");
  }
}

async function remove(rule: RuleOut): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  try {
    await ElMessageBox.confirm(
      `删除规则「${rule.name}」？已产生的异常组不受影响。`,
      "删除规则",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    if (rule.project_id === null) {
      await deleteGlobalRule(rule.id);
    } else {
      await deleteProjectRule(projectId, rule.id);
    }
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "删除失败");
  }
}

onMounted(refresh);
</script>

<template>
  <section>
    <div class="toolbar">
      <h2>检测规则</h2>
      <div class="actions">
        <span class="meta">包含全局规则</span>
        <el-switch
          :model-value="includeGlobal"
          @change="toggleIncludeGlobal(Boolean($event))"
        />
        <el-button
          v-if="canEditProject || auth.isSystemAdmin"
          type="primary"
          @click="openCreate"
        >
          新建规则
        </el-button>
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
    <el-table
      v-else
      :data="rules"
      size="small"
    >
      <el-table-column
        prop="name"
        label="名称"
        min-width="180"
      />
      <el-table-column
        label="作用域"
        width="90"
      >
        <template #default="{ row }">
          <el-tag
            :type="row.project_id === null ? 'warning' : 'info'"
            size="small"
          >
            {{ row.project_id === null ? "全局" : "项目" }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="匹配"
        width="100"
      >
        <template #default="{ row }">
          {{ MATCH_LABELS[row.match_type as MatchType] }}
        </template>
      </el-table-column>
      <el-table-column
        prop="pattern"
        label="模式"
        min-width="220"
        show-overflow-tooltip
      />
      <el-table-column
        label="严重级"
        width="90"
      >
        <template #default="{ row }">
          <el-tag
            :type="SEVERITY_TYPES[row.severity as RuleSeverity] ?? 'info'"
            size="small"
          >
            {{ row.severity }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="版本"
        width="70"
      >
        <template #default="{ row }">
          v{{ row.version }}
        </template>
      </el-table-column>
      <el-table-column
        label="启用"
        width="80"
      >
        <template #default="{ row }">
          <el-switch
            :model-value="row.enabled"
            :disabled="!editable(row as RuleOut)"
            @change="toggleEnabled(row as RuleOut, Boolean($event))"
          />
        </template>
      </el-table-column>
      <el-table-column
        label="操作"
        width="130"
      >
        <template #default="{ row }">
          <template v-if="editable(row as RuleOut)">
            <el-button
              link
              size="small"
              @click="openEdit(row as RuleOut)"
            >
              编辑
            </el-button>
            <el-button
              link
              size="small"
              type="danger"
              @click="remove(row as RuleOut)"
            >
              删除
            </el-button>
          </template>
          <span
            v-else
            class="meta"
          >只读</span>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog
      v-model="dialogVisible"
      :title="editing ? '编辑规则' : '新建规则'"
      width="480"
    >
      <el-alert
        v-if="formError"
        type="error"
        :title="formError"
        :closable="false"
        show-icon
        class="form-error"
      />
      <el-form label-position="top">
        <el-form-item
          v-if="!editing"
          label="名称"
        >
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item
          v-if="!editing"
          label="作用域"
        >
          <el-select v-model="form.scope">
            <el-option
              label="项目规则"
              value="project"
            />
            <el-option
              v-if="auth.isSystemAdmin"
              label="全局规则（所有项目）"
              value="global"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          v-if="!editing"
          label="匹配方式"
        >
          <el-select v-model="form.match_type">
            <el-option
              label="级别（如 ERROR）"
              value="level"
            />
            <el-option
              label="关键词（消息包含）"
              value="keyword"
            />
            <el-option
              label="异常类型（如 TimeoutException）"
              value="exception"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="模式">
          <el-input v-model="form.pattern" />
        </el-form-item>
        <el-form-item label="严重级">
          <el-select v-model="form.severity">
            <el-option
              label="info"
              value="info"
            />
            <el-option
              label="low"
              value="low"
            />
            <el-option
              label="medium"
              value="medium"
            />
            <el-option
              label="high"
              value="high"
            />
            <el-option
              label="critical"
              value="critical"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <p
        v-if="editing"
        class="meta"
      >
        修改模式或严重级会提升规则版本（v{{ editing.version }} → v{{ editing.version + 1 }}）
      </p>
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
  </section>
</template>

<style scoped>
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.form-error {
  margin-bottom: 12px;
}
</style>