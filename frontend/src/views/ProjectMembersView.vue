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
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { onMounted, ref } from "vue";
import { useRoute } from "vue-router";
import { ApiError } from "@/api/client";
import { addMember, getProject, listMembers, removeMember } from "@/api/projects";
import type { MemberOut, ProjectDetail, ProjectRole } from "@/types/api";

const route = useRoute();
const projectId = String(route.params.projectId);

const project = ref<ProjectDetail | null>(null);
const members = ref<MemberOut[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const newEmail = ref("");
const newRole = ref<ProjectRole>("viewer");

const ROLE_LABELS: Record<ProjectRole, string> = {
  project_admin: "项目管理员",
  analyst: "分析员",
  viewer: "查看者",
};

async function refresh(): Promise<void> {
  loading.value = true;
  try {
    project.value = await getProject(projectId);
    members.value = await listMembers(projectId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载项目信息失败";
  } finally {
    loading.value = false;
  }
}

async function submitAdd(): Promise<void> {
  submitting.value = true;
  formError.value = null;
  try {
    await addMember(projectId, { email: newEmail.value, role: newRole.value });
    dialogVisible.value = false;
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "添加失败";
  } finally {
    submitting.value = false;
  }
}

async function remove(user: MemberOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定将 ${user.email} 移出项目？`,
      "移出成员",
      { confirmButtonText: "确定", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return; // 用户取消
  }
  try {
    await removeMember(projectId, user.user_id);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "移出失败");
  }
}

onMounted(refresh);
</script>

<template>
  <section>
    <div class="toolbar">
      <h2>项目成员{{ project ? ` · ${project.name}` : "" }}</h2>
      <el-button
        type="primary"
        @click="dialogVisible = true"
      >
        添加成员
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
    <template v-else>
      <el-table :data="members">
        <el-table-column
          prop="email"
          label="邮箱"
          min-width="200"
        />
        <el-table-column
          prop="display_name"
          label="名称"
          min-width="120"
        />
        <el-table-column
          label="项目角色"
          width="130"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.role === 'project_admin' ? 'danger' : row.role === 'analyst' ? 'warning' : 'info'"
              size="small"
            >
              {{ ROLE_LABELS[row.role as ProjectRole] }}
            </el-tag>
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
              @click="remove(row as MemberOut)"
            >
              移出
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-dialog
      v-model="dialogVisible"
      title="添加成员"
      width="420"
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
        <el-form-item label="用户邮箱">
          <el-input
            v-model="newEmail"
            placeholder="name@company.com"
          />
        </el-form-item>
        <el-form-item label="项目角色">
          <el-select v-model="newRole">
            <el-option
              label="查看者"
              value="viewer"
            />
            <el-option
              label="分析员"
              value="analyst"
            />
            <el-option
              label="项目管理员"
              value="project_admin"
            />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">
          取消
        </el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitAdd"
        >
          添加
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

.form-error {
  margin-bottom: 12px;
}
</style>
