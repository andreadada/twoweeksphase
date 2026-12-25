# Paper state protocol: next integration boundary

This is a design document. The branch implements descriptor validation, local cache/staging, approved offline state inventory, comparisons and reports. It does not yet publish full-instance revisions, launch Paper or provide handoff for that runtime.

## Source of truth

Retain the existing engine world/lease authorization, immutable objects and current-revision compare-and-swap. Extend with a distinct versioned instance descriptor, never silently reinterpret existing v1 member manifests. A published full-instance revision binds the world snapshot, plugin artifacts, config/state inventories and runtime build together. Only the current fenced host may commit. A host must not start a mix of old and new revisions.

## Lifecycle proposal

| Phase | Durable fact / required check |
| --- | --- |
| Prepare | Approved descriptor, current revision and authorized host; sufficient resources. |
| Acquire | Single valid lease with a fencing identity. |
| Materialize | Verify all required immutable blobs, separate mutable working copy, no path escapes. |
| Start | Reviewed runtime in an isolated unprivileged process; readiness verified. |
| Run | Lease heartbeat, authenticated member mapping; no new arbitrary executable artifacts. |
| Stop | Stop admission, flush supported plugin state and world saves, wait for consistent shutdown. |
| Upload | Upload missing verified content; preserve previous complete revision. |
| Publish | Validate complete manifest and compare expected parent/lease atomically. |
| Release | Release only after successful commit, or enter explicit recovery. |

No multiwriter merge, no automatic execution of downloaded JARs and no reuse of shared hard links for writable state. A crash or expired lease must never turn a partial local directory into an authoritative revision.

## State classification

Plugin adapters must define portable files explicitly. Configs and plugin data may contain sensitive fields even with safe names; review contents locally before approving an adapter. Exclude credentials, keys, logs, transient state and host-specific paths. SQLite requires a cleanly closed consistent database or an adapter-specific supported backup. Reject live WAL/SHM/journal sidecars in the preview. External databases and unknown plugin storage are unsupported until an explicit reviewed adapter exists.

Inventory comparisons show observed metadata only. They are not recovery guarantees. A future uploader must verify the same bytes actually uploaded, and use immutable blob identifiers, length quotas, and complete manifests. A future restore must materialize into a fresh location, verify all bytes, and never overwrite pending unsynchronized data. Test deletions and renames as remove/add, case collisions, symlinks, invalid paths, interrupted copies, full disk, and stale parent.

## Cache

Use SHA-256 and exact length for reviewed artifact identity. Store immutable content separately from stage directories. Require host consent for executable changes, verify integrity at use time, and retain an explicit incomplete marker until the stage is complete. A changed artifact version is not a safe update merely because its hash is valid. Initial implementation uses file-level JAR reuse; byte-level archive delta compression is not implemented. Track actual payload bytes separately from logical sizes before making savings claims.

## Remaining integration tasks

- A durable runtime adapter and lease coordinator integration, including start/stop/heartbeat/readiness and local recovery.
- An authenticated instance manifest and versioned publishing transaction.
- Reviewed plugin catalog and host-local security boundary; license and provenance decisions.
- Portable config/state blob materialization and supported database backup adapters.
- An authenticated cross-edition join transport and verified Java/Bedrock identity mapping.
- Actual two-computer handoff and mobile tests; existing Java path remains unchanged.
- GUI packaging and signing after this lifecycle is proven, rather than bundling an unreviewed launcher.
