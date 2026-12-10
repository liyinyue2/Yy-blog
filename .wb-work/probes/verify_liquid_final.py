import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((m.type, m.text[:120])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append(('pageerror', str(e)[:120])))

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

        # 待办勾选链路（折射模式下）
        puts = []
        pg.on('request', lambda r: puts.append(r.method) if r.method == 'PUT' else None)
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(4500)
        first = pg.locator('.todo-list li').first.locator('.tick')
        await first.scroll_into_view_if_needed()
        await pg.wait_for_timeout(300)
        snap = """() => [...document.querySelectorAll('.todo-list li')].slice(0,2).map(li => {
          const s = [...li.querySelectorAll('span')].filter(x => !x.className.includes('glass'));
          return s[0]?.textContent.slice(0, 12) || '';
        })"""
        before = await pg.evaluate(snap)
        await first.click()
        await pg.wait_for_timeout(1600)
        after = await pg.evaluate(snap)
        print('PUT:', len(puts), '| list before:', before, '| after:', after)

        # 多尺寸
        for w, h in [(1440, 950), (1080, 800), (390, 844)]:
            await pg.set_viewport_size({'width': w, 'height': h})
            await pg.wait_for_timeout(1200)
            st = await pg.evaluate("() => ({ovf: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1})")
            await pg.screenshot(path=f'{OUT}/liquid-{w}.png')
            print(f'{w}x{h}:', json.dumps(st))

        # 导航与 Dock 点击
        await pg.set_viewport_size({'width': 1440, 'height': 950})
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(2500)
        await pg.locator('.sb-menu .glass-surface').nth(3).click()
        await pg.wait_for_timeout(800)
        print('nav-click →', pg.url)
        await pg.locator('.space-dock .glass-surface').nth(1).click()
        await pg.wait_for_timeout(800)
        print('dock-click →', pg.url)

        print('ERRORS:', len(errs))
        for e in errs[:5]:
            print(' ', e)
        await b.close()

asyncio.run(main())
