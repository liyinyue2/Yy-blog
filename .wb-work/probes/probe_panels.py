import asyncio, json
from playwright.async_api import async_playwright

JS = """() => {
  const pick = el => {
    if (!el) return null;
    const cs = getComputedStyle(el);
    return {
      cls: el.className.toString().slice(0, 70),
      bg: cs.backgroundColor,
      bgImg: cs.backgroundImage.slice(0, 100),
      bdf: (cs.backdropFilter || 'none').slice(0, 80),
    };
  };
  const r = {};
  // 时钟面板：找包含 .clock-face 的最近卡片祖先
  const clock = document.querySelector('.clock-face');
  let el = clock; let hops = [];
  while (el && hops.length < 6) {
    const cs = getComputedStyle(el);
    if (cs.backdropFilter !== 'none' || cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || cs.backgroundImage !== 'none')
      hops.push(pick(el));
    el = el.parentElement;
  }
  r.clockAncestors = hops;
  // 快捷启动卡
  const qs = document.querySelector('.qs-icon');
  let q = qs; const qh = [];
  while (q && qh.length < 6) {
    const cs = getComputedStyle(q);
    if (cs.backdropFilter !== 'none' || cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || cs.backgroundImage !== 'none')
      qh.push(pick(q));
    q = q.parentElement;
  }
  r.qsAncestors = qh;
  // 对照：待办卡
  const todo = document.querySelector('.card');
  r.firstCard = pick(todo);
  return r;
}"""


async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=['--enable-unsafe-swiftshader'])
        pg = await b.new_page(viewport={'width': 1440, 'height': 950})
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
        await pg.goto('http://localhost:8080/space/dashboard', wait_until='networkidle')
        await pg.wait_for_timeout(4500)
        st = await pg.evaluate(JS)
        print(json.dumps(st, ensure_ascii=False, indent=1))
        await b.close()

asyncio.run(main())
