import { ref } from 'vue'

/* 2026-12-09 全局玻璃折射开关（用户裁决：开=全局开、关=全局关，不做滚动隐藏）。
   /space 界面设置（SpaceAppearance.vue）读写 localStorage.refraction；
   GlassSurface.vue 全局读取：关时所有玻璃面（首页便当格、GlassCard 卡片、抽屉）走磨砂 fallback。 */
const KEY = 'refraction'

function read() {
  try {
    return localStorage.getItem(KEY) !== 'off'
  } catch {
    return true
  }
}

export const refractOn = ref(read())

export function setRefract(on) {
  refractOn.value = on
  try {
    localStorage.setItem(KEY, on ? 'on' : 'off')
  } catch {
    /* 隐私模式下忽略 */
  }
}
