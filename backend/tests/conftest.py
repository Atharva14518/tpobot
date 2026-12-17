import os
import tempfile

from argon2 import PasswordHasher
from cryptography.fernet import Fernet

database = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = "sqlite:///" + database.name + "/test.db"
os.environ["DASHBOARD_ORIGIN"] = "http://testserver"
os.environ["DASHBOARD_PASSWORD_HASH"] = PasswordHasher().hash("a-test-password-only")
os.environ["CONFIG_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
os.environ["TELEGRAM_CHAT_ID"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""

import pytest

from app.db import engine, seed
from app.models import Base


@pytest.fixture(autouse=True)
def reset_database():
    Base.metadata.create_all(engine)
    seed()
    yield
    Base.metadata.drop_all(engine)
