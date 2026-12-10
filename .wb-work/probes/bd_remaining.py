"""列出滚动区内仍带 backdrop-filter 的元素（类名+数量）"""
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
            const out = {total: 0, items: []};
            document.querySelectorAll('*').forEach(el => {
                const s = getComputedStyle(el);
                const bd = s.backdropFilter || s.webkitBackdropFilter;
                if (bd && bd !== 'none') {
                    out.total++;
                    // 只在滚动区（.space-main 内）的才记，固定件（侧栏/Dock）另算
                    const inMain = !!el.closest('.space-main');
                    out.items.push({cls: (el.className.toString() || el.tagName).slice(0, 60),
                                    bd: bd.slice(0, 50), inMain});
                }
            });
            // 按类名聚合
            const agg = {};
            out.items.forEach(i => { const k = i.cls.split(' ')[0] + (i.inMain ? '' : ' [固定]'); agg[k] = (agg[k] || 0) + 1; });
            out.agg = agg;
            out.items = undefined;
            return out;
        }""")
        import json
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())