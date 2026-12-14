//! Public self-hosted storage status. External linking is not a production route.

use std::collections::HashMap;
use std::sync::Arc;
use axum::extract::Query;
use axum::response::Response;
use axum::routing::get;
use axum::Router;
use sw_contracts::{StorageAccountSummary, StorageProviderType};
use crate::auth::Auth;
use crate::error::{ok_json, ApiResult};
use crate::state::AppState;

#[cfg(feature = "testkit")]
#[path = "storage_legacy.rs"]
mod legacy;
#[cfg(feature = "testkit")]
pub use legacy::{legacy_test_routes, render_storage_link_page};

pub fn routes() -> Router<Arc<AppState>> {
    Router::new().route("/storage/account", get(local_account))
}

async fn local_account(
    Auth(_ctx): Auth,
    Query(q): Query<HashMap<String, String>>,
) -> ApiResult<Response> {
    if q.get("provider").is_some_and(|p| p != "r2") {
        return Err(sw_core::HttpError::new(400, "external_storage_disabled", "Use server-managed storage.").into());
    }
    Ok(ok_json(&StorageAccountSummary {
        linked: false,
        provider: StorageProviderType::R2,
        email: None,
        healthy: true,
    }))
}

