package link.sharedworld.integration;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.FileAlreadyExistsException;
import java.util.UUID;

/** Native server identities are normal synced world data, never client caches.
 * FTB Teams 2001.x writes a manager SNBT containing id and extra. Seed only
 * a brand new manager, not existing teams or a newer format. */
public final class NativeMappingIds {
    public static final String JOURNEYMAP_ID = "data/WorldUUID.dat";
    public static final String FTB_TEAMS_2001_ID = "ftbteams/ftbteams.snbt";
    private NativeMappingIds() {}

    public static boolean isStandaloneMapId(String relativePath) {
        return JOURNEYMAP_ID.equals(relativePath) || "xaeromap.txt".equals(relativePath);
    }

    public static UUID ftbManagerId(String worldId) {
        if (!XaeroLegacyRecovery.validWorld(worldId)) throw new IllegalArgumentException("Invalid world ID");
        return UUID.nameUUIDFromBytes(("twoweeksphase:ftbteams:" + worldId.toLowerCase(java.util.Locale.ROOT))
                .getBytes(StandardCharsets.UTF_8));
    }

    /** False means existing data or unsupported version: native mod remains in charge. */
    public static boolean initializeFtbTeams2001(Path worldDirectory, String worldId, String version) throws IOException {
        if (version == null || !version.startsWith("2001.") || !XaeroLegacyRecovery.validWorld(worldId)
                || !Files.isDirectory(worldDirectory, LinkOption.NOFOLLOW_LINKS)) return false;
        Path folder = worldDirectory.resolve("ftbteams");
        if (Files.exists(folder, LinkOption.NOFOLLOW_LINKS)) {
            if (!Files.isDirectory(folder, LinkOption.NOFOLLOW_LINKS)) return false;
            try (var entries = Files.list(folder)) {
                if (entries.findAny().isPresent()) return false;
            }
        } else {
            Files.createDirectory(folder);
        }
        Path manager = worldDirectory.resolve(FTB_TEAMS_2001_ID);
        // Stage complete contents first; never replace the native manager.
        Path staged = Files.createTempFile(folder, ".sharedworld-ftb-id-", ".tmp");
        try {
            Files.writeString(staged, "{id:\"" + ftbManagerId(worldId) + "\",extra:{}}\n",
                    StandardCharsets.UTF_8);
            Files.move(staged, manager);
            return true;
        } catch (FileAlreadyExistsException alreadyInitialized) {
            return false;
        } finally {
            Files.deleteIfExists(staged);
        }
    }
}
