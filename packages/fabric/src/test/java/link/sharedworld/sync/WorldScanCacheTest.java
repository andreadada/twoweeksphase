package link.sharedworld.sync;

import link.sharedworld.api.SharedWorldModels.PackedManifestFileDto;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

final class WorldScanCacheTest {
    @TempDir
    Path tempDir;

    // Old enough that the racy-mtime rule never questions the entry.
    private static final long OLD_MTIME = System.currentTimeMillis() - 60_000L;

    @Test
    void hitRequiresSameSizeAndSameMtime() {
        WorldScanCache cache = WorldScanCache.load(this.tempDir.resolve("cache.json"));
        cache.recordFileHash("data/foo.dat", 100L, OLD_MTIME, hash("hash-1"));

        assertEquals(hash("hash-1"), cache.cachedFileHash("data/foo.dat", 100L, OLD_MTIME));
        assertNull(cache.cachedFileHash("data/foo.dat", 101L, OLD_MTIME));
        assertNull(cache.cachedFileHash("data/foo.dat", 100L, OLD_MTIME + 1L));
        assertNull(cache.cachedFileHash("data/other.dat", 100L, OLD_MTIME));
    }

    @Test
    void entryRecordedInTheSameInstantAsTheWriteIsNeverTrusted() {
        WorldScanCache cache = WorldScanCache.load(this.tempDir.resolve("cache.json"));
        long freshMtime = System.currentTimeMillis();
        cache.recordFileHash("region/r.0.0.mca", 100L, freshMtime, hash("hash-racy"));

        // The file could have been rewritten again without the mtime ticking;
        // git's racy-stat rule says re-hash it.
        assertNull(cache.cachedFileHash("region/r.0.0.mca", 100L, freshMtime));
    }

    @Test
    void verifiedEntriesAlsoRespectTheRacyRule() {
        WorldScanCache cache = WorldScanCache.load(this.tempDir.resolve("cache.json"));
        long freshMtime = System.currentTimeMillis();
        // A game write can occur after download in the same timestamp tick.
        cache.recordVerifiedFileHash("region/r.0.0.mca", 100L, freshMtime, hash("hash-verified"));

        assertNull(cache.cachedFileHash("region/r.0.0.mca", 100L, freshMtime));
        cache.recordVerifiedFileHash("region/r.0.0.mca", 100L, OLD_MTIME, hash("hash-verified"));
        assertEquals(hash("hash-verified"), cache.cachedFileHash("region/r.0.0.mca", 100L, OLD_MTIME));
        assertNull(cache.cachedFileHash("region/r.0.0.mca", 101L, freshMtime));
    }

    @Test
    void saveAndLoadRoundTripsEntries() {
        Path cacheFile = this.tempDir.resolve("cache.json");
        WorldScanCache cache = WorldScanCache.load(cacheFile);
        cache.recordFileHash("data/foo.dat", 100L, OLD_MTIME, hash("hash-1"));
        cache.recordPackHash("non-region", "fingerprint-1", hash("pack-hash-1"));
        cache.save();

        WorldScanCache reloaded = WorldScanCache.load(cacheFile);
        assertEquals(hash("hash-1"), reloaded.cachedFileHash("data/foo.dat", 100L, OLD_MTIME));
        assertEquals(hash("pack-hash-1"), reloaded.cachedPackHash("non-region", "fingerprint-1"));
        assertNull(reloaded.cachedPackHash("non-region", "fingerprint-2"));
    }

    @Test
    void corruptCacheFileStartsCold() throws Exception {
        Path cacheFile = this.tempDir.resolve("cache.json");
        Files.writeString(cacheFile, "{\"formatVersion\": 1, \"files\": {truncated");

        WorldScanCache cache = WorldScanCache.load(cacheFile);
        assertNull(cache.cachedFileHash("data/foo.dat", 100L, OLD_MTIME));
        // And it can still record + save over the corrupt file.
        cache.recordFileHash("data/foo.dat", 100L, OLD_MTIME, hash("hash-1"));
        cache.save();
        assertEquals(hash("hash-1"), WorldScanCache.load(cacheFile).cachedFileHash("data/foo.dat", 100L, OLD_MTIME));
    }

