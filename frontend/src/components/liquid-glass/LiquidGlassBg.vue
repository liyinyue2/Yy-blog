<script setup>
/**
 * LiquidGlassBg — 无色透明柔和液态玻璃背景
 *
 * 源码来源：NimuStudio/Nimu-glass-ui `assets/liquid-glass.js`（MIT）
 * 移植说明：原实现是 IIFE 全局脚本，带 modal 玻璃面板状态管理；
 * 这里只保留「背景」部分——环境渐变 + SDF 超椭圆 blob + Fresnel 边缘光
 * + 鼠标光源 + 四角泛光，去掉 modal 与 cursorGlow，改为 Vue 3 生命周期组件。
 * 着色器主体（sdSuperellipse / Fresnel / specular / glare / vignette）逐字移植。
 *
 * 调色：原调色板含橙红，调整为「白 · 浅灰 · 冷灰」无色系，
 * 背景基色取中性浅灰（无色相，2026-12-08 去紫改版）。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  /* 减弱动态：系统开启「减少动态效果」时静止 */
  reduced: { type: Boolean, default: false },
  /* 鼠标跟随强度，0 关闭 */
  mouseForce: { type: Number, default: 1 },
})

const canvasRef = ref(null)
let gl = null
let program = null
let vao = null
let raf = 0
let startTime = 0
let disposed = false
let ro = null
let onResize = null
let onMove = null
let onLeave = null

/* 鼠标光源归一化坐标（0~1），初始略偏左上 */
let lightX = 0.32
let lightY = 0.28
let targetX = 0.32
let targetY = 0.28

/* blob 定义：围绕中心分布，无色调色。
   pos 为归一化屏幕坐标，size 为像素尺寸（相对 1440×900 基准，运行时按视口缩放）。 */
const PALETTE = [
  [0.97, 0.98, 1.00], // 纯白
  [0.86, 0.88, 0.91], // 浅灰
  [0.94, 0.95, 0.97], // 云白
  [0.82, 0.85, 0.89], // 冷灰
  [0.91, 0.92, 0.94], // 银灰
  [0.88, 0.91, 0.95], // 雾白偏冷
  [0.95, 0.95, 0.96], // 珍珠白
  [0.84, 0.86, 0.90], // 岩灰
]

const BLOBS = (() => {
  const out = []
  const seed = 20261208
  const rnd = (i) => {
    const x = Math.sin(seed + i * 127.1) * 43758.5453
    return x - Math.floor(x)
  }
  for (let i = 0; i < 8; i++) {
    const angle = (i / 8) * Math.PI * 2 + rnd(i) * 0.6
    const dist = 0.16 + rnd(i + 10) * 0.34
    out.push({
      baseX: 0.5 + Math.cos(angle) * dist,
      baseY: 0.5 + Math.sin(angle) * dist,
      w: 300 + rnd(i + 20) * 420,
      h: 240 + rnd(i + 30) * 360,
      round: 3.2 + rnd(i + 40) * 5.4,
      blur: 40 + rnd(i + 50) * 50,
      color: PALETTE[i % PALETTE.length],
      phase: rnd(i + 60) * Math.PI * 2,
      amplitude: 0.004 + rnd(i + 70) * 0.008,
      mouseForce: 0.03 + rnd(i + 80) * 0.07,
    })
  }
  return out
})()

const VS = `#version 300 es
in vec2 aPos;
out vec2 vUv;
void main() {
  vUv = aPos * 0.5 + 0.5;
  gl_Position = vec4(aPos, 0.0, 1.0);
}`

