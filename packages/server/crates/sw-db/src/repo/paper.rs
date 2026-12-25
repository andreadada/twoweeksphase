//! SQLite-backed transfer pilot. All data access is membership-scoped in
//! the same transaction. The core calls writes while the existing world
//! coordinator holds the validated host authority; no second lease model.
use rusqlite::params;
use sha2::{Digest, Sha256};
use sw_contracts::{PaperLanEndpoint, PaperLanPresence, PaperUsage, PaperDiscardResult, PaperPlan, PaperRevisionSummary, PaperWorkspace, ValidatedPaperManifest,
    PAPER_CHUNK_BYTES, PAPER_MAX_LOGICAL_BYTES, PAPER_MAX_REVISIONS};

use super::Repository;
use crate::{Conn, DbError};

const MAX_WORLD_OBJECTS: i64 = 8192;
const MAX_TOTAL_OBJECT_BYTES: i64 = 512 * 1024 * 1024;
const MAX_WORLD_MANIFEST_BYTES: i64 = 16 * 1024 * 1024;

#[derive(Debug, thiserror::Error)]
pub enum PaperReject {
    #[error("paper workspace unavailable")]
    Missing,
    #[error("paper membership denied")]
    Forbidden,
    #[error("paper revision head changed")]
    Stale,
    #[error("paper revision lineage invalid")]
    Lineage,
    #[error("paper object missing")]
    Incomplete,
    #[error("paper object corrupt")]
    Corrupt,
    #[error("paper pilot capacity reached")]
    Capacity,
}

pub(crate) fn reject(reason: PaperReject) -> DbError {
    DbError::Upstream(Box::new(reason))
}

fn member(c: &Conn<'_>, world: &str, player: &str) -> Result<Option<String>, DbError> {
    let head = c.query_one(
        "paper.member_workspace",
        "SELECT p.head_manifest FROM paper_workspaces p
         JOIN worlds w ON w.id = p.world_id
         WHERE p.world_id = ? AND w.deleted_at IS NULL",
        params![world], |r| r.get::<_, Option<String>>(0),
    )?.ok_or_else(|| reject(PaperReject::Missing))?;
    let allowed = c.query_one(
        "paper.active_member",
        "SELECT 1 FROM world_memberships WHERE world_id = ? AND player_uuid = ? AND deleted_at IS NULL",
        params![world, player], |_| Ok(()),
    )?.is_some();
    if !allowed {
        return Err(reject(PaperReject::Forbidden));
    }
    Ok(head)
}

