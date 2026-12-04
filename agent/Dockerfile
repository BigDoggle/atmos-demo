FROM node:24-bookworm-slim
LABEL org.opencontainers.image.source="https://github.com/BigDoggle/atmos-demo"
ENV NODE_ENV=production PI_CODING_AGENT_DIR=/data/pi
WORKDIR /app
COPY package*.json ./
RUN npm ci --omit=dev --no-audit --no-fund && install -d -o node -g node /data/pi /data/sessions
COPY *.mjs ./
USER node
CMD ["node", "server.mjs"]
