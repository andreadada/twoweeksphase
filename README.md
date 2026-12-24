# Two Weeks Phase

**NOT AN OFFICIAL MINECRAFT SERVICE. NOT APPROVED BY OR ASSOCIATED WITH MOJANG OR MICROSOFT.**

The mod and self-hosted backend are free. No paid license or managed-cloud account is needed to use their functionality. Optional web account linking identifies a player to their configured server; it does not verify purchases or unlock paid in-game features. A separate proposed managed service is not part of this distribution.

Minecraft [EULA](https://www.minecraft.net/en-us/eula) and [Usage Guidelines](https://www.minecraft.net/en-us/usage-guidelines) apply independently of the MIT source license.

Independent Minecraft world-sharing project derived from SharedWorld under MIT. This repository is the public mod, Rust synchronization engine and self-hosted server. The private website and managed service are maintained separately in andreadada/twoweeksphase-site.

**Development, not ready for release.** This repository starts from a pinned, filtered upstream source import. The initial local-only distribution removes the old Worker deployment and upstream website, uses a new mod identity (`twoweeksphase`), defaults to a loopback API until the operator configures their own trusted HTTPS URL, and disables external storage linking on the production Rust server. No existing customer migration is required. Do not mount an old data volume.

The internal R2 wire identifier still means filesystem storage, and legacy external provider implementations are isolated behind an explicit compatibility-test feature while the storage contract and private extension point are refactored. This is not yet a complete physical removal of Google Drive and S3. Do not publish a release or advertise compatibility until compilation and real two-client verification pass.

- [Self-hosting instructions](docs/SELF-HOSTING.md)
- [Separation checklist](docs/SEPARATION.md)
- Original MIT notices in LICENSE; source provenance in UPSTREAM.md after import.

Production bootstrap now instantiates the filesystem provider directly (or an explicit operator-supplied extension), not a multi-provider router. Legacy implementations remain for test compatibility in a separate source directory and are not compiled by the normal engine build. New local blob writes validate the key and declared length, use distinct temporary files and publish only completed bodies.

- [Development candidate packaging for closed testing](docs/BETA-CANDIDATE.md)
- [Standalone two-player acceptance](SETUP.md) and [release status](TODO.md)

## Experimental roadmap

- [Desktop Companion, mobile Bedrock cross-play, Paper plugins and revision dashboard](docs/COMPANION-ROADMAP.md) — proposed, not released.
- [Community and closed Discord beta plan](docs/COMMUNITY.md) — no public invite yet.

- [Companion local preview and demo](docs/COMPANION-PREVIEW.md) — experimental read-only dashboard, artifact cache and reports.
- [Mobile acceptance](docs/MOBILE-ACCEPTANCE.md) and [Paper state integration boundary](docs/PAPER-STATE-PROTOCOL.md).
