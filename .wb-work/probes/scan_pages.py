import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'
PAGES = [
    ('dashboard', '/space/dashboard'),
    ('notes', '/space/notes'),
    ('todos', '/space/todos'),
    ('pomodoro', '/space/pomodoro'),
    ('bookmarks', '/space/bookmarks'),
    ('alerts', '/space/alerts'),
    ('site', '/space/site'),
    ('music', '/space/music'),
    ('ai', '/space/ai'),
]


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        ctx = await b.new_context(viewport={'width': 1440, 'height': 950})
        pg = await ctx.new_page()
        allerr = []
        pg.on('console', lambda m: allerr.append(('CONSOLE', pg.url.split('/space/')[-1], m.text[:120])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: allerr.append(('PAGEERROR', pg.url.split('/space/')[-1], str(e)[:120])))

        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            i = pg.locator('input'); await i.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)

        for name, path in PAGES:
            await pg.goto('http://localhost:8080' + path, wait_until='networkidle')
            await pg.wait_for_timeout(1400)
            await pg.screenshot(path=f'{OUT}/pg-{name}.png')
            st = await pg.evaluate("""() => ({
              gs: document.querySelectorAll('.glass-surface').length,
              zero: [...document.querySelectorAll('.glass-surface')].filter(g => g.getBoundingClientRect().height < 4).length,
              sw: document.documentElement.scrollWidth,
              cw: document.documentElement.clientWidth,
            })""")
            print(f'{name:12s} gs={st["gs"]:3d} zero={st["zero"]} overflow={st["sw"]>st["cw"]} ({st["sw"]}/{st["cw"]})')

        print('\nERRORS:', len(allerr))
        for e in allerr[:10]:
            print(' ', e)
        await b.close()

asyncio.run(main())
