package link.sharedworld.screen;

import link.sharedworld.SharedWorldClient;
import link.sharedworld.SharedWorldCustomIconStore.SelectedIcon;
import link.sharedworld.SharedWorldText;
import static link.sharedworld.screen.EditScreenFormats.blankOr;
import link.sharedworld.api.SharedWorldApiClient;
import link.sharedworld.api.SharedWorldModels.ImportedWorldSourceDto;
import link.sharedworld.api.SharedWorldModels.StorageLinkSessionDto;
import net.minecraft.client.gui.GuiGraphics;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.layouts.HeaderAndFooterLayout;
import net.minecraft.client.gui.layouts.LinearLayout;
import net.minecraft.client.gui.navigation.ScreenRectangle;
import net.minecraft.client.gui.screens.FaviconTexture;
import link.sharedworld.versioned.GuiBlit;
import link.sharedworld.versioned.VersionedScreen;
import net.minecraft.network.chat.Component;

import java.util.List;

/** Two-step local-save import; snapshots always use the selected backend's storage. */
public final class CreateSharedWorldScreen extends VersionedScreen implements LocalSaveSelectionList.Host {
    private static final int HEADER_HEIGHT = 33;
    private static final int FOOTER_HEIGHT = 36;
    private static final int CONTENT_MARGIN = 12;
    private static final int FOOTER_BUTTON_WIDTH = 150;
    private static final long ICON_ERROR_TTL_MS = 4_000L;

    private final SharedWorldScreen parent;
    private final CreateDraft restoredDraft;
    private final RestoreState restoreState;
    private final HeaderAndFooterLayout layout = new HeaderAndFooterLayout(this, HEADER_HEIGHT, FOOTER_HEIGHT);
    private final List<LocalSaveCatalog.LocalSaveOption> localSaves = new java.util.ArrayList<>(LocalSaveCatalog.discover());
    private final CreateWizardModel wizard = new CreateWizardModel();
    private final SharedWorldStatusBanner banner = new SharedWorldStatusBanner();

    private LocalSaveCatalog.LocalSaveOption selectedSave;
    private FaviconTexture previewTexture;
    /** Step title sits at y 8 (9px tall); the pick list follows right under it. */
    private static final int PICK_LIST_TOP = 26;

    private ScreenRectangle contentArea;

    private LocalSaveSelectionList saveList;
    private Button selectFolderButton;
    private EditBox nameBox;
    private EditBox motdBox;
    private Button backButton;
    private Button primaryButton;

    private SelectedIcon selectedIcon;
    private boolean clearCustomIcon;
    private boolean submitting;
    private boolean iconHovered;

    public CreateSharedWorldScreen(SharedWorldScreen parent) {
        this(parent, null, null);
    }

    CreateSharedWorldScreen(SharedWorldScreen parent, CreateDraft restoredDraft, RestoreState restoreState) {
        super(Component.translatable("screen.sharedworld.create_title"));
        this.parent = parent;
        this.restoredDraft = restoredDraft;
        this.restoreState = restoreState;
        if (restoredDraft != null && restoredDraft.selectedSave() != null) {
            // The draft carries the full option, not just an id: a folder-picked
            // save lives outside saves/ and is absent from discovery, and a
            // retry must never silently substitute a different world.
            LocalSaveCatalog.LocalSaveOption restoredSave = restoredDraft.selectedSave();
            this.localSaves.removeIf(save -> save.directory().equals(restoredSave.directory()));
            this.localSaves.add(0, restoredSave);
            this.selectedSave = restoredSave;
        }
        if (this.selectedSave == null && !this.localSaves.isEmpty()) {
            this.selectedSave = this.localSaves.get(0);
        }
        if (restoredDraft != null && this.selectedSave != null) {
            this.wizard.restoreToDetails();
        }
    }

