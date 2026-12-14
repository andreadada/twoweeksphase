package link.sharedworld.screen;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.SharedWorldClientConfigStore;
import link.sharedworld.SharedWorldText;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.AbstractWidget;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.components.tabs.Tab;
import net.minecraft.client.gui.components.tabs.TabManager;
import net.minecraft.client.gui.components.tabs.TabNavigationBar;
import net.minecraft.client.gui.layouts.HeaderAndFooterLayout;
import net.minecraft.client.gui.layouts.LinearLayout;
import net.minecraft.client.gui.navigation.ScreenRectangle;
import net.minecraft.network.chat.Component;

import java.util.function.Consumer;

import static link.sharedworld.screen.EditScreenFormats.blankOr;

/** Local account, connection and client settings. */
public final class SettingsScreen extends link.sharedworld.versioned.VersionedScreen {
    private static final int FOOTER_HEIGHT = 36;
    private static final long SUCCESS_STATUS_TTL_MS = 7_000L;
    private final SharedWorldScreen parent;
    private final SharedWorldStatusBanner statusBanner = new SharedWorldStatusBanner();
    private final HeaderAndFooterLayout layout = new HeaderAndFooterLayout(this, 0, FOOTER_HEIGHT);
    private final TabManager tabManager = new TabManager(this::addRenderableWidget, this::removeWidget);
    private final StorageTab storageTab = new StorageTab();
    private final AdvancedTab advancedTab = new AdvancedTab();
    private final ClientTab clientTab = new ClientTab();

    private TabNavigationBar tabNavigationBar;
    private ScreenRectangle contentArea;
    private Tab lastTab;
    private Button deleteAllButton;
    private Button backButton;
    private Button saveButton;
    private EditBox customJoinBox;
    private EditBox apiEndpointBox;
    private Button restoreViewButton;
    private Button chatAddressButton;
    private Button successBannerButton;
    private Button recoverMapsButton;
    private Button webLinkButton;
    private String savedApiEndpoint;
    /** Last value persisted to the local config store ("" = none). */
    private String savedCustomJoinAddress = "";

    public SettingsScreen(SharedWorldScreen parent) {
        super(Component.translatable("screen.sharedworld.settings_title"));
        this.parent = parent;
    }

    @Override
    protected void init() {
        this.clearWidgets();

        LinearLayout footer = this.layout.addToFooter(link.sharedworld.versioned.LayoutCompat.horizontalLayout(8));
        this.backButton = footer.addChild(Button.builder(Component.translatable("gui.back"), ignored -> this.onClose())
                .width(150)
                .build());
        this.saveButton = footer.addChild(Button.builder(Component.translatable("screen.sharedworld.save_settings"), ignored -> { if (this.tabManager.getCurrentTab() == this.clientTab) this.saveApiEndpoint(); else this.saveAdvancedSettings(); })
                .width(150)
                .build());
        this.layout.visitWidgets(this::addRenderableWidget);

        this.deleteAllButton = Button.builder(Component.translatable("screen.sharedworld.account_delete_all"), button -> {
            link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, new DeleteAccountConfirmScreen(this));
        }).width(200).build();

        this.savedCustomJoinAddress = blankOr(link.sharedworld.SharedWorldClientConfigStore.shared().customJoinAddress(), "");
        this.customJoinBox = new EditBox(this.font, 0, 0, 220, 20, Component.translatable("screen.sharedworld.custom_join_address"));
        this.customJoinBox.setMaxLength(260);
        this.customJoinBox.setHint(SharedWorldText.hint("screen.sharedworld.custom_join_address_hint"));
        this.customJoinBox.setValue(this.savedCustomJoinAddress);

        SharedWorldClientConfigStore config = SharedWorldClientConfigStore.shared();
        this.savedApiEndpoint = config.configuredBackendBaseUrl();
        this.apiEndpointBox = new EditBox(this.font, 0, 0, 240, 20, Component.translatable("screen.sharedworld.api_endpoint"));
        this.apiEndpointBox.setMaxLength(512);
        this.apiEndpointBox.setHint(Component.literal(SharedWorldClientConfigStore.defaultBackendBaseUrl()));
        this.apiEndpointBox.setValue(config.backendOverrideActive() ? config.resolvedBackendBaseUrl() : this.savedApiEndpoint);
        this.apiEndpointBox.setEditable(!config.backendOverrideActive());
        this.restoreViewButton = Button.builder(this.toggleLabel("screen.sharedworld.restore_view", config.restoreLastMultiplayerView()), button -> {
            config.setRestoreLastMultiplayerView(!config.restoreLastMultiplayerView());
            button.setMessage(this.toggleLabel("screen.sharedworld.restore_view", config.restoreLastMultiplayerView()));
        }).width(240).build();
        this.chatAddressButton = Button.builder(this.toggleLabel("screen.sharedworld.chat_address", config.showE4mcAddressInChat()), button -> {
            config.setShowE4mcAddressInChat(!config.showE4mcAddressInChat());
            button.setMessage(this.toggleLabel("screen.sharedworld.chat_address", config.showE4mcAddressInChat()));
        }).width(240).build();

