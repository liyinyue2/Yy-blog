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
