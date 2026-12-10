<script setup>
/** 友链管理 —— /api/admin/links 整表替换（后端 links/service 存 settings.friend_links，无独立表） */
import { onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const rows = ref([])
const state = ref('loading')
const note = ref('')
const busy = ref(false)
const dirty = ref(false)

const load = async () => {
  const r = await api('/api/admin/links')
  if (r.ok) {
    rows.value = asList(r.data).map(x => ({ name: x.name || '', url: x.url || '', desc: x.desc || '' }))
    state.value = rows.value.length ? 'ok' : 'empty'
    dirty.value = false
  } else state.value = 'error'
}

const addRow = () => { rows.value.push({ name: '', url: '', desc: '' }); dirty.value = true }
const removeRow = i => { rows.value.splice(i, 1); dirty.value = true }
const move = (i, d) => {
  const j = i + d
  if (j < 0 || j >= rows.value.length) return
  const [it] = rows.value.splice(i, 1)
  rows.value.splice(j, 0, it)
  dirty.value = true
}

const save = async () => {
  const items = rows.value.map(r => ({ name: r.name.trim(), url: r.url.trim(), desc: r.desc.trim() }))
  for (const [i, it] of items.entries()) {
    if (!it.name || it.name.length > 40) { note.value = `第 ${i + 1} 行：名称需 1–40 字。`; return }
    if (!/^https?:\/\//i.test(it.url) || it.url.length > 300) { note.value = `第 ${i + 1} 行：地址需以 http(s):// 开头且不超过 300 字。`; return }
    if (it.desc.length > 120) { note.value = `第 ${i + 1} 行：简介不超过 120 字。`; return }
  }
  busy.value = true
  const r = await api('/api/admin/links', { method: 'PUT', body: JSON.stringify({ items }) })
  busy.value = false
  if (!r.ok) { note.value = errOf(r.data, '保存失败'); return }
  note.value = `已保存 ${items.length} 条友链。`
  dirty.value = false
  load()
}

onMounted(load)
</script>

<template>
  <section class="space-page">
    <header class="sp-head">
      <div><h2>友链管理</h2><p class="hint">公开页 /links 展示；整表保存，顺序即展示顺序</p></div>
      <GlassButton plain :width="72" :height="30" :radius="10" @click="addRow">添加一行</GlassButton>
    </header>

    <DataState :state="state" empty-text="还没有友链，点「添加一行」开始。" @retry="load">
      <ul class="rows lk-rows">
        <li v-for="(row, i) in rows" :key="i" class="row lk-row">
          <div class="lk-fields">
            <input v-model="row.name" maxlength="40" placeholder="名称" @input="dirty = true" />
            <input v-model="row.url" maxlength="300" placeholder="https://…" @input="dirty = true" />
            <input v-model="row.desc" maxlength="120" placeholder="一句话简介" @input="dirty = true" />
          </div>
          <div class="row-ops">
            <GlassButton plain :width="30" :height="26" :radius="8" :disabled="i === 0" @click="move(i, -1)">↑</GlassButton>
            <GlassButton plain :width="30" :height="26" :radius="8" :disabled="i === rows.length - 1" @click="move(i, 1)">↓</GlassButton>
            <GlassButton class="lk-del" plain :width="44" :height="26" :radius="8" @click="removeRow(i)">删除</GlassButton>
          </div>
        </li>
      </ul>
      <div class="set-foot">
        <GlassButton :width="96" :height="32" :radius="10" :disabled="busy || !dirty" @click="save">
          {{ busy ? '保存中…' : (dirty ? '保存' : '已保存') }}
        </GlassButton>
        <span class="hint">{{ note }}</span>
      </div>
    </DataState>
  </section>
</template>

<style scoped>
.lk-rows { display: flex; flex-direction: column; gap: 10px; }
.lk-row { align-items: flex-start; gap: 10px; }
.lk-fields { flex: 1; display: grid; grid-template-columns: 1fr 1.4fr 1.4fr; gap: 8px; }
.lk-fields input {
  width: 100%; padding: 7px 10px; border-radius: 8px; font-size: 13px;
  border: 1px solid rgba(255, 255, 255, 0.14); background: rgba(10, 14, 22, 0.35); color: #e2ecfa;
}
.lk-fields input:focus { outline: none; border-color: rgba(255, 255, 255, 0.32); }
.lk-row .row-ops { flex: none; display: flex; gap: 6px; padding-top: 3px; }
@media (max-width: 900px) { .lk-fields { grid-template-columns: 1fr; } }
</style>
