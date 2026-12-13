package link.sharedworld.sync;

import link.sharedworld.api.SharedWorldModels.DownloadPackPlanDto;
import java.nio.file.Files;
import java.nio.file.Path;
import java.io.IOException;

/** Optional loader transport. Only the authenticated cloud download plan
 * may select a pack; peer bytes are never trusted until SHA-256 matches. */
public final class PeerPackTransport {
    public interface Fetcher {
        boolean fetch(String worldId, String packId, String hash, long size, Path output)
                throws IOException, InterruptedException;
    }
    private static volatile Fetcher fetcher;
    private static volatile java.util.function.BiConsumer<String, Long> announcer;
    private PeerPackTransport() {}
    public static void install(Fetcher implementation) { fetcher = implementation; }

    public static void installAnnouncer(java.util.function.BiConsumer<String, Long> implementation) {
        announcer = implementation;
    }

    /** Called on the client thread only, after the durable publish and local baseline refresh. */
    public static void announceSnapshot(String worldId, long epoch) {
        var current = announcer;
        if (current != null) {
            try { current.accept(worldId, epoch); }
            catch (RuntimeException ignored) { /* Backend snapshot events remain authoritative. */ }
        }
    }

    static boolean tryFetch(String worldId, DownloadPackPlanDto pack, Path output) throws InterruptedException {
        Fetcher current = fetcher;
        if (current == null || pack.hash() == null || !pack.hash().matches("[0-9a-f]{64}")
                || pack.size() <= 0 || pack.size() > 96L * 1024 * 1024) return false;
        // A tiny cloud delta is cheaper than requesting a full peer pack.
        long cloudBytes = 0;
        for (var step : pack.steps()) {
            cloudBytes += Math.max(0L, step.artifactSize());
            if (cloudBytes >= pack.size()) break;
        }
        if (cloudBytes < pack.size() / 2) return false;
        try {
            return current.fetch(worldId, pack.packId(), pack.hash(), pack.size(), output)
                    && Files.size(output) == pack.size()
                    && pack.hash().equals(LocalWorldHasher.hashFile(output));
        } catch (IOException | RuntimeException ignored) {
            return false;
        }
    }
}
