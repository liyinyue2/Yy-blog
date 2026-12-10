import asyncio, json
from playwright.async_api import async_playwright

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

        info = await pg.evaluate("""() => {
          const c = document.querySelector('.holo-mosaic-canvas');
          if (!c) return {found: false};
          const cs = getComputedStyle(c);
          const parent = c.parentElement;
          const pcs = getComputedStyle(parent);
          const gps = getComputedStyle(parent.parentElement);
          // 画一个像素采样看 canvas 是否真的在画东西
          return {
            canvasCss: {
              position: cs.position, inset: cs.inset, zIndex: cs.zIndex,
              opacity: cs.opacity, display: cs.display, visibility: cs.visibility,
            },
            parent: {
              cls: parent.className, position: pcs.position, zIndex: pcs.zIndex,
              inset: pcs.inset, overflow: pcs.overflow,
            },
            grandparent: {
              cls: parent.parentElement.className,
              position: gps.position, zIndex: gps.zIndex,
              bg: gps.backgroundColor,
            },
          };
        }""")
        print(json.dumps(info, indent=1))

        # 截图时禁用动画拿一帧稳定的
        await pg.wait_for_timeout(800)
        await pg.screenshot(path='G:/Yy-blog/.wb-work/screenshots/bg-check.png')
        await b.close()

asyncio.run(main())
