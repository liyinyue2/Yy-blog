<script setup>
/** 知识库 —— 私人笔记（/api/workspace/notes，富文本入库前服务端清洗） */
import { ref, onMounted } from 'vue'
import { api, asList, errOf } from '../api/client'
import { confirmAsk } from '../composables/useConfirm'
import { fileToBase64, ACCEPT_DOCS, itemError } from '../utils/docImport'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const fileInput = ref(null)
const pickClick = () => fileInput.value?.click()

const notes = ref([])
const total = ref(0)
const q = ref('')
const editing = ref(null)      // null=新建，数字=编辑中的 id
const form = ref({ title: '', content: '' })
const note = ref('')
const loading = ref(true)
const importing = ref(false)
const importResult = ref(null)

const load = async () => {
  const r = await api('/api/workspace/notes?limit=50')
  if (r.ok) { notes.value = asList(r.data); total.value = r.data.total || 0 }
  loading.value = false
}
const open = n => {
  editing.value = n ? n.id : 'new'
  form.value = { title: n ? n.title : '', content: n ? n.content : '' }
  note.value = ''
}
const close = () => { editing.value = null; form.value = { title: '', content: '' } }
const save = async () => {
  if (!form.value.title.trim() && !form.value.content.trim()) { note.value = '标题或内容至少填一项。'; return }
  const body = JSON.stringify({ title: form.value.title.trim(), content: form.value.content })
  const r = editing.value === 'new'
    ? await api('/api/workspace/notes', { method: 'POST', body })
    : await api('/api/workspace/notes/' + editing.value, { method: 'PUT', body })
  note.value = r.ok ? '已保存。' : errOf(r.data, '保存失败')
  if (r.ok) { close(); load() }
}
const del = async n => {
  if (!(await confirmAsk({
    title: '删除笔记', text: '删除后不可恢复。', detail: n.title || '(无标题)', ok: '删除',
  }))) return
  await api('/api/workspace/notes/' + n.id, { method: 'DELETE' })
  close()
  load()
}
/* ---------- 批量导入为笔记 ---------- */
const pickFiles = async e => {
  const files = Array.from(e.target.files || [])
  e.target.value = ''
  if (!files.length) return
  importing.value = true
  note.value = ''
  importResult.value = null
  try {
    const payload = []
    for (const f of files) {
      try {
        payload.push({ filename: f.name, data: await fileToBase64(f) })
      } catch {
        payload.push({ filename: f.name, error: '文件读取失败' })
      }
    }
    const readable = payload.filter(p => p.data)
    const r = readable.length
      ? await api('/api/workspace/notes/import', {
          method: 'POST', body: JSON.stringify({ files: readable }),
        })
      : null
    const failures = payload.filter(p => p.error).map(p => ({ filename: p.filename, error: p.error }))
    if (r && r.ok) {
      const results = [...(r.data.results || []), ...failures]
      importResult.value = results
      const created = r.data.created || 0
      const failed = (r.data.failed || 0) + failures.length
      note.value = `批量导入完成：成功 ${created} 条，失败 ${failed} 条。`
      if (created) await load()
    } else {
      importResult.value = failures
      note.value = failures.length ? '批量导入失败。' : errOf(r?.data, '批量导入失败')
    }
  } finally {
    importing.value = false
  }
}

const shown = () => {
  const k = q.value.trim().toLowerCase()
  if (!k) return notes.value
  return notes.value.filter(n => `${n.title} ${n.content}`.toLowerCase().includes(k))
}
onMounted(load)
</script>

<template>
  <section class="space-page">
    <header class="sp-head">
      <div><h2>知识库</h2><p class="hint">共 {{ total }} 条私人笔记，仅自己可见。</p></div>
      <div class="row">
        <GlassButton class="note-import" :width="104" :height="34" :radius="11"
                     :disabled="importing" @click="pickClick">
          {{ importing ? '导入中…' : '批量导入文件' }}
        </GlassButton>
        <input ref="fileInput" type="file" :accept="ACCEPT_DOCS" multiple hidden :disabled="importing" @change="pickFiles" />
        <GlassButton class="note-new" :width="88" :height="34" :radius="11" @click="open(null)">新建笔记</GlassButton>
      </div>
    </header>

    <p v-if="note" class="hint import-note">{{ note }}</p>
    <div v-if="importResult" class="card import-result">
      <b>导入明细</b>
      <ul>
        <li v-for="(r, i) in importResult" :key="i" :class="{ bad: !r.ok }">
          {{ r.filename }} — {{ r.ok ? `已创建 #${r.id} ${r.title}` : itemError(r) }}
        </li>
      </ul>
      <GlassButton class="import-close" :width="64" :height="30" :radius="10" @click="importResult = null">收起</GlassButton>
    </div>

    <div class="notes-layout" :class="{ editing: !!editing, empty: !shown().length && !editing }">
      <div class="notes-side">
        <input v-model="q" type="search" placeholder="搜索标题或内容…" />
        <ul class="notes-list">
          <li v-for="n in shown()" :key="n.id" :class="{ on: editing === n.id }" @click="open(n)">
            <b>{{ n.title || '(无标题)' }}</b>
            <span>{{ (n.updated_at || '').slice(0, 16).replace('T', ' ') }}</span>
          </li>
          <li v-if="!shown().length && !loading" class="notes-empty">
            <span class="ne-ico" aria-hidden="true">✎</span>
            <b>还没有笔记</b>
            <span>点右上角「新建笔记」，或用「批量导入文件」导入 Word / PDF。</span>
          </li>
        </ul>
      </div>

      <div v-if="editing" class="card notes-edit">
        <input v-model="form.title" placeholder="标题" maxlength="200" />
        <textarea v-model="form.content" placeholder="支持 Markdown 原文或 HTML；保存时服务端会做白名单清洗。" rows="18"></textarea>
        <div class="row">
          <GlassButton class="note-save" :width="72" :height="34" :radius="11" @click="save">保存</GlassButton>
          <GlassButton class="note-collapse" :width="64" :height="34" :radius="11" @click="close">收起</GlassButton>
          <GlassButton v-if="editing !== 'new'" class="note-del" plain :width="64" :height="34" :radius="11"
                       @click="del({ id: editing, title: form.title })">删除</GlassButton>
          <span class="hint">{{ note }}</span>
        </div>
      </div>
      <p v-else-if="shown().length" class="hint pick">从左侧选一条笔记，或点「新建笔记」。</p>
    </div>
  </section>
</template>

<style scoped>
/* vue-bits GlassSurface 迁移（2026-12-08）：原 .g-btn / .g-btn--primary /
   .danger 配方随类名消失，玻璃外观由组件承担；scoped 只补墨色与对齐 */
.import-close { align-self: flex-start; }
.note-import :deep(.gs-btn),
.note-new :deep(.gs-btn),
.note-save :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
.note-del :deep(.gs-btn) { color: #fca5a5; }
</style>
