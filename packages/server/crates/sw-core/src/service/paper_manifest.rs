//! Validates the portable Companion JSON format before it enters the transfer
//! pilot. No file paths are opened and no source URLs are fetched here.
use std::collections::{BTreeMap, HashMap, HashSet};

use serde::Serialize;
use serde_json::Value;
use sha2::{Digest, Sha256};
use sw_contracts::*;
use crate::http_error::{HttpError, HttpResult};

fn invalid() -> HttpError {
    HttpError::new(400, "invalid_paper_manifest", "Portable Paper manifest is invalid or unsupported.")
}
fn too_large() -> HttpError {
    HttpError::new(413, "paper_manifest_too_large", "Portable revision exceeds the transfer pilot limits.")
}
pub fn digest(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}
pub fn identifier(value: &str) -> bool {
    !value.is_empty() && value.len() <= 128 &&
        value.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'_' | b'-'))
}
pub fn sha(value: &[u8]) -> String {
    Sha256::digest(value).iter().map(|b| format!("{b:02x}")).collect()
}
fn pinned(value: &str) -> bool {
    !value.is_empty() && value.len() <= 80 && value.as_bytes()[0].is_ascii_alphanumeric() &&
        value.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c,b'.'|b'_'|b'+'|b'-')) &&
        !matches!(value.to_ascii_lowercase().as_str(),"latest"|"recommended"|"auto"|"stable"|"snapshot")
}
fn device(value: &str) -> bool {
    let name = value.split('.').next().unwrap_or("").to_ascii_lowercase();
    matches!(name.as_str(), "con"|"prn"|"aux"|"nul") ||
        (name.len() == 4 && (name.starts_with("com") || name.starts_with("lpt")) &&
            (b'1'..=b'9').contains(&name.as_bytes()[3]))
}
fn plugin_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 63 &&
        (value.as_bytes()[0].is_ascii_lowercase() || value.as_bytes()[0].is_ascii_digit()) &&
        value.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c,b'.'|b'_'|b'-')) &&
        !value.ends_with('.') && !device(value)
}
fn segment(value: &str) -> bool {
    let lower = value.to_ascii_lowercase();
    !value.is_empty() && value.len() <= 128 && value.as_bytes()[0].is_ascii_alphanumeric() &&
        value.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c,b'.'|b'_'|b'-')) &&
        !value.ends_with('.') && !device(value) &&
        !["secret","credential","password","passwd","token","private","apikey","api_key"].iter().any(|s| lower.contains(*s)) &&
        ![".key",".pem",".p12",".pfx",".jks",".keystore",".env","-wal","-shm","-journal",".lock"].iter().any(|s| lower.ends_with(*s))
}
fn path(value: &str) -> bool {
    let lower = value.to_ascii_lowercase();
    !value.is_empty() && value.len() <= 512 && value.split('/').count() <= 32 &&
        value.split('/').all(segment) &&
        ![".jar",".class",".exe",".dll",".so",".dylib",".bat",".cmd",".sh",".ps1",".py"].iter().any(|s| lower.ends_with(*s))
}
fn path_tree<'a>(paths: impl IntoIterator<Item=&'a str>) -> HttpResult<()> {
    let mut spellings = HashMap::<String,String>::new();
    let mut leaves = HashSet::<String>::new();
    for path in paths {
        let lower = path.to_ascii_lowercase();
        if !leaves.insert(lower) { return Err(invalid()); }
        let mut prefix = String::new();
        for part in path.split('/') {
            if !prefix.is_empty() { prefix.push('/'); }
            prefix.push_str(part);
            let folded = prefix.to_ascii_lowercase();
            if spellings.insert(folded, prefix.clone()).is_some_and(|p| p != prefix) {
                return Err(invalid());
            }
        }
    }
    for path in &leaves {
        for (index, _) in path.match_indices('/') {
            if leaves.contains(&path[..index]) { return Err(invalid()); }
        }
    }
    Ok(())
}

// The Python Companion emits sorted object keys and ASCII JSON. Keep the
// exact canonical form so stored revisions remain consumable by both clients.
fn canonical<T: Serialize>(value: &T) -> HttpResult<String> {
    fn ascii_string(s: &str, out: &mut String) -> HttpResult<()> {
        let json = serde_json::to_string(s).map_err(|_| invalid())?;
        for c in json.chars() {
            if c as u32 >= 127 {
                let mut units = [0u16;2];
                for unit in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            } else { out.push(c); }
        }
        Ok(())
    }
    fn emit(v: &Value, out: &mut String) -> HttpResult<()> {
        match v {
            Value::String(s) => ascii_string(s,out)?,
            Value::Object(map) => {
                let mut keys: Vec<_> = map.keys().collect();
                keys.sort();
                out.push('{');
                for (i,key) in keys.into_iter().enumerate() {
                    if i != 0 {out.push(',');}
                    ascii_string(key,out)?;
                    out.push(':');
                    emit(&map[key],out)?;
                }
                out.push('}');
            }
            Value::Array(values) => {
                out.push('[');
                for (i,value) in values.iter().enumerate() {
                    if i != 0 {out.push(',');}
                    emit(value,out)?;
                }
                out.push(']');
            }
            _ => out.push_str(&v.to_string()),
        }
        Ok(())
    }
    let value = serde_json::to_value(value).map_err(|_| invalid())?;
    let mut out = String::new();
    emit(&value,&mut out)?;
    Ok(out)
}

