"""玻璃感回归验证：卡片/按钮 blur 生效 + 滚动帧时长对比。"""
import asyncio, json
from playwright.async_api import async_playwright

URL = "http://localhost:8082/space"

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await browser.new_page(viewport={"width": 1440, "height": 900})
        await pg.goto(URL, wait_until="networkidle")
        # 登录
        await pg.fill('input[type="text"]', "admin")
        await pg.fill('input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(1500)

        # 1. 盘点滚动区带 bd 的元素（computed style）
        info = await pg.evaluate("""() => {
            const els = [...document.querySelectorAll('.space-page, .card, .lg-panel, .glass-surface--fallback, .g-btn, .top-icon, .sb-tool, .sb-item.on, .ts-glass')];
            const bd = [];
            for (const el of els) {
                const s = getComputedStyle(el);
                const f = s.backdropFilter || s.webkitBackdropFilter;
                if (f && f !== 'none') {
                    const r = el.getBoundingClientRect();
                    bd.push({ cls: el.className.split(' ').slice(0,2).join('.'), bd: f.slice(0, 60), w: Math.round(r.width), h: Math.round(r.height) });
                }
            }
            return bd;
        }""")
        print("带 backdrop-filter 的元素：", len(info))
        for x in info[:15]:
            print("  ", json.dumps(x, ensure_ascii=False))

        # 2. 滚动帧时长（window 滚动，A/B：开 bd vs 全关 bd）
        async def measure(label):
            frames = await pg.evaluate("""() => new Promise(resolve => {
                const sc = document.scrollingElement || document.documentElement;
                sc.scrollTo(0, 0);
                const frames = [];
                let last = performance.now();
                let y = 0;
                const step = () => {
                    const now = performance.now();
                    frames.push(now - last);
                    last = now;
                    y += 200;
                    if (y >= sc.scrollHeight - sc.clientHeight) { resolve(frames.slice(2)); return; }
                    sc.scrollTo(0, y);
                    requestAnimationFrame(step);
                };
                requestAnimationFrame(step);
            })""")
            if not frames:
                print(label, "无帧数据")
                return
            frames.sort()
            med = frames[len(frames)//2]
            p90 = frames[int(len(frames)*0.9)]
            print(f"{label}: 帧数 {len(frames)} 中位 {med:.1f}ms P90 {p90:.1f}ms")
            return med

        base = await measure("A 当前（玻璃恢复）")
        # B：运行时全关 bd
        await pg.evaluate("""() => {
            const st = document.createElement('style');
            st.textContent = '* { -webkit-backdrop-filter: none !important; backdrop-filter: none !important; }';
            document.head.appendChild(st);
        }""")
        await pg.wait_for_timeout(300)
        nobd = await measure("B 全关 bd（对照）")
        if base and nobd:
            print(f"bd 占比：{(base - nobd) / base * 100:.0f}%")

        # 3. 截图
        await pg.evaluate("() => document.querySelector('style[data-probe-off]')?.remove()")
        await pg.screenshot(path="G:/Yy-blog/.wb-work/screenshots/glass-restore-top.png")
        await pg.evaluate("() => window.scrollTo(0, 500)")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path="G:/Yy-blog/.wb-work/screenshots/glass-restore-mid.png")
        await browser.close()

asyncio.run(main())