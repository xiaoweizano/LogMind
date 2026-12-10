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
  addAllowlist,
  createDirectorySource,
  createDockerSource,
  createTailSource,
  deleteSource,
  listAllowlist,
  listSources,
  removeAllowlist,
  triggerScan,
  updateSource,
  watchStart,
  watchStop,
  type AllowlistEntry,
  type SourceOut,
} from "@/api/sources";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();

const sources = ref<SourceOut[]>([]);
const loading = ref(true);
const errorText = ref<string | null>(null);

const dialogVisible = ref(false);
const submitting = ref(false);
const formError = ref<string | null>(null);
const form = reactive({
  sourceType: "directory" as "directory" | "docker_json_file" | "file_tail",
  name: "",
  path: "",
  pattern: "*.log",
  recursive: false,
});

const allowlist = ref<AllowlistEntry[]>([]);
const newAllowPath = ref("");
const allowLoading = ref(false);

const canManage = computed(() => {
  const role = auth.roleIn(auth.currentProjectId ?? "");
  return role === "project_admin" || auth.isSystemAdmin;
});

async function refresh(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  loading.value = true;
  try {
    sources.value = await listSources(projectId);
    errorText.value = null;
  } catch (err) {
    errorText.value = err instanceof Error ? err.message : "加载数据源失败";
  } finally {
    loading.value = false;
    if (auth.isSystemAdmin) await refreshAllowlist();
  }
}

async function refreshAllowlist(): Promise<void> {
  allowLoading.value = true;
  try {
    allowlist.value = await listAllowlist();
  } catch {
    allowlist.value = [];
  } finally {
    allowLoading.value = false;
  }
}

function openDialog(): void {
  form.sourceType = "directory";
  form.name = "";
  form.path = "";
  form.pattern = "*.log";
  form.recursive = false;
  formError.value = null;
  dialogVisible.value = true;
}

async function submitCreate(): Promise<void> {
  const projectId = auth.currentProjectId;
  if (!projectId) return;
  submitting.value = true;
  formError.value = null;
  try {
    if (form.sourceType === "docker_json_file") {
      await createDockerSource(projectId, { name: form.name, container_log_dir: form.path });
    } else if (form.sourceType === "file_tail") {
      await createTailSource(projectId, { name: form.name, path: form.path });
    } else {
      await createDirectorySource(projectId, {
        name: form.name,
        path: form.path,
        pattern: form.pattern,
        recursive: form.recursive,
      });
    }
    dialogVisible.value = false;
    await refresh();
  } catch (err) {
    formError.value = err instanceof ApiError ? err.message : "创建失败";
  } finally {
    submitting.value = false;
  }
}

function typeLabel(type: SourceOut["source_type"]): string {
  switch (type) {
    case "directory":
      return "目录采集";
    case "docker_json_file":
      return "Docker 日志";
    case "file_tail":
      return "单文件 tail";
    default:
      return "上传";
  }
}

function configSummary(source: SourceOut): string {
  if (source.source_type === "directory") {
    return `${source.config.path} · ${source.config.pattern || "*.log"}${source.config.recursive ? " · 递归" : ""}`;
  }
  if (source.source_type === "docker_json_file") {
    return source.config.container_log_dir ?? "—";
  }
  if (source.source_type === "file_tail") {
    return source.config.path ?? "—";
  }
  return "—";
}

async function toggleWatch(source: SourceOut): Promise<void> {
  try {
    if (source.status === "active") {
      await watchStop(source.id);
    } else {
      await watchStart(source.id);
    }
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "操作失败");
  }
}

async function scan(source: SourceOut): Promise<void> {
  try {
    const result = await triggerScan(source.id);
    ElMessage.success(`扫描完成，处理 ${result.files.length} 个文件`);
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "扫描失败");
  }
}

