/**
 * use-soap-bubble — reactdrops soap-bubble composable 的 Vue 移植
 * ------------------------------------------------------------
 * 源：../use-soap-bubble.tsx（ReactDrops Component License 1.0，End Product
 * 集成许可；许可头保留在原文件）。GL / film / renderer / motion / shaders
 * 全部原样复用，本文件只替换 React 壳（context→provide/inject、
 * effect→watch/onMounted、ref→Vue ref）。
 * 移植日期：2026-12-09。
 */
import {
  ref,
  computed,
  watch,
  watchEffect,
  onMounted,
  onBeforeUnmount,
  inject,
  provide,
  isRef,
  type Ref,
  type ComputedRef,
} from 'vue';
import '../soap-bubble.css';
import { createSoapBubbleRenderer, normalizeSoapBubble } from '../soap-bubble-renderer';
import type {
  SoapBubbleRenderer,
  SoapBubbleSettings,
  SoapBubbleTuning,
  SoapBubbleLayer,
} from '../soap-bubble-renderer';

/** provide/inject 键，等价 React 的 MaterialContext。 */
export const SOAP_BUBBLE_MATERIAL: symbol = Symbol('soapBubbleMaterial');

/**
 * 界面组件起步材质（源 soap-bubble-system.tsx:128 起步，2026-12-09 调低虹彩）：宽油带、
 * 窄 bevel、光照跟随页面明暗。共享材质与组件自身 props 逐级覆盖。
 */
export const soapBubbleSystemDefaults: Partial<SoapBubbleSettings> = {
  glass: 0.95,
  iridescence: 0.5,
  filmScale: 4.85,
  oilCoverage: 1,
  oilEdge: 18,
  thickness: 480,
  drainage: 0.35,
  swirl: 0.5,
  refraction: 0.15,
  dispersion: 0.25,
  reflectivity: 1.3,
  mirage: 0.7,
  seeThrough: 0.3,
  seeThroughBend: 0.3,
  reach: 2,
  bevel: 14,
  environment: 'auto',
  wobble: 0.4,
  // 2026-12-09 对照官方 SoapBubbleDemo.jsx 修正：glint 官方为 0（SHOWN_LIGHTING :67），
  // 0.5 会在四角画彩斑；oilEdgeFade 官方 light=2.33（:28）软化油边宽带
  glintIntensity: 0,
  oilEdgeFade: 2.33,
};

/** wobble 换算弹簧过冲系数（源 :156）。 */
export const jiggleOf = (wobble: number) => wobble / 0.8;

const materialKeys = [
  'radius', 'bevel', 'thickness', 'iridescence', 'drainage', 'swirl',
  'filmScale', 'oilOpacity', 'oilCoverage', 'oilEdge', 'oilEdgeFade',
  'clearCenter', 'tint', 'soapColor', 'soapPalette', 'soapPaletteRed',
  'soapPaletteGold', 'soapPaletteGreen', 'soapPaletteCyan', 'soapPaletteBlue',
  'soapPaletteViolet', 'soapShadeColor', 'soapHighlightColor', 'reflectivity',
  'mirage', 'seeThrough', 'seeThroughBend', 'opacity', 'floorLight', 'reach',
  'refraction', 'glass', 'dispersion', 'environment', 'tilt', 'wobble',
  'speed', 'paused', 'windowLight', 'keyLight', 'windowStyle', 'windowLength',
  'windowMargin', 'windowBend', 'windowSize', 'windowWidth', 'windowGradient',
  'topFade', 'topTail', 'topLength', 'windowHead', 'windowTail', 'glintShape',
  'glintSize', 'glintIntensity', 'glintDistance', 'glintHeight',
  'windowIntensity', 'windowTwin', 'windowTwinShape', 'bottomShade',
  'bottomShadeColor', 'seed', 'maxDpr',
] as const;
const materialKeySet = new Set<string>([...materialKeys, 'backdrop']);


/** 把材质 props 与其余 props 分开（源 :198）。 */
export function splitMaterial<T extends Record<string, unknown>>(props: T) {
  const material: Record<string, unknown> = {};
  const rest: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(props)) {
    if (materialKeySet.has(key)) {
      if (value !== undefined) material[key] = value;
    } else rest[key] = value;
  }
  return [material, rest] as const;
}

/** SoapBubbleMaterial 组件内部：向子树共享一份材质 + backdrop。 */
export function provideSoapBubbleMaterial(own: Record<string, unknown>) {
  const outer = inject<Record<string, unknown>>(SOAP_BUBBLE_MATERIAL, {});
  const [ownMaterial] = splitMaterial(own);
  const merged = { ...outer, ...ownMaterial };
  provide(SOAP_BUBBLE_MATERIAL, merged);
  return merged;
}

