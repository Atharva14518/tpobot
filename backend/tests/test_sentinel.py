import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright
from sqlalchemy import func, inspect, select

from app.adapters.vierp import AuthenticationRequired, PortalFormatError, VierpTpoAdapter
from app.api import app
from app.db import Session, engine
from app.eligibility import ELIGIBLE, INELIGIBLE, POTENTIAL, evaluate
from app.models import Announcement, AnnouncementVersion, BrowserSession, MonitoringJob, Notification
from app.monitor import deadline_at, queue_reminders, store_scan
from app.notifications import deliver_one, enqueue
from app.worker import should_scan

EMPTY = {"msg": "No Scheduled Company Found As Per Your Batch/Year Of Passing 2028", "ay": "2026-27"}
ROW = dict(id=127, Company_name="Example Software", placementtype="Internship",
           regEnddate="2026-12-31", regEndtime="18:00")


def test_eligibility_requires_explaining_unknown_branch():
    profile = dict(degree="B.Tech", branch="Computer Engineering", graduation_year=2028,
                   cgpa=8.38, active_backlogs=0, previous_backlogs=1)
    criteria = dict(eligible_degree=["B.Tech"], eligible_branches=["Computer Engineering"],
                    graduation_year=2028, minimum_cgpa=8.0, active_backlog_restrictions=0,
                    previous_backlog_restrictions=1)
    assert evaluate(criteria, profile)[0] == ELIGIBLE
    assert evaluate({**criteria, "minimum_cgpa": 9}, profile)[0] == INELIGIBLE
    status, reasons = evaluate({**criteria, "eligible_branches": None}, profile)
    assert status == POTENTIAL
    assert "Verify branch." in reasons


def test_listing_parser_checks_identity_and_empty_state():
    adapter = VierpTpoAdapter()
    assert adapter.extract(EMPTY) == []
    [(source_id, drive)] = adapter.extract({"msg": 200, "company_list": [ROW, ROW]})
    assert (source_id, drive["company_name"]) == ("127", "Example Software")
    assert drive["deadline_time"] == "18:00"
    with pytest.raises(PortalFormatError):
        adapter.extract({"msg": "unexpected"})
    with pytest.raises(PortalFormatError):
        adapter.extract({"msg": "200", "company_list": [{**ROW, "id": None}]})


def test_detail_data_preserves_ambiguous_threshold():
    adapter = VierpTpoAdapter()
    data = adapter.extract_details({
        "job_description": "<p>Build software</p>", "minpackage": 10, "maxpackage": 12,
        "locations": ["Pune"], "criteria": [{"degree": "B.Tech", "program": "Computer Engineering", "percentage": 70}],
    })
    assert data["job_description"] == "Build software"
    assert data["ctc"] == "10–12"
    assert "Computer Engineering" in data["eligibility_criteria"]
    assert "minimum_cgpa" not in data


def test_changes_and_reminders_are_idempotent(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "10001")
    adapter = VierpTpoAdapter()
    data = adapter.extract({"msg": "200", "company_list": [ROW]})
    close = deadline_at(data[0][1], "Asia/Kolkata", "%Y-%m-%d")
    assert close is not None
    with Session.begin() as db:
        assert store_scan(db, adapter.listing_url, data, "Asia/Kolkata", "%Y-%m-%d") == 1
        assert store_scan(db, adapter.listing_url, data, "Asia/Kolkata", "%Y-%m-%d") == 0
        for _ in range(2):
            queue_reminders(db, close - 48 * 3600)
        queue_reminders(db, close - 12 * 3600)
        updated = adapter.extract({"msg": "200", "company_list": [{**ROW, "regEndtime": "20:00"}]})
        store_scan(db, adapter.listing_url, updated, "Asia/Kolkata", "%Y-%m-%d")
    with Session() as db:
        assert db.scalar(select(func.count(Announcement.id))) == 1
        assert [item.kind for item in db.scalars(select(Notification).order_by(Notification.id))] == [
            "new", "deadline", "deadline", "update"
        ]
        latest = db.scalar(select(AnnouncementVersion).where(AnnouncementVersion.version == 2))
        assert latest.changed == ["deadline_time"]


