# UI · 液态玻璃按钮与标签规范（固定标准）

> **生效**：2026-12-08 16:40 固定；2026-12-09 用户再次确认并永久保存："保存此样式，后面全部的标签和按钮都延用这个"。
> **范围**：个人数字空间（`.space-shell` 内）的全部标签与按钮；公开博客面不受影响。
> **样式源头**：`frontend/src/components/vue-bits/GlassSurface.vue`（vue-bits 官方 GlassSurface，源码未改）+ 其封装 `GlassButton.vue`。`frontend/dist` 已由该标准构建。

## 1. 组件清单

| 组件 | 路径 | 用途 |
|---|---|---|
| GlassSurface | `components/vue-bits/GlassSurface.vue` | 官方玻璃基座；三模式：webgl（需 backdrop 媒体）/ svg 折射（液态玻璃，默认路径）/ fallback 毛玻璃（`plain`/refraction=false 时） |
| GlassButton | `components/vue-bits/GlassButton.vue` | 主按钮封装：内层原生 button 外观清零，只传尺寸 props |
| GlassIconButton | `components/glass/GlassIconButton.vue` | 图标微钮（slot 图标，stroke currentColor） |
| GlassNavigationItem / GlassShortcut | `components/glass/` | 侧栏导航 / 快捷启动瓷砖 |
| GlassCard | `components/vue-bits/GlassCard.vue` | 卡片基座；**refraction=true 液态玻璃**（用户裁决：要液态玻璃、不要磨砂） |

## 2. 按钮规范（新增按钮必须遵守）

1. **必须用 GlassButton / GlassIconButton**（或 GlassSurface 直用做特殊几何，先例 `SpaceDashboard.vue:301-309` 的 tick）。不再新增 `g-btn` 类配方写法；全局 CSS 里残留的 `.g-btn` 配方视为死规则，只删不增。
2. **尺寸**：`:width` = 18×CJK 字数 + 16，向上取 4 的倍数（2 字→52、4 字→88、中英混合按字符计）；`:height` 主按钮 30-34、行内微钮 20-28；`:radius` 8-12。
3. **折射档位**：固定工具条按钮保留官方 SVG 折射；**滚动列表 / 抽屉内按钮必须 `plain`**（Chromium 对 svg 折射每滚动帧软件光栅化，历史探针 ~27% 帧时长）。
4. **墨色层级**：primary 用 scoped `:deep(.gs-btn){color:#dbe7ff;font-weight:500}`；danger 用 `#fca5a5`；浅色抽屉（PlanDetailDrawer）primary 例外 `#20242c`。
5. **表单主操作**：`type="submit"`；行 hover 显形等交互类名（如 `.todo-del` opacity 0 → hover/focus-within 显形）迁移时原样保留在包裹层。
6. **不迁移例外**（保留原生写法，勿"统一"）：带 `.on` 选中态的分段 chip/tab（`v-slide-ball` 指令依赖原生 button 直接子元素几何）、纯文字链（`link-btn`/`ghost-danger`/`wr-today`）、label 文件上传触发器、`select`、登录门 submit、搜索结果行。

## 3. 标签规范

- `g-tag` 6 变体深色覆盖齐全（`space-light.css` 第 17 节末）：默认/`p-normal`=中性白玻璃、`accent`=蓝紫、`p-important`=亮紫、`p-urgent`/`danger`=亮红、`chip.on`=亮玻璃珠。
- 新增标签变体必须同步在 `space-light.css` 加深色覆盖，不许漏到全局浅色配方。
- 大面积卡面色散归零（red/green/blue-offset=0）防彩虹星芒；小按钮可保留官方默认色散出液态质感。

## 4. 卡片与背景基线

- 卡片 = GlassCard（refraction=true）。回退路径仅一条：滚动实测卡顿时把 `GlassCard.vue` 的 refraction 改回 false（fallback 毛玻璃），见 `space-light.css` 第 5 节注释；除此之外不许自改。
- 背景 = PixelSnow 官方默认（黑底白雪花）+ `SpaceShell.vue` 的 `.space-aurora` 光晕场（fixed, z-index:-1）。

