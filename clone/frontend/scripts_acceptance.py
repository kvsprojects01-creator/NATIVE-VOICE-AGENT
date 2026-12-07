"""Headless acceptance run through the real UI (backend + vite dev server must be up; simulator providers only).

Flows: sign up -> hire an employee -> web test call -> campaign from a CSV upload (launch, wait for completion,
export contacts CSV) -> leads show up -> add credits (simulated checkout). Saves accept-*.png screenshots and
prints a JSON report; exits 1 if any step fails or the UI logs console/API errors.

Run: python scripts_acceptance.py http://127.0.0.1:5173 ../screenshots
"""
import csv
import io
import json
import re
import sys
import tempfile
import time
import uuid
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5173"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "../screenshots")
OUT.mkdir(parents=True, exist_ok=True)
report = {"steps": [], "errors": [], "api_failures": [], "shots": []}


def shot(pg, name, full=True):
    f = OUT / f"accept-{name}.png"
    pg.screenshot(path=str(f), full_page=full)
    report["shots"].append(str(f))


def api(pg, method, path, body=None):
    """Call the API from the page as the signed-in user (same origin, through the vite proxy). The access token is
    only in the app's memory (T13), so mint one from the HttpOnly refresh cookie, under the app's own refresh lock."""
    return pg.evaluate("""async ([m, p, b]) => {
        const tok = await navigator.locks.request('vd-token-refresh', async () => {
            const r = await fetch('/v1/auth/refresh', { method: 'POST', credentials: 'include', headers: { 'X-VD-Client': 'web' } })
            return r.ok ? (await r.json()).access_token : ''
        })
        const r = await fetch('/v1' + p, { method: m, headers: { 'Content-Type': 'application/json',
            Authorization: 'Bearer ' + tok }, body: b ? JSON.stringify(b) : undefined })
        return { status: r.status, body: r.status === 204 ? null : await r.json() }
    }""", [method, path, body])


def stored_tokens(pg):
    """Anything token-like left in web storage (must be none after T13)."""
    return pg.evaluate("""() => Object.keys(localStorage).concat(Object.keys(sessionStorage))
        .filter((k) => /token/i.test(k) && k !== 'vd_refresh_lock')""")


