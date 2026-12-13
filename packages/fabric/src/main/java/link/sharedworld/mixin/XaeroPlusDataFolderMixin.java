package link.sharedworld.mixin;

import link.sharedworld.integration.MappingWorldContext;
import net.minecraft.client.multiplayer.ClientPacketListener;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Pseudo;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Prevent XaeroPlus BASE_DOMAIN from collapsing distinct *.sharedworld.link worlds. */
@Pseudo
@Mixin(targets = MappingHookTargets.XAERO_PLUS, remap = false)
abstract class XaeroPlusDataFolderMixin {
    @Inject(method = "resolveDataFolder", at = @At("HEAD"), cancellable = true, remap = false, require = 0)
    private static void sharedworld$preserveWorldRoot(ClientPacketListener connection,
            CallbackInfoReturnable<String> result, CallbackInfo ci) {
        String address = MappingWorldContext.addressFor(connection);
        if (address != null) {
            result.setReturnValue("Multiplayer_" + address);
            ci.cancel();
        }
    }
}