    @Test
    void retainOnlyDropsEntriesForVanishedFilesAndPacks() {
        WorldScanCache cache = WorldScanCache.load(this.tempDir.resolve("cache.json"));
        cache.recordFileHash("data/keep.dat", 1L, OLD_MTIME, hash("hash-keep"));
        cache.recordFileHash("data/gone.dat", 1L, OLD_MTIME, hash("hash-gone"));
        cache.recordPackHash("non-region", "fp", hash("hash-pack"));
        cache.recordPackHash("region-bundle:gone/region:0:0", "fp", hash("hash-bundle"));

        cache.retainOnly(Set.of("data/keep.dat"), Set.of("non-region"));

        assertEquals(hash("hash-keep"), cache.cachedFileHash("data/keep.dat", 1L, OLD_MTIME));
        assertNull(cache.cachedFileHash("data/gone.dat", 1L, OLD_MTIME));
        assertEquals(hash("hash-pack"), cache.cachedPackHash("non-region", "fp"));
        assertNull(cache.cachedPackHash("region-bundle:gone/region:0:0", "fp"));
    }

    @Test
    void packFingerprintIsOrderInsensitiveAndContentSensitive() {
        PreparedWorldFile fileA = passthrough("data/a.dat", hash("hash-a"), 10L);
        PreparedWorldFile fileB = passthrough("data/b.dat", hash("hash-b"), 20L);

        String fingerprint = WorldScanCache.packFingerprint("non-region", List.of(fileA, fileB));
        assertEquals(fingerprint, WorldScanCache.packFingerprint("non-region", List.of(fileB, fileA)));
        assertNotEquals(fingerprint, WorldScanCache.packFingerprint("other-pack", List.of(fileA, fileB)));
        assertNotEquals(fingerprint, WorldScanCache.packFingerprint("non-region", List.of(passthrough("data/a.dat", hash("hash-changed"), 10L), fileB)));
    }

    @Test
    void manifestFingerprintMatchesLocalFingerprintForTheSameMembers() {
        // The download path seeds the pack cache from snapshot manifests; the
        // next local scan must reproduce the same fingerprint or the seed is
        // useless.
        PreparedWorldFile fileA = passthrough("data/a.dat", hash("hash-a"), 10L);
        PreparedWorldFile fileB = passthrough("playerdata/p.dat", hash("hash-p"), 20L);
        PackedManifestFileDto[] manifest = new PackedManifestFileDto[]{
                new PackedManifestFileDto("playerdata/p.dat", hash("hash-p"), 20L, "application/octet-stream"),
                new PackedManifestFileDto("data/a.dat", hash("hash-a"), 10L, "application/octet-stream")
        };

        assertEquals(
                WorldScanCache.packFingerprint("non-region", List.of(fileA, fileB)),
                WorldScanCache.packFingerprintFromManifest("non-region", manifest)
        );
    }

    @Test
    void malformedCachedHashesAndLegacyFingerprintVersionAreNotTrusted() throws Exception {
        Path cacheFile = tempDir.resolve("invalid-cache.json");
        WorldScanCache cache = WorldScanCache.load(cacheFile);
        cache.recordFileHash("a", 1, OLD_MTIME, "invalid");
        cache.recordPackHash("pack", "fingerprint", "invalid");
        cache.save();
        cache = WorldScanCache.load(cacheFile);
        assertNull(cache.cachedFileHash("a", 1, OLD_MTIME));
        assertNull(cache.cachedPackHash("pack", "fingerprint"));
        cache.recordFileHash("a", 1, OLD_MTIME, hash("valid"));
        cache.save();
        Files.writeString(cacheFile, Files.readString(cacheFile).replace("\"formatVersion\": 2", "\"formatVersion\": 1")
                .replace("\"formatVersion\":2", "\"formatVersion\":1"));
        assertNull(WorldScanCache.load(cacheFile).cachedFileHash("a", 1, OLD_MTIME));
    }

    private static String hash(String label) {
        return LocalWorldHasher.hashBytes(label.getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }

    private static PreparedWorldFile passthrough(String relativePath, String hash, long size) {
        return new PreparedWorldFile(null, relativePath, hash, size, size, "application/octet-stream", false, null);
    }
}
