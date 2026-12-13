package link.sharedworld.forge;

import link.sharedworld.CanonicalPlayerIdentity;
import link.sharedworld.SharedWorldClient;
import link.sharedworld.SharedWorldDevSessionBridge;
import link.sharedworld.SharedWorldPlaySessionTracker;
import link.sharedworld.host.SharedWorldServerIdentity;
import link.sharedworld.sync.ManagedWorldStore;
import link.sharedworld.sync.PeerPackTransport;
import link.sharedworld.sync.SharedWorldPack;
import net.minecraft.client.Minecraft;
import net.minecraft.network.FriendlyByteBuf;
import net.minecraft.resources.ResourceLocation;
import net.minecraft.server.level.ServerPlayer;
import net.minecraftforge.network.NetworkDirection;
import net.minecraftforge.network.NetworkEvent;
import net.minecraftforge.network.NetworkRegistry;
import net.minecraftforge.network.PacketDistributor;
import net.minecraftforge.network.simple.SimpleChannel;

import java.io.IOException;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.*;

 /**
  * Forge 1.20.1 peer transfer over the existing authenticated play channel.
  * Direct LAN/VPN uses the direct game connection; e4mc may relay it.
  * No separate ports, tokens or cloud credentials are disclosed. One bounded
  * chunk request at a time; all disk IO happens outside the game threads.
  */
final class ForgePeerPackChannel {
    private static final String VERSION = "1";
    private static final int CHUNK = 256 * 1024;
    private static final long MAX_PACK = 96L * 1024 * 1024;
    private static final SimpleChannel CHANNEL = NetworkRegistry.newSimpleChannel(
            new ResourceLocation("twoweeksphase", "peer_pack"), () -> VERSION,
            ForgePeerPackChannel::compatible, ForgePeerPackChannel::compatible);
    private static final Semaphore CLIENT_SLOT = new Semaphore(1);
    private static final Semaphore HOST_SLOTS = new Semaphore(4);
    private static final java.util.Set<UUID> HOST_BUSY = ConcurrentHashMap.newKeySet();
    private static final ConcurrentHashMap<UUID, CompletableFuture<Reply>> PENDING = new ConcurrentHashMap<>();

    private static boolean compatible(String version) {
        return VERSION.equals(version) || NetworkRegistry.ABSENT.equals(version)
                || NetworkRegistry.ACCEPTVANILLA.equals(version);
    }

    static void install() {
        CHANNEL.registerMessage(0, Request.class, Request::encode, Request::decode,
                ForgePeerPackChannel::receiveRequest, Optional.of(NetworkDirection.PLAY_TO_SERVER));
        CHANNEL.registerMessage(1, Reply.class, Reply::encode, Reply::decode,
                ForgePeerPackChannel::receiveReply, Optional.of(NetworkDirection.PLAY_TO_CLIENT));
        CHANNEL.registerMessage(2, Notice.class, Notice::encode, Notice::decode,
                ForgePeerPackChannel::receiveNotice, Optional.of(NetworkDirection.PLAY_TO_CLIENT));
        PeerPackTransport.install(ForgePeerPackChannel::fetch);
        PeerPackTransport.installAnnouncer(ForgePeerPackChannel::announce);
    }

    private record Request(UUID requestId, String world, long epoch, String pack,
                           String hash, long size, long offset) {
        void encode(FriendlyByteBuf b) {
            b.writeUUID(requestId); b.writeUtf(world, 128); b.writeLong(epoch);
            b.writeUtf(pack, 256); b.writeUtf(hash, 64); b.writeLong(size); b.writeLong(offset);
        }
        static Request decode(FriendlyByteBuf b) {
            return new Request(b.readUUID(), b.readUtf(128), b.readLong(), b.readUtf(256),
                    b.readUtf(64), b.readLong(), b.readLong());
        }
    }

    private record Reply(UUID requestId, long offset, byte[] bytes) {
        void encode(FriendlyByteBuf b) { b.writeUUID(requestId); b.writeLong(offset); b.writeByteArray(bytes); }
        static Reply decode(FriendlyByteBuf b) { return new Reply(b.readUUID(), b.readLong(), b.readByteArray(CHUNK)); }
    }

    private record Notice(String world, long epoch) {
        void encode(FriendlyByteBuf b) { b.writeUtf(world, 128); b.writeLong(epoch); }
        static Notice decode(FriendlyByteBuf b) { return new Notice(b.readUtf(128), b.readLong()); }
    }

    private static void announce(String world, long epoch) {
        var server = Minecraft.getInstance().getSingleplayerServer();
        if (server == null) return;
        server.execute(() -> {
            var active = SharedWorldClient.hostingManager().activeHostSession();
            if (active == null || !world.equals(active.worldId()) || active.runtimeEpoch() != epoch) return;
            for (ServerPlayer player : server.getPlayerList().getPlayers()) {
                if (CHANNEL.isRemotePresent(player.connection.connection)) {
                    CHANNEL.send(PacketDistributor.PLAYER.with(() -> player), new Notice(world, epoch));
                }
            }
        });
    }

    private static void receiveNotice(Notice notice, java.util.function.Supplier<NetworkEvent.Context> supplier) {
        var context = supplier.get();
        context.enqueueWork(() -> {
            var session = SharedWorldClient.playSessionTracker().currentSession();
            if (session != null && session.role() == SharedWorldPlaySessionTracker.SessionRole.GUEST
                    && notice.world.equals(session.worldId()) && notice.epoch == session.runtimeEpoch()) {
                SharedWorldClient.guestCacheWarmer().requestRefresh();
            }
        });
        context.setPacketHandled(true);
    }

