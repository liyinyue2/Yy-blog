<script setup>
/**
 * 全息 AI 能量核心（Three.js + GLSL）
 *
 * 视觉构成：
 *   1. 核心球：fresnel 边缘光 + 双层 fbm 噪声等离子 + 沿极轴的扫描带
 *   2. 内发光层：反向 fresnel 的加色球，制造"内部有能量"的错觉
 *   3. 外辉光：大半径低不透明度的加色球，替代后处理 bloom（省一个 EffectComposer）
 *   4. 三层细环：不同倾角 / 不同转速，其中一层带角度刻度
 *   5. 粒子壳：球壳随机分布的加色点，缓慢自转并随状态向心收缩
 *   6. 扫描环：沿 y 轴往复的细环，仅 thinking / listening 可见
 *
 * 状态只来自 props.status（由真实 AI 生命周期驱动），组件内没有任何"假装思考"的定时器。
 * 唯一的内部计时是动画时钟与脉冲衰减，不改变业务状态。
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  status: { type: String, default: 'idle' },
  /** 收到正文增量时由父组件递增，用于触发一次能量脉冲 */
  pulseAt: { type: Number, default: 0 },
  size: { type: Number, default: 240 },
})
const emit = defineEmits(['unsupported'])

const host = ref(null)
const failed = ref(false)

let THREE = null
let renderer = null
let scene = null
let camera = null
let raf = 0
let clock = null

// 需要显式释放的对象
const disposables = []

// 状态参数（每帧向目标值缓动，避免状态切换时突跳）
const target = {
  energy: 0.35,       // 核心亮度
  spin: 0.35,         // 环转速倍率
  plasma: 0.35,       // 等离子流动速度
  pulse: 0,           // 一次脉冲的瞬时能量，指数衰减
  alert: 0,           // 错误态红色混合
  glow: 0.16,         // 外辉光强度
  particleIn: 0,      // 粒子向心收缩 0-1
}
const cur = { ...target }

/* 8 态预设：每态都在"环转速 / 等离体强度 / 外辉光 / 粒子密度"上各不相同，
   肉眼可区分；不新增 uniform、不改 shader，也不引入任何 WebGL 依赖。
   `speaking` 是 `responding` 的旧名别名（旧 chunk 仍在跑时不会掉回 idle）。 */
const STATUS_PRESET = {
  idle:         { energy: 0.34, spin: 0.30, plasma: 0.30, glow: 0.24, particleIn: 0.00, alert: 0 },
  listening:    { energy: 0.55, spin: 0.55, plasma: 0.45, glow: 0.30, particleIn: 0.10, alert: 0 },
  thinking:     { energy: 0.72, spin: 1.45, plasma: 1.35, glow: 0.38, particleIn: 0.55, alert: 0 },
  responding:   { energy: 0.88, spin: 0.85, plasma: 1.00, glow: 0.44, particleIn: 0.22, alert: 0 },
  success:      { energy: 1.00, spin: 0.40, plasma: 0.50, glow: 0.52, particleIn: 0.00, alert: 0 },
  error:        { energy: 0.60, spin: 1.80, plasma: 1.60, glow: 0.40, particleIn: 0.35, alert: 1 },
  /* 问候：低转速 + 强外辉光（缓慢呼吸感），不抢注意力 */
  greeting:     { energy: 0.46, spin: 0.22, plasma: 0.55, glow: 0.62, particleIn: 0.04, alert: 0 },
  /* 通知：环速短促提升 + 粒子密度高，像"轻轻敲一下" */
  notification: { energy: 0.80, spin: 1.90, plasma: 0.72, glow: 0.34, particleIn: 0.62, alert: 0 },
}
STATUS_PRESET.speaking = STATUS_PRESET.responding     // 旧名兼容别名

function applyPreset(status) {
  const p = STATUS_PRESET[status] || STATUS_PRESET.idle
  Object.assign(target, p)
  if (status === 'success' || status === 'error') target.pulse = 1
}

