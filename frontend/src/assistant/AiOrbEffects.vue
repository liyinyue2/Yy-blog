<script setup>
/**
 * AiOrbEffects —— AI Orb 的玻璃外壳、行星轨道与粒子场（Three.js + GLSL）
 *
 * 与旧版能量核心的差别：
 *   旧版是一颗"内部等离子体在流动"的实心光球，不透明、看不见里面；
 *   新版是**水晶玻璃罩**：正面几乎全透（alpha≈0.06），只有边缘靠 fresnel 收出不透明度，
 *   因此放在 canvas **下层**的面部屏幕能透出来——这正是"隔着玻璃看里面的脸"。
 *
 * 每帧只改 uniform，不改几何；状态参数一律缓动到目标值，避免切态时突跳。
 * 组件内没有任何"假装在思考"的定时器，状态只由 props.status 驱动。
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  /** idle | happy | thinking | speaking | listening | loading | sleeping | error */
  status: { type: String, default: 'idle' },
  /** 收到正文增量时递增，触发一次亮度脉冲 */
  pulseAt: { type: Number, default: 0 },
  size: { type: Number, default: 136 },
})
const emit = defineEmits(['ready', 'unsupported'])

const host = ref(null)
const failed = ref(false)

let THREE = null
let renderer = null
let scene = null
let camera = null
let raf = 0

const disposables = []

/* 状态预设：只动"轨道转速 / 辉光 / 内部亮度 / 粒子扩散 / 警示色"五个量，
   球体结构与几何一律不变——形象统一是硬要求。 */
const PRESET = {
  idle:      { spin: 0.34, glow: 0.20, energy: 0.44, spread: 0.00, alert: 0 },
  happy:     { spin: 0.62, glow: 0.40, energy: 0.72, spread: 0.34, alert: 0 },
  thinking:  { spin: 1.15, glow: 0.26, energy: 0.56, spread: 0.10, alert: 0 },
  speaking:  { spin: 0.58, glow: 0.34, energy: 0.66, spread: 0.06, alert: 0 },
  listening: { spin: 0.46, glow: 0.38, energy: 0.60, spread: 0.08, alert: 0 },
  loading:   { spin: 1.85, glow: 0.26, energy: 0.50, spread: 0.16, alert: 0 },
  sleeping:  { spin: 0.10, glow: 0.08, energy: 0.20, spread: 0.00, alert: 0 },
  error:     { spin: 0.30, glow: 0.22, energy: 0.36, spread: 0.00, alert: 1 },
}

const target = { spin: 0.34, glow: 0.20, energy: 0.44, spread: 0, alert: 0, pulse: 0 }
const cur = { ...target }

function applyPreset(s) {
  Object.assign(target, PRESET[s] || PRESET.idle)
}
watch(() => props.status, applyPreset)
watch(() => props.pulseAt, () => { target.pulse = Math.min(1, target.pulse + 0.6) })

/* ---------------- shaders ---------------- */

const VERT = /* glsl */`
varying vec3 vNormal;
varying vec3 vViewDir;
varying vec3 vPos;
void main() {
  vNormal = normalize(normalMatrix * normal);
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vViewDir = normalize(-mv.xyz);
  vPos = position;
  gl_Position = projectionMatrix * mv;
}
`

/* 玻璃壳：中心几乎全透，只有边缘靠 fresnel 立起不透明度。
   左上一枚紧高光 + 右下一枚松散补光，模拟摄影棚双灯，这是"玻璃感"的主要来源。 */
