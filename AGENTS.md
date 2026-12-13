# Engineering rules

- Prefer one implementation, one data model and one clear responsibility. Do not duplicate the engine for the commercial edition.
- Public engine is self-hosted only. The private site owns managed plans, account entitlements, payments and managed object storage. Keep extension interfaces generic.
- Do not introduce a dependency or service without a measured need. Keep defaults local, safe and explicit.
- Preserve MIT provenance. No customer migration is required; use new test volumes only.
- Test authorization, interrupted saves, host fencing, file integrity and restore before releasing. CI success is not a substitute for real two-client tests.
- Never claim cloud limits or subscriptions are live until enforcement and recovery are connected and tested.
