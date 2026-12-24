//! Actual public HTTP router + SQLite + filesystem. No legacy providers,
//! external credentials or test-only HTTP routes are involved.
use std::path::PathBuf;
use std::sync::Arc;
use serde_json::{json, Value};
use sw_core::Config;
use sw_http::bootstrap::{build_inner, open_db, BootOptions};
use sw_http::{build_router, AppState};

struct Sandbox(PathBuf);
impl Sandbox {
    fn new() -> Self {
        let path = std::env::temp_dir().join(format!("twp-fencing-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
}
impl Drop for Sandbox {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

struct Server {
    base: String,
    client: reqwest::Client,
    task: tokio::task::JoinHandle<()>,
}
impl Drop for Server {
    fn drop(&mut self) {
        self.task.abort();
    }
}

impl Server {
    async fn start(root: &Sandbox) -> Self {
        let mut config = Config::dev();
        config.test_routes = false;
        config.fs_blob_root = Some(root.0.join("blobs"));
        let config = Arc::new(config);
        let opts = BootOptions {
            config: config.clone(),
            db_path: Some(root.0.join("twoweeksphase.db")),
            db_readers: 1,
            start_realtime_loops: false,
            seed_test_players: true,
        };
        let db = open_db(&opts).unwrap();
        let inner = build_inner(&opts, db, None).await.unwrap();
        let app = build_router(AppState::new(inner, config));
        let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
        let client = reqwest::Client::builder().timeout(std::time::Duration::from_secs(10))
            .build().unwrap();
        Self { base, client, task }
    }

    async fn login(&self, uuid: &str, name: &str) -> String {
        let response = self.client.post(format!("{}/auth/dev-complete", self.base))
            .json(&json!({"playerUuid":uuid,"playerName":name,"secret":"dev-secret"}))
            .send().await.unwrap();
        assert_eq!(response.status(), 200);
        response.json::<Value>().await.unwrap()["token"].as_str().unwrap().to_owned()
    }

    async fn post(&self, path: &str, session: &str, body: Value) -> (u16, Value) {
        let response = self.client.post(format!("{}{path}", self.base))
            .header("x-sharedworld-version", "0.5.5")
            .bearer_auth(session).json(&body).send().await.unwrap();
        let status = response.status().as_u16();
        let body = response.json().await.unwrap();
        (status, body)
    }

    async fn get(&self, path: &str, session: &str) -> (u16, Value) {
        let response = self.client.get(format!("{}{path}", self.base))
            .header("x-sharedworld-version", "0.5.5")
            .bearer_auth(session).send().await.unwrap();
        let status = response.status().as_u16();
        (status, response.json().await.unwrap())
    }

    async fn create(&self, session: &str) -> (String, Value) {
        let (status, body) = self.post("/worlds", session, json!({"name":"Fencing test world"})).await;
        assert_eq!(status, 201, "{body}");
        (body["world"]["id"].as_str().unwrap().to_owned(), body["initialUploadAssignment"].clone())
    }

    async fn join(&self, world: &str, owner: &str, guest: &str) {
        let (status, body) = self.post(&format!("/worlds/{world}/invites"), owner, json!({})).await;
        assert_eq!(status, 201, "{body}");
        let (status, body) = self.post("/invites/redeem", guest, json!({"code":body["code"]})).await;
        assert_eq!(status, 200, "{body}");
    }

    async fn world_post(&self, world: &str, route: &str, session: &str, body: Value) -> (u16, Value) {
        self.post(&format!("/worlds/{world}/{route}"), session, body).await
    }

    async fn runtime(&self, world: &str, session: &str) -> Value {
        let (status, body) = self.get(&format!("/worlds/{world}/runtime"), session).await;
        assert_eq!(status, 200, "{body}");
        body
    }

    async fn stop(&mut self) {
        self.task.abort();
        let _ = (&mut self.task).await;
    }
}

fn authority(assignment: &Value) -> Value {
    json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"]})
}

fn heartbeat(assignment: &Value, target: &str) -> Value {
    json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"],"joinTarget":target})
}

fn release(assignment: &Value, graceful: bool) -> Value {
    json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"],"graceful":graceful})
}

fn assert_ok(result: (u16, Value)) -> Value {
    assert_eq!(result.0, 200, "{}", result.1);
    result.1
}

fn assert_denied(result: (u16, Value)) {
    assert!((400..500).contains(&result.0), "Expected client error: {} {}", result.0, result.1);
}

#[tokio::test]
async fn simultaneous_takeover_mints_only_one_new_authority_and_fences_old_host() {
    let root = Sandbox::new();
    let server = Server::start(&root).await;
    let owner = server.login("owner-uuid", "Owner").await;
    let guest = server.login("guest-uuid", "Guest").await;
    let third = server.login("third-uuid", "Third").await;
    let (world, old) = server.create(&owner).await;
    server.join(&world, &owner, &guest).await;
    server.join(&world, &owner, &third).await;
    let initial = assert_ok(server.world_post(&world, "heartbeat", &owner, heartbeat(&old, "join.example:25565")).await);
    assert_eq!(initial["phase"], "host-live");
    // Neither a second member nor a token copied from the original host
    // permits a second live host.
    let joined = assert_ok(server.world_post(&world, "session/enter", &guest, json!({})).await);
    assert_eq!(joined["action"], "connect");
    assert!(joined["assignment"].is_null());
    assert_denied(server.world_post(&world, "heartbeat", &guest, heartbeat(&old, "guest.example:25565")).await);
    assert_ok(server.world_post(&world, "begin-finalization", &owner, authority(&old)).await);
    assert_ok(server.world_post(&world, "release-host", &owner, release(&old, true)).await);
    let (a, b) = tokio::join!(
        server.world_post(&world, "session/enter", &guest, json!({})),
        server.world_post(&world, "session/enter", &third, json!({}))
    );
    let a = assert_ok(a);
    let b = assert_ok(b);
    let (winner, loser, assignment, waiting) = if a["action"] == "host" {
        (&guest, &third, &a["assignment"], &b)
    } else {
        assert_eq!(b["action"], "host");
        (&third, &guest, &b["assignment"], &a)
    };
    assert_eq!(waiting["action"], "wait");
    assert!(waiting["assignment"].is_null());
    assert!(assignment["runtimeEpoch"].as_i64().unwrap() > old["runtimeEpoch"].as_i64().unwrap());
    assert_ne!(assignment["hostToken"], old["hostToken"]);
    assert_denied(server.world_post(&world, "heartbeat", loser, heartbeat(assignment, "wrong.example:25565")).await);
    assert_ok(server.world_post(&world, "heartbeat", winner, heartbeat(assignment, "new.example:25565")).await);

    for route in ["heartbeat", "begin-finalization", "uploads/prepare", "uploads/finalize-snapshot"] {
        let response = server.world_post(&world, route, &owner, authority(&old)).await;
        assert!((400..500).contains(&response.0), "{route}: {}", response.1);
        assert_eq!(response.1["error"], "host_not_active", "{route}");
    }
    // The old epoch was already released cleanly; the backend intentionally
    // accepts a replay as a no-op even while the next epoch is live. It must
    // never retire the new host or introduce an unclean-shutdown warning.
    let before_replay = server.runtime(&world, winner).await;
    assert_ok(server.world_post(&world, "release-host", &owner, release(&old, false)).await);
    let current = server.runtime(&world, winner).await;
    assert_eq!(current["runtimeEpoch"], before_replay["runtimeEpoch"]);
    assert_eq!(current["hostUuid"], before_replay["hostUuid"]);
    assert_eq!(current["uncleanShutdownWarning"], before_replay["uncleanShutdownWarning"]);
    assert!(current["uncleanShutdownWarning"].is_null());
    // Replayed release did not invalidate the winner's token either.
    assert_ok(server.world_post(&world, "heartbeat", winner, heartbeat(assignment, "new.example:25565")).await);
    assert_eq!(current["runtimeEpoch"], assignment["runtimeEpoch"]);
    assert_eq!(current["hostUuid"], assignment["playerUuid"]);
    assert_eq!(current["phase"], "host-live");
    assert_eq!(current["joinTarget"], "new.example:25565");
}

#[tokio::test]
async fn unclean_release_warning_survives_backend_restart_and_requires_acknowledgement() {
    let root = Sandbox::new();
    let mut server = Server::start(&root).await;
    let owner = server.login("owner-uuid", "Owner").await;
    let guest = server.login("guest-uuid", "Guest").await;
    let (world, old) = server.create(&owner).await;
    server.join(&world, &owner, &guest).await;
    assert_ok(server.world_post(&world, "heartbeat", &owner, heartbeat(&old, "join.example:25565")).await);
    assert_ok(server.world_post(&world, "begin-finalization", &owner, authority(&old)).await);
    assert_ok(server.world_post(&world, "release-host", &owner, release(&old, false)).await);
    server.stop().await;
    drop(server);

    // Reopen the same real SQLite data and log in again. No in-memory test
    // coordinator survives between these two server instances.
    let server = Server::start(&root).await;
    let owner = server.login("owner-uuid", "Owner").await;
    let guest = server.login("guest-uuid", "Guest").await;
    let warn = assert_ok(server.world_post(&world, "session/enter", &guest, json!({})).await);
    assert_eq!(warn["action"], "warn-host");
    assert!(warn["assignment"].is_null());
    assert_eq!(warn["runtime"]["uncleanShutdownWarning"]["hostUuid"], "owner-uuid");
    let accepted = assert_ok(server.world_post(&world, "session/enter", &guest,
        json!({"acknowledgeUncleanShutdown":true})).await);
    assert_eq!(accepted["action"], "host");
    let new = &accepted["assignment"];
    assert!(new["runtimeEpoch"].as_i64().unwrap() > old["runtimeEpoch"].as_i64().unwrap());
    assert_denied(server.world_post(&world, "heartbeat", &owner, heartbeat(&old, "old.example:25565")).await);
    assert_ok(server.world_post(&world, "heartbeat", &guest, heartbeat(new, "new.example:25565")).await);
    let runtime = server.runtime(&world, &guest).await;
    assert_eq!(runtime["hostUuid"], "guest-uuid");
    assert_eq!(runtime["runtimeEpoch"], new["runtimeEpoch"]);
}

#[tokio::test]
async fn revision_comparison_is_membership_scoped_and_read_only() {
    let root = Sandbox::new();
    let server = Server::start(&root).await;
    let owner = server.login("owner-uuid", "Owner").await;
    let guest = server.login("guest-uuid", "Guest").await;
    let third = server.login("third-uuid", "Third").await;
    let (world, assignment) = server.create(&owner).await;
    server.join(&world, &owner, &guest).await;
    let initial = assert_ok(server.world_post(&world, "uploads/finalize-snapshot", &owner,
        json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"],
            "files":[],"packs":[]})).await);
    let sid = initial["snapshotId"].as_str().unwrap();
    let path = format!("/worlds/{world}/snapshots/compare/{sid}/{sid}");

    let anonymous = server.client.get(format!("{}{path}", server.base)).send().await.unwrap();
    assert_eq!(anonymous.status(), 401);
    assert_eq!(server.get(&path, &third).await.0, 403);
    let response = server.client.get(format!("{}{path}", server.base))
        .bearer_auth(&guest).send().await.unwrap();
    assert_eq!(response.status(), 200);
    assert_eq!(response.headers().get("cache-control").unwrap().to_str().unwrap(), "private, no-store");
    let body: Value = response.json().await.unwrap();
    assert_eq!(body["worldId"], world);
    assert_eq!(body["beforeSnapshotId"], sid);
    assert_eq!(body["afterSnapshotId"], sid);
    assert_eq!(body["totals"]["modified"]["files"], 0);
    assert!(body.get("files").is_none());
    assert!(body.get("packs").is_none());
    assert_eq!(server.get(&format!("/worlds/{world}/snapshots/compare/{sid}/missing"), &owner).await.0, 404);
    assert_eq!(server.post(&path, &owner, json!({})).await.0, 404);

    let (other, _) = server.create(&third).await;
    assert_eq!(server.get(&format!("/worlds/{other}/snapshots/compare/{sid}/{sid}"), &third).await.0, 404);
    // Removing access must make a previously usable comparison unavailable.
    let revoked = server.client.delete(format!("{}/worlds/{world}/members/guest-uuid", server.base))
        .bearer_auth(&owner).header("x-sharedworld-version", "0.5.5").send().await.unwrap();
    assert!(revoked.status().is_success());
    assert_eq!(server.get(&path, &guest).await.0, 403);
}


// Upload real synthetic bytes through the production-shaped filesystem
// route, then compare packed member metadata (not gameplay or a real pack
// format acceptance test). The load generator uses this same wire shape.
async fn upload_comparison_fixture(
    server: &Server, world: &str, session: &str, assignment: &Value,
    bytes: &'static [u8], hash: &str, base: Option<&str>,
) -> String {
    let member = json!({"path":"region/r.0.0.mca","hash":hash,
        "size":bytes.len(),"contentType":"application/octet-stream"});
    let descriptor = json!({"packId":"non-region","hash":hash,
        "size":bytes.len(),"fileCount":1,"files":[member.clone()]});
    let plan = assert_ok(server.world_post(world, "uploads/prepare", session,
        json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"],
            "files":[],"nonRegionPack":descriptor,"regionBundles":[]})).await);
    let entry = &plan["nonRegionPackUpload"];
    let key = entry["fullStorageKey"].as_str().or(entry["storageKey"].as_str()).unwrap();
    if entry["alreadyPresent"] != true {
        let signed = if entry["fullUpload"].is_object() { &entry["fullUpload"] } else { &entry["upload"] };
        let url = signed["url"].as_str().unwrap();
        assert!(url.starts_with(&format!("{}/", server.base)));
        let mut req = server.client.put(url).bearer_auth(session)
            .header("content-type", "application/octet-stream");
        if let Some(headers) = signed["headers"].as_object() {
            for (name, value) in headers {
                req = req.header(name.as_str(), value.as_str().unwrap());
            }
        }
        let response = req.body(bytes.to_vec()).send().await.unwrap();
        assert!(response.status().is_success(), "fixture upload failed: {}", response.status());
    }
    let snapshot = assert_ok(server.world_post(world, "uploads/finalize-snapshot", session,
        json!({"runtimeEpoch":assignment["runtimeEpoch"],"hostToken":assignment["hostToken"],
            "baseSnapshotId":base,"dataVersion":4325,"minecraftVersion":"1.21.11","files":[],
            "packs":[{"packId":"non-region","hash":hash,"size":bytes.len(),
                "storageKey":key,"transferMode":"pack-full","chainDepth":0,"files":[member]}]})).await);
    snapshot["snapshotId"].as_str().unwrap().to_owned()
}