async function remove(source: SourceOut): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确定删除数据源「${source.name}」？仍有日志文件时会被拒绝。`,
      "删除数据源",
      { confirmButtonText: "删除", cancelButtonText: "取消", type: "warning" },
    );
  } catch {
    return;
  }
  try {
    await deleteSource(source.id);
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "删除失败");
  }
}

async function changePattern(source: SourceOut, pattern: string): Promise<void> {
  try {
    await updateSource(source.id, { pattern });
    await refresh();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "更新失败");
  }
}

async function addPath(): Promise<void> {
  const path = newAllowPath.value.trim();
  if (!path) return;
  try {
    await addAllowlist(path);
    newAllowPath.value = "";
    await refreshAllowlist();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "登记失败（需绝对路径且目录存在）");
  }
}

async function removePath(entry: AllowlistEntry): Promise<void> {
  try {
    await removeAllowlist(entry.id);
    await refreshAllowlist();
  } catch (err) {
    ElMessage.error(err instanceof ApiError ? err.message : "移除失败");
  }
}

onMounted(refresh);
</script>

<template>
  <section>
    <div class="toolbar">
      <h2>数据源管理</h2>
      <el-button
        v-if="canManage"
        type="primary"
        @click="openDialog"
      >
        新建数据源
      </el-button>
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
    <template v-else>
      <el-alert
        v-if="sources.length === 0"
        type="info"
        title="暂无数据源（上传文件会自动创建 upload 类型数据源）"
        :closable="false"
        show-icon
      />
      <el-table
        v-else
        :data="sources"
        size="small"
      >
        <el-table-column
          prop="name"
          label="名称"
          min-width="200"
        />
        <el-table-column
          label="类型"
          width="100"
        >
          <template #default="{ row }">
            <el-tag
              :type="row.source_type === 'upload' ? 'info' : 'warning'"
              size="small"
            >
              {{ typeLabel((row as SourceOut).source_type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column
          label="路径 / 匹配"
          min-width="300"
        >
          <template #default="{ row }">
            <span
              class="path"
            >
              {{ configSummary(row as SourceOut) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column
          label="采集"
          width="100"
        >
          <template #default="{ row }">
            <el-tag
              v-if="(row as SourceOut).source_type === 'upload'"
              size="small"
              type="info"
            >
              —
            </el-tag>
            <el-switch
              v-else
              :model-value="(row as SourceOut).status === 'active'"
              :disabled="!canManage"
              @change="toggleWatch(row as SourceOut)"
            />
          </template>
        </el-table-column>
        <el-table-column
          v-if="canManage"
          label="操作"
          width="200"
        >
          <template #default="{ row }">
            <template v-if="(row as SourceOut).source_type !== 'upload'">
              <el-button
                link
                size="small"
                @click="scan(row as SourceOut)"
              >
                扫描
              </el-button>
              <el-button
                v-if="(row as SourceOut).source_type === 'directory'"
                link
                size="small"
                @click="changePattern(row as SourceOut, row.config.pattern === '*.log' ? '*.log*' : '*.log')"
              >
                切换匹配
              </el-button>
            </template>
            <el-button
              link
              size="small"
              type="danger"
              @click="remove(row as SourceOut)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <template v-if="auth.isSystemAdmin">
      <h3>允许扫描目录（allowlist）</h3>
      <p class="meta">
        仅登记过的绝对路径可作为目录数据源；登记变更全部留审计。
      </p>
      <div class="allow-add">
        <el-input
          v-model="newAllowPath"
          placeholder="绝对路径，如 /var/log/app"
          class="allow-input"
        />
        <el-button
          :loading="allowLoading"
          @click="addPath"
        >
          登记
        </el-button>
      </div>
      <el-table
        v-if="allowlist.length"
        :data="allowlist"
        size="small"
      >
        <el-table-column
          prop="path"
          label="路径"
          min-width="320"
        />
        <el-table-column
          label="操作"
          width="90"
        >
          <template #default="{ row }">
            <el-button
              link
              size="small"
              type="danger"
              @click="removePath(row as AllowlistEntry)"
            >
              移除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <el-dialog
      v-model="dialogVisible"
      title="新建数据源"
      width="520"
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
        <el-form-item label="名称">
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="类型">
          <el-select v-model="form.sourceType">
            <el-option
              label="目录采集"
              value="directory"
            />
            <el-option
              label="Docker 容器日志（json-file）"
              value="docker_json_file"
            />
            <el-option
              label="单文件 tail（跟随）"
              value="file_tail"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          :label="form.sourceType === 'docker_json_file'
            ? '容器日志目录（须在 allowlist 内）'
            : form.sourceType === 'file_tail'
              ? '文件绝对路径（须在 allowlist 内）'
              : '目录绝对路径（须在 allowlist 内）'"
        >
          <el-input
            v-model="form.path"
            :placeholder="form.sourceType === 'docker_json_file'
              ? '/host/docker/containers'
              : form.sourceType === 'file_tail'
                ? '/var/log/app/app.log'
                : '/var/log/app'"
          />
        </el-form-item>
        <el-form-item
          v-if="form.sourceType === 'directory'"
          label="文件匹配"
        >
          <el-select v-model="form.pattern">
            <el-option
              label="*.log"
              value="*.log"
            />
            <el-option
              label="*.log*"
              value="*.log*"
            />
            <el-option
              label="*"
              value="*"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          v-if="form.sourceType === 'directory'"
          label="递归子目录"
        >
          <el-switch v-model="form.recursive" />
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

.path {
  font-family: monospace;
  font-size: 12px;
}

.allow-add {
  display: flex;
  gap: 8px;
  margin: 8px 0;
}

.allow-input {
  max-width: 480px;
}

.form-error {
  margin-bottom: 12px;
}
</style>