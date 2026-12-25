# Standalone release status

| Area | In the repository | Still to verify or complete |
|---|---|---|
| Standalone installation | MIT mod, Rust backend, local storage, Docker and Coolify, operator-supplied backend URL | Fresh installation with two clients on different networks and a trusted HTTPS origin |
| Synchronization and recovery | Initial import, incremental sync, single host lease, stale host rejection and local recovery markers. Unreadable markers stop host startup, and pending markers block export and background downloads. Recovery verifies actual file bytes before replacing or publishing a local copy. | Real handoff, inventory and world changes, interrupted upload, network loss and reconnection |
| Backup and recovery | Offline SQLite, keys and blob backup with a volume lock, verification and isolated restore | Load and play a restored world in Minecraft |
| Compatibility | Version 0.5.7; GitHub Actions builds and checks production JARs for 13 Fabric, Forge and NeoForge targets | Generate an opt-in beta bundle and record actual Minecraft runtime coverage per target |
| Source separation | Local storage provider in production; external providers isolated in the explicitly enabled legacy test harness | Review remaining legacy code and provider wire identifier before removing them; coordinate changes with the private engine consumer |

Baseline: commit `3afee1a` passed the 16 regular checks in [GitHub Actions](https://github.com/andreadada/twoweeksphase/actions/runs/49429567419). The optional artifact job was skipped. Use the exact test revision when building a candidate and record gameplay evidence separately from CI results.

The priority for the closed beta is one proven loader and Minecraft version with a restored, playable world. Follow [SETUP.md](SETUP.md) and [docs/BETA-CANDIDATE.md](docs/BETA-CANDIDATE.md). The broader runtime matrix and public distribution follow that pilot.

## Post-baseline research and development

The existing closed Java beta remains the first gate. See [Companion and cross-play roadmap](docs/COMPANION-ROADMAP.md) for mandatory Android/iOS Bedrock client acceptance, Paper runtime and plugin state sync, revision dashboard, and desktop Companion. Console support is research only. See [community plan](docs/COMMUNITY.md). Initial offline manifest comparison: `python3 scripts/operations/revision_diff.py BEFORE.json AFTER.json` (same authorized world; logical bytes only). Test with `python3 -m unittest discover -s scripts/operations -p test_revision_diff.py`. No new runtime or public compatibility is claimed.

### Experimental Companion implementation

| Implemented in this branch | Not yet verified or implemented |
| --- | --- |
| Membership-scoped revision comparison API and local interactive dashboard | CI, real-world validation and private website integration |
| Pinned Paper descriptor, verified local artifact cache and fresh staging | Runtime process, lease handoff and remote instance publication |
| Reviewed offline plugin state inventories, diff and report | Portable state transfer and consistent restore adapters |
| Mobile test-evidence validator and required 8-case matrix | Actual iOS, Android, Windows Bedrock and Java mixed gameplay |

See [preview instructions](docs/COMPANION-PREVIEW.md). Do not advertise compatibility on the basis of fixture tests.
