# Independent engine separation — release gate

- [x] New public independent repository and MIT license.
- [ ] Verify pinned filtered import, new mod ID, default backend and no runtime external storage linking.
- [ ] Physically remove Google Drive/S3 provider implementations, OAuth and link types/routes, corresponding UI, tests and docs. Keep a generic StorageProvider interface and operator-injected provider capability for the separate managed service. Move SigV4 into the private R2 implementation or use a maintained private dependency.
- [ ] Rename r2 filesystem wire enum, migrate fresh schema and remove obsolete provider columns and migrations only after reviewing all references; do not copy old customer volumes.
- [ ] Rebrand all remaining public user-facing identifiers, resource paths, logo and release distribution. Internal class names can be renamed in a separately tested mechanical pass.
- [ ] Compile and test supported Fabric, Forge and NeoForge targets, full Rust local-only suite, recovery, authorization and two actual Minecraft clients across separate networks.
- [ ] Update private materializer/overlay and engine pin only after both repositories pass. No production release or billing until the private service gates pass.

The production bootstrap has been reduced to one local provider plus the existing injected-provider boundary. Historical Drive, S3, storage-link service and routing implementations are isolated under `storage/legacy/` and compiled only with `sw-core/legacy-storage`; the HTTP link handlers are compiled only with `sw-http/testkit`. SigV4 remains a shared signing primitive for the private managed R2 extension. The normal CI build and a production-shaped HTTP regression verify the boundary, and the explicit testkit build preserves historical compatibility tests. This is isolation, not complete source deletion. The physical removal of legacy source and test harnesses remains a separate release gate. New persistent CI checks supported loader builds and local filesystem regression tests.

The production create wizard now starts directly with local save selection; the account settings no longer build invisible external-provider widgets. Historical protocol/test-harness code remains separate and is not a supported player workflow. Standalone full offline backups use a shared data-volume lock and verify a sealed database, keys and the complete blob inventory.
