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

        info = await pg.evaluate("""() => {
          const items = [...document.querySelectorAll('.todo-list li')].slice(0, 3);
          return items.map(li => {
            const tick = li.querySelector('.tick');
            const span = li.querySelector('span');
            return {
              tickCls: tick ? tick.className : null,
              spanCls: span ? span.className : null,
              spanText: span ? span.textContent.slice(0, 20) : null,
              apiTodo: null,
            };
          });
        }""")
        print(json.dumps(info, ensure_ascii=False, indent=1))

        # 点击第一条 tick 后再查
        await pg.locator('.todo-list li').first.locator('.tick').click()
        await pg.wait_for_timeout(1200)
        info2 = await pg.evaluate("""() => {
          const li = document.querySelector('.todo-list li');
          const tick = li.querySelector('.tick');
          const span = li.querySelector('span:not(.glass-surface__sheen)');
          return { tickCls: tick.className, spanCls: span ? span.className : null };
        }""")
        print('after click:', json.dumps(info2, ensure_ascii=False))
        await b.close()

asyncio.run(main())
