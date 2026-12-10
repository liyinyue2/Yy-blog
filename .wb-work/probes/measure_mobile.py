import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/dashboard'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
        pg = await ctx.new_page()
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            i = pg.locator('input'); await i.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)
        # 滚到底
        await pg.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        await pg.wait_for_timeout(900)
        await pg.screenshot(path='G:/Yy-blog/.wb-work/screenshots/v2-mobile-bottom.png')

        r = await pg.evaluate("""() => {
          const body = document.querySelector('.space-body');
          const dock = document.querySelector('.space-dock');
          const R = e => { const r = e.getBoundingClientRect(); return {y: Math.round(r.y), h: Math.round(r.height), bottom: Math.round(r.bottom)}; };
          const lastCard = [...document.querySelectorAll('.gs-card')].pop();
          return {
            body: body ? {...R(body), pb: getComputedStyle(body).paddingBottom} : null,
            dock: dock ? R(dock) : null,
            lastCard: lastCard ? R(lastCard) : null,
            docH: document.documentElement.scrollHeight,
            winH: window.innerHeight,
          };
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=2))
        await b.close()

asyncio.run(main())
