<template>
  <div class="page">
    <div class="page-head">
      <h2>工具 / 节点</h2>
      <span class="muted">同一份工具：SimpleAgent 直接调用 · WorkflowAgent 可作节点</span>
    </div>

    <el-card shadow="never">
      <template #header>已注册工具</template>
      <el-table :data="tools" size="small" empty-text="暂无工具">
        <el-table-column prop="name" label="名称" width="190">
          <template #default="{ row }">
            <span class="mono">{{ row.name }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="描述" min-width="260" show-overflow-tooltip />
        <el-table-column label="来源" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="sourceType(row.source)">{{ sourceLabel(row.source) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="90">
          <template #default="{ row }">
            <el-button v-if="row.source === 'custom'" size="small" type="danger" link @click="removeTool(row.name)">
              删除
            </el-button>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-card shadow="never" style="margin-top: 16px">
      <template #header>新增自定义 HTTP 工具</template>
      <el-form label-width="86px" :model="form">
        <el-row :gutter="16">
          <el-col :md="12" :xs="24">
            <el-form-item label="工具名">
              <el-input v-model="form.name" placeholder="字母/数字/下划线，如 weather_query" />
            </el-form-item>
          </el-col>
          <el-col :md="12" :xs="24">
            <el-form-item label="描述">
              <el-input v-model="form.description" placeholder="告诉模型什么时候调用这个工具" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="16">
          <el-col :md="8" :xs="24">
            <el-form-item label="方法">
              <el-select v-model="form.method" style="width: 100%">
                <el-option label="GET" value="GET" />
                <el-option label="POST" value="POST" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :md="8" :xs="24">
            <el-form-item label="参数名">
              <el-input v-model="form.param" placeholder="query" />
            </el-form-item>
          </el-col>
          <el-col :md="8" :xs="24">
            <el-form-item label="URL">
              <el-input v-model="form.url" placeholder="https://api.example.com/search" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item>
          <el-button type="primary" :loading="saving" @click="addTool">注册工具</el-button>
          <span class="muted" style="margin-left: 10px">
            模型传的 query 会作为 GET 的 ?param= 或 POST 的 JSON 字段发出，响应文本作为工具结果
          </span>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post } from '../api'

const tools = ref([])
const saving = ref(false)
const form = reactive({ name: '', description: '', method: 'GET', url: '', param: 'query' })

function sourceLabel(source) {
  return { knowledge: '知识库', mcp: 'MCP', custom: '自定义', builtin: '内置' }[source] || source
}

function sourceType(source) {
  return { knowledge: 'success', mcp: 'warning', custom: 'primary', builtin: 'info' }[source] || 'info'
}

async function load() {
  try {
    const res = await get('/api/tools')
    tools.value = res.tools
  } catch (err) {
    ElMessage.error('加载失败：' + err.message)
  }
}

async function addTool() {
  if (!form.name.trim() || !form.url.trim()) {
    ElMessage.warning('工具名和 URL 必填')
    return
  }
  saving.value = true
  try {
    await post('/api/tools', { ...form })
    ElMessage.success('已注册')
    form.name = ''
    form.description = ''
    form.url = ''
    await load()
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    saving.value = false
  }
}

async function removeTool(name) {
  await ElMessageBox.confirm(`删除自定义工具 ${name}？`, '确认', { type: 'warning' })
  try {
    await del('/api/tools/' + encodeURIComponent(name))
    ElMessage.success('已删除')
    await load()
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

onMounted(load)
</script>

<style scoped>
.mono {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 13px;
}
</style>