    @Override
    protected void init() {
        this.clearWidgets();
        this.previewTexture = FaviconTexture.forWorld(this.minecraft.getTextureManager(), "sharedworld/create-preview");

        LinearLayout footer = this.layout.addToFooter(link.sharedworld.versioned.LayoutCompat.horizontalLayout(8));
        this.backButton = footer.addChild(Button.builder(Component.translatable("screen.sharedworld.cancel"), ignored -> this.onBack())
                .width(FOOTER_BUTTON_WIDTH)
                .build());
        this.primaryButton = footer.addChild(Button.builder(Component.translatable("screen.sharedworld.next"), ignored -> this.onPrimaryAction())
                .width(FOOTER_BUTTON_WIDTH)
                .build());
        this.layout.visitWidgets(this::addRenderableWidget);

        // No tabs on this screen: the list is a plain widget (registerTabList
        // is only for TabManager-owned lists and would never render here).
        this.saveList = this.addRenderableWidget(new LocalSaveSelectionList(this.minecraft, 0, 0, 0, 36, this));
        this.saveList.setSaves(this.localSaves, this.selectedSave == null ? null : this.selectedSave.id());
        this.selectFolderButton = Button.builder(
                Component.translatable("screen.sharedworld.select_folder"),
                ignored -> this.selectWorldFolder()
        ).width(FOOTER_BUTTON_WIDTH).build();
        this.addRenderableWidget(this.selectFolderButton);

        this.nameBox = new EditBox(this.font, 0, 0, 220, 20, Component.translatable("screen.sharedworld.world_name"));
        this.nameBox.setMaxLength(128);
        this.nameBox.setValue(this.restoredDraft != null
                ? blankOr(this.restoredDraft.name(), this.selectedSave == null ? "" : this.selectedSave.displayName())
                : (this.selectedSave == null ? "" : this.selectedSave.displayName()));
        this.addRenderableWidget(this.nameBox);

        this.motdBox = new EditBox(this.font, 0, 0, 240, 20, SharedWorldText.component("screen.sharedworld.motd_hint", SharedWorldApiClient.currentPlayerName()));
        this.motdBox.setMaxLength(256);
        this.motdBox.setHint(SharedWorldText.hint("screen.sharedworld.motd_hint", SharedWorldApiClient.currentPlayerName()));
        if (this.restoredDraft != null && this.restoredDraft.motd() != null) {
            this.motdBox.setValue(this.restoredDraft.motd());
        }
        this.addRenderableWidget(this.motdBox);

        if (this.restoredDraft != null) {
            this.selectedIcon = this.restoredDraft.selectedIcon();
            this.clearCustomIcon = this.restoredDraft.clearCustomIcon();
        }
        if (this.restoreState != null && this.restoreState.message() != null && !this.restoreState.message().isBlank()) {
            this.banner.set(SharedWorldStatusBanner.Kind.ERROR, Component.literal(this.restoreState.message()));
        }

        this.refreshPreview();
        this.applyStepVisibility();
        this.updateButtons();
        this.repositionElements();
    }

    @Override
    protected void repositionElements() {
        this.contentArea = new ScreenRectangle(
                0,
                HEADER_HEIGHT,
                this.width,
                this.height - FOOTER_HEIGHT - HEADER_HEIGHT
        );
        this.layout.arrangeElements();
        this.layoutStepWidgets();
    }

    private void layoutStepWidgets() {
        if (this.contentArea == null || this.saveList == null) {
            return;
        }
        ScreenRectangle area = this.contentArea;

        // Pick-world step widgets: the list starts right under the step title
        // (no header band to honor on this screen) and runs to the folder
        // button, which sits right above the footer.
        int folderButtonHeight = 20;
        int folderButtonY = this.height - FOOTER_HEIGHT - folderButtonHeight - 6;
        this.saveList.sharedworldSetBounds(
                area.left() + CONTENT_MARGIN,
                PICK_LIST_TOP,
                area.width() - CONTENT_MARGIN * 2,
                Math.max(36, folderButtonY - 8 - PICK_LIST_TOP)
        );
        this.selectFolderButton.setPosition(
                area.left() + (area.width() - this.selectFolderButton.getWidth()) / 2,
                folderButtonY
        );

        // Details step widgets.
        int left = area.left() + 38;
        this.nameBox.setPosition(left, area.top() + 34);
        this.nameBox.setWidth(Math.min(190, area.width() - 140));
        this.motdBox.setPosition(left, area.top() + 82);
        this.motdBox.setWidth(Math.min(190, area.width() - 140));

    }

    private void applyStepVisibility() {
        CreateWizardModel.Step step = this.wizard.step();
        if (this.saveList != null) {
            this.saveList.sharedworldSetVisibleForTab(step == CreateWizardModel.Step.PICK_WORLD);
        }
        if (this.selectFolderButton != null) {
            this.selectFolderButton.visible = step == CreateWizardModel.Step.PICK_WORLD;
            this.selectFolderButton.active = !this.submitting;
        }
        if (this.nameBox != null) {
            this.nameBox.visible = step == CreateWizardModel.Step.DETAILS;
        }
        if (this.motdBox != null) {
            this.motdBox.visible = step == CreateWizardModel.Step.DETAILS;
        }
    }

