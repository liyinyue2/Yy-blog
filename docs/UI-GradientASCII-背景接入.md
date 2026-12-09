# GradientASCII 背景接入（个人数字空间）

> 日期：2026-12-07
> 组件：React Bits `GradientASCII`（JS-CSS 变体）
> 注册表：`https://reactbits.dev/r/GradientASCII-JS-CSS.json`
> 接入位置：登录后的 `/space` 全屏背景

---

## 一、技术判断

原组件是 **React + WebGL2**（`'use client'`、`useEffect/useRef`、JSX），注册表 `dependencies` 为空，实际依赖只有 `react` 与浏览器 WebGL2。本项目是 **Vue 3 + Vite**，直接执行：

```bash
npx shadcn@latest add @react-bits/GradientASCII-JS-CSS
```

会新增 `.jsx` 文件与 React 运行时，而当前 Vite 没有 React 插件，组件无法挂载到 Vue 页面。

因此采用**等价移植**，不引入 React：

- 保留原组件的全部四个着色器（`FIELD` / `HALO` / `BLUR` / `COMPOSITE`）、颜色空间转换、字符图集、鼠标轨迹扰动、点击波纹、`ResizeObserver` / `IntersectionObserver`、卸载时 GL 资源释放；
- 只把 React 的 `props / useRef / useEffect` 映射为 Vue 的 `defineProps / ref / onMounted / onBeforeUnmount / watch`；
- 默认值与 clamp 规则保持一致；
- 使用组件默认深色形态（黑底 + 蓝白 ASCII），不为浅色主题改写 `lightMode`；
- 为深色背景单独调整无底板文字（问候语 / 时钟）与侧栏不透明度，保证正文可读。

---

## 二、改动文件

| 文件 | 改动 |
|---|---|
| `frontend/src/components/GradientASCII.vue` | 新增；Vue 3 移植版，WebGL2 + 原着色器 |
| `frontend/src/space/SpaceShell.vue` | 异步引入组件；在 `.space-shell` 内增加固定背景层；新增 `.space-ascii-bg` 定位样式 |
| `frontend/src/styles/space-jelly.css` | `.space-shell` 增加 `position: relative; isolation: isolate`，底色改为近黑 `#02040a`；移除旧 `space-bg.webp` 城市图；深色背景下的问候语/时钟改浅色、侧栏提高不透明度 |
| `tests/test_ui_gradient_ascii.py` | 新增 9 项源码契约测试 |

### 接入参数

```vue
<GradientASCII
  :colors="['#1e3fd8', '#f6f8ff', '#a5d8ff', '#38bdf8']"
  shape="horizon"
  characters=" =+xX0S8#@"
  :cell-size="18"
  :density="0.8"
/>
```

五项配置与需求给定值完全一致，未覆写组件默认值；因此呈现组件默认的深色形态（黑色透明区 + 蓝白 ASCII 渐变）。

### 层叠与性能

- 外层 `.space-ascii-bg` 固定为 `position: fixed; inset: 0; z-index: -1; pointer-events: none`；
- `.space-shell` 通过 `isolation: isolate` 建立层叠上下文，背景位于父背景之上、内容之下；
- 组件用 `defineAsyncComponent` 异步加载，单独打包为 `GradientASCII-*.js`（22.34 kB / gzip 8.22 kB），公开博客面不为它增加首屏负担；
- WebGL2 不可用时组件静默不渲染，`.space-shell` 的近黑底色作为兜底。

---

## 三、验证

| 项目 | 结果 |
|---|---|
| 前端构建 | 通过；主包 200.87 kB，背景组件独立分包 22.34 kB |
| 真实浏览器渲染 | canvas 1440×900，`webgl2: true`，`sidebar/body` 均在 |
| 控制台 | 0 条脚本错误 |
| 动画 | 间隔 700ms 的两帧截图哈希不同，确认 RAF 在更新 |
| 路由切换 | `/space/dashboard` → `/space/notes`，画布保持 1 个且 WebGL2 上下文有效 |
| 深色可读性 | 问候语/时钟计算色 `rgb(244,247,255)`；空间底色 `rgb(2,4,10)`；侧栏 `rgba(248,251,255,.94)` |
| 移动端 | 画布 390×844，背景不拦截指针；`/space/notes` 页面仍有 12px 横向溢出，与背景层无关，属既有布局问题 |
| 契约测试 | `tests/test_ui_gradient_ascii.py` 9 通过 / 0 失败 |

> 构建说明：当前沙箱对 `dist/` 的批量删除有安全拦截，`npm run build` 会在 `prepare-out-dir` 阶段报 `SAFE_DELETE_BULK_CONFIRM_REQUIRED`；本次使用等价的 `npx vite build --emptyOutDir false` 完成构建，保留旧哈希产物不影响 `index.html` 引用。正常环境直接 `npm run build` 即可。

## 七、2026-12-07 重设计后的调整（v3）

深色液态重设计把背景从"主角"降为"氛围"，参数与层叠改为：

| 项 | 值 | 原因 |
| --- | --- | --- |
| `glyph-opacity` | `0.38` | 原默认 0.85，亮字在卡片后形成噪点 |
| `gradient-opacity` | `0.30` | 原 0.90，蓝白渐变在页面上半部烧出一条亮带 |
| `glow` / `grain` | `0.06` / `0.03` | 光晕只保留一点体积感 |
| `.ascii-scrim` | 径向 0.30→0.82 + 纵向 0.50→0.74 | 中心保留可辨字形，四周压暗把视线收回内容 |

底色仍为 `#02040a`。深色面板的层级改由 `space-liquid.css` 负责，详见
`docs/UI-深色液态重设计.md`。

### v3 最终值

| 项 | 值 |
| --- | --- |
| 调色板 | `#123a7a / #2f6fb8 / #54a0e0 / #8ccbff`（去掉近白 `#f6f8ff`） |
| `glyph-opacity` / `gradient-opacity` | `0.08` / `0.10` |
| `glow` / `grain` | `0.04` / `0.03` |
| 遮罩 | 不再按高度裁切（会留横向接缝），改为顶部冷光渐变 |
