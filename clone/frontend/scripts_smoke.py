"""Headless smoke test: log in as the demo user, visit key pages, save screenshots, collect console/API errors."""
import json, sys
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5173"
OUT = sys.argv[2] if len(sys.argv) > 2 else "../screenshots"
PAGES = [("home", "/"), ("employees", "/employees"), ("hire", "/employees/new?channel=bulk"), ("campaigns", "/campaigns"),
         ("conversations", "/conversations"), ("leads", "/leads"), ("performance", "/performance"), ("billing", "/billing"),
         ("numbers", "/numbers"), ("developers", "/developers"), ("instant", "/instant"), ("inbound", "/inbound")]
report = {"errors": [], "api_failures": [], "shots": []}

with sync_playwright() as p:
    b = p.chromium.launch()
    for vw, size in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})):
        pg = b.new_page(viewport=size)
        pg.on("console", lambda m: m.type == "error" and report["errors"].append(m.text[:300]))
        pg.on("response", lambda r: "/v1/" in r.url and r.status >= 400 and report["api_failures"].append(f"{r.status} {r.request.method} {r.url.split('/v1')[1][:120]}"))
        pg.goto(BASE + "/login")
        pg.fill("input[type=email]", "demo@example.com")
        pg.fill("input[type=password]", "demo1234")
        pg.click("button[type=submit]")
        pg.wait_for_url(lambda u: "/login" not in u, timeout=15000)
        pages = PAGES if vw == "desktop" else PAGES[:1] + [("campaigns", "/campaigns"), ("leads", "/leads")]
        for name, path in pages:
            pg.goto(BASE + path)
            pg.wait_for_load_state("networkidle")
            pg.wait_for_timeout(700)
            f = f"{OUT}/{vw}-{name}.png"
            pg.screenshot(path=f, full_page=vw == "desktop")
            report["shots"].append(f)
        # drill into first campaign / employee / conversation when present
        if vw == "desktop":
            for listing, sel, name in (("/campaigns", "a[href^='/campaigns/']", "campaign-detail"), ("/employees", "a[href^='/employees/']:not([href$='/new'])", "employee-detail")):
                pg.goto(BASE + listing); pg.wait_for_load_state("networkidle")
                links = [h for h in pg.eval_on_selector_all(sel, "els => els.map(e => e.getAttribute('href'))") if h and not h.startswith('/campaigns/new') and h != '/employees/new']
                if links:
                    pg.goto(BASE + links[0]); pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(700)
                    f = f"{OUT}/desktop-{name}.png"; pg.screenshot(path=f, full_page=True); report["shots"].append(f)
            pg.goto(BASE + "/conversations"); pg.wait_for_load_state("networkidle")
            rows = pg.locator("tbody tr")
            if rows.count():
                rows.first.click(); pg.wait_for_timeout(1200)
                f = f"{OUT}/desktop-call-drawer.png"; pg.screenshot(path=f); report["shots"].append(f)
            pg.goto(BASE + "/billing/add"); pg.wait_for_timeout(800)
            f = f"{OUT}/desktop-add-credits.png"; pg.screenshot(path=f); report["shots"].append(f)
        pg.close()
    b.close()
print(json.dumps(report, indent=1))
