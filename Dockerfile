FROM alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6
WORKDIR /app
COPY docker/ docker/
COPY scripts/ scripts/
RUN sh docker/assemble-deps.sh
ENV HOME=/var/lib/py38deps-mirror \
    XDG_CONFIG_HOME=/var/lib/py38deps-mirror/config \
    XDG_RUNTIME_DIR=/var/lib/py38deps-mirror/runtime \
    XDG_CACHE_HOME=/var/lib/py38deps-mirror/cache \
    TMPDIR=/var/lib/py38deps-mirror/tmp \
    PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["curl", "-fsS", "--noproxy", "*", "http://127.0.0.1:8080/healthz"]
ENTRYPOINT ["/sbin/tini", "--", "/app/docker/docker-entrypoint.sh"]