#[tokio::test]
async fn revision_comparison_reads_packed_members_from_real_storage() {
    let root = Sandbox::new();
    let server = Server::start(&root).await;
    let owner = server.login("owner-uuid", "Owner").await;
    let (world, assignment) = server.create(&owner).await;
    let first = upload_comparison_fixture(&server, &world, &owner, &assignment,
        b"fixture-old", "c0b9a244235c3a8ca858d96323f6b438b59a36accc7a4dc3559ac91314968188", None).await;
    assert_ok(server.world_post(&world, "heartbeat", &owner,
        heartbeat(&assignment, "fixture.example:25565")).await);
    let second = upload_comparison_fixture(&server, &world, &owner, &assignment,
        b"fixture-new-long", "283ddf290c29a574d14b3e894a44458139cadb6a6ae97a252946bba51a60dd48",
        Some(&first)).await;
    let compared = assert_ok(server.get(&format!("/worlds/{world}/snapshots/compare/{first}/{second}"), &owner).await);
    assert_eq!(compared["totals"]["modified"]["files"], 1);
    assert_eq!(compared["totals"]["modified"]["beforeBytes"], 11);
    assert_eq!(compared["totals"]["modified"]["afterBytes"], 16);
    assert_eq!(compared["categories"]["regions"]["modified"]["files"], 1);
    assert!(!compared.to_string().contains("r.0.0.mca"));
    let reverse = assert_ok(server.get(&format!("/worlds/{world}/snapshots/compare/{second}/{first}"), &owner).await);
    assert_eq!(reverse["totals"]["modified"]["beforeBytes"], 16);
    assert_eq!(reverse["totals"]["modified"]["afterBytes"], 11);
    let retained = assert_ok(server.get(&format!("/worlds/{world}/snapshots"), &owner).await);
    assert_eq!(retained.as_array().unwrap().len(), 2);
}
