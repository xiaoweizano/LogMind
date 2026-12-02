import { createRouter, createWebHistory } from "vue-router";
import AdminUsersView from "@/views/AdminUsersView.vue";
import AiView from "@/views/AiView.vue";
import AnomaliesView from "@/views/AnomaliesView.vue";
import FilesView from "@/views/FilesView.vue";
import HomeView from "@/views/HomeView.vue";
import LoginView from "@/views/LoginView.vue";
import LogsExplorerView from "@/views/LogsExplorerView.vue";
import ProjectMembersView from "@/views/ProjectMembersView.vue";
import ReportsView from "@/views/ReportsView.vue";
import TaskDetailView from "@/views/TaskDetailView.vue";
import { useAuthStore } from "@/stores/auth";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView, meta: { public: true } },
    { path: "/", name: "home", component: HomeView },
    {
      path: "/admin/users",
      name: "admin-users",
      component: AdminUsersView,
      meta: { requiresAdmin: true },
    },
    {
      path: "/projects/:projectId/members",
      name: "project-members",
      component: ProjectMembersView,
    },
    { path: "/files", name: "files", component: FilesView },
    { path: "/tasks/:taskId", name: "task-detail", component: TaskDetailView },
    { path: "/search", name: "search", component: LogsExplorerView },
    { path: "/anomalies", name: "anomalies", component: AnomaliesView },
    { path: "/ai", name: "ai", component: AiView },
    { path: "/reports", name: "reports", component: ReportsView },
    { path: "/:pathMatch(.*)*", redirect: "/" },
  ],
});

// 认证守卫：未登录跳登录页；admin 页面要求 system_admin
router.beforeEach(async (to) => {
  const auth = useAuthStore();
  if (!auth.loaded) {
    await auth.fetchMe();
  }
  if (to.meta.public) {
    return to.name === "login" && auth.user ? { name: "home" } : true;
  }
  if (!auth.user) {
    return { name: "login", query: { redirect: to.fullPath } };
  }
  if (to.meta.requiresAdmin && !auth.isSystemAdmin) {
    return { name: "home" };
  }
  return true;
});

export default router;
