# Build from the repository root: the Rust DB crate embeds worker migrations.
FROM rust:bookworm AS build
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends pkg-config libssl-dev clang cmake && rm -rf /var/lib/apt/lists/*
COPY packages/server/ packages/server/
COPY packages/backend/migrations/ packages/backend/migrations/
COPY packages/backend/src/schema.sql packages/backend/src/schema.sql
WORKDIR /src/packages/server
RUN cargo build --locked --release -p swcore -p swctl

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl openssl libssl3 util-linux python3 && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 sharedworld && useradd --system --uid 10001 --gid sharedworld --home-dir /data sharedworld \
    && install -d -o sharedworld -g sharedworld -m 0700 /data
COPY --from=build /src/packages/server/target/release/swcore /usr/local/bin/swcore
COPY --from=build /src/packages/server/target/release/swctl /usr/local/bin/swctl
COPY --chmod=755 deploy/coolify/entrypoint.sh /usr/local/bin/sharedworld-entrypoint
COPY --chmod=755 deploy/coolify/local-storage-lock.sh /usr/local/bin/twp-local-storage-lock
COPY --chmod=755 deploy/coolify/local-start-locked.sh /usr/local/bin/twp-local-start-locked
RUN install -d -o root -g root -m 0755 /usr/local/lib/twp
COPY --chmod=644 scripts/operations/local_backup.py /usr/local/lib/twp/local_backup.py
RUN chmod 0755 /usr/local/lib/twp && chmod 0644 /usr/local/lib/twp/local_backup.py
WORKDIR /data
ENV SW_LISTEN=0.0.0.0:8787 SW_METRICS_LISTEN=127.0.0.1:9464 SW_DB_PATH=/data/twoweeksphase.db SW_FS_BLOB_ROOT=/data/blobs SW_LOG_JSON=true
USER sharedworld
RUN python3 -c "from pathlib import Path; [compile(p.read_bytes(), str(p), 'exec') for p in (Path('/usr/local/lib/twp') / name for name in ["local_backup.py"])]"
EXPOSE 8787
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD curl -fsS http://127.0.0.1:9464/healthz || exit 1
ENTRYPOINT ["/usr/local/bin/twp-local-storage-lock"]
