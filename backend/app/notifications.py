"""Persistent Telegram outbox. Ambiguous sends require review to avoid duplicates."""
import logging
import re
from uuid import uuid4

import httpx
from sqlalchemy import select

from .config import cipher, env, now
from .models import MonitoringLog, Notification, NotificationPreference

PREF_KEYS = dict(new="new", update="updates", deadline="reminders",
                 auth="authentication", failure="failures")
TOKEN = re.compile(r"\d+:[A-Za-z0-9_-]{20,}")
CHAT = re.compile(r"-?\d{1,20}")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def recipient(preferences):
    if preferences.recipient:
        return cipher().decrypt(preferences.recipient.encode()).decode()
    return env("TELEGRAM_CHAT_ID")


def provider_configured():
    return bool(TOKEN.fullmatch(env("TELEGRAM_BOT_TOKEN")))


def telegram_url(method):
    if not provider_configured():
        raise ValueError("TELEGRAM_BOT_TOKEN is missing or invalid")
    return f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{method}"


def enqueue(db, kind, data, key=None):
    preferences = db.get(NotificationPreference, 1)
    if kind != "test" and not preferences.data.get(PREF_KEYS[kind], True):
        return None
    if kind in {"new", "update", "deadline"}:
        eligibility = data.get("eligibility_status")
        if preferences.data.get("eligible_only") and eligibility != "eligible":
            return None
        if eligibility == "potentially_eligible" and not preferences.data.get("potential", True):
            return None
    destination = recipient(preferences)
    if not CHAT.fullmatch(destination):
        return None
    key = key or f"test:{uuid4().hex}"
    if db.scalar(select(Notification).where(Notification.key == key)):
        return None
    notification = Notification(key=key, kind=kind, data=data,
                                recipient=cipher().encrypt(destination.encode()).decode())
    db.add(notification)
    return notification


def format_message(kind, data):
    if kind == "test":
        return "TPO Sentinel · Telegram test\nYour bot can receive alerts from TPO Sentinel."
    if kind == "auth":
        return "TPO Sentinel · Sign-in needed\nOpen the dedicated browser and complete Vierp sign-in manually."
    if kind == "failure":
        return f"TPO Sentinel · Monitoring issue\n{data['reason']}"
    title = {
        "new": "🚨 New placement opportunity",
        "update": "Placement opportunity updated",
        "deadline": f"Placement deadline within {data.get('hours')} hours",
    }[kind]
    lines = [title, "", data["company_name"]]
    for label, key in (("Role", "role"), ("Placement", "placement_type"), ("Package", "ctc"),
                       ("Deadline", "deadline"), ("Eligibility", "eligibility"), ("Changed", "changes")):
        if data.get(key):
            lines.append(f"{label}: {data[key]}")
    lines.extend(("", data["source_url"]))
    return "\n".join(lines)[:4096]


def deliver_one(session_factory, client):
    with session_factory.begin() as db:
        item = db.scalar(select(Notification).where(
            Notification.state.in_(("queued", "retry")), Notification.next_at <= now()
        ).order_by(Notification.id).limit(1).with_for_update(skip_locked=True))
        if item is None:
            return False
        item.attempts += 1
        try:
            url = telegram_url("sendMessage")
            destination = cipher().decrypt(item.recipient.encode()).decode()
            body = {"chat_id": destination, "text": format_message(item.kind, item.data),
                    "link_preview_options": {"is_disabled": True}}
        except ValueError as error:
            item.state, item.error = "failed", str(error)
            return True
        item.state, item.next_at = "sending", now() + 120

    retry_after, provider_id = 0, None
    try:
        response = client.post(url, json=body)
        if response.status_code == 429:
            retry_after = int(response.json().get("parameters", {}).get("retry_after", 0))
            status, error = "retry", "Telegram rate limit (HTTP 429)"
        elif response.status_code >= 500:
            status, error = "uncertain", f"Telegram returned HTTP {response.status_code}"
        elif not response.is_success:
            status, error = "failed", f"Telegram rejected the request (HTTP {response.status_code})"
        elif response.json().get("ok") is True:
            provider_id = f"{destination}:{response.json()['result']['message_id']}"
            status, error = "sent", None
        else:
            status, error = "failed", "Telegram reported that the message could not be sent"
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
        status, error = "retry", "Connection to Telegram could not be established"
    except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
        status, error = "uncertain", "Telegram may have accepted the request"
    with session_factory.begin() as db:
        current = db.get(Notification, item.id, with_for_update=True)
        if current.state == "sending":
            if status == "retry" and current.attempts >= 6:
                status = "failed"
            current.provider_id, current.state, current.error = provider_id, status, error
            current.next_at = now() + max(retry_after, min(1800, 30 * 2 ** (current.attempts - 1)))
            db.add(MonitoringLog(kind="notification", message=f"{item.kind} Telegram notification {status}."))
    return True
