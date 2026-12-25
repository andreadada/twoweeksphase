# Companion desktop / LAN handoff pilot

**Development candidate only. No production enablement, public tunnel or claim of Minecraft compatibility.** This builds on [the transfer pilot](PAPER-TRANSFER-PILOT.md).

## Desktop package

The Companion desktop preview workflow builds a Python wheel on Windows, macOS and Linux, checks the installed entry points and packages the offline installer. The local installer requires Python 3.10+ and a separately reviewed SHA-256 digest. It creates a new per-user virtual environment with no dependencies fetched, no elevation or PATH changes. Download the matching temporary Actions artifact only after reviewing the commit and its CI. It is not a native signed installer, and real GUI startup still needs a local test with Tk installed. The launcher opens the existing private read-only dashboard. Paper commands remain CLI operations.

## Approved JAR distribution

`cache-fetch` accepts a descriptor, local digest approval list, and a separate source catalog with schemaVersion 1 and sources (each sha256 and exact URL). The catalog must match the pinned descriptor. Only the reviewed HTTPS URL is fetched, with no bearer, proxy or redirect; content and size are checked before entering the cache. Use sources that legally permit the download; redirecting sources require a separate manual download and cache-add. The backend does not redistribute third-party JARs. No code is automatically executed.

## LAN handoff

The experimental `paper-lan-handoff` command requires an existing published disposable Paper revision, a freshly staged copy, independently approved local artifacts and image, explicit EULA acceptance, and a reviewed private LAN interface. It acquires one coordinator authority, renews it while the local Docker instance is active, stops the instance after the selected bounded duration, asks for offline review, captures a child revision, and publishes it using the same authority. Only after confirmed publication does it attempt release. A second member may pull the child and stage it on their computer. If renewal or clean shutdown fails, state is retained and publication is blocked; do not resume until the old process has stopped. A stale host cannot publish, but the coordinator cannot guarantee shutdown of an unreachable machine. This is not a seamless connection transfer or production-grade distributed fencing of game network access.

The network is limited to the chosen private IPv4 interface. No public address, router configuration or external tunnel is created by the Companion. Use a disposable test LAN with known participants and appropriate local firewall controls. The current coordinator uses a renewable startup lease, not an advertised live gameplay route. A second process using the same account is refused a duplicate active lease. The local whitelist is explicitly provided by the operator and is not yet a backend-enforced mapping from TwoWeeksPhase membership to Bedrock identities.

## Cross-play

Use independently pinned and reviewed Geyser-Spigot and Floodgate-Spigot builds in the descriptor and local cache; verify compatibility with the chosen Paper build first. See the [official Geyser setup](https://geysermc.org/wiki/geyser/setup/) and [Floodgate setup](https://geysermc.org/wiki/floodgate/setup/). The pilot accepts a locally reviewed JSON representation of the exact Geyser-generated configuration (JSON is YAML-compatible), with Floodgate authentication and the selected Bedrock port; modern NetherNet requires built-in signaling. It uses both TCP and UDP for the Bedrock port. The bridge configuration and private Floodgate key are never transferred as plugin state. Online-mode and whitelist remain enabled. The local whitelist contains independently verified player UUIDs and names; use official Floodgate whitelist handling, do not infer identity from display names. No claims are made about startup of a particular real bridge build.

## Real client acceptance

Use `mobile-template` with the exact source commit, runtime JSON and actual OS/game versions for Java PC, Bedrock Windows, Android and iOS. The matrix starts entirely not-run. For each LAN and remote topology, record actual joins, concurrent mixed play, chat, inventory, reconnection, stable identity and rejection of a nonmember. Verify the three handoff checks separately for the remote topology; do not mark them passed for a LAN-only test. Use one shared session ID for concurrent play, record UTC timestamps and keep identifiers/logs private. Run `mobile-check --input FILE --require-handoff`. The current branch does not provide a public authenticated gateway; remote rows must remain not-run. A completed matrix is recorded evidence, not independent proof.

Before production release: actual Paper save and reload, hardware/device tests, explicit Java/Bedrock account binding and revocation, lease-enforced network gateway, recovery and quota/retention, platform-native signed installers, public download and managed cloud policy. Do not enable the pilot on the managed production service.
