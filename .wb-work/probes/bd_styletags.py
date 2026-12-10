"""检查 GlassCard scoped 样式的 style 标签是否存在"""
import asyncio, json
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
            const out = {inlineStyles: 0, dataAttrs: new Set(), gsCardRules: []};
            // 内联 style 标签（Vue SFC scoped 用 <style> 注入）
            document.querySelectorAll('style[data-vite-dev-id], style:not([data-vite-dev-id])').forEach(st => {
                if (st.textContent.includes('gs-card__surface')) {
                    out.inlineStyles++;
                    out.gsCardRules.push(st.textContent);
                }
            });
            // 卡片元素上的 data-v 属性
            const card = document.querySelector('.gs-card');
            if (card) {
                out.cardAttrs = [...card.attributes].map(a => a.name);
                const surf = card.querySelector('.glass-surface');
                if (surf) out.surfAttrs = [...surf.attributes].map(a => a.name);
            }
            return out;
        }""")
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())