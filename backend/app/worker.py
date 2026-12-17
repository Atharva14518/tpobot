"""Single persistent-browser worker with a durable scan schedule and outbox."""
import argparse
import fcntl
import logging
import os
from pathlib import Path
import signal
import time

import httpx
from playwright.sync_api import Error as BrowserError, sync_playwright
from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError

from .adapters.vierp import AuthenticationRequired, DEFAULT_CONFIG, PortalFormatError, VierpTpoAdapter
from .config import env, now
from .db import Session, seed
from .models import AuthenticationEvent, BrowserSession, MonitoringJob, MonitoringLog, Notification, PortalSnapshot
from .monitor import digest, queue_reminders, store_scan
from .notifications import deliver_one, enqueue

LOG = logging.getLogger("sentinel")
STOPPING = False


def stop(_signal, _frame):
    global STOPPING
    STOPPING = True


def should_scan(job, browser, stamp):
    return (
        (job.enabled and stamp >= job.next_at and browser.state != "expired")
        or job.handled_id != job.request_id
    )


def scan(db, page, adapter, *, diagnostic=False, initial_response=None):
    browser, job = db.get(BrowserSession, 1), db.get(MonitoringJob, 1)
    stamp = now()
    requested = job.request_id
    try:
        records = adapter.scan(page, initial_response)
    except AuthenticationRequired:
        if browser.state != "expired":
            browser.expired_at = stamp
            db.add(AuthenticationEvent(kind="expired"))
            db.add(MonitoringLog(kind="authentication", message="Manual Vierp sign-in is required."))
            enqueue(db, "auth", {}, f"auth-expired:{stamp}")
        browser.state, job.status = "expired", "auth_required"
    except (PortalFormatError, BrowserError) as error:
        job.failures += 1
        job.status = "error"
        reason = str(error) if isinstance(error, PortalFormatError) else "The Chromium navigation failed."
        db.add(MonitoringLog(kind="error", message=reason))
        LOG.warning(reason)
        if job.failures == 1:
            enqueue(db, "failure", {"reason": reason}, f"scan-failure:{stamp}")
        if diagnostic:
            adapter.diagnostics(page, Path(env("DIAGNOSTIC_DIR", "runtime/diagnostics")),
                                env("DIAGNOSTIC_SCREENSHOT") == "1")
    else:
        try:
            detail_misses = adapter.details(page, records, int(env("PORTAL_DETAIL_LIMIT", "20")))
            if detail_misses:
                db.add(MonitoringLog(kind="error", message=f"Detail view unavailable for {len(detail_misses)} listing(s)."))
        except BrowserError:
            db.add(MonitoringLog(kind="error", message="Chromium could not return from a placement detail view."))
        job.discovered = store_scan(db, adapter.listing_url, records, env("PORTAL_TIMEZONE", "Asia/Kolkata"),
                                    env("PORTAL_DEADLINE_DATE_FORMAT", "%Y-%m-%d"), stamp)
        job.scanned, job.last_success = len(records), stamp
        job.failures, job.status = 0, "ok"
        if browser.state != "authenticated":
            db.add(AuthenticationEvent(kind="authenticated"))
            db.add(MonitoringLog(kind="authentication", message="Verified the authenticated placement listing."))
            browser.authenticated_at = stamp
        browser.state = "authenticated"
        queue_reminders(db, stamp)
        compare_snapshot(db, page, adapter)
        if diagnostic:
            adapter.diagnostics(page, Path(env("DIAGNOSTIC_DIR", "runtime/diagnostics")),
                                env("DIAGNOSTIC_SCREENSHOT") == "1")
        LOG.info("Verified %s placement listings (%s new).", len(records), job.discovered)
    job.last_at = stamp
    job.handled_id = requested
    job.next_at = now() + (min(3600, job.interval * 2 ** min(job.failures, 6)) if job.failures else job.interval)
    browser.heartbeat = now()


def compare_snapshot(db, page, adapter):
    """Track a fingerprint of rendered placement markup without storing its contents."""
    if page.url.split("?", 1)[0] != adapter.listing_url:
        return
    main = page.get_by_role("main").first
    try:
        if not main.is_visible():
            return
        markup = main.inner_html(timeout=2000)
    except BrowserError:
        return
    snapshot = db.get(PortalSnapshot, 1)
    fingerprint = digest(markup)
    if snapshot.digest and snapshot.digest != fingerprint:
        db.add(MonitoringLog(kind="snapshot", message="Rendered placement markup changed."))
    snapshot.digest = fingerprint