type BackdropLike = Element | Ref<Element | null> | { current: Element | null } | undefined;

const resolveBackdrop = (value: BackdropLike): Element | null => {
  if (!value) return null;
  if (value instanceof Element) return value;
  const candidate = value as { current?: Element | null; value?: Element | null };
  return candidate.current ?? candidate.value ?? null;
};

/** 明暗主题：最近 [data-theme] 或系统偏好（源 :230）。 */
export function useColorScheme(host: Ref<HTMLElement | null>) {
  const scheme = ref<'light' | 'dark'>('light');
  let observer: MutationObserver | null = null;
  let query: MediaQueryList | null = null;
  const read = () => {
    const theme = host.value?.closest('[data-theme]')?.getAttribute('data-theme');
    scheme.value =
      theme === 'dark' || (theme !== 'light' && (query ? query.matches : false))
        ? 'dark'
        : 'light';
  };
  onMounted(() => {
    query = matchMedia('(prefers-color-scheme: dark)');
    read();
    observer = new MutationObserver(read);
    observer.observe(document.documentElement, {
      attributes: true,
      subtree: true,
      attributeFilter: ['data-theme'],
    });
    query.addEventListener('change', read);
  });
  onBeforeUnmount(() => {
    observer?.disconnect();
    query?.removeEventListener('change', read);
  });
  return scheme;
}

export interface UseSoapBubbleOptions {
  host: Ref<HTMLElement | null>;
  canvas: Ref<HTMLCanvasElement | null>;
  defaults?: Partial<SoapBubbleSettings>;
  /** 组件自身材质 props（已 splitMaterial 或普通对象）。 */
  material?: Record<string, unknown> | Ref<Record<string, unknown>>;
  interactive?: boolean;
  pointerTarget?: Ref<HTMLElement | null>;
  adjust?: (tuning: SoapBubbleTuning) => Partial<SoapBubbleTuning>;
}

/**
 * 跑一个肥皂泡：host 是泡的盒子，canvas 是绘制面。
 * 组件默认值 < 共享材质 < 自身 props（源 :258）。
 */