const GLASS_FRAG = /* glsl */`
precision highp float;
varying vec3 vNormal;
varying vec3 vViewDir;
varying vec3 vPos;
uniform float uEnergy;
uniform float uPulse;
uniform float uAlert;
uniform vec3  uIce;
uniform vec3  uCyan;
uniform vec3  uViolet;
uniform vec3  uDanger;

void main() {
  // 背面渲染时几何法线仍指向球外，不翻转会让球心算出 fres=1，
  // 整颗球被涂成实心高光——必须翻转回"朝向观察者"
  vec3 n = normalize(vNormal);
  if (!gl_FrontFacing) n = -n;
  vec3 v = normalize(vViewDir);
  float ndv = clamp(dot(n, v), 0.0, 1.0);

  // 边缘光：指数高一点，玻璃的"边"才窄
  float fres = pow(max(1.0 - ndv, 0.0), 2.0);

  // 双灯高光
  vec3 L1 = normalize(vec3(-0.58, 0.76, 0.62));
  vec3 L2 = normalize(vec3(0.72, -0.42, 0.55));
  float spec1 = pow(max(dot(n, normalize(L1 + v)), 0.0), 72.0);
  float spec2 = pow(max(dot(n, normalize(L2 + v)), 0.0), 34.0) * 0.16;

  // 色散感：参考图的玻璃罩右下泛淡紫粉光，左上偏冰蓝
  vec3 col = mix(uIce, uCyan, fres * 0.92);
  col = mix(col, uViolet, pow(fres, 2.6) * 0.68);
  float lowerRight = smoothstep(0.0, 0.8, vPos.x) * (1.0 - smoothstep(-0.7, 0.2, vPos.y));
  col = mix(col, uViolet, lowerRight * (0.28 + fres * 0.55));
  col += vec3(0.35, 0.12, 0.45) * lowerRight * fres * 0.30;
  col += uIce * spec1 * 1.45;
  col += uCyan * spec2 * (0.8 + uEnergy * 0.6);

  // 内部亮度：让边缘随状态呼吸
  col *= 0.92 + uEnergy * 0.34 + uPulse * 0.35;
  col = mix(col, uDanger * (0.75 + fres), uAlert * 0.62);

  // 玻璃身子给一层极淡的奶蓝（参考图不是全透空壳），但中心仍保持通透，
  // 否则面部屏会被灰雾冲掉。厚度仍用「到球心的平面半径」定义。
  float r = clamp(length(vPos.xy) / 0.80, 0.0, 1.0);
  float shell = smoothstep(0.52, 1.0, r);
  float body = (1.0 - shell) * 0.070;
  float a = body + pow(shell, 1.7) * 0.84 + spec1 * 0.95 + spec2 * 0.22;
  a *= 0.94 + uEnergy * 0.10;
  if (a < 0.02) discard;
  gl_FragColor = vec4(col, clamp(a, 0.0, 1.0));
}
`

/* 内壁：BackSide 加色，制造"球壁有厚度"的错觉，没有它就只是一层塑料膜 */
const RIM_FRAG = /* glsl */`
precision highp float;
varying vec3 vNormal;
varying vec3 vViewDir;
uniform vec3 uColor;
uniform float uStrength;
void main() {
  vec3 n = normalize(vNormal);
  if (!gl_FrontFacing) n = -n;
  // 指数 3.0：只有贴近轮廓的一圈才加色。指数过低会让整颗球蒙上一层雾，
  // 里面的面部屏会被冲淡成灰蓝，眼睛的对比度就没了
  float f = pow(max(1.0 - clamp(dot(n, normalize(vViewDir)), 0.0, 1.0), 0.0), 3.0);
  gl_FragColor = vec4(uColor, f * uStrength);
}
`

/* 轨道环带：参考图里不是细线，是一条有宽度的发光带，沿圆周明暗起伏。
   用 RingGeometry + 角度渐变实现，柔边靠径向 smoothstep——硬边的环看起来像 UI 描边，
   不像物质。 */
