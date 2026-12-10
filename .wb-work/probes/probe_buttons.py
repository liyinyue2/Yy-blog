import asyncio, json
from playwright.async_api import async_playwright

OUT = 'G:/Yy-blog/.wb-work/screenshots'

JS = """() => {
  const pick = el => {
    if (!el) return null;
    const cs = getComputedStyle(el);
    return {
      cls: el.className.toString().slice(0, 80),
      bg: cs.backgroundColor,
      bgImage: cs.backgroundImage.slice(0, 60),
      color: cs.color,
      bdf: (cs.backdropFilter || cs.webkitBackdropFilter || 'none').slice(0, 90),
      radius: cs.borderRadius,
    };
  };
  const surfaceMode = el => {
    const w = el && el.closest('.glass-surface');
    return w ? w.className.match(/glass-surface--(svg|webgl|fallback)/)?.[1] : null;
  };
  const r = {};
  // 侧栏导航项（GlassNavigationItem）
  const nav = document.querySelector('.gl-nav');
  r.nav = pick(nav); r.navMode = surfaceMode(nav);
  // 图标按钮（GlassIconButton：顶栏/Dock）
  const ib = document.querySelector('.gl-ib');
  r.iconBtn = pick(ib); r.ibMode = surfaceMode(ib);
  // 仪表盘快捷按钮（GlassButton）
  const qb = document.querySelector('.quick-btn .gs-btn') || document.querySelector('.gs-btn');
  r.glassBtn = pick(qb); r.qbMode = surfaceMode(qb);
  // 快捷启动瓷砖（GlassShortcut）
  const sc = document.querySelector('.gl-sc__tile');
  r.shortcut = pick(sc); r.scMode = surfaceMode(sc);
  // 全部 glass-surface 实例的模式统计
  r.modes = {};
  document.querySelectorAll('.glass-surface').forEach(el => {
    const m = el.className.match(/glass-surface--(svg|webgl|fallback)/)?.[1] || '?';
    r.modes[m] = (r.modes[m] || 0) + 1;
  });
  // glass-surface 总数
  r.surfaceCount = document.querySelectorAll('.glass-surface').length;
  // --gl-ink 实际值（图标墨色是否适配深色）
  r.ink = getComputedStyle(document.querySelector('.space-shell')).getPropertyValue('--gl-ink').trim();
  r.inkSoft = getComputedStyle(document.querySelector('.space-shell')).getPropertyValue('--gl-ink-soft').trim();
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
