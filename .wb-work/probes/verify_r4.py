import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'
PAGES = [
    ('dashboard', '/space/dashboard'),
    ('todos', '/space/todos'),
    ('notes', '/space/notes'),
    ('site', '/space/site/workspace'),
    ('ai', '/space/ai/chat'),
    ('music', '/space/site/music'),
]


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((pg.url.split('/space/')[-1], m.type, m.text[:150])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append((pg.url.split('/space/')[-1], 'pageerror', str(e)[:150])))

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            i = pg.locator('input'); await i.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            try:
                await pg.get_by_role('button', name='进入空间').click(timeout=4000)
            except Exception:
                pass
            await pg.wait_for_timeout(2600)

        for name, path in PAGES:
            await pg.goto('http://localhost:8080' + path, wait_until='networkidle')
            # HoloMosaic 用 KHR_parallel_shader_compile 异步编译着色器，
            # 编译完成前一帧都不渲染（SwiftShader 下可 >2.5s）。等够再截。
            await pg.wait_for_timeout(4000)
            await pg.screenshot(path=f'{OUT}/r4-{name}.png')
            st = await pg.evaluate("""() => {
              const clickables = [...document.querySelectorAll('button, a')].filter(e => {
                const r = e.getBoundingClientRect();
                return r.width > 4 && r.height > 4;
              });
              return {
                sw: document.documentElement.scrollWidth,
                cw: document.documentElement.clientWidth,
                navGlass: document.querySelectorAll('.sb-menu .glass-surface').length,
                dockGlass: document.querySelectorAll('.space-dock .glass-surface').length,
                topGlass: document.querySelectorAll('.space-top .glass-surface').length,
                buttons: clickables.length,
                zeroBtn: clickables.filter(e => e.getBoundingClientRect().height < 8).length,
              };
            }""")
            print(f'{name:10s}', json.dumps(st))

        # 交互验证：导航点击 / Dock 点击 / 待办勾选
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(1200)
        nav = pg.locator('.sb-menu .glass-surface').nth(3)  # 工具箱
        await nav.click()
        await pg.wait_for_timeout(900)
        print('nav-click →', pg.url)
        dock = pg.locator('.space-dock .glass-surface').nth(1)  # 待办
        await dock.click()
        await pg.wait_for_timeout(900)
        print('dock-click →', pg.url)

        # 待办勾选（真实点击）
        await pg.goto('http://localhost:8080/space/todos', wait_until='networkidle')
        await pg.wait_for_timeout(1400)
        first = pg.locator('.todo-list input[type="checkbox"], .todo-list .tick').first
        if await first.count():
            before = await pg.evaluate("() => location.href")
            box = pg.locator('.todo-list li').first
            # SpaceTodos 页的勾选
            cb = pg.locator('.todo-list input[type="checkbox"]').first
            if await cb.count():
                await cb.click()
                await pg.wait_for_timeout(800)
                print('todo-toggle ok on', before)

        print('\nERRORS:', len(errs))
        for e in errs[:8]:
            print(' ', e)
        await b.close()

asyncio.run(main())
