#!/usr/bin/env python3
"""Import the reviewed public snapshot, without copying runtime data or upstream workflows.
Run once in a clean destination checkout; never import a moving branch.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

SOURCE = "07cceddb4aad456e97c886741832ca262fa6e47d"
ORIGIN = "https://github.com/andreadada/sharedworld-p2p"
PROJECT = "https://github.com/andreadada/twoweeksphase"
src, dst = map(lambda p: Path(p).resolve(), sys.argv[1:3])
def git(*args):
    return subprocess.check_output(["git", "-C", str(src), *args])
if git("rev-parse", "HEAD").decode().strip() != SOURCE:
    raise SystemExit("Incorrect source revision")
if (dst / "packages").exists():
    raise SystemExit("Destination already has source; refusing overwrite")

root = {".gitignore", ".dockerignore", "Dockerfile", "LICENSE", "gradlew", "gradlew.bat"}
def allowed(name):
    parts = name.split("/")
    if any(p in {"local", "run", "build", "target", ".gradle", ".idea", "node_modules", "logs", "screenshots", "saves", "worlds"} or p.startswith("run-e2e") or p.startswith(".env") or p == ".dev.vars" for p in parts):
        return False
    if name in root or name.startswith("gradle/") or name == "scripts/probe-mapping-jars.py":
        return True
    if name.startswith("packages/fabric/"):
        rest = parts[2:]
        if rest[0] in {"forge", "neoforge", "modern"}:
            rest = rest[1:]
        return bool(rest) and (rest[0] in {"src", "gradle"} or (len(rest) == 1 and rest[0] in {"build.gradle", "settings.gradle", "gradle.properties", "gradlew", "gradlew.bat", "buckets.json"}))
    if name.startswith("packages/server/"):
        return parts[2] in {"crates", ".cargo", "Cargo.toml", "Cargo.lock", "rust-toolchain.toml", "rustfmt.toml", ".gitignore"}
    if name.startswith("packages/backend/migrations/"):
        return name.endswith(".sql")
    return name == "packages/backend/src/schema.sql"

copied = []
for record in git("ls-tree", "-r", "-z", SOURCE).split(b"\0"):
    if not record:
        continue
    meta, name = record.split(b"\t", 1)
    name = name.decode("utf-8")
    if not allowed(name):
        continue
    mode, kind, oid = meta.decode().split()
    if kind != "blob" or mode not in {"100644", "100755"}:
        raise SystemExit("Unsupported source entry: " + name)
    p = dst / name
    if p.exists() and name != "LICENSE":
        raise SystemExit("Unexpected existing path: " + name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(git("cat-file", "blob", oid))
    p.chmod(0o755 if mode == "100755" else 0o644)
    copied.append(name)
assert len(copied) > 400, len(copied)
assert (dst / "packages/server/Cargo.lock").exists()
assert (dst / "packages/fabric/forge/src/main/resources/META-INF/mods.toml").exists()

def edit(name, transform):
    p = dst / name
    original = p.read_text(encoding="utf-8")
    modified = transform(original)
    if modified == original:
        raise SystemExit("Expected change missing: " + name)
    p.write_text(modified, encoding="utf-8")

def replace_once(s, old, new):
    if s.count(old) != 1:
        raise SystemExit("Anchor missing or ambiguous: " + old[:100])
    return s.replace(old, new, 1)

def replace_method(s, name, next_marker, replacement):
    a = s.index(name)
    b = s.index(next_marker, a)
    return s[:a] + replacement + "\n\n    " + s[b:]

client = "packages/fabric/src/main/java/link/sharedworld/"
# Keep implementation class names and wire format stable for the private overlay.
# Change the actual loader identity, resource namespace and exact config directory.
for p in (dst / "packages/fabric").rglob("*"):
    if not p.is_file():
        continue
    if p.suffix == ".java":
        s = p.read_text(encoding="utf-8")
        new = s.replace('"sharedworld"', '"twoweeksphase"').replace("sharedworld:", "twoweeksphase:")
        new = new.replace("https://api.sharedworld.net", "http://127.0.0.1:8787")
        new = new.replace("https://sharedworld.net/privacy", PROJECT + "/blob/main/docs/SELF-HOSTING.md")
        new = new.replace("https://sharedworld.net/terms", PROJECT + "/blob/main/LICENSE")
        new = new.replace("https://sharedworld.net", PROJECT)
        if new != s:
            p.write_text(new, encoding="utf-8")
    elif p.name == "fabric.mod.json":
        d = json.loads(p.read_text(encoding="utf-8"))
        if d.get("id") == "sharedworld":
            d.update(id="twoweeksphase", name="Two Weeks Phase", description="Self-hosted, friend-hosted Minecraft worlds.")
            p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif p.name in {"mods.toml", "neoforge.mods.toml"}:
        s = p.read_text(encoding="utf-8")
        new = s.replace('modId = "sharedworld"', 'modId = "twoweeksphase"').replace("[[dependencies.sharedworld]]", "[[dependencies.twoweeksphase]]").replace('displayName = "SharedWorld"', 'displayName = "Two Weeks Phase"').replace("Cloud-backed friend-hosted Minecraft worlds.", "Self-hosted, friend-hosted Minecraft worlds.").replace("https://sharedworld.net", PROJECT)
        if new != s:
            p.write_text(new, encoding="utf-8")
    elif p.name == "gradle.properties":
        s = p.read_text(encoding="utf-8")
        p.write_text(s.replace("archives_base_name=sharedworld", "archives_base_name=twoweeksphase"), encoding="utf-8")
    elif p.name == "build.gradle":
        s = p.read_text(encoding="utf-8")
        p.write_text(re.sub(r"(?m)^(\s*)sharedworld\s*\{", r"\1twoweeksphase {", s), encoding="utf-8")
    elif p.suffix == ".json" and p.parent.name == "lang":
        d = json.loads(p.read_text(encoding="utf-8"))
        d = {k: v.replace("SharedWorld", "Two Weeks Phase") if isinstance(v, str) else v for k,v in d.items()}
        d["screen.sharedworld.local_storage_only"] = {"en_us":"Storage managed by the selected server.", "es_es":"Almacenamiento gestionado por el servidor seleccionado.", "ca_es":"Emmagatzematge gestionat pel servidor seleccionat."}.get(p.stem, "Storage managed by the selected server.")
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
for p in list((dst / "packages/fabric").rglob("sharedworld")):
    if p.is_dir() and p.parent.name == "assets":
        p.rename(p.with_name("twoweeksphase"))

# No provider choice or external OAuth requests from the new create wizard.
edit(client + "screen/CreateSharedWorldScreen.java", lambda s: replace_method(
    s, "private void beginStorageAccountCheckOnce() {",
    "@Override\n    protected void repositionElements()",
    """private void beginStorageAccountCheckOnce() {
        if (this.accountCheckStarted) return;
        this.accountCheckStarted = true;
        this.localStorageAvailable = true;
        this.chooseProvider("r2");
    }"""))
# Account deletion remains available; linked-provider controls are not visited.
def settings(s):
    s = replace_method(s, "private void beginAccountCheckOnce() {", "private void updateButtons() {",
        """private void beginAccountCheckOnce() {
        this.accountCheckStarted = true;
        this.accountCheckFinished = true;
        this.updateButtons();
    }""")
    s = replace_method(s, "private void renderStorageDecorations(GuiGraphics guiGraphics) {",
        "/**\n     * Status lines", """private void renderStorageDecorations(GuiGraphics guiGraphics) {
        guiGraphics.drawCenteredString(this.font, Component.translatable("screen.sharedworld.local_storage_only"),
                this.width / 2, this.contentArea.top() + 12, 0xFFB0B0B0);
    }""")
    s = s.replace("            SettingsScreen.this.driveRow.visitButtons(consumer);\n", "").replace("            SettingsScreen.this.s3Row.visitButtons(consumer);\n", "")
    s = s.replace("            SettingsScreen.this.driveRow.layout(centerX, top + 24);\n", "").replace("            SettingsScreen.this.s3Row.layout(centerX, top + 74);\n", "")
    return s.replace("deleteAllButton.setPosition(centerX - 100, top + 108)", "deleteAllButton.setPosition(centerX - 100, top + 38)")
edit(client + "screen/SettingsScreen.java", settings)

# The Rust wire value "r2" currently denotes local filesystem; retain it only
# until the shared protocol and private overlay are refactored together.
edit("packages/server/crates/sw-core/src/config.rs", lambda s: replace_once(replace_once(s,
    "active_storage_provider: StorageProviderType::GoogleDrive,", "active_storage_provider: StorageProviderType::R2,"),
    "s3_link_enabled: true,", "s3_link_enabled: false,"))
edit("packages/server/crates/swcore/src/main.rs", lambda s: replace_once(s,
    "    apply_env_overrides(&mut config);\n    Ok(config)",
    """    apply_env_overrides(&mut config);
    if !args.dev {
        anyhow::ensure!(config.active_storage_provider == sw_contracts::StorageProviderType::R2,
            "Two Weeks Phase self-hosted accepts filesystem storage only");
        anyhow::ensure!(config.relay_base_url.is_none() && !config.s3_link_enabled
            && !config.allow_dev_google_oauth
            && config.google_oauth_client_id.is_none() && config.google_oauth_client_secret.is_none(),
            "External storage accounts and download relays are disabled");
    }
    Ok(config)"""))
edit("packages/server/crates/sw-core/src/service/worlds.rs", lambda s: replace_once(s,
    "    if uses_storage {\n        let ok =",
    """    if uses_storage && svc.storage_provider.provider() == sw_contracts::StorageProviderType::R2 {
        return Err(HttpError::new(400, "external_storage_disabled", "Use server-managed storage."));
    }
    if uses_storage {
        let ok ="""))
# Retain the legacy mock routes only for explicitly enabled testkit integration
# tests; the public production router exposes the local account summary only.
def storage_routes(s):
    s = replace_once(s, "pub fn routes() -> Router<Arc<AppState>> {\n    Router::new()",
        """pub fn routes() -> Router<Arc<AppState>> {
    Router::new().route("/storage/account", get(account))
}

#[cfg(feature = "testkit")]
pub fn legacy_test_routes() -> Router<Arc<AppState>> {
    Router::new()""")
    return s
edit("packages/server/crates/sw-http/src/routes/storage.rs", storage_routes)
edit("packages/server/crates/sw-http/src/app.rs", lambda s: replace_once(s,
    "        .merge(crate::routes::storage::routes())\n", "").replace(
    "    if let Some(extra) = crate::routes::extra_routes() {",
    """    #[cfg(feature = "testkit")]
    let storage_routes = if state.config.test_routes {
        crate::routes::storage::legacy_test_routes()
    } else {
        crate::routes::storage::routes()
    };
    #[cfg(not(feature = "testkit"))]
    let storage_routes = crate::routes::storage::routes();
    router = router.merge(storage_routes);
    if let Some(extra) = crate::routes::extra_routes() {"""))

# No Cloudflare Worker distribution, upstream site, local JAR cache, run
# directories, live worlds, upstream workflow or old deployment config.
assert not (dst / "packages/backend/wrangler.toml").exists()
assert not (dst / "packages/fabric/neoforge/run-e2e-host").exists()
assert not (dst / "pages").exists()
assert (dst / "packages/fabric/src/main/resources/assets/twoweeksphase/lang/en_us.json").exists()
assert '"twoweeksphase"' in (dst / (client + "SharedWorldClient.java")).read_text()
assert '"http://127.0.0.1:8787"' in (dst / (client + "SharedWorldBackendConstants.java")).read_text()
(dst / "UPSTREAM.md").write_text("# Provenance\n\nDerived from [SharedWorld](https://github.com/pmarinroig/sharedworld) via [sharedworld-p2p](" + ORIGIN + ") at " + SOURCE + ". Original MIT license and contributor notices are retained. The new project is independently maintained; it is not an official upstream release.\n", encoding="utf-8")
(dst / "IMPORT_REPORT.json").write_text(json.dumps({"source": ORIGIN, "commit": SOURCE, "copied_files": len(copied), "external_storage_runtime": "disabled in production", "remaining": ["remove legacy provider implementations and tests", "rename wire provider value", "full loader tests", "managed overlay integration", "real two-client handoff"]}, indent=2) + "\n")
print("Imported", len(copied), "allowlisted source files")
