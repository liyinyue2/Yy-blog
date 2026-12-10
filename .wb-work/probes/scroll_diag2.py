"""诊断2：html/body 计算样式 + 实际可滚高度"""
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
            const html = document.documentElement, body = document.body;
            const cs = el => { const s = getComputedStyle(el);
                return {overflow: s.overflow, overflowY: s.overflowY, height: s.height,
                        pos: s.position, scrollH: el.scrollHeight, clientH: el.clientHeight}; };
            const shell = document.querySelector('.space-shell');
            const main = document.querySelector('.space-main');
            return {html: cs(html), body: cs(body), shell: shell ? cs(shell) : null,
                    main: main ? {...cs(main), marginL: getComputedStyle(main).marginLeft} : null};
        }""")
        import json
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())