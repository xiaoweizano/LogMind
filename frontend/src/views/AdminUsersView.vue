<script setup lang="ts">
import {
  ElAlert,
  ElButton,
  ElDialog,
  ElForm,
  ElFormItem,
  ElInput,
  ElMessage,
  ElOption,
  ElSelect,
  ElSkeleton,
  ElTable,
  ElTableColumn,
  ElTag,
} from "element-plus";
import { onMounted, reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import { createUser, listUsers, updateUser } from "@/api/users";
import type { UserOut } from "@/types/api";

const users = ref<UserOut[]>([]);
const total = ref(0);
const loading = ref(true);
const errorText = ref<string | null>(null);

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const form = reactive({
  email: "",
  display_name: "",
  password: "",
  global_role: "user" as "user" | "system_admin",
});

async function refresh(): Promise<void> {
  loading.value = true;
  try {
    const page = await listUsers({ limit: 100 });
    users.value = page.items;
    total.value = page.total;
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载用户列表失败";
  } finally {
    loading.value = false;
  }
}

function openDialog(): void {
  form.email = "";
  form.display_name = "";
  form.password = "";
  form.global_role = "user";
  formError.value = null;
  dialogVisible.value = true;
}

async function submitCreate(): Promise<void> {
  submitting.value = true;
  formError.value = null;
  try {
    await createUser({ ...form });
    dialogVisible.value = false;
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "创建失败";
  } finally {
    submitting.value = false;
  }
}

async function toggleStatus(user: UserOut): Promise<void> {
  const target = user.status === "active" ? "disabled" : "active";
  try {
    await updateUser(user.id, { status: target });
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "操作失败");
  }
}

function formatTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

onMounted(refresh);
</script>

<template>
  <section>
    <div class="toolbar">
      <h2>用户管理</h2>
      <el-button
        type="primary"
        @click="openDialog"
      >
        新建用户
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
      <el-table :data="users">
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
          label="全局角色"
          width="120"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.global_role === 'system_admin' ? 'danger' : 'info'"
              size="small"
            >
              {{ row.global_role === "system_admin" ? "系统管理员" : "普通用户" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="状态"
          width="90"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.status === 'active' ? 'success' : 'warning'"
              size="small"
            >
              {{ row.status === "active" ? "启用" : "禁用" }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="最近登录"
          width="170"
        >
          <template #default="{ row }">
            {{ formatTime(row.last_login_at) }}
          </template>
        </el-table-column>
        <el-table-column
          label="操作"
          width="100"
        >
          <template #default="{ row }">
            <el-button
              link
              size="small"
              @click="toggleStatus(row as UserOut)"
            >
              {{ row.status === "active" ? "禁用" : "启用" }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <p class="meta">
        共 {{ total }} 名用户
      </p>
    </template>

    <el-dialog
      v-model="dialogVisible"
      title="新建用户"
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
        <el-form-item label="邮箱">
          <el-input
            v-model="form.email"
            placeholder="name@company.com"
          />
        </el-form-item>
        <el-form-item label="显示名称">
          <el-input v-model="form.display_name" />
        </el-form-item>
        <el-form-item label="初始密码（至少 10 位）">
          <el-input
            v-model="form.password"
            type="password"
            show-password
          />
        </el-form-item>
        <el-form-item label="全局角色">
          <el-select v-model="form.global_role">
            <el-option
              label="普通用户"
              value="user"
            />
            <el-option
              label="系统管理员"
              value="system_admin"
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
          @click="submitCreate"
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
