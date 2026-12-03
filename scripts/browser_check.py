"""Playwright smoke test: login as leader & member, screenshot 390px and 1280px, collect console errors."""
import asyncio, sys, os
from playwright.async_api import async_playwright

BASE = os.environ.get("BASE", "http://localhost:8765")
OUT = os.environ.get("OUT", "/tmp/dt-shots"); os.makedirs(OUT, exist_ok=True)
EXE = "/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers/chromium") else None


async def run():
    errors = []
    async with async_playwright() as p:
        kw = {}
        if EXE:
            import glob
            c = sorted(glob.glob("/opt/pw-browsers/chromium*/chrome-linux*/chrome"))
            if c: kw["executable_path"] = c[-1]
        b = await p.chromium.launch(**kw)
        for who, mid, pin, w in (("leader", "agoy", "2468", 390), ("leader", "agoy", "2468", 1280), ("member", "hamdi", "1357", 390), ("member", "hamdi", "1357", 1280)):
            ctx = await b.new_context(viewport={"width": w, "height": 900}, device_scale_factor=1)
            pg = await ctx.new_page()
            pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(str(e)))
            await pg.goto(BASE, wait_until="networkidle")
            await pg.select_option("#loginMember", mid)
            await pg.fill("#loginPin", pin)
            await pg.click("#formLogin button[type=submit]")
            await pg.wait_for_selector("#viewApp:not(.hidden)", timeout=10000)
            await pg.wait_for_timeout(1200)
            sw = await pg.evaluate("document.documentElement.scrollWidth"); cw = await pg.evaluate("document.documentElement.clientWidth")
            if sw > cw + 1: errors.append(f"horizontal scroll {who}@{w}: {sw}>{cw}")
            await pg.screenshot(path=f"{OUT}/{who}-{w}.png", full_page=True)
            if who == "leader" and w == 1280:
                # date bar H-1 and drawer
                await pg.click("#dateBar button[data-date]:nth-child(2)")
                await pg.wait_for_timeout(800)
                await pg.screenshot(path=f"{OUT}/leader-h1-{w}.png", full_page=False, clip={"x": 0, "y": 0, "width": 1280, "height": 900})
                await pg.locator("#teamList [data-window]").first.click()
                await pg.wait_for_selector("#drawerClose", timeout=8000); await pg.wait_for_timeout(500)
                await pg.screenshot(path=f"{OUT}/leader-drawer-{w}.png")
                await pg.click("#drawerClose")
                import re
                await pg.locator("#heatmap td.c", has_text=re.compile(r"\d")).first.click()
                await pg.wait_for_selector("#drawerClose", timeout=8000); await pg.wait_for_timeout(500)
                await pg.screenshot(path=f"{OUT}/leader-workload-{w}.png")
                await pg.click("#drawerClose")
            if who == "member" and w == 390:
                await pg.click("#sec-form", force=True)
                await pg.fill("#fActivity", "Edit video daily posting\nCollect file website")
                await pg.click("#fCaps button[data-v=padat]")
                await pg.fill("#fHours", "9")
                await pg.click("#fSubmit")
                await pg.wait_for_timeout(1200)
                await pg.screenshot(path=f"{OUT}/member-submitted-{w}.png", full_page=True)
            await ctx.close()
        await b.close()
    print("console/page errors:", errors or "none")
    return errors

if __name__ == "__main__":
    e = asyncio.run(run()); sys.exit(1 if e else 0)
