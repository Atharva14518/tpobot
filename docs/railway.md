# Run TPO Sentinel on Railway

Railway hosts the dashboard, the background Chromium worker, and PostgreSQL without a server you administer. Keep the service running continuously and use one replica so there is one owner of the browser profile. The service uses platform HTTPS for the dashboard and Railway SSH for the remote browser.

## Create the service

1. Create a Railway project and add PostgreSQL. Keep its connection private.
2. Add an application service sourced from this repository at the repository root. Set `RAILWAY_DOCKERFILE_PATH=deployment/backend.Dockerfile`. Its final build stage contains both the dashboard and worker.
3. Attach a volume at `/state`. Generate a public HTTPS domain targeting app port `8080`. Set the health check to `/api/health` and keep **Serverless** disabled so the worker keeps checking while the dashboard is idle. Use one replica. Set a restart policy suitable for continuous monitoring.
4. Add a reference variable `DATABASE_URL=${{Postgres.DATABASE_URL}}`, substituting the exact PostgreSQL service name. Set `CONFIG_ENCRYPTION_KEY`, `DASHBOARD_PASSWORD_HASH`, `VNC_PASSWORD`, `TELEGRAM_BOT_TOKEN`, and optionally `TELEGRAM_CHAT_ID` using service variables. Generate the Fernet key and password hash using the local setup commands in the README. Use the actual HTTPS origin as `DASHBOARD_ORIGIN` when using a custom domain. The Railway-generated domain is detected automatically.
5. Deploy. Verify the dashboard loads, the **Agent** page reports a connected worker, and the logs show that Chromium started. Chromium sandboxing remains enabled. Live Chromium startup under Railway's runtime still needs verification.

[Railway Dockerfile setup](https://docs.railway.com/builds/dockerfiles) · [Railway volumes](https://docs.railway.com/volumes) · [Railway Serverless setting](https://docs.railway.com/deployments/serverless)

## Sign in to Vierp and test Telegram

Set up Railway SSH for your account. Forward the browser desktop temporarily from your Mac:

```sh
ssh -N -L 5901:127.0.0.1:5900 YOUR-SERVICE.up.railway.app@ssh.railway.com
```

Substitute your Railway domain. If Railway supplies a different service identifier, use the SSH destination it provides. Open the dashboard, start the manual sign-in window, and connect to `vnc://127.0.0.1:5901` with the configured VNC password. Complete Vierp sign-in and verification in Chromium, then open the placement listings. After the dashboard shows **Verified**, start monitoring. Close the tunnel when finished.

Enter the paired chat ID under **Telegram** if it was not supplied through the environment. Select **Send test notification** and confirm that the message arrives in Telegram. The dashboard records provider acceptance as **sent**. [Railway SSH port forwarding](https://docs.railway.com/cli/ssh#forward-a-port-with-ssh--l)

Restart the Railway service once and check that the volume remains mounted and a scan succeeds. Vierp may require a fresh manual sign-in. Leave the service running to check placements while your Mac is off.