    private static boolean eligible(ServerPlayer player, Request request) {
        if (player == null || player.getServer() == null || !SharedWorldDevSessionBridge.isHostingSharedWorld()) return false;
        var active = SharedWorldClient.hostingManager().activeHostSession();
        return active != null && active.worldId().equals(request.world)
                && active.runtimeEpoch() == request.epoch
                && SharedWorldServerIdentity.isServerForWorkingCopy(player.getServer(),
                   new ManagedWorldStore().workingCopy(active.worldId()))
                && player.getServer().getPlayerList().getPlayer(player.getUUID()) == player
                && SharedWorldDevSessionBridge.hostedMemberGrants().values().stream()
                   .anyMatch(member -> CanonicalPlayerIdentity.sameUuid(member.playerUuid(), player.getUUID().toString()));
    }

    private static void receiveRequest(Request request, java.util.function.Supplier<NetworkEvent.Context> supplier) {
        var context = supplier.get();
        var player = context.getSender();
        context.enqueueWork(() -> {
            if (!eligible(player, request) || request.size <= 0 || request.size > MAX_PACK
                    || request.offset < 0 || request.offset >= request.size
                    || !request.hash.matches("[0-9a-f]{64}")
                    || !(SharedWorldPack.PACK_ID.equals(request.pack) || request.pack.startsWith("region-bundle:"))) {
                if (player != null) send(player, new Reply(request.requestId, request.offset, new byte[0]));
                return;
            }
            UUID uuid = player.getUUID();
            if (!HOST_BUSY.add(uuid)) {
                send(player, new Reply(request.requestId, request.offset, new byte[0]));
                return;
            }
            if (!HOST_SLOTS.tryAcquire()) {
                HOST_BUSY.remove(uuid);
                send(player, new Reply(request.requestId, request.offset, new byte[0]));
                return;
            }
            SharedWorldClient.ioExecutor().execute(() -> {
                byte[] data = new byte[0];
                try {
                    ManagedWorldStore store = new ManagedWorldStore();
                    if (request.hash.equals(store.baselineHashes(request.world).get(request.pack))) {
                        Path file = SharedWorldPack.PACK_ID.equals(request.pack)
                                ? store.packBaselineFile(request.world)
                                : store.regionBundleBaselineFile(request.world, request.pack);
                        if (Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) && Files.size(file) == request.size) {
                            try (RandomAccessFile in = new RandomAccessFile(file.toFile(), "r")) {
                                if (in.length() == request.size) {
                                    in.seek(request.offset);
                                    data = new byte[(int)Math.min(CHUNK, request.size - request.offset)];
                                    in.readFully(data);
                                }
                            }
                        }
                    }
                } catch (IOException | RuntimeException ignored) { data = new byte[0]; }
                finally { HOST_BUSY.remove(uuid); HOST_SLOTS.release(); }
                byte[] result = data;
                var server = player.getServer();
                if (server != null) server.execute(() -> {
                    if (eligible(player, request)) send(player, new Reply(request.requestId, request.offset, result));
                });
            });
        });
        context.setPacketHandled(true);
    }

    private static void send(ServerPlayer player, Reply reply) {
        CHANNEL.send(PacketDistributor.PLAYER.with(() -> player), reply);
    }

    private static void receiveReply(Reply reply, java.util.function.Supplier<NetworkEvent.Context> supplier) {
        var context = supplier.get();
        var pending = PENDING.get(reply.requestId);
        if (pending != null) pending.complete(reply);
        context.setPacketHandled(true);
    }

    private static boolean fetch(String world, String pack, String hash, long size, Path output)
            throws IOException, InterruptedException {
        if (!CLIENT_SLOT.tryAcquire()) return false;
        try {
            var mc = Minecraft.getInstance();
            var session = SharedWorldClient.playSessionTracker().currentSession();
            var handler = mc.getConnection();
            if (session == null || session.role() != SharedWorldPlaySessionTracker.SessionRole.GUEST
                    || !world.equals(session.worldId()) || handler == null
                    || !CHANNEL.isRemotePresent(handler.getConnection())) return false;
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(90);
            try (OutputStream out = Files.newOutputStream(output)) {
                for (long offset = 0; offset < size;) {
                    if (System.nanoTime() >= deadline || mc.getConnection() != handler
                            || !session.equals(SharedWorldClient.playSessionTracker().currentSession())) return false;
                    UUID id = UUID.randomUUID();
                    CompletableFuture<Reply> future = new CompletableFuture<>();
                    PENDING.put(id, future);
                    try {
                        CHANNEL.sendToServer(new Request(id, world, session.runtimeEpoch(), pack, hash, size, offset));
                        Reply reply = future.get(1500, TimeUnit.MILLISECONDS);
                        int expected = (int)Math.min(CHUNK, size - offset);
                        if (reply.offset != offset || reply.bytes.length != expected) return false;
                        out.write(reply.bytes);
                        offset += expected;
                    } catch (ExecutionException | TimeoutException failure) {
                        return false;
                    } finally {
                        PENDING.remove(id);
                    }
                }
            }
            return true;
        } finally {
            CLIENT_SLOT.release();
        }
    }
}
