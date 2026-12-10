import asyncio, json
from playwright.async_api import async_playwright


async def login(pg):
    await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
    await pg.wait_for_timeout(800)
    if await pg.locator('input[type="password"]').count() > 0:
        ins = pg.locator('input')
        await ins.nth(0).fill('admin')
        await pg.locator('input[type="password"]').first.fill('admin')
        await pg.get_by_role('button', name='进入空间').click()
        await pg.wait_for_timeout(2500)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await login(pg)
        res = await pg.evaluate("""() => {
          const isGlass = (el) => !!el.closest('.glass-surface');
          const out = {buttons: [], nonGlass: []};
          const all = [...document.querySelectorAll('button, [role=button], a.g-btn, .g-btn, input, .top-search, .al-more, .space-dock a, .space-sidebar a')];
          for (const el of all) {
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) continue;
            if (r.y > 3000) continue;
            const cs = getComputedStyle(el);
            out.buttons.push({
              tag: el.tagName.toLowerCase(),
              cls: (el.className || '').toString().slice(0, 70),
              txt: (el.textContent || '').trim().slice(0, 18),
              glass: isGlass(el),
              w: Math.round(r.width), h: Math.round(r.height),
              bg: cs.backgroundColor,
              bgImg: cs.backgroundImage.slice(0, 50),
              shadow: cs.boxShadow.slice(0, 60),
            });
          }
          return out;
        }""")
        for x in res['buttons']:
            print(('GLASS ' if x['glass'] else '---   '), x['tag'], '|', x['txt'], '|', x['cls'], '|', x['w'], 'x', x['h'], '|', x['bg'], '|', x['bgImg'][:40])
        await b.close()

asyncio.run(main())
