package link.sharedworld.mixin;

import org.junit.jupiter.api.Test;
import org.objectweb.asm.Opcodes;
import static org.junit.jupiter.api.Assertions.*;

final class MappingHookTargetsTest {
    private static final String P = "link.sharedworld.mixin.";
    private static final String CALLBACK = "Lorg/spongepowered/asm/mixin/injection/callback/CallbackInfoReturnable;";

    @Test
    void detectsActualSignaturesAcrossMappingNamespaces() {
        for (String packet : new String[] {
                "Lnet/minecraft/client/multiplayer/ClientPacketListener;",
                "Lnet/minecraft/class_634;",
                "Lnet/minecraft/client/network/ClientPlayNetworkHandler;"}) {
            assertTrue(MappingHookTargets.matchesShape(P + "XaeroPlusDataFolderMixin", Opcodes.ACC_STATIC,
                    "(" + packet + CALLBACK + ")V"));
            assertTrue(MappingHookTargets.matchesShape(P + "BobbyWorldNameMixin", Opcodes.ACC_STATIC,
                    "(" + packet + ")Ljava/lang/String;"));
        }
        assertFalse(MappingHookTargets.matchesShape(P + "XaeroPlusDataFolderMixin", 0,
                "(Lnet/minecraft/class_634;" + CALLBACK + ")V"));
        assertFalse(MappingHookTargets.matchesShape(P + "XaeroPlusDataFolderMixin", Opcodes.ACC_STATIC,
                "(Ljava/lang/Object;" + CALLBACK + ")V"));
        assertFalse(MappingHookTargets.matchesShape(P + "BobbyWorldNameMixin", Opcodes.ACC_STATIC,
                "()Ljava/lang/String;"));
        assertTrue(MappingHookTargets.matchesShape(P + "VoxelMapHostNameMixin", 0, "()Ljava/lang/String;"));
        assertFalse(MappingHookTargets.matchesShape(P + "VoxelMapHostNameMixin", Opcodes.ACC_STATIC, "()Ljava/lang/String;"));
        assertTrue(MappingHookTargets.matchesShape(P + "VoxyStoragePathMixin", Opcodes.ACC_STATIC, "()Ljava/nio/file/Path;"));
        assertFalse(MappingHookTargets.matchesShape(P + "VoxyStoragePathMixin", Opcodes.ACC_STATIC, "()Ljava/lang/String;"));
    }
}
