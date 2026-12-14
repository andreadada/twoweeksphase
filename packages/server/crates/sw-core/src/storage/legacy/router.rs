//! Compatibility-only external provider routing. Never compiled into the default engine.

use std::sync::Arc;
use sw_db::Repository;
use crate::config::Config;
use super::*;

/// The per-binding router; `ACTIVE_STORAGE_PROVIDER` only picks the default
/// for new unlinked worlds (`createStorageProvider`).
pub fn create_storage_provider(
    config: &Arc<Config>,
    repo: &Repository,
    http: reqwest::Client,
) -> Arc<RoutingStorageProvider> {
    create_storage_provider_with_r2(config, repo, http, None)
}

/// Optional operator-supplied replacement for the R2/filesystem binding.
/// The default constructor retains the local filesystem for self-hosting.
pub fn create_storage_provider_with_r2(
    config: &Arc<Config>,
    repo: &Repository,
    http: reqwest::Client,
    managed_r2: Option<Arc<dyn StorageProvider>>,
) -> Arc<RoutingStorageProvider> {
    Arc::new(RoutingStorageProvider {
        managed_r2,
        default_provider: config.active_storage_provider,
        drive: drive::GoogleDriveStorageProvider::new(repo.clone(), config.clone(), http.clone()),
        s3: s3::S3StorageProvider::new(repo.clone(), http, config.signed_url_ttl_seconds),
        fs: Arc::new(fs::FsStorageProvider::new(
            config.fs_blob_root.clone().unwrap_or_else(|| std::path::PathBuf::from("./blobs")),
        )),
    })
}

/// Dispatches every storage call on the binding's provider, so one process
/// serves Drive worlds, S3 worlds, and fs/R2 worlds at once.
pub struct RoutingStorageProvider {
    default_provider: StorageProviderType,
    drive: drive::GoogleDriveStorageProvider,
    s3: s3::S3StorageProvider,
    fs: Arc<fs::FsStorageProvider>,
    managed_r2: Option<Arc<dyn StorageProvider>>,
}

impl RoutingStorageProvider {
    fn route(&self, binding: &StorageBinding) -> &dyn StorageProvider {
        match binding.provider {
            StorageProviderType::GoogleDrive => &self.drive,
            StorageProviderType::S3 => &self.s3,
            StorageProviderType::R2 => match &self.managed_r2 {
                Some(remote) => remote.as_ref(),
                None => self.fs.as_ref(),
            },
        }
    }

    /// The fs provider handle (tests and the R2 dev mode read blobs directly).
    pub fn fs_provider(&self) -> Arc<fs::FsStorageProvider> {
        self.fs.clone()
    }
}

#[async_trait]
impl StorageProvider for RoutingStorageProvider {
    fn provider(&self) -> StorageProviderType {
        self.default_provider
    }

    async fn exists(&self, binding: &StorageBinding, storage_key: &str) -> HttpResult<bool> {
        self.route(binding).exists(binding, storage_key).await
    }

    async fn put(
        &self,
        binding: &StorageBinding,
        storage_key: &str,
        body: PutBody,
        content_type: &str,
    ) -> HttpResult<()> {
        self.route(binding).put(binding, storage_key, body, content_type).await
    }

    async fn get(
        &self,
        binding: &StorageBinding,
        storage_key: &str,
        range: Option<&BlobRange>,
    ) -> HttpResult<Option<StoredBlob>> {
        self.route(binding).get(binding, storage_key, range).await
    }

    async fn delete(&self, binding: &StorageBinding, storage_key: &str) -> HttpResult<()> {
        self.route(binding).delete(binding, storage_key).await
    }

    async fn quota(&self, binding: &StorageBinding) -> HttpResult<StorageQuota> {
        self.route(binding).quota(binding).await
    }

    fn resumable(&self, binding: &StorageBinding) -> Option<&dyn ResumableUploadCapable> {
        self.route(binding).resumable(binding)
    }

    fn relay(&self, binding: &StorageBinding) -> Option<&dyn crate::relay::RelayCapable> {
        self.route(binding).relay(binding)
    }

    fn account_cleanup(&self, binding: &StorageBinding) -> Option<&dyn AccountCleanupCapable> {
        self.route(binding).account_cleanup(binding)
    }

    fn presign(&self, binding: &StorageBinding) -> Option<&dyn PresignCapable> {
        self.route(binding).presign(binding)
    }

    fn managed_download_signer(&self, binding: &StorageBinding) -> Option<Box<dyn ManagedDownloadSigner>> {
        self.route(binding).managed_download_signer(binding)
    }

    fn manifest_doc_capable(&self, binding: &StorageBinding) -> bool {
        self.route(binding).manifest_doc_capable(binding)
    }
}

