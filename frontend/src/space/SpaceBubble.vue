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

let prevTheme = null

onMounted(() => {
  // 演示岛的主题跟随 html[data-theme]；/space 恒为深色玻璃面，进入本页临时挂 dark，
  // 离开时恢复原值，避免把公开面的主题选择带跑。
  prevTheme = document.documentElement.getAttribute('data-theme')
  document.documentElement.setAttribute('data-theme', 'dark')
  root = createRoot(host.value)
  root.render(createElement(SoapBubbleDemo))
})

onBeforeUnmount(() => {
  root?.unmount()
  root = null
  if (prevTheme === null) document.documentElement.removeAttribute('data-theme')
  else document.documentElement.setAttribute('data-theme', prevTheme)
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
  /* 演示岛内联浅色/深色底改为透明：让 /space 的雪景玻璃背透出来，去掉白板岛观感 */
  background: transparent !important;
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
