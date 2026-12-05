<script setup lang="ts">
import { ElAlert, ElButton, ElDialog, ElForm, ElFormItem, ElInput, ElMessage } from "element-plus";
import { reactive, ref } from "vue";
import { ApiError } from "@/api/client";
import { changePassword } from "@/api/auth";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const visible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const form = reactive({
  current: "",
  next: "",
  confirm: "",
});

function open(): void {
  form.current = "";
  form.next = "";
  form.confirm = "";
  formError.value = null;
  visible.value = true;
}

async function submit(): Promise<void> {
  if (!form.current || !form.next) {
    formError.value = "请填写完整";
    return;
  }
  if (form.next !== form.confirm) {
    formError.value = "两次输入的新密码不一致";
    return;
  }
  submitting.value = true;
  formError.value = null;
  try {
    await changePassword(form.current, form.next);
    // 后端会吊销全部会话 → 需要重新登录
    ElMessage.success("密码已修改，请重新登录");
    auth.user = null;
    auth.loaded = true;
    visible.value = false;
    window.location.href = "/login";
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "修改失败";
  } finally {
    submitting.value = false;
  }
}

defineExpose({ open });
</script>

<template>
  <el-dialog
    v-model="visible"
    title="修改密码"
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
    <el-alert
      type="warning"
      title="修改后所有登录会话将失效，需要重新登录"
      :closable="false"
      show-icon
      class="form-error"
    />
    <el-form label-position="top">
      <el-form-item label="当前密码">
        <el-input
          v-model="form.current"
          type="password"
          show-password
        />
      </el-form-item>
      <el-form-item label="新密码（至少 10 位）">
        <el-input
          v-model="form.next"
          type="password"
          show-password
        />
      </el-form-item>
      <el-form-item label="确认新密码">
        <el-input
          v-model="form.confirm"
          type="password"
          show-password
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="submitting"
        @click="submit"
      >
        修改
      </el-button>
    </template>
  </el-dialog>
</template>
