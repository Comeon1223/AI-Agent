<template>
  <div class="page">
    <div class="page-head">
      <h2>记忆</h2>
      <span class="muted">用户画像与长期记忆：对话时按当前问题检索并注入，回答后后台自动抽取新记忆（可在「对话」页用「长期记忆」开关关闭）</span>
      <el-tag :type="enabled ? 'success' : 'info'" style="margin-left: auto">
        {{ enabled ? '长期记忆已启用' : '长期记忆已关闭（PA_MEMORY_ENABLED=0）' }}
      </el-tag>
    </div>

    <el-card shadow="never">
      <template #header>
        <div class="card-head">
          <span>用户画像与长期偏好</span>
          <span class="muted">每次对话都会携带（如回答风格、职业背景、长期目标）</span>
        </div>
      </template>
      <el-input
        v-model="profile"
        type="textarea"
        :rows="5"
        placeholder="例如：用户是后端工程师，喜欢简洁、直接的中文回答，技术讨论时偏好给出代码示例……"
      />
      <div class="card-actions">
        <el-button type="primary" :loading="savingProfile" @click="saveProfile">保存画像</el-button>
        <span class="muted">画像会被原样注入上下文，建议控制在 500 字以内</span>
      </div>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>
        <div class="card-head">
          <span>长期记忆条目（{{ items.length }}）</span>
          <div class="head-actions">
            <el-input
              v-model="query"
              size="small"
              placeholder="语义搜索记忆…"
              style="width: 210px"
              @keydown.enter="search"
            />
            <el-button size="small" :loading="searching" @click="search">搜索</el-button>
            <el-button v-if="results" size="small" @click="results = null">看全部</el-button>
            <el-button size="small" type="danger" plain :disabled="items.length === 0" @click="clearAll">
              清空
            </el-button>
          </div>
        </div>
      </template>

      <el-form class="add-form" inline @submit.prevent="addItem">
        <el-form-item label="类型">
          <el-select v-model="form.kind" size="small" style="width: 108px">
            <el-option v-for="k in KIND_OPTIONS" :key="k.value" :label="k.label" :value="k.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="内容">
          <el-input
            v-model="form.text"
            size="small"
            placeholder="例如：用户偏好科幻题材 / 用户要求回答控制在一屏内"
            style="width: 380px"
            @keydown.enter.prevent="addItem"
          />
        </el-form-item>
        <el-form-item label="重要度">
          <el-select v-model="form.importance" size="small" style="width: 72px">
            <el-option v-for="n in 5" :key="n" :label="String(n)" :value="n" />
          </el-select>
        </el-form-item>
        <el-button type="primary" size="small" :loading="adding" @click="addItem">添加</el-button>
      </el-form>

      <div v-if="results" class="search-tip muted">搜索「{{ searchedQuery }}」的结果（按相似度排序）</div>

      <div v-if="shownItems.length === 0" class="muted empty-tip">
        {{ results ? '没有匹配的记忆' : '暂无长期记忆条目：对话中会自动抽取，也可以在上方手动添加' }}
      </div>

      <div v-for="item in shownItems" :key="item.id" class="mem-item">
        <div class="mem-main">
          <div class="mem-line">
            <el-tag size="small" :type="kindType(item.kind)">{{ kindLabel(item.kind) }}</el-tag>
            <span class="mem-text">{{ item.text }}</span>
            <el-tag v-if="item.score !== undefined" size="small" type="warning">
              相似度 {{ Number(item.score).toFixed(2) }}
            </el-tag>
          </div>
          <div class="mem-meta">
            重要度 {{ item.importance }} · 来源 {{ sourceLabel(item.source) }} · 更新 {{ fmtTime(item.updated_at) }}
            <span v-if="item.session_id"> · 会话 {{ String(item.session_id).slice(0, 8) }}</span>
          </div>
        </div>
        <div class="mem-actions">
          <el-button size="small" @click="openEdit(item)">编辑</el-button>
          <el-button size="small" type="danger" plain @click="removeItem(item)">删除</el-button>
        </div>
      </div>
    </el-card>

    <el-dialog v-model="editDialog" title="编辑记忆" width="500px" append-to-body>
      <el-form label-width="72px" :model="editForm">
        <el-form-item label="类型">
          <el-select v-model="editForm.kind" style="width: 100%">
            <el-option v-for="k in KIND_OPTIONS" :key="k.value" :label="k.label" :value="k.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="内容">
          <el-input v-model="editForm.text" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="重要度">
          <el-select v-model="editForm.importance" style="width: 100%">
            <el-option v-for="n in 5" :key="n" :label="String(n)" :value="n" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="editing" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, patch, post, put } from '../api'

