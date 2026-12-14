//! Local filesystem blob store. The historical "r2" wire value denotes
//! unlinked local storage here, never a user's external account.
//!
//! The storage root is operator-owned and must not be writable by untrusted
//! local processes. We reject symlink descendants and non-file objects;
//! this is not a sandbox against a privileged process racing filesystem calls.

use std::collections::hash_map::DefaultHasher;
use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};

use async_trait::async_trait;
use bytes::Bytes;
use sw_contracts::StorageProviderType;
use tokio::io::{AsyncReadExt, AsyncSeekExt, AsyncWriteExt};
use tokio::sync::Mutex;
use tokio_util::io::ReaderStream;

use super::{BlobRange, PutBody, StorageBinding, StorageProvider, StorageQuota, StoredBlob};
use crate::http_error::{HttpError, HttpResult};

const LOCK_STRIPES: usize = 64;
const MAX_CONTENT_TYPE: usize = 256;
const DEFAULT_CONTENT_TYPE: &str = "application/octet-stream";
const TEMP_PREFIX: &str = ".twp-tmp-";

pub struct FsStorageProvider {
    root: PathBuf,
    // Serialize short publication/open/delete operations, not network uploads.
    // Fixed-size stripes prevent unbounded memory growth from attacker keys.
    locks: [Mutex<()>; LOCK_STRIPES],
}

/// Owns a unique staging path. Cancellation or an early error removes it.
/// The root is private; only the writer that created this name can own it.
struct TempPath(PathBuf);

impl Drop for TempPath {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

impl TempPath {
    async fn create(parent: &Path) -> HttpResult<(Self, tokio::fs::File)> {
        let path = parent.join(format!("{TEMP_PREFIX}{}", uuid::Uuid::new_v4()));
        let file = tokio::fs::OpenOptions::new().write(true).create_new(true)
            .open(&path).await.map_err(FsStorageProvider::io)?;
        Ok((Self(path), file))
    }

    async fn publish(&self, destination: &Path) -> HttpResult<()> {
        tokio::fs::rename(&self.0, destination).await.map_err(FsStorageProvider::io)
    }
}

impl FsStorageProvider {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self {
            root: root.into(),
            locks: std::array::from_fn(|_| Mutex::new(())),
        }
    }

    fn require_local(binding: &StorageBinding) -> HttpResult<()> {
        if binding.provider != StorageProviderType::R2 || binding.storage_account_id.is_some() {
            return Err(HttpError::new(
                409, "storage_binding_mismatch", "This storage binding is not local to the server.",
            ));
        }
        Ok(())
    }

    fn lock_for(&self, key: &str) -> &Mutex<()> {
        let mut h = DefaultHasher::new();
        key.hash(&mut h);
        &self.locks[(h.finish() as usize) % LOCK_STRIPES]
    }

    fn path_for(&self, storage_key: &str) -> HttpResult<PathBuf> {
        if storage_key.is_empty() || storage_key.len() > 900
            || storage_key.split('/').any(|seg| {
                seg.is_empty() || seg == "." || seg == ".."
                    || seg.ends_with(".ctype") || seg.starts_with(TEMP_PREFIX)
                    || !seg.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
            })
        {
            return Err(HttpError::new(400, "invalid_storage_key", "Storage key is not valid."));
        }
        Ok(self.root.join(storage_key))
    }

    fn unsafe_path() -> HttpError {
        HttpError::new(502, "storage_io_failed", "Blob storage contains an unexpected filesystem object.")
    }

    fn io(e: std::io::Error) -> HttpError {
        // Keep internal filesystem paths out of HTTP responses.
        tracing::warn!(error = %e, "local blob storage I/O failed");
        HttpError::new(502, "storage_io_failed", "Blob storage I/O failed.")
    }

