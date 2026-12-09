<script setup>
/**
 * PixelSnowBg — PixelSnow 背景适配层
 * ------------------------------------------------------------
 * 源码：Vue Bits `https://vue-bits.dev/backgrounds/pixel-snow`（MIT，零依赖 WebGL2）
 *      → components/vue-bits/PixelSnow.vue（原样保留，不改一行）
 *
 * 定位策略与 HoloMosaicBg 相同：fixed 全屏 + z-index:-1，
 * 保证画布不与普通 static 内容同层，玻璃卡片（backdrop-filter
 * 合成层）正常压在上面，文字不被整块遮住。
 */
import { computed } from 'vue'
import PixelSnow from './PixelSnow.vue'

const props = defineProps({
  reduced: { type: Boolean, default: false },
})

/* 组件内部自带 prefers-reduced-motion 降级（冻结动画、跳过 intro），
   这里同步传 paused 是为了让行为在 reducedMotion 状态变化时即时生效。 */
const paused = computed(() => props.reduced)
</script>

<template>
  <div class="pixel-snow-bg" aria-hidden="true">
    <!-- 全默认参数（官方）：color=#ffffff、density=0.5、opacity=1、lightMode=false -->
    <PixelSnow :paused="paused" class="pixel-snow-bg__layer" />
  </div>
</template>

<style scoped>
/* 与 HoloMosaicBg 同一定位策略：fixed 全屏 + z-index:-1。
   pointer-events 关闭，鼠标交互由组件内部 window 级监听接管。
   背景兜底为深色：默认参数下雪花是白色，浅灰底会看不见。 */
.pixel-snow-bg {
  position: fixed;
  inset: 0;
  z-index: -1;
  overflow: hidden;
  pointer-events: none;
  /* WebGL2 不可用时的静态兜底：深色底，与默认白色雪花保持一致 */
  background: linear-gradient(158deg, #171a21 0%, #14161c 50%, #181a20 100%);
}
.pixel-snow-bg__layer {
  width: 100%;
  height: 100%;
}
</style>