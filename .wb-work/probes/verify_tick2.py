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

        # 直接统计勾选数变化：点第一条后 .tick.on 数量应 +1（或第一条文本划线）
        cnt_before = await pg.evaluate("() => document.querySelectorAll('.todo-list .tick.on').length")
        txt_before = await pg.evaluate("() => document.querySelector('.todo-list li span')?.className")
        await pg.locator('.todo-list .tick').first.click()
        await pg.wait_for_timeout(1100)
        cnt_after = await pg.evaluate("() => document.querySelectorAll('.todo-list .tick.on').length")
        txt_after = await pg.evaluate("() => document.querySelector('.todo-list li span')?.className")
        print('tick.on count:', cnt_before, '→', cnt_after)
        print('first item span class:', repr(txt_before), '→', repr(txt_after))

        # API 侧确认
        st = await pg.evaluate("""async () => {
          const r = await fetch('/api/workspace/todos?limit=1');
          const j = await r.json();
          const t = (j.items || j || [])[0];
          return t ? {done: t.done, content: (t.content||'').slice(0,18)} : null;
        }""")
        print('api first todo:', json.dumps(st, ensure_ascii=False))
        await b.close()

asyncio.run(main())
