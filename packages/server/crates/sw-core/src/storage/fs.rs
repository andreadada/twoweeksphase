//! Local filesystem blob store: the R2 stand-in for tests and self-hosters.
//! Keys map to paths under the root (`..` rejected). No resumable capability.

use std::path::{Path, PathBuf};

use async_trait::async_trait;
use bytes::Bytes;
use sw_contracts::StorageProviderType;
use tokio::io::{AsyncReadExt, AsyncSeekExt, AsyncWriteExt};
use tokio_util::io::ReaderStream;

use super::{BlobRange, PutBody, StorageBinding, StorageProvider, StorageQuota, StoredBlob};
use crate::http_error::{HttpError, HttpResult};

pub struct FsStorageProvider {
    root: PathBuf,
}

impl FsStorageProvider {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        Self { root: root.into() }
    }

    fn path_for(&self, storage_key: &str) -> HttpResult<PathBuf> {
        // A portable relative object key; no traversal or reserved temporary/metadata names.
        if storage_key.is_empty() || storage_key.len() > 900
            || storage_key.split('/').any(|seg| {
                seg.is_empty() || seg == "." || seg == ".."
                    || seg.ends_with(".ctype") || seg.starts_with(".twp-tmp-")
                    || !seg.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
            })
        {
            return Err(HttpError::new(400, "invalid_storage_key", "Storage key is not valid."));
        }
        Ok(self.root.join(storage_key))
    }

    fn meta_path(path: &Path) -> PathBuf {
        let mut p = path.as_os_str().to_owned();
        p.push(".ctype");
        PathBuf::from(p)
    }

    fn io(e: std::io::Error) -> HttpError {
        HttpError::new(502, "storage_io_failed", format!("Blob storage I/O failed: {e}"))
    }
}

#[async_trait]
impl StorageProvider for FsStorageProvider {
    fn provider(&self) -> StorageProviderType {
        StorageProviderType::R2
    }

    async fn exists(&self, _binding: &StorageBinding, storage_key: &str) -> HttpResult<bool> {
        let path = self.path_for(storage_key)?;
        Ok(tokio::fs::metadata(&path).await.is_ok())
    }

    async fn put(
        &self,
        _binding: &StorageBinding,
        storage_key: &str,
        body: PutBody,
        content_type: &str,
    ) -> HttpResult<()> {
        let path = self.path_for(storage_key)?;
        if let Some(parent) = path.parent() {
            tokio::fs::create_dir_all(parent).await.map_err(Self::io)?;
        }
        // Each writer gets its own temporary file. Publish only a complete body.
        let tmp = path.with_file_name(format!(".twp-tmp-{}", uuid::Uuid::new_v4()));
        let mut file = tokio::fs::OpenOptions::new().write(true).create_new(true)
            .open(&tmp).await.map_err(Self::io)?;
        let result: HttpResult<()> = async {
            let expected = body.len();
            let mut written = 0i64;
            match body {
                PutBody::Bytes(b) => {
                    file.write_all(&b).await.map_err(Self::io)?;
                    written = b.len() as i64;
                }
                PutBody::Stream { mut stream, .. } => {
                    use futures::StreamExt;
                    while let Some(chunk) = stream.next().await {
                        let chunk = chunk.map_err(Self::io)?;
                        written = written.checked_add(chunk.len() as i64)
                            .ok_or_else(|| HttpError::new(400, "invalid_blob_length", "Blob is too large."))?;
                        if expected.is_some_and(|len| written > len) {
                            return Err(HttpError::new(400, "invalid_blob_length", "Upload length does not match."));
                        }
                        file.write_all(&chunk).await.map_err(Self::io)?;
                    }
                }
            }
            if expected.is_some_and(|len| written != len) {
                return Err(HttpError::new(400, "invalid_blob_length", "Upload length does not match."));
            }
            file.sync_all().await.map_err(Self::io)?;
            Ok(())
        }.await;
        drop(file);
        if let Err(error) = result {
            let _ = tokio::fs::remove_file(&tmp).await;
            return Err(error);
        }
        if let Err(error) = tokio::fs::rename(&tmp, &path).await {
            let _ = tokio::fs::remove_file(&tmp).await;
            return Err(Self::io(error));
        }
        tokio::fs::write(Self::meta_path(&path), content_type).await.map_err(Self::io)?;
        Ok(())
    }