fn artifact(a: &PaperArtifact) -> HttpResult<()> {
    if !digest(&a.sha256) || !(1..=256*1024*1024).contains(&a.size) ||
        a.license.is_empty() || a.license.chars().count() > 120 || a.license.chars().any(|c| c.is_control()) ||
        a.source.len() > 512 || !a.source.starts_with("https://") ||
        a.source.bytes().any(|b| !(33..=126).contains(&b) || matches!(b,b'@'|b'\\'|b'?'|b'#')) {
        return Err(invalid());
    }
    let url = url::Url::parse(&a.source).map_err(|_| invalid())?;
    if url.scheme() != "https" || url.host_str().is_none() || !url.username().is_empty() ||
        url.password().is_some() || url.query().is_some() || url.fragment().is_some() ||
        url.port_or_known_default() != Some(443) || url.path() == "/" {
        return Err(invalid());
    }
    Ok(())
}

fn descriptor(value: &mut PaperDescriptor, world: &str, has_parent: bool) -> HttpResult<()> {
    if value.schema_version != 1 || value.world_id != world || !identifier(&value.revision_id) ||
        value.parent_revision_id.is_some() != has_parent ||
        value.parent_revision_id.as_ref().is_some_and(|id| !identifier(id) || id == &value.revision_id) ||
        value.runtime.kind != "paper" || !pinned(&value.runtime.minecraft_version) ||
        !pinned(&value.runtime.build) || !(17..=99).contains(&value.runtime.java_major) ||
        value.plugins.len() > 128 {
        return Err(invalid());
    }
    artifact(&value.runtime.server)?;
    let mut sizes = BTreeMap::new();
    sizes.insert(value.runtime.server.sha256.clone(), value.runtime.server.size);
    let mut total = value.runtime.server.size;
    let known: HashSet<_> = value.plugins.iter().map(|p| p.id.clone()).collect();
    if known.len() != value.plugins.len() { return Err(invalid()); }
    for plugin in &mut value.plugins {
        if !plugin_id(&plugin.id) || !pinned(&plugin.version) || plugin.depends_on.len() > 128 {
            return Err(invalid());
        }
        artifact(&plugin.artifact)?;
        if sizes.insert(plugin.artifact.sha256.clone(),plugin.artifact.size).is_some_and(|n| n != plugin.artifact.size) {
            return Err(invalid());
        }
        total += plugin.artifact.size;
        plugin.depends_on.sort();
        if plugin.depends_on.windows(2).any(|w| w[0]==w[1]) ||
            plugin.depends_on.iter().any(|d| d==&plugin.id || !known.contains(d)) {
            return Err(invalid());
        }
    }
    if total > 2*1024*1024*1024 { return Err(too_large()); }
    if value.crossplay.enabled {
        match (&value.crossplay.geyser_plugin_id,&value.crossplay.floodgate_plugin_id) {
            (Some(g),Some(f)) if g!=f && known.contains(g) && known.contains(f) => {},
            _ => return Err(invalid()),
        }
    } else if value.crossplay.geyser_plugin_id.is_some() || value.crossplay.floodgate_plugin_id.is_some() {
        return Err(invalid());
    }
    let mut pending: BTreeMap<_,_> = std::mem::take(&mut value.plugins).into_iter().map(|p|(p.id.clone(),p)).collect();
    let mut completed = HashSet::new();
    while !pending.is_empty() {
        let ready: Vec<_> = pending.iter().filter(|(_,p)| p.depends_on.iter().all(|d| completed.contains(d)))
            .map(|(id,_)| id.clone()).collect();
        if ready.is_empty() { return Err(invalid()); }
        for id in ready {
            let plugin = pending.remove(&id).ok_or_else(invalid)?;
            completed.insert(id);
            value.plugins.push(plugin);
        }
    }
    Ok(())
}

