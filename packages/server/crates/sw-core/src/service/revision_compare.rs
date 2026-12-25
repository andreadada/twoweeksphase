//! Read-only snapshot comparison over the existing repository. Loose files
//! and pack members represent the same logical namespace; changes in packing
//! or compression alone are not logical file changes.

use std::collections::{BTreeMap, HashMap};
use std::sync::Arc;

use sw_contracts::{RevisionChanges, RevisionComparison, SnapshotManifest};
use tokio::sync::Semaphore;

use super::runtime_access::require_active_membership;
use super::ServiceContext;
use crate::http_error::{HttpError, HttpResult};
use crate::request::RequestContext;

const MAX_MEMBERS: usize = 500_000;
const MAX_PATH_BYTES: usize = 4096;
const MAX_HASH_BYTES: usize = 128;
// JSON numbers must round-trip exactly in the web dashboard.
const MAX_SAFE_NUMBER: u64 = (1 << 53) - 1;
static COMPARISONS: Semaphore = Semaphore::const_new(4);

fn invalid_manifest() -> HttpError {
    HttpError::new(502, "invalid_snapshot_manifest", "Snapshot metadata cannot be compared safely.")
}

fn too_large() -> HttpError {
    HttpError::new(422, "comparison_too_large", "Snapshot comparison exceeds the supported metadata limits.")
}

fn not_found() -> HttpError {
    HttpError::new(404, "snapshot_not_found", "SharedWorld backup not found.")
}

fn validate_id(value: &str) -> HttpResult<()> {
    if value.is_empty() || value.len() > 128 ||
        !value.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_')
    {
        return Err(HttpError::new(400, "invalid_snapshot_id", "Snapshot identifier is invalid."));
    }
    Ok(())
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct Member<'a> {
    hash: &'a str,
    size: u64,
}

fn index(manifest: &SnapshotManifest) -> HttpResult<HashMap<&str, Member<'_>>> {
    let count = manifest.packs.iter().try_fold(manifest.files.len(), |sum, pack| {
        sum.checked_add(pack.files.len()).ok_or_else(too_large)
    })?;
    if count > MAX_MEMBERS {
        return Err(too_large());
    }
    let mut result = HashMap::with_capacity(count);
    fn insert<'a>(result: &mut HashMap<&'a str, Member<'a>>, path: &'a str, hash: &'a str, size: i64) -> HttpResult<()> {
        // Bound and validate metadata, never open any path. Legacy stored
        // hashes are opaque nonempty strings, not necessarily SHA-256.
        if path.is_empty() || path.len() > MAX_PATH_BYTES ||
            path.contains('\\') || path.contains(':') ||
            path.chars().any(char::is_control) ||
            path.split('/').any(|p| p.is_empty() || p == "." || p == "..") ||
            hash.is_empty() || hash.len() > MAX_HASH_BYTES ||
            size < 0
        {
            return Err(invalid_manifest());
        }
        let size = size as u64;
        if size > MAX_SAFE_NUMBER {
            return Err(too_large());
        }
        if result.insert(path, Member { hash, size }).is_some() {
            return Err(invalid_manifest());
        }
        Ok(())
    }
    for file in &manifest.files {
        insert(&mut result, &file.path, &file.hash, file.size)?;
    }
    for pack in &manifest.packs {
        for file in &pack.files {
            insert(&mut result, &file.path, &file.hash, file.size)?;
        }
    }
    Ok(result)
}

// Only return a fixed vocabulary. No plugin names, paths, hashes or world
// coordinates appear in the response. Category assignment is a heuristic.
fn category(path: &str) -> &'static str {
    let directories = path.rsplit_once('/').map(|(dir, _)| dir).unwrap_or("");
    let contains = |name| directories.split('/').any(|part| part == name);
    if contains("plugins") {
        return "plugins";
    }
    if contains("region") || contains("entities")
        || contains("poi") {
        return "regions";
    }
    if contains("playerdata") || contains("advancements")
        || contains("stats") {
        return "players";
    }
    if contains("datapacks") {
        return "datapacks";
    }
    if contains("config") || contains("serverconfig") {
        return "configuration";
    }
    if contains("data") {
        return "worldData";
    }
    "other"
}

fn increment(target: &mut u64, n: u64) -> HttpResult<()> {
    *target = target.checked_add(n).filter(|v| *v <= MAX_SAFE_NUMBER).ok_or_else(too_large)?;
    Ok(())
}

#[derive(Clone, Copy)]
enum Change {
    Added(u64),
    Removed(u64),
    Modified(u64, u64),
    Unchanged(u64),
}

