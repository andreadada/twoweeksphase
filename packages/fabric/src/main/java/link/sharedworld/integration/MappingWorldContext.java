package link.sharedworld.integration;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.host.SharedWorldServerIdentity;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientPacketListener;
import net.minecraft.server.MinecraftServer;

import java.nio.file.Path;

/** Narrow identity seam for optional map integrations. No changes to networking. */
public final class MappingWorldContext {
    private MappingWorldContext() {}

    public static Path managedHostRoot() {
        Minecraft client = Minecraft.getInstance();
        if (client == null) return null;
        MinecraftServer server = client.getSingleplayerServer();
        if (server == null || !SharedWorldServerIdentity.isManagedWorldServer(server)) return null;
        return SharedWorldServerIdentity.serverRoot(server);
    }

    public static String hostAddress() {
        Path root = managedHostRoot();
        if (root == null || root.getFileName() == null) return null;
        String address = SharedWorldJoinIdentity.serverAddress(root.getFileName().toString());
        return SharedWorldJoinIdentity.isCanonicalAddress(address) ? address : null;
    }

    public static String activeAddress() {
        Minecraft client = Minecraft.getInstance();
        return client == null ? null : addressFor(client.getConnection());
    }

    public static String addressFor(ClientPacketListener connection) {
        String host = hostAddress();
        if (host != null) return host;
        if (connection == null || connection.getServerData() == null) return null;
        var data = connection.getServerData();
        return SharedWorldClient.playSessionTracker().mappingAddressFor(data.name, data.ip, connection);
    }

    /** Current Voxy uses .voxy/saves/<server metadata> for guests. */
    public static Path voxyHostStoragePath() {
        String address = hostAddress();
        if (address == null) return null;
        return Minecraft.getInstance().gameDirectory.toPath().resolve(".voxy").resolve("saves")
                .resolve(address).toAbsolutePath().normalize();
    }
}