fn lineage(c: &Conn<'_>, world: &str, head: &Option<String>, candidate: &ValidatedPaperManifest)
    -> Result<(), DbError>
{
    if head.as_deref() == Some(candidate.manifest_id.as_str()) {
        // Idempotent publication of exactly the already committed bytes.
        return Ok(());
    }
    if head != &candidate.parent_manifest {
        return Err(reject(PaperReject::Stale));
    }
    let previous = match head {
        Some(id) => c.query_one(
            "paper.parent_revision_id",
            "SELECT revision_id FROM paper_revisions WHERE world_id = ? AND manifest_id = ?",
            params![world, id], |r| r.get::<_, String>(0),
        )?,
        None => None,
    };
    if previous != candidate.parent_revision_id {
        return Err(reject(PaperReject::Lineage));
    }
    if c.query_one(
        "paper.revision_id_exists",
        "SELECT 1 FROM paper_revisions WHERE world_id = ? AND revision_id = ?",
        params![world, candidate.revision_id], |_| Ok(()),
    )?.is_some() {
        return Err(reject(PaperReject::Lineage));
    }
    Ok(())
}

fn sha(bytes: &[u8]) -> String {
    Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect()
}

impl Repository {
    pub async fn is_paper_workspace(&self, world: &str) -> Result<bool, DbError> {
        let w = world.to_owned();
        self.db.read(move |c| Ok(c.query_one(
            "paper.kind", "SELECT 1 FROM paper_workspaces WHERE world_id = ?", params![w], |_| Ok(())
        )?.is_some())).await
    }

    pub async fn paper_workspaces(&self, player: &str) -> Result<Vec<PaperWorkspace>, DbError> {
        let p = player.to_owned();
        self.db.read(move |c| c.query(
            "paper.list",
            "SELECT w.id, w.name, p.head_manifest FROM paper_workspaces p
             JOIN worlds w ON w.id = p.world_id
             JOIN world_memberships m ON m.world_id = w.id
             WHERE m.player_uuid = ? AND m.deleted_at IS NULL AND w.deleted_at IS NULL ORDER BY w.name, w.id",
            params![p], |r| Ok(PaperWorkspace {
                world_id: r.get(0)?, name: r.get(1)?, head_manifest: r.get(2)?,
            }),
        )).await
    }

    pub async fn paper_head(&self, world: &str, player: &str) -> Result<Option<String>, DbError> {
        let (w, p) = (world.to_owned(), player.to_owned());
        self.db.read(move |c| member(c, &w, &p)).await
    }

    pub async fn paper_plan(&self, world: &str, player: &str, candidate: ValidatedPaperManifest)
        -> Result<PaperPlan, DbError>
    {
        let (w, p) = (world.to_owned(), player.to_owned());
        self.db.read(move |c| {
            let head = member(c, &w, &p)?;
            lineage(c, &w, &head, &candidate)?;
            let mut missing = Vec::new();
            let mut already_present_bytes = 0;
            for object in candidate.objects {
                let found = c.query_one("paper.object_size",
                    "SELECT size FROM paper_objects WHERE world_id = ? AND digest = ?",
                    params![w, object.sha256], |r| r.get::<_, i64>(0))?;
                match found {
                    Some(size) if size == object.size => already_present_bytes += size,
                    Some(_) => return Err(reject(PaperReject::Corrupt)),
                    None => missing.push(object),
                }
            }
            Ok(PaperPlan { manifest_id: candidate.manifest_id, head_manifest: head,
                missing, already_present_bytes })
        }).await
    }

    pub async fn paper_put(&self, world: &str, player: &str, digest: &str, bytes: Vec<u8>)
        -> Result<bool, DbError>
    {
        // Defense in depth: no SQL row can be inserted under a false digest.
        if bytes.is_empty() || bytes.len() > PAPER_CHUNK_BYTES || sha(&bytes) != digest {
            return Err(reject(PaperReject::Corrupt));
        }
        let (w, p, d) = (world.to_owned(), player.to_owned(), digest.to_owned());
        let size = bytes.len() as i64;
        self.db.write(move |c| {
            member(c, &w, &p)?;
            if let Some(old) = c.query_one("paper.object_existing",
                "SELECT bytes FROM paper_objects WHERE world_id = ? AND digest = ?",
                params![w, d], |r| r.get::<_, Vec<u8>>(0))? {
                if old != bytes {
                    return Err(reject(PaperReject::Corrupt));
                }
                return Ok(false);
            }
            let (count, used) = c.query_one("paper.world_quota",
                "SELECT COUNT(*), COALESCE(SUM(size),0) FROM paper_objects WHERE world_id = ?",
                params![w], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?)))?.unwrap_or((0, 0));
            let global = c.query_one("paper.global_quota", "SELECT COALESCE(SUM(size),0) FROM paper_objects",
                [], |r| r.get::<_, i64>(0))?.unwrap_or(0);
            if count >= MAX_WORLD_OBJECTS || used + size > PAPER_MAX_LOGICAL_BYTES || global + size > MAX_TOTAL_OBJECT_BYTES {
                return Err(reject(PaperReject::Capacity));
            }
            c.execute("paper.put", "INSERT INTO paper_objects (world_id,digest,size,bytes) VALUES (?,?,?,?)",
                params![w,d,size,bytes])?;
            Ok(true)
        }).await
    }

    /// Expensive full-file verification on a read connection. Objects are
    /// immutable; the publication transaction rechecks membership/head/refs.
    pub async fn paper_verify(&self, world: &str, player: &str, candidate: ValidatedPaperManifest)
        -> Result<(), DbError>
    {
        let (w, p) = (world.to_owned(), player.to_owned());
        self.db.read(move |c| {
            let head = member(c, &w, &p)?;
            lineage(c, &w, &head, &candidate)?;
            for file in candidate.files {
                let mut hasher = Sha256::new();
                let mut length = 0i64;
                for digest in file.chunks {
                    let bytes = c.query_one("paper.verify_object",
                        "SELECT bytes FROM paper_objects WHERE world_id = ? AND digest = ?",
                        params![w,digest], |r| r.get::<_, Vec<u8>>(0))?
                        .ok_or_else(|| reject(PaperReject::Incomplete))?;
                    let expected = (file.size - length).min(PAPER_CHUNK_BYTES as i64);
                    if bytes.len() as i64 != expected || sha(&bytes) != digest {
                        return Err(reject(PaperReject::Corrupt));
                    }
                    hasher.update(&bytes);
                    length += bytes.len() as i64;
                }
                if length != file.size || hasher.finalize().iter().map(|b| format!("{b:02x}")).collect::<String>() != file.sha256 {
                    return Err(reject(PaperReject::Corrupt));
                }
            }
            Ok(())
        }).await
    }

    /// The caller holds the authoritative existing world coordinator lock.
    /// No filesystem object publication or separate lease is involved.
    pub async fn paper_publish(&self, world: &str, player: &str, candidate: ValidatedPaperManifest)
        -> Result<PaperRevisionSummary, DbError>
    {
        let (w, p) = (world.to_owned(), player.to_owned());
        self.db.write(move |c| {
            let head = member(c, &w, &p)?;
            lineage(c, &w, &head, &candidate)?;
            if head.as_deref() == Some(candidate.manifest_id.as_str()) {
                return summary(c, &w, &candidate.manifest_id)?.ok_or_else(|| reject(PaperReject::Corrupt));
            }
            let (count, used) = c.query_one("paper.manifest_quota",
                "SELECT COUNT(*), COALESCE(SUM(length(CAST(manifest_json AS BLOB))),0) FROM paper_revisions WHERE world_id = ?",
                params![w], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?)))?.unwrap_or((0,0));
            if count >= PAPER_MAX_REVISIONS || used + candidate.manifest_json.len() as i64 > MAX_WORLD_MANIFEST_BYTES {
                return Err(reject(PaperReject::Capacity));
            }
            // No reference can disappear between full verification and this
            // transaction without workspace deletion, checked by member().
            for object in &candidate.objects {
                let size = c.query_one("paper.publish_ref",
                    "SELECT size FROM paper_objects WHERE world_id = ? AND digest = ?",
                    params![w,object.sha256], |r| r.get::<_, i64>(0))?;
                if size != Some(object.size) {
                    return Err(reject(PaperReject::Incomplete));
                }
            }
            let now = crate::time::now_iso();
            c.execute("paper.insert_revision",
                "INSERT INTO paper_revisions (world_id,manifest_id,parent_manifest,revision_id,manifest_json,created_at,file_count,logical_bytes)
                 VALUES (?,?,?,?,?,?,?,?)",
                params![w,candidate.manifest_id,candidate.parent_manifest,candidate.revision_id,
                    candidate.manifest_json,now,candidate.files.len() as i64,candidate.logical_bytes])?;
            for object in &candidate.objects {
                c.execute("paper.insert_ref",
                    "INSERT INTO paper_revision_objects (world_id,manifest_id,digest) VALUES (?,?,?)",
                    params![w,candidate.manifest_id,object.sha256])?;
            }
            c.execute("paper.set_head", "UPDATE paper_workspaces SET head_manifest = ? WHERE world_id = ?",
                params![candidate.manifest_id,w])?;
            summary(c, &w, &candidate.manifest_id)?.ok_or_else(|| reject(PaperReject::Corrupt))
        }).await
    }

    pub async fn paper_history(&self, world: &str, player: &str)
        -> Result<Vec<PaperRevisionSummary>, DbError>
    {
        let (w,p) = (world.to_owned(),player.to_owned());
        self.db.read(move |c| {
            member(c,&w,&p)?;
            c.query("paper.history",
                "SELECT manifest_id,parent_manifest,revision_id,created_at,file_count,logical_bytes
                 FROM paper_revisions WHERE world_id = ? ORDER BY created_at DESC, rowid DESC",
                params![w], summary_row)
        }).await
    }

    pub async fn paper_manifest(&self, world: &str, player: &str, id: &str) -> Result<String, DbError> {
        let (w,p,i) = (world.to_owned(),player.to_owned(),id.to_owned());
        self.db.read(move |c| {
            member(c,&w,&p)?;
            c.query_one("paper.manifest", "SELECT manifest_json FROM paper_revisions WHERE world_id = ? AND manifest_id = ?",
                params![w,i], |r| r.get(0))?.ok_or_else(|| reject(PaperReject::Missing))
        }).await
    }

    pub async fn paper_object(&self, world: &str, player: &str, id: &str, digest: &str)
        -> Result<Vec<u8>, DbError>
    {
        let (w,p,i,d) = (world.to_owned(),player.to_owned(),id.to_owned(),digest.to_owned());
        self.db.read(move |c| {
            member(c,&w,&p)?;
            let bytes: Vec<u8> = c.query_one("paper.published_object",
                "SELECT o.bytes FROM paper_objects o JOIN paper_revision_objects r
                 ON r.world_id = o.world_id AND r.digest = o.digest
                 WHERE r.world_id = ? AND r.manifest_id = ? AND r.digest = ?",
                params![w,i,d], |r| r.get(0))?.ok_or_else(|| reject(PaperReject::Missing))?;
            if bytes.len() > PAPER_CHUNK_BYTES || sha(&bytes) != d {
                return Err(reject(PaperReject::Corrupt));
            }
            Ok(bytes)
        }).await
    }
}

