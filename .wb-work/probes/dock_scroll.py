"""Dock fixed 定位验证：滚动后 Dock 仍在视口底部"""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await (await b.new_context(viewport={"width": 1440, "height": 900})).new_page()
        await pg.goto("http://localhost:8081/space/todos", wait_until="networkidle")
        await pg.wait_for_timeout(800)
        if await pg.locator('.space-gate').count():
            await pg.fill('.space-gate input[type="text"]', "admin")
            await pg.fill('.space-gate input[type="password"]', "admin")
            await pg.click('.space-gate button[type="submit"]')
            await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(1200)
        before = await pg.evaluate("document.querySelector('.space-dock').getBoundingClientRect().top")
        await pg.evaluate("window.scrollTo(0, 600)")
        await pg.wait_for_timeout(600)
        after = await pg.evaluate("""() => ({
            top: document.querySelector('.space-dock').getBoundingClientRect().top,
            scrollY: window.scrollY})""")
        print(f"滚动前 Dock top: {before:.0f}  滚动 600px 后: top={after['top']:.0f} scrollY={after['scrollY']}")
        ok = abs(after['top'] - before) < 2
        print("Dock 固定不动:", "PASS" if ok else "FAIL")
        await b.close()

asyncio.run(main())