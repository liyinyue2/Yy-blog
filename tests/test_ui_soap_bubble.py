"""ReactDrops Bubble UI（soap-bubble）集成契约。

前端没有单测框架，按项目既有做法读源码断言：
注册表文件完整、依赖已装、React 岛挂载/销毁、路由与导航接线、
light/dark 两套批准材质、示例控件与用户给定的光照参数、CSP 兼容补丁。

用法：.venv/Scripts/python.exe tests/test_ui_soap_bubble.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "frontend" / "src"
COMP = SRC / "components" / "soap-bubble"
DEMO = SRC / "react" / "SoapBubbleDemo.jsx"
PAGE = SRC / "space" / "SpaceBubble.vue"
ROUTER = SRC / "router.js"
SHELL = SRC / "space" / "SpaceShell.vue"
GL = COMP / "soap-bubble-gl.ts"
CSS = SRC / "space" / "SpaceBubble.vue"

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
    files = ["index.ts", "soap-bubble-system.tsx", "use-soap-bubble.tsx",
             "soap-bubble-renderer.ts", "soap-bubble-motion.ts", "soap-bubble-gl.ts",
             "soap-bubble-film.ts", "soap-bubble-shaders.ts", "soap-bubble.css"]
    missing = [f for f in files if not (COMP / f).is_file()]
    check("注册表 9 个文件完整", not missing, str(missing))
    licensed = [f for f in files if (COMP / f).is_file()
                and "ReactDrops Component License 1.0" in (COMP / f).read_text(encoding="utf-8")]
    check("许可证头保留", len(licensed) == len(files), str(sorted(set(files) - set(licensed))))

    pkg = json.loads((REPO / "frontend" / "package.json").read_text(encoding="utf-8"))
    deps = pkg.get("dependencies", {})
    check("依赖已安装（react/react-dom/html-to-image）",
          all(k in deps for k in ("react", "react-dom", "html-to-image"))
          and deps.get("html-to-image") == "1.11.13", str(deps))

    vite = (REPO / "frontend" / "vite.config.js").read_text(encoding="utf-8")
    check("Vite 已启用 React 转换", "@vitejs/plugin-react" in vite and "react()" in vite)

    demo = DEMO.read_text(encoding="utf-8")
    check("React 岛使用 Material + 六个控件",
          all(k in demo for k in ("SoapBubbleMaterial", "SoapBubbleMenu", "SoapBubbleIconButton",
                                  "SoapBubbleSearch", "SoapBubbleToggle", "SoapBubbleSlider",
                                  "SoapBubbleButton")))
    check("示例内容与给定配置一致",
          'triggerLabel="More"' in demo and 'placeholder="Search"' in demo
          and 'scale={2.75}' in demo and 'scale={3}' in demo
          and 'from="#0a84ff"' in demo and ">Continue<" in demo)
    check("主题跟随宿主 data-theme",
          "getAttribute('data-theme')" in demo and "prefers-color-scheme: dark" in demo
          and "data-theme={theme}" in demo)

    for label, block in (("light", "LIGHT_MATERIAL"), ("dark", "DARK_MATERIAL")):
        segment = demo.split(f"const {block} = {{", 1)[1].split("}", 1)[0]
        required = {
            "glass": "0.95", "iridescence": "0.5" if label == "light" else "2",
            "filmScale": "4.85", "oilOpacity": "1",
            "oilCoverage": "0.73" if label == "light" else "1",
            "oilEdge": "18", "oilEdgeFade": "2.33" if label == "light" else "1",
            "clearCenter": "0.57" if label == "light" else "0.73",
            "thickness": "480", "drainage": "0.35", "swirl": "0.5",
            "reflectivity": "1.3", "refraction": "0.15", "dispersion": "1", "bevel": "14",
        }
        missing_keys = [k for k in required if f"{k}: " not in segment]
        wrong = [k for k, v in required.items() if f"{k}: {v}" not in segment]
        check(f"{label} 批准材质值完整", not missing_keys and not wrong,
              f"missing={missing_keys} wrong={wrong}")

    check("示例光照/反射参数保留",
          all(k in demo for k in ("windowLength: 1.3", "windowMargin: 0.85", "windowBend: 0.75",
                                  "windowSize: 0.75", "windowWidth: 0.8", "windowGradient: 0.96",
                                  "windowHead: 0.7", "windowTail: 0.6", "glintSize: 1.65",
                                  "glintIntensity: 0", "glintDistance: -0.45",
                                  "glintHeight: 0.65", "windowIntensity: 0.85",
                                  "windowTwin: false", "bottomShadeColor: '#ffffff'")))

    page = PAGE.read_text(encoding="utf-8")
    check("Vue 岛挂载与卸载", "createRoot" in page and "root.render" in page and "root?.unmount" in page)
    check("页面路由与导航已接线",
          "path: 'bubble'" in ROUTER.read_text(encoding="utf-8")
          and "/space/bubble" in SHELL.read_text(encoding="utf-8"))
    check("背板捕获跳过远程字体内嵌（CSP 兼容）",
          "skipFonts: true" in GL.read_text(encoding="utf-8"))
    check("搜索输入深色样式已修正",
          "soap-bubble-search-input" in CSS.read_text(encoding="utf-8")
          and "background: transparent !important" in CSS.read_text(encoding="utf-8"))

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