fn summary_row(r: &rusqlite::Row<'_>) -> rusqlite::Result<PaperRevisionSummary> {
    Ok(PaperRevisionSummary { manifest_id:r.get(0)?, parent_manifest:r.get(1)?,
        revision_id:r.get(2)?, created_at:r.get(3)?, file_count:r.get(4)?, logical_bytes:r.get(5)? })
}

fn summary(c: &Conn<'_>, world: &str, id: &str) -> Result<Option<PaperRevisionSummary>, DbError> {
    c.query_one("paper.summary",
        "SELECT manifest_id,parent_manifest,revision_id,created_at,file_count,logical_bytes
         FROM paper_revisions WHERE world_id = ? AND manifest_id = ?",params![world,id],summary_row)
}


fn usage(c:&Conn<'_>,world:&str,player:&str)->Result<PaperUsage,DbError>{
    let head_manifest=member(c,world,player)?;
    let (object_count,object_bytes)=c.query_one("paper.usage",
      "SELECT COUNT(*),COALESCE(SUM(size),0) FROM paper_objects WHERE world_id=?",
      params![world],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?)))?.unwrap_or((0,0));
    let (unreferenced_count,unreferenced_bytes)=c.query_one("paper.unreferenced",
      "SELECT COUNT(*),COALESCE(SUM(o.size),0) FROM paper_objects o WHERE o.world_id=?
       AND NOT EXISTS(SELECT 1 FROM paper_revision_objects r WHERE r.world_id=o.world_id AND r.digest=o.digest)",
      params![world],|r|Ok((r.get::<_,i64>(0)?,r.get::<_,i64>(1)?)))?.unwrap_or((0,0));
    let revision_count=c.query_one("paper.revision_count",
      "SELECT COUNT(*) FROM paper_revisions WHERE world_id=?",params![world],|r|r.get::<_,i64>(0))?.unwrap_or(0);
    Ok(PaperUsage{head_manifest,object_count,object_bytes,unreferenced_count,unreferenced_bytes,
        object_limit_bytes:PAPER_MAX_LOGICAL_BYTES,revision_count,revision_limit:PAPER_MAX_REVISIONS})
}

