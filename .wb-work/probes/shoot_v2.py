import asyncio, sys
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'
URL = 'http://localhost:8080/space/dashboard'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={'width': 1440, 'height': 950}, device_scale_factor=1)
        pg = await ctx.new_page()
        errs = []
        pg.on('console', lambda m: errs.append(m.type + ': ' + m.text[:160]) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:160]))

        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        await pg.screenshot(path=f'{OUT}/login-check.png')
        lg = await pg.evaluate("() => { const s = getComputedStyle(document.querySelector('.space-login, .login-card, body')); return {bg: s.backgroundImage.slice(0,300), cls: document.querySelector('.space-login')?.className}; }")
        print('LOGIN:', lg)

        if await pg.locator('input[type="password"]').count() > 0:
            ins = pg.locator('input')
            await ins.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)

        await pg.wait_for_timeout(800)
        await pg.screenshot(path=f'{OUT}/v2-home.png')
        await pg.screenshot(path=f'{OUT}/v2-home-full.png', full_page=True)
        await pg.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        await pg.wait_for_timeout(700)
        await pg.screenshot(path=f'{OUT}/v2-home-bottom.png')

        stats = await pg.evaluate("""() => {
          const gs = [...document.querySelectorAll('.glass-surface')];
          const cls = {svg:0, fb:0, webgl:0, other:0};
          let zero = 0;
          for (const g of gs) {
            if (g.classList.contains('glass-surface--svg')) cls.svg++;
            else if (g.classList.contains('glass-surface--fallback')) cls.fb++;
            else if (g.classList.contains('glass-surface--webgl')) cls.webgl++;
            else cls.other++;
            const r = g.getBoundingClientRect();
            if (r.height < 4) zero++;
          }
          const icons = [...document.querySelectorAll('.qs-icon svg:not(.glass-surface__filter)')].map(s => getComputedStyle(s).color);
          return {total: gs.length, cls, zero, icons,
                  docW: document.documentElement.scrollWidth, cliW: document.documentElement.clientWidth};
        }""")
        print('STATS:', stats)

        # 移动端
        m = await b.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=1, is_mobile=True, has_touch=True)
        mp = await m.new_page()
        await mp.goto(URL, wait_until='networkidle')
        await mp.wait_for_timeout(1200)
        if await mp.locator('input[type="password"]').count() > 0:
            ins = mp.locator('input')
            await ins.nth(0).fill('admin')
            await mp.locator('input[type="password"]').first.fill('admin')
            await mp.get_by_role('button', name='进入空间').click()
            await mp.wait_for_timeout(2500)
        await mp.screenshot(path=f'{OUT}/v2-mobile.png')
        mst = await mp.evaluate("() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, gs: document.querySelectorAll('.glass-surface').length})")
        print('MOBILE:', mst)
        print('ERRS:', errs[:8])
        await b.close()

asyncio.run(main())
