<script setup>
/**
 * AI 模型配置中心
 *
 * 四个区域：服务状态 / 模型服务配置 / 模型测试（连接·对话·Function Calling）/ 保存与启用。
 *
 * 两条硬规则：
 * 1. API Key 只存在于本组件内存（apiKey ref），不写 localStorage / sessionStorage，
 *    保存成功后立即清空；后端也只回传 has_key 布尔，不回传原文。
 * 2. 「配置已保存」≠「模型连接成功」。状态徽标只根据后端记录的最近一次测试结果渲染，
 *    保存动作本身绝不改变连接状态。
 */
import { ref, computed, onMounted } from 'vue'
import { api, errOf } from '../../api/client'
import { confirmAsk } from '../../composables/useConfirm'

const cfg = ref(null)
const state = ref('loading')
const form = ref({ service_type: 'openai', base_url: '', model: '', timeout: 60 })
const apiKey = ref('')
const clearKey = ref(false)
const models = ref([])
const busy = ref('')
const results = ref({ connection: null, chat: null, fc: null })
const note = ref('')
const noteTone = ref('')        // '' | 'ok' | 'bad'
const initial = ref('')         // 保存/加载时的表单快照，用于"有未保存修改"判定

const snap = () => JSON.stringify({ ...form.value, clear: clearKey.value,
                                    key: apiKey.value.trim() !== '' })
const dirty = computed(() => !!cfg.value && snap() !== initial.value)

const SERVICE_LABEL = {
  openai: 'OpenAI Compatible',
  vllm: 'vLLM',
  sglang: 'SGLang',
  ollama: 'Ollama',
}

const status = computed(() => {
  const c = cfg.value
  if (!c) return { text: '读取中…', tone: 'muted' }
  if (!c.base_url) return { text: '未配置', tone: 'muted' }
  if (!c.last_test?.at) return { text: '已配置 · 未测试', tone: 'warn' }
  const kind = { connection: '连接', chat: '对话', tool_calling: 'Function Calling' }[c.last_test.kind] || '测试'
  return c.last_test.ok
    ? { text: `最近一次${kind}测试成功`, tone: 'ok' }
    : { text: `最近一次${kind}测试失败`, tone: 'bad' }
})

const keyHint = computed(() => {
  if (!cfg.value?.has_key) return '未配置密钥'
  return '已配置密钥（不显示原文，留空表示保持不变）'
})

const load = async () => {
  const r = await api('/api/space/ai/config')
  if (!r.ok) { state.value = 'error'; return }
  cfg.value = r.data
  form.value = {
    service_type: r.data.service_type || 'openai',
    base_url: r.data.base_url || '',
    model: r.data.model || '',
    timeout: r.data.timeout || 60,
  }
  apiKey.value = ''
  clearKey.value = false
  initial.value = snap()
  state.value = 'ok'

  // 把后端记录的"上次测试"回填到对应行，避免状态区显示"通过"而测试区仍写"未测试"
  const kindMap = { connection: 'connection', chat: 'chat', tool_calling: 'fc' }
  const hit = kindMap[r.data.last_test?.kind]
  if (hit && r.data.last_test.at) {
    results.value = {
      ...results.value,
      [hit]: { ok: r.data.last_test.ok, message: r.data.last_test.message,
               latency_ms: 0, fromLast: true },
    }
  }
}

const payload = () => {
  const body = {
    service_type: form.value.service_type,
    base_url: form.value.base_url.trim(),
    model: form.value.model.trim(),
    timeout: Number(form.value.timeout) || 60,
    clear_key: clearKey.value,
  }
  // 既填了新密钥又勾了"清除"时以新密钥为准，否则用户会以为改了密却什么都没存
  if (apiKey.value.trim()) {
    body.api_key = apiKey.value.trim()
    body.clear_key = false
  }
  return body
}

const save = async mode => {
  // mode: 'save' 只保存字段 | 'enable' 保存并启用 | 'disable' 显式停用
  // 只有 'enable' / 'disable' 才动启用状态，'save' 绝不改变它——
  // 早前"保存"会顺带把配置停用，页面回落显示 .env 旧值，看起来像配置丢了。
  busy.value = mode === 'enable' ? 'save-on' : mode === 'disable' ? 'save-off' : 'save'
  note.value = ''
  noteTone.value = ''
  const body = { ...payload() }
  if (mode === 'enable') body.activate = true
  if (mode === 'disable') body.activate = false
  const r = await api('/api/space/ai/config', {
    method: 'PUT',
    body: JSON.stringify(body),
  })
  busy.value = ''
  if (!r.ok) {
    note.value = errOf(r.data, '保存失败')
    noteTone.value = 'bad'
    return
  }
  cfg.value = r.data
  apiKey.value = ''
  clearKey.value = false
  form.value = {
    service_type: r.data.service_type || 'openai',
    base_url: r.data.base_url || '',
    model: r.data.model || '',
    timeout: r.data.timeout || 60,
  }
  initial.value = snap()
  note.value = mode === 'enable'
    ? '已保存并启用，AI 对话立即使用新配置。'
    : mode === 'disable'
      ? '已停用，AI 对话回退到环境变量默认配置。'
      : (r.data.enabled ? '已保存，保持启用状态。' : '已保存（当前未启用）。')
  noteTone.value = 'ok'
}

