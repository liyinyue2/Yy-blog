import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/dashboard'


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            ins = pg.locator('input')
            await ins.nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            await pg.get_by_role('button', name='进入空间').click()
            await pg.wait_for_timeout(2600)

        info = await pg.evaluate("""() => {
          const R = el => { const r = el.getBoundingClientRect(); return {y: Math.round(r.y + window.scrollY), h: Math.round(r.height), x: Math.round(r.x), w: Math.round(r.width)}; };
          const out = {shell: null, pages: [], cols: [], cards: [], scroll: {}};
          const shell = document.querySelector('.space-shell');
          if (shell) out.shell = {...R(shell), cls: shell.className};
          const main = document.querySelector('.space-main, .dash-page, .dash-wrap');
          if (main) out.main = {...R(main), cls: main.className};

          const cols = document.querySelector('.dash-cols');
          out.colsCls = cols ? cols.className : null;
          out.colsDisplay = cols ? getComputedStyle(cols).display : null;
          out.colsRowGap = cols ? getComputedStyle(cols).rowGap : null;
          out.colsAlign = cols ? getComputedStyle(cols).alignItems : null;

          for (const c of document.querySelectorAll('.dash-left, .dash-right')) {
            const cs = getComputedStyle(c);
            out.cols.push({cls: c.className, ...R(c), children: c.children.length,
                           gap: cs.gap, padTop: cs.paddingTop, display: cs.display});
          }
          for (const c of document.querySelectorAll('.dash-cols > *, .widget')) {
            const cs = getComputedStyle(c);
            out.cards.push({cls: (c.className||'').toString().slice(0,60), tag: c.tagName.toLowerCase(), ...R(c),
                            mt: cs.marginTop, pt: cs.paddingTop, pos: cs.position});
          }
          out.scroll = {
            bodyH: document.body.scrollHeight,
            docH: document.documentElement.scrollHeight,
            winH: window.innerHeight,
            bodyScrollH: document.body.scrollHeight
          };
          // 找滚动容器
          out.scrollers = [...document.querySelectorAll('div,main')].filter(e => e.scrollHeight > e.clientHeight + 40 && getComputedStyle(e).overflowY !== 'visible')
             .slice(0,6).map(e => ({cls: (e.className||'').toString().slice(0,50), sh: e.scrollHeight, ch: e.clientHeight, ov: getComputedStyle(e).overflowY}));
          return out;
        }""")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        await b.close()

asyncio.run(main())