watch(() => props.status, s => applyPreset(s))
watch(() => props.pulseAt, () => { target.pulse = Math.min(1, target.pulse + 0.55) })

/* ---------------- shader ---------------- */

const VERT = /* glsl */`
varying vec3 vNormal;
varying vec3 vViewDir;
varying vec2 vUv;
void main() {
  vUv = uv;
  vNormal = normalize(normalMatrix * normal);
  vec4 mv = modelViewMatrix * vec4(position, 1.0);
  vViewDir = normalize(-mv.xyz);
  gl_Position = projectionMatrix * mv;
}
`

const FRAG = /* glsl */`
precision highp float;
varying vec3 vNormal;
varying vec3 vViewDir;
varying vec2 vUv;

uniform float uTime;
uniform float uEnergy;
uniform float uPlasma;
uniform float uPulse;
uniform float uAlert;
uniform vec3  uDeep;
uniform vec3  uCyan;
uniform vec3  uIce;
uniform vec3  uBlue;
uniform vec3  uViolet;
uniform vec3  uDanger;

float hash(vec3 p) {
  p = fract(p * 0.3183099 + vec3(0.1, 0.2, 0.3));
  p *= 17.0;
  return fract(p.x * p.y * p.z * (p.x + p.y + p.z));
}

float noise(vec3 x) {
  vec3 i = floor(x);
  vec3 f = fract(x);
  f = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(mix(hash(i + vec3(0,0,0)), hash(i + vec3(1,0,0)), f.x),
        mix(hash(i + vec3(0,1,0)), hash(i + vec3(1,1,0)), f.x), f.y),
    mix(mix(hash(i + vec3(0,0,1)), hash(i + vec3(1,0,1)), f.x),
        mix(hash(i + vec3(0,1,1)), hash(i + vec3(1,1,1)), f.x), f.y), f.z);
}

float fbm(vec3 p) {
  float v = 0.0;
  float a = 0.5;
  for (int i = 0; i < 4; i++) {
    v += a * noise(p);
    p *= 2.03;
    a *= 0.5;
  }
  return v;
}

void main() {
  vec3 n = normalize(vNormal);
  float t = uTime;

  // 内部等离子：两层不同流速的 fbm 叠加
  float f1 = fbm(n * 1.85 + vec3(0.0, t * 0.14, t * 0.04));
  float f2 = fbm(n * 3.3 - vec3(t * 0.21, 0.0, t * 0.10));
  float plasma = smoothstep(0.34, 0.86, f1 * 0.68 + f2 * 0.32);

  // 极轴扫描带（细，慢慢下移）
  float band = sin(vUv.y * 58.0 - t * (1.2 + uPlasma * 2.2));
  float scan = smoothstep(0.90, 1.0, band) * (0.35 + uPlasma * 0.5);

  // 边缘光
  float fres = pow(1.0 - clamp(dot(n, normalize(vViewDir)), 0.0, 1.0), 2.6);

  // 基色从深海蓝起，只有高光才发青白——否则叠加层一上去整颗球就糊成白团
  vec3 col = mix(uDeep, uBlue, plasma * 1.15);
  col = mix(col, uCyan, pow(plasma, 3.0) * 0.85);
  col += uViolet * pow(fres, 2.5) * 0.45;
  col += uIce * pow(fres, 2.6) * 0.72;
  col += uCyan * scan * 0.22;

  // 能量与脉冲（幅度收窄，避免过曝）
  float e = 0.86 + uEnergy * 0.40 + uPulse * 0.50;
  col *= e;

  // 错误态：向红偏移并轻微去饱和
  col = mix(col, uDanger * (0.8 + fres), uAlert * 0.75);

  // 边缘收敛，避免球体看起来像扁平圆
  float rim = smoothstep(0.02, 0.22, fres);
  // 球体本身要够实（中心 0.86），只在外缘略透，才不会被内部叠加层刷白
  float a = clamp(0.86 + fres * 0.14, 0.0, 1.0) * (0.92 + rim * 0.08);
  gl_FragColor = vec4(col, a);
}
`

