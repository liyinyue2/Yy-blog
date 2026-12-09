"""个人空间背景契约测试（PixelSnow 标准，2026-12-08 固定）。

取代旧 test_ui_gradient_ascii.py（GradientASCII 背景已退役，SpaceShell 现接
Vue Bits PixelSnow）。前端没有单测框架，按项目既有做法（test_p30_inbox_contract）
读源码断言关键契约：适配层定位/降级、原组件 WebGL2、SpaceShell 接线、
旧背景不再被引用。

用法：.venv/Scripts/python.exe tests/test_ui_space_bg.py
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "frontend" / "src"
ADAPTER = SRC / "components" / "vue-bits" / "PixelSnowBg.vue"
SNOW = SRC / "components" / "vue-bits" / "PixelSnow.vue"
SHELL = SRC / "space" / "SpaceShell.vue"
JELLY = SRC / "styles" / "space-jelly.css"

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
    check("组件文件存在", ADAPTER.is_file() and SNOW.is_file() and SHELL.is_file())
    if not ADAPTER.is_file():
        print(f"\n结果：{passed} 通过 / {failed} 失败")
        return 1

    adapter = ADAPTER.read_text(encoding="utf-8")
    snow = SNOW.read_text(encoding="utf-8")
    shell = SHELL.read_text(encoding="utf-8")
    jelly = JELLY.read_text(encoding="utf-8")

    check("适配层包裹 PixelSnow 原组件", "import PixelSnow from './PixelSnow.vue'" in adapter)
    check("适配层暴露 reduced 并转 paused",
          "reduced: { type: Boolean, default: false }" in adapter and "props.reduced" in adapter)
    check("适配层定位 fixed + 负层级 + 不拦截指针",
          "position: fixed;" in adapter and "z-index: -1;" in adapter and "pointer-events: none;" in adapter)
    check("适配层有深色静态兜底", "linear-gradient(158deg" in adapter)
    check("全默认参数调用（官方默认，不覆写 color/density）",
          '<PixelSnow :paused="paused" class="pixel-snow-bg__layer" />' in adapter)
    check("PixelSnow 原组件使用 WebGL2", "getContext('webgl2'" in snow)
    check("SpaceShell 异步接线 PixelSnowBg",
          "defineAsyncComponent(() => import('../components/vue-bits/PixelSnowBg.vue'))" in shell
          and '<PixelSnowBg :reduced="reducedMotion" />' in shell)
    check("旧 GradientASCII 不再被 SpaceShell 引用", "GradientASCII" not in shell)
    check("背景层在内容之后且画布隔离", "isolation: isolate" in jelly and "z-index: -1" in shell)
    check("空间底色为近黑（画布透明区域露出）", "#02040a" in jelly)
    check("旧城市背景图不再被引用", "space-bg.webp" not in jelly)

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
