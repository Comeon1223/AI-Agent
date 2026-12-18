<template>
  <div class="chat-shell">
    <aside class="session-panel">
      <div class="session-head">
        <span class="session-heading">会话</span>
        <div class="session-head-actions">
          <el-button size="small" plain title="新建文件夹" @click="openCreateFolder">＋ 文件夹</el-button>
          <el-button size="small" type="primary" plain @click="newSession()">＋ 新会话</el-button>
        </div>
      </div>
      <div class="session-list">
        <div v-if="sessions.length === 0 && folders.length === 0" class="session-empty">暂无历史会话</div>

        <div v-for="g in sessionGroups" :key="g.key" class="folder-block">
          <div v-if="g.name" class="folder-head" @click="toggleCollapse(g.key)">
            <span class="folder-caret">{{ collapsed[g.key] ? '▸' : '▾' }}</span>
            <span class="folder-name" :title="g.name">{{ g.name }}</span>
            <span class="folder-count">{{ g.sessions.length }}</span>
            <span v-if="g.folder" class="folder-actions" @click.stop>
              <button class="icon-btn" title="在此文件夹新建会话" @click.stop="newSession(g.folderId)">＋</button>
              <button class="icon-btn" title="编辑文件夹" @click.stop="openEditFolder(g.folder)">✎</button>
              <button class="icon-btn danger" title="删除文件夹" @click.stop="removeFolder(g.folder)">×</button>
            </span>
          </div>
          <div
            v-if="g.folder && g.folder.local_path"
            class="folder-local"
            :title="`关联本地文件夹：${g.folder.local_path}`"
          >
            <span class="folder-local-tag">本地</span>
            <span class="folder-local-path">{{ g.folder.local_path }}</span>
            <button class="folder-open" title="在文件管理器中打开本地文件夹" @click.stop="openFolderLocal(g.folder)">打开</button>
          </div>

          <div v-show="!g.name || !collapsed[g.key]" class="folder-body" :class="{ plain: !g.name }">
            <div v-if="g.name && g.sessions.length === 0" class="folder-empty">暂无会话</div>
            <div
              v-for="s in g.sessions"
              :key="s.id"
              class="session-item"
              :class="{ active: s.id === sessionId }"
              :title="`${s.title}\n创建：${fmtFull(s.created_at)}\n更新：${fmtFull(s.updated_at)}`"
              @click="openSession(s.id)"
            >
              <div class="session-info">
                <div class="session-item-title">{{ s.title }}</div>
                <div class="session-item-meta">
                  <span class="session-time">{{ fmtTime(s.updated_at) }}</span>
                  <span>{{ s.message_count }} 条</span>
                </div>
              </div>
              <div class="session-ops" @click.stop>
                <el-dropdown trigger="click" @command="(fid) => moveSession(s, fid)">
                  <button class="icon-btn" title="移动到文件夹">⇄</button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item
                        v-for="f in folders"
                        :key="f.id"
                        :command="f.id"
                        :disabled="f.id === s.folder_id"
                      >{{ f.name }}</el-dropdown-item>
                      <el-dropdown-item v-if="s.folder_id" command="" divided>移出文件夹</el-dropdown-item>
                      <el-dropdown-item v-if="!folders.length && !s.folder_id" disabled>暂无文件夹</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
                <button class="session-del" title="删除会话" @click.stop="removeSession(s)">×</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </aside>

    <div class="chat-page">
    <header class="topbar">
      <div class="topbar-left">
        <el-radio-group v-model="agent">
          <el-radio-button value="simple">简单智能体</el-radio-button>
          <el-radio-button value="complex">复杂智能体</el-radio-button>
        </el-radio-group>
        <el-select
          v-if="agent === 'complex'"
          v-model="workflowId"
          size="small"
          placeholder="选择工作流"
          style="width: 190px"
        >
          <el-option v-for="w in workflows" :key="w.id" :label="workflowLabel(w)" :value="w.id" />
        </el-select>
        <span class="hint" :title="agentHint">{{ agentHint }}</span>
      </div>
      <div class="topbar-right">
        <span
          v-if="currentSession"
          class="session-stamp"
          :title="`创建：${fmtFull(currentSession.created_at)} · 最近更新：${fmtFull(currentSession.updated_at)}`"
        >
          {{ fmtTime(currentSession.updated_at) }}
        </span>
        <span class="switch-wrap" title="开启后对话会注入用户画像与相关长期记忆，并在回答后自动抽取值得长期记住的信息；关闭则既不使用也不学习">
          <el-switch v-model="useMemory" size="small" />
          <span class="switch-label">长期记忆</span>
        </span>
        <span class="switch-wrap" title="开启后在回答下方显示节点 / 路由判断 / 工具调用等执行步骤">
          <el-switch v-model="showProcess" size="small" />
          <span class="switch-label">调用流程</span>
        </span>
      </div>
    </header>

    <section ref="scrollEl" class="messages">
      <el-empty v-if="messages.length === 0" description="选好智能体，开始提问吧" />
      <div v-for="(m, i) in messages" :key="i" :class="['msg', m.role]">
        <div class="avatar">{{ m.role === 'user' ? '我' : 'AI' }}</div>
        <div class="bubble">
          <template v-if="m.role === 'user'">{{ m.content }}</template>
          <template v-else>
            <div v-if="m.status" class="status">{{ m.status }}</div>
            <div class="md" v-html="render(m.content)"></div>
            <div v-if="m.error" class="error">{{ m.error }}</div>
            <div v-if="m.sources && m.sources.length" class="sources">
              <span class="src-label">来源</span>
              <el-tag v-for="s in m.sources" :key="s" size="small" type="info">{{ s }}</el-tag>
            </div>
            <div v-if="showProcess && m.steps && m.steps.length" class="process">
              <div class="process-head" @click="m.processOpen = !m.processOpen">
                <span class="process-title">执行流程 · {{ m.steps.length }} 步</span>
                <span class="process-toggle">{{ m.processOpen === false ? '展开' : '收起' }}</span>
              </div>
              <div v-show="m.processOpen !== false" class="steps">
                <div v-for="(s, si) in m.steps" :key="si" class="step" :class="s.kind">
                  <!-- 智能体 -->
                  <div v-if="s.kind === 'agent'" class="step-line">
                    <span class="step-tag">智能体</span>
                    <span>{{ agentLabel(s.name) }}</span>
                  </div>

                  <!-- 节点 -->
                  <template v-else-if="s.kind === 'node'">
                    <div class="step-line">
                      <span class="step-tag">节点</span>
                      <span class="step-strong">{{ s.name }}</span>
                      <span class="step-sub">第 {{ s.visit }} 次</span>
                      <el-tag v-if="!s.done" size="small" type="warning">执行中</el-tag>
                      <el-tag v-else size="small" type="success">完成 · {{ s.chars }} 字</el-tag>
                      <span v-if="nodeMeta(s)" class="step-sub">{{ nodeMeta(s) }}</span>
                    </div>
                    <div v-if="s.done && (s.output || s.preview)" class="step-output">{{ s.output || s.preview }}</div>
                  </template>

                  <!-- 主管调度 -->
                  <template v-else-if="s.kind === 'supervisor'">
                    <div class="step-line">
                      <span class="step-tag sup">主管</span>
                      <template v-if="s.action === 'call'">
                        <span>第 {{ s.round }} 步 → 分派给 <span class="step-strong">{{ s.worker_name }}</span></span>
                      </template>
                      <template v-else>
                        <span>第 {{ s.round }} 步 → 结束调度</span>
                      </template>
                    </div>
                    <div v-if="s.task" class="step-preview">子任务：{{ s.task }}</div>
                    <div v-if="s.reason" class="step-preview">原因：{{ s.reason }}</div>
                  </template>

                  <!-- 路由 -->
                  <template v-else-if="s.kind === 'route'">
                    <div class="step-line">
                      <span class="step-tag route">路由</span>
                      <span>{{ s.reason }}</span>
                    </div>
                    <div v-if="s.to_name" class="step-target">→ {{ s.to_name }}</div>
                  </template>

                  <!-- 回环重跑最终节点：重置流式内容 -->
                  <div v-else-if="s.kind === 'reset'" class="step-line">
                    <span class="step-tag route">重置</span>
                    <span>{{ s.text }}</span>
                  </div>

                  <!-- 汇总 -->
                  <div v-else-if="s.kind === 'finalize'" class="step-line">
                    <span class="step-tag">汇总</span>
                    <span>输出最终回答 · {{ s.chars }} 字</span>
                  </div>

                  <!-- 工具调用 / 返回 / 失败 -->
                  <template v-else-if="s.kind === 'tool_call'">
                    <div class="step-line">
                      <span class="step-tag tool">工具</span>
                      <span>调用 <span class="step-strong">{{ s.text }}</span></span>
                      <span v-if="s.nodeName" class="step-sub">（{{ s.nodeName }} 节点）</span>
                    </div>
                    <div v-if="s.args" class="step-preview">参数：{{ s.args }}</div>
                  </template>
                  <template v-else-if="s.kind === 'tool_result'">
                    <div class="step-line">
                      <span class="step-tag tool">工具</span>
                      <span>{{ s.text ? s.text + ' 已返回' : '已返回' }}</span>
                    </div>
                    <div v-if="s.preview" class="step-preview">{{ s.preview }}</div>
                  </template>
                  <template v-else-if="s.kind === 'tool_error'">
                    <div class="step-line">
                      <span class="step-tag tool">工具</span>
                      <span class="step-strong">{{ s.text }} 调用失败</span>
                    </div>
                    <div v-if="s.preview" class="step-preview">{{ s.preview }}</div>
                  </template>
                </div>
              </div>
            </div>
          </template>
          <div class="bubble-actions">
            <span v-if="m.createdAt" class="msg-time">{{ fmtTime(m.createdAt) }}</span>
            <span v-if="m.usage && m.usage.total_tokens" class="usage-info" :title="usageTitle(m.usage)">
              {{ usageText(m.usage) }}
            </span>
            <button class="copy-btn" title="复制原始内容（Markdown）" @click="copyMessage(m)">
              {{ m.copied ? '已复制' : '复制' }}
            </button>
          </div>
        </div>
      </div>
    </section>

    <footer class="composer">
      <el-input
        v-model="question"
        type="textarea"
        :rows="2"
        resize="none"
        placeholder="输入问题，Ctrl + Enter 发送"
        @keydown.ctrl.enter.prevent="send"
      />
      <el-button v-if="sending" type="danger" plain @click="stopStream">停止生成</el-button>
      <el-button type="primary" :loading="sending" :disabled="sending" @click="send">发送</el-button>
    </footer>

    <!-- 新建 / 编辑会话文件夹 -->
    <el-dialog v-model="folderDialog" :title="folderForm.id ? '编辑文件夹' : '新建文件夹'" width="540px" append-to-body>
      <el-form label-width="104px">
        <el-form-item label="文件夹名称">
          <el-input v-model="folderForm.name" maxlength="30" placeholder="如：工作 / 学习" />
        </el-form-item>
        <el-form-item label="关联本地文件夹">
          <div class="folder-path-row">
            <el-input v-model="folderForm.local_path" readonly placeholder="可选：从下拉选择本地文件夹" />
            <el-popover v-model:visible="dirOpen" placement="bottom-start" :width="380" trigger="click">
              <template #reference>
                <el-button>选择文件夹 ▾</el-button>
              </template>
              <div class="dir-drop">
                <div class="dir-bar">
                  <el-button size="small" :disabled="!dirDrop.parent" @click="browseDir(dirDrop.parent)">↑ 上一级</el-button>
                  <span class="dir-current" :title="dirDrop.path">{{ dirDrop.path }}</span>
                </div>
                <div v-if="dirDrop.roots && dirDrop.roots.length > 1" class="dir-drives">
                  <el-button v-for="r in dirDrop.roots" :key="r" size="small" plain :title="r" @click="browseDir(r)">{{ r }}</el-button>
                </div>
                <div class="dir-list">
                  <div v-if="dirLoading" class="dir-empty">加载中…</div>
                  <div v-else-if="!dirDrop.dirs || !dirDrop.dirs.length" class="dir-empty">该目录下没有子文件夹</div>
                  <div v-for="d in dirDrop.dirs" :key="d.path" class="dir-item" :title="d.path" @click="browseDir(d.path)">
                    <span class="dir-name">{{ d.name }}</span>
                    <span class="dir-enter">进入 ›</span>
                  </div>
                </div>
                <div class="dir-drop-foot">
                  <el-button size="small" text @click="clearLocalPath">不关联</el-button>
                  <el-button size="small" type="primary" :disabled="!dirDrop.path" @click="chooseDir(dirDrop.path)">选择当前文件夹</el-button>
                </div>
              </div>
            </el-popover>
            <el-button v-if="folderForm.local_path" title="取消关联" @click="clearLocalPath">清除</el-button>
          </div>
        </el-form-item>
      </el-form>
      <div class="folder-dialog-note">
        关联本地文件夹用于会话归类与一键打开本地目录（仅可浏览受控根目录，可在 .env 配置 PA_FS_ROOTS）；
        不会改变智能体文件工具的沙箱目录（仍为 workspace/，可用 PA_FILE_ROOT 修改）。留空表示不关联。
      </div>
      <template #footer>
        <el-button @click="folderDialog = false">取消</el-button>
        <el-button type="primary" :loading="folderSaving" @click="saveFolder">保存</el-button>
      </template>
    </el-dialog>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onActivated, onMounted, ref, watch } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, patch, post } from '../api'

