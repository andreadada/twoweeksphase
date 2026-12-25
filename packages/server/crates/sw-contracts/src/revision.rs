//! Read-only logical snapshot comparison. No file paths or storage references
//! are part of this wire contract. Counts are not measured transfer metrics.

use std::collections::BTreeMap;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RevisionFileCount {
    pub files: u64,
    pub bytes: u64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RevisionModifiedCount {
    pub files: u64,
    pub before_bytes: u64,
    pub after_bytes: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RevisionChanges {
    pub added: RevisionFileCount,
    pub removed: RevisionFileCount,
    pub modified: RevisionModifiedCount,
    pub unchanged: RevisionFileCount,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct RevisionComparison {
    pub format_version: u32,
    pub world_id: String,
    pub before_snapshot_id: String,
    pub after_snapshot_id: String,
    pub totals: RevisionChanges,
    /// Fixed coarse directory categories, never user-supplied names.
    pub categories: BTreeMap<String, RevisionChanges>,
}