    /// Check every descendant directory before accessing a key. The root
    /// itself can be an operator-configured mount or symlink.
    async fn prepare_path(&self, key: &str, create: bool) -> HttpResult<Option<PathBuf>> {
        let path = self.path_for(key)?;
        let parent = path.parent().ok_or_else(Self::unsafe_path)?;
        if create {
            tokio::fs::create_dir_all(&self.root).await.map_err(Self::io)?;
        }
        match tokio::fs::metadata(&self.root).await {
            Ok(meta) if meta.is_dir() => {}
            Ok(_) => return Err(Self::unsafe_path()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound && !create => return Ok(None),
            Err(e) => return Err(Self::io(e)),
        }
        let relative = parent.strip_prefix(&self.root).map_err(|_| Self::unsafe_path())?;
        let mut current = self.root.clone();
        for part in relative.components() {
            current.push(part);
            match tokio::fs::symlink_metadata(&current).await {
                Ok(meta) if meta.is_dir() => {}
                Ok(_) => return Err(Self::unsafe_path()),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound && !create => return Ok(None),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
                    match tokio::fs::create_dir(&current).await {
                        Ok(()) => {}
                        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {}
                        Err(e) => return Err(Self::io(e)),
                    }
                    if !tokio::fs::symlink_metadata(&current).await.map_err(Self::io)?.is_dir() {
                        return Err(Self::unsafe_path());
                    }
                }
                Err(e) => return Err(Self::io(e)),
            }
        }
        Ok(Some(path))
    }

    async fn regular_file(path: &Path) -> HttpResult<Option<std::fs::Metadata>> {
        match tokio::fs::symlink_metadata(path).await {
            Ok(meta) if meta.is_file() => Ok(Some(meta)),
            Ok(_) => Err(Self::unsafe_path()),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(Self::io(e)),
        }
    }

    fn meta_path(path: &Path) -> PathBuf {
        let mut p = path.as_os_str().to_owned();
        p.push(".ctype");
        PathBuf::from(p)
    }

    fn valid_content_type(value: &str) -> bool {
        !value.is_empty() && value.len() <= MAX_CONTENT_TYPE
            && value.bytes().all(|b| b.is_ascii_graphic() || b == b' ')
    }

    async fn content_type(path: &Path) -> HttpResult<String> {
        let path = Self::meta_path(path);
        let Some(meta) = Self::regular_file(&path).await? else {
            return Ok(DEFAULT_CONTENT_TYPE.into());
        };
        if meta.len() > MAX_CONTENT_TYPE as u64 {
            return Ok(DEFAULT_CONTENT_TYPE.into());
        }
        let file = tokio::fs::File::open(&path).await.map_err(Self::io)?;
        let mut bytes = Vec::new();
        file.take((MAX_CONTENT_TYPE + 1) as u64).read_to_end(&mut bytes).await.map_err(Self::io)?;
        Ok(String::from_utf8(bytes).ok().filter(|v| Self::valid_content_type(v))
            .unwrap_or_else(|| DEFAULT_CONTENT_TYPE.into()))
    }

    fn invalid_length() -> HttpError {
        HttpError::new(400, "invalid_blob_length", "Upload length does not match.")
    }

    fn invalid_range() -> HttpError {
        HttpError::new(416, "range_not_satisfiable", "Requested range is outside the stored blob.")
    }
}

#[async_trait]
impl StorageProvider for FsStorageProvider {
    fn provider(&self) -> StorageProviderType {
        StorageProviderType::R2
    }

    async fn exists(&self, binding: &StorageBinding, storage_key: &str) -> HttpResult<bool> {
        Self::require_local(binding)?;
        let _lock = self.lock_for(storage_key).lock().await;
        let Some(path) = self.prepare_path(storage_key, false).await? else { return Ok(false) };
        Ok(Self::regular_file(&path).await?.is_some())
    }

