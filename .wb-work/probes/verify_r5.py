import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((m.type, m.text[:150])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append(('pageerror', str(e)[:150])))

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

        # 1) 待办 tick hover 前后对比
        tick = pg.locator('.todo-list .tick').first
        await tick.scroll_into_view_if_needed()
        await pg.wait_for_timeout(400)
        box1 = await tick.bounding_box()
        await pg.screenshot(path=f'{OUT}/r5-tick-idle.png', clip={'x': box1['x']-30, 'y': box1['y']-14, 'width': 380, 'height': 60})
        await tick.hover()
        await pg.wait_for_timeout(500)
        box2 = await tick.bounding_box()
        await pg.screenshot(path=f'{OUT}/r5-tick-hover.png', clip={'x': box2['x']-30, 'y': box2['y']-14, 'width': 380, 'height': 60})

        # 2) 新闻行 hover 前后对比
        news = pg.locator('.news-list li').nth(1)
        await news.scroll_into_view_if_needed()
        await pg.wait_for_timeout(400)
        nb = await news.bounding_box()
        await pg.screenshot(path=f'{OUT}/r5-news-idle.png', clip={'x': nb['x']-8, 'y': nb['y']-4, 'width': nb['width']+16, 'height': nb['height']+8})
        await news.hover()
        await pg.wait_for_timeout(500)
        nb2 = await news.bounding_box()
        await pg.screenshot(path=f'{OUT}/r5-news-hover.png', clip={'x': nb2['x']-8, 'y': nb2['y']-4, 'width': nb2['width']+16, 'height': nb2['height']+8})

        # 3) 勾选交互真实点击
        cb = pg.locator('.todo-list .tick').first
        before = await pg.evaluate("() => document.querySelector('.todo-list .tick').className")
        await cb.click()
        await pg.wait_for_timeout(900)
        after = await pg.evaluate("() => document.querySelector('.todo-list .tick').className")
        print('tick toggle:', repr(before), '→', repr(after))

        # 4) 新闻链接仍然可点
        href_cnt = await pg.locator('.news-list li a[target="_blank"]').count()
        print('news blank links:', href_cnt)

        print('ERRORS:', len(errs))
        for e in errs[:6]:
            print(' ', e)
        await b.close()

asyncio.run(main())
