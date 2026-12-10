<script setup lang="ts">
import { ElDropdown, ElDropdownItem, ElDropdownMenu, ElMessage, ElOption, ElSelect } from "element-plus";
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import brandMark from "@/assets/brand-mark.svg";
import { useAuthStore } from "@/stores/auth";
import ChangePasswordDialog from "@/components/ChangePasswordDialog.vue";

const auth = useAuthStore();
const router = useRouter();
const pwdDialogVisible = ref(false);

const ROLE_LABELS: Record<string, string> = {
  system_admin: "系统管理员",
  user: "用户",
  project_admin: "项目管理员",
  analyst: "分析员",
  viewer: "查看者",
};

const currentRoleLabel = computed(() => {
  if (!auth.user) return "";
  const project = auth.currentProject;
  if (project) {
    return ROLE_LABELS[project.role] ?? project.role;
  }
  return ROLE_LABELS[auth.user.global_role] ?? auth.user.global_role;
});

function onProjectChange(projectId: string): void {
  auth.currentProjectId = projectId;
}

async function onLogout(): Promise<void> {
  try {
    await auth.logout();
    await router.push({ name: "login" });
  } catch (err) {
    ElMessage.error(err instanceof Error ? err.message : "登出失败，请重试");
  }
}

function onUserCommand(command: string): void {
  if (command === "logout") {
    void onLogout();
  } else if (command === "password") {
    pwdDialogVisible.value = true;
  }
}
</script>

<template>
  <el-container class="app-shell">
    <el-header class="app-header">
      <div class="app-brand">
        <router-link
          to="/"
          class="app-title"
        >
          <img
            class="app-logo"
            :src="brandMark"
            alt=""
            width="30"
            height="30"
          >
          <span class="app-name">LogMind</span>
        </router-link>
        <span class="app-subtitle">智能日志分析平台</span>
      </div>
      <div
        v-if="auth.user"
        class="header-actions"
      >
        <el-select
          v-if="auth.user.memberships.length > 0"
          :model-value="auth.currentProjectId ?? undefined"
          placeholder="选择项目"
          size="small"
          class="project-select"
          @change="onProjectChange"
        >
          <el-option
            v-for="membership in auth.user.memberships"
            :key="membership.project_id"
            :value="membership.project_id"
            :label="membership.project_name"
          />
        </el-select>
        <router-link
          v-if="auth.isSystemAdmin"
          to="/admin/users"
          class="header-link"
        >
          用户管理
        </router-link>
        <router-link
          v-if="auth.isSystemAdmin"
          to="/admin/audit"
          class="header-link"
        >
          审计
        </router-link>
        <router-link
          v-if="auth.isSystemAdmin"
          to="/projects"
          class="header-link"
        >
          项目
        </router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/search"
          class="header-link"
        >检索</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/anomalies"
          class="header-link"
        >异常</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/ai"
          class="header-link"
        >AI</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/reports"
          class="header-link"
        >报告</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/files"
          class="header-link"
        >文件</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/tasks"
          class="header-link"
        >任务</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/sources"
          class="header-link"
        >数据源</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/notifications"
          class="header-link"
        >通知</router-link>
        <router-link
          v-if="auth.currentProjectId"
          to="/rules"
          class="header-link"
        >规则</router-link>
        <router-link
          v-if="auth.currentProjectId"
          :to="`/projects/${auth.currentProjectId}/members`"
          class="header-link"
        >
          成员管理
        </router-link>
        <el-dropdown @command="onUserCommand">
          <span class="user-info user-dropdown-trigger">
            {{ auth.user.display_name }}（{{ currentRoleLabel }}） ▾
          </span>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="password">
                修改密码
              </el-dropdown-item>
              <el-dropdown-item
                command="logout"
                divided
              >
                退出登录
              </el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
      <div v-else>
        <router-link
          to="/login"
          class="header-link"
        >登录</router-link>
      </div>
    </el-header>
    <el-main>
      <router-view />
    </el-main>
    <footer class="app-footer">
      <img
        class="app-footer-mark"
        :src="brandMark"
        alt=""
        width="16"
        height="16"
      >
      <span>LogMind · 智能日志分析平台</span>
    </footer>
  </el-container>

  <ChangePasswordDialog v-model="pwdDialogVisible" />
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
}

.app-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--el-border-color-light);
  background-color: var(--el-bg-color);
}

.app-brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.app-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 20px;
  font-weight: 600;
  color: var(--el-color-primary);
  text-decoration: none;
}

.app-logo {
  display: block;
  width: 30px;
  height: 30px;
}

.app-name {
  letter-spacing: 0.01em;
}

.app-subtitle {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.header-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}

.project-select {
  width: 180px;
}

.header-link {
  color: var(--el-text-color-regular);
  text-decoration: none;
  font-size: 14px;
}

.user-info {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.app-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 12px 0;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
  border-top: 1px solid var(--el-border-color-lighter);
}

.app-footer-mark {
  opacity: 0.7;
}
</style>
