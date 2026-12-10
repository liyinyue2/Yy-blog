"""用 getMatchedCSSRules 思路：直接枚举 document.styleSheets 找出
命中 .space-page 且带 backdrop-filter 的规则。"""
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
          const hits = [];
          for (const sheet of document.styleSheets) {
            let rules;
            try { rules = sheet.cssRules; } catch { continue; }
            const walk = (list, media) => {
              for (const r of list) {
                if (r.cssRules) { walk(r.cssRules, r.conditionText || media); continue; }
                if (!r.selectorText || !r.style) continue;
                const bd = r.style.getPropertyValue('backdrop-filter')
                  || r.style.getPropertyValue('-webkit-backdrop-filter');
                if (!bd) continue;
                const sel = r.selectorText;
                if (sel.includes('space-page') || sel.includes('glass-search__input')
                    || sel.includes('slide-ball') || sel.includes('glass-surface')
                    || sel === '.space-shell .space-page') {
                  hits.push({sel: sel.slice(0, 90), bd: bd.slice(0, 50),
                             href: (sheet.href || 'inline').split('/').pop()});
                }
              }
            };
            walk(rules, '');
          }
          return hits;
        }""")
        for x in r:
            print(json.dumps(x, ensure_ascii=False))
        await b.close()

asyncio.run(main())
