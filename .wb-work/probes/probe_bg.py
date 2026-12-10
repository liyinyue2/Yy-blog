import asyncio, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((m.type, m.text[:200])) if m.type in ('error', 'warning') else None)
        pg.on('pageerror', lambda e: errs.append(('pageerror', str(e)[:300])))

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

        info = await pg.evaluate("""() => {
          const bgRoot = document.querySelector('.holo-mosaic-bg, [class*="holo"], [class*="HoloMosaic"]');
          const canvases = [...document.querySelectorAll('canvas')].map(c => ({
            cls: c.className, w: c.width, h: c.height,
            visible: c.offsetWidth > 0,
            cssPos: getComputedStyle(c).position,
            z: getComputedStyle(c).zIndex,
          }));
          const shellBg = getComputedStyle(document.querySelector('.space-shell') || document.body).backgroundColor;
          const bodyBg = getComputedStyle(document.body).backgroundColor;
          const rootBg = getComputedStyle(document.getElementById('app') || document.documentElement).backgroundColor;
          return {bgRoot: !!bgRoot, canvases, shellBg, bodyBg, rootBg};
        }""")
        print(json.dumps(info, indent=1))
        print('ERRORS/WARNINGS:')
        for e in errs[:10]:
            print(' ', e)
        await b.close()

asyncio.run(main())