    async fn put(
        &self, binding: &StorageBinding, storage_key: &str, body: PutBody, content_type: &str,
    ) -> HttpResult<()> {
        Self::require_local(binding)?;
        let content_type = if content_type.is_empty() { DEFAULT_CONTENT_TYPE } else { content_type };
        if !Self::valid_content_type(content_type) {
            return Err(HttpError::new(400, "invalid_content_type", "Blob content type is not valid."));
        }
        let expected = body.len();
        if expected.is_some_and(|len| len < 0) {
            return Err(Self::invalid_length());
        }
        let path = self.prepare_path(storage_key, true).await?.ok_or_else(Self::unsafe_path)?;
        let parent = path.parent().ok_or_else(Self::unsafe_path)?;
        let (temp, mut file) = TempPath::create(parent).await?;
        let mut written = 0i64;
        match body {
            PutBody::Bytes(b) => {
                file.write_all(&b).await.map_err(Self::io)?;
                written = i64::try_from(b.len()).map_err(|_| Self::invalid_length())?;
            }
            PutBody::Stream { mut stream, .. } => {
                use futures::StreamExt;
                while let Some(chunk) = stream.next().await {
                    let chunk = chunk.map_err(Self::io)?;
                    let chunk_len = i64::try_from(chunk.len()).map_err(|_| Self::invalid_length())?;
                    written = written.checked_add(chunk_len).ok_or_else(Self::invalid_length)?;
                    if expected.is_some_and(|len| written > len) {
                        return Err(Self::invalid_length());
                    }
                    file.write_all(&chunk).await.map_err(Self::io)?;
                }
            }
        }
        if expected.is_some_and(|len| written != len) {
            return Err(Self::invalid_length());
        }
        file.sync_all().await.map_err(Self::io)?;
        drop(file);
        // Stage the small metadata file too, so no reader can observe a
        // partially written content type. Both names are published under the
        // same in-process key lock. A process crash between the renames may
        // leave old/missing metadata, but never a partial blob body.
        let (meta_temp, mut meta_file) = TempPath::create(parent).await?;
        meta_file.write_all(content_type.as_bytes()).await.map_err(Self::io)?;
        meta_file.sync_all().await.map_err(Self::io)?;
        drop(meta_file);
        let _lock = self.lock_for(storage_key).lock().await;
        Self::regular_file(&path).await?;
        let meta = Self::meta_path(&path);
        Self::regular_file(&meta).await?;
        temp.publish(&path).await?;
        meta_temp.publish(&meta).await?;
        Ok(())
    }

    async fn get(
        &self, binding: &StorageBinding, storage_key: &str, range: Option<&BlobRange>,
    ) -> HttpResult<Option<StoredBlob>> {
        Self::require_local(binding)?;
        let _lock = self.lock_for(storage_key).lock().await;
        let Some(path) = self.prepare_path(storage_key, false).await? else { return Ok(None) };
        if Self::regular_file(&path).await?.is_none() {
            return Ok(None);
        }
        let mut file = tokio::fs::File::open(&path).await.map_err(Self::io)?;
        // Stat the opened handle, not a path that might have been replaced.
        let total = i64::try_from(file.metadata().await.map_err(Self::io)?.len())
            .map_err(|_| Self::unsafe_path())?;
        let content_type = Self::content_type(&path).await?;
        match range {
            Some(r) => {
                if r.offset < 0 || r.offset >= total || r.end_inclusive.is_some_and(|end| end < r.offset) {
                    return Err(Self::invalid_range());
                }
                let end = r.end_inclusive.unwrap_or(total - 1).min(total - 1);
                let len = end - r.offset + 1;
                file.seek(std::io::SeekFrom::Start(r.offset as u64)).await.map_err(Self::io)?;
                let limited = file.take(len as u64);
                Ok(Some(StoredBlob {
                    body: Box::pin(ReaderStream::with_capacity(limited, 64 * 1024)),
                    content_type, size: Some(len), status: 206,
                    content_range: Some(format!("bytes {}-{}/{}", r.offset, end, total)),
                }))
            }
            None => Ok(Some(StoredBlob {
                body: Box::pin(ReaderStream::with_capacity(file, 64 * 1024)),
                content_type, size: Some(total), status: 200, content_range: None,
            })),
        }
    }

    async fn delete(&self, binding: &StorageBinding, storage_key: &str) -> HttpResult<()> {
        Self::require_local(binding)?;
        let _lock = self.lock_for(storage_key).lock().await;
        let Some(path) = self.prepare_path(storage_key, false).await? else { return Ok(()) };
        let meta = Self::meta_path(&path);
        let blob_exists = Self::regular_file(&path).await?.is_some();
        let meta_exists = Self::regular_file(&meta).await?.is_some();
        if blob_exists {
            tokio::fs::remove_file(&path).await.map_err(Self::io)?;
        }
        if meta_exists {
            tokio::fs::remove_file(&meta).await.map_err(Self::io)?;
        }
        Ok(())
    }

    async fn quota(&self, binding: &StorageBinding) -> HttpResult<StorageQuota> {
        Self::require_local(binding)?;
        Ok(StorageQuota::default())
    }

    fn manifest_doc_capable(&self, binding: &StorageBinding) -> bool {
        Self::require_local(binding).is_ok()
    }
}

