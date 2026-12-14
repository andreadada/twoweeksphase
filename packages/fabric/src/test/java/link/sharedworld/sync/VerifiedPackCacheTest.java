package link.sharedworld.sync;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;

import static org.junit.jupiter.api.Assertions.*;

class VerifiedPackCacheTest {
    @TempDir Path temp;

    @Test
    void reusesExactContentAndRejectsTampering() throws Exception {
        Path source = Files.writeString(temp.resolve("source"), "world data");
        Path output = temp.resolve("output");
        Path cacheRoot = temp.resolve("cache");
        String hash = LocalWorldHasher.hashFile(source);
        VerifiedPackCache cache = new VerifiedPackCache(cacheRoot, 1024);
        assertFalse(cache.restore(hash, output));
        cache.remember(hash, source);
        assertTrue(cache.restore(hash, output));
        assertArrayEquals(Files.readAllBytes(source), Files.readAllBytes(output));
        Files.writeString(cacheRoot.resolve(hash + ".pack"), "corrupted");
        assertFalse(cache.restore(hash, output));
        assertFalse(Files.exists(cacheRoot.resolve(hash + ".pack")));
        assertFalse(cache.restore("../source", output));
    }

    @Test
    void boundsStorageAndCanBeDisabled() throws Exception {
        Path source = temp.resolve("source");
        Path output = temp.resolve("output");
        Path cacheRoot = temp.resolve("cache");
        VerifiedPackCache cache = new VerifiedPackCache(cacheRoot, 12);
        byte[] first = new byte[8];
        Files.write(source, first);
        String firstHash = LocalWorldHasher.hashFile(source);
        cache.remember(firstHash, source);
        Arrays.fill(first, (byte) 1);
        Files.write(source, first);
        String secondHash = LocalWorldHasher.hashFile(source);
        cache.remember(secondHash, source);
        assertFalse(cache.restore(firstHash, output));
        assertTrue(cache.restore(secondHash, output));
        assertFalse(new VerifiedPackCache(cacheRoot, 0).restore(secondHash, output));
        Files.write(source, new byte[13]);
        String large = LocalWorldHasher.hashFile(source);
        cache.remember(large, source);
        assertFalse(cache.restore(large, output));
    }
    @Test
    void failedVerificationNeverOverwritesDestination() throws Exception {
        Path source = Files.writeString(temp.resolve("source"), "good data");
        Path destination = Files.writeString(temp.resolve("output"), "previous data");
        String hash = LocalWorldHasher.hashFile(source);
        VerifiedPackCache cache = new VerifiedPackCache(temp.resolve("cache"));
        Files.writeString(source, "bad! data");
        assertFalse(cache.copyVerified(hash, source, destination));
        assertEquals("previous data", Files.readString(destination));
    }

    @Test
    void failedDestinationDoesNotEvictValidCacheEntry() throws Exception {
        Path source = Files.writeString(temp.resolve("source"), "valid");
        String hash = LocalWorldHasher.hashFile(source);
        Path cacheRoot = temp.resolve("cache");
        VerifiedPackCache cache = new VerifiedPackCache(cacheRoot);
        cache.remember(hash, source);
        assertFalse(cache.restore(hash, temp.resolve("missing-parent/output")));
        assertTrue(Files.isRegularFile(cacheRoot.resolve(hash + ".pack")));
        assertTrue(cache.restore(hash, temp.resolve("output")));
    }
}
