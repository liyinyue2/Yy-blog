"""最终验收：仪表盘全程滚动，记录每帧时长分布（修复前基线：中位 ~18ms、峰值 60ms+）"""
import asyncio, statistics
from playwright.async_api import async_playwright

MEASURE = """
() => new Promise(resolve => {
    window.scrollTo(0, 0);
    const frames = [];
    let last = performance.now();
    let n = 0;
    const total = document.documentElement.scrollHeight - window.innerHeight;
    function tick(t) {
        frames.push(t - last);
        last = t;
        window.scrollBy(0, 40);
        if (++n >= 40) {
            resolve(frames.slice(3)); // 去掉启动头几帧
            return;
        }
        requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
})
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
        # 预热一次
        await pg.evaluate(MEASURE)
        # 正式测三次取中位
        runs = []
        for _ in range(3):
            fr = await pg.evaluate(MEASURE)
            runs.append(fr)
        allf = [f for r in runs for f in r]
        allf_sorted = sorted(allf)
        n = len(allf_sorted)
        print(f"帧数/轮: {[len(r) for r in runs]}")
        print(f"中位: {statistics.median(allf_sorted):.1f}ms")
        print(f"p90: {allf_sorted[int(n*0.9)]:.1f}ms  p99: {allf_sorted[int(n*0.99)]:.1f}ms  最大: {allf_sorted[-1]:.1f}ms")
        print(f">33ms 帧占比: {sum(1 for f in allf if f > 33)/n*100:.1f}%")
        await b.close()

asyncio.run(main())