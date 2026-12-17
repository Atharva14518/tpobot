"""Open a dedicated Playwright profile for a manual Vierp sign-in."""
import argparse
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--headless", action="store_true")
parser.add_argument("--channel", default=None, help="Use chrome for a locally installed Google Chrome")
args = parser.parse_args()
profile = Path("runtime/vierp-inspection")
profile.mkdir(mode=0o700, exist_ok=True, parents=True)
os.chmod(profile, 0o700)
with sync_playwright() as playwright:
    options = {"channel": args.channel} if args.channel else {}
    context = playwright.chromium.launch_persistent_context(
        profile, headless=args.headless, chromium_sandbox=True, **options
    )
    try:
        page = context.pages[0] if context.pages else context.new_page()
        response = page.goto("https://tpo.vierp.in/", wait_until="domcontentloaded", timeout=45000)
        page.locator("body").wait_for()
        for phrase in ("Sign in with Google", "Login with Google", "Continue with Google"):
            if page.get_by_text(phrase, exact=False).count():
                break
        else:
            page.wait_for_timeout(3500)
        address = urlsplit(page.url)
        print(f"HTTP {response.status if response else 'unknown'} | {address.hostname}{address.path}")
        print("Title:", page.title())
        if address.hostname == "tpo.vierp.in":
            print("Visible public text:", page.locator("body").inner_text()[:1600])
        if not args.headless:
            print("Use the dedicated browser window to sign in manually. Close the window when finished.")
            while context.pages:
                try:
                    context.pages[0].wait_for_timeout(1000)
                except Exception:
                    if context.pages:
                        raise
    finally:
        context.close()
