import { defineStore } from "pinia";
import { computed, ref } from "vue";
import * as authApi from "@/api/auth";
import type { CurrentUser, ProjectRole } from "@/types/api";

export const useAuthStore = defineStore("auth", () => {
  const user = ref<CurrentUser | null>(null);
  const loaded = ref(false);
  const currentProjectId = ref<string | null>(null);

  const isSystemAdmin = computed(() => user.value?.global_role === "system_admin");

  const currentProject = computed(
    () => user.value?.memberships.find((m) => m.project_id === currentProjectId.value) ?? null,
  );

  async function fetchMe(): Promise<void> {
    try {
      user.value = await authApi.fetchMe();
      if (!currentProjectId.value && user.value.memberships.length > 0) {
        currentProjectId.value = user.value.memberships[0]?.project_id ?? null;
      }
    } catch {
      user.value = null;
      currentProjectId.value = null;
    } finally {
      loaded.value = true;
    }
  }

  async function login(email: string, password: string): Promise<void> {
    user.value = await authApi.login(email, password);
    loaded.value = true;
    currentProjectId.value = user.value.memberships[0]?.project_id ?? null;
  }

  async function logout(): Promise<void> {
    console.log("[dbg] store.logout begin");
    await authApi.logout();
    console.log("[dbg] store.logout api ok");
    user.value = null;
    loaded.value = true;
    currentProjectId.value = null;
  }

  function roleIn(projectId: string): ProjectRole | null {
    return user.value?.memberships.find((m) => m.project_id === projectId)?.role ?? null;
  }

  return {
    user,
    loaded,
    currentProjectId,
    currentProject,
    isSystemAdmin,
    fetchMe,
    login,
    logout,
    roleIn,
  };
});
