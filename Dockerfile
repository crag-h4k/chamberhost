FROM node:24.21.0-trixie-slim@sha256:8ec5d7557396cfe32d21c3f9c13072355ceab22b584578ca4bb28af31120cffe

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates bash git openssh-client ripgrep less bzip2 python3 make g++ \
    && rm -rf /var/lib/apt/lists/*

ARG OPENCHAMBER=2.10.2
ARG OPENCODE=2.6.1
RUN npm install --global --engine-strict --no-audit --no-fund \
    "@openchamber/web@$OPENCHAMBER" "@opencode/cli@$OPENCODE" \
    && test "$(node -p "require('/usr/local/lib/node_modules/@openchamber/web/package.json').version")" = "$OPENCHAMBER" \
    && test "$(opencode2 --version)" = "opencode v$OPENCODE" \
    && npm cache clean --force

ARG OWNER_UID=1000
ARG OWNER_GID=1000
RUN if [ "$OWNER_GID" != 1000 ]; then groupmod -o -g "$OWNER_GID" node; fi \
    && if [ "$OWNER_UID" != 1000 ]; then usermod -u "$OWNER_UID" node; fi
COPY --chmod=755 runtime/chamber-start runtime/chamber-attach runtime/host-shell /usr/local/bin/
ENV HOME=/home/node LANG=C.UTF-8 NODE_ENV=production SHELL=/bin/bash \
    OPENCHAMBER_DATA_DIR=/home/node/.config/openchamber \
    OPENCHAMBER_RELAY_HOST=off OPENCODE_BINARY=/usr/local/bin/opencode2 \
    OPENCHAMBER_OPENCODE_HOSTNAME=127.0.0.1 OPENCODE_PORT=4096
USER node
WORKDIR /workspace
ENTRYPOINT ["chamber-start"]
CMD ["openchamber", "serve", "--foreground", "--host", "0.0.0.0", "--port", "3001"]
