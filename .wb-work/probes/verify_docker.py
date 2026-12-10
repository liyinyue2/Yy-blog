import asyncio, json
from playwright.async_api import async_playwright


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})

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
        await pg.wait_for_timeout(4500)

        info = await pg.evaluate("""() => {
          // GlassShortcut 渲染的真实 <a> 可能带 .gl-sc 类而非 .qs-tile
          const candidates = [...document.querySelectorAll('a[href*="docker"]')];
          return candidates.map(a => ({
            cls: a.className.slice(0, 40),
            href: a.href,
            target: a.target,
            text: a.textContent.trim().slice(0, 20),
            hasGlass: !!a.querySelector('[class*="glass"], [class*="holo"]'),
          }));
        }""")
        print(json.dumps(info, indent=1))
        # 全部快捷瓷砖数量
        cnt = await pg.evaluate("""() => {
          const grid = document.querySelector('.qs-grid');
          return {gridExists: !!grid, children: grid ? grid.children.length : 0,
                  childTag: grid ? grid.children[0]?.tagName : null,
                  childCls: grid ? grid.children[0]?.className?.slice(0, 40) : null};
        }""")
        print(json.dumps(cnt, indent=1))
        await b.close()

asyncio.run(main())
