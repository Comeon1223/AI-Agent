<template>
  <div class="page wf-page">
    <div class="page-head">
      <h2>工作流</h2>
      <el-select v-model="workflowId" style="width: 190px" @change="switchWorkflow">
        <el-option v-for="w in workflows" :key="w.id" :label="w.name" :value="w.id" />
      </el-select>
      <el-button @click="createWorkflow">＋ 新建</el-button>
      <el-button :disabled="workflows.length <= 1" @click="deleteWorkflow">删除</el-button>
      <el-input v-model="workflowName" placeholder="工作流名称" style="width: 180px" />
      <div class="spacer"></div>
      <el-select v-model="templateId" placeholder="载入示例" style="width: 168px" @change="applyTemplate">
        <el-option v-for="t in templates" :key="t.id" :label="t.title" :value="t.id" />
      </el-select>
      <el-button @click="settingsDialog = true">高级设置</el-button>
      <el-button @click="resetWorkflow">恢复默认</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存并生效</el-button>
    </div>

    <div class="mode-bar">
      <span class="mode-label">编排方式</span>
      <el-radio-group v-model="orchestration" size="small">
        <el-radio-button value="graph">图编排（连线）</el-radio-button>
        <el-radio-button value="supervisor">主管编排（自动调度）</el-radio-button>
      </el-radio-group>
      <span class="mode-note">
        {{ orchestration === 'supervisor'
          ? '主管按任务自动挑选下属节点并下发子任务，无需连线'
          : '手动添加节点并用箭头连线决定先后与条件' }}
      </span>
    </div>

    <el-alert
      v-if="orchestration === 'graph'"
      type="info"
      :closable="false"
      show-icon
      class="tip"
      title="「开始」是固定入口（不做模型调用）：决定哪些节点最先执行，多条箭头=并行起点。点「添加连线」后先点「开始」再点节点才从开始连出，新加节点不会自动连线。拖动节点/「开始」可自由摆放，右下角手柄可改大小，「复位排版」回到自动布局。点节点或右下角「⋯」配置；多出边=一支分多支，多入边=合并一根箭头进入。"
    />

    <div v-if="orchestration === 'graph'" class="toolbar">
      <el-button type="primary" plain size="small" @click="addNode">＋ 添加节点</el-button>
      <el-button :type="connectMode ? 'warning' : 'default'" plain size="small" @click="toggleConnect">
        {{ connectMode ? '退出连线' : '→ 添加连线' }}
      </el-button>
      <el-button plain size="small" @click="resetLayout">复位排版</el-button>
      <span v-if="connectMode" class="connect-tip">{{ connectTip }}</span>
      <span v-else-if="uncondCycle" class="warn-tip">无条件连线存在环路：形成回环的箭头请点击它设置条件</span>
    </div>
    <div v-else class="toolbar">
      <el-button type="primary" plain size="small" @click="addNode">＋ 添加下属节点</el-button>
      <el-button plain size="small" @click="supervisorDialog = true">主管设置</el-button>
      <span class="mode-note">主管会按任务自动分派，最多调度 {{ supervisor.max_steps }} 步</span>
    </div>

    <div v-if="orchestration === 'graph'" class="canvas-wrap">
      <div class="canvas" :style="{ width: layout.width + 'px', height: layout.height + 'px' }">
        <svg class="edges" :width="layout.width" :height="layout.height">
          <defs>
            <marker id="wf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#9aa4b2" />
            </marker>
            <marker id="wf-arrow-cond" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#e6a23c" />
            </marker>
          </defs>
          <path v-for="t in layout.trunks" :key="t.key" :d="t.d" class="edge-trunk" />
          <path
            v-for="m in layout.mergedArrows"
            :key="m.key"
            :d="m.d"
            class="edge-line"
            :class="{ cond: m.conditional }"
            :marker-end="m.conditional ? 'url(#wf-arrow-cond)' : 'url(#wf-arrow)'"
          />
          <g v-for="e in layout.edges" :key="e.key">
            <path :d="e.d" class="edge-hit" @click="openEdge(e)" />
            <path
              :d="e.d"
              class="edge-line"
              :class="{ cond: e.conditional }"
              :marker-end="e.arrow ? (e.conditional ? 'url(#wf-arrow-cond)' : 'url(#wf-arrow)') : null"
            />
            <text v-if="e.conditional" :x="e.lx" :y="e.ly" class="edge-label" @click="openEdge(e)">
              {{ edgeLabel(e) }}
            </text>
          </g>
        </svg>

        <!-- 固定起始节点：不可删除、不可配置 -->
        <div
          class="node-box start-box"
          :class="{ selected: connectSource === START_ID }"
          :style="{ left: layout.start.x + 'px', top: layout.start.y + 'px', width: layout.start.w + 'px', height: layout.start.h + 'px' }"
          title="固定起始节点（不参与模型调用）：拖动可移动，右下角可缩放"
          @pointerdown="startMoveStart($event)"
          @click="onStartClick"
        >
          <div class="node-name">开始</div>
          <div
            class="resize-handle"
            title="拖动改变大小"
            @pointerdown.stop.prevent="startResizeStart($event)"
            @click.stop
          ></div>
        </div>

        <div
          v-for="n in layout.nodes"
          :key="n.id"
          class="node-box"
          :class="{ selected: connectSource === n.id, targetable: connectMode && connectSource && connectSource !== n.id }"
          :style="{ left: n.x + 'px', top: n.y + 'px', width: n.w + 'px', height: n.h + 'px' }"
          title="拖动可移动；点方框或右下角「⋯」配置节点"
          @pointerdown="startMove($event, n)"
          @click="onNodeClick(n)"
        >
          <div class="node-name" :title="n.name">{{ n.name }}</div>
          <button class="node-dots" title="配置节点" @pointerdown.stop @click.stop="openNodeConfig(n.id)">⋯</button>
          <div
            class="resize-handle"
            title="拖动改变大小"
            @pointerdown.stop.prevent="startResize($event, n.id)"
            @click.stop
          ></div>
          <el-tag v-if="n.id === finalNode" size="small" class="final-badge" type="success">最终输出</el-tag>
        </div>

        <div v-if="!nodes.length" class="empty">还没有节点，点左上角「＋ 添加节点」开始</div>
      </div>
    </div>

    <!-- 主管编排：简单列表视图 -->
    <div v-else class="sup-wrap">
      <div class="sup-card">
        <div class="sup-card-main">
          <div class="sup-title">主管智能体</div>
          <div class="sup-role">{{ supervisor.role || '默认主管角色：按任务分派下属节点并汇总最终回答' }}</div>
          <div class="sup-meta">
            模型：{{ supervisor.model.model || '全局默认' }} · 最多调度 {{ supervisor.max_steps }} 步 · {{ nodes.length }} 个下属节点
          </div>
        </div>
        <el-button size="small" plain @click="supervisorDialog = true">配置主管</el-button>
      </div>

      <div class="worker-grid">
        <div v-for="n in nodes" :key="n.id" class="worker-card">
          <div class="worker-top">
            <span class="worker-name" :title="n.name">{{ n.name || n.id }}</span>
            <el-tag v-if="n.id === finalNode" size="small" type="success">最终输出</el-tag>
            <el-tag v-if="n.use_knowledge" size="small" type="info">知识库</el-tag>
          </div>
          <div class="worker-role">{{ n.role || '未设置角色（默认通用助手）' }}</div>
          <div class="worker-tags">
            <el-tag v-for="t in n.tools" :key="t" size="small" type="warning" effect="plain">{{ t }}</el-tag>
            <span v-if="!n.tools.length" class="muted">无工具</span>
          </div>
          <div class="worker-actions">
            <el-button size="small" plain @click="openNodeConfig(n.id)">配置</el-button>
            <el-button size="small" type="danger" plain @click="deleteNode(n)">删除</el-button>
          </div>
        </div>
        <div v-if="!nodes.length" class="worker-empty">还没有下属节点，点上方「＋ 添加下属节点」开始</div>
      </div>
    </div>

    <!-- 节点配置 -->
    <el-dialog v-model="nodeDialog" :title="nodeForm ? `节点配置 · ${nodeForm.name || '未命名'}` : '节点配置'" width="560px" append-to-body>
      <el-form v-if="nodeForm" label-width="78px">
        <el-form-item label="节点名称">
          <el-input v-model="nodeForm.name" placeholder="给节点起个名字，如：资料搜集员" />
        </el-form-item>
        <el-form-item label="角色设定">
          <el-input v-model="nodeForm.role" type="textarea" :rows="3" placeholder="system prompt：你是……" />
        </el-form-item>
        <el-form-item label="模型">
          <div class="model-grid">
            <el-input v-model="nodeForm.model.model" placeholder="模型名（留空用全局）" />
            <el-input v-model="nodeForm.model.base_url" placeholder="base_url（留空用全局）" />
            <el-input
              v-model="nodeForm.model.api_key"
              type="password"
              show-password
              :placeholder="nodeForm.model.has_api_key ? '已设置（留空不改）' : 'api_key（留空用全局）'"
            />
          </div>
        </el-form-item>
        <el-form-item label="工具">
          <el-select v-model="nodeForm.tools" multiple filterable collapse-tags collapse-tags-tooltip placeholder="选择工具（可多选）" style="width: 100%">
            <el-option v-for="t in tools" :key="t.name" :label="t.name" :value="t.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="知识库">
          <el-switch v-model="nodeForm.use_knowledge" />
          <span class="muted" style="margin-left: 8px">使用知识库检索</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="danger" plain @click="deleteNode(nodeForm)">删除节点</el-button>
        <el-button type="primary" @click="nodeDialog = false">完成</el-button>
      </template>
    </el-dialog>

    <!-- 连线配置（含开始连线） -->
    <el-dialog v-model="edgeDialog" :title="startEdgeTarget ? '开始连线' : '连线配置'" width="460px" append-to-body>
      <el-form v-if="edgeForm" label-width="82px">
        <el-form-item label="连线">
          <span class="edge-desc">{{ nodeNameById(edgeForm.source) }} → {{ nodeNameById(edgeForm.target) }}</span>
        </el-form-item>
        <el-form-item label="条件">
          <el-select v-model="edgeForm.when" style="width: 100%">
            <el-option v-for="opt in CONDITION_OPTIONS" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="edgeForm.when !== 'always'" label="条件值">
          <el-input v-model="edgeForm.value" :placeholder="conditionPlaceholder(edgeForm.when)" />
        </el-form-item>
        <div class="muted dialog-note">
          起点节点产出满足条件才走这条连线；无条件=默认路径；同一节点多条出线=并行；指向编号更小的节点形成回环时必须设置条件。
        </div>
      </el-form>
      <template v-else-if="startEdgeTarget">
        <div class="edge-desc">开始 → {{ nodeNameById(startEdgeTarget) }}</div>
        <div class="muted dialog-note" style="margin-top: 8px">
          从「开始」连出的节点会最先执行（多个=并行起点）。想让它接在别的节点后面，请删除这根箭头后再画别的连线。
        </div>
      </template>
      <template #footer>
        <el-button type="danger" plain @click="deleteEdgeOrStart">删除连线</el-button>
        <el-button type="primary" @click="edgeDialog = false">完成</el-button>
      </template>
    </el-dialog>

    <!-- 主管设置 -->
    <el-dialog v-model="supervisorDialog" title="主管设置" width="560px" append-to-body>
      <el-form label-width="90px">
        <el-form-item label="角色设定">
          <el-input v-model="supervisor.role" type="textarea" :rows="3" placeholder="你是主管智能体：按任务动态分派给下属节点，最后汇总回答" />
        </el-form-item>
        <el-form-item label="模型">
          <div class="model-grid">
            <el-input v-model="supervisor.model.model" placeholder="模型名（留空用全局）" />
            <el-input v-model="supervisor.model.base_url" placeholder="base_url（留空用全局）" />
            <el-input
              v-model="supervisor.model.api_key"
              type="password"
              show-password
              :placeholder="supervisor.model.has_api_key ? '已设置（留空不改）' : 'api_key（留空用全局）'"
            />
          </div>
        </el-form-item>
        <el-form-item label="最多调度步数">
          <el-input-number v-model="supervisor.max_steps" :min="1" :max="20" />
        </el-form-item>
        <el-form-item label="最终输出">
          <el-select v-model="finalNode" clearable placeholder="主管汇总全部产出" style="width: 100%">
            <el-option v-for="n in nodes" :key="n.id" :label="nodeNameById(n.id)" :value="n.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <div class="muted dialog-note">主管会按任务自动挑选下属节点并下发子任务；达到最大调度步数后自动结束。最终输出来源留空时由主管汇总各节点产出生成最终回答。</div>
      <template #footer>
        <el-button type="primary" @click="supervisorDialog = false">完成</el-button>
      </template>
    </el-dialog>

    <!-- 高级设置 -->
    <el-dialog v-model="settingsDialog" title="高级设置" width="420px" append-to-body>
      <el-form label-width="96px">
        <el-form-item label="最终输出来源">
          <el-select v-model="finalNode" clearable placeholder="自动（终点汇总）" style="width: 100%">
            <el-option v-for="n in nodes" :key="n.id" :label="nodeNameById(n.id)" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="最大迭代次数">
          <el-input-number v-model="maxIterations" :min="1" :max="10" />
        </el-form-item>
      </el-form>
      <div class="muted dialog-note">回环时单个节点最多执行「最大迭代次数」次；最终输出来源为空 = 汇总终点节点产出。</div>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post, put } from '../api'

