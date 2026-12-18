<template>
  <div class="page">
    <div class="page-head">
      <h2>配置</h2>
      <span class="muted">保存后写回 .env；模型 / top_k / 切分参数即时生效</span>
    </div>

    <el-card shadow="never">
      <template #header>模型</template>
      <el-form label-width="100px" :model="form.llm">
        <el-form-item label="BASE_URL">
          <el-input v-model="form.llm.base_url" placeholder="https://api.deepseek.com/v1" />
        </el-form-item>
        <el-form-item label="MODEL">
          <el-input v-model="form.llm.model" placeholder="deepseek-chat" />
        </el-form-item>
        <el-form-item label="API_KEY">
          <el-input
            v-model="form.llm.api_key"
            type="password"
            show-password
            :placeholder="config ? `已设置：${config.llm.api_key_masked}（留空表示不改）` : '留空表示不改'"
          />
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never" style="margin-top: 16px">
      <template #header>知识库</template>
      <el-form label-width="100px" :model="form.knowledge">
        <el-row :gutter="16">
          <el-col :md="8" :xs="24">
            <el-form-item label="top_k">
              <el-input-number v-model="form.knowledge.top_k" :min="1" :max="50" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :md="8" :xs="24">
            <el-form-item label="chunk_size">
              <el-input-number v-model="form.knowledge.chunk_size" :min="1" :step="50" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :md="8" :xs="24">
            <el-form-item label="chunk_overlap">
              <el-input-number v-model="form.knowledge.chunk_overlap" :min="0" :step="10" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <div v-if="config" class="muted">
          向量模型 {{ config.knowledge.embedding_model }} · collection {{ config.knowledge.collection }}（改这两项需重启）
        </div>
      </el-form>
    </el-card>

    <el-card shadow="never" style="margin-top: 16px">
      <template #header>MCP 服务</template>
      <div class="muted">
        MCP 服务已改为在左侧「MCP 服务」页统一管理：可同时添加多个服务（stdio / SSE / Streamable HTTP），各自独立连接 / 断开，不再在这里配置。
      </div>
    </el-card>

    <div class="actions">
      <el-button type="primary" :loading="saving" @click="save">保存配置</el-button>
      <el-button @click="load">重置</el-button>
      <span v-if="config" class="muted">配置文件：{{ config.env_file }}</span>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { get, put } from '../api'

const config = ref(null)
const saving = ref(false)
const form = reactive({
  llm: { base_url: '', model: '', api_key: '' },
  knowledge: { top_k: 4, chunk_size: 400, chunk_overlap: 80 },
})

async function load() {
  try {
    const c = await get('/api/config')
    config.value = c
    form.llm.base_url = c.llm.base_url
    form.llm.model = c.llm.model
    form.llm.api_key = ''
    form.knowledge.top_k = c.knowledge.top_k
    form.knowledge.chunk_size = c.knowledge.chunk_size
    form.knowledge.chunk_overlap = c.knowledge.chunk_overlap
  } catch (err) {
    ElMessage.error('加载配置失败：' + err.message)
  }
}

async function save() {
  saving.value = true
  try {
    const payload = {
      llm: { base_url: form.llm.base_url, model: form.llm.model },
      knowledge: { ...form.knowledge },
    }
    if (form.llm.api_key.trim()) payload.llm.api_key = form.llm.api_key.trim()

    const res = await put('/api/config', payload)
    config.value = res.config
    form.llm.api_key = ''
    ElMessage.success('配置已保存并生效')
  } catch (err) {
    ElMessage.error('保存失败：' + err.message)
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 18px;
}
</style>
