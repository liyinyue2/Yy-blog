# 第三方资源

## ReactDrops Bubble UI（soap-bubble）

- 项目：https://reactdrops.dev/r/soap-bubble.json
- 组件：Bubble UI（`soap-bubble`），ReactDrops Component License 1.0
- 用途：个人数字空间「Bubble UI」页面（`/space/bubble`），源码位于
  `frontend/src/components/soap-bubble/`；原注册表文件 9 个，未重写。
- 许可：ReactDrops Component License 1.0；完整许可文本保留在每个源文件头部，
  集成方未删除版权与许可声明。
- 说明：仅对背板捕获增加 `skipFonts: true`（站点 CSP 不允许跨域读取 Google Fonts
  的 cssRules），未改动材质、着色器或交互逻辑。

## OpenGlass UI（材质层）

- 项目：https://github.com/moekoelueker/open-glass-ui
- 版本：open-glass-ui@0.4.0（npm）
- 用途：本项目仅引用其液态玻璃样式层（`data-ogui-design="liquid"` 的 CSS 变量与镜面描边规则），
  位于 `frontend/src/styles/open-glass-liquid.css`；未使用其 React 组件与 JS 运行时。
- 许可：MIT

```
MIT License

Copyright (c) 2026 Moe Luker

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## thinking-orbs（悬浮助手球形象）

- 项目：https://github.com/Jakubantalik/thinking-orbs（npm：thinking-orbs）
- 版本：0.3.2
- 用途：/space 悬浮助手球的点阵形象（`frontend/src/assistant/AiOrb.vue` 经 React 岛
  createRoot 挂载 `ThinkingOrb`）；纯 2D canvas、九态思考球、零运行时依赖。
  未复制源码进仓库，以 npm 依赖引入（`frontend/package.json`）。
- 许可：MIT
