"""诊断卡片玻璃渲染：逐层打印背景/blur，定位通透感丢失原因。"""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await browser.new_page(viewport={"width": 1440, "height": 900})
        await pg.goto("http://localhost:8080/space", wait_until="networkidle")
        await pg.fill('input[type="text"]', "admin")
        await pg.fill('input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(1200)

        diag = await pg.evaluate("""() => {
            const out = [];
            // 找一个仪表盘卡片（GlassCard）
            const card = document.querySelector('.gs-card');
            if (!card) return ['未找到 .gs-card'];
            // 向上追溯祖先链的背景
            let el = card;
            const chain = [];
            while (el && el !== document.body) {
                const s = getComputedStyle(el);
                chain.push({
                    cls: (el.className || '').toString().split(' ').slice(0,2).join('.'),
                    bg: s.backgroundColor,
                    bd: (s.backdropFilter || s.webkitBackdropFilter || 'none').slice(0,50),
                    opacity: s.opacity,
                });
                el = el.parentElement;
            }
            return chain;
        }""")
        for i, x in enumerate(diag):
            print(f"[{i}] {x}")

        # 截图卡片区域特写
        card = await pg.query_selector('.gs-card')
        if card:
            await card.screenshot(path="G:/Yy-blog/.wb-work/screenshots/glass-diag-card.png")
        await pg.screenshot(path="G:/Yy-blog/.wb-work/screenshots/glass-diag-full.png")
        await browser.close()

asyncio.run(main())