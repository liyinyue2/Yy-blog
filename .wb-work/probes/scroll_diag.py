"""诊断：谁是滚动容器"""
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
            const out = {winScrollY: window.scrollY, docSH: document.documentElement.scrollHeight,
                         bodySH: document.body.scrollHeight, winH: window.innerHeight};
            // 找所有可滚动元素
            out.scrollers = [];
            document.querySelectorAll('*').forEach(el => {
                const s = getComputedStyle(el);
                if ((s.overflowY === 'auto' || s.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 50) {
                    out.scrollers.push({tag: el.tagName, cls: (el.className.toString() || '').slice(0, 50),
                                        sh: el.scrollHeight, ch: el.clientHeight});
                }
            });
            // 尝试 window 滚动
            window.scrollTo(0, 500);
            out.afterWinScroll = window.scrollY;
            return out;
        }""")
        print(info)
        await b.close()

asyncio.run(main())