    async fn get(
        &self,
        _binding: &StorageBinding,
        storage_key: &str,
        range: Option<&BlobRange>,
    ) -> HttpResult<Option<StoredBlob>> {
        let path = self.path_for(storage_key)?;
        let Ok(meta) = tokio::fs::metadata(&path).await else { return Ok(None) };
        let total = meta.len() as i64;
        let content_type = tokio::fs::read_to_string(Self::meta_path(&path))
            .await
            .unwrap_or_else(|_| "application/octet-stream".into());
        let mut file = tokio::fs::File::open(&path).await.map_err(Self::io)?;
        match range {
            Some(r) => {
                if r.offset >= total {
                    return Err(HttpError::new(
                        416,
                        "range_not_satisfiable",
                        "Requested range is beyond the end of the stored blob.",
                    ));
                }
                let end = r.end_inclusive.unwrap_or(total - 1).min(total - 1);
                let len = end - r.offset + 1;
                file.seek(std::io::SeekFrom::Start(r.offset as u64)).await.map_err(Self::io)?;
                let limited = file.take(len as u64);
                Ok(Some(StoredBlob {
                    body: Box::pin(ReaderStream::with_capacity(limited, 64 * 1024)),
                    content_type,
                    size: Some(len),
                    status: 206,
                    content_range: Some(format!("bytes {}-{}/{}", r.offset, end, total)),
                }))
            }
            None => Ok(Some(StoredBlob {
                body: Box::pin(ReaderStream::with_capacity(file, 64 * 1024)),
                content_type,
                size: Some(total),
                status: 200,
                content_range: None,
            })),
        }
    }

    async fn delete(&self, _binding: &StorageBinding, storage_key: &str) -> HttpResult<()> {
        let path = self.path_for(storage_key)?;
        match tokio::fs::remove_file(&path).await {
            Ok(()) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => return Err(Self::io(e)),
        }
        let _ = tokio::fs::remove_file(Self::meta_path(&path)).await;
        Ok(())
    }

    async fn quota(&self, _binding: &StorageBinding) -> HttpResult<StorageQuota> {
        Ok(StorageQuota::default())
    }
}

impl FsStorageProvider {
    /// Read a whole blob (tests/tools).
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
    fn binding() -> StorageBinding {
        StorageBinding { provider: StorageProviderType::R2, storage_account_id: None }
    }

    #[tokio::test]
    async fn rejects_invalid_keys_and_incomplete_uploads() {
        let root = tempfile::tempdir().unwrap();
        let fs = FsStorageProvider::new(root.path());
        for key in ["", "/absolute", "a/../b", "a/./b", "a//b", "C:/file", "a\\b", "a.ctype", ".twp-tmp-x"] {
            assert!(fs.exists(&binding(), key).await.is_err(), "{key}");
        }
        let key = "packs/test.pack";
        fs.put(&binding(), key, PutBody::Bytes(Bytes::from_static(b"good")), "application/octet-stream").await.unwrap();
        let body = PutBody::Stream {
            stream: Box::pin(futures::stream::iter(vec![Ok(Bytes::from_static(b"x"))])),
            len: Some(5),
        };
        assert_eq!(fs.put(&binding(), key, body, "application/octet-stream").await.unwrap_err().code, "invalid_blob_length");
        assert_eq!(fs.read_all(key).await.unwrap().unwrap(), Bytes::from_static(b"good"));
        let entries = std::fs::read_dir(root.path().join("packs")).unwrap().count();
        assert_eq!(entries, 2, "failed writes must not leave a temporary file");
    }
}
