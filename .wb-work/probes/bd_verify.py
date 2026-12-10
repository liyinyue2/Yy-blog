"""终验探针：滚动区 bd 实例盘点（按模式分类）+ 顶栏实例身份确认"""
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
        # 切到仪表盘确保内容最长
        await pg.evaluate("""() => {
            const r = [...document.querySelectorAll('.sb-item')].find(b => b.textContent.includes('仪表盘'));
            r && r.click();
        }""")
        await pg.wait_for_timeout(1000)

        info = await pg.evaluate("""() => {
            const out = {total: 0, byClass: {}, topBar: [], svgInScroll: []};
            const all = [...document.querySelectorAll('.glass-surface')];
            out.total = all.length;
            for (const el of all) {
                const cls = el.className.split(' ').filter(c => c.startsWith('glass-surface--'))[0] || 'none';
                out.byClass[cls] = (out.byClass[cls] || 0) + 1;
            }
            // 顶栏里的实例：位置 + 模式 + 尺寸
            const top = document.querySelector('.space-top');
            if (top) out.topBar = [...top.querySelectorAll('.glass-surface')].map(el => ({
                mode: [...el.classList].find(c => c.startsWith('glass-surface--')),
                w: el.offsetWidth, h: el.offsetHeight,
                top: Math.round(el.getBoundingClientRect().top),
            }));
            // 滚动区里的 svg 模式实例
            const scroll = document.querySelector('.space-main');
            if (scroll) {
                out.svgInScroll = [...scroll.querySelectorAll('.glass-surface--svg')].map(el => ({
                    w: el.offsetWidth, h: el.offsetHeight,
                    top: Math.round(el.getBoundingClientRect().top),
                    parent: el.parentElement?.className?.slice(0, 40),
                }));
            }
            return out;
        }""")
        print(info)
        await b.close()

asyncio.run(main())