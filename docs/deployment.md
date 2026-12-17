# Deploy TPO Sentinel on an Ubuntu VPS

Use a VPS with Docker Engine and the Compose plugin, a domain whose DNS points to the VPS, and an SSH account. Keep the PostgreSQL port private and restrict SSH to your administrative access policy. Allow incoming ports 80 and 443 for HTTPS and certificate renewal.

## Configure the server

1. Copy the repository to the VPS. Copy `.env.example` to `.env` and set its mode to `600`.
2. Set `SENTINEL_DOMAIN` to the dashboard domain and `DASHBOARD_ORIGIN` to its exact HTTPS origin. Set `POSTGRES_PASSWORD` to a random hex secret from `openssl rand -hex 32`.
3. Set `DASHBOARD_PASSWORD_HASH` to the quoted Argon2 hash from the setup script and `CONFIG_ENCRYPTION_KEY` to the generated Fernet key. Set a separate random `VNC_PASSWORD`. Classic VNC may only use the first eight characters. Access it through SSH.
4. Configure the Telegram bot token and recipient in `.env`. To find your private chat ID from the server, use the pairing command after the database and API are running.
5. Issue a certificate with Certbot before starting Nginx. Substitute your actual DNS name in `sudo certbot certonly --standalone -d sentinel.example.org`. Configure certificate renewal using an ACME method compatible with your host. Reload Nginx after successful renewal.
6. Run `docker compose up -d --build`. Check `docker compose ps` and `docker compose logs -f browser`. The migration service should exit successfully. The web service exposes the dashboard and health endpoint over HTTPS.

The browser runs as a non-root user with Chromium sandboxing enabled. On a hardened host, verify that Chromium can create its user namespaces under the host's Docker seccomp and AppArmor policies. Compose uses the [Playwright v1.58.0 seccomp profile](https://github.com/microsoft/playwright/blob/v1.58.0/utils/docker/seccomp_profile.json), distributed under the [Apache 2.0 license](https://github.com/microsoft/playwright/blob/v1.58.0/LICENSE). The [Playwright Docker documentation](https://playwright.dev/python/docs/docker) describes the browser sandbox requirements.

## Connect the browser

Open a tunnel on your computer:

```sh
ssh -N -L 5901:127.0.0.1:5900 your-vps
```

Use your VNC client to connect to `127.0.0.1:5901`. On macOS, open `vnc://127.0.0.1:5901` in Screen Sharing. Use the configured VNC password. Docker binds VNC to VPS loopback and SSH encrypts the connection.

On the dashboard, open **Agent → Start manual sign-in**. In the remote browser, use Vierp's available sign-in flow, complete verification manually, and open the placement listings. Once the dashboard shows **Verified**, enable automatic checks. The dashboard's **Run check now** action can verify the saved session independently. A monitor will only see announcements available to the signed-in student in Vierp.

## Verify Telegram

If needed, after services are up run:

```sh
docker compose exec api python -m app.telegram_setup pair
```

Send the printed command to the bot. Save the numeric chat ID in the dashboard's Telegram settings. Queue a test from that screen and verify the message appears in Telegram before relying on alerts.

## Persistence and recovery

- Docker volumes hold PostgreSQL and Chromium data. Place Docker's volume directory on encrypted storage if your VPS supports it. Keep backups encrypted and restrict filesystem and SSH access to administrators. Use `docker compose stop` for clean browser shutdown. Avoid `docker compose down -v` on the deployed instance because it removes data volumes.
- The worker reloads its schedule and profile after a restart. Verify the first resumed scan. If Vierp requests login again, repeat the manual sign-in sequence. A browser profile preserves local state, while Vierp controls whether the session remains valid.
- Monitor `/api/health` for the API and PostgreSQL. The dashboard shows the last browser heartbeat, scan result, and Telegram outbox statuses. Keep dashboard access separate from the student's portal credentials.
- Back up the encrypted configuration key with the deployment secrets. The same key is required to decrypt stored recipient IDs.
