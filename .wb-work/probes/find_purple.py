import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={'width':1080,'height':700})
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(1200)
        r = await pg.evaluate("""() => {
          const out = [];
          const walk = (el, depth) => {
            if (depth > 6) return;
            const cs = getComputedStyle(el);
            const bg = cs.backgroundImage + ' | ' + cs.backgroundColor;
            if (/gradient/.test(cs.backgroundImage) && el.getBoundingClientRect().width > 100) {
              out.push({tag: el.tagName.toLowerCase(), cls: (el.className||'').toString().slice(0,60), bg: bg.slice(0,400)});
            }
            for (const c of el.children) walk(c, depth+1);
          };
          walk(document.body, 0);
          const bodyCS = getComputedStyle(document.body);
          const htmlCS = getComputedStyle(document.documentElement);
          return {layers: out, bodyBg: bodyCS.backgroundImage.slice(0,300), bodyColor: bodyCS.backgroundColor,
                  htmlBg: htmlCS.backgroundImage.slice(0,300), htmlColor: htmlCS.backgroundColor,
                  gate: !!document.querySelector('.space-gate'),
                  gateCS: document.querySelector('.space-gate') ? getComputedStyle(document.querySelector('.space-gate')).backgroundImage.slice(0,300) : null};
        }""")
        import json; print(json.dumps(r, ensure_ascii=False, indent=2))
        await b.close()
asyncio.run(main())
