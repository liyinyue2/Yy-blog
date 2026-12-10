"""page 去 bd 后，再验证：卡片 blur 的可见性（现在卡片直接面对雪景）。"""
import asyncio, base64, json
from playwright.async_api import async_playwright

URL = 'http://localhost:8080/space/todos'

ALL_JS = """
(d) => new Promise(resolve => {
  Promise.all(Object.entries(d).map(([k, v]) => new Promise(res => {
    const im = new Image();
    im.onload = () => res([k, im]);
    im.src = v;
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
    resolve({dab: diff(m.a, m.b), dac: diff(m.a, m.c)});
  });
})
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

        # 不断雪（让卡片面对真实动态雪景），滚动到中部
        await pg.evaluate("window.scrollTo(0, 400)")
        await pg.wait_for_timeout(600)
        s1 = await pg.screenshot()

        # 去掉卡片 blur
        await pg.evaluate("""() => {
          const st = document.createElement('style'); st.id = '__t__';
          st.textContent = '.space-shell .card, .space-shell .lg-panel, .space-shell .space-page > .panel,'
            + '.space-shell .notes-edit, .space-shell .todo-full, .space-shell .filter-card, .space-shell .list-card'
            + ' { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
          document.head.appendChild(st);
        }""")
        await pg.wait_for_timeout(600)
        s2 = await pg.screenshot()
        await pg.evaluate("document.getElementById('__t__')?.remove()")

        # 去掉卡片 blur + 所有按钮/输入框 blur
        await pg.evaluate("""() => {
          const st = document.createElement('style'); st.id = '__t2__';
          st.textContent = '.space-shell * { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
          document.head.appendChild(st);
        }""")
        await pg.wait_for_timeout(600)
        s3 = await pg.screenshot()
        await pg.evaluate("document.getElementById('__t2__')?.remove()")

        payload = {
            'a': 'data:image/png;base64,' + base64.b64encode(s1).decode(),
            'b': 'data:image/png;base64,' + base64.b64encode(s2).decode(),
            'c': 'data:image/png;base64,' + base64.b64encode(s3).decode(),
        }
        r = await pg.evaluate(ALL_JS, payload)
        print(f"卡片去 blur（面对雪景）vs 现状：{r['dab']}%")
        print(f"全 space 去 backdrop-filter vs 现状：{r['dac']}%")
        await b.close()

asyncio.run(main())
