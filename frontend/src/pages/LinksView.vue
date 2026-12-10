<script setup>
/** LinksView —— 公开友链页（/links），数据 /api/public/links */
import { onMounted, ref } from 'vue'

const links = ref([])
const state = ref('loading')

onMounted(async () => {
  try {
    const r = await fetch('/api/public/links')
    if (!r.ok) throw new Error('http')
    const d = await r.json()
    links.value = Array.isArray(d) ? d : []
    state.value = links.value.length ? 'ok' : 'empty'
  } catch { state.value = 'error' }
})
</script>

<template>
  <main class="page-main">
    <header class="page-head">
      <p class="section-kicker">Links / 06</p>
      <h1>友情链接</h1>
      <p class="page-desc">值得停留的站点，按站长排序。</p>
    </header>
    <p v-if="state === 'loading'" class="page-desc">加载中…</p>
    <p v-else-if="state === 'empty'" class="page-desc">还没有友链。</p>
    <p v-else-if="state === 'error'" class="page-desc">加载失败，请稍后再试。</p>
    <ul v-else class="links-grid">
      <li v-for="l in links" :key="l.url" class="link-card">
        <a :href="l.url" target="_blank" rel="noopener noreferrer">
          <b>{{ l.name }}</b>
          <span>{{ l.desc || l.url }}</span>
        </a>
      </li>
    </ul>
  </main>
</template>

<style scoped>
.links-grid {
  list-style: none; margin: 24px 0 0; padding: 0;
  display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px;
}
.link-card a {
  display: flex; flex-direction: column; gap: 6px; height: 100%;
  padding: 16px 18px; border-radius: 14px; text-decoration: none;
  border: 1px solid rgba(15, 23, 42, 0.10);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.72), rgba(255, 255, 255, 0.46));
  backdrop-filter: blur(10px) saturate(1.2);
  box-shadow: 0 10px 24px -18px rgba(15, 23, 42, 0.35);
  transition: transform 0.2s ease, box-shadow 0.2s ease;
}
.link-card a:hover { transform: translateY(-2px); box-shadow: 0 16px 30px -18px rgba(15, 23, 42, 0.45); }
.link-card b { font-size: 15px; color: #1e293b; }
.link-card span { font-size: 13px; color: #64748b; line-height: 1.5; }
</style>
