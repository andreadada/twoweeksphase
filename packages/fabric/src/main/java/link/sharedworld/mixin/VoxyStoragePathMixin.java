package link.sharedworld.mixin;

import link.sharedworld.integration.MappingWorldContext;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Optional hook; unrelated worlds use the original method. */
@Pseudo
@Mixin(targets = MappingHookTargets.VOXY, remap = false)
abstract class VoxyStoragePathMixin {
    @Inject(method = "getBasePath()Ljava/nio/file/Path;", at = @At("HEAD"), cancellable = true, remap = false, require = 0)
    private static void sharedworld$stableStorage(CallbackInfoReturnable<java.nio.file.Path> cir) {
        java.nio.file.Path value = MappingWorldContext.voxyHostStoragePath();
        if (value != null) cir.setReturnValue(value);
    }
}