impl Repository {
    pub async fn paper_usage(&self,world:&str,player:&str)->Result<PaperUsage,DbError>{
        let (w,p)=(world.to_owned(),player.to_owned());
        self.db.read(move|c|usage(c,&w,&p)).await
    }

    /// The caller holds the authoritative coordinator lock. Only unpublished
    /// chunks are eligible; an in-progress verification that loses a chunk
    /// fails closed on the final reference check. No retained revision is
    /// deleted and HEAD cannot move.
    pub async fn paper_discard_unreferenced(&self,world:&str,player:&str,expected:Option<String>)
        ->Result<PaperDiscardResult,DbError>{
        let (w,p)=(world.to_owned(),player.to_owned());
        self.db.write(move|c|{
            let before=usage(c,&w,&p)?;
            if before.head_manifest!=expected{return Err(reject(PaperReject::Stale));}
            c.execute("paper.discard_unreferenced",
                "DELETE FROM paper_objects WHERE world_id=? AND NOT EXISTS
                  (SELECT 1 FROM paper_revision_objects r
                   WHERE r.world_id=paper_objects.world_id AND r.digest=paper_objects.digest)",
                params![w])?;
            let after=usage(c,&w,&p)?;
            Ok(PaperDiscardResult{removed_count:before.object_count-after.object_count,
                removed_bytes:before.object_bytes-after.object_bytes,usage:after})
        }).await
    }
}