const agent = ref('simple')
const sessionId = ref(localStorage.getItem('pa_session_id') || newId())
const sessions = ref([])
const folders = ref([])
const collapsed = ref(JSON.parse(localStorage.getItem('pa_folder_collapsed') || '{}'))
let pendingFolderId = ''
let abortController = null
const folderDialog = ref(false)
const folderForm = ref({ id: '', name: '', local_path: '' })
const folderSaving = ref(false)
const dirOpen = ref(false)
const dirLoading = ref(false)
const dirDrop = ref({ path: '', parent: '', dirs: [], roots: [] })
const messages = ref([])
const question = ref('')
const sending = ref(false)
const scrollEl = ref(null)
const workflows = ref([])
const workflowId = ref(localStorage.getItem('pa_workflow_id') || '')
const showProcess = ref(localStorage.getItem('pa_show_process') === '1')
const useMemory = ref(localStorage.getItem('pa_use_memory') !== '0')

watch(showProcess, (value) => {
  localStorage.setItem('pa_show_process', value ? '1' : '0')
})

watch(useMemory, (value) => {
  localStorage.setItem('pa_use_memory', value ? '1' : '0')
})

function agentLabel(name) {
  return (
    { simple_agent: '简单智能体（LangChain 线性链）', workflow_agent: '多智能体工作流', supervisor_agent: '主管智能体' }[
      name
    ] || name
  )
}

