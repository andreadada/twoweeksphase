package link.sharedworld.integration;

import link.sharedworld.platform.SharedWorldPlatform;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.nio.file.Files;
import java.nio.file.Path;
import java.io.IOException;

/** Host bootstrap of native mapping integrations, isolated from optional classes. */
public final class MappingCompatibility {
    private static final Logger LOGGER = LoggerFactory.getLogger(MappingCompatibility.class);
    private MappingCompatibility() {}

    public static void prepareHost(Path worldDirectory, String worldId) {
        XaeroMapCompat.ensureWorldIdFile(worldDirectory);
        try {
            SharedWorldPlatform platform = SharedWorldPlatform.get();
            if (platform.isModLoaded("ftbteams")) {
                String version = platform.modVersion("ftbteams").orElse("");
                if (NativeMappingIds.initializeFtbTeams2001(worldDirectory, worldId, version)) {
                    LOGGER.info("Initialized stable FTB Teams manager identity for {}", worldId);
                }
            }
            if (platform.isModLoaded("journeymap")) {
                // JourneyMap itself owns the binary WorldUUID.dat format. Do not
                // fabricate it or change its native ID. The normal world snapshot
                // contains this file, including across integrated-server hosts.
                LOGGER.info("JourneyMap native mapping identity for {}: {}",
                        worldId, Files.isRegularFile(worldDirectory.resolve(NativeMappingIds.JOURNEYMAP_ID))
                        ? "present" : "will be created by JourneyMap if enabled");
            }
        } catch (IOException | RuntimeException | LinkageError exception) {
            LOGGER.warn("Optional native mapping preparation failed for {}", worldId, exception);
        }
    }
}
