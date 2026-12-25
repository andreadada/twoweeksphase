//! Separate Paper transfer pilot. Only authenticated members can read; all
//! uploads/publication require the existing coordinator's fenced lease.
use std::{collections::HashMap,sync::Arc};
use axum::{body::{Body,to_bytes},extract::{Path,Request,State,DefaultBodyLimit},http::{header,HeaderMap,HeaderValue,StatusCode},
    response::Response,routing::{get,post,put},Json,Router};
use sw_contracts::*;
use sw_core::{HttpError,service::{paper_transfer as paper,signer::{HOST_TOKEN_HEADER,RUNTIME_EPOCH_HEADER}}};
use crate::{auth::Auth,error::{ok_json,json_response,ApiResult},state::AppState};
use super::param;

type P=Path<HashMap<String,String>>;

pub fn routes()->Router<Arc<AppState>>{
    Router::new()
        .route("/paper/worlds",get(list).post(create))
        .route("/paper/worlds/{worldId}/head",get(head))
        .route("/paper/worlds/{worldId}/lan",get(lan_status).post(update_lan))
        .route("/paper/worlds/{worldId}/usage",get(usage))
        .route("/paper/worlds/{worldId}/discard-unreferenced",post(discard))
        .route("/paper/worlds/{worldId}/revisions",get(history))
        .route("/paper/worlds/{worldId}/revisions/{manifestId}",get(manifest))
        .route("/paper/worlds/{worldId}/revisions/{manifestId}/objects/{digest}",get(object))
        .route("/paper/worlds/{worldId}/lease",post(enter))
        .route("/paper/worlds/{worldId}/progress",post(progress))
        .route("/paper/worlds/{worldId}/renew",post(renew))
        .route("/paper/worlds/{worldId}/cancel",post(cancel))
        .route("/paper/worlds/{worldId}/release",post(release))
        .route("/paper/worlds/{worldId}/plan",post(plan))
        .route("/paper/worlds/{worldId}/objects/{digest}",put(upload))
        .route("/paper/worlds/{worldId}/publish",post(publish))
        .layer(DefaultBodyLimit::max(PAPER_MAX_MANIFEST_BYTES*2+4096))
}

fn private(mut response:Response)->Response{
    response.headers_mut().insert(header::CACHE_CONTROL,HeaderValue::from_static("private, no-store"));
    response.headers_mut().insert(header::X_CONTENT_TYPE_OPTIONS,HeaderValue::from_static("nosniff"));
    response
}
fn reply<T:serde::Serialize>(data:&T)->Response{private(ok_json(data))}

async fn list(State(s):State<Arc<AppState>>,Auth(ctx):Auth)->ApiResult<Response>{
    Ok(reply(&paper::list(&s.svc(),&ctx).await?))
}
async fn create(State(s):State<Arc<AppState>>,Auth(ctx):Auth,Json(req):Json<PaperCreateRequest>)->ApiResult<Response>{
    Ok(private(json_response(StatusCode::CREATED,&paper::create(&s.svc(),&ctx,&req.name).await?)))
}
async fn head(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&serde_json::json!({"worldId":w,"headManifest":paper::head(&s.svc(),&ctx,&w).await?})))
}
async fn history(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::history(&s.svc(),&ctx,&w).await?))
}
async fn manifest(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let id=param(&p,"manifestId")?;
    Ok(reply(&serde_json::json!({"manifestId":id,"manifestJson":paper::manifest(&s.svc(),&ctx,&w,&id).await?})))
}
async fn object(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let id=param(&p,"manifestId")?;
    let digest=param(&p,"digest")?;
    let bytes=paper::object(&s.svc(),&ctx,&w,&id,&digest).await?;
    let len=HeaderValue::from_str(&bytes.len().to_string()).map_err(|_|HttpError::internal("Invalid object length."))?;
    let mut response=Response::new(Body::from(bytes));
    response.headers_mut().insert(header::CONTENT_TYPE,HeaderValue::from_static("application/octet-stream"));
    response.headers_mut().insert(header::CONTENT_LENGTH,len);
    Ok(private(response))
}
async fn enter(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<EnterSessionRequest>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::enter(&s.svc(),&ctx,&w,&req).await?))
}
async fn cancel(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<CancelWaitingRequest>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let svc=s.svc();
    paper::require_workspace(&svc,&ctx,&w).await?;
    sw_core::service::session::cancel_waiting(&svc,&ctx,&w,&req,sw_core::time::now()).await?;
    Ok(reply(&serde_json::json!({"cancelled":true})))
}
async fn renew(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperAuthority>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::renew(&s.svc(),&ctx,&w,&req).await?))
}
async fn progress(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperAuthority>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let result=paper::progress(&s.svc(),&ctx,&w,&req).await?;
    Ok(reply(&serde_json::json!({"phase":result.phase,"runtimeEpoch":result.runtime_epoch,
        "startupDeadlineAt":result.startup_deadline_at})))
}
async fn release(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperAuthority>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let result=paper::release(&s.svc(),&ctx,&w,&req).await?;
    Ok(reply(&serde_json::json!({"worldId":result.world_id,"graceful":result.graceful})))
}
async fn plan(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperCandidateRequest>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::plan(&s.svc(),&ctx,&w,req).await?))
}
async fn publish(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperCandidateRequest>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::publish(&s.svc(),&ctx,&w,req).await?))
}

fn authority(headers:&HeaderMap)->ApiResult<PaperAuthority>{
    let invalid=||HttpError::new(400,"invalid_paper_authority","A current host lease is required.");
    let single=|name:&str|->Result<&str,HttpError>{
        let all=headers.get_all(name);
        let mut values=all.iter();
        let value=values.next().and_then(|v|v.to_str().ok()).filter(|v|!v.is_empty()).ok_or_else(invalid)?;
        if values.next().is_some(){return Err(invalid());}
        Ok(value)
    };
    let epoch=single(RUNTIME_EPOCH_HEADER)?.parse::<i64>().map_err(|_|invalid())?;
    let token=single(HOST_TOKEN_HEADER)?;
    if epoch<0 || token.len()>256 {return Err(invalid().into());}
    Ok(PaperAuthority{runtime_epoch:epoch,host_token:token.to_owned()})
}
async fn upload(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,req:Request)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    let digest=param(&p,"digest")?;
    let svc=s.svc();
    paper::require_workspace(&svc,&ctx,&w).await?;
    let auth=authority(req.headers())?;
    let bytes=to_bytes(req.into_body(),PAPER_CHUNK_BYTES).await.map_err(|_|HttpError::new(413,"paper_object_too_large","Paper object exceeds the pilot chunk limit."))?;
    let created=paper::put(&svc,&ctx,&w,auth,&digest,bytes.to_vec()).await?;
    Ok(reply(&serde_json::json!({"sha256":digest,"stored":created})))
}


async fn usage(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::usage(&s.svc(),&ctx,&w).await?))
}
async fn discard(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperDiscardRequest>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::discard(&s.svc(),&ctx,&w,req).await?))
}


async fn lan_status(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    Ok(reply(&paper::lan_status(&s.svc(),&ctx,&w).await?))
}
async fn update_lan(State(s):State<Arc<AppState>>,Auth(ctx):Auth,p:P,Json(req):Json<PaperLanUpdate>)->ApiResult<Response>{
    let w=param(&p,"worldId")?;
    paper::update_lan(&s.svc(),&ctx,&w,req).await?;
    Ok(reply(&serde_json::json!({"ok":true})))
}
