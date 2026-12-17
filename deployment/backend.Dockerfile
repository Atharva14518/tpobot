FROM mcr.microsoft.com/playwright/python:v1.58.0-noble AS backend
WORKDIR /sentinel
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && apt-get update \
    && apt-get install -y --no-install-recommends xvfb x11vnc x11-utils openbox util-linux openssl \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /state \
    && chown pwuser:pwuser /state
COPY backend/ .
COPY deployment/browser-desktop.sh /usr/local/bin/browser-desktop
USER pwuser
ENV PYTHONUNBUFFERED=1

FROM node:24-alpine AS dashboard
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM backend AS cloud
USER root
COPY --from=dashboard /ui/dist /sentinel/dashboard
COPY deployment/cloud-start.sh /usr/local/bin/cloud-start
# Render's SSH gateway needs the container login account prepared for key authentication.
# The account gets an unknown random password and this image does not run sshd.
RUN install -d -m 0700 /root/.ssh \
    && usermod --password "$(openssl passwd -6 "$(openssl rand -hex 32)")" root
ENV DASHBOARD_STATIC_DIR=/sentinel/dashboard
ENV BROWSER_PROFILE_DIR=/state/chromium DIAGNOSTIC_DIR=/state/diagnostics
ENV BROWSER_HEADLESS=0 VNC_LISTEN_ADDRESS=127.0.0.1
CMD ["/usr/local/bin/cloud-start"]
