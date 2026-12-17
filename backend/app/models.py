from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column as col

from .config import now


class Base(DeclarativeBase):
    pass


class StudentProfile(Base):
    __tablename__ = "student_profile"
    id: Mapped[int] = col(primary_key=True)
    data: Mapped[dict] = col(JSON)


class PortalConfiguration(Base):
    __tablename__ = "portal_configuration"
    id: Mapped[int] = col(primary_key=True)
    data: Mapped[dict] = col(JSON)


class BrowserSession(Base):
    __tablename__ = "browser_session"
    id: Mapped[int] = col(primary_key=True)
    state: Mapped[str] = col(String(32), default="unknown")
    heartbeat: Mapped[int] = col(default=0)
    connected: Mapped[bool] = col(default=False)
    authenticated_at: Mapped[int | None]
    expired_at: Mapped[int | None]
    login_until: Mapped[int] = col(default=0)
    request_id: Mapped[int] = col(default=0)


class Company(Base):
    __tablename__ = "company"
    id: Mapped[int] = col(primary_key=True)
    key: Mapped[str] = col(String(64), unique=True)
    name: Mapped[str] = col(String(350))


class PlacementDrive(Base):
    __tablename__ = "placement_drive"
    id: Mapped[int] = col(ForeignKey("announcement.id"), primary_key=True)
    company_id: Mapped[int] = col(ForeignKey("company.id"), index=True)
    data: Mapped[dict] = col(JSON)
    deadline: Mapped[int | None] = col(index=True)


class EligibilityResult(Base):
    __tablename__ = "eligibility_result"
    id: Mapped[int] = col(ForeignKey("placement_drive.id"), primary_key=True)
    status: Mapped[str] = col(String(32))
    reasons: Mapped[list] = col(JSON)


class Announcement(Base):
    __tablename__ = "announcement"
    id: Mapped[int] = col(primary_key=True)
    source_key: Mapped[str] = col(String(64), unique=True)
    source_url: Mapped[str] = col(Text)
    created_at: Mapped[int] = col(default=now, index=True)
    updated_at: Mapped[int] = col(default=now)
    digest: Mapped[str] = col(String(64))
    version: Mapped[int] = col(default=1)


class AnnouncementVersion(Base):
    __tablename__ = "announcement_version"
    announcement_id: Mapped[int] = col(ForeignKey("announcement.id"), primary_key=True)
    version: Mapped[int] = col(primary_key=True)
    created_at: Mapped[int] = col(default=now)
    data: Mapped[dict] = col(JSON)
    changed: Mapped[list] = col(JSON)


class Notification(Base):
    __tablename__ = "notification"
    id: Mapped[int] = col(primary_key=True)
    key: Mapped[str] = col(String(160), unique=True)
    kind: Mapped[str] = col(String(32))
    data: Mapped[dict] = col(JSON)
    recipient: Mapped[str | None] = col(Text)
    state: Mapped[str] = col(String(32), default="queued", index=True)
    provider_id: Mapped[str | None] = col(String(255), unique=True)
    created_at: Mapped[int] = col(default=now)
    next_at: Mapped[int] = col(default=now)
    attempts: Mapped[int] = col(default=0)
    error: Mapped[str | None] = col(Text)


class NotificationPreference(Base):
    __tablename__ = "notification_preference"
    id: Mapped[int] = col(primary_key=True)
    recipient: Mapped[str | None] = col(Text)
    data: Mapped[dict] = col(JSON)


class MonitoringJob(Base):
    __tablename__ = "monitoring_job"
    id: Mapped[int] = col(primary_key=True)
    enabled: Mapped[bool] = col(default=False)
    interval: Mapped[int] = col(default=300)
    next_at: Mapped[int] = col(default=0)
    last_at: Mapped[int | None]
    last_success: Mapped[int | None]
    status: Mapped[str] = col(String(32), default="idle")
    failures: Mapped[int] = col(default=0)
    scanned: Mapped[int] = col(default=0)
    discovered: Mapped[int] = col(default=0)
    request_id: Mapped[int] = col(default=0)
    handled_id: Mapped[int] = col(default=0)


class MonitoringLog(Base):
    __tablename__ = "monitoring_log"
    id: Mapped[int] = col(primary_key=True)
    created_at: Mapped[int] = col(default=now)
    kind: Mapped[str] = col(String(32))
    message: Mapped[str] = col(Text)


class AuthenticationEvent(Base):
    __tablename__ = "authentication_event"
    id: Mapped[int] = col(primary_key=True)
    created_at: Mapped[int] = col(default=now)
    kind: Mapped[str] = col(String(32))


class DashboardSession(Base):
    __tablename__ = "dashboard_session"
    id: Mapped[str] = col(String(64), primary_key=True)
    expires_at: Mapped[int] = col(index=True)


class RateLimit(Base):
    __tablename__ = "rate_limit"
    id: Mapped[str] = col(String(64), primary_key=True)
    window: Mapped[int]
    count: Mapped[int]


class PortalSnapshot(Base):
    __tablename__ = "portal_snapshot"
    id: Mapped[int] = col(primary_key=True)
    digest: Mapped[str | None] = col(String(64))
