package link.sharedworld.versioned;

import link.sharedworld.integration.SharedWorldJoinIdentity;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.ConnectScreen;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.multiplayer.ServerData;
import net.minecraft.client.multiplayer.resolver.ServerAddress;

/** Version-specific server-connect entry point (startConnecting arity and ServerData moved). */
public final class ConnectCompat {
    private ConnectCompat() {
    }

    public static void startConnecting(Screen parent, Minecraft minecraft, String target, String worldId, String worldName) {
        String endpoint = link.sharedworld.integration.JoinTargetValidation.requireValid(target);
        ServerAddress address = ServerAddress.parseString(endpoint);
        if (address.getHost().isBlank()) {
            throw new IllegalArgumentException("SharedWorld received an invalid Minecraft server address. Reopen the world list and retry.");
        }
        // Forge modpacks may reconstruct the connection from ServerData.ip
        // during reconnect. Keep the stable label, but never put a synthetic
        // non-routable world identity in the actual endpoint field.
        String identity = SharedWorldJoinIdentity.metadataAddress(worldId, target);
        ServerData serverData = new ServerData(identity, endpoint, false);
        ConnectScreen.startConnecting(parent, minecraft, address, serverData, false);
    }
}