function snippet(text, max = 120) {
  return String(text || '').replace(/\s+/g, ' ').trim().slice(0, max)
}

function fmtMs(ms) {
  if (ms === null || ms === undefined || ms === '') return ''
  const value = Number(ms)
  return value < 1000 ? `${value}ms` : `${(value / 1000).toFixed(1)}s`
}

function nodeMeta(step) {
  return [step.model, fmtMs(step.elapsedMs)].filter(Boolean).join(' · ')
}

function applyProcess(msg, ev) {
  switch (ev.kind) {
    case 'agent':
      msg.steps.push({ kind: 'agent', name: ev.name || '' })
      break
    case 'node_start':
      msg.steps.push({
        kind: 'node',
        node: ev.node,
        name: ev.name || ev.node,
        visit: ev.visit || 1,
        model: ev.model || '',
        elapsedMs: null,
        done: false,
        chars: 0,
        preview: '',
        output: '',
      })
      break
    case 'node_end': {
      const step = [...msg.steps]
        .reverse()
        .find((s) => s.kind === 'node' && s.node === ev.node && s.visit === ev.visit)
      if (step) {
        step.done = true
        step.chars = ev.chars || 0
        step.elapsedMs = ev.elapsed_ms
        step.model = ev.model || step.model
        step.preview = ev.preview || ''
        step.output = ev.output || ev.preview || '' // 完整产出；旧事件只有 preview 时兜底
      }
      break
    }
    case 'supervisor':
      msg.steps.push({
        kind: 'supervisor',
        action: ev.action || 'finish',
        round: ev.round || 1,
        worker: ev.worker || '',
        worker_name: ev.worker_name || ev.worker || '',
        task: ev.task || '',
        reason: ev.reason || '',
      })
      break
    case 'route':
      msg.steps.push({ kind: 'route', reason: ev.reason || '路由', to_name: ev.to_name || '' })
      break
    case 'answer_reset':
      // 回环重跑最终输出节点：清掉上一轮已经流出来的稿子
      msg.content = ''
      msg.error = ''
      msg.status = '重新生成最终回答…'
      msg.steps.push({
        kind: 'reset',
        text: `第 ${ev.round || 2} 轮重新生成「${ev.name || '最终节点'}」的最终回答`,
      })
      break
    case 'tool_call':
      msg.steps.push({
        kind: 'tool_call',
        text: ev.tool || '工具',
        nodeName: ev.name || '',
        args: snippet(ev.args, 160),
      })
      break
    case 'tool_args': {
      // 简单智能体：工具参数是流式分片，拼到最近一条工具调用步骤上
      const step = [...msg.steps].reverse().find((s) => s.kind === 'tool_call' && !s.nodeName)
      if (step) step.args = (step.args + (ev.args || '')).slice(0, 300)
      break
    }
    case 'tool_result':
      msg.steps.push({
        kind: 'tool_result',
        text: ev.tool || '',
        preview: snippet(ev.preview, 160),
        output: ev.output || ev.preview || '',
      })
      break
    case 'tool_error':
      msg.steps.push({
        kind: 'tool_error',
        text: ev.tool || '工具',
        preview: snippet(ev.error, 160),
      })
      break
    case 'finalize':
      msg.steps.push({ kind: 'finalize', chars: ev.chars || 0 })
      break
  }
}

