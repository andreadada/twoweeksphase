# Development self-hosting

A self-hosted server stores synchronized world data on its own persistent filesystem. Minecraft runs on the active player's PC. The backend coordinates membership, host leases and snapshots; it is not a dedicated game server.

After the engine import and tests, build from the repository root with `docker build -t twoweeksphase:dev .`. Configure a fresh writable /data volume, public HTTPS URL and one instance of the SQLite backend. See deploy/coolify/compose.yaml. Do not reuse the existing SharedWorld volumes or overwrite live data. The internal provider identifier r2 is a temporary protocol compatibility alias for local filesystem, not an actual Cloudflare dependency.

Set the same trusted API URL on each client in the client settings. Empty URL defaults to http://127.0.0.1:8787. Use e4mc or a configured direct/VPN gameplay address independently of storage. No commercial relay authorization is implied. Test a disposable world, initial import, crash, final sync, host handoff and backup restore before playing with important worlds.

The production engine does not create Google Drive or S3 clients at bootstrap. External storage links are not mounted; the authenticated storage summary only accepts the current local wire value. The local database for a fresh deployment is `twoweeksphase.db`.

The local filesystem provider accepts only unlinked local bindings. Keep the blob directory on an operator-controlled persistent filesystem with no untrusted local writers or symlink descendants. Uploads use unique staging files and publish completed bytes; cancellation and errors clean temporary files. Use one backend instance per data volume. Test the actual storage filesystem and backup restoration before enabling real worlds.

## Full offline backup and restore

The standalone Docker image now uses an exclusive data-volume lock. Stop
Minecraft hosting cleanly and stop the backend before taking a full backup.
Do not delete the lock file. The tool refuses a running backend, a legacy
volume without a lock, or a managed R2 database. Run it as the data-directory
owner (UID 10001 in the image), with a separate private writable backup mount.

From the host, using the actual named volumes and a locally built image:

```sh
docker run --rm --entrypoint python3 \
  -v twoweeksphase-data:/data \
  -v /path/to/private-backups:/backups \
  twoweeksphase:dev /usr/local/lib/twp/local_backup.py backup /data /backups/snapshot-001

docker run --rm --entrypoint python3 \
  -v /path/to/private-backups:/backups:ro \
  twoweeksphase:dev /usr/local/lib/twp/local_backup.py verify /backups/snapshot-001
```

Restore to a **new directory** on an isolated writable mount, never on a live
or already populated volume. After verifying the result, mount that exact
restored directory as /data in a new backend. Preserve UID/GID and permissions.

```sh
docker run --rm --entrypoint python3 \
  -v /path/to/private-backups:/backups:ro \
  -v /path/to/isolated-restore-parent:/restore \
  twoweeksphase:dev /usr/local/lib/twp/local_backup.py restore /backups/snapshot-001 /restore/data
```

The backup includes the sealed SQLite database, on-disk master/signing keys,
and every complete blob and content-type sidecar. Incomplete staging files are
excluded and counted. SHA-256, SQLite integrity/foreign keys and SQL-visible
blob references are verified before reporting success. This is not a
Minecraft codec/reconstruction test; restore a disposable world and verify
it with two actual clients. Backups contain private credentials and worlds:
keep the destination encrypted, access-restricted and separately retained.

The default persistent signing-secret file is required. If the deployment
injects an external signing secret, preserve that secret separately and do
not treat an on-disk old secret as the active one. This tool is for the default
standalone layout only; the private managed R2 edition has its own procedure.

The standalone Docker wrapper deliberately fixes the database and blob paths to `/data/twoweeksphase.db` and `/data/blobs`. It rejects foreign volumes, unexpected symlinks, maintenance fences and missing keys on an existing database. The dedicated CI Docker job checks a fresh image, exclusive lock, real migrated SQLite backup and restored server readiness; it does not simulate Minecraft gameplay.

The client validates an import source before resetting the managed working copy, rejects overlapping saves and symbolic links, excludes local-only databases, and releases the seed lease even if initialization or cancellation fails. Recovery records use unique durable staging files and retain invalid markers for diagnostics. Artifact builds verify member hashes while streaming; same-size content changes abort publication. The HTTP regression suite checks concurrent takeover, stale epoch/token requests and persistent unclean-release warnings after reopening SQLite. These tests complement, but do not replace, real modded two-client sessions.

Host startup stops if the local changes marker cannot be read. Export and background downloads preserve any managed working copy with a pending marker. A successful host recovery publish clears the marker before downloading the published snapshot. See [the acceptance guide](../SETUP.md) for keeping and recovering the local copy.
