<script setup>
/**
 * 记忆管理：列表（待确认 / 已生效 / 已忽略）+ 编辑 + 删除 + 手动新增
 *
 * 语义边界：
 * - 「待确认」是模型提的候选，**还没进提示词**；这里也能确认/忽略，
 *   和在对话里点确认卡是同一件事（同一个接口）。
 * - 「删除」是硬删：记忆是用户自己写下的偏好，删掉就该彻底消失。
 *   想留痕用「忽略」（rejected），它不会被注入、但可追溯。
 */
import { computed, onMounted, ref } from 'vue'
import { api, errOf } from '../api/client'

const emit = defineEmits(['close', 'changed'])

const FILTERS = [
  { key: '', label: '全部' },
  { key: 'pending', label: '待确认' },
  { key: 'active', label: '已生效' },
  { key: 'rejected', label: '已忽略' },
]
const KIND_LABEL = { nickname: '称呼', style: '交流风格', plan_pref: '做事偏好', note: '其他' }
const KIND_OPTIONS = Object.keys(KIND_LABEL)

const status = ref('')
const items = ref([])
const loading = ref(false)
const error = ref('')
const busy = ref(0)
const editing = ref(0)
const draft = ref('')
const adding = ref(false)
const newKind = ref('note')
const newText = ref('')

const list = computed(() => items.value)

const load = async () => {
  loading.value = true
  error.value = ''
  const q = status.value ? `?status=${status.value}` : ''
  const r = await api('/api/assistant/memories' + q)
  loading.value = false
  if (!r.ok) { error.value = errOf(r.data, '读取失败'); return }
  items.value = r.data.items || []
}

const act = async (item, action) => {
  busy.value = item.id
  const r = await api(`/api/assistant/memories/${item.id}/${action}`, { method: 'POST' })
  busy.value = 0
  if (!r.ok) { error.value = errOf(r.data, '操作失败'); return }
  await load()
  emit('changed')
}

const remove = async item => {
  busy.value = item.id
  const r = await api(`/api/assistant/memories/${item.id}`, { method: 'DELETE' })
  busy.value = 0
  if (!r.ok) { error.value = errOf(r.data, '删除失败'); return }
  await load()
  emit('changed')
}

const startEdit = item => {
  editing.value = item.id
  draft.value = item.content
}
const saveEdit = async item => {
  busy.value = item.id
  const r = await api(`/api/assistant/memories/${item.id}`, {
    method: 'PUT', body: JSON.stringify({ content: draft.value }),
  })
  busy.value = 0
  if (!r.ok) { error.value = errOf(r.data, '保存失败'); return }
  editing.value = 0
  draft.value = ''
  await load()
  emit('changed')
}

const add = async () => {
  if (!newText.value.trim()) return
  busy.value = -1
  error.value = ''
  const r = await api('/api/assistant/memories', {
    method: 'POST', body: JSON.stringify({ kind: newKind.value, content: newText.value.trim() }),
  })
  busy.value = 0
  if (!r.ok) { error.value = errOf(r.data, '保存失败'); return }
  adding.value = false
  newText.value = ''
  await load()
  emit('changed')
}

onMounted(load)
</script>