const RING_VERT = /* glsl */`
varying vec2 vLocal;
void main() {
  // 用局部 xy 而不是 uv：RingGeometry 的 uv 是外接圆盘映射，
  // 换算成半径要额外推一次比例，直接拿坐标算半径更直白
  vLocal = position.xy;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

const RING_FRAG = /* glsl */`
precision highp float;
uniform vec3  uColor;
uniform float uIntensity;
uniform float uPhase;
uniform float uRIn;
uniform float uROut;
varying vec2 vLocal;
void main() {
  float rad = length(vLocal);
  // 内外缘过渡只占带宽 16%。取 42% 时中间实心区只剩 0.02 个单位，
  // 整条环会退化成一根细线，看起来像描边而不像带子
  float soft = (uROut - uRIn) * 0.16;
  float body = smoothstep(uRIn, uRIn + soft, rad) * (1.0 - smoothstep(uROut - soft, uROut, rad));
  if (body < 0.01) discard;

  // 沿圆周的明暗：两段亮弧 + 一段暗，模拟被斜上方主光源扫过
  float ang = atan(vLocal.y, vLocal.x);
  float lit = 0.26
            + 0.74 * pow(max(cos(ang - 0.55 - uPhase), 0.0), 1.5)
            + 0.30 * pow(max(cos(ang + 2.30 - uPhase), 0.0), 4.0);

  /* 亮度系数压在 1.15 以内。参考图是深色夜景，加色混合天然成立；
     本站是浅蓝白底，同一套加色会把环推到过曝白，看上去只是一圈灰带子。
     浅底上要靠"比背景更饱和的蓝 + 普通混合"才出得来颜色。 */
  /* 亮段向白偏 45%，暗段保留本色。
     半透明叠加会把蓝通道冲淡——实测暗段从 (111,182,242) 掉到 (134,171,188)，
     读起来是青灰而不是蓝。所以环必须做成"实体带"，靠亮度差而不是透明度差来分暗面。 */
  vec3 col = mix(uColor, vec3(1.0), lit * 0.62);
  gl_FragColor = vec4(col, body * (0.78 + lit * 0.22) * uIntensity);
}
`

/* 卫星小球：参考图里轨道上挂着几颗玻璃珠，是"天体"不是"尘埃"。
   圆点无论怎么调都像噪点，有体积的球才有行星系的感觉。 */
const SAT_VERT = /* glsl */`
varying vec3 vN;
varying vec3 vV;
void main() {
  vN = normalize(normalMatrix * normal);
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vV = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}
`

const SAT_FRAG = /* glsl */`
precision highp float;
varying vec3 vN;
varying vec3 vV;
uniform vec3 uCore;
uniform vec3 uRim;
void main() {
  vec3 n = normalize(vN);
  float ndv = clamp(dot(n, normalize(vV)), 0.0, 1.0);
  float rim = pow(max(1.0 - ndv, 0.0), 2.2);
  // 中心偏白、边缘偏青：小尺寸下这一个梯度就能读出"玻璃珠"。
  // 中心不能给纯白——浅底上的纯白圆读起来是个洞，不是珠子
  vec3 col = mix(uCore, uRim, rim);
  gl_FragColor = vec4(col, 0.70 + rim * 0.30);
}
`

/* ---------------- 场景 ---------------- */

const COLOR = {
  ice: 0xeaf9ff,
  cyan: 0x86efff,
  blue: 0x5aaeff,
  violet: 0xd7a8ff,
  danger: 0xff8fa3,
}

let glassMat = null
let rimMat = null
let rings = []
let satellites = []

const quality = { antialias: false, maxDpr: 2, seg: 56, ringSeg: 128, fps: 60 }

function pickQuality() {
  const w = window.innerWidth
  const dpr = window.devicePixelRatio || 1
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    quality.antialias = false; quality.maxDpr = 1; quality.seg = 32; quality.ringSeg = 64
    return
  }
  if (w >= 1200 && dpr <= 2) {
    quality.antialias = true; quality.maxDpr = 2; quality.seg = 64; quality.ringSeg = 176
  } else if (w >= 760) {
    quality.antialias = false; quality.maxDpr = 1.75; quality.seg = 56; quality.ringSeg = 132
  } else {
    quality.antialias = false; quality.maxDpr = 1.5; quality.seg = 40; quality.ringSeg = 96
  }
}

function build() {
  const S = props.size
  scene = new THREE.Scene()
  camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100)
  // 3.70：给第三条外环留余量；球体仍占容器约 56%，随 Dock 放大后接近参考图比例
  camera.position.set(0, 0, 3.70)

  renderer = new THREE.WebGLRenderer({
    alpha: true, antialias: quality.antialias,
    powerPreference: 'high-performance', preserveDrawingBuffer: true,
    /* 关键：shader 输出的是「非预乘」颜色（vec4(col, a)）。
       渲染器默认按预乘解释，半透明像素的颜色会被当成已乘过 alpha，
       结果是整颗球被提亮成实心浅蓝——玻璃感全无。 */
    premultipliedAlpha: false,
  })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality.maxDpr))
  renderer.setSize(S, S, false)
  renderer.setClearColor(0x000000, 0)
  renderer.setClearAlpha(0)
  host.value.appendChild(renderer.domElement)
  Object.assign(renderer.domElement.style, { width: '100%', height: '100%', display: 'block' })

  // 1) 玻璃外壳
  const glassGeo = new THREE.SphereGeometry(0.80, quality.seg, quality.seg)
  glassMat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: GLASS_FRAG,
    uniforms: {
      uEnergy: { value: cur.energy }, uPulse: { value: 0 }, uAlert: { value: 0 },
      uIce: { value: new THREE.Color(COLOR.ice) },
      uCyan: { value: new THREE.Color(COLOR.cyan) },
      uViolet: { value: new THREE.Color(COLOR.violet) },
      uDanger: { value: new THREE.Color(COLOR.danger) },
    },
    transparent: true, depthWrite: false,
    // 只画正面：双面会让正反两层 alpha 叠加，中心从 0.055 涨到 0.11，
    // 隔着它看面部屏会发灰。球壁的厚度感交给下面的内壁层
    side: THREE.FrontSide,
    blending: THREE.NormalBlending,
  })
  scene.add(new THREE.Mesh(glassGeo, glassMat))
  disposables.push(glassGeo, glassMat)

  // 2) 内壁反光（BackSide 加色）
  const rimGeo = new THREE.SphereGeometry(0.815, 40, 40)
  rimMat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: RIM_FRAG,
    uniforms: { uColor: { value: new THREE.Color(COLOR.cyan) }, uStrength: { value: 0.12 } },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.BackSide,
  })
  // 内壁层已移除：见上方注释
  disposables.push(rimGeo, rimMat)

  /* 3) 行星轨道
     参考图是三条有宽度的发光带：主环亮蓝、辅环青、外环淡紫。
     球体放大后 136px 下的"糊成碎线"问题已不存在，三条带子能各自读出来。 */
  const ringSpecs = [
    { r: 1.02, tilt: [1.22, 0.12, -0.10], w: 0.180, speed: 0.38, color: 0x6fc6ff, intensity: 1.00, phase: 0.0 },
    { r: 1.22, tilt: [1.05, -0.28, 0.52], w: 0.130, speed: -0.26, color: 0xa8e8ff, intensity: 0.90, phase: 1.1 },
    { r: 1.34, tilt: [1.38, 0.34, -0.42], w: 0.080, speed: 0.18, color: 0xc8a8ff, intensity: 0.68, phase: 2.3 },
  ]
  for (const spec of ringSpecs) {
    const rIn = spec.r - spec.w / 2
    const rOut = spec.r + spec.w / 2
    const g = new THREE.RingGeometry(rIn, rOut, quality.ringSeg, 1)
    const m = new THREE.ShaderMaterial({
      vertexShader: RING_VERT, fragmentShader: RING_FRAG,
      uniforms: {
        uColor: { value: new THREE.Color(spec.color) },
        uIntensity: { value: spec.intensity },
        uPhase: { value: spec.phase },
        uRIn: { value: rIn },
        uROut: { value: rOut },
      },
      transparent: true, depthWrite: false,
      /* 普通混合，不是加色。加色在浅底上只能提亮 → 必然推到白 → 灰带子；
         参考图里的环是"有色的物质带"，直接覆盖底色才对 */
      blending: THREE.NormalBlending, side: THREE.DoubleSide,
    })
    const mesh = new THREE.Mesh(g, m)
    mesh.rotation.set(...spec.tilt)
    mesh.userData = { speed: spec.speed, base: spec.intensity }
    scene.add(mesh)
    rings.push(mesh)
    disposables.push(g, m)
  }

  /* 4) 卫星玻璃珠：参考图里轨道上挂着几颗球，"天体"而非"尘埃"。
     圆点无论怎么调都读作噪点，有体积、有边缘光的球才有行星系的味道。
     挂成环的子节点，跟随环的倾角与自转，不用单独算轨道。 */
  const satSpecs = [
    { ring: 0, ang: 0.62, size: 0.100 },
    { ring: 0, ang: 2.95, size: 0.070 },
    { ring: 1, ang: 1.75, size: 0.088 },
    { ring: 1, ang: 4.85, size: 0.060 },
    { ring: 2, ang: 0.28, size: 0.078 },
    { ring: 2, ang: 3.72, size: 0.058 },
  ]
  for (const s of satSpecs) {
    const host = rings[s.ring]
    if (!host) continue
    const rad = ringSpecs[s.ring].r
    const g = new THREE.SphereGeometry(s.size, 18, 18)
    const m = new THREE.ShaderMaterial({
      vertexShader: SAT_VERT, fragmentShader: SAT_FRAG,
      uniforms: { uCore: { value: new THREE.Color(0xeaf8ff) }, uRim: { value: new THREE.Color(0x59c8ff) } },
      transparent: true, depthWrite: false,
    })
    const mesh = new THREE.Mesh(g, m)
    mesh.position.set(Math.cos(s.ang) * rad, Math.sin(s.ang) * rad, 0)
    mesh.userData = { ang: s.ang, rad, size: s.size }
    host.add(mesh)
    satellites.push(mesh)
    disposables.push(g, m)
  }

  applyPreset(props.status)
  Object.assign(cur, target)
  renderer.render(scene, camera)
  emit('ready')
}

/* ---------------- 循环 ---------------- */

let visible = true
let lastTs = 0
const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

function tick(ts) {
  raf = requestAnimationFrame(tick)
  if (!visible || reduced()) return
  if (ts - lastTs < 1000 / quality.fps) return
  const dt = Math.min(0.05, (ts - lastTs) / 1000 || 0.016)
  lastTs = ts

  const k = 1 - Math.pow(0.0022, dt)
  for (const key of Object.keys(target)) {
    if (key === 'pulse') continue
    cur[key] += (target[key] - cur[key]) * k
  }
  cur.pulse *= Math.pow(0.05, dt)
  if (cur.pulse < 0.002) cur.pulse = 0

  if (glassMat) {
    const u = glassMat.uniforms
    u.uEnergy.value = cur.energy
    u.uPulse.value = cur.pulse
    u.uAlert.value = cur.alert
  }
  
  /* 轨道：自转 + 呼吸亮度。
     注意这里改的是 shader 的 uIntensity，不是 material.opacity——
     ShaderMaterial 的 opacity 不会自动进片元着色器，改它没有任何视觉效果。 */
  const spin = 0.10 + cur.spin * 1.05
  const ringGain = 0.68 + cur.energy * 0.52 + cur.pulse * 0.34
  for (const r of rings) {
    r.rotation.z += r.userData.speed * spin * dt
    r.material.uniforms.uIntensity.value = r.userData.base * ringGain
  }

  // 卫星：happy 时沿轨道外扩一点，其余状态保持
  const satScale = 1 + cur.spread * 0.16
  for (const s of satellites) {
    const d = s.userData
    s.position.set(Math.cos(d.ang) * d.rad * satScale, Math.sin(d.ang) * d.rad * satScale, 0)
  }

  renderer.render(scene, camera)
}

function onVisibility() {
  visible = !document.hidden
  if (visible) lastTs = 0
}
function onResize() {
  if (!renderer || !host.value) return
  const s = host.value.clientWidth || props.size
  renderer.setSize(s, s, false)
  camera.aspect = 1
  camera.updateProjectionMatrix()
}

onMounted(async () => {
  pickQuality()
  try {
    THREE = await import('three')
  } catch {
    failed.value = true
    emit('unsupported')
    return
  }
  try {
    build()
  } catch {
    failed.value = true
    emit('unsupported')
    return
  }
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('resize', onResize)
  raf = requestAnimationFrame(tick)
})

onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  raf = 0
  document.removeEventListener('visibilitychange', onVisibility)
  window.removeEventListener('resize', onResize)
  for (const d of disposables) {
    if (d && typeof d.dispose === 'function') d.dispose()
  }
  disposables.length = 0
  rings = []
  satellites = []
  glassMat = rimMat = null
  if (renderer) {
    renderer.dispose()
    renderer.domElement?.parentNode?.removeChild(renderer.domElement)
    renderer = null
  }
  scene = null
  camera = null
})
</script>

<template>
  <div ref="host" class="orb-fx" :class="{ failed }" aria-hidden="true"></div>
</template>

<style scoped>
.orb-fx {
  position: absolute;
  inset: 0;
  border-radius: 50%;
  pointer-events: none;
}
/* WebGL 不可用时的降级：分层径向渐变，仍然是玻璃球观感，不用图片 */
.orb-fx.failed {
  background:
    radial-gradient(circle at 38% 30%, rgba(255,255,255,.95) 0%, rgba(255,255,255,.55) 8%, transparent 20%),
    radial-gradient(circle at 50% 50%, rgba(223,244,255,.30) 0%, rgba(99,169,255,.20) 52%, rgba(127,232,255,.62) 78%, rgba(185,180,255,.34) 88%, transparent 96%);
}
</style>
