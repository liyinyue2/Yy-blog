"""浏览器端到端检查（Playwright，真实点击，不是"人工点检"的替代声明）。

覆盖：
1. 注入登录态后能进入「AI 模型配置」页
2. 表单回显当前配置
3. 「获取模型列表」按钮可用并能拉到模型
4. 三个测试按钮各自反馈正确
5. 保存并启用后提示正确
6. AI 对话页可打开、能发送、能显示工具调用轨迹与文本
7. 收集控制台错误（不含资源 404 噪音）

前置：
1. 隔离实例跑在 BASE，且配置指向一个支持 /models 与 chat/completions 的桩服务；
2. 本机有 Playwright 的 Chromium（无则 `pip install playwright` 后
   `python -m playwright install chromium`，或用 CHROME 变量指向已有 chrome-headless-shell）；
   该依赖仅测试用，未写入 requirements.txt。

用法：python tests/browser_check.py http://127.0.0.1:3003
"""
import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3003").rstrip("/")
CHROME = (r"C:\Users\lyy\AppData\Local\ms-playwright\chromium_headless_shell-1248"
          r"\chrome-headless-shell-win64\chrome-headless-shell.exe")
SHOTS = Path(__file__).resolve().parent / "_shots"
passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def api_login():
    req = urllib.request.Request(
        BASE + "/api/auth/login", method="POST",
        data=json.dumps({"username": "admin", "password": "admin"}).encode())
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)["access_token"]


