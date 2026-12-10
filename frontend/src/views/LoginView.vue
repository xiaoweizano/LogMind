<script setup lang="ts">
import { ElAlert, ElButton, ElCard, ElForm, ElFormItem, ElInput } from "element-plus";
import { reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ApiError } from "@/api/client";
import brandMark from "@/assets/brand-mark.svg";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();
const route = useRoute();

const form = reactive({ email: "", password: "" });
const loading = ref(false);
const errorMessage = ref<string | null>(null);

async function submit(): Promise<void> {
  if (!form.email || !form.password) {
    errorMessage.value = "请输入邮箱和密码";
    return;
  }
  loading.value = true;
  errorMessage.value = null;
  try {
    await auth.login(form.email, form.password);
    const redirect = typeof route.query.redirect === "string" ? route.query.redirect : "/";
    await router.push(redirect);
  } catch (err) {
    if (err instanceof ApiError && err.code === "RATE_LIMITED") {
      errorMessage.value = "登录失败次数过多，账号已临时锁定，请稍后重试";
    } else {
      errorMessage.value = err instanceof Error ? err.message : "登录失败，请稍后重试";
    }
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-hero">
      <img
        class="login-logo"
        :src="brandMark"
        alt="LogMind"
        width="56"
        height="56"
      >
      <h1 class="login-brand">
        LogMind
      </h1>
      <p class="login-tagline">
        智能日志分析平台
      </p>
    </div>
    <el-card class="login-card">
      <h2>LogMind 登录</h2>
      <el-alert
        v-if="errorMessage"
        type="error"
        :title="errorMessage"
        :closable="false"
        show-icon
        class="login-error"
      />
      <el-form
        label-position="top"
        @submit.prevent="submit"
      >
        <el-form-item label="邮箱">
          <el-input
            v-model="form.email"
            name="email"
            autocomplete="username"
            placeholder="name@company.com"
          />
        </el-form-item>
        <el-form-item label="密码">
          <el-input
            v-model="form.password"
            type="password"
            name="password"
            autocomplete="current-password"
            show-password
          />
        </el-form-item>
        <el-button
          type="primary"
          native-type="submit"
          :loading="loading"
          class="login-submit"
        >
          登录
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 8vh;
  gap: 24px;
}

.login-hero {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
}

.login-logo {
  width: 56px;
  height: 56px;
}

.login-brand {
  margin: 4px 0 0;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.01em;
  color: var(--el-color-primary);
}

.login-tagline {
  margin: 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.login-card {
  width: 380px;
}

.login-error {
  margin-bottom: 12px;
}

.login-submit {
  width: 100%;
}
</style>
