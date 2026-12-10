"""量化固定件（侧栏/搜索框/Dock）SVG 折射在滚动时的代价。
对比：现状（3 处 url() 折射） vs 全部换 GPU blur。
"""
import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/todos'

SAMPLE_JS = """
() => new Promise(resolve => {
  const deltas = [];
  let last = performance.now();
  let n = 0;
  function tick(t) {
    deltas.push(t - last);
    last = t;
    if (++n < 120) requestAnimationFrame(tick);
    else {
      deltas.shift();
      const avg = deltas.reduce((s, x) => s + x, 0) / deltas.length;
      resolve(+avg.toFixed(1));
    }
  }
  requestAnimationFrame(tick);
  let scrolled = 0;
  const iv = setInterval(() => {
    const d = scrolled > 600 ? -1 : 1;
    window.scrollBy(0, 60 * d);
    scrolled += 60 * d;
  }, 16);
  setTimeout(() => clearInterval(iv), 2000);
})
"""


async def measure(pg, label, setup=None, rounds=2):
    if setup:
        await pg.evaluate(setup)
        await pg.wait_for_timeout(500)
    await pg.evaluate("window.scrollTo(0, 0)")
    await pg.wait_for_timeout(500)
    vals = []
    for _ in range(rounds):
        vals.append(await pg.evaluate(SAMPLE_JS))
        await pg.wait_for_timeout(400)
    avg = sum(vals) / len(vals)
    print(f"{label}: {['%.1f' % v for v in vals]} 均值 {avg:.1f}ms")
    return avg


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(900)
        if await pg.locator('input[type="password"]').count() > 0:
            await pg.locator('input').nth(0).fill('admin')
            await pg.locator('input[type="password"]').first.fill('admin')
            try:
                await pg.get_by_role('button', name='进入空间').click(timeout=4000)
            except Exception:
                pass
            await pg.wait_for_timeout(3000)
        await pg.goto(URL, wait_until='networkidle')
        await pg.wait_for_timeout(4000)

        a = await measure(pg, 'A 现状（3 处固定件折射）', rounds=3)
        b_ = await measure(pg, 'B 固定件折射→GPU blur', """
            () => {
              const st = document.createElement('style');
              st.id = '__fix_test__';
              st.textContent = '.space-shell .space-sidebar, .space-shell .space-dock,'
                + '.space-shell .ts-glass { backdrop-filter: blur(10px) saturate(1.4) !important;'
                + '-webkit-backdrop-filter: blur(10px) saturate(1.4) !important; }';
              document.head.appendChild(st);
            }""", rounds=3)
        await pg.evaluate("document.getElementById('__fix_test__')?.remove()")

        print(f"\n固定件折射代价：{a} → {b_}ms（节省 {a - b_:.1f}ms/帧，{(a - b_) / a * 100:.0f}%）")
        await b.close()

asyncio.run(main())