export function useSoapBubble(options: UseSoapBubbleOptions) {
  const { host, canvas } = options;
  const shared = inject<Record<string, unknown>>(SOAP_BUBBLE_MATERIAL, {});
  const ownRef = computed<Record<string, unknown>>(() => {
    const raw = options.material;
    if (!raw) return {};
    return isRef(raw) ? raw.value ?? {} : raw;
  });
  const scheme = useColorScheme(host);
  const tuning: ComputedRef<SoapBubbleTuning> = computed(() => {
    const { backdrop: _ownBackdrop, ...own } = ownRef.value;
    const { backdrop: _sharedBackdrop, ...sharedMaterial } = shared;
    const settings = { ...(options.defaults ?? {}), ...sharedMaterial, ...own };
    const environment =
      settings.environment === 'auto'
        ? scheme.value === 'dark'
          ? 'studio'
          : 'soft'
        : settings.environment;
    const merged = normalizeSoapBubble({ ...settings, environment });
    return options.adjust
      ? normalizeSoapBubble({ ...merged, ...options.adjust(merged) })
      : merged;
  });
  const backdrop = computed(() => {
    const { backdrop: ownBackdrop } = ownRef.value;
    const { backdrop: sharedBackdrop } = shared;
    return ownBackdrop !== undefined ? ownBackdrop : sharedBackdrop;
  });
  const key = computed(() => JSON.stringify(tuning.value));
  const engine = ref<SoapBubbleRenderer | null>(null);
  const ready = ref(false);
  const latest = ref<SoapBubbleTuning>(tuning.value);
  watch(tuning, (value) => {
    latest.value = value;
  });

  // CSS 变量：fallback 调色板与动效系数（源 :298-345）。
  watchEffect(() => {
    const value = tuning.value;
    host.value?.style.setProperty(
      '--soap-bubble-tint',
      value.tint.trim().toLowerCase() === 'auto' ? 'transparent' : value.tint,
    );
    for (const [name, colour] of [
      ['soap-color', value.soapColor],
      ['soap-shade-color', value.soapShadeColor],
      ['soap-highlight-color', value.soapHighlightColor],
    ] as const)
      host.value?.style.setProperty(
        `--soap-bubble-${name}`,
        colour.trim().toLowerCase() === 'auto' ? 'transparent' : colour,
      );
  });
  watchEffect(() => {
    const value = tuning.value;
    const colours = [
      value.soapPaletteRed,
      value.soapPaletteGold,
      value.soapPaletteGreen,
      value.soapPaletteCyan,
      value.soapPaletteBlue,
      value.soapPaletteViolet,
    ];
    const stops = [...colours, colours[0]].map(
      (colour) => `color-mix(in srgb, ${colour} ${value.oilOpacity * 60}%, transparent)`,
    );
    host.value?.style.setProperty(
      '--soap-bubble-custom-palette',
      value.soapPalette === 'custom'
        ? `conic-gradient(from 45deg, ${stops.join(', ')})`
        : 'linear-gradient(transparent, transparent)',
    );
  });
  watchEffect(() => {
    host.value?.style.setProperty('--soap-bubble-wobble', String(tuning.value.wobble));
  });

  const applyLight = () => {
    const explicit = host.value?.closest('[data-theme]')?.getAttribute('data-theme');
    const light =
      explicit === 'light' ||
      (explicit !== 'dark' && !matchMedia('(prefers-color-scheme: dark)').matches);
    engine.value?.setLightTheme(light);
  };

  let detachListeners: (() => void) | null = null;
  onMounted(() => {
    if (canvas.value && host.value) {
      let renderer: SoapBubbleRenderer | null = null;
      try {
        renderer = createSoapBubbleRenderer(canvas.value, host.value, latest.value, () => {
          ready.value = true;
        });
      } catch {
        renderer = null;
      }
      engine.value = renderer;

      applyLight();
      engine.value?.update(latest.value);
    }
    if (options.interactive !== false) attachPointerListeners();
  });
  watch(scheme, applyLight);
  watch(key, () => engine.value?.update(tuning.value));
  watchEffect(() => {
    engine.value?.setBackdrop(resolveBackdrop(backdrop.value as BackdropLike));
  });

  function attachPointerListeners() {
    const element = options.pointerTarget?.value ?? host.value;
    const shape = host.value;
    if (!element || !shape) return;
    // 以泡半径为单位的指针坐标，y 向上，自中心量起（源 :382）。
    const local = (event: PointerEvent) => {
      const rect = shape.getBoundingClientRect();
      const radius = Math.max(1, Math.min(shape.clientWidth, shape.clientHeight) / 2);
      return [
        (event.clientX - rect.left - rect.width / 2) / radius,
        -(event.clientY - rect.top - rect.height / 2) / radius,
      ] as const;
    };
    const disabled = () => (element as HTMLButtonElement).disabled === true;
    const onMove = (event: PointerEvent) => {
      const [x, y] = local(event);
      engine.value?.pointer(x, y, true);
    };
    const onLeave = (event: PointerEvent) => {
      const [x, y] = local(event);
      engine.value?.pointer(x, y, false);
      engine.value?.press(false);
    };
    const onDown = () => {
      if (!disabled()) engine.value?.press(true);
    };
    const onUp = () => engine.value?.press(false);
    // 泡内字段打字不算 press（源 :405）。
    const typing = (event: KeyboardEvent) =>
      (event.target as Element | null)?.matches?.('input, textarea, [contenteditable]') === true;
    const onKeyDown = (event: KeyboardEvent) => {
      if (typing(event)) return;
      if ((event.key === ' ' || event.key === 'Enter') && !event.repeat && !disabled())
        engine.value?.press(true);
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (typing(event)) return;
      if (event.key === ' ' || event.key === 'Enter') engine.value?.press(false);
    };
    const onBlur = () => engine.value?.press(false);
    const listeners: [string, EventListener][] = [
      ['pointermove', onMove as EventListener],
      ['pointerenter', onMove as EventListener],
      ['pointerleave', onLeave as EventListener],
      ['pointercancel', onLeave as EventListener],
      ['pointerdown', onDown as EventListener],
      ['pointerup', onUp],
      ['keydown', onKeyDown as EventListener],
      ['keyup', onKeyUp as EventListener],
      ['blur', onBlur],
    ];
    listeners.forEach(([type, listener]) => element.addEventListener(type, listener));
    detachListeners = () =>
      listeners.forEach(([type, listener]) => element.removeEventListener(type, listener));
  }

  // 让随 CSS/弹簧移动的泡在膜暂停期间也持续贴合背景（源 :160）。
  let followUntil = 0;
  let followFrame = 0;
  const follow = (milliseconds = 600) => {
    followUntil = performance.now() + milliseconds;
    if (followFrame) return;
    const step = () => {
      engine.value?.invalidate();
      followFrame = performance.now() < followUntil ? requestAnimationFrame(step) : 0;
    };
    followFrame = requestAnimationFrame(step);
  };

  onBeforeUnmount(() => {
    cancelAnimationFrame(followFrame);
    detachListeners?.();
    engine.value?.dispose();
    engine.value = null;
  });

  return {
    ready,
    tuning,
    engine,
    setLayer: (layer: SoapBubbleLayer | null) => engine.value?.setLayer(layer),
    follow,
  };
}
