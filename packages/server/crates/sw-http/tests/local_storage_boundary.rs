//! Production-shaped HTTP regression: no user-supplied external storage routes.
use std::sync::Arc;

use serde_json::{json, Value};
use sw_core::Config;
use sw_http::bootstrap::{build_inner, open_db, BootOptions};
use sw_http::{build_router, AppState};

#[tokio::test]
async fn local_storage_is_the_only_public_storage_path() {
    // Dev authentication is explicitly enabled only in this ephemeral test.
    let mut config = Config::dev();
    config.test_routes = false;
    config.fs_blob_root = Some(std::env::temp_dir().join(format!("twp-boundary-{}", uuid::Uuid::new_v4())));
    let config = Arc::new(config);
    let opts = BootOptions {
        config: config.clone(), db_path: None, db_readers: 0,
        start_realtime_loops: false, seed_test_players: true,
    };
    let inner = build_inner(&opts, open_db(&opts).unwrap(), None).await.unwrap();
    let app = build_router(AppState::new(inner, config));
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    let client = reqwest::Client::builder().timeout(std::time::Duration::from_secs(10)).build().unwrap();

    let unauthorized = client.get(format!("{base}/storage/account")).send().await.unwrap();
    assert_eq!(unauthorized.status(), 401);
    let response = client.post(format!("{base}/auth/dev-complete"))
        .json(&json!({"playerUuid":"owner-uuid","playerName":"Owner","secret":"dev-secret"}))
        .send().await.unwrap();
    assert_eq!(response.status(), 200);
    let login: Value = response.json().await.unwrap();
    let token = login["token"].as_str().unwrap();
    let response = client.get(format!("{base}/storage/account")).bearer_auth(token).send().await.unwrap();
    assert_eq!(response.status(), 200);
    let account: Value = response.json().await.unwrap();
    assert_eq!(account["provider"], "r2");
    assert_eq!(account["linked"], false);
    assert_eq!(account["healthy"], true);

    for provider in ["google-drive", "s3", "unknown"] {
        let response = client.get(format!("{base}/storage/account?provider={provider}"))
            .bearer_auth(token).send().await.unwrap();
        assert_eq!(response.status(), 400);
        assert_eq!(response.json::<Value>().await.unwrap()["error"], "external_storage_disabled");
    }
    for (method, path) in [
        (reqwest::Method::DELETE, "/storage/account"),
        (reqwest::Method::POST, "/storage/link-sessions"),
        (reqwest::Method::GET, "/storage/link-sessions/old"),
        (reqwest::Method::POST, "/storage/link-sessions/old/cancel"),
        (reqwest::Method::GET, "/storage/google/callback"),
        (reqwest::Method::GET, "/storage/s3/link"),
        (reqwest::Method::POST, "/storage/s3/link"),
        (reqwest::Method::GET, "/__test/health"),
        (reqwest::Method::POST, "/__test/reset"),
    ] {
        let response = client.request(method.clone(), format!("{base}{path}"))
            .bearer_auth(token).send().await.unwrap();
        assert_eq!(response.status(), 404, "{method} {path}");
    }

    for request in [
        json!({"name":"Blocked account","useLinkedStorageAccount":true,"linkedStorageProvider":"s3"}),
        json!({"name":"Blocked session","storageLinkSessionId":"old-session"}),
    ] {
        let response = client.post(format!("{base}/worlds")).bearer_auth(token)
            .header("x-sharedworld-version", "0.5.5").json(&request).send().await.unwrap();
        assert_eq!(response.status(), 400);
        assert_eq!(response.json::<Value>().await.unwrap()["error"], "external_storage_disabled");
    }
    let response = client.post(format!("{base}/worlds")).bearer_auth(token)
        .header("x-sharedworld-version", "0.5.5").json(&json!({"name":"Local world"}))
        .send().await.unwrap();
    assert_eq!(response.status(), 201, "local creation should still work");
    server.abort();
    let _ = server.await;
}