def test_scheduler_pause_and_manual_check():
    job, browser = MonitoringJob(enabled=True, next_at=100, request_id=1, handled_id=1), BrowserSession(state="authenticated")
    assert not should_scan(job, browser, 99)
    assert should_scan(job, browser, 100)
    browser.state = "expired"
    assert not should_scan(job, browser, 101)
    job.enabled, job.request_id = False, 2
    assert should_scan(job, browser, 101)


def test_telegram_acceptance_and_idempotency(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "10001")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "12345:" + "x" * 32)
    with Session.begin() as db:
        enqueue(db, "test", {}, "same-event")
        assert enqueue(db, "test", {}, "same-event") is None
    requests = []
    def telegram(request):
        requests.append(request)
        assert request.url.host == "api.telegram.org"
        assert b"TPO Sentinel" in request.content
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 15}})
    with httpx.Client(transport=httpx.MockTransport(telegram)) as client:
        assert deliver_one(Session, client)
        assert not deliver_one(Session, client)
    assert len(requests) == 1
    with Session() as db:
        assert db.scalar(select(Notification)).state == "sent"


def test_ambiguous_telegram_send_is_not_retried(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "10002")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "12345:" + "x" * 32)
    with Session.begin() as db:
        enqueue(db, "test", {})
    def timeout(request):
        raise httpx.ReadTimeout("unknown", request=request)
    with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        assert deliver_one(Session, client)
        assert not deliver_one(Session, client)
    with Session() as db:
        assert db.scalar(select(Notification)).state == "uncertain"


def test_api_requires_password_and_request_origin():
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/state").status_code == 401
        assert client.post("/api/login", json={"password": "a-test-password-only"}).status_code == 403
        headers = {"Origin": "http://testserver"}
        assert client.post("/api/login", headers=headers, json={"password": "a-test-password-only"}).status_code == 200
        assert client.get("/api/state").json()["total"] == 0
        assert client.post("/api/control", json={"action": "run"}).status_code == 403
        assert client.post("/api/control", headers=headers, json={"action": "run"}).status_code == 200
        assert client.post("/api/telegram/test", headers=headers).status_code == 409


def test_alembic_reproduces_schema(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    url = "sqlite:///" + str(tmp_path / "migration.db")
    command = [sys.executable, "-m", "alembic", "upgrade", "head"]
    subprocess.run(command, cwd=backend, env={**os.environ, "DATABASE_URL": url}, check=True)
    from sqlalchemy import create_engine
    tables = set(inspect(create_engine(url)).get_table_names())
    assert set(inspect(engine).get_table_names()) == tables - {"alembic_version"}


def test_mock_spa_with_chromium():
    adapter = VierpTpoAdapter()
    with sync_playwright() as playwright:
        options = {"headless": True}
        local_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if local_chrome.exists():
            options["channel"] = "chrome"
        elif not Path(playwright.chromium.executable_path).exists() and not shutil.which("chromium"):
            pytest.skip("Install Playwright Chromium for the browser integration test")
        browser = playwright.chromium.launch(**options)
        try:
            page = browser.new_page()
            page.route(adapter.config["listing_response_url"], lambda route: route.fulfill(json={
                "msg": 200, "company_list": [ROW],
            }, headers={"Access-Control-Allow-Origin": "*"}))
            page.route(adapter.listing_url, lambda route: route.fulfill(content_type="text/html", body=
                f"<main>Placement listings</main><script>setTimeout(()=>fetch('{adapter.config['listing_response_url']}',{{method:'POST'}}),100)</script>"))
            assert adapter.scan(page)[0][1]["company_name"] == "Example Software"
            page.unroute(adapter.listing_url)
            page.route(adapter.listing_url, lambda route: route.fulfill(
                content_type="text/html", body="<h1>SIGN IN</h1><script>history.replaceState(null, '', '/')</script>",
            ))
            with pytest.raises(AuthenticationRequired):
                adapter.scan(page)
        finally:
            browser.close()