const fetchModels = async () => {
  busy.value = 'models'
  note.value = ''
  noteTone.value = ''
  const r = await api('/api/space/ai/models', {
    method: 'POST',
    body: JSON.stringify({ ...payload(), api_key: apiKey.value.trim() || undefined }),
  })
  busy.value = ''
  if (!r.ok) { note.value = errOf(r.data, '获取失败'); noteTone.value = 'bad'; return }
  models.value = r.data.models || []
  if (!r.data.ok) {
    note.value = `获取失败：${r.data.message}（不影响手动填写模型名）`
    noteTone.value = 'bad'
    return
  }
  note.value = models.value.length
    ? `发现 ${models.value.length} 个模型，可从下方选择。`
    : '连接正常，但服务端未返回任何模型，请手动填写模型名。'
  noteTone.value = 'ok'
}

const runTest = async kind => {
  const path = { connection: 'connection', chat: 'chat', fc: 'tool-calling' }[kind]
  busy.value = kind
  results.value = { ...results.value, [kind]: null }
  const r = await api(`/api/space/ai/test/${path}`, {
    method: 'POST',
    body: JSON.stringify({ ...payload(), api_key: apiKey.value.trim() || undefined }),
  })
  busy.value = ''
  results.value = {
    ...results.value,
    [kind]: r.ok ? r.data : { ok: false, kind: 'config', message: errOf(r.data, '请求失败') },
  }
  if (kind === 'connection' && r.ok && r.data.detail?.models) models.value = r.data.detail.models
}

const testAll = async () => {
  await runTest('connection')
  await runTest('chat')
  await runTest('fc')
}

const resetEnv = async () => {
  if (!(await confirmAsk({
    title: '恢复环境变量配置',
    text: '将删除数据库中保存的模型配置（含加密密钥），回退到 .env 的默认值。',
    ok: '确认恢复',
  }))) return
  busy.value = 'reset'
  const r = await api('/api/space/ai/config/reset', { method: 'POST' })
  busy.value = ''
  if (!r.ok) { note.value = errOf(r.data, '恢复失败'); noteTone.value = 'bad'; return }
  cfg.value = r.data
  models.value = []
  results.value = { connection: null, chat: null, fc: null }
  note.value = '已恢复为环境变量配置。'
  noteTone.value = 'ok'
  load()
}

const toneOf = r => (r == null ? 'muted' : r.ok ? 'ok' : 'bad')
/** 后端时间形如 2026-11-30T16:14:24，界面上显示成 11-30 16:14 更好读 */
const fmtTime = v => (v ? String(v).replace('T', ' ').slice(5, 16) : '尚未测试')
const testName = { connection: '连接测试 (GET /models)', chat: '对话测试 (/chat/completions)', fc: 'Function Calling 测试' }

onMounted(load)
</script>

