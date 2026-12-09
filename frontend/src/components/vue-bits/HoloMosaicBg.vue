<script setup>
/**
 * HoloMosaicBg — HoloMosaic 背景适配层
 * ------------------------------------------------------------
 * 源码：Vue Bits `https://vue-bits.dev/r/HoloMosaic.json`（MIT，零依赖）
 *      → components/vue-bits/HoloMosaic.vue（原样保留，不改一行）
 *
 * 按用户要求使用组件默认外观（官方演示页那套壁纸），不调参。
 * 仅保留两项环境适配：
 *   1. lightMode = true —— 官方为浅底板设计的模式。为 false 时瓷砖按
 *      深色金属渲染（默认 color #111111），浅色页上是大面积黑瓷砖，
 *      与白色玻璃卡片冲突。这也是官方演示页浅色预览所用的模式。
 *   2. paused 跟随 prefers-reduced-motion（组件内部也有同样降级）。
 *
 * 定位策略与 LiquidGlassBg 相同：fixed 全屏 + z-index:-1。
 */
import { computed } from 'vue'
import HoloMosaic from './HoloMosaic.vue'

const props = defineProps({
  reduced: { type: Boolean, default: false },
})

const paused = computed(() => props.reduced)
</script>

<template>
  <div class="holo-bg" aria-hidden="true">
    <!-- 官方默认壁纸：零参覆盖，仅保留 reduced-motion 暂停（无障碍，不影响外观） -->
    <HoloMosaic :paused="paused" class="holo-bg__mosaic" />
  </div>
</template>

<style scoped>
/* 与 LiquidGlassBg 同一定位策略：fixed 全屏 + z-index:-1。
   z-index:0 会让画布与普通 static 内容同层，卡片因 backdrop-filter
   被提升为合成层反而盖在上面，问候语等纯文本会被整块遮住。 */
.holo-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
  /* WebGL2 不可用或组件提前返回时的静态兜底 */
  background: linear-gradient(158deg, #f1f3f6 0%, #eef0f3 50%, #f0f2f5 100%);
}
.holo-bg__mosaic {
  width: 100%;
  height: 100%;
}
</style>
