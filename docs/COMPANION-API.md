# Revision comparison API (experimental)

The public Rust engine provides a read-only comparison:

`GET /worlds/{worldId}/snapshots/compare/{beforeId}/{afterId}`

Both revisions must be retained for the same world. The requester must be an active member of that world, using the existing authenticated engine session. There is no separate Companion account, payment, storage provider or managed-cloud dependency. Revalidate membership after loading the manifests. The result is not cached by HTTP intermediaries. No restore or delete operation is exposed here.

## Semantics

Compare logical member file identities and metadata; a file with the same path and digest is unchanged, even if it is packed differently. Added/removed/modified counts and byte totals refer to logical file lengths, not compressed or transferred bytes. Categories are directory heuristics rather than plugin/runtime attestation. Do not claim semantic block diffs, renames, actual transfer savings or plugin compatibility from this endpoint.

The typed response is defined in [revision.rs](../packages/server/crates/sw-contracts/src/revision.rs). Consume only its aggregate fields; never pass raw manifests, storage keys, private filesystem paths, credentials or signed download URLs to the browser. The service limits manifest size and concurrent comparisons and rejects malformed/duplicate metadata and numeric overflow. The local Companion bridge also validates response shape and requested identifiers before display.

## Expected failure cases

- Invalid input: reject rather than normalize ambiguous paths or identifiers.
- Missing or invalid session: authenticate using the ordinary engine flow.
- Nonmember/revoked member/wrong world: deny access without leaking another world's files.
- Missing/deleted revision: refresh the list; do not silently compare against latest.
- Oversized or invalid stored manifest: fail the comparison without exposing provider internals.
- Busy comparison pool: retry manually after the current request completes; do not spawn unbounded polls.

The implementation and route tests include actual stored synthetic packs and membership boundaries. These tests are not gameplay, load-testing or production verification. Run them in the branch validation workflow.

## Client and privacy boundary

The browser dashboard is a local read-only bridge, not an internet-facing server. Only loopback binding is supported. It serves bundled assets, checks the host and origin, and uses an unguessable local capability URL. The engine token is entered through a hidden terminal prompt, stays outside browser assets and is not placed in URLs or exported reports. HTTPS with normal certificate validation is required for non-loopback engine origins. External redirects and unexpected response bodies are rejected.

A future private website integration should reuse the engine comparison logic through its independently authorized access model, not copy authorization rules or expose engine bearer tokens to arbitrary browsers. This branch does not update that website. A future restore control needs an owner-only mutation route, expected-current revision, lease checks, audit event and an immutable new revision; it is deliberately not part of this GET endpoint.
