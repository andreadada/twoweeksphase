package link.sharedworld.sync;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.LinkOption;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.attribute.FileTime;
import link.sharedworld.util.AtomicJsonFile;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/**
 * Optional, per-world content-addressed cache of reconstructed packs.
 * Cache failures are misses: the existing authenticated cloud transfer remains
 * authoritative. Every read is verified against the requested SHA-256.
 * The size bound applies to each managed world, not to the whole game instance.
 */
final class VerifiedPackCache {
    private static final long DEFAULT_LIMIT = 256L * 1024 * 1024;
    private static final String LIMIT_PROPERTY = "sharedworld.packCacheBytes";
    private static final Object LOCK = new Object();
    private final Path root;
    private final long limit;

    VerifiedPackCache(Path root) {
        this(root, Math.max(0L, Long.getLong(LIMIT_PROPERTY, DEFAULT_LIMIT)));
    }

    VerifiedPackCache(Path root, long limit) {
        this.root = root;
        this.limit = Math.max(0L, limit);
    }

    private static boolean validHash(String hash) {
        return hash != null && hash.matches("[0-9a-f]{64}");
    }

    boolean copyVerified(String hash, Path source, Path target) {
        if (!validHash(hash) || source == null || !Files.isRegularFile(source, LinkOption.NOFOLLOW_LINKS)) {
            return false;
        }
        Path temp = null;
        try {
            Path destination = target.toAbsolutePath().normalize();
            if (Files.isSymbolicLink(destination)) return false;
            temp = Files.createTempFile(destination.getParent(), ".twp-pack-copy-", ".tmp");
            Files.copy(source, temp, StandardCopyOption.REPLACE_EXISTING);
            if (!hash.equals(LocalWorldHasher.hashFile(temp))) return false;
            AtomicJsonFile.replace(temp, destination);
            return true;
        } catch (IOException | RuntimeException failure) {
            return false;
        } finally {
            if (temp != null) AtomicJsonFile.deleteQuietly(temp);
        }
    }

    boolean restore(String hash, Path target) {
        if (limit == 0 || !validHash(hash) || Files.isSymbolicLink(root)) return false;
        synchronized (LOCK) {
            Path source = root.resolve(hash + ".pack");
            try {
                if (!Files.isRegularFile(source, LinkOption.NOFOLLOW_LINKS)) return false;
                // Keep a valid cache entry even if the destination is unwritable.
                if (!hash.equals(LocalWorldHasher.hashFile(source))) {
                    Files.deleteIfExists(source);
                    return false;
                }
                if (!copyVerified(hash, source, target)) return false;
                try { Files.setLastModifiedTime(source, FileTime.fromMillis(System.currentTimeMillis())); }
                catch (IOException ignored) { }
                return true;
            } catch (IOException | RuntimeException failure) {
                return false;
            }
        }
    }

    void remember(String hash, Path source) {
        if (limit == 0 || !validHash(hash) || Files.isSymbolicLink(root)
                || !Files.isRegularFile(source, LinkOption.NOFOLLOW_LINKS)) {
            return;
        }
        synchronized (LOCK) {
            Path temp = null;
            try {
                long size = Files.size(source);
                if (size > limit || !hash.equals(LocalWorldHasher.hashFile(source))) {
                    return;
                }
                Files.createDirectories(root);
                Path target = root.resolve(hash + ".pack");
                if (Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS)
                        && hash.equals(LocalWorldHasher.hashFile(target))) {
                    Files.setLastModifiedTime(target, FileTime.fromMillis(System.currentTimeMillis()));
                    prune(0L, target);
                    return;
                }
                // Free space before copying, rather than after a large write.
                Files.deleteIfExists(target);
                prune(size, null);
                temp = Files.createTempFile(root, "pack-", ".tmp");
                Files.copy(source, temp, StandardCopyOption.REPLACE_EXISTING);
                if (!hash.equals(LocalWorldHasher.hashFile(temp))) {
                    return;
                }
                try {
                    Files.move(temp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                } catch (AtomicMoveNotSupportedException ignored) {
                    Files.move(temp, target, StandardCopyOption.REPLACE_EXISTING);
                }
            } catch (IOException | RuntimeException ignored) {
                // Optional optimization, never prevent the real sync.
            } finally {
                if (temp != null) {
                    try { Files.deleteIfExists(temp); } catch (IOException ignored) { }
                }
            }
        }
    }

    private void prune(long incoming, Path protectedFile) throws IOException {
        record Entry(Path path, long size, FileTime lastUsed) {}
        List<Entry> entries = new ArrayList<>();
        long total = 0;
        try (var stream = Files.list(root)) {
            for (Path path : stream.toList()) {
                // Never delete another process's in-flight staging file.
                if (!path.getFileName().toString().matches("[0-9a-f]{64}\\.pack")
                        || !Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                long size = Files.size(path);
                total += size;
                entries.add(new Entry(path, size, Files.getLastModifiedTime(path)));
            }
        }
        entries.sort(Comparator.comparing(Entry::lastUsed).thenComparing(e -> e.path().toString()));
        for (Entry entry : entries) {
            if (total <= limit - incoming) {
                break;
            }
            if (!entry.path().equals(protectedFile)) {
                Files.deleteIfExists(entry.path());
                total -= entry.size();
            }
        }
    }
}
