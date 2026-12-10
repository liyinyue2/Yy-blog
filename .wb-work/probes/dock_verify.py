"""验证 Vue Bits Dock：渲染/定位/激活/标签提示/点击导航"""
import asyncio, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await (await b.new_context(viewport={"width": 1440, "height": 900})).new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await pg.goto("http://localhost:8081/space", wait_until="networkidle")
        await pg.wait_for_timeout(800)
        await pg.fill('.space-gate input[type="text"]', "admin")
        await pg.fill('.space-gate input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(1500)

        info = await pg.evaluate("""() => {
            const dock = document.querySelector('.space-dock');
            if (!dock) return {found: false};
            const cs = getComputedStyle(dock);
            const items = [...dock.querySelectorAll('.dock-item')];
            const seps = dock.querySelectorAll('.dock-separator').length;
            const r = dock.getBoundingClientRect();
            return {
                found: true,
                cls: dock.className,
                pos: cs.position, bottom: cs.bottom, z: cs.zIndex,
                rect: {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)},
                itemCount: items.length, sepCount: seps,
                labels: items.map(i => i.getAttribute('aria-label')),
                activeDots: dock.querySelectorAll('.dock-dot').length,
                icons: items.filter(i => i.querySelector('svg')).length,
                role: dock.getAttribute('role'),
            };
        }""")
        print(json.dumps(info, indent=1, ensure_ascii=False))

        # 悬停看放大镜 + 标签
        await pg.hover('.space-dock .dock-item:nth-child(2)')
        await pg.wait_for_timeout(500)
        mag = await pg.evaluate("""() => {
            const items = [...document.querySelectorAll('.space-dock .dock-item')];
            return items.map(i => Math.round(parseFloat(i.style.width) || 0));
        }""")
        print("悬停时各项宽度（放大镜）:", mag)
        label_visible = await pg.evaluate("""() => {
            const l = document.querySelector('.space-dock .dock-item:nth-child(2) .dock-label');
            return l ? getComputedStyle(l).opacity : null;
        }""")
        print("标签 opacity:", label_visible)

        # 点击「待办」验证导航
        await pg.click('.space-dock .dock-item:nth-child(2)')
        await pg.wait_for_timeout(800)
        path = await pg.evaluate("location.pathname")
        print("点击待办后路径:", path)

        # 截图
        await pg.screenshot(path=r"G:\Yy-blog\.wb-work\screenshots\dock-new.png")
        print("页面错误:", errors[:5] if errors else "无")
        await b.close()

asyncio.run(main())