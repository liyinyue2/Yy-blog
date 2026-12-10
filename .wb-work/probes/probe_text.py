import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/dashboard'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            i = pg.locator('input'); await i.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)
        await pg.wait_for_timeout(2000)
        r = await pg.evaluate("""() => {
          const pick = (sel) => {
            const el = document.querySelector(sel);
            if (!el) return null;
            const cs = getComputedStyle(el);
            const r2 = el.getBoundingClientRect();
            return {color: cs.color, blend: cs.mixBlendMode, size: Math.round(r2.width)+'x'+Math.round(r2.height), txt: el.textContent.trim().slice(0,16)};
          };
          return {
            greetH: pick('.dash-greet h1, .greet h1, h1'),
            greetSub: pick('.dash-greet p, .greet p, .greet-sub'),
            topClock: pick('.top-clock'),
            topClockB: pick('.top-clock b'),
            topClockS: pick('.top-clock span'),
            heroEls: [...document.querySelectorAll('.dash-head, .hero, .greet-wrap')].map(e => ({cls: e.className, bg: getComputedStyle(e).backgroundImage.slice(0,80)})),
          };
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=2))
        await b.close()

asyncio.run(main())
