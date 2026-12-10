<script setup>
/**
 * SpaceMedia —— 媒体资源库（S3 增量 3）：云盘图片资产的缩略图画廊。
 * 缩略图走 /api/cloud/thumb/:id（Bearer 鉴权，<img> 带不了头 → blob + objectURL）。
 * 上传/下载/收藏/删除全部复用云盘既有端点，本页面只做"媒体视图"。
 */
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { api, asList, errOf, accessToken } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import { confirmAsk } from '../composables/useConfirm'

const files = ref([])
const thumbs = ref({})          // id -> objectURL
const state = ref('loading')
const busy = ref(false)
const note = ref('')
const fileInput = ref(null)
const pickClick = () => fileInput.value?.click()

const fmtSize = n => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB'
  : n >= 1024 ? (n / 1024).toFixed(1) + ' KB' : (n || 0) + ' B'
const fmtDate = s => (s || '').slice(0, 16)

const isImage = f => (f.mime || '').startsWith('image/')

const revokeAll = () => {
  Object.values(thumbs.value).forEach(u => URL.revokeObjectURL(u))
  thumbs.value = {}
}

const grabThumb = async f => {
  try {
    const res = await fetch('/api/cloud/thumb/' + f.id, {
      headers: { Authorization: 'Bearer ' + accessToken() }
    })
    if (!res.ok) return
    const url = URL.createObjectURL(await res.blob())
    thumbs.value = { ...thumbs.value, [f.id]: url }
  } catch { /* 缩略图失败不阻塞列表 */ }
}

const load = async () => {
  state.value = 'loading'
  const r = await api('/api/cloud/files?limit=100')
  if (!r.ok) { state.value = 'error'; return }
  files.value = asList(r.data).filter(isImage)
  state.value = files.value.length ? 'ok' : 'empty'
  files.value.forEach(grabThumb)
}

const upload = async e => {
  const f = e.target.files && e.target.files[0]
  e.target.value = ''
  if (!f) return
  busy.value = true; note.value = '上传中：' + f.name
  const fd = new FormData()
  fd.append('file', f)
  const r = await api('/api/admin/cloud/upload', { method: 'POST', body: fd })
  note.value = r.ok ? '已上传：' + f.name : errOf(r.data, '上传失败')
  busy.value = false
  load()
}

const star = async f => {
  await api('/api/admin/cloud/files/' + f.id, { method: 'PATCH', body: JSON.stringify({ is_starred: !f.is_starred }) })
  load()
}

const download = async f => {
  note.value = '准备下载…'
  const res = await fetch('/api/cloud/download/' + f.id, { headers: { Authorization: 'Bearer ' + accessToken() } })
  if (!res.ok) { note.value = errOf(await res.json().catch(() => ({})), '下载失败'); return }
  const cd = res.headers.get('content-disposition') || ''
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  const name = m ? decodeURIComponent(m[1]) : f.original_name
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url; a.download = name; a.click()
  URL.revokeObjectURL(url)
  note.value = '已下载：' + name
}

const remove = async f => {
  const ok = await confirmAsk('删除 ' + f.original_name + '？磁盘文件与元数据一并删除，不可恢复。')
  if (!ok) return
  const r = await api('/api/admin/cloud/files/' + f.id, { method: 'DELETE' })
  note.value = r.ok ? '已删除：' + f.original_name : errOf(r.data, '删除失败')
  load()
}

onMounted(load)
onBeforeUnmount(revokeAll)
</script>

<template>
  <section class="space-page media-page">
    <header class="md-head">
      <div>
        <h2>媒体资源</h2>
        <p class="md-sub">云盘中的图片资产画廊；缩略图按需生成并缓存，原文件仍受鉴权保护。</p>
      </div>
      <GlassButton :width="108" :height="34" :radius="10" @click="pickClick">{{ busy ? '上传中…' : '上传图片' }}</GlassButton>
      <input ref="fileInput" type="file" accept="image/*" hidden @change="upload" />
    </header>

    <DataState :state="state" empty-text="云盘里还没有图片，点「上传图片」开始。">
      <div class="md-grid">
        <article v-for="f in files" :key="f.id" class="md-tile">
          <div class="md-thumb">
            <img v-if="thumbs[f.id]" :src="thumbs[f.id]" :alt="f.original_name" loading="lazy" />
            <span v-else class="md-thumb-ph">…</span>
          </div>
          <div class="md-meta">
            <strong :title="f.original_name">{{ f.original_name }}</strong>
            <span>{{ fmtSize(f.size) }} · {{ fmtDate(f.created_at) }}</span>
          </div>
          <div class="md-acts">
            <button type="button" class="md-act" :class="{ on: f.is_starred }" @click="star(f)">{{ f.is_starred ? '已藏' : '藏' }}</button>
            <button type="button" class="md-act" @click="download(f)">下载</button>
            <button type="button" class="md-act del" @click="remove(f)">删</button>
          </div>
        </article>
      </div>
    </DataState>
    <p v-if="note" class="md-note">{{ note }}</p>
  </section>
</template>

<style scoped>
.media-page { padding: 18px 20px; }
.md-head { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 14px; }
.md-head h2 { margin: 0; font-size: 20px; }
.md-sub { margin: 4px 0 0; font-size: 12.5px; color: rgba(226, 236, 250, 0.62); }
.md-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; }
.md-tile { display: flex; flex-direction: column; gap: 8px; padding: 8px; border-radius: 12px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0.03));
  border: 1px solid rgba(255, 255, 255, 0.10); }
.md-thumb { position: relative; aspect-ratio: 4 / 3; border-radius: 8px; overflow: hidden;
  background: rgba(10, 14, 24, 0.5); display: flex; align-items: center; justify-content: center; }
.md-thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.md-thumb-ph { color: rgba(226, 236, 250, 0.4); font-size: 14px; }
.md-meta { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.md-meta strong { font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.md-meta span { font-size: 11.5px; color: rgba(226, 236, 250, 0.55); }
.md-acts { display: flex; gap: 6px; }
.md-act { flex: 1; padding: 5px 0; font-size: 12px; border-radius: 8px; cursor: pointer;
  color: rgba(226, 236, 250, 0.82); background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.12); }
.md-act:hover { background: rgba(255, 255, 255, 0.14); }
.md-act.on { color: #1c2434; background: rgba(255, 255, 255, 0.82); }
.md-act.del { color: #fca5a5; background: rgba(255, 92, 92, 0.08); }
.md-act.del:hover { background: rgba(255, 92, 92, 0.16); }
.md-note { margin: 12px 0 0; font-size: 12.5px; color: rgba(226, 236, 250, 0.7); }
</style>