const GLOW_FRAG = /* glsl */`
precision highp float;
varying vec3 vNormal;
varying vec3 vViewDir;
uniform vec3 uColor;
uniform float uStrength;
void main() {
  float fres = pow(1.0 - clamp(dot(normalize(vNormal), normalize(vViewDir)), 0.0, 1.0), 1.7);
  gl_FragColor = vec4(uColor, fres * uStrength);
}
`

const PARTICLE_VERT = /* glsl */`
attribute float aSize;
attribute float aSeed;
uniform float uTime;
uniform float uIn;
uniform float uSpin;
varying float vAlpha;
void main() {
  vec3 p = position;
  // 向心收缩：uIn 越大越靠近核心
  float pull = 1.0 - uIn * 0.42;
  p.xz *= pull;
  p.y  *= pull;
  // 缓慢自转 + 上下呼吸
  float a = uTime * (0.06 + aSeed * 0.05) * uSpin;
  float c = cos(a), s = sin(a);
  p.xz = mat2(c, -s, s, c) * p.xz;
  p.y += sin(uTime * 0.5 + aSeed * 6.28) * 0.06;

  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = aSize * (6.5 / -mv.z);
  vAlpha = clamp(0.26 + aSeed * 0.34 + uIn * 0.22, 0.0, 1.0);
}
`

const PARTICLE_FRAG = /* glsl */`
precision highp float;
uniform vec3 uColor;
varying float vAlpha;
void main() {
  vec2 d = gl_PointCoord - vec2(0.5);
  float r = length(d);
  if (r > 0.5) discard;
  float soft = smoothstep(0.5, 0.02, r);
  gl_FragColor = vec4(uColor, soft * vAlpha);
}
`

/* ---------------- 构建场景 ---------------- */

// 淡蓝主调：暗部也保持中等明度的蓝，避免整颗球发黑
const COLOR = {
  deep: 0x3f86dd,
  cyan: 0x8ef2ff,
  ice: 0xd8f4ff,
  blue: 0x63b0ff,
  violet: 0xa9b8ff,
  danger: 0xff6b83,
}

let coreMat = null
let glowMat = null
let innerMat = null
let particleMat = null
let rings = []
let scanRing = null
let particles = null

