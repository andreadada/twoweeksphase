# Two Weeks Phase

Independent Minecraft world-sharing project derived from SharedWorld under MIT. This repository is the public mod, Rust synchronization engine and self-hosted server. The private website and managed service are maintained separately in andreadada/twoweeksphase-site.

**Development, not ready for release.** This repository starts from a pinned, filtered upstream source import. The initial local-only distribution removes the old Worker deployment and upstream website, uses a new mod identity (`twoweeksphase`), defaults to a loopback API until the operator configures their own trusted HTTPS URL, and disables external storage linking on the production Rust server. No existing customer migration is required. Do not mount an old data volume.

The internal R2 wire identifier still means filesystem storage, and legacy provider implementation/test code remains temporarily while the storage contract and private extension point are refactored. This is not yet a complete physical removal of Google Drive and S3. Do not publish a release or advertise compatibility until compilation and real two-client verification pass.

- [Self-hosting instructions](docs/SELF-HOSTING.md)
- [Separation checklist](docs/SEPARATION.md)
- Original MIT notices in LICENSE; source provenance in UPSTREAM.md after import.

Production bootstrap now instantiates the filesystem provider directly (or an explicit operator-supplied extension), not a multi-provider router. Legacy implementations remain for test compatibility and are not removed from source yet. New local blob writes validate the key and declared length, use distinct temporary files and publish only completed bodies.
