"""Bubble UI 全站控件皮肤契约。

约束：
- 皮肤只作用于个人数字空间（.bubble-skin 子树），公共博客保持原样；
- 覆盖按钮 / 图标按钮 / 搜索栏 / 弹出菜单 / 开关 / 滑块；
- 基础按钮用 :where() 压低特异度，主/危险/激活态能够覆盖；
- 登录门与全局助手面板也属于个人空间，要接入皮肤根。

用法：.venv/Scripts/python.exe tests/test_ui_bubble_skin.py
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "frontend" / "src"
CSS = SRC / "styles" / "bubble-skin.css"
MAIN = SRC / "main.js"
SHELL = SRC / "space" / "SpaceShell.vue"
PANEL = SRC / "assistant" / "AiAssistantPanel.vue"
BUBBLE = SRC / "assistant" / "AssistantBubble.vue"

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
    check("皮肤文件存在", CSS.is_file(), str(CSS))
    if not CSS.is_file():
        print(f"\n结果：{passed} 通过 / {failed} 失败")
        return 1

    css = CSS.read_text(encoding="utf-8")
    main = MAIN.read_text(encoding="utf-8")
    shell = SHELL.read_text(encoding="utf-8")
    panel = PANEL.read_text(encoding="utf-8")

    check("皮肤限定在 .bubble-skin 作用域", "@scope (.bubble-skin)" in css)
    check("main.js 最后加载皮肤",
          "bubble-skin.css" in main
          and main.index("bubble-skin.css") > main.index("space-jelly.css"))
    check("空间根与登录门挂皮肤类",
          'class="space-shell bubble-skin"' in shell
          and 'class="space-gate bubble-skin"' in shell)
    check("助手面板与气泡挂皮肤类",
          'class="dock-panel bubble-skin"' in panel
          and 'class="asst-bubble bubble-skin"' in BUBBLE.read_text(encoding="utf-8"))

    check("按钮基础规则压低特异度",
          ":where(button:not(.soap-bubble-button)" in css
          and ".g-btn--primary" in css and "button.danger" in css)
    check("图标按钮圆形规则",
          all(k in css for k in (".top-icon", ".dock-btn", ".as-icon", ".icon-btn",
                                 "border-radius: 50% !important")))
    check("搜索栏与输入框覆盖",
          ".ts-field" in css and 'input[type="search"]' in css
          and ".soap-bubble-search-input" in css)
    check("菜单/弹出层覆盖", ".soap-bubble-menu-body" in css and ".dock-panel" in css)
    check("开关覆盖", ".as-switch" in css and ".as-knob" in css
          and "translateX(22px)" in css)
    check("滑块覆盖", 'input[type="range"]' in css
          and "::-webkit-slider-thumb" in css and ".mp-edge" in css)
    check("页面底板覆盖空间/管理/AI",
          ".space-page," in css and ".admin-content," in css and ".ai-page {" in css)
    check("减弱动效与减弱透明回退",
          "prefers-reduced-motion" in css and "prefers-reduced-transparency" in css
          and "--bsk-solid" in css)

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