const selectedWorkflow = computed(() => workflows.value.find((w) => w.id === workflowId.value) || null)
const currentSession = computed(() => sessions.value.find((s) => s.id === sessionId.value) || null)
const sessionGroups = computed(() => {
  const groups = []
  const validIds = new Set(folders.value.map((f) => f.id))
  const assigned = (s) => (s.folder_id && validIds.has(s.folder_id) ? s.folder_id : '')
  if (folders.value.length) {
    for (const f of folders.value) {
      groups.push({
        key: f.id,
        name: f.name,
        folderId: f.id,
        folder: f,
        sessions: sessions.value.filter((s) => assigned(s) === f.id),
      })
    }
    groups.push({
      key: '__ungrouped__',
      name: '未分组',
      folderId: '',
      folder: null,
      sessions: sessions.value.filter((s) => !assigned(s)),
    })
  } else {
    groups.push({ key: '__all__', name: '', folderId: '', folder: null, sessions: sessions.value })
  }
  return groups
})

const agentHint = computed(() => {
  if (agent.value === 'simple') return 'LangChain 线性链 · 工具 + 知识库'
  const wf = selectedWorkflow.value
  if (!wf) return '多智能体工作流（去「工作流」页搭建）'
  if (wf.orchestration === 'supervisor') return `主管编排 · ${wf.node_count} 个下属节点`
  return `${wf.node_count} 节点 / ${wf.edge_count} 连线`
})

function workflowLabel(w) {
  return w.orchestration === 'supervisor' ? `${w.name}（主管编排）` : w.name
}

async function loadWorkflows() {
  try {
    const res = await get('/api/workflows')
    workflows.value = res.items || []
    if (!workflows.value.some((w) => w.id === workflowId.value)) {
      const fallback = workflows.value.find((w) => w.id === res.active_id) || workflows.value[0]
      workflowId.value = fallback ? fallback.id : ''
    }
  } catch {
    // 下拉列表只是辅助，失败不阻塞对话
  }
}

watch(workflowId, (value) => {
  localStorage.setItem('pa_workflow_id', value || '')
})

watch(agent, (value) => {
  if (value === 'complex') loadWorkflows()
})

let sessionsInited = false

onMounted(async () => {
  loadWorkflows()
  await initSessions()
  sessionsInited = true
})
onActivated(() => {
  loadWorkflows()
  if (sessionsInited) loadSessions()
})

function newId() {
  const uuid = crypto.randomUUID ? crypto.randomUUID() : String(Math.random())
  return uuid.replace(/-/g, '')
}

