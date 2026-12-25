//! Opt-in, bounded Paper state exchange. It deliberately never marks a game
//! host live or advertises a join target. All writes reuse the existing
//! coordinator's epoch/token fencing, with a final transaction inside the
//! coordinator lock. The legacy integrated-world protocol is separate.
use sw_contracts::*;
use sw_db::{DbError, repo::{paper::PaperReject, WorldStorageBinding}};
use tokio::sync::Semaphore;

use super::{ServiceContext, runtime_access::*, session, paper_manifest};
use crate::{http_error::{HttpError, HttpResult}, request::RequestContext, realtime::ReleaseHostResult, time};

static WRITERS: Semaphore = Semaphore::const_new(4);
static VERIFIERS: Semaphore = Semaphore::const_new(2);
const TRANSFER_PHASES: &[WorldRuntimePhase] = &[WorldRuntimePhase::HostStarting];

pub fn map_error(error: DbError) -> HttpError {
    if let DbError::Upstream(ref boxed) = error {
        if let Some(reason) = boxed.downcast_ref::<PaperReject>() {
            return match reason {
                PaperReject::Missing=>HttpError::new(404,"paper_not_found","Paper workspace or revision not found."),
                PaperReject::Forbidden=>HttpError::new(403,"forbidden","Paper workspace membership is required."),
                PaperReject::Stale=>HttpError::new(409,"paper_head_changed","The published revision changed."),
                PaperReject::Lineage=>HttpError::new(409,"paper_lineage_invalid","The revision lineage is invalid."),
                PaperReject::Incomplete=>HttpError::new(409,"paper_objects_missing","Required objects are missing."),
                PaperReject::Corrupt=>HttpError::new(422,"paper_object_invalid","Paper object or file verification failed."),
                PaperReject::Capacity=>HttpError::new(507,"paper_capacity","The experimental transfer storage limit was reached."),
            };
        }
    }
    error.into()
}

fn enabled(svc: &ServiceContext) -> HttpResult<()> {
    if !svc.config.paper_transfer_enabled {
        return Err(HttpError::new(404,"paper_disabled","Experimental Paper transfer is not available."));
    }
    Ok(())
}

