"""列出 12 个固定件 bd 实例的宿主与动画状态"""
import asyncio, json
from playwright.async_api import async_playwright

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
        await pg.wait_for_timeout(1500)
        info = await pg.evaluate("""() => {
            const out = [];
            document.querySelectorAll('.space-sidebar .glass-surface, .space-dock .glass-surface, .orb-btn, .orb-label, .analog-clock').forEach(el => {
                const bd = getComputedStyle(el).backdropFilter;
                if (!bd || bd === 'none') return;
                // 检查自身或祖先是否有运行中动画
                let animEl = el;
                let anims = [];
                while (animEl && animEl !== document.body) {
                    const a = animEl.getAnimations ? animEl.getAnimations() : [];
                    a.forEach(an => anims.push(an.animationName || an.constructor.name));
                    animEl = animEl.parentElement;
                }
                // 检查雪背景是否 fixed
                const snow = document.querySelector('.pixel-snow canvas, canvas');
                out.push({cls: (el.className.toString() || el.tagName).slice(0, 50),
                          w: el.offsetWidth, h: el.offsetHeight,
                          bd: bd.slice(0, 30), anims: [...new Set(anims)].slice(0, 5)});
            });
            // 雪背景定位
            const canvases = [...document.querySelectorAll('canvas')].map(c => ({
                cls: (c.className.toString() || c.parentElement?.className?.toString() || '').slice(0, 40),
                pos: getComputedStyle(c).position,
                w: c.offsetWidth, h: c.offsetHeight}));
            return {fixed: out, canvases};
        }""")
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())