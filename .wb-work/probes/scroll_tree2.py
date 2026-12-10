"""滚动真实归因：window 滚动还是内部容器？bd 元素按滚动归属分组。"""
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
          const winScrolls = document.documentElement.scrollHeight > innerHeight + 50;
          // 对每个 bd 元素判断：滚动时它的视口位置变不变（固定件 vs 随滚内容）
          const bd = [...document.querySelectorAll('.space-shell *')].filter(el => {
            const s = getComputedStyle(el);
            return s.backdropFilter && s.backdropFilter !== 'none';
          });
          const out = {winScrolls, total: bd.length};
          // 按几何位置分类的替身：body 直接子元素（fixed 层） vs 深层
          let fixedLike = 0, scrollLike = 0;
          const fixedNames = [], scrollNames = {};
          bd.forEach(el => {
            // 是否是 fixed/sticky 或其祖先
            let n = el, isFixed = false;
            while (n && n !== document.body) {
              const s = getComputedStyle(n);
              if (['fixed','sticky'].includes(s.position)) { isFixed = true; break; }
              n = n.parentElement;
            }
            const name = (el.className.toString().split(' ')[0]) || el.tagName;
            if (isFixed) { fixedLike++; if (fixedNames.length < 8) fixedNames.push(name); }
            else {
              scrollLike++;
              scrollNames[name] = (scrollNames[name] || 0) + 1;
            }
          });
          out.fixedLike = fixedLike; out.scrollLike = scrollLike;
          out.fixedNames = fixedNames; out.scrollNames = scrollNames;
          return out;
        }""")
        print(json.dumps(r, ensure_ascii=False, indent=1))
        await b.close()

asyncio.run(main())