pub async fn require_workspace(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<()> {
    enabled(svc)?;
    svc.repository.paper_head(world,&ctx.player_uuid).await.map_err(map_error)?;
    Ok(())
}

/// Always enforced, even if the transfer feature is later disabled.
pub async fn require_integrated(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<()> {
    if svc.repository.is_paper_workspace(world).await? {
        require_active_membership(svc,ctx,world).await?;
        return Err(HttpError::new(409,"paper_client_required","Use the experimental Paper Companion for this workspace."));
    }
    Ok(())
}

pub async fn create(svc:&ServiceContext,ctx:&RequestContext,name:&serde_json::Value)->HttpResult<PaperWorkspace>{
    enabled(svc)?;
    if let Some(max)=svc.config.max_active_worlds.filter(|v|*v>0) {
        if svc.repository.count_active_worlds().await? >= max {
            return Err(HttpError::new(503,"world_capacity_reached","World capacity reached."));
        }
    }
    let name=super::worlds::require_valid_world_name(Some(name))?;
    if name.chars().any(|c|c.is_control()) {
        return Err(HttpError::new(400,"invalid_world_name","World name is invalid."));
    }
    let binding=WorldStorageBinding{provider:svc.storage_provider.provider(),storage_account_id:None};
    let world=svc.repository.create_paper_world(&ctx.actor(),&name,&crate::ids::slugify(&name),binding)
        .await.map_err(map_error)?;
    Ok(PaperWorkspace{world_id:world.summary.id,name:world.summary.name,head_manifest:None})
}

pub async fn list(svc:&ServiceContext,ctx:&RequestContext)->HttpResult<Vec<PaperWorkspace>>{
    enabled(svc)?;
    svc.repository.paper_workspaces(&ctx.player_uuid).await.map_err(map_error)
}

pub async fn enter(svc:&ServiceContext,ctx:&RequestContext,world:&str,request:&EnterSessionRequest)->HttpResult<serde_json::Value>{
    require_workspace(svc,ctx,world).await?;
    let actor=session_actor_of(svc,ctx,world).await?;
    let waiter=request.waiter_session_id.clone();
    let ack=request.acknowledge_unclean_shutdown==Some(true);
    // Unlike the integrated mod, the desktop pilot cannot safely reattach
    // to a running process on another computer with the same account.
    svc.realtime.registry.call(world,move|c|Box::pin(async move{
        let now=time::now();
        let status=c.runtime_status(&actor,now).await?;
        if status.host_uuid.as_deref()==Some(actor.player_uuid.as_str()) {
            return Err(HttpError::new(409,"paper_lease_in_use","This account already holds the workspace lease."));
        }
        let result=c.enter_session(&actor,waiter.as_deref(),ack,now).await?;
        Ok(serde_json::json!({"action":result.action,"assignment":result.assignment,
            "waiterSessionId":result.waiter_session_id,"phase":result.runtime.phase,
            "runtimeEpoch":result.runtime.runtime_epoch}))
    })).await
}

pub async fn renew(svc:&ServiceContext,ctx:&RequestContext,world:&str,authority:&PaperAuthority)->HttpResult<serde_json::Value>{
    require_workspace(svc,ctx,world).await?;
    // No join target: reserve the coordinator while a local LAN pilot plays,
    // but do not advertise a routable gameplay endpoint or mark it live.
    let result=session::heartbeat_host(svc,ctx,world,&HeartbeatRequest{
        runtime_epoch:Some(authority.runtime_epoch),host_token:Some(authority.host_token.clone()),
        join_target:None,minecraft_version:None},time::now()).await?;
    // The response flattens status; avoid depending on a field layout here.
    let value=serde_json::to_value(result).map_err(|_|HttpError::internal("Runtime status unavailable."))?;
    Ok(serde_json::json!({"phase":value["phase"],"runtimeEpoch":value["runtimeEpoch"]}))
}

pub async fn progress(svc:&ServiceContext,ctx:&RequestContext,world:&str,authority:&PaperAuthority)->HttpResult<WorldRuntimeStatus>{
    require_workspace(svc,ctx,world).await?;
    session::set_host_startup_progress(svc,ctx,world,&HostStartupProgressRequest{
        runtime_epoch:Some(authority.runtime_epoch),host_token:Some(authority.host_token.clone()),
        label:Some("Preparing Paper revision".into()),mode:Some(StartupProgressMode::Indeterminate),fraction:None},time::now()).await
}

pub async fn release(svc:&ServiceContext,ctx:&RequestContext,world:&str,authority:&PaperAuthority)->HttpResult<ReleaseHostResult>{
    require_workspace(svc,ctx,world).await?;
    // The pilot has no live game. Unpublished uploads are never authoritative,
    // so cancellation can safely release the startup lease gracefully.
    session::release_host(svc,ctx,world,&ReleaseHostRequest{snapshot_id:None,
        graceful:Some(serde_json::Value::Bool(true)),runtime_epoch:Some(authority.runtime_epoch),
        host_token:Some(authority.host_token.clone())},time::now()).await
}

pub async fn plan(svc:&ServiceContext,ctx:&RequestContext,world:&str,request:PaperCandidateRequest)->HttpResult<PaperPlan>{
    require_workspace(svc,ctx,world).await?;
    require_host_authority(svc,ctx,world,Some(request.runtime_epoch),Some(&request.host_token),TRANSFER_PHASES,time::now()).await?;
    let candidate=paper_manifest::validate(world,request.manifest_json)?;
    svc.repository.paper_plan(world,&ctx.player_uuid,candidate).await.map_err(map_error)
}

pub async fn put(svc:&ServiceContext,ctx:&RequestContext,world:&str,authority:PaperAuthority,digest:&str,bytes:Vec<u8>)->HttpResult<bool>{
    require_workspace(svc,ctx,world).await?;
    if !paper_manifest::digest(digest) || bytes.is_empty() || bytes.len()>PAPER_CHUNK_BYTES ||
        paper_manifest::sha(&bytes)!=digest {
        return Err(HttpError::new(422,"paper_object_invalid","Paper object digest or size mismatch."));
    }
    let actor=session_actor_of(svc,ctx,world).await?;
    let repo=svc.repository.clone();
    let (w,p,d)=(world.to_owned(),ctx.player_uuid.clone(),digest.to_owned());
    let permit=WRITERS.try_acquire().map_err(|_|HttpError::new(429,"paper_busy","Paper upload is busy."))?;
    let realtime=svc.realtime.clone();
    tokio::spawn(async move {
        let _permit=permit;
        let wid=w.clone();
        realtime.registry.call(&wid,move|c|Box::pin(async move{
            c.validate_host_authority(&actor,Some(authority.runtime_epoch),Some(&authority.host_token),TRANSFER_PHASES,time::now()).await?;
            repo.paper_put(&w,&p,&d,bytes).await.map_err(map_error)
        })).await
    }).await.map_err(|_|HttpError::new(500,"paper_task_failed","Transfer task failed."))?
}

pub async fn publish(svc:&ServiceContext,ctx:&RequestContext,world:&str,request:PaperCandidateRequest)->HttpResult<PaperRevisionSummary>{
    require_workspace(svc,ctx,world).await?;
    require_host_authority(svc,ctx,world,Some(request.runtime_epoch),Some(&request.host_token),TRANSFER_PHASES,time::now()).await?;
    let permit=VERIFIERS.try_acquire().map_err(|_|HttpError::new(429,"paper_busy","Paper verification is busy."))?;
    let candidate=paper_manifest::validate(world,request.manifest_json)?;
    let actor=session_actor_of(svc,ctx,world).await?;
    let repo=svc.repository.clone();
    let realtime=svc.realtime.clone();
    let (w,p)=(world.to_owned(),ctx.player_uuid.clone());
    // Detached task retains both permit and coordinator lock even if HTTP disconnects.
    tokio::spawn(async move {
        let _permit=permit;
        repo.paper_verify(&w,&p,candidate.clone()).await.map_err(map_error)?;
        let wid=w.clone();
        realtime.registry.call(&wid,move|c|Box::pin(async move{
            c.validate_host_authority(&actor,Some(request.runtime_epoch),Some(&request.host_token),TRANSFER_PHASES,time::now()).await?;
            repo.paper_publish(&w,&p,candidate).await.map_err(map_error)
        })).await
    }).await.map_err(|_|HttpError::new(500,"paper_task_failed","Publication task failed."))?
}

pub async fn head(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<Option<String>>{
    enabled(svc)?;
    svc.repository.paper_head(world,&ctx.player_uuid).await.map_err(map_error)
}
pub async fn history(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<Vec<PaperRevisionSummary>>{
    enabled(svc)?;
    svc.repository.paper_history(world,&ctx.player_uuid).await.map_err(map_error)
}
pub async fn manifest(svc:&ServiceContext,ctx:&RequestContext,world:&str,id:&str)->HttpResult<String>{
    require_workspace(svc,ctx,world).await?;
    if !paper_manifest::digest(id) {return Err(HttpError::new(400,"invalid_paper_id","Invalid revision identifier."));}
    let raw=svc.repository.paper_manifest(world,&ctx.player_uuid,id).await.map_err(map_error)?;
    if paper_manifest::sha(raw.as_bytes())!=id {return Err(HttpError::new(502,"paper_manifest_corrupt","Stored manifest is invalid."));}
    Ok(raw)
}
pub async fn object(svc:&ServiceContext,ctx:&RequestContext,world:&str,id:&str,digest:&str)->HttpResult<Vec<u8>>{
    require_workspace(svc,ctx,world).await?;
    if !paper_manifest::digest(id)||!paper_manifest::digest(digest){
        return Err(HttpError::new(400,"invalid_paper_id","Invalid revision or object identifier."));
    }
    svc.repository.paper_object(world,&ctx.player_uuid,id,digest).await.map_err(map_error)
}


pub async fn usage(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<PaperUsage>{
    enabled(svc)?;
    svc.repository.paper_usage(world,&ctx.player_uuid).await.map_err(map_error)
}

pub async fn discard(svc:&ServiceContext,ctx:&RequestContext,world:&str,request:PaperDiscardRequest)
    ->HttpResult<PaperDiscardResult>{
    require_workspace(svc,ctx,world).await?;
    if !request.confirm_discard || request.expected_head.as_ref().is_some_and(|id|!paper_manifest::digest(id)){
        return Err(HttpError::new(400,"paper_discard_review_required","Explicit review and a valid expected head are required."));
    }
    let actor=session_actor_of(svc,ctx,world).await?;
    let repo=svc.repository.clone();
    let realtime=svc.realtime.clone();
    let (w,p)=(world.to_owned(),ctx.player_uuid.clone());
    let permit=WRITERS.try_acquire().map_err(|_|HttpError::new(429,"paper_busy","Paper storage is busy."))?;
    tokio::spawn(async move{
        let _permit=permit;
        let wid=w.clone();
        realtime.registry.call(&wid,move|c|Box::pin(async move{
            c.validate_host_authority(&actor,Some(request.runtime_epoch),Some(&request.host_token),TRANSFER_PHASES,time::now()).await?;
            repo.paper_discard_unreferenced(&w,&p,request.expected_head).await.map_err(map_error)
        })).await
    }).await.map_err(|_|HttpError::new(500,"paper_task_failed","Cleanup task failed."))?
}


const LAN_ANNOUNCEMENT_MS:i64=12_000;
fn private_lan(endpoint:&PaperLanEndpoint)->bool{
    let Ok(ip)=endpoint.address.parse::<std::net::Ipv4Addr>() else{return false;};
    ip.is_private() && endpoint.address==ip.to_string() && endpoint.java_port>=1024 &&
        endpoint.bedrock_port.is_none_or(|p|p>=1024&&p!=endpoint.java_port)
}

/// A member can see an opt-in private LAN hint only for the current host
/// epoch. No public target, credential or proof of actual game readiness.
pub async fn lan_status(svc:&ServiceContext,ctx:&RequestContext,world:&str)->HttpResult<serde_json::Value>{
    require_workspace(svc,ctx,world).await?;
    let actor=session_actor_of(svc,ctx,world).await?;
    let repo=svc.repository.clone();
    let (w,p)=(world.to_owned(),ctx.player_uuid.clone());
    svc.realtime.registry.call(world,move|c|Box::pin(async move{
        let now=time::now();
        let status=c.runtime_status(&actor,now).await?;
        let host=if status.phase==WorldRuntimePhase::HostStarting{status.host_uuid}else{None};
        let presence=repo.paper_lan(&w,&p,host,status.runtime_epoch,time::to_millis(now)).await.map_err(map_error)?;
        Ok(serde_json::json!({"worldId":w,"phase":status.phase,"runtimeEpoch":status.runtime_epoch,
            "lan":presence,"internetGateway":false}))
    })).await
}

pub async fn update_lan(svc:&ServiceContext,ctx:&RequestContext,world:&str,request:PaperLanUpdate)->HttpResult<()>{
    require_workspace(svc,ctx,world).await?;
    if request.endpoint.as_ref().is_some_and(|e|!private_lan(e)){
        return Err(HttpError::new(400,"invalid_paper_lan","Only explicit private IPv4 LAN endpoints are allowed."));
    }
    let actor=session_actor_of(svc,ctx,world).await?;
    let repo=svc.repository.clone();
    let realtime=svc.realtime.clone();
    let (w,p)=(world.to_owned(),ctx.player_uuid.clone());
    let permit=WRITERS.try_acquire().map_err(|_|HttpError::new(429,"paper_busy","Paper storage is busy."))?;
    tokio::spawn(async move{
        let _permit=permit;
        let wid=w.clone();
        realtime.registry.call(&wid,move|c|Box::pin(async move{
            let now=time::now();
            c.validate_host_authority(&actor,Some(request.runtime_epoch),Some(&request.host_token),TRANSFER_PHASES,now).await?;
            repo.paper_set_lan(&w,&p,request.runtime_epoch,request.endpoint,
                time::to_millis(now).saturating_add(LAN_ANNOUNCEMENT_MS)).await.map_err(map_error)
        })).await
    }).await.map_err(|_|HttpError::new(500,"paper_task_failed","LAN update failed."))?
}
