package link.sharedworld.forge;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.command.SharedWorldCommands;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientPacketListener;
import net.minecraftforge.api.distmarker.Dist;
import net.minecraftforge.client.event.ClientPlayerNetworkEvent;
import net.minecraftforge.common.MinecraftForge;
import net.minecraftforge.event.GameShuttingDownEvent;
import net.minecraftforge.event.RegisterCommandsEvent;
import net.minecraftforge.event.TickEvent;
import net.minecraftforge.eventbus.api.IEventBus;
import net.minecraftforge.fml.common.Mod;
import net.minecraftforge.fml.event.lifecycle.FMLClientSetupEvent;
import net.minecraftforge.fml.javafmlmod.FMLJavaModLoadingContext;
import net.minecraftforge.fml.loading.FMLEnvironment;

/**
 * The Forge 1.20.1 entrypoint: a thin shim that initializes the loader-neutral
 * core and wires MinecraftForge's events to it; the mirror of the Fabric
 * SharedWorldFabricClient and NeoForge SharedWorldNeoForgeClient.
 *
 * <p>The core initializes inside {@link FMLClientSetupEvent} where the client
 * singleton is reliably available, and game-bus listeners register only after
 * init so no tick can observe an uninitialized core.
 */
@Mod("twoweeksphase")
public final class SharedWorldForgeClient {
    public SharedWorldForgeClient() {
        if (FMLEnvironment.dist != Dist.CLIENT) {
            return;
        }

        IEventBus modBus = FMLJavaModLoadingContext.get().getModEventBus();
        modBus.addListener((FMLClientSetupEvent event) -> event.enqueueWork(() -> {
            SharedWorldClient.init();
            ForgePeerPackChannel.install();
            registerGameListeners();
        }));
    }

    private static void registerGameListeners() {
        MinecraftForge.EVENT_BUS.addListener((net.minecraftforge.client.event.RenderGuiEvent.Post event) -> {
            Minecraft mc = Minecraft.getInstance();
            if (mc.options.hideGui || mc.screen != null) return;
            var state = link.sharedworld.sync.SyncHudState.current();
            if (state == null) return;
            var graphics = event.getGuiGraphics();
            int y = event.getWindow().getGuiScaledHeight() - 13;
            graphics.fill(4, y - 2, 14 + mc.font.width(state.label()), y + 10, 0x90000000);
            graphics.drawString(mc.font, state.label(), 8, y, state.color(), true);
        });
        MinecraftForge.EVENT_BUS.addListener((net.minecraftforge.client.event.ScreenEvent.Init.Post event) -> {
            if (!(event.getScreen() instanceof net.minecraft.client.gui.screens.PauseScreen)) return;
            var session = SharedWorldClient.playSessionTracker().currentSession();
            if (session == null) return;
            boolean host = session.role() == link.sharedworld.SharedWorldPlaySessionTracker.SessionRole.HOST;
            var button = net.minecraft.client.gui.components.Button.builder(
                    net.minecraft.network.chat.Component.literal(host ? "Send world" : "Sync world"),
                    ignored -> {
                        if (host) {
                            var manager = SharedWorldClient.hostingManager();
                            boolean started = manager.requestImmediateSnapshot();
                            Minecraft.getInstance().gui.getChat().addMessage(net.minecraft.network.chat.Component.literal(
                                    started ? "SharedWorld: publishing snapshot for connected players."
                                            : "SharedWorld: sync unavailable or already running."));
                        } else {
                            SharedWorldClient.guestCacheWarmer().requestRefresh();
                            Minecraft.getInstance().gui.getChat().addMessage(net.minecraft.network.chat.Component.literal(
                                    "SharedWorld: checking latest snapshot."));
                        }
                    }).bounds(8, 8, 104, 20).build();
            event.addListener(button);
        });
        MinecraftForge.EVENT_BUS.addListener((TickEvent.ClientTickEvent event) -> {
            if (event.phase == TickEvent.Phase.END) {
                SharedWorldClient.onEndClientTick(Minecraft.getInstance());
            }
        });
        MinecraftForge.EVENT_BUS.addListener((ClientPlayerNetworkEvent.LoggingIn event) -> {
            ClientPacketListener handler = event.getPlayer() != null
                    ? event.getPlayer().connection
                    : Minecraft.getInstance().getConnection();
            if (handler != null) {
                SharedWorldClient.onPlayJoin(handler, Minecraft.getInstance());
            }
        });
        MinecraftForge.EVENT_BUS.addListener((ClientPlayerNetworkEvent.LoggingOut event) -> {
            ClientPacketListener handler = event.getPlayer() != null
                    ? event.getPlayer().connection
                    : Minecraft.getInstance().getConnection();
            // A teardown with no reachable handler is caught by the core's
            // connectionless-session reconciler within two seconds.
            if (handler != null) {
                SharedWorldClient.onPlayDisconnectEvent(handler, Minecraft.getInstance());
            }
        });
        MinecraftForge.EVENT_BUS.addListener((GameShuttingDownEvent event) ->
                SharedWorldClient.onClientStopping(Minecraft.getInstance()));
        MinecraftForge.EVENT_BUS.addListener((RegisterCommandsEvent event) -> {
            // Include integrated-server commands only; dedicated server commands stay out.
            if (event.getCommandSelection() != net.minecraft.commands.Commands.CommandSelection.DEDICATED) {
                SharedWorldCommands.registerCommands(event.getDispatcher());
            }
        });
    }
}
