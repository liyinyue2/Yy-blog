import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/dashboard'
OUT = 'G:/Yy-blog/.wb-work/screenshots'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader', '--use-gl=angle'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append(m.type + ': ' + m.text[:180]) if m.type in ('error', 'warning') else None)
        pg.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:180]))
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            i = pg.locator('input'); await i.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)
        await pg.wait_for_timeout(3000)  # 等 intro 播完
        await pg.screenshot(path=f'{OUT}/holo-1.png')

        info = await pg.evaluate("""() => {
          const wrap = document.querySelector('.holo-bg');
          const cv = document.querySelector('.holo-bg__mosaic canvas, .holo-mosaic-canvas');
          const gl = cv ? (cv.getContext('webgl2') ? 'webgl2-ok' : 'no-ctx') : 'no-canvas';
          return {
            wrap: wrap ? {cls: wrap.className, z: getComputedStyle(wrap).zIndex, w: wrap.clientWidth, h: wrap.clientHeight} : null,
            canvas: cv ? {w: cv.width, h: cv.height, cssW: cv.clientWidth, cssH: cv.clientHeight} : null,
            gl,
            liqBg: !!document.querySelector('.liquid-glass-bg'),
            cards: document.querySelectorAll('.glass-surface').length,
          };
        }""")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        print('ERRS:', errs[:8])
        await b.close()

asyncio.run(main())
