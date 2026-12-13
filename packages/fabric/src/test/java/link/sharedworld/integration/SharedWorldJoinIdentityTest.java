package link.sharedworld.integration;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

final class SharedWorldJoinIdentityTest {
    @Test
    void theAddressIsTheWorldIdHexUnderOurDomain() {
        assertEquals("de822dd1dbf74fb091e4776329f94957.sharedworld.link",
                SharedWorldJoinIdentity.serverAddress("world_de822dd1dbf74fb091e4776329f94957"));
        assertEquals("Multiplayer_de822dd1dbf74fb091e4776329f94957.sharedworld.link",
                SharedWorldJoinIdentity.xaeroMultiplayerRoot("world_de822dd1dbf74fb091e4776329f94957"));
    }

    @Test
    void unrelatedConnectionsKeepTheirActualAddressAndSharedWorldsDoNotFollowTheTunnel() {
        String world = "world_de822dd1dbf74fb091e4776329f94957";
        assertEquals(SharedWorldJoinIdentity.metadataAddress(world, "first.e4mc.link"),
                SharedWorldJoinIdentity.metadataAddress(world, "second.e4mc.link"));
        assertEquals("unrelated.example", SharedWorldJoinIdentity.metadataAddress(null, "unrelated.example"));
        org.junit.jupiter.api.Assertions.assertNotEquals(
                SharedWorldJoinIdentity.metadataAddress(world, "same.e4mc.link"),
                SharedWorldJoinIdentity.metadataAddress("world_0123456789abcdef0123456789abcdef", "same.e4mc.link"));
    }

    @Test
    void recognizesOnlyRealCanonicalSharedWorldAddresses() {
        assertEquals(true, SharedWorldJoinIdentity.isCanonicalAddress("de822dd1dbf74fb091e4776329f94957.sharedworld.link"));
        assertEquals(false, SharedWorldJoinIdentity.isCanonicalAddress("unknown.sharedworld.link"));
        assertEquals(false, SharedWorldJoinIdentity.isCanonicalAddress("sharedworld.link"));
        assertEquals(false, SharedWorldJoinIdentity.isCanonicalAddress("de822dd1dbf74fb091e4776329f94957.sharedworld.link.example.org"));
    }

    @Test
    void punctuationNeverReachesTheFolderName() {
        // Xaero's Minimap escapes "_" and "/" in folder names and the World Map
        // does not; an address without them keeps both roots identical.
        assertEquals("world1abc.sharedworld.link", SharedWorldJoinIdentity.serverAddress("World-1_ABC/"));
        assertEquals("unknown.sharedworld.link", SharedWorldJoinIdentity.serverAddress(null));
    }
}
