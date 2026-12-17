FROM node:24-alpine AS build
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM nginx:1.28-alpine
COPY --from=build /ui/dist /usr/share/nginx/html
COPY deployment/sentinel.conf.template /etc/nginx/templates/default.conf.template