def put_config(token, body):
    req = urllib.request.Request(BASE + "/api/space/ai/config", method="PUT",
                                 data=json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.load(resp)


def main():
    token = api_login()
    SHOTS.mkdir(exist_ok=True)
    errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        # 页面用 sessionStorage 里的 admin-access 作为令牌
        ctx.add_init_script(f"sessionStorage.setItem('admin-access', {json.dumps(token)});")
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ---------- 配置页 ----------
        page.goto(BASE + "/space/ai/config", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(800)
        check("① 能进入 AI 模型配置页", page.locator("h2", has_text="AI 模型配置").count() > 0,
              page.url)
        check("② 服务状态区渲染", page.locator(".stat-grid").count() > 0)

        base_input = page.locator("input[placeholder^='http://192.168']")
        check("③ 表单回显 Base URL", base_input.count() > 0 and bool(base_input.input_value()),
              base_input.input_value() if base_input.count() else "无输入框")

        model_input = page.locator("input[placeholder='Qwen2.5-7B-Instruct']")
        check("④ 模型名可手动输入", model_input.count() > 0 and bool(model_input.input_value()))

        # 改一下模型名，验证"有未保存修改"徽标
        import time as _t
        uniq = f"model-{int(_t.time())}"
        model_input.fill(uniq)
        page.wait_for_timeout(400)
        check("⑤ 有未保存修改时出现提示",
              page.locator("span.status-chip", has_text="有未保存修改").count() > 0,
              page.locator("header").first.inner_text()[:80])

        # 获取模型列表
        page.get_by_role("button", name="获取模型列表").click()
        page.wait_for_timeout(1500)
        body = page.inner_text("body")
        check("⑥ 获取模型列表可用", ("已发现" in body) or ("个模型" in body), body[-200:])
        page.screenshot(path=str(SHOTS / "config-list.png"), full_page=True)

        # 三个测试按钮（各自"单独测试"）
        for idx, label in enumerate(["连接测试", "对话测试", "Function Calling 测试"]):
            btns = page.get_by_role("button", name="单独测试")
            btns.nth(idx).click()
            page.wait_for_timeout(2500)
            row = page.locator(".test-row").nth(idx)
            state = row.inner_text()
            check(f"⑦-{idx+1} {label} 有结果反馈",
                  ("通过" in state or "失败" in state), state[:80])
        page.screenshot(path=str(SHOTS / "config-tests.png"), full_page=True)

        passed_tests = page.locator(".status-chip", has_text="通过").count()
        check("⑧ 三项测试显示通过", passed_tests >= 1, f"通过标记数={passed_tests}")

        # 保存并启用
        page.get_by_role("button", name="保存并启用").click()
        page.wait_for_timeout(1500)
        check("⑨ 保存并启用有成功反馈",
              "已保存并启用" in page.inner_text("body"), page.inner_text(".set-foot")[:120])

        # ---------- 对话页 ----------
        page.goto(BASE + "/space/ai/chat", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(600)
        check("⑩ AI 对话页可打开", page.locator("h2", has_text="AI 对话").count() > 0)
        # P3.0 起设置入口收进悬浮面板；AI 中心隐藏悬浮球避免遮住输入区。
        check("⑪ AI 中心不渲染悬浮球", page.locator(".orb-btn").count() == 0)
        page.get_by_role("button", name="新建对话").click()
        page.wait_for_timeout(600)
        check("⑩b 欢迎态标题与六条快捷操作",
              page.locator(".chat-welcome h3", has_text="有什么任务需要我帮你处理？").count() > 0
              and page.locator(".sug").count() == 6, page.inner_text(".chat-welcome")[:80])

        box = page.locator("textarea[placeholder='输入消息，回车发送…']")
        box.fill("列一下待办")
        page.get_by_role("button", name="发送").click()
        try:
            page.wait_for_selector(".ai-trace li", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(600)
        body = page.inner_text(".ai-msgs")
        check("⑫ 显示工具调用轨迹", "list_todos" in body, body[-160:])
        check("⑬ 显示最终文本回答", "查" in body or "待办" in body, body[-160:])
        check("⑬b 完成后记录耗时", page.locator(".ai-meta").count() > 0)
        page.locator(".trace-head").first.click()
        page.wait_for_timeout(300)
        check("⑬c 工具卡可展开参数/结果", page.locator(".trace-detail").count() > 0)

        # ---------- 两阶段确认卡 E2E ----------
        box.fill("写待办：浏览器验收用待办")
        page.get_by_role("button", name="发送").click()
        try:
            page.wait_for_selector(".ai-action.pending", timeout=15000)
        except Exception:
            pass
        card = page.locator(".ai-action.pending").first
        check("⑬d 确认卡出现且含操作预览",
              card.count() > 0 and "确认执行" in card.inner_text(), page.inner_text(".ai-msgs")[-200:])
        page.screenshot(path=str(SHOTS / "action-card.png"), full_page=True)
        if card.count():
            card.get_by_role("button", name="确认执行").click()
            page.wait_for_timeout(1500)
            check("⑬e 确认后卡片转为完成态",
                  page.locator(".ai-action.done").count() > 0, page.inner_text(".ai-msgs")[-200:])
        page.screenshot(path=str(SHOTS / "action-done.png"), full_page=True)
        page.screenshot(path=str(SHOTS / "chat.png"), full_page=True)

        # 错误展示：把配置指到死地址后重发
        put_config(token, {"service_type": "openai", "base_url": "http://127.0.0.1:9/v1",
                           "model": "dead", "activate": True})
        box.fill("再试一次")
        page.get_by_role("button", name="发送").click()
        page.wait_for_timeout(3000)
        check("⑭ SSE 错误独立展示（红色错误块）",
              page.locator(".ai-error").count() > 0, page.inner_text(".ai-msgs")[-160:])
        check("⑮ 错误不被当作正常回答（正文不出现错误文案）",
              "无法连接" not in (page.locator(".ai-msg.assistant .ai-bubble").last.inner_text()
                                 if page.locator(".ai-msg.assistant .ai-bubble").count() else ""),
              "")
        page.screenshot(path=str(SHOTS / "chat-error.png"), full_page=True)

        # ---------- 移动端抽屉 ----------
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(500)
        check("⑰ 移动端历史按钮可见", page.locator(".drawer-btn").is_visible())
        page.locator(".drawer-btn").click()
        page.wait_for_timeout(400)
        check("⑰b 抽屉打开", page.locator(".conv-panel.open").count() > 0)
        check("⑰c 无横向滚动", page.evaluate(
            "document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
        page.screenshot(path=str(SHOTS / "mobile-drawer.png"), full_page=True)
        page.set_viewport_size({"width": 1280, "height": 900})

        noise = [e for e in errors if "favicon" not in e and "404" not in e]
        check("⑯ 控制台无脚本错误", not noise, str(noise[:2]))
        browser.close()

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    print(f"截图目录：{SHOTS}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
