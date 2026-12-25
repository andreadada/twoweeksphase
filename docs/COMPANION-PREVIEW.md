# Companion preview: local evaluation

This branch is experimental. It does not install or launch Minecraft, Paper, Geyser or Floodgate; it is not a production or compatibility release. There is no native desktop installer yet. The local browser dashboard is the first Companion interface. Python 3.10+ standard library only; Node is required only for browser state tests. No account or infrastructure purchase is required for the synthetic demo.

## Start with the disconnected demo

From the repository root:

```sh
cd packages/companion
python -m twp_companion serve-demo
```

Open the loopback URL printed by the terminal on the same computer. Stop the process with Ctrl+C. The demo has fictional world revisions. Selecting two revisions changes the comparison; filtering history and changing pages do not modify any world. Do not share the capability URL. The service binds to loopback, not a LAN interface. It is not a remote web host.

For a static synthetic report instead:

```sh
python -m twp_companion demo --output demo.html
```

Open the HTML file locally. Keep all actual reports, caches, approvals, manifests and test data in a private directory outside the checkout. The synthetic report is not evidence of Minecraft compatibility.

## Connect to a disposable development server

Use an engine build containing the revision endpoint from this branch, with a new test data volume. Use an operator-trusted HTTPS origin (literal loopback HTTP is allowed for development). Authenticate through the supported engine login flow and use a session authorized for the test world. Enter the session only at the hidden prompt. Do not paste it in command arguments, screenshots, issue reports, environment variables or chat. Do not extract tokens from other applications.

```sh
python -m twp_companion serve --api https://YOUR-TEST-ENGINE
python -m twp_companion worlds --api https://YOUR-TEST-ENGINE
python -m twp_companion history --api https://YOUR-TEST-ENGINE --world WORLD
python -m twp_companion compare --api https://YOUR-TEST-ENGINE --world WORLD --before REV_A --after REV_B
```

Use actual world and revision identifiers returned by the authorized API. All requests are reads. The browser bridge keeps the engine session server-side, disables external asset loading and checks request origin/host. The application does not promise to protect against malicious software already running on your computer. Close the bridge after use; clear private exported reports when no longer needed. See [API contract](COMPANION-API.md).

## Paper artifact preparation (offline only)

The instance descriptor is a new experimental schema, separate from the existing world manifest. It includes a schema version, world/revision/parent IDs, pinned Paper runtime and Java major, plugin IDs/versions/dependencies, artifact SHA-256, byte length, source and license, and an explicit crossplay configuration. Use the actual digest and length for every locally reviewed artifact, never a placeholder to stage a real server.

The approval file is local: `{"schemaVersion":1,"approvedDigests":[]}`. Empty means nothing is approved. A hash checks bytes, not whether a plugin is safe. Only review artifacts from their official sources with appropriate permission and license. Never approve a JAR just because another host provided a digest. The tool does not fetch or execute JARs.

```sh
python -m twp_companion instance-plan --manifest instance.json --cache CACHE
python -m twp_companion cache-add --manifest instance.json --cache CACHE --digest SHA256 --file REVIEWED.jar
python -m twp_companion instance-stage --manifest instance.json --cache CACHE --approvals approvals.json --destination NEW_STAGE
python -m twp_companion instance-compare --before old-instance.json --after instance.json
```

Replace uppercase arguments with private local paths or validated identifiers. Use a fresh staging directory. A stage is not a runnable server and does not include world state. Reuse an unchanged cached artifact, reject corrupt bytes, do not overwrite existing data. An incomplete stage must not become a host instance. The launcher, process isolation, lease integration and recovery are separate future work.

## Plugin state and the local instance report

Start from an explicit state policy. Example (illustrative, not a plugin compatibility declaration):

```json
{
  "schemaVersion": 1,
  "worldId": "test-world",
  "entries": [
    {
      "pluginId": "example",
      "directory": "Example",
      "path": "config.yml",
      "kind": "configuration"
    }
  ]
}
```

Review actual policy and tool help before selecting files; the directory is a single folder name beneath the instance's plugins directory; the path is relative to that folder. Ensure the plugin ID matches the descriptor and the file is confined to the instance. Stop the disposable server and confirm it is offline. Never include credentials, keys, personal information, external database files, or live database journals. An inventory records metadata only; it is not a backup.

```sh
python -m twp_companion state-inventory --manifest instance.json --policy policy.json --instance-root INSTANCE --output state.json --confirm-reviewed-offline
python -m twp_companion state-compare --before old-state.json --after state.json
python -m twp_companion instance-dashboard --manifest instance.json --cache CACHE --approvals approvals.json --before-manifest old-instance.json --state-before old-state.json --state-after state.json --output instance-report.html
```

For a first report omit comparisons for which no earlier manifest or inventory exists. Use the same reviewed policy for both inventories. The report shows local cache and approval state, changes between pinned descriptors and inventory summaries. Actual network transfer rates and plugin runtime compatibility are unknown until separately measured.

## Development checks

From the repository root:

```sh
python -m unittest discover -s scripts/operations -p test_revision_diff.py
cd packages/companion
python -m unittest discover -s tests
node --check twp_companion/assets/app.js
node --test tests/browser.test.cjs
```

Run the engine unit and HTTP integration targets using the workspace's normal Cargo commands and the existing validation workflow. A successful synthetic test does not replace a real server or client session. Mobile acceptance is documented separately in [MOBILE-ACCEPTANCE.md](MOBILE-ACCEPTANCE.md).

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Demo cannot bind | Stop a previous local instance or check the local runtime; do not make it public. |
| Session rejected | Authenticate normally against the exact configured engine; never disable authentication. |
| World absent | Check membership with the owner; do not guess another user's identifiers. |
| Revision missing | Refresh history; deleted revisions cannot be compared. |
| Artifact missing or invalid | Obtain and review correct pinned bytes; do not skip verification. |
| Approval missing | Review provenance/license and approve only the exact intended digest. |
| Stage incomplete | Keep it isolated; investigate cause, use a fresh destination. |
| State inventory rejected | Stop the server, review allowlist and database consistency; do not include sensitive or unsupported files. |
| Mobile evidence incomplete | Record actual missing tests, not fabricated passes. |