function build() {
  const S = props.size
  scene = new THREE.Scene()
  camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100)
  camera.position.set(0, 0, 4.05)

  renderer = new THREE.WebGLRenderer({ alpha: true, antialias: quality.antialias, powerPreference: 'high-performance', preserveDrawingBuffer: true })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality.maxDpr))
  renderer.setSize(S, S, false)
  renderer.setClearColor(0x000000, 0)
  renderer.setClearAlpha(0)
  host.value.appendChild(renderer.domElement)
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  renderer.domElement.style.display = 'block'

  const shared = {
    uTime: { value: 0 },
    uDeep: { value: new THREE.Color(COLOR.deep) },
    uEnergy: { value: cur.energy },
    uPlasma: { value: cur.plasma },
    uPulse: { value: 0 },
    uAlert: { value: 0 },
    uCyan: { value: new THREE.Color(COLOR.cyan) },
    uIce: { value: new THREE.Color(COLOR.ice) },
    uBlue: { value: new THREE.Color(COLOR.blue) },
    uViolet: { value: new THREE.Color(COLOR.violet) },
    uDanger: { value: new THREE.Color(COLOR.danger) },
  }
  sceneRefs.uniforms = shared

  // 1) 核心球
  const coreGeo = new THREE.SphereGeometry(0.80, quality.segments, quality.segments)
  coreMat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: FRAG, uniforms: shared,
    transparent: true, depthWrite: false,
  })
  const core = new THREE.Mesh(coreGeo, coreMat)
  scene.add(core)
  disposables.push(coreGeo, coreMat)

  // 2) 内发光（反向 fresnel，加色）
  const innerGeo = new THREE.SphereGeometry(0.79, 32, 32)
  innerMat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: GLOW_FRAG,
    uniforms: { uColor: { value: new THREE.Color(COLOR.ice) }, uStrength: { value: 0.22 } },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.BackSide,
  })
  scene.add(new THREE.Mesh(innerGeo, innerMat))
  disposables.push(innerGeo, innerMat)

  // 3) 外辉光
  const glowGeo = new THREE.SphereGeometry(1.22, 32, 32)
  glowMat = new THREE.ShaderMaterial({
    vertexShader: VERT, fragmentShader: GLOW_FRAG,
    uniforms: { uColor: { value: new THREE.Color(COLOR.blue) }, uStrength: { value: cur.glow } },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.BackSide,
  })
  scene.add(new THREE.Mesh(glowGeo, glowMat))
  disposables.push(glowGeo, glowMat)

  // 4) 三层环
  // 在小尺寸（100-140px）下环与粒子必须提高亮度才看得出来
  const ringSpecs = [
    { r: 1.02, tilt: [1.32, 0.12, 0.00], speed: 0.55, opacity: 0.88, color: COLOR.cyan },
    { r: 1.24, tilt: [0.42, 0.90, 0.55], speed: -0.38, opacity: 0.66, color: COLOR.blue },
    { r: 1.46, tilt: [1.95, -0.35, 0.85], speed: 0.22, opacity: 0.50, color: COLOR.violet },
  ]
  for (const spec of ringSpecs) {
    const g = new THREE.RingGeometry(spec.r - 0.010, spec.r + 0.010, quality.ringSegments)
    const m = new THREE.MeshBasicMaterial({
      color: spec.color, transparent: true, opacity: spec.opacity,
      side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false,
    })
    const mesh = new THREE.Mesh(g, m)
    mesh.rotation.set(...spec.tilt)
    mesh.userData.speed = spec.speed
    mesh.userData.baseOpacity = spec.opacity
    scene.add(mesh)
    rings.push(mesh)
    disposables.push(g, m)

    // 每层加一个极淡的带宽，避免环看起来是"一条线"
    const bandGeo = new THREE.RingGeometry(spec.r - 0.030, spec.r + 0.030, quality.ringSegments)
    const bandMat = new THREE.MeshBasicMaterial({
      color: spec.color, transparent: true, opacity: spec.opacity * 0.22,
      side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false,
    })
    const band = new THREE.Mesh(bandGeo, bandMat)
    band.rotation.set(...spec.tilt)
    band.userData.speed = spec.speed
    band.userData.baseOpacity = spec.opacity * 0.22
    scene.add(band)
    rings.push(band)
    disposables.push(bandGeo, bandMat)
  }

  // 5) 粒子壳
  const count = quality.particles
  const pos = new Float32Array(count * 3)
  const sizes = new Float32Array(count)
  const seeds = new Float32Array(count)
  for (let i = 0; i < count; i++) {
    const r = 1.58 + Math.random() * 0.72
    const theta = Math.random() * Math.PI * 2
    const phi = Math.acos(2 * Math.random() - 1)
    pos[i * 3] = r * Math.sin(phi) * Math.cos(theta)
    pos[i * 3 + 1] = r * Math.cos(phi) * 0.82
    pos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta)
    sizes[i] = 0.9 + Math.random() * 1.1
    seeds[i] = Math.random()
  }
  const pGeo = new THREE.BufferGeometry()
  pGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3))
  pGeo.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1))
  pGeo.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1))
  particleMat = new THREE.ShaderMaterial({
    vertexShader: PARTICLE_VERT, fragmentShader: PARTICLE_FRAG,
    uniforms: {
      uTime: shared.uTime, uIn: { value: 0 }, uSpin: { value: 1 },
      uColor: { value: new THREE.Color(COLOR.cyan) },
    },
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
  })
  particles = new THREE.Points(pGeo, particleMat)
  scene.add(particles)
  disposables.push(pGeo, particleMat)

  // 6) 扫描环：只在 listening / thinking 出现
  const scanGeo = new THREE.RingGeometry(0.84, 0.90, 96)
  const scanMat = new THREE.MeshBasicMaterial({
    color: COLOR.cyan, transparent: true, opacity: 0,
    side: THREE.DoubleSide, blending: THREE.AdditiveBlending, depthWrite: false,
  })
  scanRing = new THREE.Mesh(scanGeo, scanMat)
  scanRing.rotation.x = Math.PI / 2
  scene.add(scanRing)
  disposables.push(scanGeo, scanMat)

  applyPreset(props.status)
  Object.assign(cur, target)
  renderer.render(scene, camera)
}

