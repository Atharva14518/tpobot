import hashlib
import secrets
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.staticfiles import StaticFiles
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DatabaseSession

from .config import cipher, env, now
from .db import Session, seed
from .eligibility import evaluate
from .models import (Announcement, AnnouncementVersion, BrowserSession, Company, DashboardSession,
                     EligibilityResult, MonitoringJob, MonitoringLog, Notification,
                     NotificationPreference, PlacementDrive, RateLimit, StudentProfile)
from .notifications import CHAT, enqueue, provider_configured, recipient

COOKIE = "sentinel_session"
DAY = 86400


@asynccontextmanager
async def lifespan(_app):
    if not env("DASHBOARD_PASSWORD_HASH") or not env("DASHBOARD_ORIGIN"):
        raise RuntimeError("Set DASHBOARD_PASSWORD_HASH and DASHBOARD_ORIGIN first.")
    cipher()
    seed()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def db_session():
    with Session.begin() as db:
        yield db


def secret_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def check_origin(request):
    if request.headers.get("origin") != env("DASHBOARD_ORIGIN"):
        raise HTTPException(403, "Request origin is not allowed")


def authenticated(request: Request, db: DatabaseSession = Depends(db_session)):
    token = request.cookies.get(COOKIE, "")
    stored = db.get(DashboardSession, secret_digest(token)) if token else None
    if not stored or stored.expires_at <= now():
        raise HTTPException(401, "Sign in to continue")
    if request.method not in ("GET", "HEAD"):
        check_origin(request)
    return db


def audit(db, message):
    db.add(MonitoringLog(kind="dashboard", message=message))


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@app.get("/api/health")
def health(db=Depends(db_session)):
    db.execute(select(1))
    return {"status": "ok"}


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    check_origin(request)
    # A deployment has one owner account, so enforce a global limit.
    key, bucket = "dashboard-login", now() // 60
    try:
        with Session.begin() as db:
            rate = db.get(RateLimit, key, with_for_update=True)
            if rate and rate.window == bucket:
                if rate.count >= 6:
                    raise HTTPException(429, "Try signing in again in a minute")
                rate.count += 1
            elif rate:
                rate.window, rate.count = bucket, 1
            else:
                db.add(RateLimit(id=key, window=bucket, count=1))
    except IntegrityError:
        raise HTTPException(429, "Try again shortly")
    try:
        PasswordHasher().verify(env("DASHBOARD_PASSWORD_HASH"), body.password)
    except (VerificationError, InvalidHashError):
        raise HTTPException(401, "Invalid dashboard password")
    token = secrets.token_urlsafe(32)
    with Session.begin() as db:
        db.execute(delete(DashboardSession).where(DashboardSession.expires_at <= now()))
        db.add(DashboardSession(id=secret_digest(token), expires_at=now() + DAY))
        audit(db, "Dashboard signed in.")
    response.set_cookie(COOKIE, token, max_age=DAY, secure=env("DASHBOARD_ORIGIN").startswith("https://"),
                        httponly=True, samesite="strict")
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response, db=Depends(authenticated)):
    db.execute(delete(DashboardSession).where(DashboardSession.id == secret_digest(request.cookies[COOKIE])))
    response.delete_cookie(COOKIE, secure=env("DASHBOARD_ORIGIN").startswith("https://"),
                           httponly=True, samesite="strict")
    return {"ok": True}


class Control(BaseModel):
    action: Literal["start", "pause", "run", "login", "finish_login", "interval"]
    interval: int = Field(300, ge=60, le=86400)


@app.post("/api/control")
def control(body: Control, db=Depends(authenticated)):
    job = db.get(MonitoringJob, 1, with_for_update=True)
    if body.action == "start":
        job.enabled, job.next_at = True, 0
    elif body.action == "pause":
        job.enabled = False
    elif body.action == "run":
        job.request_id += 1
    elif body.action in {"login", "finish_login"}:
        browser = db.get(BrowserSession, 1, with_for_update=True)
        if body.action == "login":
            browser.request_id += 1
            browser.login_until = now() + 900
        else:
            browser.login_until = 0
            job.request_id += 1
    else:
        job.interval, job.next_at = body.interval, now() + body.interval
    audit(db, f"Agent control: {body.action}.")
    return {"ok": True}