function fmtNum(value) {
  return Number(value || 0).toLocaleString('en-US')
}

function usageText(usage) {
  if (!usage || !usage.total_tokens) return ''
  const parts = [`输入 ${fmtNum(usage.input_tokens)}`, `输出 ${fmtNum(usage.output_tokens)}`]
  if (usage.cache_hit_tokens) parts.push(`缓存命中 ${fmtNum(usage.cache_hit_tokens)}`)
  return `本次 ${fmtNum(usage.total_tokens)} tokens（${parts.join(' · ')}）`
}

function usageTitle(usage) {
  if (!usage) return ''
  const bits = []
  if (usage.calls) bits.push(`模型调用 ${usage.calls} 次`)
  if (usage.cache_miss_tokens !== undefined) bits.push(`缓存未命中 ${fmtNum(usage.cache_miss_tokens)}`)
  if (usage.cache_hit_tokens) bits.push(`缓存命中 ${fmtNum(usage.cache_hit_tokens)}`)
  return bits.join(' · ')
}

function fmtFull(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function fmtTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  const hm = `${pad(date.getHours())}:${pad(date.getMinutes())}`
  const now = new Date()
  const dayKey = (d) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
  const yesterday = new Date(now)
  yesterday.setDate(now.getDate() - 1)
  if (dayKey(date) === dayKey(now)) return `今天 ${hm}`
  if (dayKey(date) === dayKey(yesterday)) return `昨天 ${hm}`
  if (date.getFullYear() === now.getFullYear()) return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${hm}`
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${hm}`
}

async function loadSessions() {
  try {
    const res = await get('/api/sessions')
    sessions.value = res.items || []
    folders.value = res.folders || []
  } catch {
    // 历史列表加载失败不阻塞对话
  }
}

function toggleCollapse(key) {
  collapsed.value = { ...collapsed.value, [key]: !collapsed.value[key] }
  localStorage.setItem('pa_folder_collapsed', JSON.stringify(collapsed.value))
}

function openCreateFolder() {
  folderForm.value = { id: '', name: '', local_path: '' }
  folderDialog.value = true
}

function openEditFolder(folder) {
  folderForm.value = { id: folder.id, name: folder.name, local_path: folder.local_path || '' }
  folderDialog.value = true
}

async function saveFolder() {
  const name = String(folderForm.value.name || '').trim()
  if (!name) {
    ElMessage.warning('文件夹名称不能为空')
    return
  }
  folderSaving.value = true
  try {
    const payload = { name, local_path: String(folderForm.value.local_path || '').trim() }
    const editing = !!folderForm.value.id
    if (editing) await patch('/api/session-folders/' + encodeURIComponent(folderForm.value.id), payload)
    else await post('/api/session-folders', payload)
    folderDialog.value = false
    await loadSessions()
    ElMessage.success(editing ? '已保存文件夹' : `已新建文件夹「${name}」`)
  } catch (err) {
    ElMessage.error('保存文件夹失败：' + err.message)
  } finally {
    folderSaving.value = false
  }
}

watch(dirOpen, (open) => {
  if (open) browseDir(String(folderForm.value.local_path || '').trim())
})

async function loadDir(path) {
  const query = path ? '?path=' + encodeURIComponent(path) : ''
  return get('/api/fs/dirs' + query)
}

async function browseDir(path) {
  dirLoading.value = true
  try {
    const res = await loadDir(path)
    dirDrop.value = { path: res.path || '', parent: res.parent || '', dirs: res.dirs || [], roots: res.roots || [] }
  } catch (err) {
    ElMessage.error('读取目录失败：' + err.message)
    if (path) {
      try {
        // 原路径不在允许范围或已失效 → 回退到默认起始目录
        const res = await loadDir('')
        dirDrop.value = { path: res.path || '', parent: res.parent || '', dirs: res.dirs || [], roots: res.roots || [] }
      } catch {
        // 保留原列表
      }
    }
  } finally {
    dirLoading.value = false
  }
}

function chooseDir(path) {
  if (!path) return
  folderForm.value.local_path = path
  dirOpen.value = false
}

function clearLocalPath() {
  folderForm.value.local_path = ''
  dirOpen.value = false
}

async function openFolderLocal(folder) {
  try {
    await post('/api/session-folders/' + encodeURIComponent(folder.id) + '/open', {})
  } catch (err) {
    ElMessage.error('打开本地文件夹失败：' + err.message)
  }
}