## 5. 迁移先例索引（写新页面照抄）

`SpaceTodos.vue`（tick 直用 GlassSurface + 键盘可达）、`SpaceAlerts.vue`、`SpaceNotes.vue`、`SpaceBookmarks.vue`、`SpaceProfile.vue`、`SpaceAiChat.vue`、`KnowledgeLinks.vue`、`admin/panels/` 14 文件 62 按钮。迁移时同步删除对应死规则（各文件头部注释有记录）。

## 6. 验收流程

1. `cd frontend && npx vite build --emptyOutDir false`（emptyOutDir safe-delete 在 Windows 会 ETIMEDOUT，必须带该 flag）。
2. 3002 每请求从磁盘读 dist，改产物无需重启；浏览器 **Ctrl+F5**（旧标签页缓存旧 bundle）。
3. 截图验证用 `.run/` 下 playwright 脚本（msedge 回落 chrome）；3002 由 watchdog 守护，**只停自己起的 3003+ 测试实例**。
4. 动后端/数据时照 AGENTS.md 铁律用 `DATABASE_DIR` 隔离库。


---

## MagicBento 卡片玻璃配方（2026-12-09）

/space 工作台首页（SpaceDashboard.vue）已重建为单个 MagicBento 便当格（组件 vendored 自
[DavidHDev/vue-bits](https://github.com/DavidHDev/vue-bits)，MIT，位于
frontend/src/components/vue-bits/MagicBento.vue）。本节记录该网格的玻璃配方，后续卡片式组件照此办理。

### 1. 主题变量覆盖（frontend/src/styles/magic-bento-glass.css）

MagicBento 的 THEMES 由组件以 inline style 写在根节点上（rootStyle computed），
普通 CSS 覆盖不了——必须 `.mb-glass` 作用域 + `!important`（main.js 在 space-light.css 之后导入）：

| 变量 | 值 | 说明 |
|---|---|---|
| `--mb-surface` | `linear-gradient(180deg, rgba(30,36,52,0.50) 0%, rgba(15,21,34,0.42) 100%)` | 卡片底，对齐液态玻璃卡片配方（space-light.css §5） |
| `--mb-edge` / `--mb-highlight` | `rgba(255,255,255,0.09)` / `rgba(255,255,255,0.14)` | 边框 / 高光 |
| `--mb-shadow` | （沿用组件默认，不覆盖） | — |
| `--mb-tile` / `--mb-tile-edge` / `--mb-tile-highlight` | `linear-gradient(180deg, rgba(255,255,255,0.07), rgba(255,255,255,0.03))` / `rgba(255,255,255,0.09)` / `rgba(255,255,255,0.14)` | 瓦片内衬 |
| `--mb-well` / `--mb-well-edge` | `rgba(255,255,255,0.03)` / `rgba(255,255,255,0.06)` | 凹槽区 |
| `--mb-ink` / `--mb-muted` / `--mb-faint` | `#e8eefc` / `rgba(232,238,252,0.62)` / `rgba(232,238,252,0.32)` | 文字三级色 |
| `--mb-line` | `rgba(232,238,252,0.10)` | 分隔线 |
| `--mb-secondary` / `--mb-secondary-ink` | `#9fb0cc` / `#10141c` | 次级色及其文字色 |

另加 `.mb-glass .magic-bento__card { backdrop-filter: blur(10px) saturate(1.4); }`（含 -webkit- 前缀）——
refraction 模式卡片背景透明时，该 blur 保留作底。

### 2. refraction 折射层

组件新增 `refraction?: boolean`（默认 false）。为 true 时：

- 卡片根节点带 `data-refract`，`.magic-bento__card[data-refract] { background: transparent; }` 置空底色；
- 在 `.magic-bento__content` 之前渲染 vendored GlassSurface 作为 `absolute inset-0` 层
  （`.magic-bento__refract`，z-index:0 低于 content 的 z-index:2），参数照 GlassCard 大卡配方：
  `width/height 100%`、`:border-radius="radius"`、`:background-opacity="0.1"`、`:refraction="true"`、
  RGB 色散归零（`:red-offset="0" :green-offset="0" :blue-offset="0"`）。

用法：`<MagicBento class="mb-glass" :refraction="true" …>`（实际生效与否由全局开关决定）。

**折射性能裁决（2026-12-09，终版）**：用户裁决——开关全局、不做滚动隐藏。
① 全局开关：界面设置开/关（localStorage.refraction，默认开），`glass/refraction.js` 提供响应式源，
GlassSurface 全局读取：关时全站玻璃面（首页便当格、GlassCard 卡片、抽屉）走磨砂 fallback；
② 开时折射常开（含滚动中），三通道色散偏移全 0 仍走单通道折叠（monoDisplacement，成本省约 2/3）；
③ data-scrolling 滚动隐藏机制已按裁决移除。
Playwright 实测：三通道+不隐藏 idle 82.66ms / scroll 96.82ms；单通道折叠+不隐藏（现态）idle 20.17ms / scroll 24.39ms
（≈41fps，10/82 长帧），关态 60fps。开态以滚动流畅度换效果，由用户按偏好选择。
低密度网格（卡片少、或非滚动区）仍可直接开启折射。

**折射层柔化裁决（2026-12-09）**：用户验收质问「好看吗」——折射层位移采样的是未模糊的雪背景，
1x 下雪花像素簇清晰贴在卡片内容（含半透明 pill/芯片）上，读作脏点。裁决：`.magic-bento__refract`
（MagicBento.vue scoped）加 `filter: blur(6px)`，把位移结果柔化为焦外光斑（与用户此前批准的
.card 磨砂玻璃参照一致），边缘弯折感保留。验证：look-1x-card.png / fin-bento-full.png 干净，UI 契约 69/0。

### 3. 按格动态插槽

item 的 `content == null` 时，`.magic-bento__content` 渲染
`<slot :name="String(index)" :item="entry">`，index 为 item 在 items 数组中的位置；
组件内置 header/visual/text 模板只作插槽 fallback。`content != null` 时仍优先 MagicBentoNodeView。

用法（SpaceDashboard 共 10 个插槽，序号 = BENTO_ITEMS 顺序）：

```html
<MagicBento :items="BENTO_ITEMS" …>
  <template #0> …第 0 个 item 的 widget markup… </template>
  <template #3> … </template>
</MagicBento>
```

注意：MagicBento 卡片没有 `.card` 类，旧 `.card h3` 标题样式及其暗色覆盖不再命中——
SpaceDashboard.vue 以 scoped `.dash h3 { font-size:13.5px; font-weight:600; color:#f2f6ff; margin:0 0 10px; }`
重声明。widget 内按钮仍按本文 §2 规则（GlassButton/GlassIconButton）；原文引用的
tick/dismiss 先例（SpaceDashboard.vue:301-309）已移入对应 MagicBento 插槽，行号过期。

### 4. 来源致谢

MagicBento 组件 vendored 自 **DavidHDev/vue-bits**（MIT License）。本项目适配：
移除 @hugeicons/vue 与 @hugeicons/core-free-icons 依赖（改为内联 GLYPH_PATHS SVG 注册表，
九个键：git/check/slack/github/figma/notion/sparkles/key/fingerprint）；新增 refraction 属性与按格插槽；
其余逻辑保持原样。

## 5. 泡膜控件（soap-bubble，2026-12-09 起）

按钮 / 图标按钮 / 搜索栏 / 弹层菜单 / 开关 / 滑块六类控件改用 reactdrops 的 soap-bubble
泡膜材质（Vue 移植，组件在 `frontend/src/components/soap-bubble/vue/`）。2026-12-09 二次裁决：
pill / 矩形宿主（GlassButton / SoapBubbleSearch / SoapBubbleMenu）上 shader 固有的膜内缘环
读作「内框」，底座回退 space-light.css 第 18 节批准的 CSS 深色液态玻璃配方；泡膜仅保留在
开关与滑杆 thumb 上。`plain` 语义为
「不接指针悬停抬升」（滚动列表 / 抽屉内仍必须 plain）。

| 控件 | 组件 | 接线点 |
|---|---|---|
| 按钮 / 图标按钮 | GlassButton / GlassIconButton（均 CSS 液态玻璃底座；图标钮圆 silhouette 999px） | 全站 220 处消费 |
| 搜索栏 | SoapBubbleSearch（CSS 液态玻璃底座） | SpaceShell 顶栏（`@focusin` 接开合、Ctrl+K 走 wrapper querySelector） |
| 弹层菜单 | SoapBubbleMenu（受控 open，CSS 液态玻璃底座） | 搜索弹层 `#panel`；面板撑满搜索框宽（SpaceShell scoped `:deep`） |
| 开关 | SoapBubbleToggle | AssistantSettings 六项（`:checked` + `@update:checked`，勿裸 v-model:checked） |
| 滑块 | SoapBubbleSlider | NowPlaying 进度/音量、PlayerBar 顶边改进流通栏 `.mp-seek` + 音量 |

偏差记录：① SoapBubbleMenu 不做源组件 ~280 行 trigger→panel 形态 morph（受控 open + 开合过渡）；
② radius 直写 px（源用 em）；③ 滑杆 from/to 经 canvas fillStyle 解析，CSS var() 不生效，
必须给具体色值（np 白渐变 rgba(255,255,255,.92)→.16；mp 用 tokens #1e293b / rgba(0,0,0,.14)）；
④ PlayerBar 顶边 absolute 细线改入流通栏行（泡膜滑杆高 44px，absolute 会遮按钮截点击），
代价是播放条增高一行；⑤ 组件 css `min-width:7.5rem` 在 flex 行内过宽，消费方 scoped 覆盖；
⑥ 2026-12-09 用户裁决：小尺寸控件上虹彩边缘环读作"内框"——系统默认材质调为
iridescence 0.5 / dispersion 0.25 / glintIntensity 0.5（use-soap-bubble.ts
soapBubbleSystemDefaults）；搜索框内框另因 space-light.css:849 input 通配 !important，
bubble-skin.css 顶层双类名 (0,5,1) 覆盖压过。
⑦ 2026-12-09 用户二次裁决：pill / 矩形宿主的膜内缘环无法用材质归零消除——renderer
tuning clamp 拦截 thickness/filmScale 归零值（像素零变化实验证实），故 GlassButton /
SoapBubbleSearch / SoapBubbleMenu（trigger+panel）回退 space-light.css 第 18 节 CSS 深色
液态玻璃底座；泡膜仅保留圆形图标钮、开关与滑杆 thumb（圆 silhouette 下环贴边读作膜 rim）。
⑧ 2026-12-09 用户侧栏截图再指内框：DPR4 归因实验（隐藏 canvas/图标二分 + 材质 refraction/seeThrough/mirage 归零像素几乎零变化）证实小宿主泡膜
除内缘环外还有静态亮斑，均读作内框 → GlassIconButton 回退 CSS 液态玻璃圆底座（999px），
泡膜仅保留开关与滑杆 thumb（control canvas 8 = 开关 6 + 滑杆 2）。

来源与许可：soap-bubble vendored 自 reactdrops.dev（ReactDrops Component License 1.0，
允许 End Product 集成、禁止再分发为组件库/模板）；GL/film/renderer/motion/shaders 原样复用，
React 壳替换为 Vue composable（use-soap-bubble.ts）。

验证：UI 契约测试 69/0（test_ui_space_liquid 30 / space_bg 12 / bubble_skin 13 / soap_bubble 14）；
.run/probe_bubble.py 实测 surface 膜 0（按钮/搜索/菜单全 CSS）、control canvas 8（开关 6 + 滑杆 2）、搜索弹层 1、助手开关 6、音乐滑杆 2。

