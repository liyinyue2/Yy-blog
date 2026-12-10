"""待办页截图探针：验证 g-tag danger/p-normal 深色覆盖效果。"""
import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        errs = []
        pg.on('console', lambda m: errs.append((m.type, m.text[:150])) if m.type == 'error' else None)
        pg.on('pageerror', lambda e: errs.append(('pageerror', str(e)[:150])))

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

        await pg.goto('http://localhost:8080/space/todos', wait_until='networkidle')
        await pg.wait_for_timeout(4000)

        st = await pg.evaluate("""() => {
          const tags = [...document.querySelectorAll('.space-shell .g-tag')].slice(0, 8);
          return {
            tagCount: document.querySelectorAll('.space-shell .g-tag').length,
            samples: tags.map(t => {
              const s = getComputedStyle(t);
              return {text: t.textContent.trim().slice(0, 8), cls: t.className,
                      bg: s.backgroundColor, color: s.color};
            }),
          };
        }""")
        print(json.dumps(st, ensure_ascii=False, indent=1))
        await pg.screenshot(path=f'{OUT}/todos-tags.png')

        print('ERRORS:', len(errs))
        for e in errs[:6]:
            print(' ', e)
        await b.close()

asyncio.run(main())