impl Repository {
    pub async fn paper_set_lan(&self,world:&str,player:&str,epoch:i64,endpoint:Option<PaperLanEndpoint>,expires_ms:i64)
        ->Result<(),DbError>{
        let (w,p)=(world.to_owned(),player.to_owned());
        self.db.write(move|c|{
            member(c,&w,&p)?;
            match endpoint{
                Some(e)=>{
                    c.execute("paper.lan_set",
                      "INSERT INTO paper_lan_presence(world_id,host_uuid,runtime_epoch,address,java_port,bedrock_port,expires_ms)
                       VALUES (?,?,?,?,?,?,?) ON CONFLICT(world_id) DO UPDATE SET host_uuid=excluded.host_uuid,
                       runtime_epoch=excluded.runtime_epoch,address=excluded.address,java_port=excluded.java_port,
                       bedrock_port=excluded.bedrock_port,expires_ms=excluded.expires_ms",
                      params![w,p,epoch,e.address,i64::from(e.java_port),e.bedrock_port.map(i64::from),expires_ms])?;
                }
                None=>{
                    c.execute("paper.lan_clear","DELETE FROM paper_lan_presence WHERE world_id=? AND host_uuid=? AND runtime_epoch=?",
                      params![w,p,epoch])?;
                }
            }
            Ok(())
        }).await
    }

    pub async fn paper_lan(&self,world:&str,player:&str,host:Option<String>,epoch:i64,now_ms:i64)
        ->Result<Option<PaperLanPresence>,DbError>{
        let (w,p)=(world.to_owned(),player.to_owned());
        self.db.read(move|c|{
            member(c,&w,&p)?;
            let Some(host)=host else{return Ok(None);};
            // Recheck the announcing host membership in the same read.
            c.query_one("paper.lan_get",
                "SELECT l.address,l.java_port,l.bedrock_port,l.expires_ms FROM paper_lan_presence l
                 JOIN world_memberships m ON m.world_id=l.world_id AND m.player_uuid=l.host_uuid
                 WHERE l.world_id=? AND l.host_uuid=? AND l.runtime_epoch=? AND l.expires_ms>?
                 AND m.deleted_at IS NULL",
                params![w,host,epoch,now_ms],|r|Ok(PaperLanPresence{
                    runtime_epoch:epoch,endpoint:PaperLanEndpoint{address:r.get(0)?,java_port:r.get(1)?,bedrock_port:r.get(2)?},
                    expires_ms:r.get(3)?
                }))
        }).await
    }
}
