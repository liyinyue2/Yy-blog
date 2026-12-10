"""查剩余 9 个滚动区 bd 元素的具体身份与样式来源。"""
import asyncio, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await pg.goto('http://localhost:8080/space/todos', wait_until='networkidle')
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
        await pg.wait_for_timeout(3000)

        r = await pg.evaluate("""() => {
          const out = [];
          [...document.querySelectorAll('.space-shell *')].forEach(el => {
            const s = getComputedStyle(el);
            if (!(s.backdropFilter && s.backdropFilter !== 'none')) return;
            let n = el, isFixed = false;
            while (n && n !== document.body) {
              const ps = getComputedStyle(n);
              if (['fixed','sticky'].includes(ps.position)) { isFixed = true; break; }
              n = n.parentElement;
            }
            if (isFixed) return;
            out.push({
              cls: el.className.toString().slice(0, 50),
              bd: s.backdropFilter.slice(0, 60),
              parent: el.parentElement ? el.parentElement.className.toString().split(' ')[0] : '',
              w: el.offsetWidth, h: el.offsetHeight
            });
          });
          return out;
        }""")
        for x in r:
            print(json.dumps(x, ensure_ascii=False))
        await b.close()

asyncio.run(main())
