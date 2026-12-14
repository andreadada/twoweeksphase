#!/bin/bash
# Test the actual standalone image, real SQLite migrations and full restore.
# All volumes are newly generated and deleted after the test.
set -euo pipefail
image="${1:-twoweeksphase:ci}"
name="twp-local-ci-$$"
data="$name-data"
backups="$name-backups"
restored="$name-restored"
server="$name-server"
recovered="$name-recovered"
broken="$name-broken"
cleanup() {
  docker rm -f "$server" "$recovered" >/dev/null 2>&1 || true
  docker volume rm "$data" "$backups" "$restored" "$broken" >/dev/null 2>&1 || true
}
trap cleanup EXIT
for v in "$data" "$backups" "$restored" "$broken"; do docker volume create "$v" >/dev/null; done
# Docker named volumes mounted on nonimage directories initially belong to
# root. Set only these disposable test mount owners.
docker run --rm --user 0 --entrypoint sh -v "$backups:/backup" -v "$restored:/restore" "$image" \
  -c 'chown 10001:10001 /backup /restore; chmod 700 /backup /restore'
wait_for() {
  for i in $(seq 1 40); do
    if docker exec "$1" curl -fsS http://127.0.0.1:9464/healthz >/dev/null 2>&1; then return; fi
    if [ "$(docker inspect --format '{{.State.Running}}' "$1")" != true ]; then break; fi
    sleep 2
  done
  echo "Standalone backend failed readiness" >&2
  exit 1
}
start() {
  docker run -d --name "$1" -v "$2" \
    -e SW_PUBLIC_BASE_URL=https://staging.example "$image" >/dev/null
  wait_for "$1"
}
start "$server" "$data:/data"
if docker run --rm -v "$data:/data" -e SW_PUBLIC_BASE_URL=https://staging.example "$image" --help >/dev/null 2>&1; then
  echo "Exclusive volume lock failed" >&2
  exit 1
fi
backup() {
  docker run --rm --entrypoint python3 -v "$data:/data" -v "$backups:/backup" "$image" \
    /usr/local/lib/twp/local_backup.py backup /data "/backup/$1"
}
if backup running; then echo "Backup accepted a running server" >&2; exit 1; fi
docker exec "$server" sh -c 'mkdir -p /data/blobs/ci; printf test-object >/data/blobs/ci/object; printf text/plain >/data/blobs/ci/object.ctype'
docker stop "$server" >/dev/null
docker rm "$server" >/dev/null
backup snapshot
docker run --rm --entrypoint python3 -v "$backups:/backup:ro" "$image" \
  /usr/local/lib/twp/local_backup.py verify /backup/snapshot
docker run --rm --entrypoint python3 -v "$backups:/backup:ro" -v "$restored:/restore" "$image" \
  /usr/local/lib/twp/local_backup.py restore /backup/snapshot /restore/data
# Use a subdirectory of the restored named volume as /data; Docker supports
# volume-subpath on the CI runner. The directory exists after restore.
docker run -d --name "$recovered" --mount "type=volume,source=$restored,target=/data,volume-subpath=data" \
  -e SW_PUBLIC_BASE_URL=https://staging.example "$image" >/dev/null
wait_for "$recovered"
test "$(docker exec "$recovered" cat /data/blobs/ci/object)" = test-object
test "$(docker exec "$recovered" curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/worlds)" = 401
# An existing database with a missing master key must not silently get one.
docker run --rm --entrypoint sh -v "$broken:/data" "$image" -c 'touch /data/twoweeksphase.db'
if docker run --rm -v "$broken:/data" -e SW_PUBLIC_BASE_URL=https://staging.example "$image" --help >/dev/null 2>&1; then
  echo "Missing key did not prevent startup" >&2
  exit 1
fi
echo "Standalone real-image startup, fencing, backup and isolated restore passed."