<template>
  <div class="as-mem">
    <header class="as-head">
      <div>
        <h3>记忆</h3>
        <p class="as-sub">只有你确认过的才会被助手使用</p>
      </div>
      <div class="as-head-ops">
        <button type="button" class="as-mini" @click="adding = !adding">新增</button>
        <button type="button" class="as-icon" title="关闭" @click="emit('close')">×</button>
      </div>
    </header>

    <div class="as-tabs">
      <button v-for="f in FILTERS" :key="f.key" type="button" :class="{ on: status === f.key }"
              @click="status = f.key; load()">{{ f.label }}</button>
    </div>

    <div class="as-body">
      <div v-if="adding" class="as-add">
        <select v-model="newKind">
          <option v-for="k in KIND_OPTIONS" :key="k" :value="k">{{ KIND_LABEL[k] }}</option>
        </select>
        <input v-model="newText" maxlength="200" placeholder="例如：以后叫我阿远" @keydown.enter="add" />
        <button type="button" class="as-mini primary" :disabled="busy === -1" @click="add">保存</button>
      </div>

      <p v-if="error" class="as-error">{{ error }}</p>
      <p v-if="loading" class="as-hint">读…</p>
      <p v-else-if="!list.length" class="as-hint">
        还没有记忆。你可以在对话里说「记住…」，助手会先提候选、等你确认。
      </p>

      <ul class="as-list">
        <li v-for="it in list" :key="it.id" :class="'is-' + it.status">
          <div class="as-item-head">
            <span class="as-kind">{{ KIND_LABEL[it.kind] || it.kind }}</span>
            <span class="as-state">{{ it.status === 'active' ? '已生效'
              : it.status === 'pending' ? '待确认' : '已忽略' }}</span>
          </div>
          <template v-if="editing === it.id">
            <input v-model="draft" maxlength="200" class="as-edit" @keydown.enter="saveEdit(it)" />
            <div class="as-item-ops">
              <button type="button" class="as-mini" @click="editing = 0">取消</button>
              <button type="button" class="as-mini primary" @click="saveEdit(it)">保存</button>
            </div>
          </template>
          <template v-else>
            <p class="as-content">{{ it.content }}</p>
            <div class="as-item-ops">
              <button v-if="it.status === 'pending'" type="button" class="as-mini primary"
                      :disabled="busy === it.id" @click="act(it, 'confirm')">记住</button>
              <button v-if="it.status === 'pending'" type="button" class="as-mini"
                      :disabled="busy === it.id" @click="act(it, 'reject')">忽略</button>
              <button v-if="it.status !== 'active'" type="button" class="as-mini"
                      :disabled="busy === it.id" @click="act(it, 'confirm')">启用</button>
              <button type="button" class="as-mini" @click="startEdit(it)">编辑</button>
              <button type="button" class="as-mini danger" :disabled="busy === it.id"
                      @click="remove(it)">删除</button>
            </div>
          </template>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.as-mem { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.as-head {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 10px;
  padding: 12px 14px 10px; border-bottom: 1px solid var(--hairline);
}
.as-head h3 { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--ink); }
.as-sub { margin: 3px 0 0; font-size: 10.5px; color: var(--ink-3); }
.as-head-ops { display: flex; align-items: center; gap: 6px; }
.as-icon {
  width: 22px; height: 22px; border: 1px solid transparent; border-radius: 7px;
  background: none; color: var(--ink-3); font-size: 15px; line-height: 1; cursor: pointer;
}
.as-icon:hover { background: var(--gbtn-bg-soft); border-color: var(--hairline); }

.as-tabs { display: flex; gap: 5px; padding: 9px 14px 0; flex-wrap: wrap; }
.as-tabs button {
  padding: 4px 11px; border: 1px solid var(--hairline); border-radius: 999px;
  background: var(--gbtn-bg); color: var(--ink-3); font-size: 11px; cursor: pointer;
}
.as-tabs button.on { border-color: var(--accent); color: var(--accent); background: var(--gbtn-tint-accent); }

.as-body { flex: 1; min-height: 0; overflow-y: auto; padding: 10px 14px 14px; }
.as-add { display: flex; gap: 6px; margin-bottom: 10px; }
.as-add select, .as-add input, .as-edit {
  padding: 5px 8px; border: 1px solid var(--hairline); border-radius: 8px;
  background: var(--glass-bg-strong); color: var(--ink); font-size: 12px; min-width: 0;
}
.as-add input, .as-edit { flex: 1; }

.as-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.as-list li {
  padding: 9px 11px; border: 1px solid var(--hairline); border-radius: 10px;
  background: color-mix(in srgb, var(--ink) 4%, transparent);
}
.as-list li.is-pending { border-color: color-mix(in srgb, var(--accent) 40%, var(--hairline)); }
.as-list li.is-rejected { opacity: .62; }
.as-item-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.as-kind { font-size: 10.5px; color: var(--ink-3); }
.as-state { font-size: 10px; color: var(--ink-3); }
.as-content { margin: 4px 0 6px; font-size: 12.5px; line-height: 1.6; color: var(--ink); word-break: break-word; }
.as-item-ops { display: flex; gap: 6px; flex-wrap: wrap; }
.as-mini {
  padding: 3px 10px; border: 1px solid var(--hairline); border-radius: 8px;
  background: var(--gbtn-bg); color: var(--ink-3); font-size: 11px; cursor: pointer;
}
.as-mini:hover { background: var(--gbtn-bg-hover); color: var(--ink); }
.as-mini.primary { border-color: var(--accent); color: var(--accent); background: var(--gbtn-tint-accent); }
.as-mini.danger { color: var(--danger); border-color: color-mix(in srgb, var(--danger) 35%, var(--hairline)); }
.as-mini:disabled { opacity: .5; cursor: not-allowed; }
.as-hint { margin: 8px 0; font-size: 11px; line-height: 1.6; color: var(--ink-3); }
.as-error {
  margin: 0 0 8px; padding: 6px 9px; border-radius: 8px; font-size: 11px; color: var(--danger);
  background: color-mix(in srgb, var(--danger) 10%, transparent);
  border: 1px solid color-mix(in srgb, var(--danger) 35%, var(--hairline));
}
</style>
