"""视觉验收：仪表盘顶/中/底 + 移动端 390px"""
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        ctx = await b.new_context(viewport={"width": 1440, "height": 900})
        pg = await ctx.new_page()
        await pg.goto("http://localhost:8081/space", wait_until="networkidle")
        await pg.wait_for_timeout(800)
        await pg.fill('.space-gate input[type="text"]', "admin")
        await pg.fill('.space-gate input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(2500)
        await pg.screenshot(path=r"G:\Yy-blog\.wb-work\screenshots\final-top.png")
        h = await pg.evaluate("document.documentElement.scrollHeight")
        await pg.evaluate(f"window.scrollTo(0, {h//2})")
        await pg.wait_for_timeout(800)
        await pg.screenshot(path=r"G:\Yy-blog\.wb-work\screenshots\final-mid.png")
        await pg.evaluate(f"window.scrollTo(0, {h})")
        await pg.wait_for_timeout(800)
        await pg.screenshot(path=r"G:\Yy-blog\.wb-work\screenshots\final-bot.png")
        # 移动端
        ctx2 = await b.new_context(viewport={"width": 390, "height": 844})
        pg2 = await ctx2.new_page()
        await pg2.goto("http://localhost:8081/space", wait_until="networkidle")
        await pg2.wait_for_timeout(800)
        await pg2.fill('.space-gate input[type="text"]', "admin")
        await pg2.fill('.space-gate input[type="password"]', "admin")
        await pg2.click('.space-gate button[type="submit"]')
        await pg2.wait_for_selector('.space-shell', timeout=8000)
        await pg2.wait_for_timeout(2000)
        await pg2.screenshot(path=r"G:\Yy-blog\.wb-work\screenshots\final-390.png")
        print("ok")
        await b.close()

asyncio.run(main())