const sceneRefs = { uniforms: null }

/* ---------------- 画质 ---------------- */

const quality = {
  level: 'medium',
  antialias: false,
  maxDpr: 2,
  segments: 48,
  ringSegments: 96,
  particles: 800,
  fpsCap: 60,
}

function pickQuality() {
  const w = window.innerWidth
  const dpr = window.devicePixelRatio || 1
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  if (reduced) {
    quality.level = 'low'; quality.antialias = false; quality.maxDpr = 1
    quality.segments = 32; quality.ringSegments = 64; quality.particles = 260
    return
  }
  if (w >= 1200 && dpr <= 2) {
    quality.level = 'high'; quality.antialias = true; quality.maxDpr = 2
    quality.segments = 64; quality.ringSegments = 128; quality.particles = 620
  } else if (w >= 760) {
    quality.level = 'medium'; quality.antialias = false; quality.maxDpr = 1.75
    quality.segments = 48; quality.ringSegments = 96; quality.particles = 430
  } else {
    quality.level = 'low'; quality.antialias = false; quality.maxDpr = 1.5
    quality.segments = 36; quality.ringSegments = 72; quality.particles = 240
  }
}

/* ---------------- 循环 ---------------- */

let lastTs = 0
let visible = true
const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

function tick(ts) {
  raf = requestAnimationFrame(tick)
  if (!visible) return
  const interval = reduced() ? 0 : 1000 / quality.fpsCap
  if (interval && ts - lastTs < interval) return
  const dt = Math.min(0.05, (ts - lastTs) / 1000 || 0.016)
  lastTs = ts

  // 缓动到目标
  const k = 1 - Math.pow(0.0016, dt)      // 与帧率无关的指数缓动
  for (const key of Object.keys(target)) {
    if (key === 'pulse') continue
    cur[key] += (target[key] - cur[key]) * k
  }
  cur.pulse *= Math.pow(0.06, dt)          // 脉冲快速衰减
  if (cur.pulse < 0.002) cur.pulse = 0

  const u = sceneRefs.uniforms
  if (!u) return
  u.uTime.value += dt * (0.6 + cur.plasma * 1.9)
  u.uEnergy.value = cur.energy
  u.uPlasma.value = cur.plasma
  u.uPulse.value = cur.pulse
  u.uAlert.value = cur.alert

  if (glowMat) glowMat.uniforms.uStrength.value = cur.glow + cur.pulse * 0.5
  if (innerMat) innerMat.uniforms.uStrength.value = 0.18 + cur.energy * 0.12 + cur.pulse * 0.18
  if (particleMat) {
    particleMat.uniforms.uIn.value = cur.particleIn
    particleMat.uniforms.uSpin.value = 0.6 + cur.spin * 0.9
  }

  const spin = 0.12 + cur.spin * 1.15
  for (const r of rings) {
    r.rotation.z += r.userData.speed * spin * dt
    r.material.opacity = r.userData.baseOpacity * (0.75 + cur.energy * 0.55 + cur.pulse * 0.4)
  }

  if (scanRing) {
    const active = props.status === 'listening' || props.status === 'thinking' || props.status === 'speaking'
    const want = active ? 0.32 + cur.pulse * 0.3 : 0
    scanRing.material.opacity += (want - scanRing.material.opacity) * k
    const range = active ? 0.85 : 1.2
    scanRing.position.y = Math.sin(u.uTime.value * (active ? 1.5 : 0.6)) * range
    scanRing.scale.setScalar(0.96 + Math.sin(u.uTime.value * 1.1) * 0.02)
  }

  // 轻微视差，让球体有体积感
  if (!reduced()) {
    camera.position.x += (pointer.x * 0.16 - camera.position.x) * k
    camera.position.y += (pointer.y * 0.10 - camera.position.y) * k
    camera.lookAt(0, 0, 0)
  }

  renderer.render(scene, camera)
}

