"""滚动性能探针：定位液态玻璃 + PixelSnow 下的滚动卡顿瓶颈。

对照实验：
  A 基线：现状滚动
  B 暂停 PixelSnow 动画后滚动（验证雪花每帧重绘是否导致 backdrop 缓存失效）
  C 隐藏卡片 backdrop-filter 后滚动（验证 SVG displacement 折射成本）
每个阶段用 rAF 采样帧间隔 + 模拟滚轮滚动。
注意：本环境是 SwiftShader 软件渲染，绝对值偏高，看相对差异。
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
      deltas.shift(); // 丢第一帧
      const sorted = [...deltas].sort((a, b) => a - b);
      const avg = deltas.reduce((s, x) => s + x, 0) / deltas.length;
      const long20 = deltas.filter(x => x > 20).length;   // <50fps 帧
      const long33 = deltas.filter(x => x > 33).length;   // <30fps 帧
      const p95 = sorted[Math.floor(sorted.length * 0.95)];
      resolve({avg: +avg.toFixed(1), p95: +p95.toFixed(1),
               fps20: 120 - long20, stuck33: long33});
    }
  }
  requestAnimationFrame(tick);
  // 采样窗口内持续滚动
  let scrolled = 0;
  const dir = () => scrolled > 600 ? -1 : 1;
  const iv = setInterval(() => {
    window.scrollBy(0, 60 * dir());
    scrolled += 60 * dir();
  }, 16);
  setTimeout(() => clearInterval(iv), 2000);
})
"""


async def phase(pg, name, setup=None):
    if setup:
        await pg.evaluate(setup)
        await pg.wait_for_timeout(400)
    await pg.evaluate("window.scrollTo(0, 0)")
    await pg.wait_for_timeout(600)
    r = await pg.evaluate(SAMPLE_JS)
    print(f"{name}: {json.dumps(r)}")
    return r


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

        # 环境盘点：玻璃实例数 / 折射类型 / 雪花是否在跑
        env = await pg.evaluate("""() => {
          const glass = [...document.querySelectorAll('[class*="glass-surface"]')];
          const kinds = {};
          glass.forEach(g => {
            const k = [...g.classList].find(c => c.startsWith('glass-surface--')) || 'other';
            kinds[k] = (kinds[k] || 0) + 1;
          });
          const cards = document.querySelectorAll(
            '.space-shell .card, .space-shell .lg-panel, .space-shell .list-card, .space-shell .filter-card');
          let cardBd = 0;
          cards.forEach(c => {
            const s = getComputedStyle(c);
            if (s.backdropFilter && s.backdropFilter !== 'none') cardBd++;
          });
          return {glassKinds: kinds, cards: cards.length, cardsWithBackdrop: cardBd,
                  docH: document.documentElement.scrollHeight};
        }""")
        print('ENV:', json.dumps(env))

        a = await phase(pg, 'A 基线滚动        ')
        b_ = await phase(pg, 'B 暂停雪花动画    ',
                         "() => { const c = document.querySelector('.pixel-snow-bg canvas');"
                         " if (c) c.style.display = 'none'; }")
        c_ = await phase(pg, 'C B+卡片去折射    ',
                         """() => {
                           const st = document.createElement('style');
                           st.id = '__perf_test__';
                           st.textContent = '.space-shell .card, .space-shell .lg-panel,'
                             + '.space-shell .list-card, .space-shell .filter-card,'
                             + '.space-shell .space-sidebar, .space-shell .space-dock, .space-shell .ts-glass'
                             + ' { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
                           document.head.appendChild(st);
                         }""")
        # 恢复
        await pg.evaluate("""() => {
          document.getElementById('__perf_test__')?.remove();
          const c = document.querySelector('.pixel-snow-bg canvas');
          if (c) c.style.display = '';
        }""")
        d = await phase(pg, 'D 恢复后基线复测  ')

        print(f"\n对比：基线avg {a['avg']}ms → 停雪 {b_['avg']}ms → 停雪+去折射 {c_['avg']}ms → 恢复 {d['avg']}ms")
        await b.close()

asyncio.run(main())
