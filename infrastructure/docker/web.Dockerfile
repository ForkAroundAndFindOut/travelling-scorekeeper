FROM node:24.19.0-bookworm-slim@sha256:a9f5f7c91a432850b2a8a7797adf5eadb6c733ceed61167806cee7ea7fbc29df

WORKDIR /app/apps/web
COPY --chown=node:node apps/web/package.json apps/web/package-lock.json ./
RUN chown node:node /app/apps/web
USER node
RUN npm ci --no-audit --no-fund

COPY --chown=node:node apps/web ./
COPY --chown=node:node contracts /app/contracts

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173", "--strictPort"]
