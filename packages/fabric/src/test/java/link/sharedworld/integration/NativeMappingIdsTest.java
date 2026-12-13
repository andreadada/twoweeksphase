package link.sharedworld.integration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.*;

final class NativeMappingIdsTest {
    @TempDir Path temp;
    private static final String WORLD = "world_0123456789abcdef0123456789abcdef";

    @Test
    void independentFirstHostsSeedSameManagerIdentity() throws Exception {
        Path a = Files.createDirectory(temp.resolve("a"));
        Path b = Files.createDirectory(temp.resolve("b"));
        assertTrue(NativeMappingIds.initializeFtbTeams2001(a, WORLD, "2001.3.0"));
        assertTrue(NativeMappingIds.initializeFtbTeams2001(b, WORLD, "2001.3.0"));
        assertEquals(Files.readString(a.resolve(NativeMappingIds.FTB_TEAMS_2001_ID)),
                Files.readString(b.resolve(NativeMappingIds.FTB_TEAMS_2001_ID)));
        assertNotEquals(NativeMappingIds.ftbManagerId(WORLD),
                NativeMappingIds.ftbManagerId("world_abcdef0123456789abcdef0123456789"));
    }

    @Test
    void neverReplaceExistingManagerOrSeedNewerFormats() throws Exception {
        Path a = Files.createDirectory(temp.resolve("a"));
        Files.createDirectory(a.resolve("ftbteams"));
        Path existing = a.resolve(NativeMappingIds.FTB_TEAMS_2001_ID);
        Files.writeString(existing, "{id:\"original\",extra:{custom:1}}");
        assertFalse(NativeMappingIds.initializeFtbTeams2001(a, WORLD, "2001.3.0"));
        assertEquals("{id:\"original\",extra:{custom:1}}", Files.readString(existing));
        Path b = Files.createDirectory(temp.resolve("b"));
        assertFalse(NativeMappingIds.initializeFtbTeams2001(b, WORLD, "2101.1.0"));
        assertFalse(Files.exists(b.resolve("ftbteams")));
    }

    @Test
    void onlyStandaloneMappingIdsMaySurviveAnAbsentLegacySnapshotEntry() {
        assertTrue(NativeMappingIds.isStandaloneMapId("data/WorldUUID.dat"));
        assertTrue(NativeMappingIds.isStandaloneMapId("xaeromap.txt"));
        assertFalse(NativeMappingIds.isStandaloneMapId("ftbteams/ftbteams.snbt"));
        assertFalse(NativeMappingIds.isStandaloneMapId("data/raids.dat"));
        assertFalse(NativeMappingIds.isStandaloneMapId("DIM-1/data/WorldUUID.dat"));
    }
}
