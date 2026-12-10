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
        await pg.wait_for_timeout(4500)

        first_tick = pg.locator('.todo-list li').first.locator('.tick')
        await first_tick.scroll_into_view_if_needed()
        await pg.wait_for_timeout(300)

        # done 标志在 span.done 上；用 textContent + classList 全量快照
        snap = """() => [...document.querySelectorAll('.todo-list li')].slice(0,5).map(li => {
          const spans = [...li.querySelectorAll('span')].filter(s => !s.className.includes('glass-surface'));
          const tick = li.querySelector('.tick');
          return {
            text: spans[0]?.textContent.slice(0,16) || '',
            doneCls: spans[0]?.className || '',
            tickOn: tick ? tick.classList.contains('on') : null,
          };
        })"""
        before = await pg.evaluate(snap)
        await first_tick.click()
        await pg.wait_for_timeout(1600)
        after = await pg.evaluate(snap)
        print('before:', json.dumps(before[:2], ensure_ascii=False))
        print('after :', json.dumps(after[:2], ensure_ascii=False))
        await b.close()

asyncio.run(main())
