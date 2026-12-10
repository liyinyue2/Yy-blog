<script setup>
/** PageView —— 公开自定义页渲染（/page/:slug），数据 /api/public/pages/{slug} */
import { onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const page = ref(null)
const state = ref('loading')

const load = async slug => {
  state.value = 'loading'
  try {
    const r = await fetch('/api/public/pages/' + encodeURIComponent(slug))
    if (r.status === 404) { page.value = null; state.value = 'missing'; return }
    if (!r.ok) throw new Error('http')
    page.value = await r.json()
    state.value = 'ok'
  } catch { state.value = 'error' }
}

onMounted(() => load(route.params.slug))
watch(() => route.params.slug, s => { if (s) load(s) })
</script>

<template>
  <main class="page-main">
    <p v-if="state === 'loading'" class="page-desc">加载中…</p>
    <p v-else-if="state === 'missing'" class="page-desc">页面不存在或已隐藏。</p>
    <p v-else-if="state === 'error'" class="page-desc">加载失败，请稍后再试。</p>
    <template v-else>
      <header class="page-head">
        <p class="section-kicker">Page</p>
        <h1>{{ page.title }}</h1>
        <p v-if="page.summary" class="page-desc">{{ page.summary }}</p>
      </header>
      <article class="article-card page-body">{{ page.body }}</article>
    </template>
  </main>
</template>

<style scoped>
.page-body { white-space: pre-wrap; line-height: 1.8; }
</style>
