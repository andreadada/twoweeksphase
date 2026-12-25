-- Bounded, opt-in transfer pilot. Separate from integrated Java snapshots.
-- The existing world and membership tables remain the access boundary.
-- Bytes stay in SQLite only for the small disposable pilot; deletion is
-- transactional and the ordinary SQLite backup includes the entire pilot.
CREATE TABLE paper_workspaces (
    world_id TEXT PRIMARY KEY REFERENCES worlds(id) ON DELETE CASCADE,
    head_manifest TEXT
);
CREATE TABLE paper_objects (
    world_id TEXT NOT NULL REFERENCES paper_workspaces(world_id) ON DELETE CASCADE,
    digest TEXT NOT NULL CHECK(length(digest) = 64),
    size INTEGER NOT NULL CHECK(size > 0 AND size <= 4194304),
    bytes BLOB NOT NULL CHECK(length(bytes) = size),
    PRIMARY KEY (world_id, digest)
);
CREATE TABLE paper_revisions (
    world_id TEXT NOT NULL REFERENCES paper_workspaces(world_id) ON DELETE CASCADE,
    manifest_id TEXT NOT NULL CHECK(length(manifest_id) = 64),
    parent_manifest TEXT,
    revision_id TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    file_count INTEGER NOT NULL CHECK(file_count >= 0),
    logical_bytes INTEGER NOT NULL CHECK(logical_bytes >= 0),
    PRIMARY KEY (world_id, manifest_id),
    UNIQUE (world_id, revision_id)
);
CREATE TABLE paper_revision_objects (
    world_id TEXT NOT NULL,
    manifest_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY (world_id, manifest_id, digest),
    FOREIGN KEY (world_id, manifest_id) REFERENCES paper_revisions(world_id, manifest_id) ON DELETE CASCADE,
    FOREIGN KEY (world_id, digest) REFERENCES paper_objects(world_id, digest) ON DELETE CASCADE
);