def manual_login(page, adapter, until, lease=False):
    context = page.context
    responses = []
    def observe(response):
        if adapter.is_listing_response(response):
            responses.append(response)
    context.on("response", observe)
    try:
        page.goto(adapter.config["login_url"], wait_until="domcontentloaded", timeout=35000)
        LOG.info("Complete sign-in and any verification in Chromium, then open the placement list.")
        heartbeat_at = 0
        while not STOPPING and time.time() < until:
            if now() >= heartbeat_at:
                with Session.begin() as db:
                    browser = db.get(BrowserSession, 1)
                    browser.heartbeat, browser.connected = now(), True
                    if lease and browser.login_until <= now():
                        return None, None
                heartbeat_at = now() + 10
            if responses:
                return responses[-1].frame.page, responses[-1]
            if not context.pages:
                break
            context.pages[0].wait_for_timeout(1000)
        return None, None
    finally:
        context.remove_listener("response", observe)


def run(browser_type, profile, adapter, args):
    channel = env("BROWSER_CHANNEL")
    options = {"channel": channel} if channel else {}
    context = browser_type.launch_persistent_context(
        profile, headless=env("BROWSER_HEADLESS", "0") == "1" and not args.login,
        chromium_sandbox=env("CHROMIUM_SANDBOX", "1") == "1",
        viewport=None, **options,
    )
    try:
        page = context.pages[0] if context.pages else context.new_page()
        response = None
        if args.login:
            page, response = manual_login(page, adapter, now() + 900)
            if page is None:
                return 2
        with httpx.Client(timeout=15) as client:
            return loop(context, page, adapter, args, client, response)
    finally:
        context.close()


def loop(context, page, adapter, args, client, response=None):
    manual_request = 0
    first_run = True
    while not STOPPING:
        try:
            with Session.begin() as db:
                job, browser = db.get(MonitoringJob, 1), db.get(BrowserSession, 1)
                browser.connected, browser.heartbeat = True, now()
                requested_login = browser.request_id if browser.login_until > now() else 0
                login_until = browser.login_until
                due = should_scan(job, browser, now())
            if page.is_closed():
                page = context.new_page()
            if requested_login and requested_login != manual_request:
                manual_request = requested_login
                verified_page, response = manual_login(page, adapter, login_until, lease=True)
                if verified_page is not None:
                    page, due = verified_page, True
            if args.once or (args.login and first_run) or due:
                with Session.begin() as db:
                    scan(db, page, adapter, diagnostic=args.diagnostic, initial_response=response)
                    response = None
                    status = db.get(MonitoringJob, 1).status
                    if requested_login:
                        db.get(BrowserSession, 1).login_until = 0
            with Session.begin() as db:
                db.execute(update(Notification).where(Notification.state == "sending", Notification.next_at < now())
                           .values(state="uncertain", error="Worker stopped during delivery; acceptance is unknown"))
            for _ in range(10):
                if not deliver_one(Session, client):
                    break
            if args.once or (args.login and first_run and not args.enable):
                return 0 if status == "ok" else 2
            first_run = False
            page.wait_for_timeout(3000)
        except SQLAlchemyError:
            LOG.warning("Database unavailable. Retrying in 15 seconds.")
            if args.once or args.login:
                return 2
            time.sleep(15)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--login", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument("--enable", action="store_true", help="Enable persistent automatic checks")
    args = parser.parse_args()
    if not 60 <= args.interval <= 86400:
        parser.error("--interval must be between 60 and 86400 seconds")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    os.umask(0o077)
    profile = Path(env("BROWSER_PROFILE_DIR", "runtime/chromium")).resolve()
    profile.mkdir(mode=0o700, exist_ok=True, parents=True)
    adapter = VierpTpoAdapter(env("VIERP_CONFIG", str(DEFAULT_CONFIG)))
    seed()
    lock_path = profile / ".sentinel.lock"
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            LOG.error("A worker already owns this Chromium profile.")
            return 2
        with Session.begin() as db:
            job, browser = db.get(MonitoringJob, 1), db.get(BrowserSession, 1)
            if args.enable:
                job.enabled, job.next_at, job.interval = True, 0, args.interval
            if job.status == "checking":
                job.status = "idle"
            browser.connected = False
        with sync_playwright() as playwright:
            while not STOPPING:
                try:
                    return run(playwright.chromium, profile, adapter, args)
                except BrowserError:
                    LOG.warning("Chromium stopped or failed to start.")
                    if args.once or args.login:
                        return 2
                    time.sleep(15)
                finally:
                    try:
                        with Session.begin() as db:
                            db.get(BrowserSession, 1).connected = False
                    except SQLAlchemyError:
                        LOG.warning("Could not record browser disconnection.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
