package link.sharedworld.host;

import link.sharedworld.api.SharedWorldModels.WorldSummaryDto;
import link.sharedworld.integration.MappingCompatibility;
import link.sharedworld.sync.ManagedWorldStore;
import link.sharedworld.sync.WorldSyncProgress;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.Objects;
import java.util.function.Consumer;
import java.util.function.LongPredicate;
import java.util.function.Supplier;

final class HostWorldBootstrap {
    private final SharedWorldHostingManager.SyncAccess syncAccess;
    private final ManagedWorldStore worldStore;
    private final SharedWorldHostingManager.WorldOpenController worldOpenController;

    HostWorldBootstrap(
            SharedWorldHostingManager.SyncAccess syncAccess,
            ManagedWorldStore worldStore,
            SharedWorldHostingManager.WorldOpenController worldOpenController
    ) {
        this.syncAccess = Objects.requireNonNull(syncAccess, "syncAccess");
        this.worldStore = Objects.requireNonNull(worldStore, "worldStore");
        this.worldOpenController = Objects.requireNonNull(worldOpenController, "worldOpenController");
    }

    void prepareAndOpen(
            long startupAttemptId,
            WorldSummaryDto world,
            Supplier<String> hostPlayerUuid,
            long runtimeEpoch,
            String hostToken,
            boolean recoverLocalCrashState,
            boolean publishLocalChangesFirst,
            LongPredicate isActiveStartupAttempt,
            Consumer<WorldSyncProgress> progressSink,
            Runnable onOpeningWorld
    ) throws Exception {
        if (!isActiveStartupAttempt.test(startupAttemptId)) {
            return;
        }

        String resolvedHostPlayerUuid = hostPlayerUuid.get();
        // Also renames a pre-0.5.3 "current" working copy to the per-world level id.
        this.worldStore.ensureWorldContainer(world.id());
        Path worldDirectory = this.worldStore.workingCopy(world.id());
        if (recoverLocalCrashState || publishLocalChangesFirst) {
            if (!Files.exists(worldDirectory)) {
                throw new IllegalStateException("Publishing local progress requires an existing managed working copy.");
            }
            // Stale stat-based file hashes cannot decide whether this local
            // progress is already published. A failed upload stops startup.
            Files.deleteIfExists(this.worldStore.scanCacheFile(world.id()));
            this.syncAccess.uploadSnapshot(
                    world.id(),
                    worldDirectory,
                    resolvedHostPlayerUuid,
                    runtimeEpoch,
                    hostToken,
                    progressSink::accept
            );
            if (!isActiveStartupAttempt.test(startupAttemptId)) {
                return;
            }
            if (!recoverLocalCrashState) {
                // The next step can download only after local progress is published.
                this.worldStore.clearLocalChanges(world.id());
            }
        }
        if (!recoverLocalCrashState) {
            worldDirectory = this.syncAccess.ensureSynchronizedWorkingCopy(
                    world.id(),
                    resolvedHostPlayerUuid,
                    progressSink::accept
            );
        }
        if (!isActiveStartupAttempt.test(startupAttemptId)) {
            return;
        }
        // From here the integrated server mutates the working copy: mark it as
        // holding possibly-unpublished progress until the release lane's final
        // upload clears the marker.
        this.worldStore.markLocalChanges(world.id(), resolvedHostPlayerUuid, Instant.now().toString());
        // Initialize supported native IDs before any mapping mod opens its world.
        MappingCompatibility.prepareHost(worldDirectory, world.id());
        onOpeningWorld.run();
        this.worldOpenController.openExistingWorld(this.worldStore, world, worldDirectory,
                () -> isActiveStartupAttempt.test(startupAttemptId));
    }
}