fn record(changes: &mut RevisionChanges, change: Change) -> HttpResult<()> {
    match change {
        Change::Added(bytes) => {
            increment(&mut changes.added.files, 1)?;
            increment(&mut changes.added.bytes, bytes)
        }
        Change::Removed(bytes) => {
            increment(&mut changes.removed.files, 1)?;
            increment(&mut changes.removed.bytes, bytes)
        }
        Change::Modified(before, after) => {
            increment(&mut changes.modified.files, 1)?;
            increment(&mut changes.modified.before_bytes, before)?;
            increment(&mut changes.modified.after_bytes, after)
        }
        Change::Unchanged(bytes) => {
            increment(&mut changes.unchanged.files, 1)?;
            increment(&mut changes.unchanged.bytes, bytes)
        }
    }
}

fn compare_manifests(
    before: &SnapshotManifest,
    after: &SnapshotManifest,
) -> HttpResult<RevisionComparison> {
    if before.world_id != after.world_id {
        return Err(not_found());
    }
    let old = index(before)?;
    let new = index(after)?;
    let mut totals = RevisionChanges::default();
    let mut categories = BTreeMap::new();
    let mut add = |path: &str, change: Change| {
        record(&mut totals, change)?;
        record(categories.entry(category(path).to_owned()).or_default(), change)
    };
    for (&path, member) in &old {
        let change = match new.get(path) {
            None => Change::Removed(member.size),
            Some(other) if member == other => Change::Unchanged(member.size),
            Some(other) if member.hash == other.hash => return Err(invalid_manifest()),
            Some(other) => Change::Modified(member.size, other.size),
        };
        add(path, change)?;
    }
    for (&path, member) in &new {
        if !old.contains_key(path) {
            add(path, Change::Added(member.size))?;
        }
    }
    Ok(RevisionComparison {
        format_version: 1,
        world_id: before.world_id.clone(),
        before_snapshot_id: before.snapshot_id.clone(),
        after_snapshot_id: after.snapshot_id.clone(),
        totals,
        categories,
    })
}

