# Paper transfer pilot (experimental, self-hosted only)

This development branch adds a bounded **state transfer protocol**, not a new game transport. It never sets a game host live, advertises a join address, accepts Bedrock connections, or enables the managed production service.

## Architecture

- Existing integrated Java worlds and routes remain separate. Paper workspaces are hidden from the integrated world list; old gameplay/upload/download routes refuse a Paper workspace.
- The existing membership database authorizes reads. The existing coordinator supplies the single startup lease, epoch and token for writes; no competing lease system is introduced.
- A canonical portable manifest commits to the server build, plugin artifact digests, reviewed state policy, parent and complete file list. Files are split into 4 MiB SHA-256 chunks. Object bytes and entire reconstructed file hashes are checked before publication.
- Publication and HEAD comparison are transactional. A stale parent, incomplete candidate, invalid hash or former host cannot advance HEAD. Uncommitted objects are not readable through published revisions.
- The local directory store and offline exchange remain available independently. Imports do not advance local HEAD. Fresh staging restores files and approved executable artifacts without linking mutable state into the immutable store.

## Pilot boundaries

The optional API switch is `SW_EXPERIMENTAL_PAPER_TRANSFER`. It defaults to false. Use a disposable self-hosted development database, never a production database. The pilot stores bounded state objects in SQLite: maximum 128 MiB of unique object bytes per workspace, 512 MiB total, eight workspaces, 64 retained revisions per workspace; a revision can contain at most 5,000 files, 8,192 references, and a 2 MiB canonical manifest. There is no automatic garbage collection of abandoned uploads yet, no object storage integration, no production retention or billing policy.

The server and plugin JAR files **are not uploaded**. Only approved state and pinned artifact metadata are exchanged. Each receiving host supplies independently reviewed, digest-matching artifacts in its local cache. Configuration and data must be explicitly reviewed; names alone cannot reliably detect secrets. Do not use personal player data or live production backups in this pilot.

## Companion commands

Run from the repository's `packages/companion` directory. Python 3.10+ and a legitimate authorized engine session are needed. The client prompts for the session securely; it does not put tokens in URLs or CLI arguments. Use HTTPS or a literal loopback development origin.

- `python -m twp_companion paper-worlds --api API`
- `python -m twp_companion paper-create --api API --name NAME`
- `python -m twp_companion paper-history --api API --world WORLD`
- `python -m twp_companion revision-capture --store STORE --world WORLD --manifest DESCRIPTOR --policy POLICY --instance-root OFFLINE_INSTANCE --confirm-reviewed-offline`
- For a subsequent revision, provide the existing parent manifest digest with `--parent` and matching parent revision ID in the descriptor.
- `python -m twp_companion revision-verify --store STORE --world WORLD --manifest-id ID`
- `python -m twp_companion paper-push --api API --store STORE --world WORLD --manifest-id ID --approved-policy POLICY_DIGEST --confirm-reviewed-transfer`
- `python -m twp_companion paper-pull --api API --store RECEIVER_STORE --world WORLD --approved-policy POLICY_DIGEST`
- Use `revision-publish` with the exact expected local HEAD (or `none`) to advance the local store independently.
- Use `revision-stage` with a separate approved artifact cache, approval file, policy digest and a fresh destination to materialize state.

If a transfer is interrupted, inspect the remote history/head before retrying. Do not force a stale parent. Reused object bytes and transferred object bytes exclude metadata and HTTP overhead.

## Runtime smoke

The `runtime-smoke` command requires an independently reviewed, locally installed image pinned by digest, local artifact approvals, explicit Minecraft EULA acknowledgement and a freshly staged revision. It uses a network-disabled container with bounded resources, no ports, no host network and no privileged mode. Startup and graceful shutdown must both be observed. An unresolved sibling runtime marker blocks capture. This does not start a multiplayer service or verify gameplay.

## Acceptance status

Synthetic and HTTP tests are not proof that a real Paper server or a Bedrock client can join. Before integrating multiplayer, validate the actual Paper/Java build and clean save, then design a supported authenticated game route, correct Java/Bedrock identity handling, host fencing at runtime, reconnection after host changes and recovery. Windows, iOS and Android must be separately exercised on real clients, including network transitions and interrupted saves. Never turn off online authentication or share Floodgate keys/session tokens. Console support is a separate platform-specific investigation.

Future milestones: move payloads to bounded durable blob storage, real gameplay lifecycle tied to lease, authorized plugin distribution with provenance, crossplay integration tests, GUI installer and private web integration. Keep the existing Java beta independently releasable.
