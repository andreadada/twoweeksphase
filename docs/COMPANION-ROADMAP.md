# Companion, cross-play and revision dashboard roadmap

Status: proposed / experimental, 2026-12-24. This is not a compatibility announcement or a release commitment. Current standalone beta acceptance in [BETA-CANDIDATE.md](BETA-CANDIDATE.md) and [SETUP.md](../SETUP.md) remains the first gate. No new paid infrastructure or commercial rollout is authorized by this roadmap.

## Product direction

A persistent shared Minecraft Java world that friends can take turns hosting on their own computers, without a permanently running game server. Two complementary runtime modes: retain the existing integrated modded Java server; add a separate, pinned Paper dedicated runtime for server-side plugins and vanilla Java/Bedrock clients. Desktop Companion (Windows first, Linux/macOS later) and a responsive authenticated web dashboard share concepts, not secrets. Mobile players must be able to join using their normal Minecraft Bedrock app: **iOS and Android are mandatory acceptance targets alongside Bedrock Windows and Java**. A native mobile Companion is not required; mobile hosting is out of scope. Do not equate mobile web login with game access.

## Competitive context (observed 2026-12-24)

| Alternative | Existing strength | Implication |
| --- | --- | --- |
| [SharedWorld](https://sharedworld.net/) (upstream) | Rotating player host, sync, restore/history, mod compatibility checks | Handoff and history are inherited concepts, not unique claims. Preserve MIT notices and upstream attribution. |
| [e4mc](https://e4mc.link/) | Simple Java LAN sharing with host-side mod | Keep easy Java joining; no claim that its TCP Java path transports Bedrock. |
| [Essential](https://essential.gg/en/wiki/start-hosting) | Friend invites, modded host worlds, polished social UX; host must be online | Match ease of use, not cosmetics or social platform breadth. |
| [Aternos](https://support.aternos.org/en/1023-create-a-free-minecraft-server) | Free on-demand hosting, [plugins](https://support.aternos.org/en/1051-install-plugins-minecraft-java-edition), [Geyser](https://support.aternos.org/en/1060-allow-bedrock-players-on-your-java-server-with-geyser) | Cross-play and plugins alone are not differentiators; focus on local host rotation and verified incremental instance state. |
| [Minecraft Realms](https://www.minecraft.net/en-us/realms) | Managed always-online service, Bedrock mobile/console convenience, separate Java and Bedrock offerings | Do not promise always-online availability when all hosts are offline. |
| [World Host](https://modrinth.com/project/world-host) | Java single-player hosting and join convenience | Keep onboarding low-friction. |

These are qualitative comparisons, not exhaustive feature or price audits. Validate with friends before making market claims. The product hypothesis is portable full server state plus cross-edition play and understandable revision changes, not a claim of being first.

## Architecture and mobile join

Existing reuse points: Fabric host bootstrap and lifecycle; realtime coordinator and single host lease; VerifiedPackCache, WorldScanCache, DownloadPlanApplier, SharedWorldPack, server sync_plan.rs and storage/manifest_doc.rs. The existing member manifest format is not an instance manifest and must not silently change. Keep storage provider-neutral (local self-hosted filesystem vs explicit private extension). Never depend on private managed R2 or cloud login for public engine use.

First spike: one pinned Java/Paper/Geyser/Floodgate version tuple, a disposable world, no production data, no paid gateway. Geyser translates Bedrock to Java; Floodgate authenticates Bedrock accounts without a second Java license. Prefer a dedicated Paper runtime over assuming Geyser works with the integrated server. Test LAN first, then a different network using an authorized, privacy-preserving transport. Check the exact release requirements: current [Geyser setup](https://geysermc.org/wiki/geyser/setup/) documents TCP signaling and UDP gameplay for NetherNet; the existing e4mc Java endpoint is not a proven Bedrock transport. HTTPS signaling and correct public endpoint are necessary for the chosen mode. Do not expose home IPs, admin ports or credentials in the dashboard or Discord. Do not ask testers to weaken device or network protections. No port or gateway purchases for this spike.

Three topology candidates: host-local Geyser (simple LAN baseline), compatible tunnel (evaluate TCP/UDP and privacy/cost), or optional stable-address gateway with world-to-current-lease routing. The coordinator is control plane, not an implemented gameplay relay. Gateway design must authenticate host registration and players, isolate worlds, expire stale endpoints and fail closed on lease loss. A handoff can require reconnecting; seamless live migration is not promised. If all hosts are offline, show world offline rather than a false join button.

Join UX: dashboard shows world status, edition, compatible version, approved host availability, address/port and platform-specific instructions for authorized members only. On iOS/Android/Windows Bedrock use the normal in-game server list and a supported add-server flow; do not require sideloading, a custom client, or Java ownership. Test exact OS and game versions. For Switch, PlayStation and Xbox, research official permitted connection options and platform/account restrictions separately; no bypass of parental controls, subscription requirements or platform restrictions. Console compatibility is explicitly not a release gate for the mobile milestone. Respect Microsoft multiplayer privacy settings and genuine game ownership.

Identity: derive authenticated Java UUID or verified Floodgate identity/XUID from trusted runtime data; use names only for display. Specify edition namespace, durable mapping, permissions/allowlist, inventory ownership, invite/revocation and migration. Never automatically merge Java and Bedrock identities by name or email. Keep Floodgate keys out of synced manifests; provision protected per-instance trust independently. No offline authentication fallback.

## Desktop Companion

Start with headless CLI and runtime adapter; GUI after handoff works. Consider Tauri/Rust after a small evaluation, not a committed dependency. One lifecycle API for acquire lease, verify revision, materialize isolated staging directory, launch pinned server, report readiness, heartbeat, stop/flush, upload immutable revision, compare-and-swap publish, release. Existing integrated runtime stays unchanged. Paper runs as an isolated unprivileged process; no arbitrary shell commands or plugin execution with access to user files. Track exact Minecraft version, Paper build, supported Java version, plugin dependencies, resource packs, host resources and EULA acknowledgement. Download binaries from verified official sources with license review; no bundled proprietary game binaries. No auto-update while running. Abort and recover on a lost lease, crash, incomplete upload, disk full or checksum failure; never overwrite pending unsynced local data.

GUI tabs: Worlds (join/host/stop, members, edition and runtime), Changes (revision timeline and diff), Plugins (approved catalog, dependencies, pin/update/remove), Sync (progress, cache hits, bytes actually transferred and errors), Settings (local resource limits and network diagnostics). Read-only view and reversible confirmation first. Windows first; evaluate Linux/macOS packaging, accessibility and signing before distribution. No installer or native app exists yet.

## Full-instance synchronization

Git-inspired content addressing, not Git storage or concurrent merge of Minecraft regions. Proposed new, versioned instance descriptor binds world ID, revision, parent, runtime type/version/build, approved plugin IDs/version/hash/source/license, config manifest, plugin-state manifest and existing world manifest. The same authoritative revision binds all state; a host must not start a mixed revision.

| State | Policy |
| --- | --- |
| Java worlds, dimensions, region and player files | Reuse current world sync and validated deltas; test Paper layout/import on a copy. |
| JARs and immutable resource packs | SHA-256 verified file-level cache; download changed whole archives initially. Cache by digest, never mutable shared copies or executable-by-default downloads. |
| Config and plugin data | Explicit plugin adapter allowlist; sync changed files and deletion semantics; do not assume all data belongs in plugins/. |
| SQLite and other embedded DBs | Snapshot after clean stop or supported consistent backup; include required journals only according to DB semantics; never copy live DB blindly. |
| External DB, host-local network settings, credentials | Not portable by default; refuse unsupported plugins or require separately managed configuration. |
| Logs, temp, caches, personal paths, secrets and private keys | Excluded; redact metadata; no raw config text in public logs or web diffs. |

Retain existing lease/fencing, stale-parent rejection, immutable blobs, quotas and recovery semantics. Upload missing content, validate size/hash and complete manifests, atomically publish one revision, then release host lease. Rollback creates a new revision with an explicit parent; do not delete history. Handle removals, renames as remove/add, case collisions, symlinks, traversal, oversized archives, corrupt cache, crash and cross-platform path semantics. No arbitrary extraction or shared hardlinks for mutable data. Use bounded caches/retention with pins for active or recoverable revisions. Record real transfer bytes separately from logical changed bytes; initial full download and cache misses still cost bandwidth. No multi-writer merge.

Plugin trust is essential: a hash proves integrity, not trust. Start with a reviewed catalog (candidate EssentialsX, LuckPerms, WorldEdit, CoreProtect, Geyser/Floodgate). Require owner approval AND host consent to changed executable artifacts; verify origin, license, signature where supported, pinned dependencies and hash. Plugin configuration may itself contain sensitive data. Test isolation of host files and credentials and restrict process network/filesystem permissions. See [Paper plugin guidance](https://docs.papermc.io/paper/adding-plugins/) and [update guidance](https://docs.papermc.io/paper/updating/).

## Revision dashboard

Shared concepts for desktop and responsive web (the private managed website is a separate consumer; public engine remains usable independently). World overview: current revision, host/lease status, players, runtime, editions, last successful sync, pending recovery and storage limits. Timeline: immutable revision ID, parent, author/host identity visible only to authorized members, server timestamp, result/status and source of change. Compare any two authorized revisions of the same world: counts and logical bytes added/removed/modified, optional safe category summaries (world/region, config, plugin, plugin-state), plugin version changes once instance manifests exist, cache hit and actual transfer metrics only when measured. Details by path are opt-in and sanitized; do not expose credentials, file contents, storage keys, private filesystem paths or download URLs. Do not claim semantic block diffs, renames or plugin changes from hash-only manifests. Show empty/missing/unauthorized states distinctly. Paginate details, bound comparisons and rate-limit.

First implementation: offline metadata comparison of existing v1 members-only documents in [revision_diff.py](../scripts/operations/revision_diff.py), not an API or UI. Default aggregate counts only; no file content, downloads, writes, credentials or automatic plugin installs. Since documents carry no world ID or revision ID, the operator must supply two documents from the same authorized world; future server endpoint derives both from membership-scoped revisions and verifies identity. Next: server read-only endpoint after access checks; typed response; tests for nonmember, wrong world, stale/removed revisions and no secret leaks; desktop and web consuming that endpoint; separate audited restore operation requiring owner, current revision and idle/leased state. Never add write operations to the diff endpoint.

## Milestones / acceptance

- M0: existing closed beta with two friends, different networks, host handoff, real restored world and crash recovery. Record exact candidate SHA and versions.
- M1: disposable pinned Paper/Geyser/Floodgate proof; real Java plus Bedrock Windows, Android and iOS clients concurrently on one world, first LAN then independent networks (including mobile data if available). Verify login, gameplay, chat, inventory, reconnect, rejection of nonmembers and stable identity. iOS and Android are required, not optional. Record transport, OS/game builds and known limitations; no production exposure.
- M2: revision dashboard read-only vertical slice. Synthetic metadata comparison, then authorized actual same-world comparisons. Verify deterministic added/removed/modified counts, invalid input handling, privacy and cross-world denial.
- M3: Paper runtime adapter with existing lease and recovery. Two desktop hosts, repeat handoff with Java and each mobile client reconnecting, no duplicate host, stale host cannot publish.
- M4: approved plugin/config/state sync and local cache; verify first install, unchanged JAR reused (zero JAR payload), version update, changed config, removal, consistent local DB, recovery and rollback. Record actual bytes and timing. Reject unsupported and malicious manifests before execution.
- M5: desktop Companion GUI, responsive revision dashboard, mobile join UX and documented troubleshooting. No paid gateway until measured demand and explicit cost approval.
- M6: optional console research and stable gateway evaluation; not a blocker for mobile clients. Commercial work remains deferred.

Acceptance evidence belongs in a test matrix: date, SHA, runtime and client versions, topology, test ID, pass/fail, sanitized reproduction, expected/observed data and follow-up. No real gameplay evidence exists for the proposed features yet. Keep the existing 13-lane build matrix independent of new compatibility claims.

## Community and budget

See [COMMUNITY.md](COMMUNITY.md) for private Discord beta, feedback and release communication. Start with friends, no public invite or bot integration by default. Budget for new purchases: zero unless explicitly approved; software can be free while bandwidth, disk, gateway, account limits and electricity still have costs. Preserve self-hosted MIT distribution and independent Minecraft EULA/Usage Guidelines; no paywall or managed-account requirement in the public engine. Do not activate real billing or ad delivery.
