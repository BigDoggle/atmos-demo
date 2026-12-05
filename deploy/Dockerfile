FROM node:24-bookworm-slim AS build
WORKDIR /work
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM caddy:2-alpine
LABEL org.opencontainers.image.source="https://github.com/BigDoggle/atmos-demo"
COPY deploy/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /work/dist /srv
RUN mv /srv/index.html /etc/caddy/workbench.html
COPY --chmod=755 deploy/start-gateway.sh /usr/local/bin/start-gateway
ENTRYPOINT ["/usr/local/bin/start-gateway"]
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
