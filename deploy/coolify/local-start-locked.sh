#!/bin/sh
# Runs only in the public standalone image, after acquiring the volume lock.
set -eu
if [ -e /data/.twp-storage-maintenance ] || [ -L /data/.twp-storage-maintenance ]; then
    echo "Incomplete storage maintenance; inspect the volume before startup" >&2
    exit 1
fi
if [ -e /data/sharedworld.db ] || [ -L /data/sharedworld.db ]; then
    echo "Foreign SharedWorld/cloud volume; use a new standalone volume" >&2
    exit 1
fi
# Support only the documented container layout. Native binary users can
# choose their own paths but the bundled full backup cannot attest those.
[ "${SW_DB_PATH:-/data/twoweeksphase.db}" = /data/twoweeksphase.db ] || { echo "Unsupported standalone database path" >&2; exit 1; }
[ "${SW_FS_BLOB_ROOT:-/data/blobs}" = /data/blobs ] || { echo "Unsupported standalone blob path" >&2; exit 1; }
for name in twoweeksphase.db master.key signing.secret; do
    if [ -L "/data/$name" ] || { [ -e "/data/$name" ] && [ ! -f "/data/$name" ]; }; then
        echo "Unexpected data file: $name" >&2
        exit 1
    fi
done
if [ -L /data/blobs ] || { [ -e /data/blobs ] && [ ! -d /data/blobs ]; }; then
    echo "Unexpected blob directory" >&2
    exit 1
fi
if [ -e /data/twoweeksphase.db ]; then
    # Never silently mint a replacement key for an existing database.
    [ -s /data/master.key ] || { echo "Existing database has no master key; restore from backup" >&2; exit 1; }
    if [ -z "${SW_SIGNING_SECRET:-}" ]; then
        [ -s /data/signing.secret ] || { echo "Existing database has no signing secret; restore from backup" >&2; exit 1; }
    fi
fi
exec /usr/local/bin/sharedworld-entrypoint "$@"