    private void onStepChanged() {
        this.applyStepVisibility();
        this.updateButtons();
        // The footer buttons are the same widgets on every step, only relabeled: a
        // "Next" pressed from the keyboard would stay focused (outlined) as "Create
        // Shared World" unless focus is dropped before the step picks its own field.
        // Mouse clicks are handled in VersionedScreen.
        link.sharedworld.versioned.GuiCompat.clearFocus(this);
        this.sharedworldSetInitialFocus();
    }

    @Override
    protected void sharedworldSetInitialFocus() {
        switch (this.wizard.step()) {
            case DETAILS -> this.setInitialFocus(this.nameBox);
            case PICK_WORLD -> this.setInitialFocus(this.saveList);
        }
    }

    @Override
    protected boolean sharedworldMouseClicked(double mouseX, double mouseY) {
        if (this.wizard.step() == CreateWizardModel.Step.DETAILS && this.isIconHovered((int) mouseX, (int) mouseY)) {
            if (this.selectedIcon != null) {
                this.selectedIcon = null;
                this.clearCustomIcon = true;
                this.refreshPreview();
            } else {
                this.chooseIcon();
            }
            return true;
        }
        return false;
    }

    @Override
    public void onClose() {
        link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, this.parent);
    }

    @Override
    public void removed() {
        super.removed();
        if (this.previewTexture != null) {
            this.previewTexture.clear();
        }
    }

    @Override
    public void render(GuiGraphics guiGraphics, int mouseX, int mouseY, float partialTick) {
        this.applyStepVisibility();
        this.iconHovered = this.isIconHovered(mouseX, mouseY);
        this.updateButtons();
        this.sharedworldRenderMenuBackground(guiGraphics);
        super.render(guiGraphics, mouseX, mouseY, partialTick);

        guiGraphics.drawCenteredString(this.font, this.stepTitle(), this.width / 2, 8, 0xFFFFFFFF);
        if (this.wizard.step() == CreateWizardModel.Step.DETAILS) {
            // Destination context lives in the header where nothing collides.
            guiGraphics.drawCenteredString(this.font, this.storageDestinationLabel(), this.width / 2, 20, 0xFF8EA3BC);
        }

        switch (this.wizard.step()) {
            case PICK_WORLD -> this.renderPickWorldDecorations(guiGraphics);
            case DETAILS -> this.renderDetailsDecorations(guiGraphics);
        }

        // On the pick step the folder button occupies the strip above the footer,
        // so the banner (folder-pick errors) draws just above the button instead.
        int bannerBottomY = this.wizard.step() == CreateWizardModel.Step.PICK_WORLD && this.selectFolderButton != null
                ? this.selectFolderButton.getY() - 4
                : this.height - FOOTER_HEIGHT - 6;
        this.banner.renderBottomCentered(guiGraphics, this.font, this.width / 2, bannerBottomY, Math.min(this.width - 40, 420));
        GuiBlit.footerSeparator(guiGraphics, this.height - this.layout.getFooterHeight() - 2, this.width);
    }

    private Component stepTitle() {
        return switch (this.wizard.step()) {
            case PICK_WORLD -> Component.translatable("screen.sharedworld.create_step_world_title");
            case DETAILS -> Component.translatable("screen.sharedworld.create_step_details_title");
        };
    }

    private void renderPickWorldDecorations(GuiGraphics guiGraphics) {
        if (this.contentArea == null || !this.localSaves.isEmpty()) {
            return;
        }
        int listBottom = this.selectFolderButton != null ? this.selectFolderButton.getY() - 8 : this.height - FOOTER_HEIGHT - 34;
        guiGraphics.drawCenteredString(
                this.font,
                Component.translatable("screen.sharedworld.no_local_worlds"),
                this.width / 2,
                (PICK_LIST_TOP + listBottom) / 2 - 4,
                0xFFFFFFFF
        );
    }

    @Override
    public void onSaveActivated(LocalSaveCatalog.LocalSaveOption save) {
        if (this.wizard.step() == CreateWizardModel.Step.PICK_WORLD && this.wizard.advance(this.selectedSave != null, this.nameValid())) {
            this.onStepChanged();
        }
    }

    private void selectWorldFolder() {
        SharedWorldFolderPicker.chooseSaveFolder(this.minecraft, this.banner, option -> {
            // The dialog may answer after the player left this screen (26.3+).
            if (link.sharedworld.versioned.ClientCompat.currentScreen(this.minecraft) != this) {
                return;
            }
            this.banner.clearSticky();
            this.localSaves.removeIf(save -> save.directory().equals(option.directory()));
            this.localSaves.add(0, option);
            this.onSaveSelected(option);
        });
    }

    @Override
    public void onSaveSelected(LocalSaveCatalog.LocalSaveOption save) {
        String previousDefault = this.selectedSave == null ? "" : blankOr(this.selectedSave.displayName(), "");
        String currentName = this.nameBox.getValue();
        this.selectedSave = save;
        if (currentName == null || currentName.isBlank() || currentName.equals(previousDefault)) {
            this.nameBox.setValue(save.displayName());
        }
        this.saveList.setSaves(this.localSaves, save.id());
        this.refreshPreview();
        this.updateButtons();
    }

    private void renderDetailsDecorations(GuiGraphics guiGraphics) {
        if (this.contentArea == null) {
            return;
        }

        int left = this.contentArea.left() + 38;
        int top = this.contentArea.top();
        int iconX = this.iconAreaX();
        int iconY = this.iconAreaY();

        guiGraphics.drawString(this.font, Component.translatable("screen.sharedworld.world_name"), left, top + 24, 0xFFA0A0A0);
        guiGraphics.drawString(this.font, Component.translatable("screen.sharedworld.motd"), left, top + 72, 0xFFA0A0A0);
        WorldPreviewCard.renderIconWell(guiGraphics, this.previewTexture, iconX, iconY, true, this.iconHovered, this.selectedIcon != null);
        WorldPreviewCard.renderCard(guiGraphics, this.font, this.previewTexture, WorldPreviewCard.cardX(this.contentArea), this.previewCardY(), this.previewWorldName(), this.previewMotd());

        if (!this.nameValid()) {
            guiGraphics.drawString(
                    this.font,
                    Component.translatable("screen.sharedworld.validation_world_name_short"),
                    left,
                    link.sharedworld.versioned.WidgetCompat.bottom(this.nameBox) + 6,
                    0xFFFF5555
            );
        }
    }

    private Component storageDestinationLabel() {
        return Component.translatable("screen.sharedworld.local_storage_only");
    }

    private void updateButtons() {
        CreateWizardModel.Step step = this.wizard.step();
        boolean firstStep = step == CreateWizardModel.Step.PICK_WORLD;
        this.backButton.setMessage(firstStep ? Component.translatable("screen.sharedworld.cancel") : Component.translatable("gui.back"));
        this.backButton.active = !this.submitting;

        if (this.wizard.advanceIsCreate()) {
            this.primaryButton.setMessage(Component.translatable(this.submitting
                    ? "screen.sharedworld.creating"
                    : "screen.sharedworld.create_world"));
        } else {
            this.primaryButton.setMessage(Component.translatable("screen.sharedworld.next"));
        }
        this.primaryButton.active = !this.submitting && this.wizard.canAdvance(this.selectedSave != null, this.nameValid());

    }

    private void onBack() {
        if (this.submitting) {
            return;
        }
        if (this.wizard.back()) {
            this.onStepChanged();
        } else {
            this.onClose();
        }
    }

    private void onPrimaryAction() {
        if (this.submitting) {
            return;
        }
        boolean saveSelected = this.selectedSave != null;
        if (this.wizard.advanceIsCreate()) {
            if (this.wizard.canAdvance(saveSelected, this.nameValid())) {
                this.submitCreate();
            }
            return;
        }
        if (this.wizard.advance(saveSelected, this.nameValid())) {
            this.onStepChanged();
        }
    }

    private void chooseIcon() {
        SharedWorldClient.customIconStore().chooseIcon(icon -> {
            // The dialog may answer after the player left this screen (26.3+).
            if (link.sharedworld.versioned.ClientCompat.currentScreen(this.minecraft) != this) {
                return;
            }
            this.selectedIcon = icon;
            this.clearCustomIcon = false;
            this.refreshPreview();
        }, exception -> {
            if (link.sharedworld.versioned.ClientCompat.currentScreen(this.minecraft) != this) {
                return;
            }
            this.banner.setTransient(
                    SharedWorldStatusBanner.Kind.ERROR,
                    Component.translatable("screen.sharedworld.icon_error_invalid_png"),
                    ICON_ERROR_TTL_MS
            );
        });
    }

    private void refreshPreview() {
        SharedWorldMetadataIcons.uploadPreview(
                SharedWorldClient.customIconStore(),
                this.previewTexture,
                this.selectedIcon,
                () -> this.selectedSave == null ? null : this.selectedSave.iconPath()
        );
    }

    private void submitCreate() {
        LocalSaveCatalog.LocalSaveOption save = this.selectedSave;
        if (save == null) {
            return;
        }
        this.submitting = true;
        this.updateButtons();
        link.sharedworld.versioned.ClientCompat.setScreen(this.minecraft, new CreateSharedWorldProgressScreen(
                this.parent,
                this.buildDraft(),
                this.buildRequest(save)
        ));
    }

    private CreateRequest buildRequest(LocalSaveCatalog.LocalSaveOption save) {
        return new CreateRequest(
                save,
                null,
                this.worldName(),
                SharedWorldMetadataFormat.effectiveMotd(this.motdBox.getValue()),
                this.selectedIcon,
                this.clearCustomIcon,
                "r2"
        );
    }

    private CreateDraft buildDraft() {
        return new CreateDraft(
                this.selectedSave,
                this.worldName(),
                this.motdBox.getValue(),
                this.selectedIcon,
                this.clearCustomIcon,
                null,
                "r2"
        );
    }

    private boolean nameValid() {
        return this.worldName().length() >= 3;
    }

    private String worldName() {
        return this.nameBox == null ? "" : this.nameBox.getValue().trim();
    }


    private boolean isIconHovered(int mouseX, int mouseY) {
        if (this.contentArea == null || this.wizard.step() != CreateWizardModel.Step.DETAILS) {
            return false;
        }
        return WorldPreviewCard.iconHovered(this.iconAreaX(), this.iconAreaY(), mouseX, mouseY);
    }

    private int iconAreaX() {
        return this.contentArea == null ? 0 : WorldPreviewCard.iconX(this.contentArea);
    }

    private int iconAreaY() {
        return this.contentArea == null ? 0 : WorldPreviewCard.iconY(this.contentArea, this.previewCardY());
    }

    private int previewCardY() {
        // Bottom-anchored above the banner band so it can never collide with
        // the footer or the banner, whatever the window height.
        return this.height - FOOTER_HEIGHT - SharedWorldStatusBanner.BAND_HEIGHT - SharedWorldServerList.ROW_HEIGHT - 2;
    }

    private String previewWorldName() {
        String name = this.worldName();
        return name.isBlank() ? SharedWorldText.string("screen.sharedworld.name_hint") : name;
    }

    private String previewMotd() {
        return SharedWorldMetadataFormat.effectiveMotd(this.motdBox.getValue());
    }

    static CreateSharedWorldScreen restored(SharedWorldScreen parent, CreateDraft draft, String errorMessage) {
        return new CreateSharedWorldScreen(parent, draft, new RestoreState(errorMessage));
    }

    record CreateDraft(
            LocalSaveCatalog.LocalSaveOption selectedSave,
            String name,
            String motd,
            SelectedIcon selectedIcon,
            boolean clearCustomIcon,
            StorageLinkSessionDto storageLink,
            String linkedStorageProvider
    ) {
        CreateDraft(LocalSaveCatalog.LocalSaveOption selectedSave, String name, String motd,
                    SelectedIcon selectedIcon, boolean clearCustomIcon, StorageLinkSessionDto storageLink) {
            this(selectedSave, name, motd, selectedIcon, clearCustomIcon, storageLink, null);
        }
    }

    /**
     * A create request either carries the link session completed during this
     * wizard run, or a null {@code storageLink} meaning "use the player's
     * already-linked storage account".
     */
    record CreateRequest(
            LocalSaveCatalog.LocalSaveOption save,
            StorageLinkSessionDto storageLink,
            String name,
            String motd,
            SelectedIcon selectedIcon,
            boolean clearCustomIcon,
            /* Which already-linked account to reuse when storageLink is null (null = server default). */
            String linkedStorageProvider
    ) {
        ImportedWorldSourceDto importSource() {
            return new ImportedWorldSourceDto("local-save", this.save.id(), this.save.displayName());
        }
    }

    private record RestoreState(String message) {
    }

}
