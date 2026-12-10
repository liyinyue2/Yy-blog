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

        puts = []
        pg.on('request', lambda r: puts.append((r.method, r.url[-60:])) if r.method == 'PUT' else None)

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(4500)

        # 用 li 内第一个 .tick 元素点击，然后观察 PUT 请求与 tick.on 变化
        first_tick = pg.locator('.todo-list li').first.locator('.tick')
        await first_tick.scroll_into_view_if_needed()
        await pg.wait_for_timeout(300)

        done_before = await pg.evaluate("() => [...document.querySelectorAll('.todo-list li')].map(li => li.querySelector('span:not(.glass-surface__sheen):not(.glass-surface__rim):not(.glass-surface__glow):not(.glass-surface__line)')?.className || '')")
        await first_tick.click()
        await pg.wait_for_timeout(1500)
        done_after = await pg.evaluate("() => [...document.querySelectorAll('.todo-list li')].map(li => li.querySelector('span:not(.glass-surface__sheen):not(.glass-surface__rim):not(.glass-surface__glow):not(.glass-surface__line)')?.className || '')")

        print('PUT requests:', puts)
        print('span classes before:', done_before[:3])
        print('span classes after :', done_after[:3])
        await b.close()

asyncio.run(main())
