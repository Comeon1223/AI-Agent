<template>
  <el-container class="app-shell">
    <el-aside width="190px" class="app-aside">
      <div class="brand">
        <span class="dot"></span>
        <span>PersonalAgent</span>
      </div>
      <el-menu :default-active="active" class="app-menu" @select="onSelect">
        <el-menu-item index="chat">
          <el-icon><ChatDotRound /></el-icon>
          <span>对话</span>
        </el-menu-item>
        <el-menu-item index="workflow">
          <el-icon><Share /></el-icon>
          <span>工作流</span>
        </el-menu-item>
        <el-menu-item index="knowledge">
          <el-icon><Collection /></el-icon>
          <span>知识库</span>
        </el-menu-item>
        <el-menu-item index="tools">
          <el-icon><Tools /></el-icon>
          <span>工具 / 节点</span>
        </el-menu-item>
        <el-menu-item index="mcp">
          <el-icon><Connection /></el-icon>
          <span>MCP 服务</span>
        </el-menu-item>
        <el-menu-item index="memory">
          <el-icon><Memo /></el-icon>
          <span>记忆</span>
        </el-menu-item>
        <el-menu-item index="config">
          <el-icon><Setting /></el-icon>
          <span>配置</span>
        </el-menu-item>
      </el-menu>
      <div class="aside-foot">
        <a href="/docs" target="_blank">API 文档</a>
      </div>
    </el-aside>

    <el-main class="app-main">
      <keep-alive>
        <component :is="views[active]" />
      </keep-alive>
    </el-main>
  </el-container>
</template>

<script setup>
import { defineAsyncComponent, ref } from 'vue'
import ChatView from './views/ChatView.vue'

// 首屏只加载对话页；其余页面按需异步加载，减小首屏 JS
const WorkflowView = defineAsyncComponent(() => import('./views/WorkflowView.vue'))
const KnowledgeView = defineAsyncComponent(() => import('./views/KnowledgeView.vue'))
const ToolsView = defineAsyncComponent(() => import('./views/ToolsView.vue'))
const McpView = defineAsyncComponent(() => import('./views/McpView.vue'))
const MemoryView = defineAsyncComponent(() => import('./views/MemoryView.vue'))
const ConfigView = defineAsyncComponent(() => import('./views/ConfigView.vue'))

const active = ref('chat')
const views = {
  chat: ChatView,
  workflow: WorkflowView,
  knowledge: KnowledgeView,
  tools: ToolsView,
  mcp: McpView,
  memory: MemoryView,
  config: ConfigView,
}

function onSelect(index) {
  active.value = index
}
</script>

<style scoped>
.app-shell {
  height: 100%;
}

.app-aside {
  display: flex;
  flex-direction: column;
  background: #ffffff;
  border-right: 1px solid #e4e7ed;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 18px 16px 12px;
  font-weight: 600;
  font-size: 15px;
  letter-spacing: 0.2px;
}

.dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: #409eff;
}

.app-menu {
  flex: 1;
  border-right: none;
}

.aside-foot {
  padding: 12px 16px;
  font-size: 12px;
}

.aside-foot a {
  color: #8a919c;
  text-decoration: none;
}

.aside-foot a:hover {
  color: #409eff;
}

.app-main {
  padding: 20px 24px;
  overflow-y: auto;
}

/* 窄屏：侧栏收窄为图标栏，主区减少留白 */
@media (max-width: 900px) {
  .app-aside {
    width: 64px !important;
  }

  .brand {
    justify-content: center;
    padding: 14px 0 10px;
  }

  .brand span:last-child {
    display: none;
  }

  .app-menu {
    overflow: hidden;
  }

  .app-menu .el-menu-item {
    justify-content: center;
    padding: 0 !important;
  }

  .app-menu .el-menu-item span {
    display: none;
  }

  .aside-foot {
    display: none;
  }

  .app-main {
    padding: 10px;
  }
}
</style>
