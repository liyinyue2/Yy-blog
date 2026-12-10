"""定位滚动区内 12 个 glass-surface fallback 实例"""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await (await b.new_context(viewport={"width": 1440, "height": 900})).new_page()
        await pg.goto("http://localhost:8081/space", wait_until="networkidle")
        await pg.wait_for_timeout(800)
        await pg.fill('.space-gate input[type="text"]', "admin")
        await pg.fill('.space-gate input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(1500)
        info = await pg.evaluate("""() => {
            const out = [];
            document.querySelectorAll('.space-main .glass-surface').forEach(el => {
                const cls = [...el.classList].find(c => c.startsWith('glass-surface--'));
                // 找最近的语义祖先
                let host = el.closest('.card, .lg-panel, .g-tag, .tick, .qs-item, button, a, .g-btn, [class*="btn"]');
                out.push({mode: cls, w: el.offsetWidth, h: el.offsetHeight,
                          top: Math.round(el.getBoundingClientRect().top),
                          host: host ? (host.className.toString() || host.tagName).slice(0, 50) : '?',
                          bd: getComputedStyle(el).backdropFilter.slice(0, 40)});
            });
            return out;
        }""")
        import json
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())