class Profile(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    college: str = Field(min_length=1, max_length=200)
    degree: str = Field(min_length=1, max_length=100)
    branch: str = Field(min_length=1, max_length=100)
    graduation_year: int = Field(ge=2000, le=2100)
    cgpa: float = Field(ge=0, le=10)
    active_backlogs: int | None = Field(None, ge=0, le=100)
    previous_backlogs: int | None = Field(None, ge=0, le=100)
    preferred_roles: list[str] = Field(default_factory=list, max_length=30)
    preferred_locations: list[str] = Field(default_factory=list, max_length=30)
    minimum_package: float | None = Field(None, ge=0, le=10000)


@app.put("/api/profile")
def update_profile(body: Profile, db=Depends(authenticated)):
    profile = db.get(StudentProfile, 1)
    profile.data = body.model_dump()
    for drive, result in db.execute(select(PlacementDrive, EligibilityResult).join(
        EligibilityResult, EligibilityResult.id == PlacementDrive.id
    )):
        result.status, result.reasons = evaluate(drive.data, profile.data)
    audit(db, "Student profile updated.")
    return profile.data


class Preferences(BaseModel):
    recipient: str = Field(max_length=21)
    new: bool
    eligible_only: bool
    potential: bool
    reminders: bool
    updates: bool
    authentication: bool
    failures: bool


@app.put("/api/telegram")
def update_telegram(body: Preferences, db=Depends(authenticated)):
    if body.recipient and not CHAT.fullmatch(body.recipient):
        raise HTTPException(422, "Enter a numeric Telegram chat ID")
    prefs = db.get(NotificationPreference, 1)
    prefs.recipient = cipher().encrypt(body.recipient.encode()).decode() if body.recipient else None
    prefs.data = body.model_dump(exclude={"recipient"})
    audit(db, "Telegram settings updated.")
    return {"ok": True}


@app.post("/api/telegram/test", status_code=202)
def test_telegram(db=Depends(authenticated)):
    if not provider_configured():
        raise HTTPException(409, "Set TELEGRAM_BOT_TOKEN first")
    if db.scalar(select(Notification.id).where(Notification.kind == "test", Notification.created_at > now() - 30).limit(1)):
        raise HTTPException(429, "Wait 30 seconds between test messages")
    item = enqueue(db, "test", {})
    if item is None:
        raise HTTPException(409, "Set the Telegram chat ID first")
    audit(db, "Telegram test queued.")
    return {"state": "queued"}


@app.get("/api/state")
def state(db=Depends(authenticated)):
    browser, job = db.get(BrowserSession, 1), db.get(MonitoringJob, 1)
    prefs = db.get(NotificationPreference, 1)
    online = browser.heartbeat > now() - 90
    counts = dict(db.execute(select(EligibilityResult.status, func.count()).group_by(EligibilityResult.status)).all())
    return {
        "agent": {**{name: getattr(job, name) for name in (
            "enabled", "interval", "next_at", "last_at", "last_success", "status", "scanned", "discovered"
        )}, "online": online, "connected": online and browser.connected},
        "auth": {"state": browser.state, "authenticated_at": browser.authenticated_at,
                 "expired_at": browser.expired_at, "login_until": browser.login_until},
        "total": db.scalar(select(func.count(Company.id))),
        "this_week": db.scalar(select(func.count()).select_from(Announcement).where(Announcement.created_at > now() - 7 * DAY)),
        "counts": counts,
        "profile": db.get(StudentProfile, 1).data,
        "telegram": {**prefs.data, "recipient": recipient(prefs), "configured": provider_configured()},
    }


@app.get("/api/feed")
def feed(offset: int = 0, db=Depends(authenticated)):
    if offset < 0:
        raise HTTPException(422, "Offset must be nonnegative")
    rows = db.execute(select(Announcement, PlacementDrive, EligibilityResult)
                      .join(PlacementDrive, Announcement.id == PlacementDrive.id)
                      .join(EligibilityResult, PlacementDrive.id == EligibilityResult.id)
                      .order_by(Announcement.created_at.desc(), Announcement.id.desc()).limit(100).offset(offset))
    return [{"id": announcement.id, "source_url": announcement.source_url,
             "created_at": announcement.created_at, "updated_at": announcement.updated_at,
             "data": drive.data, "deadline": drive.deadline,
             "eligibility": verdict.status, "reasons": verdict.reasons} for announcement, drive, verdict in rows]


@app.get("/api/feed/{announcement_id}/versions")
def versions(announcement_id: int, db=Depends(authenticated)):
    rows = db.scalars(select(AnnouncementVersion).where(AnnouncementVersion.announcement_id == announcement_id)
                      .order_by(AnnouncementVersion.version.desc()).limit(50))
    return [{"version": row.version, "created_at": row.created_at, "changed": row.changed} for row in rows]


@app.get("/api/activity")
def activity(db=Depends(authenticated)):
    logs = db.scalars(select(MonitoringLog).order_by(MonitoringLog.id.desc()).limit(100))
    messages = db.scalars(select(Notification).order_by(Notification.id.desc()).limit(100))
    return {
        "logs": [{name: getattr(row, name) for name in ("id", "kind", "created_at", "message")} for row in logs],
        "notifications": [{name: getattr(row, name) for name in ("id", "kind", "created_at", "state", "error")} for row in messages],
    }


if static_dir := env("DASHBOARD_STATIC_DIR"):
    app.mount("/", StaticFiles(directory=Path(static_dir), html=True), name="dashboard")

    @app.middleware("http")
    async def dashboard_security_headers(request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if env("DASHBOARD_ORIGIN").startswith("https://"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response
