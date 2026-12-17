from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from .config import env
from .models import (
    BrowserSession, MonitoringJob, NotificationPreference, PortalConfiguration,
    PortalSnapshot, StudentProfile,
)

DATABASE_URL = env("DATABASE_URL", "sqlite:///sentinel.db")
if DATABASE_URL.startswith(("postgres://", "postgresql://")):
    DATABASE_URL = "postgresql+psycopg://" + DATABASE_URL.split("://", 1)[1]
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def sqlite_settings(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute("PRAGMA journal_mode=WAL")

Session = sessionmaker(engine, expire_on_commit=False)

PROFILE = dict(college="Vishwakarma Institute of Technology, Pune", degree="B.Tech",
               branch="Computer Engineering", graduation_year=2028, cgpa=8.38,
               active_backlogs=None, previous_backlogs=None, preferred_roles=[],
               preferred_locations=[], minimum_package=None)
PORTAL = dict(url="", strategy="dom", timezone="Asia/Kolkata", authenticated_selector="",
              login_selector="", login_url_pattern="", listing_selector="", empty_selector="",
              next_selector="", load_more_selector="", scroll_rounds=0, max_pages=10,
              detail_link_selector="", detail_ready_selector="", id_attribute="",
              fields={}, detail_fields={}, api_path="", api_items_path="", api_next_path="")
PREFS = dict(new=True, eligible_only=False, potential=True, reminders=True, updates=True,
             authentication=True, failures=True)


def seed():
    with Session.begin() as db:
        for model, values in (
            (StudentProfile, {"data": PROFILE}), (PortalConfiguration, {"data": PORTAL}),
            (NotificationPreference, {"data": PREFS}), (MonitoringJob, {}),
            (BrowserSession, {}), (PortalSnapshot, {}),
        ):
            if db.get(model, 1) is None:
                db.add(model(id=1, **values))