async function removeFolder(folder) {
  try {
    await ElMessageBox.confirm(`删除文件夹「${folder.name}」？其中的会话会移到「未分组」，不会被删除。`, '确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await del('/api/session-folders/' + encodeURIComponent(folder.id))
    await loadSessions()
    ElMessage.success('已删除文件夹')
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

async function moveSession(item, folderId) {
  try {
    await patch('/api/sessions/' + encodeURIComponent(item.id), { folder_id: folderId || '' })
    await loadSessions()
    ElMessage.success(folderId ? '已移动到文件夹' : '已移出文件夹')
  } catch (err) {
    ElMessage.error('移动失败：' + err.message)
  }
}

// 历史记录 → 前端消息结构；events 回放成执行流程步骤（content 以最终保存正文为准）
function toMessage(record) {
  if (record.role === 'user')
    return { role: 'user', content: record.content || '', createdAt: record.created_at || '' }
  const msg = {
    role: 'assistant',
    content: record.content || '',
    status: '',
    createdAt: record.created_at || '',
    sources: record.sources || [],
    error: record.error || '',
    usage: record.usage || null,
    steps: [],
    processOpen: true,
  }
  for (const ev of record.events || []) applyProcess(msg, ev)
  msg.content = record.content || ''
  msg.status = ''
  return msg
}

async function openSession(id) {
  if (sending.value) {
    ElMessage.warning('回答中，请等当前回答结束再切换会话')
    return
  }
  if (id === sessionId.value && messages.value.length) return
  try {
    const data = await get('/api/sessions/' + encodeURIComponent(id))
    sessionId.value = data.id
    pendingFolderId = ''
    localStorage.setItem('pa_session_id', data.id)
    messages.value = (data.messages || []).map(toMessage)
    await scrollBottom()
  } catch (err) {
    ElMessage.error('加载会话失败：' + err.message)
    await loadSessions()
  }
}

function newSession(folderId = '') {
  if (sending.value) {
    ElMessage.warning('回答中，请稍候')
    return
  }
  const id = newId()
  sessionId.value = id
  pendingFolderId = folderId || ''
  if (folderId && collapsed.value[folderId]) {
    collapsed.value = { ...collapsed.value, [folderId]: false }
    localStorage.setItem('pa_folder_collapsed', JSON.stringify(collapsed.value))
  }
  localStorage.setItem('pa_session_id', id)
  messages.value = []
}

async function initSessions() {
  await loadSessions()
  const saved = localStorage.getItem('pa_session_id') || ''
  if (saved && sessions.value.some((s) => s.id === saved)) {
    await openSession(saved)
  } else {
    newSession()
  }
}

async function removeSession(item) {
  if (sending.value) {
    ElMessage.warning('回答中，请稍候')
    return
  }
  try {
    await ElMessageBox.confirm(`删除会话「${item.title}」？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await del('/api/sessions/' + encodeURIComponent(item.id))
    if (item.id === sessionId.value) newSession()
    await loadSessions()
    ElMessage.success('已删除会话')
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

function render(text) {
  if (!text) return ''
  return DOMPurify.sanitize(marked.parse(text))
}

async function copyMessage(message) {
  const text = message.content || ''
  if (!text) return
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
    } else {
      // http 非安全上下文兜底
      const textarea = document.createElement('textarea')
      textarea.value = text
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
    }
    message.copied = true
    setTimeout(() => {
      message.copied = false
    }, 1500)
    ElMessage.success('已复制到剪贴板')
  } catch (err) {
    ElMessage.error('复制失败：' + err.message)
  }
}

async function scrollBottom() {
  await nextTick()
  const el = scrollEl.value
  if (el) el.scrollTop = el.scrollHeight
}

async function send() {
  const text = question.value.trim()
  if (!text || sending.value) return

  question.value = ''
  sending.value = true

  const now = new Date().toISOString()
  messages.value.push({ role: 'user', content: text, createdAt: now })
  messages.value.push({
    role: 'assistant',
    content: '',
    status: '思考中…',
    createdAt: now,
    sources: [],
    error: '',
    steps: [],
    processOpen: true,
  })
  const msg = messages.value[messages.value.length - 1]
  await scrollBottom()

  abortController = new AbortController()
  try {
    const resp = await fetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-PA-Client': '1' },
      signal: abortController.signal,
      body: JSON.stringify({
        message: text,
        agent: agent.value,
        session_id: sessionId.value,
        stream: true,
        workflow_id: agent.value === 'complex' ? workflowId.value : '',
        show_process: showProcess.value,
        use_memory: useMemory.value,
      }),
    })
    if (!resp.ok || !resp.body) throw new Error('HTTP ' + resp.status)

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const frames = buffer.split('\n\n')
      buffer = frames.pop()
      for (const frame of frames) {
        if (!frame.startsWith('data:')) continue
        applyChunk(msg, JSON.parse(frame.slice(5)))
      }
      await scrollBottom()
    }
  } catch (err) {
    if (err && err.name === 'AbortError') {
      msg.error = '已停止生成'
    } else {
      msg.error = '请求失败：' + err.message
    }
  } finally {
    abortController = null
    msg.status = ''
    sending.value = false
    await scrollBottom()
    if (pendingFolderId) {
      const fid = pendingFolderId
      pendingFolderId = ''
      try {
        await patch('/api/sessions/' + encodeURIComponent(sessionId.value), { folder_id: fid })
      } catch {
        // 会话未保存成功（如请求失败）时忽略
      }
    }
    await loadSessions() // 刷新会话列表（标题、时间、顺序、分组）
  }
}

function stopStream() {
  if (abortController) abortController.abort()
}

function applyChunk(msg, chunk) {
  switch (chunk.type) {
    case 'token':
      msg.content += chunk.content
      if (msg.status) msg.status = ''
      break
    case 'tool_call': {
      const tools = chunk.metadata.tools || []
      msg.status = '调用工具：' + tools.join('、')
      if (showProcess.value)
        msg.steps.push({
          kind: 'tool_call',
          text: tools.join('、'),
          args: snippet(chunk.metadata.args, 160),
        })
      break
    }
    case 'tool_result':
      msg.status = '工具已返回，生成中…'
      if (showProcess.value)
        msg.steps.push({
          kind: 'tool_result',
          text: chunk.metadata.name || '',
          preview: snippet(chunk.content, 120),
        })
      break
    case 'process':
      if (showProcess.value) applyProcess(msg, chunk.metadata || {})
      break
    case 'citation':
      msg.sources = chunk.metadata.sources || []
      break
    case 'usage':
      msg.usage = chunk.metadata || null
      break
    case 'error':
      msg.error = chunk.content
      break
    case 'done':
      msg.status = ''
      break
  }
}
</script>

<style scoped>
.chat-shell {
  display: flex;
  gap: 12px;
  height: calc(100vh - 40px);
  max-width: 1180px;
  margin: 0 auto;
}

.session-panel {
  flex: 0 0 268px;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  overflow: hidden;
}

.session-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 10px 10px 10px 12px;
  border-bottom: 1px solid #eef0f3;
}

.session-heading {
  font-size: 13px;
  font-weight: 600;
  color: #1f2328;
}

.session-head-actions {
  display: flex;
  gap: 4px;
}

.session-head-actions .el-button {
  margin-left: 0;
  padding: 4px 7px;
  font-size: 12px;
}

.folder-block {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 4px;
}

.folder-head {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px;
  border-radius: 6px;
  color: #57606a;
  font-size: 12px;
  cursor: pointer;
  user-select: none;
}

.folder-head:hover {
  background: #f4f6f8;
}

.folder-caret {
  flex: 0 0 12px;
  width: 12px;
  color: #8a919c;
  font-size: 11px;
}

.folder-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}

.folder-count {
  font-size: 11px;
  color: #8a919c;
}

.folder-actions {
  display: flex;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.15s;
}

.folder-head:hover .folder-actions {
  opacity: 1;
}

.folder-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-left: 10px;
}

.folder-body.plain {
  padding-left: 0;
}

.folder-empty {
  padding: 6px 8px;
  font-size: 12px;
  color: #a0a8b3;
}

.icon-btn {
  width: 20px;
  height: 20px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #8a919c;
  font-size: 12px;
  line-height: 18px;
  cursor: pointer;
}

.icon-btn:hover {
  background: #eef4ff;
  color: #409eff;
}

.icon-btn.danger:hover {
  background: #fdecec;
  color: #f56c6c;
}

.session-ops {
  display: flex;
  align-items: center;
  gap: 2px;
  opacity: 0;
  transition: opacity 0.15s;
}

.session-item:hover .session-ops,
.session-item.active .session-ops {
  opacity: 1;
}

.session-list {
  flex: 1;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.session-empty {
  padding: 24px 8px;
  text-align: center;
  font-size: 12px;
  color: #8a919c;
}

.session-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 8px 8px 10px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.session-item:hover {
  background: #f4f6f8;
}

.session-item.active {
  background: #e8f3ff;
}

.session-info {
  flex: 1;
  min-width: 0;
}

.session-item-title {
  font-size: 13px;
  color: #1f2328;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.session-item.active .session-item-title {
  color: #2f6fd0;
  font-weight: 600;
}

.session-item-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 2px;
  font-size: 11px;
  color: #8a919c;
}

.session-time {
  color: #57606a;
  font-variant-numeric: tabular-nums;
}

.session-stamp {
  font-size: 12px;
  color: #8a919c;
  white-space: nowrap;
}

.msg-time {
  font-size: 11px;
  color: #a0a8b3;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
}

.session-del {
  flex: 0 0 20px;
  width: 20px;
  height: 20px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #b4bccc;
  font-size: 15px;
  line-height: 18px;
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s;
}

.session-item:hover .session-del,
.session-item.active .session-del {
  opacity: 1;
}

.session-del:hover {
  background: #fdecec;
  color: #f56c6c;
}

.chat-page {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  overflow: hidden;
}

.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  border-bottom: 1px solid #eef0f3;
}

.topbar-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.hint {
  font-size: 12px;
  color: #8a919c;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.session {
  font-size: 12px;
  color: #8a919c;
  font-family: ui-monospace, Consolas, monospace;
}

.switch-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}

.switch-label {
  font-size: 12px;
  color: #57606a;
  user-select: none;
}

.messages {
  flex: 1;
  overflow-y: auto;
  padding: 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.msg {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.msg.user {
  flex-direction: row-reverse;
}

.avatar {
  flex: 0 0 30px;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  color: #fff;
  background: #409eff;
}

.msg.user .avatar {
  background: #67c23a;
}

.bubble {
  max-width: 78%;
  padding: 10px 13px;
  border-radius: 10px;
  background: #f4f6f8;
  font-size: 14px;
  line-height: 1.65;
  word-break: break-word;
}

.msg.user .bubble {
  background: #e8f3ff;
  white-space: pre-wrap;
}

.status {
  font-size: 12px;
  color: #8a919c;
  margin-bottom: 4px;
}

.bubble-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

.usage-info {
  font-size: 11px;
  color: #8a919c;
  line-height: 18px;
}

.copy-btn {
  margin-left: auto;
  padding: 2px 8px;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #8a919c;
  font-size: 12px;
  line-height: 18px;
  cursor: pointer;
}

.copy-btn:hover {
  background: #eef1f6;
  color: #409eff;
}

.md :deep(p) {
  margin: 0 0 8px;
}

.md :deep(p:last-child) {
  margin-bottom: 0;
}

.md :deep(pre) {
  background: #1e1e1e;
  color: #e6e6e6;
  padding: 10px 12px;
  border-radius: 8px;
  overflow-x: auto;
  font-size: 13px;
}

.md :deep(code) {
  font-family: ui-monospace, Consolas, monospace;
  font-size: 0.92em;
}

.md :deep(:not(pre) > code) {
  background: #eef0f3;
  padding: 1px 5px;
  border-radius: 4px;
}

.md :deep(ul),
.md :deep(ol) {
  padding-left: 20px;
  margin: 6px 0;
}

.error {
  margin-top: 6px;
  color: #f56c6c;
  font-size: 13px;
}

.sources {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
}

.src-label {
  font-size: 12px;
  color: #8a919c;
}

.composer {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  padding: 12px 16px;
  border-top: 1px solid #eef0f3;
}

.composer .el-button {
  height: 54px;
}

.process {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px dashed #d9dee7;
}

.process-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
  color: #57606a;
  cursor: pointer;
  user-select: none;
}

.process-title {
  font-weight: 600;
}

.process-toggle {
  color: #8a919c;
}

.steps {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.step {
  padding-left: 8px;
  border-left: 2px solid #dcdfe6;
  font-size: 12px;
  line-height: 1.55;
}

.step.node {
  border-left-color: #409eff;
}

.step.route {
  border-left-color: #e6a23c;
}

.step.supervisor {
  border-left-color: #7c3aed;
}

.step-tag.sup {
  background: #f3e8ff;
  color: #7c3aed;
}

.step.tool_call,
.step.tool_result {
  border-left-color: #67c23a;
}

.step.finalize {
  border-left-color: #909399;
}

.step.reset {
  border-left-color: #e6a23c;
}

.step.tool_error {
  border-left-color: #f56c6c;
}

.step-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.step-tag {
  display: inline-block;
  padding: 0 6px;
  border-radius: 4px;
  background: #eef1f6;
  color: #57606a;
  font-size: 11px;
  line-height: 18px;
  white-space: nowrap;
}

.step-tag.route {
  background: #fdf6ec;
  color: #b88230;
}

.step-tag.tool {
  background: #e8f3ff;
  color: #2f6fd0;
}

.step-strong {
  font-weight: 600;
  color: #1f2328;
}

.step-sub {
  color: #8a919c;
}

.step-target {
  color: #b88230;
  font-size: 11px;
}

.step-preview {
  margin-top: 2px;
  color: #8a919c;
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 节点完整产出：换行保留、不截断、长词可断行 */
.step-output {
  margin-top: 4px;
  padding: 6px 8px;
  background: #fafbfc;
  border: 1px solid #eef0f3;
  border-radius: 6px;
  color: #3d4450;
  font-size: 12px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.folder-local {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 0 6px 4px 22px;
  font-size: 11px;
  color: #8a919c;
  min-width: 0;
}

.folder-local-tag {
  flex: 0 0 auto;
  padding: 0 4px;
  border-radius: 3px;
  background: #eef4ff;
  color: #409eff;
  font-size: 10px;
  line-height: 16px;
}

.folder-local-path {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.folder-open {
  flex: 0 0 auto;
  padding: 0 4px;
  border: none;
  border-radius: 3px;
  background: transparent;
  color: #409eff;
  font-size: 11px;
  line-height: 16px;
  cursor: pointer;
}

.folder-open:hover {
  background: #eef4ff;
}

.dir-drives .el-button {
  margin-left: 0;
  max-width: 100%;
  overflow: hidden;
}

.dir-drives .el-button span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.folder-path-row {
  display: flex;
  gap: 6px;
  width: 100%;
}

.folder-path-row .el-input {
  flex: 1;
  min-width: 0;
}

.dir-drop .dir-list {
  height: 200px;
}

.dir-drop-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 8px;
}

.folder-dialog-note {
  font-size: 12px;
  color: #8a919c;
  line-height: 1.6;
}

.dir-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.dir-current {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: #3d4450;
}

.dir-drives {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 8px;
}

.dir-list {
  height: 280px;
  overflow-y: auto;
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  padding: 4px;
}

.dir-empty {
  padding: 40px 0;
  text-align: center;
  font-size: 12px;
  color: #8a919c;
}

.dir-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 6px;
  font-size: 13px;
  color: #1f2328;
  cursor: pointer;
}

.dir-item:hover {
  background: #f4f6f8;
}

.dir-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dir-enter {
  font-size: 11px;
  color: #8a919c;
  flex: 0 0 auto;
}

/* 窄屏：会话侧栏变顶部横条，对话主区占满 */
@media (max-width: 900px) {
  .chat-shell {
    flex-direction: column;
    height: calc(100vh - 24px);
    gap: 8px;
  }

  .session-panel {
    flex: 0 0 150px;
  }

  .bubble {
    max-width: 92%;
  }
}
</style>
