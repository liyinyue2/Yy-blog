/**
 * useGlass — 液态玻璃光照 composable
 *
 * 源码来源：mianbeishiwole/Liquid-Glass-Vue `src/composables/useGlass.js`
 * 许可证：MIT（原仓库 README 声明；仓库未附 LICENSE 文件，此处保留出处）
 * 改造：玻璃色改为无色白玻璃（2026-12-08 去紫）；
 *       其余注入/提供逻辑保持原样。
 */
import { ref, computed, inject, provide, onMounted } from 'vue'

const GLASS_INJECTION_KEY = Symbol('liquid-glass')

export const defaultSettings = {
  thickness: 0.8,
  blur: 20,
  refractiveIndex: 1.5,
  // 无色透明：玻璃本体纯白
  glassColor: 'rgba(255, 255, 255, 0.42)',
  lightAngle: 45,
  lightIntensity: 0.7,
  ambientStrength: 0.3,
  saturation: 1.25,
  chromaticAberration: 0.002,
}

export function useGlassSettings(overrides = {}) {
  return { ...defaultSettings, ...overrides }
}

export function provideGlassLayer(settings) {
  const resolved = computed(() => ({
    ...defaultSettings,
    ...(typeof settings === 'function' ? settings() : settings),
  }))
  provide(GLASS_INJECTION_KEY, resolved)
  return resolved
}

export function injectGlassLayer() {
  return inject(GLASS_INJECTION_KEY, null)
}

export function useGlassStyle(props = {}) {
  const parentSettings = injectGlassLayer()

  const resolved = computed(() => {
    const base = parentSettings?.value
      ? { ...parentSettings.value }
      : { ...defaultSettings }
    if (props?.settings) Object.assign(base, props.settings)
    return base
  })

  const style = computed(() => {
    const s = resolved.value
    const angle = s.lightAngle ?? 45
    const intensity = s.lightIntensity ?? 0.8
    const highlightAlpha = Math.min(0.4, intensity * 0.35)

    return {
      '--glass-blur': `${s.blur ?? 20}px`,
      '--glass-bg': s.glassColor || 'rgba(255, 255, 255, 0.42)',
      '--glass-saturation': String(s.saturation ?? 1.25),
      '--glass-highlight-top': `linear-gradient(${angle}deg, rgba(255,255,255,${highlightAlpha}) 0%, rgba(255,255,255,0.05) 40%, transparent 60%)`,
    }
  })

  return { settings: resolved, style }
}

export function useGlassClasses(props = {}) {
  return computed(() => ({
    glass: true,
    'glass-interactive': props?.interactive,
    'glass-dark': props?.variant === 'dark',
    'glass-light': props?.variant !== 'dark',
  }))
}

export function useMountedState() {
  const isMounted = ref(false)
  onMounted(() => {
    isMounted.value = true
  })
  return isMounted
}

/* 兼容原名（原组件内部使用 useMounted） */
export const useMounted = useMountedState
