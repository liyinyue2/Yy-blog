import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})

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

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(1800)

        info = await pg.evaluate("""() => {
          const h = document.querySelector('.hello');
          if (!h) return {found: false};
          const cs = getComputedStyle(h);
          const chain = [];
          let el = h;
          while (el && el !== document.documentElement) {
            const c = getComputedStyle(el);
            chain.push({
              tag: el.tagName + '.' + (el.className && el.className.toString().split(' ')[0] || ''),
              bg: c.backgroundColor,
              bdf: c.backdropFilter || c.webkitBackdropFilter,
              filter: c.filter,
              isolation: c.isolation,
              willChange: c.willChange,
              transform: c.transform !== 'none',
              opacity: c.opacity,
              overflow: c.overflow,
            });
            el = el.parentElement;
          }
          return {found: true, self: chain[0], chain: chain.slice(1, 6)};
        }""")
        print(json.dumps(info, indent=1))

        await b.close()

asyncio.run(main())
