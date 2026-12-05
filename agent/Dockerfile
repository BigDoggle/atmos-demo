FROM node:24-bookworm-slim
LABEL org.opencontainers.image.source="https://github.com/BigDoggle/atmos-demo"
ENV NODE_ENV=production PI_CODING_AGENT_DIR=/data/pi
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/* && install -d -o node -g node /sandbox-ipc
COPY package*.json ./
# 重建时复用经 lockfile 校验的包，免于每次从注册中心下载相同的运行时。
RUN --mount=type=cache,id=atmos-agent-npm,target=/root/.npm \
    npm ci --prefer-offline --omit=dev --no-audit --no-fund && install -d -o node -g node /data/pi /data/sessions
COPY *.mjs ./
USER node
CMD ["node", "server.mjs"]
