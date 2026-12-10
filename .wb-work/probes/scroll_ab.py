"""A/B 对照：注入样式关掉全部 backdrop-filter，对比滚动帧时长"""
import asyncio, statistics
from playwright.async_api import async_playwright

MEASURE = """
() => new Promise(resolve => {
    window.scrollTo(0, 0);
    const frames = [];
    let last = performance.now();
    let n = 0;
    function tick(t) {
        frames.push(t - last);
        last = t;
        window.scrollBy(0, 40);
        if (++n >= 40) { resolve(frames.slice(3)); return; }
        requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
})
"""

KILL_BD = """
() => {
    const st = document.createElement('style');
    st.id = '__kill_bd__';
    st.textContent = '* { backdrop-filter: none !important; -webkit-backdrop-filter: none !important; }';
    document.head.appendChild(st);
}
"""

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--enable-unsafe-swiftshader"])
        pg = await (await b.new_context(viewport={"width": 1440, "height": 900})).new_page()
        await pg.goto("http://localhost:8081/space", wait_until="networkidle")
        await pg.wait_for_timeout(800)
        await pg.fill('.space-gate input[type="text"]', "admin")
        await pg.fill('.space-gate input[type="password"]', "admin")
        await pg.click('.space-gate button[type="submit"]')
        await pg.wait_for_selector('.space-shell', timeout=8000)
        await pg.wait_for_timeout(2000)
        # 预热
        await pg.evaluate(MEASURE)
        await pg.wait_for_timeout(300)

        def stats(frames, label):
            fs = sorted(frames)
            n = len(fs)
            print(f"{label}: 中位 {statistics.median(fs):.1f}ms  p90 {fs[int(n*0.9)]:.1f}ms  最大 {fs[-1]:.1f}ms")

        a = []
        for _ in range(3):
            a += await pg.evaluate(MEASURE)
            await pg.wait_for_timeout(300)
        stats(a, "A 现状（保留 backdrop-filter）")

        await pg.evaluate(KILL_BD)
        await pg.wait_for_timeout(300)
        c = []
        for _ in range(3):
            c += await pg.evaluate(MEASURE)
            await pg.wait_for_timeout(300)
        stats(c, "B 关掉全部 backdrop-filter")

        await pg.evaluate("document.getElementById('__kill_bd__')?.remove()")
        await b.close()

asyncio.run(main())