package link.sharedworld.screen;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.integration.XaeroLegacyRecovery;
import link.sharedworld.versioned.ClientCompat;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.network.chat.Component;

import java.io.IOException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;

/** Requires explicit selection of the destination world and old multiplayer folder. */
public final class XaeroRecoveryScreen extends link.sharedworld.versioned.VersionedScreen {
    private final SettingsScreen parent;
    private final String worldId;
    private final String worldName;
    private final SharedWorldStatusBanner banner = new SharedWorldStatusBanner();
    private EditBox source;
    private Button copy;
    private Button back;
    private boolean running;
    private String confirmedSource;
    private String entered = "";

    public XaeroRecoveryScreen(SettingsScreen parent, String worldId, String worldName) {
        super(Component.translatable("screen.sharedworld.recovery_title"));
        this.parent = parent;
        this.worldId = worldId;
        this.worldName = worldName;
    }

    @Override
    protected void init() {
        int w = Math.max(100, Math.min(280, this.width - 24));
        int left = (this.width - w) / 2;
        int top = Math.max(8, (this.height - 175) / 2);
        this.source = new EditBox(this.font, left, top + 55, w, 20, Component.translatable("screen.sharedworld.recovery_source"));
        this.source.setMaxLength(251);
        this.source.setValue(this.entered);
        this.source.setHint(Component.literal("Multiplayer_old.e4mc.link"));
        this.source.setResponder(value -> {
            this.entered = value;
            this.confirmedSource = null;
            this.updateButtons();
        });
        this.addRenderableWidget(this.source);
        this.copy = this.addRenderableWidget(Button.builder(Component.translatable("screen.sharedworld.recovery_copy"), button -> this.recover())
                .bounds(left, top + 82, w, 20).build());
        this.back = this.addRenderableWidget(Button.builder(Component.translatable("gui.back"), button -> this.onClose())
                .bounds(left, this.height - 27, w, 20).build());
        this.updateButtons();
    }

    private void updateButtons() {
        if (this.copy == null) return;
        this.copy.active = !this.running && XaeroLegacyRecovery.validWorld(this.worldId)
                && XaeroLegacyRecovery.validSource(this.entered.trim());
        this.copy.setMessage(Component.translatable(this.confirmedSource == null
                ? "screen.sharedworld.recovery_copy" : "screen.sharedworld.recovery_confirm"));
        if (this.back != null) this.back.active = !this.running;
        if (this.source != null) this.source.setEditable(!this.running);
    }

    @Override
    public void onClose() {
        if (!this.running) ClientCompat.setScreen(this.minecraft, this.parent);
    }

    @Override
    public void render(GuiGraphics graphics, int mouseX, int mouseY, float delta) {
        this.sharedworldRenderMenuBackground(graphics);
        int w = this.source.getWidth();
        int left = this.source.getX();
        int top = this.source.getY() - 55;
        graphics.drawCenteredString(this.font, this.title, this.width / 2, top, 0xFFFFFFFF);
        graphics.drawCenteredString(this.font, this.font.plainSubstrByWidth(this.worldName, w), this.width / 2, top + 12, 0xFFB8C5D6);
        WrappedText.draw(graphics, this.font, Component.translatable("screen.sharedworld.recovery_help"),
                left, top + 24, w, 0xFFA0A0A0);
        super.render(graphics, mouseX, mouseY, delta);
        this.banner.renderBottomCentered(graphics, this.font, this.width / 2, this.height - 31, w);
    }

    private void recover() {
        String old = this.entered.trim();
        if (this.running || !XaeroLegacyRecovery.validSource(old) || !XaeroLegacyRecovery.validWorld(this.worldId)) return;
        if (this.minecraft.level != null || ScreenGuards.localBusyReason(this.worldId,
                "screen.sharedworld.recovery_busy", "screen.sharedworld.recovery_busy") != null) {
            this.banner.set(SharedWorldStatusBanner.Kind.ERROR, Component.translatable("screen.sharedworld.recovery_busy"));
            return;
        }
        if (!old.equals(this.confirmedSource)) {
            this.confirmedSource = old;
            this.updateButtons();
            return;
        }
        this.running = true;
        this.confirmedSource = null;
        this.updateButtons();
        this.banner.set(SharedWorldStatusBanner.Kind.INFO, Component.translatable("screen.sharedworld.recovery_running"));
        var gameDir = this.minecraft.gameDirectory.toPath();
        CompletableFuture.supplyAsync(() -> {
            try {
                return XaeroLegacyRecovery.recover(gameDir, this.worldId, old);
            } catch (IOException | RuntimeException exception) {
                throw new CompletionException(exception);
            }
        }, SharedWorldClient.ioExecutor()).whenComplete((result, error) -> ScreenGuards.runIfCurrent(this, () -> {
            this.running = false;
            if (error != null) {
                SharedWorldClient.LOGGER.warn("Local Xaero data recovery could not finish", error);
                this.banner.set(SharedWorldStatusBanner.Kind.ERROR, Component.translatable("screen.sharedworld.recovery_failed"));
            } else if (result.folders() == 0) {
                this.banner.set(SharedWorldStatusBanner.Kind.WARNING, Component.translatable("screen.sharedworld.recovery_empty"));
            } else {
                this.banner.set(SharedWorldStatusBanner.Kind.INFO, Component.translatable("screen.sharedworld.recovery_result", result.copied(), result.skipped()));
            }
            this.updateButtons();
        }));
    }
}