const KIND_OPTIONS = [
  { value: 'preference', label: '偏好' },
  { value: 'fact', label: '事实' },
  { value: 'decision', label: '决定' },
  { value: 'event', label: '事件' },
  { value: 'note', label: '备注' },
]
const KIND_LABEL = Object.fromEntries(KIND_OPTIONS.map((k) => [k.value, k.label]))
const KIND_TAG = { preference: 'primary', fact: 'info', decision: 'warning', event: 'success', note: 'info' }
const SOURCE_LABEL = { manual: '手动添加', explicit: '用户明确要求', auto: '自动抽取' }

const enabled = ref(true)
const profile = ref('')
const items = ref([])
const savingProfile = ref(false)
const adding = ref(false)
const query = ref('')
const searchedQuery = ref('')
const searching = ref(false)
const results = ref(null)
const form = reactive({ kind: 'note', text: '', importance: 3 })
const editDialog = ref(false)
const editing = ref(false)
const editForm = reactive({ id: '', kind: 'note', text: '', importance: 3 })

const shownItems = computed(() => results.value ?? items.value)

function kindLabel(kind) {
  return KIND_LABEL[kind] || kind || '备注'
}

function kindType(kind) {
  return KIND_TAG[kind] || 'info'
}

function sourceLabel(source) {
  return SOURCE_LABEL[source] || source || '未知'
}

function fmtTime(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

async function load() {
  try {
    const res = await get('/api/memory')
    enabled.value = res.enabled !== false
    profile.value = res.profile || ''
    items.value = res.items || []
    results.value = null
  } catch (err) {
    ElMessage.error('加载记忆失败：' + err.message)
  }
}

async function saveProfile() {
  savingProfile.value = true
  try {
    const res = await put('/api/memory/profile', { profile: profile.value })
    profile.value = res.profile || ''
    ElMessage.success('画像已保存')
  } catch (err) {
    ElMessage.error('保存失败：' + err.message)
  } finally {
    savingProfile.value = false
  }
}

async function addItem() {
  const text = form.text.trim()
  if (!text) {
    ElMessage.warning('请填写记忆内容')
    return
  }
  adding.value = true
  try {
    await post('/api/memory/items', { text, kind: form.kind, importance: form.importance })
    form.text = ''
    await load()
    ElMessage.success('已添加记忆')
  } catch (err) {
    ElMessage.error('添加失败：' + err.message)
  } finally {
    adding.value = false
  }
}

async function removeItem(item) {
  try {
    await ElMessageBox.confirm(`删除记忆「${item.text}」？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await del('/api/memory/items/' + encodeURIComponent(item.id))
    await load()
    ElMessage.success('已删除')
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

async function clearAll() {
  try {
    await ElMessageBox.confirm(`清空全部 ${items.value.length} 条长期记忆条目？画像不会被清空`, '确认', {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await del('/api/memory/items')
    await load()
    ElMessage.success('已清空记忆条目')
  } catch (err) {
    ElMessage.error('清空失败：' + err.message)
  }
}

async function search() {
  const text = query.value.trim()
  if (!text) {
    ElMessage.warning('请输入搜索内容')
    return
  }
  searching.value = true
  try {
    const res = await post('/api/memory/search', { query: text, top_k: 8 })
    results.value = res.results || []
    searchedQuery.value = text
  } catch (err) {
    ElMessage.error('搜索失败：' + err.message)
  } finally {
    searching.value = false
  }
}

function openEdit(item) {
  Object.assign(editForm, { id: item.id, kind: item.kind, text: item.text, importance: item.importance })
  editDialog.value = true
}

async function saveEdit() {
  const text = editForm.text.trim()
  if (!text) {
    ElMessage.warning('内容不能为空')
    return
  }
  editing.value = true
  try {
    await patch('/api/memory/items/' + encodeURIComponent(editForm.id), {
      kind: editForm.kind,
      text,
      importance: editForm.importance,
    })
    editDialog.value = false
    await load()
    ElMessage.success('已保存')
  } catch (err) {
    ElMessage.error('保存失败：' + err.message)
  } finally {
    editing.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.card-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 10px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.add-form {
  margin-bottom: 6px;
}

.search-tip {
  margin-bottom: 8px;
}

.empty-tip {
  padding: 18px 4px;
}

.mem-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 10px 4px;
  border-top: 1px solid #eef0f3;
}

.mem-main {
  flex: 1;
  min-width: 0;
}

.mem-line {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 8px;
}

.mem-text {
  font-size: 13px;
  color: #1f2328;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.mem-meta {
  margin-top: 4px;
  font-size: 11px;
  color: #8a919c;
}

.mem-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}
</style>