<template>
  <section class="panel">
    <header class="panel-head">
      <div>
        <h2>AI 模型配置</h2>
        <p class="hint">模型运行在独立的推理服务器上，本站只作为 OpenAI 兼容客户端调用它。</p>
      </div>
      <div class="panel-ops">
        <span v-if="dirty" class="status-chip warn">有未保存修改</span>
        <span class="status-chip" :class="status.tone">{{ status.text }}</span>
      </div>
    </header>

    <p v-if="state === 'loading'" class="hint pad">正在读取配置…</p>
    <p v-else-if="state === 'error'" class="hint pad bad-text">配置读取失败，请刷新重试。</p>

    <template v-else-if="cfg">
      <!-- 1. 服务状态 -->
      <div class="card set-group">
        <h3>服务状态</h3>
        <div class="stat-grid">
          <div class="stat">
            <em>生效来源</em>
            <b>{{ cfg.source === 'db' ? '后台配置' : '环境变量' }}</b>
          </div>
          <div class="stat">
            <em>服务类型</em>
            <b>{{ SERVICE_LABEL[cfg.service_type] || cfg.service_type }}</b>
          </div>
          <div class="stat">
            <em>模型</em>
            <b>{{ cfg.model || '—' }}</b>
          </div>
          <div class="stat">
            <em>密钥</em>
            <b>{{ cfg.has_key ? '已配置' : '未配置' }}</b>
          </div>
          <div class="stat">
            <em>最近测试</em>
            <b>{{ fmtTime(cfg.last_test.at) }}</b>
          </div>
          <div class="stat">
            <em>最近结果</em>
            <b :class="cfg.last_test.at ? (cfg.last_test.ok ? 'ok-text' : 'bad-text') : ''">
              {{ cfg.last_test.at ? (cfg.last_test.ok ? '通过' : '失败') : '—' }}
            </b>
          </div>
        </div>
        <p v-if="cfg.last_test.message" class="hint stat-note">{{ cfg.last_test.message }}</p>
      </div>

      <!-- 2. 模型服务配置 -->
      <form class="card set-group" @submit.prevent="save(true)">
        <h3>模型服务</h3>
        <div class="form-grid">
          <div class="field short">
            <label>服务类型</label>
            <select v-model="form.service_type">
              <option v-for="(label, k) in SERVICE_LABEL" :key="k" :value="k">{{ label }}</option>
            </select>
          </div>
          <div class="field short">
            <label>请求超时（秒）</label>
            <input v-model.number="form.timeout" type="number" min="5" max="300" />
          </div>

          <div class="field full">
            <label>API Base URL</label>
            <input v-model="form.base_url" placeholder="http://192.168.1.10:8000/v1" maxlength="300" />
            <span class="hint">需包含版本前缀（如 /v1），支持内网地址，不允许携带用户名密码。</span>
          </div>

          <div class="field full">
            <label>模型名称</label>
            <div class="with-btn">
              <input v-model="form.model" list="ai-models" placeholder="Qwen2.5-7B-Instruct" maxlength="120" />
              <button type="button" class="g-btn--sm" :disabled="!!busy" @click="fetchModels">
                {{ busy === 'models' ? '获取中…' : '获取模型列表' }}
              </button>
            </div>
            <span class="hint">
              可直接输入，也可从列表选择。
              <template v-if="models.length">已发现 {{ models.length }} 个。</template>
              <template v-else>列表获取失败或为空都不影响手动填写。</template>
            </span>
          </div>

          <div class="field full">
            <label>API Key</label>
            <input v-model="apiKey" type="password" :placeholder="keyHint"
                   autocomplete="new-password" maxlength="500" />
            <div class="key-foot">
              <span class="hint">留空表示保持当前密钥不变</span>
              <label class="checkbox">
                <input v-model="clearKey" type="checkbox" /> 清除已保存的密钥
              </label>
            </div>
            <p v-if="!cfg.key_master_ready" class="inline-warn">
              未配置主密钥 AI_CONFIG_ENCRYPTION_KEY，填写 API Key 将无法保存；无鉴权服务请留空。
            </p>
          </div>
        </div>

        <div class="set-foot">
          <button type="button" class="g-btn--sm" :disabled="!!busy" @click="save('save')">
            {{ busy === 'save' ? '保存中…' : '保存配置' }}
          </button>
          <button type="button" class="g-btn--sm g-btn--primary" :disabled="!!busy" @click="save('enable')">
            {{ busy === 'save-on' ? '保存中…' : '保存并启用' }}
          </button>
          <button v-if="cfg.enabled" type="button" class="g-btn--sm" :disabled="!!busy" @click="save('disable')">
            {{ busy === 'save-off' ? '停用中…' : '停用' }}
          </button>
          <button type="button" class="g-btn--sm" :disabled="!!busy" @click="testAll">测试当前配置</button>
          <button type="button" class="g-btn--sm" :disabled="!!busy" @click="resetEnv">恢复环境变量默认</button>
          <span class="foot-note" :class="noteTone === 'bad' ? 'bad-text' : noteTone === 'ok' ? 'ok-text' : ''">
            {{ note }}
          </span>
        </div>
      </form>

      <!-- 3. 模型测试 -->
      <div class="card set-group">
        <div class="card-head">
          <h3>模型测试</h3>
          <button type="button" class="g-btn--sm" :disabled="!!busy" @click="testAll">
            {{ busy ? '测试中…' : '依次测试全部' }}
          </button>
        </div>

        <div class="test-list">
          <div v-for="k in ['connection', 'chat', 'fc']" :key="k" class="test-row">
            <div class="test-main">
              <b>{{ testName[k] }}</b>
              <span v-if="results[k]" class="status-chip sm" :class="toneOf(results[k])">
                {{ results[k].fromLast ? '上次 ' : '' }}{{ results[k].ok ? '通过' : '失败' }}
                <template v-if="results[k].latency_ms"> · {{ results[k].latency_ms }}ms</template>
              </span>
              <span v-else class="status-chip sm muted">未测试</span>
            </div>
            <button type="button" class="g-btn--sm" :disabled="!!busy" @click="runTest(k)">
              {{ busy === k ? '测试中…' : '单独测试' }}
            </button>
            <p v-if="results[k]" class="test-detail" :class="results[k].ok ? '' : 'bad-text'">
              {{ results[k].message }}
              <span v-if="results[k].detail?.finish_reason" class="dim">
                （finish_reason: {{ results[k].detail.finish_reason }}）
              </span>
            </p>
          </div>
        </div>

        <p class="hint test-foot">
          三项互相独立：连接只证明服务可达，对话证明模型能回答，Function Calling 才校验 tool_calls 与参数解析。
        </p>
      </div>
    </template>
  </section>
