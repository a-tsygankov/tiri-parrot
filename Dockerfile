# Tiri control app, SIMULATION ONLY. Multi-stage: build the TypeScript UI, then
# run the stdlib Python server. No robot contact; see docs/DEPLOY-HA.md.
FROM node:22-alpine AS ui
# Build id (git commit) stamped into the UI and reported by the server; the build
# context has no .git. Pass --build-arg TIRI_BUILD=$(git rev-parse --short=12 HEAD).
ARG TIRI_BUILD=dev
WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/tsconfig.json ui/tsconfig.sw.json ./
COPY ui/src ./src
COPY ui/sw ./sw
COPY ui/tools/stamp.mjs ./tools/stamp.mjs
RUN TIRI_BUILD="$TIRI_BUILD" npm run build

FROM python:3.13-slim
ARG TIRI_BUILD=dev
RUN useradd --system --create-home --uid 10001 tiri \
 && mkdir -p /data && chown tiri:tiri /data
WORKDIR /app
COPY tiri_parrot ./tiri_parrot
COPY ui/index.html ui/styles.css ui/manifest.webmanifest ./ui/
COPY ui/icons ./ui/icons
COPY --from=ui /ui/dist ./ui/dist
ENV TIRI_HOST=0.0.0.0 \
    TIRI_PORT=8765 \
    TIRI_TOKEN_FILE=/data/token \
    TIRI_LOG_DIR=/data/sessions \
    TIRI_UI_DIR=/app/ui \
    TIRI_VIDEO=demo \
    TIRI_BUILD=$TIRI_BUILD \
    PYTHONUNBUFFERED=1
USER tiri
EXPOSE 8765
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ['TIRI_PORT'], timeout=2)"
STOPSIGNAL SIGTERM
CMD ["python", "-m", "tiri_parrot.control_server"]
