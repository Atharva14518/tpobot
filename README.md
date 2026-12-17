# TPO Sentinel

TPO Sentinel checks the signed-in Vierp placement page and sends Telegram alerts when it discovers a company, when a listing changes, or when a known registration deadline approaches. It stores announcements, versions, and the notification outbox separately from Chromium.

The authenticated Vierp page returned **zero placement listings for the 2028 batch** during the live check. It did not provide a real announcement to extract. The listing and detail field mappings come from the portal's public application bundle. Tests exercise a populated mock placement page and Telegram responses. Live announcement extraction, details, and Telegram delivery still require verification.

## Telegram

1. Create a bot in [BotFather](https://t.me/BotFather) with `/newbot`. Put its token in your private `.env` as `TELEGRAM_BOT_TOKEN`.
2. Run `python -m app.telegram_setup pair` with the same backend environment. Send the displayed one-time command to your bot in a private Telegram chat. Put the resulting numeric ID in `.env` as `TELEGRAM_CHAT_ID`. The dashboard can also save this ID in encrypted storage.
3. Run `python -m app.telegram_setup status` to verify that Telegram recognizes the token. Run `python -m app.telegram_setup test` from the backend environment, or select **Send test notification** on the dashboard. Verify it appears in your Telegram chat. Telegram API acceptance is recorded as **sent**.

The bot uses the [official Telegram Bot API](https://core.telegram.org/bots/api#sendmessage). Rate limits and connection errors are retried. A request that may have been accepted is marked **uncertain** for review to avoid duplicate messages.

## macOS development

Use Python 3.11+, Node 22.12+, and installed Google Chrome. From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cp .env.example .env
chmod 600 .env
python scripts/generate_dashboard_password.py
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

Copy the generated lines or values to `.env` as `DASHBOARD_PASSWORD_HASH` and `CONFIG_ENCRYPTION_KEY`. Keep the single quotes around the Argon2 hash and keep `.env` private. Then, in separate terminals from the repo root:

```sh
source .venv/bin/activate
export PYTHONPATH=backend
alembic -c backend/alembic.ini upgrade head
uvicorn app.api:app --host 127.0.0.1 --port 8000
```

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

```sh
source .venv/bin/activate
export PYTHONPATH=backend
python -m app.worker --login --enable
```

Complete sign-in and verification manually in the dedicated Chromium window and visit Vierp's placement page. The worker verifies the listing response and then remains running on a five-minute schedule. Open the dashboard at `http://localhost:5173`. Keep the worker terminal running during local development.

Run `PYTHONPATH=backend .venv/bin/pytest -q backend/tests` for tests and `npm --prefix frontend run build` for the dashboard build. On Linux, run `python -m playwright install chromium` before the browser integration test.

## Managed cloud hosting

Use the [Render Blueprint guide](docs/render.md) or the [Railway deployment guide](docs/railway.md) for a managed HTTPS dashboard, an always-running browser worker, and persistent PostgreSQL and Chromium storage.

## Ubuntu VPS

See the [VPS deployment instructions](docs/deployment.md) for Docker Compose, HTTPS, the remote browser, and recovering a session. The worker pauses scans when it verifies that authentication is required. Use **Start manual sign-in** on the dashboard and complete sign-in in the VNC session to resume.

## Vierp discovery

The adapter config is [vierp.json](backend/app/portals/vierp.json). The worker navigates to `/apply_company` and observes the listing response that the SPA requests itself. Vierp's current public renderer uses the full `company_list` array and renders cards without listing pagination. The detail view uses the card's **More** control. Its eligibility and selection tables are extracted from response data, so visual table pagination does not truncate them.

Vue stores the selected detail ID in page state, so the portal link in each alert opens the placement list. The rules evaluator keeps ambiguous criteria, such as thresholds labeled percentage/CPI, open for verification. The worker does not click **Apply** or submit placement forms. If the portal asks you to finish your student profile or register for an applicable placement type, complete those steps directly.

Set `VIERP_CONFIG` to load a replacement configuration. Set `PORTAL_DETAIL_LIMIT` to limit detail visits per cycle. To capture diagnostics locally, stop the worker and run `python -m app.worker --once --diagnostic`. It writes bounded text and DOM summaries for the authenticated placement page. Set `DIAGNOSTIC_SCREENSHOT=1` to opt in to a screenshot. Keep diagnostics private.
