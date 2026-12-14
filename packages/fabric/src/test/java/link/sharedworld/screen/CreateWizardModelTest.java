package link.sharedworld.screen;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

final class CreateWizardModelTest {
    @Test void newWizardStartsAtLocalSaveSelection() {
        var model = new CreateWizardModel();
        assertEquals(CreateWizardModel.Step.PICK_WORLD, model.step());
        assertFalse(model.advanceIsCreate());
        assertFalse(model.back());
        assertFalse(model.advance(false, true));
    }

    @Test void validSaveAdvancesBeforeNameValidation() {
        var model = new CreateWizardModel();
        assertTrue(model.advance(true, false));
        assertEquals(CreateWizardModel.Step.DETAILS, model.step());
        assertTrue(model.advanceIsCreate());
        assertFalse(model.canAdvance(true, false));
        assertFalse(model.canAdvance(false, true));
        assertTrue(model.canAdvance(true, true));
        assertFalse(model.advance(true, true));
        assertTrue(model.back());
        assertEquals(CreateWizardModel.Step.PICK_WORLD, model.step());
    }

    @Test void restoreRequiresValidSaveAndNameBeforeRetry() {
        var model = new CreateWizardModel();
        model.restoreToDetails();
        assertFalse(model.canAdvance(false, false));
        assertFalse(model.canAdvance(false, true));
        assertFalse(model.canAdvance(true, false));
        assertTrue(model.canAdvance(true, true));
        assertTrue(model.back());
        assertFalse(model.back());
    }
}
