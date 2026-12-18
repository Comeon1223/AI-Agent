<template>
  <div class="page">
    <div class="page-head">
      <h2>MCP 服务</h2>
      <span class="muted">可同时接入多个 MCP 服务：各自独立连接 / 断开，工具自动注册进工具注册表</span>
      <el-button type="primary" style="margin-left: auto" @click="openAdd">＋ 添加服务</el-button>
    </div>

    <el-empty v-if="servers.length === 0" description="还没有 MCP 服务，点右上角「添加服务」接入" />

    <el-card v-for="s in servers" :key="s.id" shadow="never" class="server-card">
      <template #header>
        <div class="card-head">
          <div class="server-title">
            <span class="server-name">{{ s.name }}</span>
            <el-tag size="small" type="info">{{ transportLabel(s.transport) }}</el-tag>
            <el-tag :type="s.connected ? 'success' : 'info'" size="small">
              {{ s.connected ? '已连接' : '未连接' }}
            </el-tag>
          </div>
          <div class="server-actions">
            <el-button
              v-if="!s.connected"
              size="small"
              type="primary"
              :loading="busyId === s.id"
              @click="connect(s)"
            >
              连接
            </el-button>
            <el-button v-else size="small" :loading="busyId === s.id" @click="disconnect(s)">断开</el-button>
            <el-button size="small" @click="openEdit(s)">编辑</el-button>
            <el-button size="small" type="danger" plain @click="remove(s)">删除</el-button>
          </div>
        </div>
      </template>

      <div class="meta-row">
        <span class="label">{{ s.transport === 'stdio' ? '启动命令' : '服务地址' }}</span>
        <code class="meta-value">{{ s.transport === 'stdio' ? s.command : s.url }}</code>
      </div>

      <div class="status-line">
        <span class="label">工具</span>
        <template v-if="s.tools.length">
          <el-tag v-for="t in s.tools" :key="t" size="small">{{ t }}</el-tag>
        </template>
        <span v-else class="muted">暂无（未连接或服务没有提供工具）</span>
      </div>

      <el-alert v-if="s.error" type="error" :closable="false" show-icon :title="s.error" />
    </el-card>

    <el-dialog
      v-model="dialog"
      :title="editingId ? '编辑 MCP 服务' : '添加 MCP 服务'"
      width="540px"
      append-to-body
    >
      <el-form label-width="92px" :model="form">
        <el-form-item label="名称">
          <el-input v-model="form.name" placeholder="可留空，默认按服务地址命名" />
        </el-form-item>
        <el-form-item label="传输方式">
          <el-radio-group v-model="form.transport">
            <el-radio-button value="streamable_http">Streamable HTTP</el-radio-button>
            <el-radio-button value="sse">SSE</el-radio-button>
            <el-radio-button value="stdio">stdio</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.transport === 'stdio'" label="启动命令">
          <el-input v-model="form.command" placeholder="例如 python -m my_mcp_server" />
        </el-form-item>
        <el-form-item v-else label="服务地址">
          <el-input v-model="form.url" placeholder="http://127.0.0.1:9000/mcp" />
        </el-form-item>
        <div class="muted dialog-note">
          保存后会立即尝试连接；多个服务可同时在线，若不同服务出现同名工具，后来者会自动加上服务前缀（如
          <code>mcp_xxxx__工具名</code>）以免覆盖。
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">
          {{ editingId ? '保存并重连' : '保存并连接' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, patch, post } from '../api'

const servers = ref([])
const busyId = ref('')
const dialog = ref(false)
const saving = ref(false)
const editingId = ref('')
const form = reactive({ name: '', transport: 'streamable_http', command: '', url: '' })

function transportLabel(value) {
  return { streamable_http: 'Streamable HTTP', sse: 'SSE', stdio: 'stdio' }[value] || value
}

async function load() {
  try {
    servers.value = (await get('/api/mcp/servers')).items || []
  } catch (err) {
    ElMessage.error('加载 MCP 服务失败：' + err.message)
  }
}

function openAdd() {
  editingId.value = ''
  Object.assign(form, { name: '', transport: 'streamable_http', command: '', url: '' })
  dialog.value = true
}

function openEdit(server) {
  editingId.value = server.id
  Object.assign(form, {
    name: server.name || '',
    transport: server.transport || 'streamable_http',
    command: server.command || '',
    url: server.url || '',
  })
  dialog.value = true
}

async function save() {
  if (form.transport === 'stdio' && !form.command.trim()) {
    ElMessage.warning('请填写启动命令')
    return
  }
  if (form.transport !== 'stdio' && !form.url.trim()) {
    ElMessage.warning('请填写服务地址')
    return
  }
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      transport: form.transport,
      command: form.command.trim(),
      url: form.url.trim(),
    }
    const res = editingId.value
      ? await patch('/api/mcp/servers/' + editingId.value, payload)
      : await post('/api/mcp/servers', payload)
    dialog.value = false
    await load()
    const server = res.server || {}
    if (server.error) {
      ElMessage.warning('已保存，但连接失败：' + server.error)
    } else {
      ElMessage.success(`已连接「${server.name || 'MCP 服务'}」，发现 ${(server.tools || []).length} 个工具`)
    }
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    saving.value = false
  }
}

async function connect(server) {
  busyId.value = server.id
  try {
    const res = await post('/api/mcp/servers/' + server.id + '/connect')
    await load()
    const result = res.server || {}
    if (result.error) {
      ElMessage.error(result.error)
    } else {
      ElMessage.success(`已连接，发现 ${(result.tools || []).length} 个工具`)
    }
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    busyId.value = ''
  }
}

async function disconnect(server) {
  busyId.value = server.id
  try {
    await post('/api/mcp/servers/' + server.id + '/disconnect')
    await load()
    ElMessage.success('已断开')
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    busyId.value = ''
  }
}

async function remove(server) {
  try {
    await ElMessageBox.confirm(`删除 MCP 服务「${server.name}」？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await del('/api/mcp/servers/' + server.id)
    await load()
    ElMessage.success('已删除')
  } catch (err) {
    ElMessage.error(err.message)
  }
}

onMounted(load)
</script>

<style scoped>
.server-card {
  margin-bottom: 14px;
}

.server-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.server-name {
  font-weight: 600;
  color: #1f2328;
}

.server-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.meta-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  min-width: 0;
}

.meta-value {
  font-size: 12px;
  color: #3d4450;
  background: #f4f6f8;
  padding: 2px 6px;
  border-radius: 4px;
  overflow-wrap: anywhere;
}

.status-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 4px;
}

.label {
  font-size: 13px;
  color: #57606a;
  white-space: nowrap;
}

.dialog-note {
  margin: 4px 0 0 92px;
  line-height: 1.6;
}
</style>
