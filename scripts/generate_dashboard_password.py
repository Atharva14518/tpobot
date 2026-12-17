from getpass import getpass

from argon2 import PasswordHasher

password = getpass("New dashboard password: ")
if len(password) < 14:
    raise SystemExit("Use at least 14 characters.")
if password != getpass("Repeat password: "):
    raise SystemExit("Passwords do not match.")
print("DASHBOARD_PASSWORD_HASH='" + PasswordHasher().hash(password) + "'")
