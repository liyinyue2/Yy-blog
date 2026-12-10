import asyncio, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            await pg.locator('input').nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            try:
                await pg.get_by_role('button', name='进入空间').click(timeout=4000)
            except Exception:
                pass
            await pg.wait_for_timeout(3000)

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(4000)

        tick = pg.locator('.todo-list li').first.locator('.tick')
        await tick.scroll_into_view_if_needed()
        await pg.wait_for_timeout(300)

        read = """() => {
          const t = document.querySelector('.todo-list li .tick');
          const c = getComputedStyle(t);
          return {bg: c.backgroundColor, shadow: c.boxShadow.slice(0, 80), transform: c.transform};
        }"""
        idle = await pg.evaluate(read)
        await tick.hover()
        await pg.wait_for_timeout(500)
        hov = await pg.evaluate(read)
        print('idle:', json.dumps(idle))
        print('hover:', json.dumps(hov))
        await b.close()

asyncio.run(main())