const START_ID = '__start__'
const START_W = 124
const NODE_W = 168
const NODE_H = 74
const GAP_X = 78
const GAP_Y = 26
const PAD = 18
const MIN_W = 120
const MAX_W = 520
const MIN_H = 56
const MAX_H = 360
const START_MIN_W = 90
const START_MAX_W = 360
const START_MIN_H = 48
const START_MAX_H = 300

const CONDITION_OPTIONS = [
  { label: '无条件', value: 'always' },
  { label: '包含', value: 'contains' },
  { label: '不包含', value: 'not_contains' },
  { label: '正则', value: 'regex' },
  { label: '等于', value: 'equals' },
  { label: '以…开头', value: 'starts_with' },
  { label: '以…结尾', value: 'ends_with' },
  { label: 'JSON 字段等于', value: 'json_equals' },
  { label: 'JSON 字段存在', value: 'json_exists' },
]

const workflowName = ref('多智能体工作流')
const workflowId = ref('')
const orchestration = ref('graph')
const supervisor = ref({
  role: '',
  model: { model: '', base_url: '', api_key: '', has_api_key: false },
  max_steps: 6,
})
const supervisorDialog = ref(false)
const workflows = ref([])
const nodes = ref([])
const edges = ref([])
const tools = ref([])
const templates = ref([])
const templateId = ref('')
const finalNode = ref('')
const maxIterations = ref(3)
const starts = ref([])
const startBox = ref({ x: -1, y: -1, w: 0, h: 0 })

