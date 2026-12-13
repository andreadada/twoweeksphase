package link.sharedworld.sync;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.SharedWorldPlaySessionTracker;
import link.sharedworld.host.SharedWorldHostingManager;
import net.minecraft.client.Minecraft;
import net.minecraft.network.chat.Component;

/** Session-scoped indicator. A successful snapshot is not a promise that
 * every subsequent game tick has already been saved. */
public final class SyncHudState {
    public record View(String label, int color) {}
    private static View current;
    private static String world;
    private static SharedWorldPlaySessionTracker.SessionRole role;
    private static String status;

    public static View current() { return current; }

    public static void tick(Minecraft client) {
        var session = SharedWorldClient.playSessionTracker().currentSession();
        if (client.level == null || session == null) {
            current = null; world = null; role = null; status = null;
            return;
        }
        String next;
        String label;
        int color;
        if (session.role() == SharedWorldPlaySessionTracker.SessionRole.HOST) {
            var host = SharedWorldClient.hostingManager();
            if (host.isBackgroundSaveInFlight() || host.phase() == SharedWorldHostingManager.Phase.RELEASING) {
                next = "busy"; label = "SYNC - Publishing"; color = 0xFFFFD166;
            } else if (host.hasAutosaveError() || host.phase() == SharedWorldHostingManager.Phase.ERROR) {
                next = "error"; label = "SYNC - Save failed"; color = 0xFFFF6666;
            } else if (host.phase() == SharedWorldHostingManager.Phase.RUNNING) {
                next = "ready"; label = "SYNC"; color = 0xFF55DD88;
            } else {
                next = "waiting"; label = "SYNC - Waiting"; color = 0xFFFFD166;
            }
        } else {
            var warmer = SharedWorldClient.guestCacheWarmer();
            if (warmer.isSyncing()) {
                next = "busy"; label = "SYNC - Receiving " + (int)(100 * Math.max(0, Math.min(1, warmer.syncFraction()))) + "%"; color = 0xFFFFD166;
            } else if (warmer.hasSyncError()) {
                next = "error"; label = "SYNC - Retry needed"; color = 0xFFFF6666;
            } else if (warmer.hasVerifiedCopy()) {
                next = "ready"; label = "SYNC"; color = 0xFF55DD88;
            } else {
                next = "waiting"; label = "SYNC - Checking"; color = 0xFFFFD166;
            }
        }
        boolean sameSession = session.worldId().equals(world) && session.role() == role;
        if (sameSession && !next.equals(status)) {
            String notice = switch (next) {
                case "ready" -> "SharedWorld: latest snapshot saved locally or published.";
                case "busy" -> session.role() == SharedWorldPlaySessionTracker.SessionRole.HOST
                        ? "SharedWorld: publishing snapshot." : "SharedWorld: receiving latest world.";
                case "error" -> "SharedWorld: synchronization needs attention; check the last published backup before hosting.";
                default -> null;
            };
            if (notice != null) link.sharedworld.versioned.ClientCompat.showChatMessage(client, Component.literal(notice));
        }
        world = session.worldId(); role = session.role(); status = next;
        current = new View(label, color);
    }
}
