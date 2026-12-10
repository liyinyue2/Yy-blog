"""验证嵌套 backdrop-filter 采样规则：
.page 有 backdrop-filter 后，卡片的 backdrop-filter 是否视觉上无效果（只滤纯色）。
方法：滚动到固定位置，截两张图（卡片有/无 backdrop-filter），像素 diff。
"""
import asyncio, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/todos'

DIFF_JS = """
(a, b) => {
  const ca = document.createElement('canvas');
  ca.width = a.width; ca.height = a.height;
  ca.getContext('2d').drawImage(a, 0, 0);
  const cb = document.createElement('canvas');
  cb.width = b.width; cb.height = b.height;
  cb.getContext('2d').drawImage(b, 0, 0);
  const da = ca.getContext('2d').getImageData(0, 0, a.width, a.height).data;
  const db = cb.getContext('2d').getImageData(0, 0, b.width, b.height).data;
  let diff = 0;
  for (let i = 0; i < da.length; i += 4) {
    if (Math.abs(da[i] - db[i]) > 8 || Math.abs(da[i+1] - db[i+1]) > 8
        || Math.abs(da[i+2] - db[i+2]) > 8) diff++;
  }
  return +(diff / (da.length / 4) * 100).toFixed(2);
}
"""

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

        # DOM 嵌套确认
        nest = await pg.evaluate("""() => {
          const card = document.querySelector('.space-shell .card, .space-shell .list-card');
          const page = document.querySelector('.space-shell .space-page');
          const chain = [];
          let n = card;
          while (n && n !== document.body) {
            const cls = n.className && n.className.toString ? n.className.toString().split(' ')[0] : n.tagName;
            const s = getComputedStyle(n);
            chain.push(cls + (s.backdropFilter && s.backdropFilter !== 'none' ? ' [bd]' : ''));
            n = n.parentElement;
          }
          return {cardChain: chain.slice(0, 6),
                  pageBd: page ? getComputedStyle(page).backdropFilter : null};
        }""")
        print('DOM 嵌套:', json.dumps(nest, ensure_ascii=False))

        # 停雪（排除雪花动画干扰），固定滚动位置
        await pg.evaluate("() => { const c = document.querySelector('.pixel-snow-bg canvas'); if (c) c.style.display='none'; }")
        await pg.evaluate("window.scrollTo(0, 400)")
        await pg.wait_for_timeout(800)

        s1 = await pg.screenshot()
        await pg.evaluate("""() => {
          const st = document.createElement('style');
          st.id = '__t__';
          st.textContent = '.space-shell .card, .space-shell .lg-panel, .space-shell .list-card,'
            + '.space-shell .filter-card, .space-shell .todo-full, .space-shell .notes-edit'
            + ' { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
          document.head.appendChild(st);
        }""")
        await pg.wait_for_timeout(600)
        s2 = await pg.screenshot()
        await pg.evaluate("document.getElementById('__t__')?.remove()")

        # 页面层 blur 的可见性：去掉 page blur + 提高不透明度 vs 现状
        await pg.evaluate("""() => {
          const st = document.createElement('style');
          st.id = '__t2__';
          st.textContent = '.space-shell .space-page'
            + ' { backdrop-filter: none !important; -webkit-backdrop-filter: none !important;'
            + '   background: rgba(11, 16, 28, 0.72) !important; }';
          document.head.appendChild(st);
        }""")
        await pg.wait_for_timeout(600)
        s3 = await pg.screenshot()
        await pg.evaluate("document.getElementById('__t2__')?.remove()")

        import base64
        payload = {
            'a': 'data:image/png;base64,' + base64.b64encode(s1).decode(),
            'b': 'data:image/png;base64,' + base64.b64encode(s2).decode(),
            'c': 'data:image/png;base64,' + base64.b64encode(s3).decode(),
        }
        # 单次 evaluate 内完成加载 + 两次 diff（Image 元素无法跨 evaluate 传递）
        ALL_JS = """
(d) => new Promise(resolve => {
  const keys = Object.keys(d);
  Promise.all(keys.map(k => new Promise(res => {
    const im = new Image();
    im.onload = () => res([k, im]);
    im.src = d[k];
  }))).then(entries => {
    const m = Object.fromEntries(entries);
    const diff = (x, y) => {
      const w = x.width, h = x.height;
      const cx = document.createElement('canvas'); cx.width = w; cx.height = h;
      cx.getContext('2d').drawImage(x, 0, 0);
      const cy = document.createElement('canvas'); cy.width = w; cy.height = h;
      cy.getContext('2d').drawImage(y, 0, 0);
      const da = cx.getContext('2d').getImageData(0, 0, w, h).data;
      const db = cy.getContext('2d').getImageData(0, 0, w, h).data;
      let n = 0;
      for (let i = 0; i < da.length; i += 4) {
        if (Math.abs(da[i]-db[i]) > 8 || Math.abs(da[i+1]-db[i+1]) > 8
            || Math.abs(da[i+2]-db[i+2]) > 8) n++;
      }
      return +(n / (da.length / 4) * 100).toFixed(2);
    };
    resolve({d12: diff(m.a, m.b), d13: diff(m.a, m.c)});
  });
})
"""
        r = await pg.evaluate(ALL_JS, payload)
        print(f"卡片去 blur vs 现状：像素差异 {r['d12']}%  {'→ 视觉无差，可安全去掉' if r['d12'] < 1 else '→ 有可见差异'}")
        print(f"page 去 blur+提alpha vs 现状：像素差异 {r['d13']}%  {'→ 视觉无差，可安全去掉' if r['d13'] < 1 else '→ 有可见差异'}")
        await b.close()

asyncio.run(main())