fn policy(value: &mut PaperPolicy, descriptor: &PaperDescriptor) -> HttpResult<HashMap<String,String>> {
    value.world_roots.sort();
    value.config_paths.sort();
    if value.schema_version != 1 || value.plugin_state.schema_version != 1 ||
        value.plugin_state.world_id != descriptor.world_id ||
        value.world_roots.iter().map(String::as_str).ne(["world","world_nether","world_the_end"]) ||
        value.config_paths.len() > 4 || value.config_paths.windows(2).any(|w|w[0]==w[1]) ||
        value.config_paths.iter().any(|p| !matches!(p.as_str(),
            "bukkit.yml"|"spigot.yml"|"config/paper-global.yml"|"config/paper-world-defaults.yml")) ||
        value.plugin_state.entries.len() > 4096 {
        return Err(invalid());
    }
    let known: HashSet<_> = descriptor.plugins.iter().map(|p|p.id.as_str()).collect();
    let mut dirs = HashMap::<String,String>::new();
    let mut owners = HashMap::<String,String>::new();
    let mut paths = HashMap::new();
    let mut ordered = Vec::new();
    for entry in std::mem::take(&mut value.plugin_state.entries) {
        if !known.contains(entry.plugin_id.as_str()) || !segment(&entry.directory) ||
            entry.directory.to_ascii_lowercase().ends_with(".jar") || !path(&entry.path) ||
            !matches!(entry.kind.as_str(),"configuration"|"data"|"sqlite") {
            return Err(invalid());
        }
        let lower = entry.path.to_ascii_lowercase();
        let db = [".db",".sqlite",".sqlite3"].iter().any(|s|lower.ends_with(*s));
        if db != (entry.kind == "sqlite") { return Err(invalid()); }
        if dirs.insert(entry.plugin_id.clone(),entry.directory.clone()).is_some_and(|v|v!=entry.directory) ||
            owners.insert(entry.directory.to_ascii_lowercase(),entry.plugin_id.clone()).is_some_and(|v|v!=entry.plugin_id) {
            return Err(invalid());
        }
        let relative = format!("plugins/{}/{}",entry.directory,entry.path);
        if paths.insert(relative,entry.kind.clone()).is_some() { return Err(invalid()); }
        ordered.push((sha(canonical(&entry)?.as_bytes()),entry));
    }
    path_tree(paths.keys().map(String::as_str))?;
    ordered.sort_by(|a,b|a.0.cmp(&b.0));
    value.plugin_state.entries = ordered.into_iter().map(|(_,entry)|entry).collect();
    Ok(paths)
}

pub fn validate(world: &str, raw: String) -> HttpResult<ValidatedPaperManifest> {
    if raw.len() > PAPER_MAX_MANIFEST_BYTES {return Err(too_large());}
    let mut manifest: PaperManifest = serde_json::from_str(&raw).map_err(|_| invalid())?;
    if manifest.schema_version != 1 || !identifier(world) ||
        manifest.parent_manifest.as_ref().is_some_and(|p|!digest(p)) {
        return Err(invalid());
    }
    if manifest.files.len() > PAPER_MAX_FILES {return Err(too_large());}
    descriptor(&mut manifest.descriptor,world,manifest.parent_manifest.is_some())?;
    let plugin_paths = policy(&mut manifest.policy,&manifest.descriptor)?;
    manifest.files.sort_by(|a,b|a.path.cmp(&b.path));
    path_tree(manifest.files.iter().map(|f|f.path.as_str()))?;
    let mut logical=0i64;
    let mut refs=0usize;
    let mut objects=BTreeMap::new();
    let mut primary=false;
    for file in &manifest.files {
        if !path(&file.path) || !digest(&file.sha256) || file.size < 0 || file.size > PAPER_MAX_LOGICAL_BYTES {
            return Err(invalid());
        }
        let root=file.path.split('/').next().unwrap_or("");
        let world_file=manifest.policy.world_roots.iter().any(|r|r==root) && file.path.contains('/');
        let kind=plugin_paths.get(&file.path);
        if !world_file && !manifest.policy.config_paths.contains(&file.path) && kind.is_none() {
            return Err(invalid());
        }
        let lower=file.path.to_ascii_lowercase();
        if [".db",".sqlite",".sqlite3"].iter().any(|s|lower.ends_with(*s)) && kind.is_none_or(|k|k!="sqlite") {
            return Err(invalid());
        }
        if file.path=="world/level.dat" && file.size>0 {primary=true;}
        let expected=(file.size as usize).div_ceil(PAPER_CHUNK_BYTES);
        if file.chunks.len()!=expected || (file.size==0 && file.sha256!=sha(b"")) {return Err(invalid());}
        logical+=file.size;
        refs+=file.chunks.len();
        if logical>PAPER_MAX_LOGICAL_BYTES || refs>PAPER_MAX_OBJECT_REFS {return Err(too_large());}
        for (index,key) in file.chunks.iter().enumerate() {
            if !digest(key) {return Err(invalid());}
            let size=(file.size-index as i64*PAPER_CHUNK_BYTES as i64).min(PAPER_CHUNK_BYTES as i64);
            if objects.insert(key.clone(),size).is_some_and(|n|n!=size) {return Err(invalid());}
        }
    }
    if !primary || canonical(&manifest)? != raw {return Err(invalid());}
    let manifest_id=sha(raw.as_bytes());
    if manifest.parent_manifest.as_ref()==Some(&manifest_id) {return Err(invalid());}
    Ok(ValidatedPaperManifest{manifest_id,parent_manifest:manifest.parent_manifest,
        revision_id:manifest.descriptor.revision_id,parent_revision_id:manifest.descriptor.parent_revision_id,
        manifest_json:raw,files:manifest.files,
        objects:objects.into_iter().map(|(sha256,size)|PaperObject{sha256,size}).collect(),logical_bytes:logical})
}
