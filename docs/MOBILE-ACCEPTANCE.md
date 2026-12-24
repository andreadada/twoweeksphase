# Required mobile cross-play acceptance

Android and iOS are required, not optional. This document describes the test gate, not implemented mobile gameplay. Use legitimate copies of the game, normal Microsoft account and multiplayer settings, the official client on each device, and a disposable test instance. No sideloading, account sharing, parental-control bypass or paid infrastructure is required for the initial LAN experiment. Follow the [Geyser setup](https://geysermc.org/wiki/geyser/setup/) and [Floodgate documentation](https://geysermc.org/wiki/floodgate/) for the exact versions under evaluation.

## Matrix

| Client | LAN | Different authorized network |
| --- | --- | --- |
| Java PC | Required | Required |
| Bedrock Windows | Required | Required |
| Bedrock Android | Required | Required |
| Bedrock iOS | Required | Required |

Prefer real physical devices. Record OS and client versions, exact Git SHA, Java major, Minecraft/Paper/Geyser/Floodgate versions and topology. Use a pseudonymous shared test-session ID per topology, not a player's identity. No personal IP address, account token, authentication key, full log or world contents in public evidence.

## Order of evaluation

1. Confirm baseline Java two-player test and recovery using a disposable world.
2. Select a pinned compatible Paper/Geyser/Floodgate tuple based on upstream release documentation. Do not assume latest builds match every Bedrock client version.
3. Start with LAN using an authorized test host. Verify Java login and each Bedrock client through the supported in-game join flow. Keep authentication enabled.
4. In one mixed session, check all four platforms join the same world, see each other, exchange chat, change blocks, save inventory, disconnect and reconnect with the same identity.
5. Verify an uninvited test account is denied, without weakening account security.
6. Repeat on different authorized networks with a compatible permitted transport. A normal Java TCP tunnel is not sufficient evidence for Bedrock UDP/signaling. Do not buy a relay or expose home addresses or administration endpoints as a shortcut.
7. Only once the runtime adapter and lease handoff are implemented, stop/flush the active host and transfer to a second authorized computer. Reconnect from each client, verify persisted changes and inventory, and demonstrate that stale host publication fails.
8. Record failures and exact limitations; do not mark unsupported cases as passing.

## Evidence file

The Companion validates a JSON document with:

- schemaVersion (1), sourceCommit (exact 40-character lowercase Git SHA)
- runtime: minecraftVersion, paperBuild, geyserVersion, floodgateVersion, transport (host-local, authorized-tunnel or gateway)
- records: one entry per platform/topology, with platform (java-pc, bedrock-windows, bedrock-android or bedrock-ios), topology (lan or remote), osVersion, gameVersion, sessionId, recordedAt (UTC timestamp), checks and handoff
- checks: join, concurrentMixedPlay, chat, inventory, reconnect, stableIdentity, nonmemberDenied
- handoff: handoffReconnect, handoffStatePreserved, staleHostDenied
- each outcome is pass, fail or not-run

Use the same session ID for the four concurrently tested clients on a topology. LAN and remote session IDs need not match. Preserve negative results. Store evidence locally and publish only a sanitized summary with tester consent.

```sh
cd packages/companion
python -m twp_companion mobile-check --input evidence.json
python -m twp_companion mobile-check --input evidence.json --require-handoff
```

Exit 3 means the required acceptance is incomplete. Validation of the document verifies internal completeness, not that tests actually happened. A local instance dashboard can show this evidence when it matches the pinned runtime. Never convert synthetic fixtures into real release evidence.

## UX and rollout

Show offline if no host is active; show an edition-specific join endpoint only to authorized members once actual routing exists. Mobile users should not need a Java license just to join an approved cross-play instance. A reconnect after a host switch is acceptable; seamless gameplay migration is not promised. Maintain separate Java and verified Bedrock identities; never merge by display name. Treat console support as separate research, not a blocker for iOS/Android. No public compatibility claim until all eight real platform/topology cases and the intended handoff behavior have documented results.