const pointer = { x: 0, y: 0 }
function onPointer(e) {
  const w = window.innerWidth || 1
  const h = window.innerHeight || 1
  pointer.x = (e.clientX / w) * 2 - 1
  pointer.y = -((e.clientY / h) * 2 - 1)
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

/* ---------------- 生命周期 ---------------- */

onMounted(async () => {
  pickQuality()
  try {
    THREE = await import('three')
  } catch (e) {
    failed.value = true
    emit('unsupported')
    return
  }
  try {
    build()
  } catch (e) {
    failed.value = true
    emit('unsupported')
    return
  }
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('resize', onResize)
  window.addEventListener('pointermove', onPointer, { passive: true })
  raf = requestAnimationFrame(tick)
})

onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  raf = 0
  document.removeEventListener('visibilitychange', onVisibility)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('pointermove', onPointer)
  for (const d of disposables) {
    if (d && typeof d.dispose === 'function') d.dispose()
  }
  disposables.length = 0
  rings = []
  scanRing = null
  particles = null
  coreMat = glowMat = innerMat = particleMat = null
  sceneRefs.uniforms = null
  if (renderer) {
    renderer.dispose()
    if (renderer.domElement && renderer.domElement.parentNode) {
      renderer.domElement.parentNode.removeChild(renderer.domElement)
    }
    renderer = null
  }
  scene = null
  camera = null
  clock = null
})
</script>

<template>
  <div ref="host" class="orb" :class="{ failed }" :style="{ width: size + 'px', height: size + 'px' }"></div>
</template>

<style scoped>
.orb {
  position: relative;
  display: grid;
  place-items: center;
  border-radius: 50%;
  /* WebGL 不可用时的 CSS 降级：分层径向渐变 + 缓慢呼吸，不使用 Emoji 或图片 */
  background:
    radial-gradient(circle at 50% 50%, rgba(216, 244, 255, .97) 0%, rgba(99, 176, 255, .62) 38%, rgba(169, 184, 255, .22) 62%, transparent 72%);
  animation: fallbackPulse 5.5s ease-in-out infinite;
}
.orb.failed { animation-duration: 6.5s; }
.orb.failed::after {
  content: "";
  position: absolute; inset: 18%;
  border-radius: 50%;
  border: 1px solid rgba(156, 238, 255, .35);
  animation: fallbackRing 7s linear infinite;
}
@keyframes fallbackPulse {
  0%, 100% { filter: brightness(.92) saturate(1); transform: scale(.99); }
  50% { filter: brightness(1.12) saturate(1.08); transform: scale(1.015); }
}
@keyframes fallbackRing {
  from { transform: rotate(0deg) scale(.96); }
  to { transform: rotate(360deg) scale(1.04); }
}
@media (prefers-reduced-motion: reduce) {
  .orb, .orb.failed::after { animation: none; }
}
</style>
