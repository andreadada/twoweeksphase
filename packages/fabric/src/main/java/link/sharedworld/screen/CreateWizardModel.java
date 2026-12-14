package link.sharedworld.screen;

/** Pure two-step import state machine; the backend owns snapshot storage. */
final class CreateWizardModel {
    enum Step { PICK_WORLD, DETAILS }
    private Step step = Step.PICK_WORLD;

    Step step() { return this.step; }

    boolean canAdvance(boolean saveSelected, boolean nameValid) {
        return saveSelected && (this.step == Step.PICK_WORLD || nameValid);
    }

    boolean advanceIsCreate() { return this.step == Step.DETAILS; }

    boolean advance(boolean saveSelected, boolean nameValid) {
        if (this.step != Step.PICK_WORLD || !this.canAdvance(saveSelected, nameValid)) {
            return false;
        }
        this.step = Step.DETAILS;
        return true;
    }

    boolean back() {
        if (this.step != Step.DETAILS) return false;
        this.step = Step.PICK_WORLD;
        return true;
    }

    void restoreToDetails() { this.step = Step.DETAILS; }
}