const connectMode = ref(false)
const connectSource = ref('')
const nodeDialog = ref(false)
const nodeForm = ref(null)
const edgeDialog = ref(false)
const edgeForm = ref(null)
const startEdgeTarget = ref('')
const settingsDialog = ref(false)
const saving = ref(false)

let nodeSeq = 0
let lastDragTime = 0

function nodeNameById(id) {
  const node = nodes.value.find((n) => n.id === id)
  return node ? node.name || node.id : id
}

function newId() {
  nodeSeq += 1
  return `node_${Date.now().toString(36)}_${nodeSeq}`
}

function addNode() {
  let n = 1
  while (nodes.value.some((x) => x.name === `节点${n}`)) n += 1
  nodes.value.push({
    id: newId(),
    name: `节点${n}`,
    role: '',
    model: { model: '', base_url: '', api_key: '', has_api_key: false },
    tools: [],
    use_knowledge: false,
    width: 0,
    height: 0,
    x: -1,
    y: -1,
  })
}

function openNodeConfig(id) {
  const node = nodes.value.find((n) => n.id === id)
  if (!node) return
  nodeForm.value = node
  nodeDialog.value = true
}

async function deleteNode(node) {
  if (!node) return
  try {
    await ElMessageBox.confirm(`删除节点「${node.name || node.id}」及其所有连线？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  nodes.value = nodes.value.filter((n) => n.id !== node.id)
  edges.value = edges.value.filter((e) => e.source !== node.id && e.target !== node.id)
  starts.value = starts.value.filter((id) => id !== node.id)
  if (finalNode.value === node.id) finalNode.value = ''
  nodeDialog.value = false
  nodeForm.value = null
}

function toggleConnect() {
  connectMode.value = !connectMode.value
  connectSource.value = ''
}

function hasUncondIncoming(target) {
  return edges.value.some((e) => e.target === target && (e.when || 'always') === 'always')
}

function createConnection(source, target) {
  if (target === START_ID) {
    ElMessage.warning('不能连向「开始」')
    return
  }
  const targetName = nodeNameById(target)

  if (source === START_ID) {
    if (starts.value.includes(target)) {
      ElMessage.info(`「${targetName}」已经在「开始」后面了`)
      return
    }
    if (hasUncondIncoming(target)) {
      ElMessage.warning(`「${targetName}」已有上游节点，不能直接从「开始」连入`)
      return
    }
    starts.value.push(target)
    ElMessage.success(`已从「开始」连到「${targetName}」`)
    return
  }

  if (edges.value.some((e) => e.source === source && e.target === target)) {
    ElMessage.info('这两个节点已有连线，点箭头可修改条件')
    return
  }
  edges.value.push({ source, target, when: 'always', value: '' })
  if (starts.value.includes(target)) {
    starts.value = starts.value.filter((id) => id !== target)
    ElMessage.success(`已连线：${nodeNameById(source)} → ${targetName}（「${targetName}」不再从开始连出）`)
  } else {
    ElMessage.success('已连线，点箭头可设置条件或删除')
  }
}

function handleConnectClick(id) {
  if (!connectSource.value) {
    connectSource.value = id
    return
  }
  if (connectSource.value === id) {
    ElMessage.warning('不能连向自己')
    return
  }
  const source = connectSource.value
  connectSource.value = ''
  createConnection(source, id)
}

function onNodeClick(node) {
  if (Date.now() - lastDragTime < 250) return
  if (connectMode.value) {
    handleConnectClick(node.id)
    return
  }
  openNodeConfig(node.id)
}

function onStartClick() {
  if (Date.now() - lastDragTime < 250) return
  if (connectMode.value) {
    handleConnectClick(START_ID)
    return
  }
  ElMessage.info('「开始」是固定起点：点「添加连线」后先点「开始」，再点最先执行的节点')
}

const connectTip = computed(() => {
  if (!connectMode.value) return ''
  if (!connectSource.value) return '连线模式：请点击起点（「开始」或任意节点，Esc 退出）'
  const from = connectSource.value === START_ID ? '开始' : nodeNameById(connectSource.value)
  return `起点「${from}」→ 请点击终点节点`
})

function openEdge(layoutEdge) {
  if (layoutEdge.idx < 0) {
    startEdgeTarget.value = layoutEdge.startTarget || ''
    edgeForm.value = null
    edgeDialog.value = true
    return
  }
  startEdgeTarget.value = ''
  const edge = edges.value[layoutEdge.idx]
  if (!edge) return
  edgeForm.value = edge
  edgeDialog.value = true
}

function deleteEdgeOrStart() {
  if (startEdgeTarget.value) {
    starts.value = starts.value.filter((id) => id !== startEdgeTarget.value)
    startEdgeTarget.value = ''
    edgeDialog.value = false
    return
  }
  deleteEdge(edgeForm.value)
}

function deleteEdge(edge) {
  if (!edge) return
  edges.value = edges.value.filter((e) => e !== edge)
  edgeDialog.value = false
  edgeForm.value = null
}

function startMove(event, n) {
  if (connectMode.value || event.button !== 0) return
  const node = nodes.value.find((x) => x.id === n.id)
  if (!node) return
  const startX = event.clientX
  const startY = event.clientY
  const baseX = n.x
  const baseY = n.y
  let moved = false
  const onMove = (e) => {
    const dx = e.clientX - startX
    const dy = e.clientY - startY
    if (!moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return
    moved = true
    node.x = Math.max(0, Math.round(baseX + dx))
    node.y = Math.max(0, Math.round(baseY + dy))
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    if (moved) lastDragTime = Date.now()
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

function startMoveStart(event) {
  if (connectMode.value || event.button !== 0) return
  const startX = event.clientX
  const startY = event.clientY
  const baseX = layout.value.start.x
  const baseY = layout.value.start.y
  let moved = false
  const onMove = (e) => {
    const dx = e.clientX - startX
    const dy = e.clientY - startY
    if (!moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return
    moved = true
    startBox.value.x = Math.max(0, Math.round(baseX + dx))
    startBox.value.y = Math.max(0, Math.round(baseY + dy))
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    if (moved) lastDragTime = Date.now()
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

function startResizeStart(event) {
  event.preventDefault()
  event.stopPropagation()
  const startX = event.clientX
  const startY = event.clientY
  const baseW = layout.value.start.w
  const baseH = layout.value.start.h
  let moved = false
  const onMove = (e) => {
    const dx = e.clientX - startX
    const dy = e.clientY - startY
    if (!moved && Math.abs(dx) < 2 && Math.abs(dy) < 2) return
    moved = true
    startBox.value.w = Math.min(START_MAX_W, Math.max(START_MIN_W, Math.round(baseW + dx)))
    startBox.value.h = Math.min(START_MAX_H, Math.max(START_MIN_H, Math.round(baseH + dy)))
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
    if (moved) lastDragTime = Date.now()
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

function resetLayout() {
  nodes.value.forEach((n) => {
    n.x = -1
    n.y = -1
  })
  startBox.value.x = -1
  startBox.value.y = -1
  ElMessage.success('已恢复自动排版（保留节点尺寸）')
}

function startResize(event, id) {
  const node = nodes.value.find((n) => n.id === id)
  if (!node) return
  event.preventDefault()
  event.stopPropagation()
  const startX = event.clientX
  const startY = event.clientY
  const startW = Math.min(MAX_W, Math.max(MIN_W, node.width || NODE_W))
  const startH = Math.min(MAX_H, Math.max(MIN_H, node.height || NODE_H))

  const onMove = (e) => {
    node.width = Math.min(MAX_W, Math.max(MIN_W, Math.round(startW + (e.clientX - startX))))
    node.height = Math.min(MAX_H, Math.max(MIN_H, Math.round(startH + (e.clientY - startY))))
  }
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

function conditionPlaceholder(when) {
  const map = {
    contains: '要包含的文字，如 VERDICT: REVISE',
    not_contains: '不能包含的文字',
    regex: '正则，如 VERDICT:\\s*REVISE',
    equals: '整段产出等于…',
    starts_with: '以…开头',
    ends_with: '以…结尾',
    json_equals: '字段路径=期望值，如 verdict=PASS',
    json_exists: '字段路径，如 data.verdict',
  }
  return map[when] || '条件值'
}

function edgeLabel(e) {
  const value = String(e.value || '').trim()
  const text = value ? (value.length > 20 ? value.slice(0, 19) + '…' : value) : e.when
  return `条件：${text}`
}

// ---------- 自动排版：可拖拽坐标覆盖自动布局；多出边=一支分多支，多入边=多支合一支 ----------
const layout = computed(() => {
  const list = nodes.value
  const ids = list.map((n) => n.id)
  const idSet = new Set(ids)
  const sizeOf = (id) => {
    const node = list.find((n) => n.id === id)
    return {
      w: Math.min(MAX_W, Math.max(MIN_W, (node && node.width) || NODE_W)),
      h: Math.min(MAX_H, Math.max(MIN_H, (node && node.height) || NODE_H)),
    }
  }

  const withIdx = edges.value
    .map((edge, idx) => ({ edge, idx }))
    .filter(({ edge: e }) => e.source && e.target && idSet.has(e.source) && idSet.has(e.target) && e.source !== e.target)

  // 无条件边做拓扑分层（条件边不产生依赖）
  const indeg = Object.fromEntries(ids.map((id) => [id, 0]))
  const succ = Object.fromEntries(ids.map((id) => [id, []]))
  for (const { edge } of withIdx) {
    if ((edge.when || 'always') !== 'always') continue
    succ[edge.source].push(edge.target)
    indeg[edge.target] += 1
  }
  const roots = ids.filter((id) => indeg[id] === 0)
  const work = { ...indeg }
  const queue = roots.slice()
  const level = Object.fromEntries(ids.map((id) => [id, 0]))
  let visited = 0
  while (queue.length) {
    const cur = queue.shift()
    visited += 1
    for (const nxt of succ[cur]) {
      level[nxt] = Math.max(level[nxt], level[cur] + 1)
      work[nxt] -= 1
      if (work[nxt] === 0) queue.push(nxt)
    }
  }
  const cycle = visited < ids.length

  // 按列分组（成环时退化为单列平铺）
  const colCount = cycle || !ids.length ? 1 : Math.max(0, ...Object.values(level)) + 1
  const cols = Array.from({ length: colCount }, () => [])
  if (cycle) {
    cols[0] = ids.slice()
  } else {
    for (const id of ids) cols[level[id]].push(id)
  }

  // 列宽取该列最宽节点；列内节点水平居中、按行堆叠（行高随节点高度变化）
  const colW = cols.map((col) => (col.length ? Math.max(...col.map((id) => sizeOf(id).w)) : NODE_W))
  const colX = (ci) => PAD + START_W + GAP_X + colW.slice(0, ci).reduce((sum, w) => sum + w + GAP_X, 0)
  const pos = {}
  cols.forEach((col, ci) => {
    let y = PAD
    for (const id of col) {
      const { w, h } = sizeOf(id)
      pos[id] = { x: colX(ci) + Math.round((colW[ci] - w) / 2), y, w, h }
      y += h + GAP_Y
    }
  })

  // 用户拖过的节点：用自定义坐标覆盖自动位置
  for (const n of list) {
    if (Number.isFinite(n.x) && n.x >= 0 && Number.isFinite(n.y) && n.y >= 0) {
      pos[n.id].x = n.x
      pos[n.id].y = n.y
    }
  }

  // 开始框：可移动、可缩放；未拖动时纵向对齐它连出的节点中心
  const sW = startBox.value.w > 0 ? Math.min(START_MAX_W, Math.max(START_MIN_W, startBox.value.w)) : START_W
  const sH = startBox.value.h > 0 ? Math.min(START_MAX_H, Math.max(START_MIN_H, startBox.value.h)) : NODE_H
  const startIds = starts.value.filter((id) => idSet.has(id))
  const centers = list.filter((n) => startIds.includes(n.id)).map((n) => pos[n.id].y + pos[n.id].h / 2)
  const autoStartY = centers.length
    ? Math.max(0, Math.round(centers.reduce((sum, c) => sum + c, 0) / centers.length - sH / 2))
    : PAD
  const sX = startBox.value.x >= 0 ? startBox.value.x : PAD
  const sY = startBox.value.y >= 0 ? startBox.value.y : autoStartY

  const maxRight = Math.max(
    sX + sW,
    ...list.map((n) => pos[n.id].x + pos[n.id].w),
    PAD + 1,
  )
  const maxBottom = Math.max(
    sY + sH,
    ...list.map((n) => pos[n.id].y + pos[n.id].h),
    PAD + 1,
  )
  const width = Math.max(320, maxRight + PAD)
  const height = Math.max(230, maxBottom + 92)

  const layoutNodes = list.map((n) => ({
    id: n.id,
    name: n.name || n.id,
    x: pos[n.id].x,
    y: pos[n.id].y,
    w: pos[n.id].w,
    h: pos[n.id].h,
  }))

  const boxOf = (id) =>
    id === START_ID
      ? { x: sX, y: sY, w: sW, h: sH, layer: -1 }
      : { x: pos[id].x, y: pos[id].y, w: pos[id].w, h: pos[id].h, layer: level[id] }

  // 全部连线项：显式的「开始」连线（idx=-1，可点击断开） + 节点间连线
  const items = []
  for (const sid of startIds) {
    items.push({ idx: -1, source: START_ID, target: sid, when: 'always', value: '', startTarget: sid })
  }
  for (const { edge, idx } of withIdx) {
    items.push({ idx, source: edge.source, target: edge.target, when: edge.when || 'always', value: edge.value || '' })
  }

  const forwardItems = []
  const backItems = []
  for (const it of items) {
    const forward = it.source === START_ID || (!cycle && level[it.target] > level[it.source])
    ;(forward ? forwardItems : backItems).push(it)
  }

  const outCount = {}
  const inCount = {}
  for (const it of forwardItems) {
    outCount[it.source] = (outCount[it.source] || 0) + 1
    inCount[it.target] = (inCount[it.target] || 0) + 1
  }

  const edgeItems = []
  const trunkItems = []
  const mergedArrows = []

  // 分叉主干：同一节点（含开始）多条前向出边 → 一条主干到分叉点
  for (const [src, count] of Object.entries(outCount)) {
    if (count <= 1) continue
    const b = boxOf(src)
    const cy = b.y + b.h / 2
    trunkItems.push({ key: `t-${src}`, d: `M ${b.x + b.w} ${cy} L ${b.x + b.w + 30} ${cy}` })
  }

  for (const it of forwardItems) {
    const sb = boxOf(it.source)
    const tb = boxOf(it.target)
    const multiOut = outCount[it.source] > 1
    const multiIn = inCount[it.target] > 1
    const x1 = multiOut ? sb.x + sb.w + 30 : sb.x + sb.w
    const y1 = sb.y + sb.h / 2
    const x2 = multiIn ? tb.x - 30 : tb.x - 6
    const y2 = tb.y + tb.h / 2
    const dx = Math.max(26, Math.abs(x2 - x1) / 2)
    edgeItems.push({
      key: `e-${it.source}-${it.target}-${it.idx}`,
      idx: it.idx,
      startTarget: it.startTarget || '',
      d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
      lx: (x1 + x2) / 2,
      ly: (y1 + y2) / 2 - 6,
      conditional: it.when !== 'always',
      arrow: !multiIn,
      when: it.when,
      value: it.value,
    })
  }

  // 汇合：多个前向入边 → 各支线汇到节点左侧汇合点，再一根箭头进入节点
  for (const [tid, count] of Object.entries(inCount)) {
    if (count <= 1) continue
    const tb = boxOf(tid)
    const y = tb.y + tb.h / 2
    const incoming = forwardItems.filter((it) => it.target === tid)
    const allCond = incoming.every((it) => it.when !== 'always')
    mergedArrows.push({
      key: `m-${tid}`,
      d: `M ${tb.x - 30} ${y} L ${tb.x - 6} ${y}`,
      conditional: allCond,
    })
  }

  // 回环箭头（指向上游/同层）：从下方绕回
  for (const it of backItems) {
    const sb = boxOf(it.source)
    const tb = boxOf(it.target)
    const x1 = sb.x + sb.w
    const y1 = sb.y + sb.h / 2
    const x2 = tb.x - 6
    const y2 = tb.y + tb.h / 2
    const low = Math.max(sb.y + sb.h, tb.y + tb.h) + 56
    edgeItems.push({
      key: `e-${it.source}-${it.target}-${it.idx}`,
      idx: it.idx,
      startTarget: '',
      d: `M ${x1} ${y1} C ${x1 + 70} ${low}, ${tb.x - 70} ${low}, ${x2} ${y2}`,
      lx: (x1 + tb.x) / 2,
      ly: low - 8,
      conditional: it.when !== 'always',
      arrow: true,
      when: it.when,
      value: it.value,
    })
  }

  return {
    width,
    height,
    start: { x: sX, y: sY, w: sW, h: sH },
    nodes: layoutNodes,
    edges: edgeItems,
    trunks: trunkItems,
    mergedArrows,
    cycle,
  }
})

const uncondCycle = computed(() => layout.value.cycle)

// ---------- 读写 ----------
function applyWorkflow(wf) {
  workflowName.value = wf.name || '多智能体工作流'
  orchestration.value = wf.orchestration === 'supervisor' ? 'supervisor' : 'graph'
  const sup = wf.supervisor || {}
  supervisor.value = {
    role: sup.role || '',
    model: {
      model: (sup.model && sup.model.model) || '',
      base_url: (sup.model && sup.model.base_url) || '',
      api_key: '',
      has_api_key: !!(sup.model && sup.model.has_api_key),
    },
    max_steps: Number(sup.max_steps) || 6,
  }
  finalNode.value = wf.final_node || ''
  maxIterations.value = wf.max_iterations || 3
  nodes.value = (wf.nodes || []).map((n) => ({
    id: n.id,
    name: n.name || n.id,
    role: n.role || '',
    model: {
      model: (n.model && n.model.model) || '',
      base_url: (n.model && n.model.base_url) || '',
      api_key: '',
      has_api_key: !!(n.model && n.model.has_api_key),
    },
    tools: [...(n.tools || [])],
    use_knowledge: !!n.use_knowledge,
    width: n.width || 0,
    height: n.height || 0,
    x: Number.isFinite(n.x) ? n.x : -1,
    y: Number.isFinite(n.y) ? n.y : -1,
  }))
  edges.value = (wf.edges || []).map((e) => ({
    source: e.source,
    target: e.target,
    when: e.when || 'always',
    value: e.value || '',
  }))
  if (Array.isArray(wf.starts)) {
    starts.value = wf.starts.filter((id) => nodes.value.some((n) => n.id === id))
  } else {
    // 旧数据兜底：没有无条件入边的节点视为从「开始」连出
    starts.value = nodes.value
      .filter((n) => !edges.value.some((e) => e.target === n.id && (e.when || 'always') === 'always'))
      .map((n) => n.id)
  }
  startBox.value = {
    x: Number.isFinite(wf.start_x) ? wf.start_x : -1,
    y: Number.isFinite(wf.start_y) ? wf.start_y : -1,
    w: wf.start_w || 0,
    h: wf.start_h || 0,
  }
  connectMode.value = false
  connectSource.value = ''
  nodeDialog.value = false
  edgeDialog.value = false
  nodeForm.value = null
  edgeForm.value = null
  startEdgeTarget.value = ''
}

async function refreshWorkflowList() {
  const res = await get('/api/workflows')
  workflows.value = res.items || []
  return res
}

async function loadWorkflow(id) {
  const res = await get('/api/workflow' + (id ? '?id=' + encodeURIComponent(id) : ''))
  workflowId.value = res.id
  localStorage.setItem('pa_edit_workflow_id', res.id)
  applyWorkflow(res.workflow)
}

async function load() {
  try {
    const [list, toolRes, tplRes] = await Promise.all([
      get('/api/workflows'),
      get('/api/tools'),
      get('/api/workflow/templates'),
    ])
    workflows.value = list.items || []
    tools.value = toolRes.tools
    templates.value = tplRes.templates
    const saved = localStorage.getItem('pa_edit_workflow_id') || ''
    const target = workflows.value.some((w) => w.id === saved)
      ? saved
      : workflows.value.some((w) => w.id === list.active_id)
        ? list.active_id
        : workflows.value[0]?.id || ''
    if (target) await loadWorkflow(target)
  } catch (err) {
    ElMessage.error('加载工作流失败：' + err.message)
  }
}

async function switchWorkflow(id) {
  if (!id) return
  try {
    await loadWorkflow(id)
  } catch (err) {
    ElMessage.error('切换工作流失败：' + err.message)
    await refreshWorkflowList()
  }
}

async function createWorkflow() {
  let name = ''
  try {
    const result = await ElMessageBox.prompt('给新工作流起个名字', '新建工作流', {
      inputValue: '新工作流',
      confirmButtonText: '创建',
      cancelButtonText: '取消',
      inputValidator: (value) => (value && value.trim() ? true : '名称不能为空'),
    })
    name = result.value.trim()
  } catch {
    return
  }
  try {
    const res = await post('/api/workflows', { name })
    await refreshWorkflowList()
    workflowId.value = res.id
    localStorage.setItem('pa_edit_workflow_id', res.id)
    applyWorkflow(res.workflow)
    ElMessage.success(`已新建「${res.workflow.name}」，可继续编辑后保存`)
  } catch (err) {
    ElMessage.error('新建失败：' + err.message)
  }
}

async function deleteWorkflow() {
  if (workflows.value.length <= 1) {
    ElMessage.warning('至少保留一个工作流')
    return
  }
  try {
    await ElMessageBox.confirm(`删除工作流「${workflowName.value}」？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    const res = await del('/api/workflows/' + encodeURIComponent(workflowId.value))
    workflows.value = res.items || (await refreshWorkflowList()).items
    const next =
      workflows.value.find((w) => w.id === res.active_id) || workflows.value[0]
    if (next) await loadWorkflow(next.id)
    ElMessage.success('已删除工作流')
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

function applyTemplate(id) {
  const tpl = templates.value.find((t) => t.id === id)
  if (!tpl) return
  const keepName = workflowName.value.trim()
  applyWorkflow(JSON.parse(JSON.stringify(tpl.workflow)))
  if (keepName) workflowName.value = keepName // 载入模板不覆盖当前工作流名称，避免与模板重名
  templateId.value = ''
  ElMessage.success(`已载入「${tpl.title}」到当前工作流（保留原名称），点「保存并生效」应用`)
}

function toPayload() {
  return {
    name: workflowName.value,
    orchestration: orchestration.value,
    supervisor: {
      role: supervisor.value.role,
      model: {
        model: supervisor.value.model.model,
        base_url: supervisor.value.model.base_url,
        api_key: supervisor.value.model.api_key,
      },
      max_steps: Number(supervisor.value.max_steps) || 6,
    },
    starts: starts.value.filter((id) => nodes.value.some((n) => n.id === id)),
    start_x: startBox.value.x,
    start_y: startBox.value.y,
    start_w: startBox.value.w || 0,
    start_h: startBox.value.h || 0,
    final_node: finalNode.value || '',
    max_iterations: Number(maxIterations.value) || 3,
    nodes: nodes.value.map((n) => ({
      id: n.id,
      name: n.name,
      role: n.role,
      model: { model: n.model.model, base_url: n.model.base_url, api_key: n.model.api_key },
      tools: n.tools,
      use_knowledge: !!n.use_knowledge,
      width: Number(n.width) || 0,
      height: Number(n.height) || 0,
      x: Number.isFinite(n.x) ? n.x : -1,
      y: Number.isFinite(n.y) ? n.y : -1,
    })),
    edges: edges.value.map((e) => ({
      source: e.source,
      target: e.target,
      when: e.when || 'always',
      value: e.when === 'always' ? '' : e.value,
    })),
  }
}

async function save() {
  if (!nodes.value.length) {
    ElMessage.warning('工作流至少需要一个节点')
    return
  }
  if (orchestration.value === 'graph') {
    if (uncondCycle.value) {
      ElMessage.error('无条件连线存在环路：回环箭头请点击它设置条件')
      return
    }
    const missing = edges.value.find((e) => e.when !== 'always' && !String(e.value || '').trim())
    if (missing) {
      ElMessage.warning('有带条件的箭头还没填条件值')
      return
    }
  }

  saving.value = true
  try {
    const res = await put('/api/workflow', { id: workflowId.value, ...toPayload() })
    workflowId.value = res.id
    localStorage.setItem('pa_edit_workflow_id', res.id)
    applyWorkflow(res.workflow)
    await refreshWorkflowList()
    const savedDesc =
      res.orchestration === 'supervisor'
        ? `${res.node_count} 个下属节点 · 主管编排`
        : `${res.node_count} 节点 / ${res.edge_count} 连线`
    ElMessage.success(`已保存并生效「${res.workflow.name}」：${savedDesc}`)
  } catch (err) {
    ElMessage.error(err.message)
  } finally {
    saving.value = false
  }
}

async function resetWorkflow() {
  try {
    await ElMessageBox.confirm(`把「${workflowName.value}」恢复为默认模板？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    const res = await post('/api/workflow/reset', { id: workflowId.value })
    workflowId.value = res.id
    applyWorkflow(res.workflow)
    await refreshWorkflowList()
    ElMessage.success('已恢复默认模板')
  } catch (err) {
    ElMessage.error('恢复失败：' + err.message)
  }
}

function onKeydown(event) {
  if (event.key === 'Escape' && connectMode.value) {
    connectMode.value = false
    connectSource.value = ''
  }
}

onMounted(() => {
  load()
  window.addEventListener('keydown', onKeydown)
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<style scoped>
.page-head {
  flex-wrap: wrap;
}

.spacer {
  flex: 1;
}

.tip {
  margin-bottom: 10px;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  min-height: 28px;
}

.connect-tip {
  font-size: 12px;
  color: #b88230;
}

.warn-tip {
  font-size: 12px;
  color: #f56c6c;
}

.canvas-wrap {
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  overflow-x: auto;
  overflow-y: hidden;
  min-height: 300px;
}

.canvas {
  position: relative;
  background-image: radial-gradient(#eef0f3 1px, transparent 1px);
  background-size: 18px 18px;
}

.edges {
  position: absolute;
  left: 0;
  top: 0;
  overflow: visible;
}

.edge-line {
  fill: none;
  stroke: #9aa4b2;
  stroke-width: 1.6;
}

.edge-line.cond {
  stroke: #e6a23c;
  stroke-dasharray: 5 4;
}

.edge-trunk {
  fill: none;
  stroke: #9aa4b2;
  stroke-width: 1.6;
}

.edge-hit {
  fill: none;
  stroke: transparent;
  stroke-width: 12;
  cursor: pointer;
}

.edge-hit:hover + .edge-line {
  stroke: #409eff;
  stroke-width: 2.1;
}

.edge-label {
  font-size: 11px;
  fill: #b88230;
  text-anchor: middle;
  cursor: pointer;
  paint-order: stroke;
  stroke: #fff;
  stroke-width: 3px;
}

.node-box {
  position: absolute;
  z-index: 2;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 6px 8px;
  box-sizing: border-box;
  background: #fff;
  border: 1px solid #cfd8e6;
  border-radius: 10px;
  cursor: grab;
  user-select: none;
  transition: border-color 0.15s, box-shadow 0.15s;
}

.node-box:active {
  cursor: grabbing;
}

.node-box:hover {
  border-color: #79bbff;
  box-shadow: 0 2px 8px rgba(64, 158, 255, 0.15);
}

.node-box.selected {
  border-color: #e6a23c;
  box-shadow: 0 0 0 3px rgba(230, 162, 60, 0.18);
}

.node-box.targetable {
  border-color: #409eff;
  border-style: dashed;
}

.start-box,
.start-box:hover {
  background: #2f6fd0;
  border-color: #2f6fd0;
  box-shadow: 0 2px 6px rgba(47, 111, 208, 0.25);
}

.start-box .node-name {
  color: #fff;
  letter-spacing: 2px;
}

.start-box .resize-handle::after {
  border-color: #cfe0ff;
}

.node-name {
  max-width: calc(100% - 12px);
  padding: 0 4px;
  font-size: 13px;
  font-weight: 600;
  color: #1f2328;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 「⋯」固定在内右下角，旁边留给缩放手柄 */
.node-dots {
  position: absolute;
  right: 20px;
  bottom: 2px;
  width: 22px;
  height: 18px;
  padding: 0;
  border: none;
  border-radius: 4px;
  background: transparent;
  color: #8a919c;
  font-size: 15px;
  line-height: 16px;
  text-align: center;
  cursor: pointer;
}

.node-dots:hover {
  background: #eef4ff;
  color: #409eff;
}

/* 右下角缩放手柄 */
.resize-handle {
  position: absolute;
  right: 0;
  bottom: 0;
  width: 16px;
  height: 16px;
  cursor: nwse-resize;
  touch-action: none;
}

.resize-handle::after {
  content: '';
  position: absolute;
  right: 3px;
  bottom: 3px;
  width: 7px;
  height: 7px;
  border-right: 2px solid #b4bccc;
  border-bottom: 2px solid #b4bccc;
  border-bottom-right-radius: 2px;
}

.node-box:hover .resize-handle::after {
  border-color: #409eff;
}

.final-badge {
  position: absolute;
  top: -10px;
  right: 6px;
}

.empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #8a919c;
  font-size: 13px;
}

.model-grid {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.edge-desc {
  font-weight: 600;
}

.dialog-note {
  line-height: 1.65;
}

.mode-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}

.mode-label {
  font-size: 13px;
  font-weight: 600;
  color: #1f2328;
}

.mode-note {
  font-size: 12px;
  color: #8a919c;
}

.sup-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.sup-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 16px;
  background: #f5f9ff;
  border: 1px solid #cfe0ff;
  border-radius: 12px;
}

.sup-card-main {
  min-width: 0;
}

.sup-title {
  font-size: 14px;
  font-weight: 600;
  color: #2f6fd0;
  margin-bottom: 4px;
}

.sup-role {
  font-size: 13px;
  color: #3d4450;
  line-height: 1.55;
  white-space: pre-wrap;
}

.sup-meta {
  margin-top: 6px;
  font-size: 12px;
  color: #8a919c;
}

.worker-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 12px;
}

.worker-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 10px;
}

.worker-card:hover {
  border-color: #79bbff;
}

.worker-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.worker-name {
  font-size: 13px;
  font-weight: 600;
  color: #1f2328;
}

.worker-role {
  font-size: 12px;
  color: #57606a;
  line-height: 1.55;
  min-height: 36px;
  white-space: pre-wrap;
  word-break: break-word;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.worker-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  min-height: 20px;
  align-items: center;
}

.worker-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}

.worker-empty {
  grid-column: 1 / -1;
  padding: 28px;
  text-align: center;
  color: #8a919c;
  font-size: 13px;
}
</style>
