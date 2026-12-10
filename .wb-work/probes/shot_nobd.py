"""拍一张「卡片无 blur」实况，直观看雪花透过卡片的清晰度。"""
import asyncio
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await pg.goto('http://localhost:8080/space/todos', wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            await pg.locator('input').nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            try:
                await pg.get_by_role('button', name='进入空间').click(timeout=4000)
            except Exception:
                pass
            await pg.wait_for_timeout(3000)
        await pg.goto('http://localhost:8080/space/todos', wait_until='networkidle')
        await pg.wait_for_timeout(4000)
        await pg.evaluate("""() => {
          const st = document.createElement('style'); st.id = '__t__';
          st.textContent = '.space-shell .card, .space-shell .lg-panel, .space-shell .space-page > .panel,'
            + '.space-shell .notes-edit, .space-shell .todo-full, .space-shell .filter-card, .space-shell .list-card'
            + ' { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
          document.head.appendChild(st);
        }""")
        await pg.evaluate("window.scrollTo(0, 300)")
        await pg.wait_for_timeout(2500)
        await pg.screenshot(path=f'{OUT}/todos-nobd.png')
        await b.close()

asyncio.run(main())
