<script setup lang="ts">
import { ElAlert, ElButton, ElSkeleton, ElTag } from "element-plus";
import { onMounted, ref } from "vue";
import { getHealth } from "@/api/health";
import type { HealthComponent, HealthResponse } from "@/types/api";

const COMPONENT_LABELS: Record<string, string> = {
  postgres: "PostgreSQL（元数据）",
  redis: "Redis（队列）",
  clickhouse: "ClickHouse（事件）",
  opensearch: "OpenSearch（检索）",
};

const health = ref<HealthResponse | null>(null);
const loading = ref(true);
const errorMessage = ref<string | null>(null);

async function refresh(): Promise<void> {
  loading.value = true;
  errorMessage.value = null;
  try {
    health.value = await getHealth();
  } catch (err) {
    errorMessage.value = err instanceof Error ? err.message : String(err);
    health.value = null;
  } finally {
    loading.value = false;
  }
}

function labelOf(name: string): string {
  return COMPONENT_LABELS[name] ?? name;
}

function tagTypeOf(component: HealthComponent): "success" | "danger" {
  return component.status === "ok" ? "success" : "danger";
}

onMounted(refresh);
</script>

<template>
  <section class="home">
    <h2>系统状态</h2>

    <div
      v-if="loading"
      class="home-loading"
    >
      <el-skeleton
        :rows="4"
        animated
      />
    </div>

    <el-alert
      v-else-if="errorMessage"
      type="error"
      :title="errorMessage"
      :closable="false"
      show-icon
    >
      <el-button
        size="small"
        @click="refresh"
      >
        重试
      </el-button>
    </el-alert>

    <template v-else-if="health">
      <el-alert
        v-if="health.status === 'degraded'"
        type="warning"
        title="部分依赖服务不可用"
        description="事件查询与导入功能可能受限，请联系管理员检查服务状态。"
        :closable="false"
        show-icon
      />
      <el-alert
        v-else
        type="success"
        title="所有依赖服务正常"
        :closable="false"
        show-icon
      />

      <ul class="component-list">
        <li
          v-for="(component, name) in health.components"
          :key="name"
          class="component-item"
        >
          <span>{{ labelOf(name) }}</span>
          <el-tag
            :type="tagTypeOf(component)"
            size="small"
          >
            {{ component.status === "ok" ? "正常" : "不可用" }}
          </el-tag>
        </li>
      </ul>

      <p class="meta">
        版本 {{ health.version }} · 环境 {{ health.app_env }}
      </p>
    </template>
  </section>
</template>

<style scoped>
.home {
  max-width: 720px;
}

.component-list {
  list-style: none;
  padding: 0;
  margin: 16px 0;
}

.component-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
</style>
