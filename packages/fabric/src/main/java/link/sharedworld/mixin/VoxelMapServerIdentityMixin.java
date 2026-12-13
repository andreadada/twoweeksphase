package link.sharedworld.mixin;

import link.sharedworld.integration.MappingWorldContext;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Optional hook; unrelated worlds use the original method. */
@Pseudo
@Mixin(targets = MappingHookTargets.VOXEL, remap = false)
abstract class VoxelMapServerIdentityMixin {
    @Inject(method = "resolveServerWorldName()Ljava/lang/String;", at = @At("HEAD"), cancellable = true, remap = false, require = 0)
    private void sharedworld$stableStorage(CallbackInfoReturnable<String> cir) {
        String value = MappingWorldContext.activeAddress();
        if (value != null) cir.setReturnValue(value);
    }
}
