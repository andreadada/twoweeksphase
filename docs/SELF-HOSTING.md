# Development self-hosting

A self-hosted server stores synchronized world data on its own persistent filesystem. Minecraft runs on the active player's PC. The backend coordinates membership, host leases and snapshots; it is not a dedicated game server.

After the engine import and tests, build from the repository root with `docker build -t twoweeksphase:dev .`. Configure a fresh writable /data volume, public HTTPS URL and one instance of the SQLite backend. See deploy/coolify/compose.yaml. Do not reuse the existing SharedWorld volumes or overwrite live data. The internal provider identifier r2 is a temporary protocol compatibility alias for local filesystem, not an actual Cloudflare dependency.

Set the same trusted API URL on each client in the client settings. Empty URL defaults to http://127.0.0.1:8787. Use e4mc or a configured direct/VPN gameplay address independently of storage. No commercial relay authorization is implied. Test a disposable world, initial import, crash, final sync, host handoff and backup restore before playing with important worlds.

The production engine does not create Google Drive or S3 clients at bootstrap. External storage links are not mounted; the authenticated storage summary only accepts the current local wire value. The local database for a fresh deployment is `twoweeksphase.db`.

The local filesystem provider accepts only unlinked local bindings. Keep the blob directory on an operator-controlled persistent filesystem with no untrusted local writers or symlink descendants. Uploads use unique staging files and publish completed bytes; cancellation and errors clean temporary files. Use one backend instance per data volume. Test the actual storage filesystem and backup restoration before enabling real worlds.