impl FsStorageProvider {
    pub async fn read_all(&self, key: &str) -> HttpResult<Option<Bytes>> {
        let binding = StorageBinding { provider: StorageProviderType::R2, storage_account_id: None };
        match self.get(&binding, key, None).await? {
            Some(blob) => Ok(Some(blob.into_bytes().await?)),
            None => Ok(None),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    fn binding() -> StorageBinding {
        StorageBinding { provider: StorageProviderType::R2, storage_account_id: None }
    }

    fn body(data: &'static [u8]) -> PutBody {
        PutBody::Bytes(Bytes::from_static(data))
    }

    #[tokio::test]
    async fn rejects_invalid_keys_and_incomplete_uploads() {
        let root = tempfile::tempdir().unwrap();
        let fs = FsStorageProvider::new(root.path());
        for key in ["", "/absolute", "a/../b", "a/./b", "a//b", "C:/file", "a\\b", "a.ctype", ".twp-tmp-x"] {
            assert!(fs.exists(&binding(), key).await.is_err(), "{key}");
        }
        let key = "packs/test.pack";
        fs.put(&binding(), key, body(b"good"), DEFAULT_CONTENT_TYPE).await.unwrap();
        for expected in [0, 5, -1] {
            let stream = PutBody::Stream {
                stream: Box::pin(futures::stream::iter(vec![Ok(Bytes::from_static(b"x"))])),
                len: Some(expected),
            };
            assert_eq!(fs.put(&binding(), key, stream, DEFAULT_CONTENT_TYPE).await.unwrap_err().code, "invalid_blob_length");
            assert_eq!(fs.read_all(key).await.unwrap().unwrap(), Bytes::from_static(b"good"));
        }
        assert_eq!(std::fs::read_dir(root.path().join("packs")).unwrap().count(), 2);
    }

    #[tokio::test]
    async fn refuses_external_or_scoped_bindings() {
        let root = tempfile::tempdir().unwrap();
        let fs = FsStorageProvider::new(root.path());
        for external in [
            StorageBinding { provider: StorageProviderType::GoogleDrive, storage_account_id: None },
            StorageBinding { provider: StorageProviderType::S3, storage_account_id: Some("account".into()) },
            StorageBinding { provider: StorageProviderType::R2, storage_account_id: Some("twp-owner/world".into()) },
        ] {
            assert_eq!(fs.exists(&external, "secret").await.unwrap_err().code, "storage_binding_mismatch");
            assert!(fs.put(&external, "secret", body(b"x"), DEFAULT_CONTENT_TYPE).await.is_err());
            assert!(fs.get(&external, "secret", None).await.is_err());
            assert!(fs.delete(&external, "secret").await.is_err());
            assert!(fs.quota(&external).await.is_err());
            assert!(!fs.manifest_doc_capable(&external));
        }
        assert!(!fs.exists(&binding(), "secret").await.unwrap());
    }

    #[tokio::test]
    async fn reads_exact_ranges_and_rejects_invalid_offsets() {
        let root = tempfile::tempdir().unwrap();
        let fs = FsStorageProvider::new(root.path());
        fs.put(&binding(), "data", body(b"abcdef"), "text/plain").await.unwrap();
        for (start, end, expected, header) in [
            (0, Some(0), b"a".as_slice(), "bytes 0-0/6"),
            (2, Some(4), b"cde".as_slice(), "bytes 2-4/6"),
            (3, Some(i64::MAX), b"def".as_slice(), "bytes 3-5/6"),
            (5, None, b"f".as_slice(), "bytes 5-5/6"),
        ] {
            let result = fs.get(&binding(), "data", Some(&BlobRange { offset: start, end_inclusive: end }))
                .await.unwrap().unwrap();
            assert_eq!(result.status, 206);
            assert_eq!(result.size, Some(expected.len() as i64));
            assert_eq!(result.content_type, "text/plain");
            assert_eq!(result.content_range.as_deref(), Some(header));
            assert_eq!(result.into_bytes().await.unwrap().as_ref(), expected);
        }
        for r in [
            BlobRange { offset: -1, end_inclusive: None },
            BlobRange { offset: 6, end_inclusive: None },
            BlobRange { offset: 3, end_inclusive: Some(2) },
        ] {
            assert!(matches!(fs.get(&binding(), "data", Some(&r)).await, Err(e) if e.status == 416));
        }
        fs.put(&binding(), "empty", body(b""), DEFAULT_CONTENT_TYPE).await.unwrap();
        assert!(fs.read_all("empty").await.unwrap().unwrap().is_empty());
        assert!(matches!(fs.get(&binding(), "empty", Some(&BlobRange { offset: 0, end_inclusive: None })).await, Err(e) if e.status == 416));
    }

    #[tokio::test]
    async fn concurrent_writers_publish_only_complete_pairs() {
        let root = tempfile::tempdir().unwrap();
        let fs = Arc::new(FsStorageProvider::new(root.path()));
        let mut jobs = Vec::new();
        for n in 0..24u8 {
            let fs = fs.clone();
            jobs.push(tokio::spawn(async move {
                let bytes = Bytes::from(vec![n; 4096]);
                fs.put(&binding(), "packs/race", PutBody::Bytes(bytes), &format!("application/x-test-{n}")).await.unwrap();
            }));
        }
        for job in jobs { job.await.unwrap(); }
        let blob = fs.get(&binding(), "packs/race", None).await.unwrap().unwrap();
        let n: u8 = blob.content_type.strip_prefix("application/x-test-").unwrap().parse().unwrap();
        assert_eq!(blob.into_bytes().await.unwrap(), Bytes::from(vec![n; 4096]));
        assert_eq!(std::fs::read_dir(root.path().join("packs")).unwrap().count(), 2);
        fs.delete(&binding(), "packs/race").await.unwrap();
        fs.delete(&binding(), "packs/race").await.unwrap();
        assert!(!fs.exists(&binding(), "packs/race").await.unwrap());
    }

    #[tokio::test]
    async fn cancelled_writer_does_not_replace_previous_blob() {
        let root = tempfile::tempdir().unwrap();
        let fs = Arc::new(FsStorageProvider::new(root.path()));
        fs.put(&binding(), "key", body(b"old"), DEFAULT_CONTENT_TYPE).await.unwrap();
        let (tx, rx) = tokio::sync::oneshot::channel();
        let worker = fs.clone();
        let task = tokio::spawn(async move {
            use futures::StreamExt;
            let stream = futures::stream::once(async move {
                let _ = tx.send(());
                Ok(Bytes::from_static(b"new"))
            }).chain(futures::stream::pending());
            worker.put(&binding(), "key", PutBody::Stream { stream: Box::pin(stream), len: None }, DEFAULT_CONTENT_TYPE).await
        });
        rx.await.unwrap();
        task.abort();
        let _ = task.await;
        assert_eq!(fs.read_all("key").await.unwrap().unwrap(), Bytes::from_static(b"old"));
        assert_eq!(std::fs::read_dir(root.path()).unwrap().count(), 2);
    }

    #[tokio::test]
    async fn malformed_metadata_never_becomes_an_http_header() {
        let root = tempfile::tempdir().unwrap();
        let fs = FsStorageProvider::new(root.path());
        assert!(fs.put(&binding(), "key", body(b"x"), "text/plain\r\nX-Injected: yes").await.is_err());
        fs.put(&binding(), "key", body(b"x"), "text/plain").await.unwrap();
        std::fs::write(root.path().join("key.ctype"), vec![b'x'; MAX_CONTENT_TYPE + 1]).unwrap();
        assert_eq!(fs.get(&binding(), "key", None).await.unwrap().unwrap().content_type, DEFAULT_CONTENT_TYPE);
    }

    #[cfg(unix)]
    #[tokio::test]
    async fn symlink_descendants_and_non_files_are_rejected() {
        use std::os::unix::fs::symlink;
        let root = tempfile::tempdir().unwrap();
        let outside = tempfile::tempdir().unwrap();
        std::fs::write(outside.path().join("secret"), b"outside").unwrap();
        symlink(outside.path(), root.path().join("alias")).unwrap();
        symlink(outside.path().join("secret"), root.path().join("leaf")).unwrap();
        std::fs::create_dir(root.path().join("directory")).unwrap();
        let fs = FsStorageProvider::new(root.path());
        for key in ["alias/secret", "leaf", "directory"] {
            assert!(fs.exists(&binding(), key).await.is_err(), "{key}");
            assert!(fs.get(&binding(), key, None).await.is_err(), "{key}");
            assert!(fs.put(&binding(), key, body(b"x"), DEFAULT_CONTENT_TYPE).await.is_err(), "{key}");
            assert!(fs.delete(&binding(), key).await.is_err(), "{key}");
        }
        assert_eq!(std::fs::read(outside.path().join("secret")).unwrap(), b"outside");
        assert!(fs.put(&binding(), "alias/new/file", body(b"x"), DEFAULT_CONTENT_TYPE).await.is_err());
        assert!(!outside.path().join("new").exists());
    }
}
