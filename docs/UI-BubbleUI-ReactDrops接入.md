# Bubble UI（ReactDrops soap-bubble）接入

> 日期：2026-12-07
> 注册表：`https://reactdrops.dev/r/soap-bubble.json`
> 组件：Bubble UI（`soap-bubble`），ReactDrops Component License 1.0
> 页面：`/space/bubble`（工具箱 → Bubble UI）

---

## 一、接入方式

该组件是 **React UI 系统**：9 个文件、约 250KB，包含共享 WebGL 上下文、背板捕获、
菜单/搜索/开关/滑块等组件与 React 状态机。项目主框架是 Vue 3，直接运行 React 注册项
不会挂载，但把 53KB 的 React 层重写为 Vue 会丢失共享材质上下文、键盘/减弱动效等
细节。

因此采用 **React 岛**：

- 注册表文件 **原样复制** 到 `frontend/src/components/soap-bubble/`，许可证头完整保留；
- 安装 `react@19.3.1`、`react-dom@19.3.1`、`html-to-image@1.11.13`（注册表声明依赖）；
- 安装 `@vitejs/plugin-react` 仅用于 `.jsx/.tsx` 转换，Vue 仍是主框架；
- `frontend/src/space/SpaceBubble.vue` 用 `createRoot` 挂载、`unmount` 销毁；
- `frontend/src/react/SoapBubbleDemo.jsx` 按需求示例组织控件与材质配置。

`npx shadcn@latest add https://reactdrops.dev/r/soap-bubble.json` 未直接执行：项目没有
`components.json`，shadcn 会尝试初始化 React/Tailwind 工程；本次按注册表 `files`
逐字复制并安装其 `dependencies`，结果等价且不污染 Vue 配置。

---

## 二、材质与主题

主题跟随宿主：`html[data-theme="dark"]` 或系统深色 → dark（Rainbow glass），
否则 light（Light glass）。页面自身也写入 `data-theme`，组件的 `useColorScheme`
与材质 props 同步切换。

### Light（批准默认）

`glass 0.95 · iridescence 0.5 · filmScale 4.85 · oilOpacity 1 · oilCoverage 0.73 ·
oilEdge 18 · oilEdgeFade 2.33 · clearCenter 0.57 · thickness 480 · drainage 0.35 ·
swirl 0.5 · reflectivity 1.3 · refraction 0.15 · dispersion 1 · bevel 14`

### Dark（批准默认）

`glass 0.95 · iridescence 2 · filmScale 4.85 · oilOpacity 1 · oilCoverage 1 ·
oilEdge 18 · oilEdgeFade 1 · clearCenter 0.73 · thickness 480 · drainage 0.35 ·
swirl 0.5 · reflectivity 1.3 · refraction 0.15 · dispersion 1 · bevel 14`

### 示例光照/反射（原样保留）

`windowLength 1.3 · windowMargin 0.85 · windowBend 0.75 · windowSize 0.75 ·
windowWidth 0.8 · windowGradient 0.96 · windowHead 0.7 · windowTail 0.6 ·
glintSize 1.65 · glintIntensity 0 · glintDistance -0.45 · glintHeight 0.65 ·
windowIntensity 0.85 · windowTwin false · bottomShadeColor #ffffff`

用户显式修改任一 Oil 控制时，应直接覆盖对应字段；本实现按对象展开保留显式值，
未被覆盖的字段才落到 light/dark 批准默认。

---

## 三、示例内容

页面按需求示例渲染：

- `SoapBubbleMenu`：round、`•••`、`triggerLabel="More"`、两项菜单；
- `SoapBubbleIconButton`：相机、绿色 `+`（`tint="rgb(52 199 89)"`、`opacity=0.92`）；
- `SoapBubbleSearch`：`placeholder="Search"`；
- `SoapBubbleToggle`：Wi-Fi，`scale=2.75`；
- `SoapBubbleSlider`：Volume，`from="#0a84ff"`、`scale=3`；
- `SoapBubbleButton`：Continue；
- 外层 `SoapBubbleMaterial backdrop={page}`，背板为页面自身，rim 镜像页面内容。

---

## 四、全站控件皮肤（个人数字空间）

为让个人数字空间的原生控件与 Bubble UI 一致，新增
`frontend/src/styles/bubble-skin.css`，在 `main.js` 最后加载：

