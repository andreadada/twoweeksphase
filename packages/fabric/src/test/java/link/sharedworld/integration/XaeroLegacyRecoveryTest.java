package link.sharedworld.integration;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.*;

final class XaeroLegacyRecoveryTest {
    @TempDir Path temp;
    private static final String WORLD = "world_0123456789abcdef0123456789abcdef";
    private static final String OLD = "Multiplayer_old-tunnel.e4mc.link";

    @Test
    void copiesMissingFilesAcrossLayoutsWithoutTouchingSourcesOrOtherWorlds() throws Exception {
        Path legacy = Files.createDirectories(temp.resolve("XaeroWaypoints").resolve(OLD).resolve("dim%0"));
        Files.writeString(legacy.resolve("mw$123_1.txt"), "old waypoint");
        Files.writeString(legacy.resolve("other.txt"), "old version");
        Path target = Files.createDirectories(temp.resolve("XaeroWaypoints")
                .resolve(SharedWorldJoinIdentity.xaeroMultiplayerRoot(WORLD)).resolve("dim%0"));
        Files.writeString(target.resolve("other.txt"), "new version");
        Path map = Files.createDirectories(temp.resolve("XaeroWorldMap").resolve(OLD + "_DIM-1"));
        Files.writeString(map.resolve("region.zip"), "region");
        Files.writeString(map.resolve(".lock"), "lock");
        Path other = Files.createDirectories(temp.resolve("XaeroWorldMap").resolve(OLD + "-different"));
        Files.writeString(other.resolve("private.zip"), "other world");

        var result = XaeroLegacyRecovery.recover(temp, WORLD, OLD);
        assertEquals(2, result.folders());
        assertEquals(2, result.copied());
        assertEquals(2, result.skipped());
        assertEquals("new version", Files.readString(target.resolve("other.txt")));
        assertEquals("old waypoint", Files.readString(target.resolve("mw$123_1.txt")));
        assertTrue(Files.exists(legacy.resolve("mw$123_1.txt")));
        Path newMap = temp.resolve("XaeroWorldMap").resolve(SharedWorldJoinIdentity.xaeroMultiplayerRoot(WORLD) + "_DIM-1");
        assertTrue(Files.exists(newMap.resolve("region.zip")));
        assertFalse(Files.exists(newMap.resolve(".lock")));
        assertFalse(Files.exists(newMap.resolve("private.zip")));
        assertEquals(0, XaeroLegacyRecovery.recover(temp, WORLD, OLD).copied());
    }

    @Test
    void rejectsTraversalAndOtherSharedWorldIdentities() {
        assertFalse(XaeroLegacyRecovery.validSource("Multiplayer_../../outside"));
        assertFalse(XaeroLegacyRecovery.validSource("Multiplayer_123.sharedworld.link"));
        assertFalse(XaeroLegacyRecovery.validWorld("../other"));
        assertThrows(IllegalArgumentException.class, () -> XaeroLegacyRecovery.recover(temp, WORLD, "../outside"));
    }
}
