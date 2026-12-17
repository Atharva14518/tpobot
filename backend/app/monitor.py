import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .config import now
from .eligibility import evaluate
from .models import (Announcement, AnnouncementVersion, Company, EligibilityResult,
                     MonitoringLog, PlacementDrive, StudentProfile)
from .notifications import enqueue


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def deadline_at(data, timezone, date_format):
    date, time = data.get("deadline_date"), data.get("deadline_time")
    if not date or not time:
        return None
    for pattern in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p"):
        try:
            local = datetime.strptime(f"{date} {time}", f"{date_format} {pattern}")
            return int(local.replace(tzinfo=ZoneInfo(timezone)).timestamp())
        except ValueError:
            continue
    return None


def store_scan(db, source, records, timezone, date_format, stamp=None):
    profile = db.get(StudentProfile, 1).data
    stamp = now() if stamp is None else stamp
    discovered, changed = 0, 0
    for portal_id, data in records:
        source_key = digest([source, portal_id])
        announcement = db.scalar(select(Announcement).where(Announcement.source_key == source_key))
        existing_drive = db.get(PlacementDrive, announcement.id) if announcement else None
        # When the detail view is unavailable, keep the last observed detail fields.
        if existing_drive:
            data = {**existing_drive.data, **data}
        fingerprint = digest(data)
        if announcement and announcement.digest == fingerprint:
            continue
        changes = []
        deadline = deadline_at(data, timezone, date_format)
        if announcement is None:
            discovered += 1
            announcement = Announcement(source_key=source_key, source_url=source, digest=fingerprint,
                                        version=1, created_at=stamp, updated_at=stamp)
            db.add(announcement)
            db.flush()
            drive = PlacementDrive(id=announcement.id)
            verdict = EligibilityResult(id=announcement.id)
        else:
            changed += 1
            drive = existing_drive
            verdict = db.get(EligibilityResult, announcement.id)
            changes = sorted(field for field in drive.data.keys() | data.keys() if drive.data.get(field) != data.get(field))
            announcement.digest = fingerprint
            announcement.version += 1
            announcement.updated_at = stamp

        company_key = digest(data["company_name"].casefold())
        company = db.scalar(select(Company).where(Company.key == company_key))
        if company is None:
            company = Company(key=company_key, name=data["company_name"])
            db.add(company)
            db.flush()
        drive.company_id, drive.data, drive.deadline = company.id, data, deadline
        verdict.status, verdict.reasons = evaluate(data, profile)
        db.add(drive)
        db.flush()
        db.add(verdict)
        db.add(AnnouncementVersion(announcement_id=announcement.id, version=announcement.version,
                                   data=data, changed=changes))
        kind = "update" if changes else "new"
        enqueue(db, kind, notification_data(announcement, drive, verdict, changes),
                f"{source_key}:{announcement.version}:{kind}")
    db.add(MonitoringLog(kind="scan", message=f"Checked {len(records)} listings. {discovered} new and {changed} updated."))
    return discovered


def notification_data(announcement, drive, verdict, changes=()):
    data = drive.data
    label = verdict.status.replace("_", " ").capitalize()
    if verdict.status == "potentially_eligible":
        label += ". " + " ".join(verdict.reasons)
    return {**data, "eligibility": label, "eligibility_status": verdict.status,
            "deadline": " ".join(filter(None, (data.get("deadline_date"), data.get("deadline_time")))),
            "source_url": announcement.source_url,
            "changes": ", ".join(field.replace("_", " ") for field in changes)}


def queue_reminders(db, stamp):
    rows = db.execute(select(Announcement, PlacementDrive, EligibilityResult)
                      .join(PlacementDrive, Announcement.id == PlacementDrive.id)
                      .join(EligibilityResult, PlacementDrive.id == EligibilityResult.id)
                      .where(PlacementDrive.deadline > stamp, PlacementDrive.deadline <= stamp + 48 * 3600))
    for announcement, drive, verdict in rows:
        hours = 12 if drive.deadline <= stamp + 12 * 3600 else 48
        data = notification_data(announcement, drive, verdict)
        enqueue(db, "deadline", {**data, "hours": hours},
                f"{announcement.source_key}:{drive.deadline}:{hours}:deadline")
