# Desktop and recovery development candidate

The desktop launcher now provides the existing Java revision dashboard and a separate Paper workspace manager. Use a disposable self-hosted pilot API. The operator supplies a normal authorized session; no token is persisted. The Paper window can list/create workspaces, select retained revisions, inspect the pinned runtime and exact state policy, download selected state into a private store, and stage a new instance with reviewed local artifacts. The Host LAN button wraps the same fenced LAN handoff with an explicit initial review, stop control, and separate approval after a clean stop. A five-minute review timeout denies publication. The GUI also supports initial import, approved JAR fetch, parent comparison and storage usage. The Join LAN button reads an opt-in, short-lived private address hint for the current host; it does not launch Minecraft, authenticate a Bedrock identity, or provide an Internet gateway.

The self-contained candidate workflow builds an unsigned platform-specific directory bundle using PyInstaller. It checks imports and bundled static assets without opening a GUI. The Python wheel and offline installer remain supported alternatives. These artifacts are not production releases or signed native installers. Real desktop launch, OS-specific installation, update and removal need review.

## Recovery

If a publication response is interrupted, the local candidate may already be committed. Do not retry blindly or remove a working directory. Use paper-recover-status with the same authorized API, world, local revision store and candidate manifest identifier. Results:

- published: the candidate is currently the remote head.
- parent-current: the remote head still matches the candidate parent. This is not permission to publish; verify that no old process is active and obtain a fresh lease through the normal workflow.
- diverged: preserve the candidate for manual reconciliation; never force publication.

No recovery command automatically changes HEAD or deletes data. A runtime recovery marker still blocks capture when clean stop cannot be established. This does not guarantee shutdown of an unreachable machine.

## Remaining release boundaries

A production game gateway is not a generic TCP/UDP forwarder. The service must verify the live engine lease and epoch, deny new joins when authority is lost, close stale routes, authenticate game identities, rate-limit and account for traffic, and never rely on display names or client-asserted identities. Bedrock identity binding must originate in a verified Microsoft/Xbox or supported Floodgate authentication event, not an arbitrary UUID submitted to an API. Revocation must propagate to the active host and gateway.

The SQLite transfer pilot remains capped at 128 MiB of unique objects per workspace; a production blob store needs durable content verification, quota accounting, atomic publication and deletion/retention guarantees. It is not enabled by these desktop changes.

The private managed site can add owner-scoped revision metadata independently on its pinned engine. That is not equivalent to managed Paper hosting or a browser Host/Join workflow. Preserve the existing web and game identity separation until an explicit, reviewed binding exists.

Required release tests remain actual Java and Bedrock sessions on Windows, Android and iOS, LAN and remote, two-host save/reload and lease-loss recovery. No synthetic evidence should be marked as real gameplay. See MOBILE-ACCEPTANCE.md and COMPANION-LAN-PILOT.md.


## Pilot storage accounting
Use paper-usage to inspect logical unique bytes, unreferenced bytes and retained revision count. paper-discard-unreferenced requires the exact expected HEAD (or none), explicit consent and a fresh host lease. It discards only remote objects not referenced by any retained published revision; it does not delete a local working directory or a published save. An interrupted candidate can re-upload the discarded chunks. Do not run cleanup during another transfer. The 128 MiB logical cap and 64-revision cap still apply. SQLite file space is not necessarily returned to the operating system. This is not R2 migration or automatic retention.


## Private LAN presence
The host may explicitly choose to share a private IPv4 address with active workspace members during play. The hint is refreshed only while readiness is observed and no stop has been requested, is scoped to the current epoch and host membership, and expires after 12 seconds without renewal. Stop clears the hint best-effort; release/takeover invalidates it through the coordinator. No arbitrary public address, tunnel, remote proxy or router modification is accepted. A hint is not proof of network reachability or gameplay compatibility. Only use it on the same trusted LAN, after confirming the address with the host. Internet rows in the mobile evidence matrix remain unverified.
