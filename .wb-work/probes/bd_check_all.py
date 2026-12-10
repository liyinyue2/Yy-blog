"""全面复查：滚动区内所有带 bd 的 glass-surface（含 svg/fallback/webgl）"""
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
        await pg.wait_for_timeout(2000)
        info = await pg.evaluate("""() => {
            const out = {svgInScroll: [], bdInScroll: 0, bdFixed: 0, bdScrollList: []};
            document.querySelectorAll('.space-main .glass-surface').forEach(el => {
                const mode = [...el.classList].find(c => c.startsWith('glass-surface--'));
                const bd = getComputedStyle(el).backdropFilter;
                if (mode === 'glass-surface--svg') out.svgInScroll.push({w: el.offsetWidth, h: el.offsetHeight});
                if (bd && bd !== 'none') {
                    out.bdInScroll++;
                    out.bdScrollList.push({cls: el.className.toString().split(' ').slice(1, 3).join(' '),
                                           w: el.offsetWidth, h: el.offsetHeight, bd: bd.slice(0, 30)});
                }
            });
            // 固定件（侧栏/Dock）的 bd 数
            document.querySelectorAll('.space-sidebar .glass-surface, .space-dock .glass-surface').forEach(el => {
                const bd = getComputedStyle(el).backdropFilter;
                if (bd && bd !== 'none') out.bdFixed++;
            });
            return out;
        }""")
        print(json.dumps(info, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())