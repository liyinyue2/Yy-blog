"""智序空间 · 无色透明液态玻璃视觉契约。

对应 2026-12-08 的两次重设计：
- 视觉层由「深色液态」改为「浅蓝淡紫液态玻璃」，再改为「无色透明液态玻璃」；
- 背景由 GradientASCII 噪点字纹改为 LiquidGlassBg，再改为 PixelSnow 像素雪（详见 test_ui_space_bg.py）；
- 搜索框复用 Liquid-Glass-Vue 的 GlassSearchBar；
- 所有业务结构、数据接口、AI 助手交互保持不变。

用法：.venv/Scripts/python.exe tests/test_ui_space_liquid.py
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "frontend" / "src"
STYLES = SRC / "styles"

LIGHT = STYLES / "space-light.css"
LIQUID = STYLES / "space-liquid.css"
GLASS_CSS = STYLES / "liquid-glass.css"
MAIN = SRC / "main.js"
SHELL = SRC / "space" / "SpaceShell.vue"
SNOW = SRC / "components" / "vue-bits" / "PixelSnowBg.vue"
SEARCH = SRC / "components" / "liquid-glass" / "GlassSearchBar.vue"
CARD = SRC / "components" / "liquid-glass" / "GlassCard.vue"
PANEL = SRC / "components" / "liquid-glass" / "GlassPanel.vue"
USE_GLASS = SRC / "components" / "liquid-glass" / "useGlass.js"

passed = 0
failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def main() -> int:
    for f in (LIGHT, LIQUID, GLASS_CSS, MAIN, SHELL, SNOW, SEARCH, CARD, PANEL, USE_GLASS):
        check(f"文件存在：{f.name}", f.is_file(), str(f))
    if not LIGHT.is_file():
        print(f"\n结果：{passed} 通过 / {failed} 失败")
        return 1

    css = LIGHT.read_text(encoding="utf-8")
    main = MAIN.read_text(encoding="utf-8")
    shell = SHELL.read_text(encoding="utf-8")
    snow = SNOW.read_text(encoding="utf-8")
    search = SEARCH.read_text(encoding="utf-8")

    # ---- 加载顺序：浅色最终层必须最后加载 ----
    check("浅色最终层在深色层之后加载",
          "space-light.css" in main
          and "space-liquid.css" in main
          and main.index("space-light.css") > main.index("space-liquid.css"))
    check("液态玻璃基础层在最终层之前加载",
          "liquid-glass.css" in main
          and main.index("liquid-glass.css") < main.index("space-light.css"))

    # ---- 配色：深色夜雪液态玻璃（2026-12-08 PixelSnow 深背景版） ----
    check("token 转为深色夜雪（亮白字 / 深玻璃底 / 蓝紫强调）",
          "--liq-ink: #f2f6ff" in css
          and "--liq-card: rgba(16, 22, 36, 0.62)" in css
          and "--accent: #7aa2ff" in css
          and "color-scheme: dark" in css)
    check("选中态为亮玻璃胶囊（深底上的白玻璃珠）",
          "--pill-on-bg: linear-gradient(180deg, rgba(255, 255, 255, 0.92)" in css
          and "#6b57c9" not in css and "#8b7ae0" not in css)
    PURPLE_MARKS = ["8b7ae0", "b48ccd", "a9b8f5", "c9a9ee", "6b57c9", "7462cf",
                    "178, 190, 248", "206, 176, 240", "139, 122, 224",
                    "120, 110, 160", "168, 148, 232", "241f38", "2a2440", "3b2f6a"]
    check("全文件无淡紫色值残留",
          not any(m in css for m in PURPLE_MARKS),
          str([m for m in PURPLE_MARKS if m in css][:3]))

    # ---- 玻璃表面 ----
    # 2026-12-08 三轮「玻璃感回归」+ 用户裁决：卡片为液态玻璃（SVG 折射恢复，
    # 见 components/vue-bits/GlassCard.vue）；设计层给低透深底 + GPU blur 毛玻璃
    # + 顶部高光；小控件（g-tag/tick/chip）仍无 blur。
    check("卡片为深色液态玻璃（低透深底 + GPU blur 毛玻璃 + 顶部高光）",
          "rgba(15, 21, 34, 0.42) !important" in css
          and "backdrop-filter: blur(10px) saturate(1.4) !important" in css
          and "inset 0 1px 0 rgba(255, 255, 255, 0.12)" in css)
    # 2026-12-08 Dock 换 Vue Bits Dock：旧 dock-btn 配方废弃，改为组件 token 覆写
    check("侧栏深色玻璃 + Dock 主题 token 覆写（Vue Bits Dock）",
          ".space-shell .space-sidebar" in css
          and "rgba(13, 18, 30, 0.60) !important" in css
          and "--dock-panel: rgba(16, 22, 36, 0.66)" in css
          and "--dock-tile:" in css)

    # ---- 背景：PixelSnow 像素雪（Vue Bits）替换 ASCII 与 LiquidGlassBg ----
    check("背景组件已由 ASCII/液态玻璃换成 PixelSnow",
          "PixelSnowBg" in shell and "<GradientASCII" not in shell and "<LiquidGlassBg" not in shell)
    check("PixelSnow 适配层保留 paused 透传",
          "import PixelSnow from" in snow and "paused" in snow)

    # ---- 组件复用 ----
    check("搜索框复用泡膜 SoapBubbleSearch 并接入宿主",
          "SoapBubbleSearch" in shell and "SoapBubbleMenu" in shell
          and "@update:modelValue" in shell and "@focusin" in shell)
    check("GlassSearchBar 源码保留 MIT 出处",
          "Liquid-Glass-Vue" in search and "MIT" in search)
    check("搜索框支持 Ctrl+K 聚焦（暴露 focus/select）",
          "defineExpose" in search and "select:" in search)

    # ---- 气泡选择器正确性（复合选择器） ----
    check("主动消息气泡用复合选择器覆盖（同元素双类）",
          ".asst-bubble.bubble-skin" in css)

    # ---- 降级与作用域 ----
    check("减弱透明回退存在",
          "@media (prefers-reduced-transparency: reduce)" in css)
    # 原约束：设计层不得给登录门加玻璃/改版式（登录门保持浅色入口）。
    # 2026-12-08 放宽一处：允许以 body:has(.space-gate) 前缀把 tokens.css 的
    # 淡紫环境光斑换成中性灰（用户要求「不要淡紫色」）。除此之外仍不得出现
    # .space-gate 的版式/材质声明。
    gate_layout_rules = [ln.strip() for ln in css.splitlines()
                         if ln.strip().startswith(".space-gate")]
    check("设计层不改登录门版式与材质", not gate_layout_rules, str(gate_layout_rules[:2]))
    check("登录门淡紫环境光斑已中性化",
          "body:has(.space-gate)::before" in css and "body:has(.space-gate)::after" in css)
    bare = [ln.strip() for ln in css.splitlines()
            if ln.strip().startswith(("body {", "html {", ":root {"))]
    check("设计层不全局改写 body/html/:root", not bare, str(bare[:2]))
    check("空间画布背景限定在 :has(.space-shell)",
          "body:has(.space-shell)" in css)

    # ---- 结构未变：业务组件仍在 ----
    dash = (SRC / "space" / "SpaceDashboard.vue")
    check("工作台业务组件未被替换", dash.is_file())
    check("AI 助手组件仍在", (SRC / "assistant" / "AssistantDock.vue").is_file())

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
