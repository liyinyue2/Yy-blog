import asyncio, json
from playwright.async_api import async_playwright


async def login(pg):
    await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
    await pg.wait_for_timeout(800)
    pw = pg.locator('input[type="password"]')
    if await pw.count() > 0:
        # 用户名输入框（第一个 input）
        ins = pg.locator('input')
        await ins.nth(0).fill('admin')
        await pw.first.fill('admin')
        await pg.get_by_role('button', name='进入空间').click()
        await pg.wait_for_timeout(2500)


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append(m.type + ': ' + m.text[:200]) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append('pageerror: ' + str(e)[:200]))
        await login(pg)
        print('URL after login:', pg.url)
        n = await pg.evaluate("() => ({qs: document.querySelectorAll('.qs-icon').length, gs: document.querySelectorAll('.glass-surface').length})")
        print('counts:', n)

        data = await pg.evaluate("""() => {
          const out = [];
          for (const tile of document.querySelectorAll('.qs-icon')) {
            const svg = tile.querySelector('svg');
            const cs = getComputedStyle(tile);
            const sv = svg ? getComputedStyle(svg) : null;
            const wrap = tile.querySelector('.glass-surface__content');
            const w = wrap ? getComputedStyle(wrap) : null;
            out.push({
              label: tile.parentElement.querySelector('em')?.textContent,
              cls: tile.className,
              tileOpacity: cs.opacity,
              tileColor: cs.color,
              tileBg: cs.backgroundColor,
              svgInline: svg ? svg.getAttribute('style') : null,
              svgColor: sv ? sv.color : null,
              svgStroke: sv ? sv.stroke : null,
              svgOpacity: sv ? sv.opacity : null,
              contentOpacity: w ? w.opacity : null,
            });
          }
          return out;
        }""")
        print(json.dumps(data, ensure_ascii=False, indent=2))
        await pg.screenshot(path='G:/Yy-blog/.wb-work/screenshots/after-login.png')
        print('ERRS:', errs[:8])
        await b.close()

asyncio.run(main())
