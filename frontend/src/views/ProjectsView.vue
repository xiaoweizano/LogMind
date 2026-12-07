<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDialog,
  ElForm,
  ElFormItem,
  ElInput,
  ElMessage,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ApiError } from "@/api/client";
import { createProject, listProjects } from "@/api/projects";
import { useAuthStore } from "@/stores/auth";
import type { Project } from "@/types/api";

const auth = useAuthStore();
const router = useRouter();

const projects = ref<Project[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const form = reactive({ name: "", description: "" });

async function refresh(): Promise<void> {
  loading.value = true;
  try {
    const page = await listProjects({ limit: 100 });
    projects.value = page.items;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载项目失败";
  } finally {
    loading.value = false;
  }
}

function openDialog(): void {
  form.name = "";
  form.description = "";
  formError.value = null;
  dialogVisible.value = true;
}

async function submit(): Promise<void> {
  if (!form.name.trim()) {
    formError.value = "项目名称不能为空";
    return;
  }
  submitting.value = true;
  formError.value = null;
  try {
    await createProject(form.name.trim(), form.description.trim());
    dialogVisible.value = false;
    ElMessage.success("项目已创建");
    // 刷新当前用户的项目列表（新项目会自动成为其项目管理员）
    await auth.fetchMe();
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "创建失败";
  } finally {
    submitting.value = false;
  }
}

function openProject(project: Project): void {
  if (!auth.user?.memberships.some((m) => m.project_id === project.id)) {
    ElMessage.warning("你尚未被加入该项目");
    return;
  }
  auth.currentProjectId = project.id;
  void router.push("/");
}

function formatTime(value: string): string {
  return new Date(value).toLocaleString();
}

onMounted(refresh);
</script>

<template>
  <section>
    <div class="toolbar">
      <h2>项目</h2>
      <el-button
        v-if="auth.isSystemAdmin"
        type="primary"
        @click="openDialog"
      >
        新建项目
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
      v-else-if="projects.length === 0"
      type="info"
      title="暂无项目"
      description="请联系系统管理员创建项目"
      :closable="false"
      show-icon
    />
    <el-table
      v-else
      :data="projects"
      size="small"
      @row-click="openProject"
    >
      <el-table-column
        prop="name"
        label="名称"
        min-width="200"
      />
      <el-table-column
        prop="description"
        label="描述"
        min-width="280"
        show-overflow-tooltip
      />
      <el-table-column
        label="状态"
        width="90"
      >
        <template #default="{ row }">
          <el-tag
            :type="row.status === 'active' ? 'success' : 'info'"
            size="small"
          >
            {{ row.status === "active" ? "活跃" : row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="创建时间"
        width="170"
      >
        <template #default="{ row }">
          {{ formatTime(row.created_at) }}
        </template>
      </el-table-column>
    </el-table>

    <el-dialog
      v-model="dialogVisible"
      title="新建项目"
      width="460"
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
        <el-form-item label="项目名称">
          <el-input
            v-model="form.name"
            maxlength="100"
            show-word-limit
          />
        </el-form-item>
        <el-form-item label="描述（可选）">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
          />
        </el-form-item>
      </el-form>
      <p class="meta">
        创建者自动成为该项目的项目管理员。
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
          创建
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

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.form-error {
  margin-bottom: 12px;
}
</style>