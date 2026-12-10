"""定位真正的滚动容器 + 盘点滚动区内所有 backdrop-filter 元素。"""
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
          const scrollers = [];
          document.querySelectorAll('.space-shell *').forEach(el => {
            if (el.scrollHeight > el.clientHeight + 50 && el.clientHeight > 200) {
              const s = getComputedStyle(el);
              if (['auto','scroll'].includes(s.overflowY)) {
                scrollers.push({cls: el.className.toString().split(' ').slice(0,2).join('.'),
                                sh: el.scrollHeight, ch: el.clientHeight});
              }
            }
          });
          // 滚动容器内的 bd 元素
          const bdInScroll = [];
          const sc = document.querySelector('.space-body, .space-main') || document;
          sc.querySelectorAll('*').forEach(el => {
            const s = getComputedStyle(el);
            if (s.backdropFilter && s.backdropFilter !== 'none') {
              const inGlass = !!el.closest('[class*="glass-surface"]');
              if (!inGlass) bdInScroll.push(el.className.toString().split(' ')[0]);
            }
          });
          // 官方 glass-surface 实例在滚动容器内的数量
          let glassInScroll = 0, glassFixed = 0;
          document.querySelectorAll('[class*="glass-surface--"]').forEach(el => {
            const inScrollArea = !!el.closest('.space-body, .space-main, .space-page, .card, .widget');
            // 用几何判断：随内容滚 = 元素视口位置随滚动变化（粗测：在滚动容器子树内）
            (inScrollArea ? glassInScroll++ : glassFixed++);
          });
          return {scrollers, bdInScroll: bdInScroll.slice(0, 12), bdCount: bdInScroll.length,
                  glassInScroll, glassFixed};
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=1))
        await b.close()

asyncio.run(main())
