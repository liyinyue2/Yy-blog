import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'

SIZES = [(1440, 950), (1080, 800), (390, 844)]


async def login(pg):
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


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((m.type, m.text[:120])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append(('pageerror', str(e)[:120])))

        await login(pg)

        # ---- A. AI Agent 悬浮球零影响 ----
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(4500)
        ai = await pg.evaluate("""() => {
          const layer = document.querySelector('.assistant-layer');
          const orb = document.querySelector('.assistant-layer canvas, .assistant-layer svg');
          return {
            layerExists: !!layer,
            layerVisible: layer ? getComputedStyle(layer).display !== 'none' && layer.offsetWidth > 0 : false,
            orbRendered: !!orb,
            pointerEvents: layer ? getComputedStyle(layer).pointerEvents : null,
          };
        }""")
        print('AI orb:', json.dumps(ai))

        # ---- B. Docker 瓷砖链接保留 ----
        docker = await pg.evaluate("""() => {
          const tiles = [...document.querySelectorAll('.qs-tile')];
          const d = tiles.find(a => a.textContent.includes('Docker'));
          return d ? {href: d.getAttribute('href'), target: d.getAttribute('target'),
                      isGlass: !!d.querySelector('.glass-surface, .holo-icon')} : null;
        }""")
        print('Docker tile:', json.dumps(docker))

        # ---- C. 多尺寸 ----
        for w, h in SIZES:
            await pg.set_viewport_size({'width': w, 'height': h})
            await pg.wait_for_timeout(1800)
            st = await pg.evaluate("""() => ({
              sw: document.documentElement.scrollWidth,
              cw: document.documentElement.clientWidth,
              overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
              dockVisible: !!document.querySelector('.space-dock'),
            })""")
            await pg.screenshot(path=f'{OUT}/final-{w}.png')
            print(f'size {w}x{h}:', json.dumps(st))

        # ---- D. AI 页面 Dock 隐藏逻辑（原有行为不变）----
        await pg.set_viewport_size({'width': 1440, 'height': 950})
        await pg.goto('http://localhost:8080/space/ai/chat', wait_until='networkidle')
        await pg.wait_for_timeout(2500)
        aiDock = await pg.evaluate("() => !!document.querySelector('.space-dock')")
        print('AI page dock hidden (expect False):', aiDock)

        print('ERRORS:', len(errs))
        for e in errs[:6]:
            print(' ', e)
        await b.close()

asyncio.run(main())
