"""核实大卡片的完整类名"""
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
                if (el.offsetWidth < 300) return; // 只看大卡片
                out.push({
                    fullCls: el.className.toString(),
                    w: el.offsetWidth, h: el.offsetHeight,
                    bd: getComputedStyle(el).backdropFilter,
                    parentCls: el.parentElement?.className?.toString().slice(0, 60),
                });
            });
            return out;
        }""")
        import json
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())