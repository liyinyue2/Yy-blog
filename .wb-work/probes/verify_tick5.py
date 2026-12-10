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

        # done=1 状态下第一条是否从列表消失（未完成列表只显示 undone）
        snap = """() => [...document.querySelectorAll('.todo-list li')].slice(0,3).map(li => {
          const spans = [...li.querySelectorAll('span')].filter(s => !s.className.includes('glass-surface'));
          return { text: spans[0]?.textContent.slice(0,16) || '', done: spans[0]?.classList.contains('done') || false };
        })"""
        before = await pg.evaluate(snap)
        await first_tick.click()
        await pg.wait_for_timeout(1800)
        after = await pg.evaluate(snap)
        print('before:', json.dumps(before, ensure_ascii=False))
        print('after :', json.dumps(after, ensure_ascii=False))
        print('解释：若第一条在 after 中消失（列表刷新后变成已完成被过滤），说明 toggle 生效')
        await b.close()

asyncio.run(main())
