import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'
URL = 'http://localhost:8080/wb-test-glass.html'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1280, 'height': 1750})
        errs = []
        pg.on('console', lambda m: errs.append(m.type + ': ' + m.text[:200]) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:200]))
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(3500)  # 等 intro 播完
        await pg.screenshot(path=f'{OUT}/wb-test-glass.png', full_page=True)

        stats = await pg.evaluate("""() => {
          const roots = [...document.querySelectorAll('.glass-icons')];
          const canv = [...document.querySelectorAll('.glass-icons-canvas')];
          return {
            giRoots: roots.length,
            icons: document.querySelectorAll('[data-glass-icon]').length,
            canvases: canv.map(c => ({w: c.width, h: c.height, visible: c.style.width})),
            gsIcons: document.querySelectorAll('#gs-mix .glass-surface').length,
            labels: [...document.querySelectorAll('.glass-icon-label')].filter(l => l.textContent.trim()).length,
          };
        }""")
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        print('ERRS:', errs[:8])
        await b.close()

asyncio.run(main())