const FS = `#version 300 es
precision highp float;
in vec2 vUv;
out vec4 fragColor;
uniform vec2 uRes;
uniform float uTime;
uniform vec3 uPos[8];
uniform vec2 uSize[8];
uniform float uRound[8];
uniform vec3 uColor[8];
uniform float uBlur[8];
uniform int uCount;
uniform vec2 uLightPos;

/* SDF 超椭圆 —— 移植自 Nimu liquid-glass.js */
float sdSuperellipse(vec2 p, vec2 r, float n) {
  vec2 q = abs(p) / r;
  return pow(pow(q.x, n) + pow(q.y, n), 1.0 / n) - 0.92;
}

void main() {
  vec2 uv = vUv;
  /* 中性基底：顶部略亮、左侧偏冷 */
  vec3 bg = vec3(0.905, 0.915, 0.935);
  float grad = mix(0.95, 1.0, uv.y) * mix(0.96, 1.0, uv.x * 0.3 + 0.7);
  bg *= grad;

  /* 鼠标光源 */
  vec2 lightUv = uLightPos;
  float lightDist = length(uv - lightUv) * 2.5;
  float lightFalloff = exp(-lightDist * lightDist * 1.6);
  vec3 lightColor = vec3(1.0, 1.0, 1.0);
  bg += lightColor * lightFalloff * 0.10;

  vec3 glassAccum = vec3(0.0);
  float totalAlpha = 0.0;

  for (int i = 0; i < 8; i++) {
    if (i >= uCount) break;
    vec2 center = (uPos[i].xy / uRes) * 0.5 + 0.5;
    vec2 p = (uv - center) * uRes;
    float d = sdSuperellipse(p, uSize[i], uRound[i]);
    float blur = uBlur[i];
    float alpha = smoothstep(blur, 0.0, d);
    float edge = smoothstep(blur * 0.5, blur * 0.2, d);
    vec3 col = uColor[i];

    /* Fresnel 边缘 */
    float fresnel = pow(1.0 - edge, 1.5);
    vec3 fresnelCol = vec3(0.55, 0.57, 0.62) * fresnel;
    vec3 result = mix(col * 1.10, col * 0.82, fresnel);

    /* 边缘高光 */
    float edgeGlow = 1.0 - smoothstep(blur * 0.4, blur * 0.05, d);
    result += vec3(0.90, 0.91, 0.93) * edgeGlow * 0.09;

    /* 光源镜面 */
    float spec = pow(1.0 - smoothstep(blur * 0.3, blur * 0.0, d), 6.0);
    float lightAngle = dot(normalize(p), normalize((lightUv - uv) * uRes)) * 0.5 + 0.5;
    float specHighlight = spec * pow(lightAngle, 12.0) * 0.32;
    result += vec3(0.92, 0.92, 0.88) * specHighlight;

    /* 叠加：低 alpha，得到柔和云雾而不是实心色块 */
    glassAccum = mix(glassAccum, result, alpha * 0.05 / (totalAlpha + 0.05));
    totalAlpha = max(totalAlpha, alpha * 0.16);
  }

  bg = mix(bg, glassAccum, totalAlpha);

  /* 左上泛光 */
  float glare = smoothstep(0.25, 0.7, uv.y) * smoothstep(0.65, 0.25, uv.x);
  bg += vec3(0.05, 0.055, 0.065) * glare * 0.35;

  /* 右下反弹光 */
  float bounce = smoothstep(0.7, 0.3, uv.y) * smoothstep(0.3, 0.75, uv.x);
  bg += vec3(0.02, 0.025, 0.03) * bounce * 0.18;

  /* 轻渐晕 */
  float vig = 1.0 - smoothstep(0.5, 1.5, length((uv - 0.5) * 1.4)) * 0.06;
  bg *= vig;

  fragColor = vec4(bg, 1.0);
}`

function compile(type, src) {
  const s = gl.createShader(type)
  gl.shaderSource(s, src)
  gl.compileShader(s)
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
    console.warn('[LiquidGlassBg] shader:', gl.getShaderInfoLog(s))
    gl.deleteShader(s)
    return null
  }
  return s
}

function buildProgram() {
  const vs = compile(gl.VERTEX_SHADER, VS)
  const fs = compile(gl.FRAGMENT_SHADER, FS)
  if (!vs || !fs) return null
  const p = gl.createProgram()
  gl.attachShader(p, vs)
  gl.attachShader(p, fs)
  gl.linkProgram(p)
  gl.deleteShader(vs)
  gl.deleteShader(fs)
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
    console.warn('[LiquidGlassBg] link:', gl.getProgramInfoLog(p))
    return null
  }
  return p
}

let uniforms = {}
let vaoRef = null
let bufferRef = null

function setupGeometry() {
  vaoRef = gl.createVertexArray()
  gl.bindVertexArray(vaoRef)
  const buf = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, buf)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
  const loc = gl.getAttribLocation(program, 'aPos')
  gl.enableVertexAttribArray(loc)
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
  gl.bindVertexArray(null)
  bufferRef = buf
}

function cacheUniforms() {
  uniforms = {
    res: gl.getUniformLocation(program, 'uRes'),
    time: gl.getUniformLocation(program, 'uTime'),
    pos: gl.getUniformLocation(program, 'uPos'),
    size: gl.getUniformLocation(program, 'uSize'),
    round: gl.getUniformLocation(program, 'uRound'),
    color: gl.getUniformLocation(program, 'uColor'),
    blur: gl.getUniformLocation(program, 'uBlur'),
    count: gl.getUniformLocation(program, 'uCount'),
    lightPos: gl.getUniformLocation(program, 'uLightPos'),
  }
}

function resize() {
  if (!gl || !canvasRef.value || !program) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(1, Math.floor(window.innerWidth * dpr))
  const h = Math.max(1, Math.floor(window.innerHeight * dpr))
  const canvas = canvasRef.value
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w
    canvas.height = h
    canvas.style.width = window.innerWidth + 'px'
    canvas.style.height = window.innerHeight + 'px'
  }
  gl.viewport(0, 0, w, h)
}

