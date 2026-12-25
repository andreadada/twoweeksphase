//! Wire types for the small opt-in Paper transfer pilot. Not a game protocol.
use serde::{Deserialize, Serialize};
use serde_json::Value;

pub const PAPER_CHUNK_BYTES: usize = 4 * 1024 * 1024;
pub const PAPER_MAX_MANIFEST_BYTES: usize = 2 * 1024 * 1024;
pub const PAPER_MAX_LOGICAL_BYTES: i64 = 128 * 1024 * 1024;
pub const PAPER_MAX_FILES: usize = 5_000;
pub const PAPER_MAX_OBJECT_REFS: usize = 8_192;
pub const PAPER_MAX_WORKSPACES: i64 = 8;
pub const PAPER_MAX_REVISIONS: i64 = 64;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperFile {
    pub path: String,
    pub size: i64,
    pub sha256: String,
    pub chunks: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperManifest {
    pub schema_version: u32,
    pub descriptor: PaperDescriptor,
    pub policy: PaperPolicy,
    pub parent_manifest: Option<String>,
    pub files: Vec<PaperFile>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperObject {
    pub sha256: String,
    pub size: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperCandidateRequest {
    pub runtime_epoch: i64,
    pub host_token: String,
    pub manifest_json: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaperWorkspace {
    pub world_id: String,
    pub name: String,
    pub head_manifest: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaperRevisionSummary {
    pub manifest_id: String,
    pub parent_manifest: Option<String>,
    pub revision_id: String,
    pub created_at: String,
    pub file_count: i64,
    pub logical_bytes: i64,
}

#[derive(Debug, Clone)]
pub struct ValidatedPaperManifest {
    pub manifest_id: String,
    pub parent_manifest: Option<String>,
    pub revision_id: String,
    pub parent_revision_id: Option<String>,
    pub manifest_json: String,
    pub files: Vec<PaperFile>,
    pub objects: Vec<PaperObject>,
    pub logical_bytes: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaperPlan {
    pub manifest_id: String,
    pub head_manifest: Option<String>,
    pub missing: Vec<PaperObject>,
    pub already_present_bytes: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperCreateRequest {
    pub name: Value,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperAuthority {
    pub runtime_epoch: i64,
    pub host_token: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperDescriptor {
    pub schema_version: u32,
    pub world_id: String,
    pub revision_id: String,
    pub parent_revision_id: Option<String>,
    pub runtime: PaperRuntime,
    pub plugins: Vec<PaperPlugin>,
    pub crossplay: PaperCrossplay,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperRuntime {
    #[serde(rename = "type")]
    pub kind: String,
    pub minecraft_version: String,
    pub build: String,
    pub java_major: u32,
    pub server: PaperArtifact,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperArtifact {
    pub sha256: String,
    pub size: i64,
    pub source: String,
    pub license: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperPlugin {
    pub id: String,
    pub version: String,
    pub artifact: PaperArtifact,
    pub depends_on: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperCrossplay {
    pub enabled: bool,
    pub geyser_plugin_id: Option<String>,
    pub floodgate_plugin_id: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperPolicy {
    pub schema_version: u32,
    pub world_roots: Vec<String>,
    pub config_paths: Vec<String>,
    pub plugin_state: PaperPluginState,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperPluginState {
    pub schema_version: u32,
    pub world_id: String,
    pub entries: Vec<PaperStateEntry>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperStateEntry {
    pub plugin_id: String,
    pub directory: String,
    pub path: String,
    pub kind: String,
}


/// Logical accounting of private, per-world SQLite pilot objects. Neither
/// physical database size nor the operator's object-store usage is implied.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaperUsage {
    pub head_manifest: Option<String>,
    pub object_count: i64,
    pub object_bytes: i64,
    pub unreferenced_count: i64,
    pub unreferenced_bytes: i64,
    pub object_limit_bytes: i64,
    pub revision_count: i64,
    pub revision_limit: i64,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaperDiscardRequest {
    pub runtime_epoch: i64,
    pub host_token: String,
    /// Mandatory explicit expected head, including null for an empty workspace.
    pub expected_head: Option<String>,
    pub confirm_discard: bool,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct PaperDiscardResult {
    pub removed_count: i64,
    pub removed_bytes: i64,
    pub usage: PaperUsage,
}


#[derive(Debug,Clone,Serialize,Deserialize)]
#[serde(rename_all="camelCase",deny_unknown_fields)]
pub struct PaperLanEndpoint {
    pub address:String,
    pub java_port:u16,
    pub bedrock_port:Option<u16>,
}
#[derive(Debug,Clone,Serialize,Deserialize)]
#[serde(rename_all="camelCase",deny_unknown_fields)]
pub struct PaperLanUpdate {
    pub runtime_epoch:i64,
    pub host_token:String,
    pub endpoint:Option<PaperLanEndpoint>,
}
#[derive(Debug,Clone,Serialize,Deserialize)]
#[serde(rename_all="camelCase")]
pub struct PaperLanPresence {
    pub runtime_epoch:i64,
    pub endpoint:PaperLanEndpoint,
    pub expires_ms:i64,
}
