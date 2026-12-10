<script setup>
/** 页面管理 —— /api/admin/pages 整表替换；公开渲染路由 /page/:slug */
import { computed, onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const rows = ref([])
const sel = ref(-1)
const state = ref('loading')
const note = ref('')
const busy = ref(false)
const dirty = ref(false)

const cur = computed(() => (sel.value >= 0 && sel.value < rows.value.length) ? rows.value[sel.value] : null)

const load = async () => {
  const r = await api('/api/admin/pages')
  if (r.ok) {
    rows.value = asList(r.data).map(p => ({ slug: p.slug || '', title: p.title || '', summary: p.summary || '', body: p.body || '', visible: p.visible !== false }))
    state.value = rows.value.length ? 'ok' : 'empty'
    sel.value = rows.value.length ? 0 : -1
    dirty.value = false
  } else state.value = 'error'
}

const addPage = () => { rows.value.push({ slug: '', title: '', summary: '', body: '', visible: true }); sel.value = rows.value.length - 1; dirty.value = true }
const removePage = i => { rows.value.splice(i, 1); sel.value = rows.value.length ? Math.min(sel.value, rows.value.length - 1) : -1; dirty.value = true }

const save = async () => {
  const items = rows.value.map(p => ({ slug: p.slug.trim(), title: p.title.trim(), summary: p.summary.trim(), body: p.body, visible: !!p.visible }))
  const seen = new Set()
  for (const [i, it] of items.entries()) {
    if (!/^[a-z0-9-]{1,64}$/.test(it.slug)) { note.value = `第 ${i + 1} 行：slug 仅小写字母/数字/连字符（1–64）。`; return }
    if (seen.has(it.slug)) { note.value = `第 ${i + 1} 行：slug 重复。`; return }
    seen.add(it.slug)
    if (!it.title || it.title.length > 120) { note.value = `第 ${i + 1} 行：标题需 1–120 字。`; return }
    if (it.summary.length > 300) { note.value = `第 ${i + 1} 行：摘要不超过 300 字。`; return }
    if (it.body.length > 50000) { note.value = `第 ${i + 1} 行：正文不超过 50000 字。`; return }
  }
  busy.value = true
  const r = await api('/api/admin/pages', { method: 'PUT', body: JSON.stringify({ items }) })
  busy.value = false
  if (!r.ok) { note.value = errOf(r.data, '保存失败'); return }
  note.value = `已保存 ${items.length} 个页面。`
  dirty.value = false
  load()
}

onMounted(load)
</script>

<template>
  <section class="space-page">
    <header class="sp-head">
      <div><h2>页面管理</h2><p class="hint">自定义公开页，地址 /page/slug；隐藏的页面公开接口不返回</p></div>
      <GlassButton plain :width="82" :height="30" :radius="10" @click="addPage">新建页面</GlassButton>
    </header>

    <DataState :state="state" empty-text="还没有自定义页面。" @retry="load">
      <div class="pg-grid">
        <ul class="rows pg-list">
          <li v-for="(p, i) in rows" :key="i" class="row pg-item" :class="{ on: i === sel }" @click="sel = i">
            <div class="row-main">
              <b>{{ p.title || '（未命名）' }}</b>
              <span class="hint">/page/{{ p.slug || '?' }}{{ p.visible ? '' : ' · 已隐藏' }}</span>
            </div>
            <div class="row-ops">
              <GlassButton class="pg-del" plain :width="44" :height="26" :radius="8" @click.stop="removePage(i)">删除</GlassButton>
            </div>
          </li>
        </ul>

        <form v-if="cur" class="card pg-edit" @submit.prevent="save">
          <div class="field-grid">
            <div class="field"><label for="pg-slug">slug</label>
              <input id="pg-slug" v-model="cur.slug" maxlength="64" placeholder="about-me" @input="dirty = true" /></div>
            <div class="field"><label for="pg-title">标题</label>
              <input id="pg-title" v-model="cur.title" maxlength="120" placeholder="页面标题" @input="dirty = true" /></div>
          </div>
          <div class="field"><label for="pg-summary">摘要</label>
            <input id="pg-summary" v-model="cur.summary" maxlength="300" placeholder="列表与页首展示的一句话" @input="dirty = true" /></div>
          <div class="field"><label for="pg-body">正文</label>
            <textarea id="pg-body" v-model="cur.body" maxlength="50000" rows="12" placeholder="纯文本，换行保留" @input="dirty = true"></textarea></div>
          <label class="pg-vis"><input type="checkbox" v-model="cur.visible" @change="dirty = true" /> 公开可见</label>
          <div class="set-foot">
            <GlassButton type="submit" :width="96" :height="32" :radius="10" :disabled="busy || !dirty">
              {{ busy ? '保存中…' : (dirty ? '保存' : '已保存') }}
            </GlassButton>
            <span class="hint">{{ note }}</span>
          </div>
        </form>
      </div>
    </DataState>
  </section>
</template>

<style scoped>
.pg-grid { display: grid; grid-template-columns: 320px 1fr; gap: 14px; align-items: start; }
.pg-list { display: flex; flex-direction: column; gap: 8px; }
.pg-item { cursor: pointer; }
.pg-item.on { border-color: rgba(255, 255, 255, 0.34); background: rgba(255, 255, 255, 0.08); }
.pg-edit { display: flex; flex-direction: column; gap: 10px; }
.pg-edit textarea {
  width: 100%; padding: 8px 10px; border-radius: 8px; font-size: 13px; line-height: 1.6;
  border: 1px solid rgba(255, 255, 255, 0.14); background: rgba(10, 14, 22, 0.35); color: #e2ecfa;
  font-family: inherit; resize: vertical;
}
.pg-edit textarea:focus, .pg-edit input:focus { outline: none; border-color: rgba(255, 255, 255, 0.32); }
.pg-vis { display: flex; align-items: center; gap: 6px; font-size: 13px; color: rgba(226, 236, 250, 0.82); }
@media (max-width: 1100px) { .pg-grid { grid-template-columns: 1fr; } }
</style>
