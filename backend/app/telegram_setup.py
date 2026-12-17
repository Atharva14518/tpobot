"""Confirm a private chat or send a test without logging the bot token."""
import argparse
import re
import secrets
import time

import httpx

from .db import Session, seed
from .models import Notification
from .notifications import deliver_one, enqueue, telegram_url


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("pair", "test", "status"))
    parser.add_argument("--code", help="Resume an already shared pairing command")
    args = parser.parse_args()
    action = args.action
    if args.code and (action != "pair" or not re.fullmatch(r"[A-Za-z0-9_-]{12,64}", args.code)):
        parser.error("--code requires pair and a valid pairing code")
    with httpx.Client(timeout=15) as client:
        if action == "status":
            try:
                response = client.get(telegram_url("getMe"))
                response.raise_for_status()
                body = response.json()
                if body.get("ok") is not True:
                    raise ValueError("Bot API rejected the token")
                print(f"Telegram recognized @{body['result']['username']}.")
            except ValueError:
                raise SystemExit("Set a valid TELEGRAM_BOT_TOKEN in .env.")
            except (KeyError, httpx.HTTPError):
                raise SystemExit("Telegram could not verify the bot token. Check the token and network connection.")
            return
        if action == "test":
            try:
                telegram_url("sendMessage")
            except ValueError:
                raise SystemExit("Set a valid TELEGRAM_BOT_TOKEN in .env.")
            seed()
            with Session.begin() as db:
                item = enqueue(db, "test", {})
                if item is None:
                    raise SystemExit("Configure TELEGRAM_CHAT_ID before sending a test.")
                db.flush()
                key = item.id
            for _ in range(30):
                if not deliver_one(Session, client):
                    break
            with Session() as db:
                item = db.get(Notification, key)
                print(f"Telegram test status: {item.state}")
                if item.state != "sent":
                    raise SystemExit(2)
            return
        code = "/start " + (args.code or secrets.token_urlsafe(9))
        print(f"Send this exact message in a private chat with your bot: {code}", flush=True)
        until = time.monotonic() + 120
        offset = None
        while time.monotonic() < until:
            try:
                response = client.post(telegram_url("getUpdates"), json={
                    "allowed_updates": ["message"], "offset": offset, "timeout": 10,
                })
                response.raise_for_status()
                result = response.json()["result"]
            except (ValueError, KeyError, httpx.HTTPError):
                raise SystemExit("Telegram polling failed. Check the bot token and any existing webhook.")
            for update in result:
                offset = update["update_id"] + 1
                message = update.get("message", {})
                if message.get("text") == code and message.get("chat", {}).get("type") == "private":
                    print(f"Set TELEGRAM_CHAT_ID={message['chat']['id']} in your private environment file.")
                    return
        raise SystemExit("Pairing expired. Run the pair command again.")


if __name__ == "__main__":
    main()
