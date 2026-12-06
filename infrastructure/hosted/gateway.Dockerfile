FROM node:24.19.0-bookworm-slim@sha256:a9f5f7c91a432850b2a8a7797adf5eadb6c733ceed61167806cee7ea7fbc29df AS node-base
WORKDIR /app/apps/web

FROM node-base AS v1-build
COPY --from=v1repo /apps/web/package.json /apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=v1repo /apps/web/ ./
COPY --from=v1repo /contracts/ /app/contracts/
RUN SCOREKEEPER_WEB_BASE=/travellingscorekeeper/ VITE_SCOREKEEPER_AUTH=tailscale VITE_SCOREKEEPER_BASEMAP=openfreemap npm run build

FROM node-base AS v2-build
COPY --from=v2repo /apps/web/package.json /apps/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=v2repo /apps/web/ ./
COPY --from=v2repo /contracts/ /app/contracts/
RUN SCOREKEEPER_WEB_BASE=/travellingscorekeeper/v2/ VITE_SCOREKEEPER_AUTH=tailscale VITE_SCOREKEEPER_BASEMAP=openfreemap npm run build

FROM nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3
RUN rm /etc/nginx/conf.d/default.conf
COPY gateway.conf /etc/nginx/conf.d/scorekeeper.conf
COPY --from=v1-build /app/apps/web/dist/ /usr/share/nginx/html/travellingscorekeeper/
COPY --from=v2-build /app/apps/web/dist/ /usr/share/nginx/html/travellingscorekeeper/v2/
RUN chmod -R a+rX /usr/share/nginx/html/travellingscorekeeper
