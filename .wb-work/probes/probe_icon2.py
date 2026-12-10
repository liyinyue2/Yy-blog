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
        data = await pg.evaluate("""() => {
          const tile = document.querySelector('.qs-icon');
          const real = tile.querySelector('.qs-icon__svg svg');
          const r = real ? getComputedStyle(real) : null;
          const box = real ? real.getBoundingClientRect() : null;
          const tileBox = tile.getBoundingClientRect();
          return {
            html: tile.outerHTML.slice(0, 700),
            realInlineStyle: real ? real.getAttribute('style') : null,
            realColor: r ? r.color : null,
            realStroke: r ? r.stroke : null,
            realOpacity: r ? r.opacity : null,
            realFill: r ? r.fill : null,
            realStrokeWidth: r ? r.strokeWidth : null,
            realBox: box ? {x: box.x, y: box.y, w: box.width, h: box.height} : null,
            tileBox: {x: tileBox.x, y: tileBox.y, w: tileBox.width, h: tileBox.height},
          };
        }""")
        print(json.dumps(data, ensure_ascii=False, indent=2))
        await b.close()

asyncio.run(main())