</template>

<style scoped>
/* 与 AI 中心统一：扁平卡片、克制标题、中性控件 */
.panel-head { margin-bottom: 16px; }
.panel-head h2 { font-size: 18px; font-weight: 600; }
.panel-head .hint { font-size: 12px; }

.set-group { margin-top: 16px; }
.set-group:first-of-type { margin-top: 0; }

/* 状态：3 列 × 2 行，避免 6 列挤成一条 */
.stat-grid {
  display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px 20px;
}
.stat { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.stat em { font-style: normal; font-size: 11.5px; color: var(--ai-muted); }
.stat b {
  font-size: 13px; font-weight: 600; color: var(--ai-text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.stat-note { margin: 10px 0 0; }
.ok-text { color: var(--ai-ok); }
.bad-text { color: var(--ai-danger); }

/* 表单：固定两列，整行字段用 .full */
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px 18px; }
.field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
.field.full { grid-column: 1 / -1; }
.field.short { max-width: 260px; }
.field label { font-size: 12.5px; color: var(--ai-muted); }
.field .hint { line-height: 1.5; }
.with-btn { display: flex; gap: 8px; }
.with-btn input { flex: 1; min-width: 0; }
.key-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.checkbox { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ai-muted); white-space: nowrap; }
.inline-warn {
  margin: 2px 0 0; padding: 7px 10px; border-radius: 10px; font-size: 12px; line-height: 1.5;
  color: #8a5a00; background: rgba(255, 176, 32, .12); border: 1px solid rgba(255, 176, 32, .45);
}

/* 底部操作条：与上方字段用分隔线隔开，不再单独开销一张卡 */
.set-foot {
  display: flex; flex-wrap: wrap; align-items: center; gap: 10px;
  margin-top: 16px; padding-top: 14px; border-top: 1px solid var(--ai-border);
}
.foot-note { font-size: 12.5px; color: var(--ai-muted); }

/* 测试区 */
.card-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 4px; }
.card-head h3 { margin-bottom: 0; }
.test-list { margin-top: 8px; }
.test-row {
  display: grid; gap: 4px 12px; align-items: center; padding: 10px 0;
  border-top: 1px solid var(--ai-border);
  grid-template-columns: minmax(0, 1fr) auto;
  grid-template-areas: "head action" "detail detail";
}
.test-row:first-child { border-top: 0; padding-top: 2px; }
.test-main { grid-area: head; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.test-main b { font-size: 13px; font-weight: 500; }
.test-row > button { grid-area: action; }
.test-detail { grid-area: detail; margin: 0; font-size: 12px; color: var(--ai-muted); word-break: break-word; }
.test-foot { margin: 10px 0 0; }
.dim { color: var(--ai-muted); opacity: .85; }

.status-chip {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 4px 10px; border-radius: 999px; font-size: 12px;
  border: 1px solid var(--ai-border); background: #fff; color: var(--ai-muted);
}
.status-chip.sm { padding: 1px 8px; font-size: 11px; }
.status-chip.ok { border-color: color-mix(in srgb, var(--ai-ok) 45%, transparent); color: var(--ai-ok); }
.status-chip.bad { border-color: color-mix(in srgb, var(--ai-danger) 45%, transparent); color: var(--ai-danger); }
.status-chip.warn { border-color: color-mix(in srgb, #ffb020 55%, transparent); color: #9a6400; }
.status-chip.muted { opacity: .7; }

@media (max-width: 720px) {
  .form-grid { grid-template-columns: 1fr; }
  .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>
