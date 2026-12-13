package link.sharedworld.sync;

import link.sharedworld.api.SharedWorldModels.DownloadPackPlanDto;
import link.sharedworld.api.SharedWorldModels.DownloadPlanStepDto;
import link.sharedworld.api.SharedWorldModels.PackedManifestFileDto;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicInteger;
import static org.junit.jupiter.api.Assertions.*;

class PeerPackTransportTest {
    @TempDir Path temp;
    @AfterEach void reset() { PeerPackTransport.install(null); }

    private DownloadPackPlanDto plan(byte[] body, long cost) {
        return new DownloadPackPlanDto("non-region", LocalWorldHasher.hashBytes(body), body.length,
                new PackedManifestFileDto[0],
                new DownloadPlanStepDto[]{new DownloadPlanStepDto("pack-full", "key", cost, null, null, null)});
    }

    @Test void acceptsOnlyExactManifestBytes() throws Exception {
        byte[] expected = new byte[]{1, 2, 3, 4};
        Path out = temp.resolve("pack");
        PeerPackTransport.install((world, pack, hash, size, target) -> {
            Files.write(target, expected); return true;
        });
        assertTrue(PeerPackTransport.tryFetch("world", plan(expected, 4), out));
        PeerPackTransport.install((world, pack, hash, size, target) -> {
            Files.write(target, new byte[]{4, 3, 2, 1}); return true;
        });
        assertFalse(PeerPackTransport.tryFetch("world", plan(expected, 4), out));
    }

    @Test void prefersSmallCloudDeltaAndFallsBackOnPeerFailure() throws Exception {
        byte[] expected = new byte[100];
        AtomicInteger calls = new AtomicInteger();
        PeerPackTransport.install((world, pack, hash, size, target) -> {
            calls.incrementAndGet(); throw new java.io.IOException("peer disconnected");
        });
        assertFalse(PeerPackTransport.tryFetch("world", plan(expected, 5), temp.resolve("pack")));
        assertEquals(0, calls.get());
        assertFalse(PeerPackTransport.tryFetch("world", plan(expected, 100), temp.resolve("pack")));
        assertEquals(1, calls.get());
    }
}
