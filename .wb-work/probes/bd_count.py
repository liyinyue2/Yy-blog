"""统计滚动区剩余 backdrop-filter 元素数量（优化验收）。"""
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
          const bd = [...document.querySelectorAll('.space-shell *')].filter(el => {
            const s = getComputedStyle(el);
            return s.backdropFilter && s.backdropFilter !== 'none';
          });
          let fixedLike = 0, scrollLike = 0;
          const scrollNames = {};
          bd.forEach(el => {
            let n = el, isFixed = false;
            while (n && n !== document.body) {
              const s = getComputedStyle(n);
              if (['fixed','sticky'].includes(s.position)) { isFixed = true; break; }
              n = n.parentElement;
            }
            const name = (el.className.toString().split(' ')[0]) || el.tagName;
            if (isFixed) fixedLike++;
            else { scrollLike++; scrollNames[name] = (scrollNames[name] || 0) + 1; }
          });
          return {total: bd.length, fixedLike, scrollLike, scrollNames};
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=1))
        await b.close()

asyncio.run(main())
