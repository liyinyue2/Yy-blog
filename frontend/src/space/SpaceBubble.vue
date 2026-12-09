<script setup>
/**
 * Bubble UI（ReactDrops soap-bubble）展示页。
 *
 * 组件实现是 React（共享 WebGL 上下文 / 背板捕获 / 菜单与滑块的 React 状态），
 * 未重写为 Vue：本页只负责创建 React root 并在卸载时销毁，原注册表文件保持原样。
 * 主题、材质与光照配置在 SoapBubbleDemo.jsx 中按宿主 data-theme 选择。
 */
import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { onBeforeUnmount, onMounted, ref } from 'vue'
import SoapBubbleDemo from '../react/SoapBubbleDemo.jsx'

const host = ref(null)
let root = null

onMounted(() => {
  root = createRoot(host.value)
  root.render(createElement(SoapBubbleDemo))
})

onBeforeUnmount(() => {
  root?.unmount()
  root = null
})
</script>

<template>
  <section class="bubble-page">
    <div ref="host" class="bubble-host"></div>
  </section>
</template>

<style scoped>
.bubble-page {
  display: flex;
  justify-content: center;
  padding: 8px 0 20px;
}
.bubble-host {
  width: min(100%, 760px);
  min-height: calc(100vh - 170px);
  border-radius: var(--r-xl);
  overflow: hidden;
  box-shadow: 0 26px 70px -30px rgba(3, 8, 20, .55);
}
.bubble-host :deep(.soap-bubble-demo) {
  min-height: calc(100vh - 170px);
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: clamp(24px, 5vw, 64px);
  box-sizing: border-box;
}
.bubble-host :deep(.soap-bubble-demo > div) {
  width: min(100%, 460px);
  margin: 0 auto;
}
/* 深色主题下浏览器会给 input 填一层浅色底，盖掉气泡材质；强制透明并继承文字色 */
.bubble-host :deep(.soap-bubble-search-input) {
  background: transparent !important;
  border: 0 !important;
  box-shadow: none !important;
  color: inherit !important;
  -webkit-text-fill-color: currentColor;
}
@media (max-width: 720px) {
  .bubble-host,
  .bubble-host :deep(.soap-bubble-demo) {
    min-height: calc(100vh - 140px);
  }
}
</style>
