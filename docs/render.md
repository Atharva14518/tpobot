# Deploy TPO Sentinel on Render

The [Render Blueprint](../render.yaml) creates a paid Docker web service, a persistent browser disk, and a private PostgreSQL database in Singapore. The web service runs the dashboard and browser worker. Review the cost in the Blueprint preview before deploying. The Blueprint selects Standard for Chromium memory headroom. Render's free web services sleep when idle and lack persistent disks and SSH access. [Render pricing](https://render.com/pricing) · [Free service limits](https://render.com/docs/free)

## Create the deployment

1. In [Render](https://dashboard.render.com), select **New → Blueprint** and connect the `Atharva14518/tpobot` GitHub repository on `main`. Use the root `render.yaml` file.
2. Fill the prompted environment variables. Use the Fernet key and paired numeric Telegram chat ID from your private `.env`. Generate the Argon2 hash with `.venv/bin/python scripts/generate_dashboard_password.py`, and enter the hash value without shell quotes. Set a separate VNC password. Enter the current Telegram bot token in Render's secret field.
3. Review and apply the Blueprint. Render supplies the dashboard's HTTPS URL automatically. Open it and sign in using the password you hashed. The dashboard's **Agent** page should show that the worker is online and Chromium is connected. Verify this in the live deployment before relying on monitoring.

[Render Blueprints](https://render.com/docs/blueprint-spec) · [Persistent disks](https://render.com/docs/disks)

## Authenticate the browser

Add your public SSH key in Render account settings. On the service, open **Connect → SSH** and copy its SSH destination. Bind the local end of the tunnel to loopback:

```sh
ssh -N -L 127.0.0.1:5901:127.0.0.1:5900 YOUR_SERVICE@ssh.YOUR_REGION.render.com
```

1. On the dashboard, select **Agent → Start manual sign-in**.
2. Open `vnc://127.0.0.1:5901` in macOS Screen Sharing. Enter the VNC password, complete Vierp sign-in and any verification manually, then open the placement listings.
3. Once the dashboard shows **Verified**, select **Start / resume** and **Run check now**. Confirm a successful scan and a next check scheduled about five minutes out. A successful empty listing is valid.
4. Open **Telegram → Send test notification**, then confirm the test arrives in your bot chat. Close the SSH tunnel when done. The cloud worker continues polling independently.

[Render SSH setup](https://render.com/docs/ssh) · [Render SSH forwarding](https://render.com/docs/cli-reference)

The browser uses Chromium sandboxing. If it repeatedly fails to start on the deployed instance, inspect the service logs before relying on alerts. A healthy HTTP endpoint confirms API and database access. The dashboard's worker status confirms browser connectivity.
