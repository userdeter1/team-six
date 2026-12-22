# Image de production du front (compatible Railway, Render, Fly.io, Docker Compose).
# Build : docker build -t recrutement-web apps/web
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.29-alpine AS runtime
# API_UPSTREAM : adresse de l'API (ex. http://api:8000 ou https://doxa-api.onrender.com)
# PORT : port d'écoute injecté dynamiquement par Railway / Render / Fly.io
ENV API_UPSTREAM=http://api:8000 PORT=8080
COPY deploy/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
