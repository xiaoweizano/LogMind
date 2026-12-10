import { createRouter, createWebHistory } from "vue-router";
import { useAuthStore } from "@/stores/auth";
// 视图懒加载：每个路由独立 chunk，首屏（登录页）最小化
const AdminUsersView = () => import("@/views/AdminUsersView.vue");
const AiView = () => import("@/views/AiView.vue");
const AnomaliesView = () => import("@/views/AnomaliesView.vue");
const FilesView = () => import("@/views/FilesView.vue");
const HomeView = () => import("@/views/HomeView.vue");
const LoginView = () => import("@/views/LoginView.vue");
const LogsExplorerView = () => import("@/views/LogsExplorerView.vue");
const NotificationSettingsView = () => import("@/views/NotificationSettingsView.vue");
const ProjectMembersView = () => import("@/views/ProjectMembersView.vue");
const AuditLogView = () => import("@/views/AuditLogView.vue");
const ProjectsView = () => import("@/views/ProjectsView.vue");
const ReportsView = () => import("@/views/ReportsView.vue");
const RulesView = () => import("@/views/RulesView.vue");
const SourcesView = () => import("@/views/SourcesView.vue");
const TasksView = () => import("@/views/TasksView.vue");
const TaskDetailView = () => import("@/views/TaskDetailView.vue");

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
    { path: "/tasks", name: "tasks", component: TasksView },
    { path: "/tasks/:taskId", name: "task-detail", component: TaskDetailView },
    { path: "/search", name: "search", component: LogsExplorerView },
    { path: "/anomalies", name: "anomalies", component: AnomaliesView },
    { path: "/ai", name: "ai", component: AiView },
    { path: "/reports", name: "reports", component: ReportsView },
    { path: "/sources", name: "sources", component: SourcesView },
    { path: "/notifications", name: "notifications", component: NotificationSettingsView },
    { path: "/rules", name: "rules", component: RulesView },
    { path: "/projects", name: "projects", component: ProjectsView },
    {
      path: "/admin/audit",
      name: "admin-audit",
      component: AuditLogView,
      meta: { requiresAdmin: true },
    },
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
