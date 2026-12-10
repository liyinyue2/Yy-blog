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
        await pg.wait_for_timeout(5000)

        st = await pg.evaluate("""() => {
          const bg = document.querySelector('.pixel-snow-bg');
          const c = bg && bg.querySelector('canvas');
          return {
            bgExists: !!bg,
            canvas: c ? {w: c.width, h: c.height, visible: c.offsetWidth > 0} : null,
            z: bg ? getComputedStyle(bg).zIndex : null,
            pos: bg ? getComputedStyle(bg).position : null,
            pe: bg ? getComputedStyle(bg).pointerEvents : null,
          };
        }""")
        print('snow bg:', json.dumps(st))
        await pg.screenshot(path=f'{OUT}/snow-dashboard.png')

        # 移动端
        await pg.set_viewport_size({'width': 390, 'height': 844})
        await pg.wait_for_timeout(2000)
        await pg.screenshot(path=f'{OUT}/snow-390.png')

        print('ERRORS:', len(errs))
        for e in errs[:6]:
            print(' ', e)
        await b.close()

asyncio.run(main())