function frame(now) {
  if (disposed || !gl || !program) return
  if (!startTime) startTime = now
  const t = (now - startTime) / 1000

  /* 平滑跟随鼠标 */
  lightX += (targetX - lightX) * 0.06
  lightY += (targetY - lightY) * 0.06

  const canvas = canvasRef.value
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = canvas.width
  const h = canvas.height
  const scale = Math.min(w / 1440, h / 900)
  const baseScale = Math.max(0.55, scale)

  const pos = new Float32Array(24)
  const size = new Float32Array(16)
  const round = new Float32Array(8)
  const color = new Float32Array(24)
  const blur = new Float32Array(8)

  for (let i = 0; i < BLOBS.length; i++) {
    const b = BLOBS[i]
    const drift = props.reduced ? 0 : Math.sin(t * 0.22 + b.phase) * b.amplitude
    const mx = props.reduced ? 0 : (lightX - 0.5) * b.mouseForce * props.mouseForce
    const my = props.reduced ? 0 : (lightY - 0.5) * b.mouseForce * props.mouseForce
    const px = (b.baseX + drift + mx) * w
    const py = (b.baseY - drift + my) * h
    pos[i * 3] = px
    pos[i * 3 + 1] = py
    pos[i * 3 + 2] = 0
    size[i * 2] = b.w * baseScale * (w / (1440 * dpr))
    size[i * 2 + 1] = b.h * baseScale * (h / (900 * dpr))
    round[i] = b.round
    color[i * 3] = b.color[0]
    color[i * 3 + 1] = b.color[1]
    color[i * 3 + 2] = b.color[2]
    blur[i] = b.blur * baseScale
  }

  gl.useProgram(program)
  gl.bindVertexArray(vaoRef)
  gl.uniform2f(uniforms.res, w, h)
  gl.uniform1f(uniforms.time, t)
  gl.uniform3fv(uniforms.pos, pos)
  gl.uniform2fv(uniforms.size, size)
  gl.uniform1fv(uniforms.round, round)
  gl.uniform3fv(uniforms.color, color)
  gl.uniform1fv(uniforms.blur, blur)
  gl.uniform1i(uniforms.count, BLOBS.length)
  gl.uniform2f(uniforms.lightPos, lightX, lightY)
  gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
  gl.bindVertexArray(null)

  raf = requestAnimationFrame(frame)
}

function init() {
  const canvas = canvasRef.value
  if (!canvas) return
  gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: false, antialias: true })
  if (!gl) {
    console.warn('[LiquidGlassBg] WebGL2 unavailable, fallback to CSS gradient')
    canvas.style.display = 'none'
    return
  }
  program = buildProgram()
  if (!program) return
  cacheUniforms()
  setupGeometry()
  resize()

  onResize = () => resize()
  window.addEventListener('resize', onResize)

  onMove = (e) => {
    let x, y
    if (e.touches) {
      x = e.touches[0].clientX
      y = e.touches[0].clientY
    } else {
      x = e.clientX
      y = e.clientY
    }
    targetX = x / window.innerWidth
    targetY = 1 - y / window.innerHeight
  }
  onLeave = () => {
    targetX = 0.32
    targetY = 0.28
  }
  window.addEventListener('mousemove', onMove, { passive: true })
  window.addEventListener('touchmove', onMove, { passive: true })
  window.addEventListener('mouseleave', onLeave)

  if (props.reduced) {
    /* 静止帧：不启动循环，画一帧即可 */
    frame(startTime || performance.now())
  } else {
    raf = requestAnimationFrame(frame)
  }
}

function destroy() {
  disposed = true
  cancelAnimationFrame(raf)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('mousemove', onMove)
  window.removeEventListener('touchmove', onMove)
  window.removeEventListener('mouseleave', onLeave)
  if (gl) {
    if (bufferRef) gl.deleteBuffer(bufferRef)
    if (vaoRef) gl.deleteVertexArray(vaoRef)
    if (program) gl.deleteProgram(program)
    gl = null
  }
}

onMounted(init)
onBeforeUnmount(destroy)
</script>

<template>
  <canvas ref="canvasRef" class="liquid-glass-bg" aria-hidden="true"></canvas>
</template>

<style scoped>
/* 兜底：WebGL2 不可用时用静态渐变顶上 */
.liquid-glass-bg {
  position: fixed;
  inset: 0;
  /* 必须是负层级：与 GradientASCII 一致。
     z-index:0 会让画布与普通 static 内容同层，卡片因 backdrop-filter
     被提升为合成层反而显示在上面，问候语等纯文本会被整块盖住。 */
  z-index: -1;
  display: block;
  pointer-events: none;
  background:
    radial-gradient(60% 50% at 24% 18%, rgba(255, 255, 255, .92), rgba(255, 255, 255, 0) 62%),
    radial-gradient(55% 48% at 78% 66%, rgba(234, 238, 244, .85), rgba(234, 238, 244, 0) 64%),
    radial-gradient(50% 44% at 60% 88%, rgba(242, 245, 249, .60), rgba(242, 245, 249, 0) 60%),
    linear-gradient(160deg, #f0f2f5 0%, #edeff3 48%, #f0f1f4 100%);
}
</style>
