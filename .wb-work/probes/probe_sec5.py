import asyncio, json
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1280, 'height': 1750})
        await pg.goto('http://localhost:8080/wb-test-glass.html', wait_until='networkidle')
        await pg.wait_for_timeout(2000)
        r = await pg.evaluate("""() => {
          const mix = document.querySelector('#gs-mix');
          const surfaces = [...mix.querySelectorAll('.glass-surface')];
          return surfaces.map(s => {
            const span = s.querySelector('span');
            const svg = s.querySelector('svg');
            const cs = svg ? getComputedStyle(svg) : null;
            return {
              cls: s.className,
              spanHTML: span ? span.innerHTML.slice(0, 120) : null,
              hasSvg: !!svg,
              svgColor: cs ? cs.color : null,
              svgStroke: cs ? cs.stroke : null,
              svgW: svg ? svg.getBoundingClientRect().width : 0,
              svgH: svg ? svg.getBoundingClientRect().height : 0,
              spanSize: span ? span.getBoundingClientRect().width + 'x' + span.getBoundingClientRect().height : null,
              contentPad: getComputedStyle(s.querySelector('.glass-surface__content')).padding,
            };
          });
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=2))
        await b.close()

asyncio.run(main())