- 作用域：`@scope (.bubble-skin)`，只有 `.space-shell`、`.space-gate` 和助手面板
  `.dock-panel` 挂了 `bubble-skin` 类；**公共博客展示区不加载、不受影响**。
- 覆盖：所有 button（排除 Bubble UI 自身控件与导航行）、圆形图标按钮、
  `input[type=search]` 与 `.ts-field`、`.search-pop` 弹出菜单、`.as-switch` 开关、
  `input[type=range]` / `.mp-edge` / `.np-range` 滑块。
- 主操作蓝玻璃、危险操作红玻璃、`.dock-btn.on` / `.top-icon.on` 蓝色激活态；
  基础规则用 `:where()` 压低特异度，保证变体可覆盖。
- 深色 ASCII 背景上的 `.space-page`、`.admin-content`、`.ai-page` 增加浅色玻璃底板，
  解决标题/空状态深色文字不可读。
- 包含 `prefers-reduced-motion` 与 `prefers-reduced-transparency` 回退。
- `@scope` 需要现代浏览器（Chrome 118+ / Safari 17.4+ / Firefox 128+）；不支持时
  皮肤整体不生效，公共博客与站点功能不受影响。

## 五、兼容性补丁

| 问题 | 处理 |
|---|---|
| 站点 CSP `connect-src 'self'` 阻止 html-to-image 读取 Google Fonts CSS/字体，控制台报错 | 在 `soap-bubble-gl.ts` 的两次 `toCanvas` 调用加 `skipFonts: true`，并移除远程 `fontEmbedCSS` 读取；仅影响背板截图字体内嵌，不影响气泡着色器 |
| 深色主题下浏览器给 search `input` 加浅色底/白边 | `SpaceBubble.vue` 对 `.soap-bubble-search-input` 强制透明背景、无边框、继承文字色 |

其余源码未改：光谱薄膜干涉、重力排液、Marangoni 漩涡、正/倒影、rim 镜像、
液态玻璃混合、共享 WebGL、滑块拇指折射、指针晃动/按压回弹、键盘与
`prefers-reduced-motion` 均由原组件继续提供。

---

## 六、验证

| 项目 | 结果 |
|---|---|
| 前端构建 | 通过；`SpaceBubble` 懒加载分包 321.96 kB（gzip 103.68 kB），主包 201.09 kB 未受影响 |
| 浅色主题 | `data-theme=light`，页面底色 `rgb(247,247,248)`；6 个 surface、1 个 range、1 个 switch 正常渲染 |
| 深色主题 | 切换 `html[data-theme=dark]` 后页面底色 `rgb(11,12,16)`、文字 `rgb(244,246,251)`；Rainbow 预设正常 |
| 键盘 | 菜单 Enter 打开；开关 Space 切换 `true→false`；滑块 ArrowRight `40→41` |
| 减弱动效 | `reduced_motion=reduce` 下正常渲染，0 控制台错误 |
| 路由生命周期 | 离开 `/space/bubble` 后 surface 归零，返回后重建 6 个，0 错误 |
| 控制台 | 修复 CSP 字体读取与搜索框样式后 0 错误 |
| 全站皮肤·个人空间 | 工作台/知识库/文章管理/AI 对话均应用气泡按钮、圆形图标、搜索胶囊、蓝玻璃主按钮；知识库/文章/AI 页标题与空状态可读 |
| 全站皮肤·开关 | `.as-switch` 计算尺寸 52×30，绿色轨道 + 白色玻璃旋钮 |
| 全站皮肤·菜单 | 搜索下拉 `.search-pop` 计算圆角 22px、气泡渐变底与玻璃阴影 |
| 全站皮肤·范围 | 公共博客首页与音乐页保持原样；皮肤仅作用于 `.bubble-skin` 子树 |
| 全站皮肤·移动端 | 390×844 下 `scrollWidth=390`，无横向溢出，Dock 图标与搜索可用 |
| 契约测试 | `tests/test_ui_soap_bubble.py` 14 通过；`tests/test_ui_bubble_skin.py` 13 通过 |

> 构建说明：沙箱对 `dist/` 批量删除有安全拦截，使用 `npx vite build --emptyOutDir false`；
> 正常环境直接 `npm run build` 即可。