        this.successBannerButton = Button.builder(this.toggleLabel("screen.sharedworld.success_banners", config.showSuccessBanners()), button -> {
            config.setShowSuccessBanners(!config.showSuccessBanners());
            button.setMessage(this.toggleLabel("screen.sharedworld.success_banners", config.showSuccessBanners()));
        }).width(240).build();
        this.recoverMapsButton = Button.builder(Component.translatable("screen.sharedworld.recover_maps"), button -> {
            var selected = this.parent.selectedWorld();
            if (selected != null) {
                link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, new XaeroRecoveryScreen(this, selected.id(), selected.name()));
            }
        }).width(240).build();

        this.webLinkButton = Button.builder(Component.translatable("screen.twoweeksphase.web_link"), button -> {
            link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, new WebLinkScreen(this));
        }).width(200).build();

        this.tabNavigationBar = link.sharedworld.versioned.TabBarCompat.create(this.tabManager, this.width, this.storageTab, this.advancedTab, this.clientTab);
        this.addRenderableWidget(this.tabNavigationBar);

        this.updateButtons();
        this.repositionElements();
        this.tabNavigationBar.selectTab(0, false);
    }

    @Override
    protected void repositionElements() {
        if (this.tabNavigationBar == null) {
            return;
        }
        link.sharedworld.versioned.TabBarCompat.arrange(this.tabNavigationBar, this.width);
        int headerBottom = this.tabNavigationBar.getRectangle().bottom();
        this.contentArea = new ScreenRectangle(0, headerBottom, this.width, this.height - this.layout.getFooterHeight() - headerBottom);
        this.tabManager.setTabArea(this.contentArea);
        this.layout.setHeaderHeight(headerBottom);
        this.layout.arrangeElements();
    }

    @Override
    protected TabNavigationBar sharedworldTabNavigationBar() {
        return this.tabNavigationBar;
    }

    /** Automation hook for the dev-helper drivers: select a tab by index. */
    public void sharedworldSelectTab(int index) {
        if (this.tabNavigationBar != null) {
            this.tabNavigationBar.selectTab(index, true);
        }
    }

    @Override
    protected void sharedworldSetInitialFocus() {
        if (this.tabManager.getCurrentTab() == this.advancedTab) {
            this.setInitialFocus(this.customJoinBox);
        }
    }

    @Override
    public void onClose() {
        // Returning to a live parent revives whatever widget was focused when
        // we left (the Settings button would keep its outline).
        link.sharedworld.versioned.GuiCompat.clearFocus(this.parent);
        this.parent.clearTransientFocus();
        link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, this.parent);
    }

    @Override
    public void removed() {
        super.removed();
    }

    @Override
    public void render(GuiGraphics guiGraphics, int mouseX, int mouseY, float partialTick) {
        this.syncTabState();
        this.updateButtons();
        this.sharedworldRenderMenuBackground(guiGraphics);
        super.render(guiGraphics, mouseX, mouseY, partialTick);
        if (this.contentArea != null) {
            if (this.tabManager.getCurrentTab() == this.storageTab) {
                this.renderStorageDecorations(guiGraphics);
            } else if (this.tabManager.getCurrentTab() == this.advancedTab) {
                this.renderAdvancedDecorations(guiGraphics);
            } else if (this.tabManager.getCurrentTab() == this.clientTab) {
                this.renderClientDecorations(guiGraphics);
            }
        }
        this.statusBanner.renderBottomCentered(guiGraphics, this.font, this.width / 2, this.height - FOOTER_HEIGHT - 2, Math.min(this.width - 40, 420));
    }

    private void syncTabState() {
        Tab currentTab = this.tabManager.getCurrentTab();
        if (currentTab == this.lastTab) {
            return;
        }
        this.lastTab = currentTab;
        this.repositionElements();
        this.updateButtons();
    }

    private void renderStorageDecorations(GuiGraphics guiGraphics) {
        guiGraphics.drawCenteredString(this.font, Component.translatable("screen.sharedworld.local_storage_only"),
                this.width / 2, this.contentArea.top() + 12, 0xFFB0B0B0);
    }

    private void renderAdvancedDecorations(GuiGraphics guiGraphics) {
        int left = this.customJoinBox.getX();
        int textWidth = Math.min(320, this.contentArea.width() - 76);
        guiGraphics.drawString(this.font, Component.translatable("screen.sharedworld.custom_join_address"), left, this.contentArea.top() + 12, 0xFFA0A0A0);
        int textTop = link.sharedworld.versioned.WidgetCompat.bottom(this.customJoinBox) + 6;
        if (!this.isAdvancedValid()) {
            guiGraphics.drawString(this.font, Component.translatable("screen.sharedworld.custom_join_address_invalid"), left, textTop, 0xFFFF5555);
            textTop += 14;
        }
        textTop = WrappedText.draw(guiGraphics, this.font, Component.translatable("screen.sharedworld.custom_join_address_explain_1"), left, textTop, textWidth, 0xFFA0A0A0) + 6;
        textTop = WrappedText.draw(guiGraphics, this.font, Component.translatable("screen.sharedworld.custom_join_address_explain_2"), left, textTop, textWidth, 0xFFA0A0A0) + 6;
        WrappedText.draw(guiGraphics, this.font, Component.translatable("screen.sharedworld.custom_join_address_explain_3"), left, textTop, textWidth, 0xFFA0A0A0);
    }

    private Component toggleLabel(String key, boolean enabled) {
        return Component.translatable(key, Component.translatable(enabled ? "options.on" : "options.off"));
    }

    private boolean isApiEndpointDirty() {
        return this.apiEndpointBox != null
                && !this.apiEndpointBox.getValue().trim().equals(this.savedApiEndpoint);
    }

    private void saveApiEndpoint() {
        SharedWorldClientConfigStore config = SharedWorldClientConfigStore.shared();
        if (!this.isApiEndpointDirty() || config.backendOverrideActive()
                || !SharedWorldClientConfigStore.isValidBackendBaseUrl(this.apiEndpointBox.getValue())) {
            return;
        }
        config.setConfiguredBackendBaseUrl(this.apiEndpointBox.getValue());
        this.savedApiEndpoint = config.configuredBackendBaseUrl();
        this.apiEndpointBox.setValue(this.savedApiEndpoint);
        this.statusBanner.setTransient(SharedWorldStatusBanner.Kind.SUCCESS,
                Component.translatable("screen.sharedworld.api_restart"), SUCCESS_STATUS_TTL_MS);
        this.updateButtons();
    }

    private void renderClientDecorations(GuiGraphics graphics) {
        int left = this.apiEndpointBox.getX();
        int top = this.contentArea.top();
        int width = Math.max(1, this.apiEndpointBox.getWidth());
        graphics.drawString(this.font, Component.translatable("screen.sharedworld.api_endpoint"), left, top + 8, 0xFFA0A0A0);
        String note = SharedWorldClientConfigStore.shared().backendOverrideActive()
                ? "screen.sharedworld.api_override"
                : !SharedWorldClientConfigStore.isValidBackendBaseUrl(this.apiEndpointBox.getValue())
                ? "screen.sharedworld.api_invalid"
                : !java.util.Objects.equals(SharedWorldClient.activeBackendBaseUrl(), SharedWorldClientConfigStore.shared().resolvedBackendBaseUrl())
                ? "screen.sharedworld.api_restart" : "screen.sharedworld.api_hint";
        WrappedText.draw(graphics, this.font, Component.translatable(note), left, top + 45, width, 0xFFA0A0A0);
    }

    private boolean isAdvancedDirty() {
        if (this.customJoinBox == null) {
            return false;
        }
        String current = blankOr(link.sharedworld.host.CustomJoinAddressPolicy.normalize(this.customJoinBox.getValue()), "");
        return !current.equals(this.savedCustomJoinAddress);
    }

    private boolean isAdvancedValid() {
        if (this.customJoinBox == null) {
            return false;
        }
        String value = link.sharedworld.host.CustomJoinAddressPolicy.normalize(this.customJoinBox.getValue());
        return value == null || link.sharedworld.host.CustomJoinAddressPolicy.isValid(value);
    }

    private void saveAdvancedSettings() {
        if (!this.isAdvancedDirty() || !this.isAdvancedValid()) {
            return;
        }
        String value = link.sharedworld.host.CustomJoinAddressPolicy.normalize(this.customJoinBox.getValue());
        link.sharedworld.SharedWorldClientConfigStore.shared().setCustomJoinAddress(value);
        this.savedCustomJoinAddress = value == null ? "" : value;
        this.statusBanner.setTransient(SharedWorldStatusBanner.Kind.SUCCESS,
                Component.translatable("screen.sharedworld.settings_saved"), SUCCESS_STATUS_TTL_MS);
        this.updateButtons();
    }

    private void updateButtons() {
        boolean busy = false;
        if (this.deleteAllButton != null) {
            this.deleteAllButton.active = !busy;
        }
        if (this.saveButton != null) {
            boolean onAdvanced = this.tabManager.getCurrentTab() == this.advancedTab;
            boolean onClient = this.tabManager.getCurrentTab() == this.clientTab;
            this.saveButton.visible = onAdvanced || onClient;
            if (this.recoverMapsButton != null) this.recoverMapsButton.active = !busy && this.parent.selectedWorld() != null;
            this.saveButton.active = !busy && (onAdvanced && this.isAdvancedDirty() && this.isAdvancedValid()
                    || onClient && this.isApiEndpointDirty()
                    && !SharedWorldClientConfigStore.shared().backendOverrideActive()
                    && SharedWorldClientConfigStore.isValidBackendBaseUrl(this.apiEndpointBox.getValue()));
        }
    }

    private final class StorageTab extends link.sharedworld.versioned.VersionedTab {
        @Override
        public Component getTabTitle() {
            return Component.translatable("screen.sharedworld.tab_storage");
        }

        @Override
        protected Component sharedworldTabExtraNarration() {
            return this.getTabTitle();
        }

        @Override
        public void visitChildren(Consumer<AbstractWidget> consumer) {
            consumer.accept(SettingsScreen.this.deleteAllButton);
        }

        @Override
        public void doLayout(ScreenRectangle area) {
            int centerX = SettingsScreen.this.width / 2;
            int top = area.top();
            SettingsScreen.this.deleteAllButton.setPosition(centerX - 100, top + 38);
        }
    }

    private final class ClientTab extends link.sharedworld.versioned.VersionedTab {
        @Override
        public Component getTabTitle() {
            return Component.translatable("screen.sharedworld.tab_client");
        }

        @Override
        protected Component sharedworldTabExtraNarration() {
            return this.getTabTitle();
        }

        @Override
        public void visitChildren(Consumer<AbstractWidget> consumer) {
            consumer.accept(SettingsScreen.this.apiEndpointBox);
            consumer.accept(SettingsScreen.this.restoreViewButton);
            consumer.accept(SettingsScreen.this.chatAddressButton);
            consumer.accept(SettingsScreen.this.successBannerButton);
            consumer.accept(SettingsScreen.this.recoverMapsButton);
            consumer.accept(SettingsScreen.this.webLinkButton);
        }

        @Override
        public void doLayout(ScreenRectangle area) {
            int width = Math.max(1, Math.min(240, area.width() - 24));
            int left = (SettingsScreen.this.width - width) / 2;
            SettingsScreen.this.apiEndpointBox.setWidth(width);
            SettingsScreen.this.apiEndpointBox.setPosition(left, area.top() + 21);
            SettingsScreen.this.restoreViewButton.setWidth(width);
            SettingsScreen.this.restoreViewButton.setPosition(left, area.top() + 72);
            SettingsScreen.this.chatAddressButton.setWidth(width);
            SettingsScreen.this.chatAddressButton.setPosition(left + width / 2 + 2, area.top() + 72);
            SettingsScreen.this.chatAddressButton.setWidth(Math.max(1, width / 2 - 2));
            SettingsScreen.this.restoreViewButton.setWidth(Math.max(1, width / 2 - 2));
            SettingsScreen.this.successBannerButton.setWidth(Math.max(1, width / 2 - 2));
            SettingsScreen.this.successBannerButton.setPosition(left, area.top() + 96);
            SettingsScreen.this.recoverMapsButton.setWidth(Math.max(1, width / 2 - 2));
            SettingsScreen.this.recoverMapsButton.setPosition(left + width / 2 + 2, area.top() + 96);
            SettingsScreen.this.webLinkButton.setWidth(width);
            SettingsScreen.this.webLinkButton.setPosition(left, area.top() + 120);
        }
    }

    private final class AdvancedTab extends link.sharedworld.versioned.VersionedTab {
        @Override
        public Component getTabTitle() {
            return Component.translatable("screen.sharedworld.tab_advanced");
        }

        @Override
        protected Component sharedworldTabExtraNarration() {
            return this.getTabTitle();
        }

        @Override
        public void visitChildren(Consumer<AbstractWidget> consumer) {
            consumer.accept(SettingsScreen.this.customJoinBox);
        }

        @Override
        public void doLayout(ScreenRectangle area) {
            SettingsScreen.this.customJoinBox.setWidth(Math.min(220, area.width() - 76));
            SettingsScreen.this.customJoinBox.setPosition(SettingsScreen.this.width / 2 - SettingsScreen.this.customJoinBox.getWidth() / 2, area.top() + 24);
        }
    }
}
