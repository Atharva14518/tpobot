"""Inspect the signed-in placement view without saving cookies or request data."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--channel", default="chrome")
parser.add_argument("--manual", action="store_true")
args = parser.parse_args()
profile = Path("runtime/vierp-inspection")
origin = "https://tpo.vierp.in"

with sync_playwright() as playwright:
    context = playwright.chromium.launch_persistent_context(
        profile, channel=args.channel, headless=False, chromium_sandbox=True
    )
    try:
        page = context.pages[0] if context.pages else context.new_page()
        responses = []
        page.on("response", lambda response: responses.append(response)
                if urlsplit(response.url).hostname == "tpoapi.vierp.in"
                and urlsplit(response.url).path == "/TPOCompanyScheduling/apply_company" else None)
        page.goto(origin if args.manual else origin + "/apply_company",
                  wait_until="domcontentloaded", timeout=45000)
        if args.manual:
            print("Complete sign-in in this window. Leave it open on the placement page.")
            for _ in range(900):
                if any(urlsplit(tab.url).hostname == "tpo.vierp.in"
                       and urlsplit(tab.url).path == "/apply_company" for tab in context.pages):
                    page = next(tab for tab in context.pages
                                if urlsplit(tab.url).hostname == "tpo.vierp.in"
                                and urlsplit(tab.url).path == "/apply_company")
                    break
                page.wait_for_timeout(1000)
        page.wait_for_timeout(3500)
        address = urlsplit(page.url)
        print("Page:", address.hostname, address.path, "Title:", page.title())
        if address.hostname != "tpo.vierp.in" or address.path != "/apply_company":
            raise SystemExit("The profile did not reach the placement view.")
        print("Visible content:", page.locator("main, [role=main]").first.inner_text()[:2400]
              if page.locator("main, [role=main]").count() else page.locator("body").inner_text()[-3500:])
        print("DOM summary:", json.dumps(page.locator("table, th, [role=grid], [role=columnheader], h1, h2, h3, button").evaluate_all(
            """elements => elements.filter(e => e.getClientRects().length).slice(0, 65).map(e => ({
                tag: e.tagName, role: e.getAttribute('role'), id: e.id || null,
                label: e.getAttribute('aria-label'), text: e.innerText.slice(0, 140)
            }))"""
        ), ensure_ascii=False))
        for response in responses[:40]:
            url = urlsplit(response.url)
            if not url.hostname or not url.hostname.endswith("vierp.in"):
                continue
            try:
                body = response.json()
                shape = list(body)[:20] if isinstance(body, dict) else (
                    list(body[0])[:20] if isinstance(body, list) and body and isinstance(body[0], dict) else type(body).__name__
                )
            except Exception:
                shape = None
            print("Response:", response.request.method, url.hostname, url.path, response.status, shape)
    finally:
        context.close()