def step(name):
    def wrap(fn):
        t0 = time.monotonic()
        try:
            detail = fn()
            report["steps"].append({"step": name, "ok": True, "s": round(time.monotonic() - t0, 1), "detail": detail})
        except Exception as e:  # keep going so one failure doesn't hide the rest
            report["steps"].append({"step": name, "ok": False, "error": f"{type(e).__name__}: {str(e)[:400]}"})
        return fn
    return wrap


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    pg.on("console", lambda m: m.type == "error" and report["errors"].append(m.text[:300]))
    pg.on("response", lambda r: "/v1/" in r.url and r.status >= 400 and report["api_failures"].append(
        f"{r.status} {r.request.method} {r.url.split('/v1', 1)[1][:120]}"))
    email = f"accept-{uuid.uuid4().hex[:8]}@example.com"
    state = {}

    @step("signup via UI")
    def _():
        pg.goto(BASE + "/signup")
        pg.get_by_label("Your name").fill("Acceptance Owner")
        pg.get_by_label("Business name").fill("Acceptance Realty")
        pg.get_by_label("Email").fill(email)
        pg.get_by_label("Password").fill("accept-pass-123")
        pg.get_by_role("button", name="Create account").click()
        pg.wait_for_url(lambda u: "/signup" not in u, timeout=15000)
        pg.wait_for_load_state("networkidle")
        me = api(pg, "GET", "/me")
        assert me["status"] == 200 and me["body"]["user"]["email"] == email, me
        state["start_balance"] = me["body"]["workspace"]["credits_balance"]
        shot(pg, "01-signup-home")
        return {"email": email, "welcome_credits": state["start_balance"]}

    @step("logout + login via UI, session restored on reload")
    def _():
        cookie = next(c for c in ctx.cookies() if c["name"] == "vd_refresh")
        assert cookie["httpOnly"] and cookie["sameSite"] == "Strict" and cookie["path"] == "/v1/auth", cookie
        assert stored_tokens(pg) == [], stored_tokens(pg)
        pg.reload()  # access token is in memory only: a reload must restore it from the cookie
        pg.wait_for_load_state("networkidle")
        assert "/login" not in pg.url, pg.url
        pg.get_by_role("button", name="Sign out").first.click()
        pg.wait_for_url(lambda u: "/login" in u, timeout=15000)
        assert not any(c["name"] == "vd_refresh" for c in ctx.cookies()), "logout must clear the cookie"
        pg.reload()
        pg.wait_for_load_state("networkidle")
        assert "/login" in pg.url, "a signed-out reload must stay signed out"
        pg.get_by_label("Email").fill(email)
        pg.get_by_label("Password").fill("accept-pass-123")
        pg.get_by_role("button", name="Sign in").click()
        pg.wait_for_url(lambda u: "/login" not in u, timeout=15000)
        assert stored_tokens(pg) == [], stored_tokens(pg)
        pg.goto(BASE + "/campaigns")  # full page load on a deep link: restored, not bounced to /login
        pg.wait_for_load_state("networkidle")
        assert "/campaigns" in pg.url, pg.url
        return "signed out (cookie cleared), signed in again, reload + deep link restored from the cookie"

    @step("hire an employee via UI")
    def _():
        pg.goto(BASE + "/employees/new?channel=bulk")
        pg.get_by_label("Employee name").fill("Meera")
        pg.get_by_label("Role").fill("Site visit coordinator")
        pg.get_by_label("What should they do on each call?").fill(
            "Call people who enquired about our 2BHK flats, ask their budget and preferred locality, and book a site visit.")
        pg.get_by_role("button", name="Next: pick a voice").click()
        pg.locator("input[name=voice]").first.locator("xpath=..").click()
        pg.get_by_role("button", name="Draft the script").click()
        pg.get_by_role("button", name=re.compile(r"^Hire ")).click()
        pg.wait_for_url(re.compile(r"/employees/[^/]+/test$"), timeout=15000)
        state["emp_id"] = pg.url.split("/employees/")[1].split("/")[0]
        pg.wait_for_load_state("networkidle")
        expect(pg.locator("main").get_by_text("Draft", exact=True)).to_have_count(1)  # one status badge, not two
        shot(pg, "02-employee-hired")
        return {"employee_id": state["emp_id"]}

    @step("web test call (simulated)")
    def _():
        pg.get_by_role("button", name="Start web test call").click()
        expect(pg.get_by_text("Test call result")).to_be_visible(timeout=30000)
        expect(pg.locator("main").get_by_text("Completed", exact=True)).to_be_visible(timeout=30000)  # the card follows the call live
        pg.wait_for_timeout(300)
        shot(pg, "03-test-call-result")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:  # the call is queued, then the simulator plays it out
            calls = api(pg, "GET", f"/calls?employee_id={state['emp_id']}")["body"]
            if calls and calls[0]["status"] in ("completed", "failed"):
                break
            time.sleep(0.5)
        assert calls and calls[0].get("is_web_call") and calls[0]["status"] == "completed", calls[:1]
        return {"call_status": calls[0]["status"], "outcome": calls[0].get("outcome"), "duration_s": calls[0].get("duration_s")}

    @step("campaign from CSV upload, launch, complete")
    def _():
        rows = [["name", "phone", "city"]] + [[f"Lead {i}", f"98450{i:05d}", "Pune"] for i in range(1, 6)]
        rows.append(["Bad Number", "12345", "Pune"])
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        f = Path(tempfile.mkdtemp()) / "leads.csv"
        f.write_text(buf.getvalue())
        pg.goto(BASE + "/campaigns/new")
        pg.get_by_label("Campaign name").fill("Acceptance flats")
        pg.get_by_label("Employee", exact=True).select_option(state["emp_id"])
        pg.set_input_files("input[aria-label='Upload CSV']", str(f))
        pg.get_by_label("From").fill("00:00")
        pg.get_by_label("Until").fill("23:59")
        pg.get_by_label("Calls at once").fill("5")
        for d in pg.locator("fieldset:has(legend:text('Calling days')) button[aria-pressed=false]").all():
            d.click()  # every day, so the run doesn't depend on today's weekday
        shot(pg, "04-campaign-new")
        pg.get_by_role("button", name="Launch campaign").click()
        pg.wait_for_url(re.compile(r"/campaigns/[0-9a-f]{32}$"), timeout=20000)
        state["camp_id"] = pg.url.rsplit("/", 1)[1]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            c = api(pg, "GET", f"/campaigns/{state['camp_id']}")["body"]
            if c["status"] == "completed":
                break
            time.sleep(1)
        assert c["status"] == "completed", c["status"]
        assert c["contacts_total"] == 5, c["contacts_total"]  # the invalid row was dropped client-side
        pg.reload()
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(700)
        shot(pg, "05-campaign-completed")
        return {"contacts": c["contacts_total"], "calls": c["calls_count"], "connected": c["connected"],
                "spend_inr": c["spend_inr"], "progress_pct": c["progress_pct"]}

    @step("export campaign contacts CSV via UI")
    def _():
        with pg.expect_download() as dl:
            pg.get_by_role("button", name="Export CSV").click()
        text = Path(dl.value.path()).read_text()
        got = list(csv.reader(io.StringIO(text)))
        assert len(got) == 6, got[:2]  # header + 5 contacts
        return {"filename": dl.value.suggested_filename, "header": got[0]}

    @step("leads from the campaign appear on Leads")
    def _():
        leads = api(pg, "GET", f"/leads?campaign_id={state['camp_id']}")["body"]
        items = leads if isinstance(leads, list) else leads.get("rows") or leads.get("items") or []
        pg.goto(BASE + "/leads")
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(700)
        shot(pg, "06-leads")
        assert items, "no leads from the campaign"
        return {"leads": len(items), "statuses": sorted({x.get("status") for x in items})}

    @step("add credits (simulated checkout)")
    def _():
        before = api(pg, "GET", "/billing")["body"]["credits_balance"]
        pg.goto(BASE + "/billing/add")
        pg.get_by_role("button", name="₹500", exact=True).click()
        pg.get_by_role("button", name="Continue").click()
        expect(pg.get_by_text("Demo checkout")).to_be_visible(timeout=10000)
        shot(pg, "07-checkout", full=False)
        pg.get_by_role("button", name=re.compile(r"^Pay ")).click()
        expect(pg.get_by_text("Demo checkout")).to_be_hidden(timeout=10000)
        after = api(pg, "GET", "/billing")["body"]["credits_balance"]
        assert round(after - before, 2) == 500, (before, after)
        recon = api(pg, "GET", "/billing/reconciliation")["body"]
        assert recon["ok"] is True, recon
        pg.goto(BASE + "/billing")
        pg.wait_for_load_state("networkidle")
        pg.wait_for_timeout(700)
        shot(pg, "08-billing-after-topup")
        return {"before": before, "after": after, "ledger_ok": recon["ok"]}

    b.close()

ok = all(s["ok"] for s in report["steps"]) and not report["errors"] and not report["api_failures"]
report["ok"] = ok
print(json.dumps(report, indent=1))
sys.exit(0 if ok else 1)