pub async fn compare_snapshots(
    svc: &ServiceContext,
    ctx: &RequestContext,
    world_id: &str,
    before_id: &str,
    after_id: &str,
) -> HttpResult<RevisionComparison> {
    // Match latest-manifest authorization; no exception for revoked hosts.
    // Check membership before disclosing whether either snapshot exists.
    require_active_membership(svc, ctx, world_id).await?;
    validate_id(before_id)?;
    validate_id(after_id)?;
    let permit = COMPARISONS.try_acquire().map_err(|_| {
        HttpError::new(429, "comparison_busy", "Too many snapshot comparisons; retry later.")
    })?;
    let before = svc.repository.get_snapshot(world_id, before_id).await
        .map_err(|_| HttpError::new(502, "snapshot_manifest_unavailable", "Snapshot metadata is unavailable."))?
        .ok_or_else(not_found)?;
    let after = if before_id == after_id {
        Arc::clone(&before)
    } else {
        svc.repository.get_snapshot(world_id, after_id).await
            .map_err(|_| HttpError::new(502, "snapshot_manifest_unavailable", "Snapshot metadata is unavailable."))?
            .ok_or_else(not_found)?
    };
    // CPU-bound comparison must not stall coordinator or HTTP async workers.
    // Move the permit into the closure: a disconnected client cannot cause
    // unbounded concurrent jobs by dropping the request while it runs.
    let result = tokio::task::spawn_blocking(move || {
        let _permit = permit;
        compare_manifests(&before, &after)
    }).await.map_err(|_| HttpError::new(500, "comparison_failed", "Snapshot comparison failed."))??;
    // Access or retention may have changed during I/O. Recheck before returning.
    require_active_membership(svc, ctx, world_id).await?;
    let ids = vec![before_id.to_owned(), after_id.to_owned()];
    let existing = svc.repository.existing_snapshot_ids(world_id, &ids).await?;
    if !existing.contains(before_id) || !existing.contains(after_id) {
        return Err(not_found());
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use sw_contracts::{FileTransferMode, ManifestFile, PackedManifestFile, SnapshotPack};

    fn loose(path: &str, hash: &str, size: i64) -> ManifestFile {
        ManifestFile {
            path: path.into(), hash: hash.into(), size, compressed_size: 1,
            storage_key: "private-storage-key".into(), content_type: "application/octet-stream".into(),
            transfer_mode: None, base_snapshot_id: None, base_hash: None, chain_depth: None,
        }
    }

    fn pack(files: Vec<PackedManifestFile>) -> SnapshotPack {
        SnapshotPack {
            pack_id: "non-region".into(), hash: "packed".into(), size: 10,
            storage_key: "another-private-key".into(), transfer_mode: FileTransferMode::PackFull,
            base_snapshot_id: None, base_hash: None, chain_depth: None,
            delta_format_version: None, delta_blob_size: None, chain_delta_bytes: None,
            chain_steps: None, files,
        }
    }

    fn snapshot(id: &str, files: Vec<ManifestFile>) -> SnapshotManifest {
        SnapshotManifest {
            world_id: "world-a".into(), snapshot_id: id.into(), created_at: "".into(),
            created_by_uuid: "private-player".into(), files, packs: vec![],
        }
    }

    #[test]
    fn counts_and_categories_are_logical_not_compressed() {
        let before = snapshot("a", vec![
            loose("region/r.0.0.mca", "first", 10),
            loose("playerdata/remove.dat", "removed", 7),
            loose("level.dat", "same", 11),
        ]);
        let after = snapshot("b", vec![
            loose("region/r.0.0.mca", "second", 20),
            loose("data/new.dat", "added", 3),
            loose("level.dat", "same", 11),
        ]);
        let result = compare_manifests(&before, &after).unwrap();
        assert_eq!(result.totals.added.files, 1);
        assert_eq!(result.totals.added.bytes, 3);
        assert_eq!(result.totals.removed.bytes, 7);
        assert_eq!(result.totals.modified.before_bytes, 10);
        assert_eq!(result.totals.modified.after_bytes, 20);
        assert_eq!(result.totals.unchanged.bytes, 11);
        assert_eq!(result.categories["regions"].modified.files, 1);
        assert_eq!(result.categories["players"].removed.files, 1);
        assert_eq!(result.categories["worldData"].added.files, 1);
        let wire = serde_json::to_string(&result).unwrap();
        for secret in ["private-storage-key", "private-player", "r.0.0.mca", "remove.dat", "first"] {
            assert!(!wire.contains(secret));
        }
    }

    #[test]
    fn moving_loose_file_into_pack_is_not_a_change() {
        let before = snapshot("a", vec![loose("level.dat", "same", 10)]);
        let mut after = snapshot("b", vec![]);
        after.packs.push(pack(vec![PackedManifestFile {
            path: "level.dat".into(), hash: "same".into(), size: 10,
            content_type: "application/octet-stream".into(),
        }]));
        let result = compare_manifests(&before, &after).unwrap();
        assert_eq!(result.totals.unchanged.files, 1);
        assert_eq!(result.totals.modified.files, 0);
    }

    #[test]
    fn duplicate_paths_across_pack_and_loose_fail() {
        let mut before = snapshot("a", vec![loose("level.dat", "same", 10)]);
        before.packs.push(pack(vec![PackedManifestFile {
            path: "level.dat".into(), hash: "same".into(), size: 10, content_type: "".into(),
        }]));
        let after = snapshot("b", vec![]);
        assert_eq!(compare_manifests(&before, &after).unwrap_err().code, "invalid_snapshot_manifest");
    }

    #[test]
    fn inconsistent_size_for_same_digest_fails() {
        let a = snapshot("a", vec![loose("x", "same", 10)]);
        let b = snapshot("b", vec![loose("x", "same", 11)]);
        assert_eq!(compare_manifests(&a, &b).unwrap_err().code, "invalid_snapshot_manifest");
    }

    #[test]
    fn unsafe_metadata_and_unrepresentable_totals_fail() {
        let empty = snapshot("a", vec![]);
        for path in ["../x", "/x", "a//b", "C:/file", "a\\b", "a/./b", ""] {
            let b = snapshot("b", vec![loose(path, "hash", 1)]);
            assert_eq!(compare_manifests(&empty, &b).unwrap_err().code, "invalid_snapshot_manifest");
        }
        let b = snapshot("b", vec![loose("x", "a", -1)]);
        assert_eq!(compare_manifests(&empty, &b).unwrap_err().code, "invalid_snapshot_manifest");
        let b = snapshot("b", vec![loose("x", "a", MAX_SAFE_NUMBER as i64), loose("y", "b", 1)]);
        assert_eq!(compare_manifests(&empty, &b).unwrap_err().code, "comparison_too_large");
    }

    #[test]
    fn comparison_direction_and_world_scope() {
        let a = snapshot("a", vec![loose("x", "hash", 10)]);
        let mut b = snapshot("b", vec![]);
        assert_eq!(compare_manifests(&a, &b).unwrap().totals.removed.bytes, 10);
        assert_eq!(compare_manifests(&b, &a).unwrap().totals.added.bytes, 10);
        b.world_id = "other-world".into();
        assert_eq!(compare_manifests(&a, &b).unwrap_err().code, "snapshot_not_found");
    }

    #[test]
    fn empty_and_same_revision() {
        let a = snapshot("a", vec![]);
        let result = compare_manifests(&a, &a).unwrap();
        assert_eq!(result.totals, RevisionChanges::default());
        assert!(result.categories.is_empty());
        let a = snapshot("a", vec![loose("level.dat", "same", 9)]);
        assert_eq!(compare_manifests(&a, &a).unwrap().totals.unchanged.bytes, 9);
    }

    #[test]
    fn identifiers_are_bounded_and_url_safe() {
        assert!(validate_id("snapshot_123-abcd").is_ok());
        for invalid in ["", "a/b", "a?b", "a b", "a#b"] {
            assert_eq!(validate_id(invalid).unwrap_err().code, "invalid_snapshot_id");
        }
        assert!(validate_id(&"x".repeat(129)).is_err());
    }
}
