# 智序空间 · 浅蓝淡紫液态玻璃重设计（2026-12-08）

## 一、任务来源

用户要求把空间首页升级为「高端科技感的液态玻璃个人数字空间」，浅蓝淡紫配色，
并指定先研究四个开源项目再实施：

1. Liquid-Glass-Vue（mianbeishiwole）— Vue 3，零运行时依赖，MIT（README 声明）
2. Nimu Glass UI（NimuStudio）— 纯 HTML/CSS/JS，零依赖，MIT
3. Glass UI（mkbabb）— Vue 3.5 + reka-ui + Tailwind v4，MIT
4. Glass UI Kit（ziyarago）— Vue 3 + TS + Tailwind，MIT

## 二、复用决策

| 项目 | 结论 | 理由 |
|---|---|---|
| **Nimu Glass UI** | **采用**（配色 + 玻璃 CSS + 背景着色器） | MIT、零依赖、配色正好是浅蓝淡紫 |
| **Liquid-Glass-Vue** | **采用**（GlassSearchBar / GlassCard / GlassPanel / useGlass） | 纯 Vue 3 SFC，组件精简，可直接复制 |
| Glass UI Kit | 不引入，仅参考 StatsCard 结构 | 绑定 Tailwind + echarts + pinia + vue-i18n，改动过大 |
| mkbabb/glass-ui | 不引入 | 依赖 Tailwind v4 + reka-ui + 多个私有包 |

## 三、落地内容

### 新增文件

| 文件 | 作用 | 来源 |
|---|---|---|
| `frontend/src/components/liquid-glass/LiquidGlassBg.vue` | 全屏液态玻璃背景 | Nimu `liquid-glass.js` 着色器移植（WebGL2 + SDF 超椭圆 + Fresnel + 鼠标光源），去掉 modal 耦合 |
| `frontend/src/components/liquid-glass/GlassSearchBar.vue` | 玻璃搜索框 | Liquid-Glass-Vue，改淡紫聚焦光晕，暴露 focus/select 供 Ctrl+K |
| `frontend/src/components/liquid-glass/GlassCard.vue` | 玻璃卡片 | Liquid-Glass-Vue |
| `frontend/src/components/liquid-glass/GlassPanel.vue` | 玻璃面板 | Liquid-Glass-Vue |
| `frontend/src/components/liquid-glass/useGlass.js` | 光照 composable | Liquid-Glass-Vue，默认值改浅蓝淡紫 |
| `frontend/src/styles/liquid-glass.css` | 玻璃基础层（token + `.glass`） | Liquid-Glass-Vue `glass.css`，作用域限定 `.lg-scope` |
| `frontend/src/styles/space-light.css` | 浅蓝淡紫最终视觉层 | 本项目，覆盖 `space-liquid.css` 深色层 |

### 修改文件

| 文件 | 改动 |
|---|---|
| `frontend/src/main.js` | 加载顺序：`space-liquid → liquid-glass → space-light`（浅色层最后） |
| `frontend/src/space/SpaceShell.vue` | 背景由 `GradientASCII` 换成 `LiquidGlassBg`；搜索框换成 `GlassSearchBar`；新增 `reducedMotion` 偏好监听 |
| `frontend/src/assistant/AssistantDock.vue` | 移动端球体尺寸 `132 → 64`，默认位置上抬量改为 36（球底距 Dock 顶 18px） |
| `tests/test_ui_space_liquid.py` | 契约由「深色液态」重写为「浅蓝淡紫液态」，30 项 |

### 配色

| 角色 | 值 |
|---|---|
| 背景 | 浅蓝紫渐变（`#eef1fb` 基底 + WebGL blob） |
| 卡片玻璃 | `rgba(255,255,255,.50)` + `blur(26px) saturate(1.7)` |
| 侧栏玻璃 | `rgba(255,255,255,.54)` + `blur(30px)` |
| Dock 玻璃 | `rgba(255,255,255,.62)` + `blur(30px)` |
| 主文字 | `#241f38` |
| 次文字 | `rgba(46,40,72,.76)` |
| 强调 | `#8b7ae0`（淡紫） |
| 选中胶囊 | `rgba(178,190,248,.58) → rgba(206,176,240,.48)` |

## 四、关键问题与修复

### 1. 问候语整块不显示（最隐蔽）

- 现象：`.hello h2` 计算样式正常（深色、可见），但截图零像素；卡片标题正常。
- 根因：`LiquidGlassBg` 的 canvas 用了 `z-index: 0`。卡片因 `backdrop-filter` 被提升为合成层，
  绘制在 canvas 之上；问候语是普通 static 文本，被 canvas 整块盖住。
- 修复：canvas 改 `z-index: -1`（与 `GradientASCII` 一致）。
- 验证：改后问候语正常显示。

### 2. 主动消息气泡仍是深色

