package link.sharedworld.screen;

import net.minecraft.network.chat.Component;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;

final class InitialSnapshotUploadPipelineTest {
    @TempDir Path temp;

    private static final InitialSnapshotUploadPipeline.UploadLease LEASE =
            new InitialSnapshotUploadPipeline.UploadLease("world", "host", 7L, "token");

    private static final InitialSnapshotUploadPipeline.ProgressSink QUIET =
            new InitialSnapshotUploadPipeline.ProgressSink() {
                @Override public void updateDeterminate(Component label, String phase, double fraction, Long done, Long total) {}
                @Override public void updateIndeterminate(Component label, String phase) {}
            };

    private static final class Fixture implements InitialSnapshotUploadPipeline.LeaseBackend,
            InitialSnapshotUploadPipeline.WorkingCopyStore {
        final Path working;
        int reset, uploaded, released, heartbeat, closed;
        boolean releaseInterrupted;
        Fixture(Path working) { this.working = working; }
        @Override public void resetWorkingCopy(String id) { reset++; }
        @Override public Path workingCopy(String id) { return working; }
        @Override public void releaseHost(String id, boolean graceful, long epoch, String token) {
            assertEquals(LEASE.worldId(), id);
            assertEquals(LEASE.runtimeEpoch(), epoch);
            assertEquals(LEASE.hostToken(), token);
            releaseInterrupted = Thread.currentThread().isInterrupted();
            released++;
        }
        @Override public void heartbeatHost(String id, long epoch, String token) { heartbeat++; }
        @Override public String canonicalAssignedPlayerUuidWithHyphens(String id) { return id; }
        InitialSnapshotUploadPipeline pipeline() {
            return new InitialSnapshotUploadPipeline(this, this,
                    (id, path, host, epoch, token, progress) -> {
                        assertEquals(LEASE.worldId(), id);
                        assertEquals(LEASE.runtimeEpoch(), epoch);
                        assertEquals(LEASE.hostToken(), token);
                        uploaded++;
                    },
                    tick -> {
                        tick.run();
                        return () -> closed++;
                    });
        }
    }

    @Test void importsWorldWithoutLocalOnlyDatabasesOrLocks() throws Exception {
        Path source = Files.createDirectory(temp.resolve("source"));
        Files.createDirectories(source.resolve("data"));
        Files.createDirectories(source.resolve("voxy"));
        Files.writeString(source.resolve("level.dat"), "world");
        Files.writeString(source.resolve("session.lock"), "lock");
        Files.writeString(source.resolve("level.dat_old"), "old");
        Files.writeString(source.resolve("data/DistantHorizons.sqlite"), "cache");
        Files.writeString(source.resolve("data/DistantHorizons.sqlite-wal"), "cache");
        Files.writeString(source.resolve("voxy/cache"), "cache");
        Files.writeString(source.resolve("data/player.dat"), "player");
        Fixture fixture = new Fixture(temp.resolve("working"));
        fixture.pipeline().run(LEASE, source, QUIET);
        assertEquals(1, fixture.reset);
        assertEquals(1, fixture.uploaded);
        assertEquals(1, fixture.released);
        assertEquals(1, fixture.heartbeat);
        assertEquals(1, fixture.closed);
        assertEquals("world", Files.readString(fixture.working.resolve("level.dat")));
        assertEquals("player", Files.readString(fixture.working.resolve("data/player.dat")));
        for (String skipped : new String[]{"session.lock", "level.dat_old", "data/DistantHorizons.sqlite",
                "data/DistantHorizons.sqlite-wal", "voxy/cache"}) {
            assertFalse(Files.exists(fixture.working.resolve(skipped)), skipped);
        }
        assertEquals("old", Files.readString(source.resolve("level.dat_old")));
    }

    @Test void rejectsSourceOverlapBeforeAnyReset() throws Exception {
        Path source = Files.createDirectory(temp.resolve("source"));
        Path marker = Files.writeString(source.resolve("level.dat"), "untouched");
        for (Path target : new Path[]{source, source.resolve("child"), temp}) {
            Fixture fixture = new Fixture(target);
            assertThrows(IOException.class, () -> fixture.pipeline().run(LEASE, source, QUIET));
            assertEquals(0, fixture.reset);
            assertEquals(0, fixture.uploaded);
            assertEquals(1, fixture.released);
            assertEquals("untouched", Files.readString(marker));
        }
    }

    @Test void refusesSymlinkBeforeResetAndDoesNotReadExternalFile() throws Exception {
        Path source = Files.createDirectory(temp.resolve("source"));
        Path outside = Files.writeString(temp.resolve("private"), "private");
        try {
            Files.createSymbolicLink(source.resolve("link"), outside);
        } catch (IOException | UnsupportedOperationException failure) {
            org.junit.jupiter.api.Assumptions.assumeTrue(false, "Symbolic links unavailable");
        }
        Fixture fixture = new Fixture(temp.resolve("working"));
        assertThrows(IOException.class, () -> fixture.pipeline().run(LEASE, source, QUIET));
        assertEquals(0, fixture.reset);
        assertEquals(0, fixture.uploaded);
        assertEquals(1, fixture.released);
        assertEquals("private", Files.readString(outside));
    }

    @Test void keepaliveStartupFailureStillReleasesLease() throws Exception {
        Fixture fixture = new Fixture(temp.resolve("working"));
        InitialSnapshotUploadPipeline pipeline = new InitialSnapshotUploadPipeline(fixture, fixture,
                (a,b,c,d,e,f) -> fail("Must not upload"), tick -> { throw new IllegalStateException("scheduler unavailable"); });
        assertThrows(IllegalStateException.class, () -> pipeline.run(LEASE, temp.resolve("source"), QUIET));
        assertEquals(1, fixture.released);
        assertEquals(0, fixture.reset);
    }

    @Test void cancellationReleasesLeaseAndRestoresInterruptStatus() throws Exception {
        Path source = Files.createDirectory(temp.resolve("source"));
        Files.writeString(source.resolve("level.dat"), "world");
        Fixture fixture = new Fixture(temp.resolve("working"));
        AtomicReference<Throwable> failure = new AtomicReference<>();
        AtomicInteger preserved = new AtomicInteger();
        Thread thread = new Thread(() -> {
            Thread.currentThread().interrupt();
            try {
                fixture.pipeline().run(LEASE, source, QUIET);
            } catch (Throwable error) {
                failure.set(error);
                if (Thread.currentThread().isInterrupted()) preserved.incrementAndGet();
            }
        });
        thread.start();
        thread.join(5000);
        assertFalse(thread.isAlive());
        assertInstanceOf(IOException.class, failure.get());
        assertEquals(1, preserved.get());
        assertEquals(1, fixture.released);
        assertFalse(fixture.releaseInterrupted);
        assertEquals(0, fixture.reset);
    }
}
