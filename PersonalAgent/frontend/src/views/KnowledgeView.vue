<template>
  <div class="page">
    <div class="page-head">
      <h2>知识库</h2>
      <el-tag>块 {{ stats.count }}</el-tag>
      <el-tag type="info">文档 {{ stats.documents }}</el-tag>
      <el-tag type="info">collection: {{ stats.collection }}</el-tag>
      <el-tag type="info">top_k: {{ stats.top_k }}</el-tag>
    </div>

    <el-row :gutter="16">
      <el-col :md="12" :xs="24">
        <el-card shadow="never">
          <template #header>上传资料（.md / .txt / .pdf）</template>
          <el-upload
            drag
            action="/api/knowledge/upload"
            name="file"
            :show-file-list="false"
            :on-success="onUploaded"
            :on-error="onUploadError"
            :before-upload="beforeUpload"
          >
            <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
            <div class="el-upload__text">拖拽文件到此处，或 <em>点击上传</em></div>
            <template #tip>
              <div class="el-upload__tip">上传后自动切分入库；同名文件会覆盖旧内容</div>
            </template>
          </el-upload>
        </el-card>
      </el-col>

      <el-col :md="12" :xs="24">
        <el-card shadow="never">
          <template #header>检索测试</template>
          <div class="search-row">
            <el-input v-model="query" placeholder="输入检索语句" @keyup.enter="search" />
            <el-input-number v-model="topK" :min="1" :max="20" controls-position="right" style="width: 100px" />
            <el-button type="primary" :loading="searching" @click="search">检索</el-button>
          </div>
          <div v-if="hits.length" class="hits">
            <div v-for="(h, i) in hits" :key="i" class="hit">
              <div class="hit-head">
                <el-tag size="small">{{ h.doc_id }}</el-tag>
                <span class="score">score {{ h.score }}</span>
              </div>
              <div class="hit-content">{{ h.content }}</div>
            </div>
          </div>
          <el-empty v-else description="还没有检索结果" :image-size="56" />
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" style="margin-top: 16px">
      <template #header>
        <div class="card-head">
          <span>已上传文档</span>
          <el-button type="danger" plain size="small" @click="resetAll">清空向量库</el-button>
        </div>
      </template>
      <el-table :data="docs" size="small" empty-text="暂无文档">
        <el-table-column prop="name" label="文件名" min-width="200" />
        <el-table-column label="大小" width="100">
          <template #default="{ row }">{{ formatSize(row.size) }}</template>
        </el-table-column>
        <el-table-column label="已入库" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.ingested ? 'success' : 'warning'">
              {{ row.ingested ? '是' : '否' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button size="small" type="danger" link @click="removeDoc(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { del, get, post } from '../api'

const stats = ref({ count: 0, documents: 0, collection: '', top_k: 0 })
const docs = ref([])
const query = ref('')
const topK = ref(4)
const searching = ref(false)
const hits = ref([])

function formatSize(bytes) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1024 / 1024).toFixed(1) + ' MB'
}

async function load() {
  try {
    const [s, d] = await Promise.all([get('/api/knowledge/stats'), get('/api/knowledge/documents')])
    stats.value = s
    docs.value = d.documents
    topK.value = s.top_k || 4
  } catch (err) {
    ElMessage.error('加载失败：' + err.message)
  }
}

function beforeUpload(file) {
  const ok = /\.(md|markdown|txt|pdf)$/i.test(file.name)
  if (!ok) ElMessage.warning('只支持 .md / .txt / .pdf')
  return ok
}

async function onUploaded(response) {
  ElMessage.success(`已入库 ${response.name}（写入 ${response.written} 条）`)
  await load()
}

function onUploadError(err) {
  let msg = '上传失败'
  try {
    msg = JSON.parse(err.message).detail || err.message
  } catch {
    msg = err.message || msg
  }
  ElMessage.error(msg)
}

async function search() {
  if (!query.value.trim()) return
  searching.value = true
  try {
    const res = await post('/api/knowledge/search', { query: query.value, top_k: topK.value })
    hits.value = res.hits
  } catch (err) {
    ElMessage.error('检索失败：' + err.message)
  } finally {
    searching.value = false
  }
}

async function removeDoc(row) {
  await ElMessageBox.confirm(`删除 ${row.name} 及其向量块？`, '确认', { type: 'warning' })
  try {
    await del('/api/knowledge/documents/' + encodeURIComponent(row.name))
    ElMessage.success('已删除')
    await load()
  } catch (err) {
    ElMessage.error('删除失败：' + err.message)
  }
}

async function resetAll() {
  await ElMessageBox.confirm('清空向量库后需要重新上传文档，确定？', '确认', { type: 'warning' })
  try {
    await post('/api/knowledge/reset')
    hits.value = []
    ElMessage.success('已清空')
    await load()
  } catch (err) {
    ElMessage.error('清空失败：' + err.message)
  }
}

onMounted(load)
</script>

<style scoped>
.search-row {
  display: flex;
  gap: 8px;
}

.hits {
  margin-top: 12px;
  max-height: 260px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.hit {
  padding: 8px 10px;
  background: #f7f8fa;
  border-radius: 8px;
}

.hit-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.score {
  font-size: 12px;
  color: #8a919c;
  font-family: ui-monospace, Consolas, monospace;
}

.hit-content {
  margin-top: 4px;
  font-size: 12px;
  color: #57606a;
  line-height: 1.6;
}
</style>
