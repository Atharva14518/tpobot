import os
from pathlib import Path

from dotenv import load_dotenv
from cryptography.fernet import Fernet

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def env(name, default=""):
    return os.getenv(name, default)


def cipher():
    return Fernet(env("CONFIG_ENCRYPTION_KEY").encode())


def now():
    import time
    return int(time.time())
