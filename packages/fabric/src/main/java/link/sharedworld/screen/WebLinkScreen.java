package link.sharedworld.screen;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.versioned.ClientCompat;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.network.chat.Component;
import java.util.concurrent.CompletableFuture;

/** Optional account linking to the configured backend. Codes never enter chat,
 * command history, configuration files or logs. Browser confirmation is still required. */
final class WebLinkScreen extends link.sharedworld.versioned.VersionedScreen {
    private final SettingsScreen parent;
    private EditBox code;
    private Button submit;
    private boolean busy;
    private Component status = Component.empty();
    WebLinkScreen(SettingsScreen parent) {
        super(Component.translatable("screen.twoweeksphase.web_link"));
        this.parent = parent;
    }
    @Override protected void init() {
        int w = Math.min(280, this.width - 24);
        int x = (this.width - w) / 2;
        int y = Math.max(42, this.height / 2 - 20);
        this.code = this.addRenderableWidget(new EditBox(this.font,x,y,w,20,Component.translatable("screen.twoweeksphase.web_code")));
        this.code.setMaxLength(64);
        this.code.setHint(Component.translatable("screen.twoweeksphase.web_code"));
        this.code.setResponder(value -> update());
        this.submit = this.addRenderableWidget(Button.builder(Component.translatable("screen.twoweeksphase.web_link"),button -> send()).bounds(x,y+28,w,20).build());
        this.addRenderableWidget(Button.builder(Component.translatable("gui.back"),button -> this.onClose()).bounds(x,y+52,w,20).build());
        update();
    }
    private void update() {
        if (this.submit != null) this.submit.active = !busy && this.code.getValue().matches("[0-9a-f]{64}");
    }
    private void send() {
        if (busy || !this.code.getValue().matches("[0-9a-f]{64}")) return;
        var client = SharedWorldClient.apiClient();
        String value = this.code.getValue();
        this.busy = true;
        this.code.setValue("");
        update();
        this.status = Component.translatable("screen.twoweeksphase.web_sending");
        CompletableFuture.runAsync(() -> {
            try { client.linkWebAccount(value); }
            catch (InterruptedException error) { Thread.currentThread().interrupt(); throw new java.util.concurrent.CompletionException(error); }
            catch (Exception error) { throw new java.util.concurrent.CompletionException(error); }
        },SharedWorldClient.ioExecutor()).whenComplete((ignored,error) -> this.minecraft.execute(() -> {
            this.busy = false;
            this.status = Component.translatable(error == null ? "screen.twoweeksphase.web_success" : "screen.twoweeksphase.web_failed");
            update();
        }));
    }
    @Override public void render(GuiGraphics graphics,int mouseX,int mouseY,float partialTick) {
        super.render(graphics,mouseX,mouseY,partialTick);
        int y = Math.max(42, this.height / 2 - 20);
        graphics.drawCenteredString(this.font,this.title,this.width/2,12,0xFFFFFFFF);
        WrappedText.draw(graphics,this.font,Component.translatable("screen.twoweeksphase.web_explain"),Math.max(12,(this.width-280)/2),y-23,Math.min(280,this.width-24),0xFFA0A0A0);
        WrappedText.draw(graphics,this.font,this.status,Math.max(12,(this.width-280)/2),y+79,Math.min(280,this.width-24),0xFFFFFFFF);
    }
    @Override public void onClose() { if(this.code!=null)this.code.setValue(""); ClientCompat.setScreen(this.minecraft,this.parent); }
}
