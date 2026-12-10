"""CDP 查大卡片上 backdrop-filter 的命中规则"""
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

        cdp = await pg.context.new_cdp_session(pg)
        await cdp.send("DOM.enable")
        await cdp.send("CSS.enable")
        doc = await cdp.send("DOM.getDocument")

        # 找到第一个大卡片的节点
        node = await cdp.send("DOM.querySelector", {
            "nodeId": doc["root"]["nodeId"],
            "selector": ".space-main .glass-surface--fallback"})
        nid = node["nodeId"]
        styles = await cdp.send("CSS.getMatchedStylesForNode", {"nodeId": nid})
        out = []
        for m in styles.get("matchedCSSRules", []):
            rule = m["rule"]
            sel = rule.get("selectorList", {}).get("text", "?")
            bd = None
            for prop in rule.get("style", {}).get("cssProperties", []):
                if "backdrop" in prop["name"].lower() or prop["name"] == "filter":
                    bd = f'{prop["name"]}: {prop["value"]}{" !important" if prop.get("important") else ""}'
            if bd:
                out.append({"sel": sel, "bd": bd, "origin": rule.get("origin")})
        print(json.dumps(out, indent=1, ensure_ascii=False))
        await b.close()

asyncio.run(main())