- 根因：气泡元素自身同时带 `asst-bubble` 与 `bubble-skin` 两个类，
  但覆盖规则写成了后代选择器 `.bubble-skin .asst-bubble`，匹配不到自身。
- 修复：改用复合选择器 `.asst-bubble.bubble-skin`。

### 3. 移动端三个布局问题

- 单列堆叠时 `.dash-right` 的 118px 顶部间距变成大块空白 → `max-width: 1080px` 下归零。
- 底部 Dock 压住快捷启动最后一行 → `space-body` 下边距 70 → 128px。
- AI 球 132px 压住快捷启动图标 → 缩到 64px，球底与 Dock 顶保持 18px。

## 五、验证

- `vite build` 通过。
- 逐页截图：dashboard / notes / ai / todos / site / files / pomodoro / alerts / bubble / home，
  控制台 0 错误。
- 桌面 1440×900、移动 390×844 均验证。
- 搜索：Ctrl+K 聚焦到 `glass-search__input`，输入 "Docker" 返回 5 条结果，下拉为浅色玻璃面板。
- `tests/test_ui_space_liquid.py`：30 通过 / 0 失败。

## 六、未改动（遵守约束）

- 所有业务组件、API 调用、数据结构未改。
- AI Agent 接口与交互逻辑未改（仅移动端尺寸与位置）。
- 未引入任何 UI 框架或 Tailwind / reka-ui。
- 未用假数据替换真实数据。

## 七、液态玻璃按钮层（2026-12-08 追加）

用户反馈按钮是「白底描边的扁按钮」而非液态玻璃。space-light.css 追加第 18~22 节：

| 节 | 内容 |
|---|---|
| 18 | 交互件统一液态玻璃配方：垂直白渐变（上实下透）+ 三层阴影（顶内高光/底内收光/悬浮投影）+ blur；主按钮改半透明紫玻璃（原为不透明实色渐变）；选中态 = 白玻璃叠淡紫 + 紫投影，弃用描边 |
| 19 | **关键修复**：`--bsk-*` 变量以 `.space-shell.bubble-skin` 同特异性（0,2,0）重声明——此前写在 `.space-shell`（0,1,0）上被 space-liquid 深色层压掉，chips/下拉/行内按钮一直用深色层低透白渐变（alpha .10/.035）发灰 |
| 20 | 控件白度对齐 Dock（0.62→0.68 顶），「白珍珠」效果 |
| 21 | 小控件去 backdrop-filter：带 blur 的页面底板内部，子元素 blur 采样到底板之下的深色，叠加后偏灰 |
| 22 | **subnav 灰块元凶**：`.space-subnav` 容器自身透明却带 blur(16px)，把深色采样糊进全部子导航 chips 底下；透明容器一律去 blur（`.sb-weather` 同修） |

排查方法备忘：像素取证时采样点可能落在深色文字笔画上造成"仍发灰"的假象
（实测 (148,141,184) 恰为文字色 rgba(46,40,72,.66) 混白值）；
应在控件无文字的 padding 区采样。最终 chips 无字区实测 (243~244, 245, 254)。

验证：8 个页面扫描无残留"透明+blur"容器；10 页截图 0 错误；契约 30/30。

## 八、去紫改版：无色透明液态玻璃（2026-12-08 追加）

用户反馈「不要淡紫色主题，只要透明液态玻璃」。全链路去紫，涉及 5 个文件：

| 文件 | 改动 |
|---|---|
| `LiquidGlassBg.vue` | WebGL 着色器：8 个 blob 调色板改为白/浅灰/冷灰无色系；基底 vec3(0.88,0.90,0.97)→(0.905,0.915,0.935)；兜底渐变紫/粉 radial 全部换中性浅灰 |
| `useGlass.js` | glassColor 冷紫白 rgba(236,240,255,.42)→纯白 rgba(255,255,255,.42) |
| `GlassSearchBar.vue` | 聚焦光晕淡紫 rgba(168,148,232,*)→中性冷灰 rgba(130~140,146~152,168~170,*) |
| `liquid-glass.css` | --glass-tint / --glass-primary / 文字次级色全部转中性 |
| `space-light.css` | 45 处替换：淡紫胶囊选中态→白玻璃胶囊（linear 100deg 紫渐变→180deg 白 0.94→0.78）；主按钮半透明紫玻璃→深色玻璃（rgba(58,64,76,.94)）；全部紫色值（#8b7ae0/#6b57c9/#a9b8f5/rgba(178,190,248)等）映射到中性灰阶；文字色 #241f38→#22262e |

保留的唯一色相：时钟秒针红 #d0505c、危险按钮红、优先级「紧急」红（功能性颜色）。

验证：契约测试重写为无色断言（含"全文件无淡紫色值残留"反向检查）32/32；
10 页截图 0 错误；像素取证：背景/侧栏/Dock/chips 全部中性（max-min≤8），
残余两处偏差 9 为冷灰白（b>r，玻璃折射正常特征，非紫色 r,b 同高于 g 的特征）。
