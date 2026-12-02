<script setup lang="ts">
// 全局布局。完整导航/项目切换自 Phase 2 实现。
</script>

<template>
  <el-container class="app-shell">
    <el-header class="app-header">
      <div class="app-brand">
        <span class="app-title">LogMind</span>
        <span class="app-subtitle">智能日志分析平台</span>
      </div>
    </el-header>
    <el-main>
      <router-view />
    </el-main>
  </el-container>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
}

.app-header {
  display: flex;
  align-items: center;
  border-bottom: 1px solid var(--el-border-color-light);
}

.app-brand {
  display: flex;
  align-items: baseline;
  gap: 12px;
}

.app-title {
  font-size: 20px;
  font-weight: 600;
  color: var(--el-color-primary);
}

.app-subtitle {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
</style>
