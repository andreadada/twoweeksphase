package link.sharedworld.mixin;

import link.sharedworld.util.ClassProbe;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Bytecode-only optional hooks: safe during loader transformation. */
final class MappingHookTargets {
    private static final Logger LOGGER = LoggerFactory.getLogger(MappingHookTargets.class);
    private static final String PREFIX = "link.sharedworld.mixin.";
    static final String XAERO_PLUS = "xaeroplus.util.DataFolderResolveUtil";
    static final String VOXEL = "com.mamiyaotaru.voxelmap.WaypointManager";
    static final String BOBBY = "de.johni0702.minecraft.bobby.FakeChunkManager";
    static final String VOXY = "me.cortex.voxy.client.VoxyClientInstance";

    private MappingHookTargets() {}

    static boolean isMappingMixin(String mixin) {
        return switch (mixin) {
            case PREFIX + "XaeroPlusDataFolderMixin", PREFIX + "VoxelMapHostNameMixin",
                 PREFIX + "VoxelMapServerIdentityMixin", PREFIX + "BobbyWorldNameMixin",
                 PREFIX + "VoxyStoragePathMixin" -> true;
            default -> false;
        };
    }

    static boolean present(String mixin, String target) {
        String method = switch (mixin) {
            case PREFIX + "XaeroPlusDataFolderMixin" -> "resolveDataFolder";
            case PREFIX + "VoxelMapHostNameMixin" -> "getMapName";
            case PREFIX + "VoxelMapServerIdentityMixin" -> "resolveServerWorldName";
            case PREFIX + "BobbyWorldNameMixin" -> "getCurrentWorldOrServerName";
            case PREFIX + "VoxyStoragePathMixin" -> "getBasePath";
            default -> null;
        };
        boolean found = method != null && ClassProbe.definesMethodMatching(target,
                MappingHookTargets.class.getClassLoader(), method,
                (access, descriptor) -> matchesShape(mixin, access, descriptor));
        LOGGER.info("SharedWorld optional mapping hook {}#{} present={}", target, method, found);
        return found;
    }

    static boolean matchesShape(String mixin, int access, String descriptor) {
        if ((access & (Opcodes.ACC_ABSTRACT | Opcodes.ACC_NATIVE)) != 0) return false;
        boolean isStatic = (access & Opcodes.ACC_STATIC) != 0;
        Type[] args = Type.getArgumentTypes(descriptor);
        Type result = Type.getReturnType(descriptor);
        return switch (mixin) {
            case PREFIX + "XaeroPlusDataFolderMixin" -> isStatic && result.equals(Type.VOID_TYPE)
                    && args.length == 2 && isClientPacketListener(args[0])
                    && args[1].getDescriptor().equals("Lorg/spongepowered/asm/mixin/injection/callback/CallbackInfoReturnable;");
            case PREFIX + "BobbyWorldNameMixin" -> isStatic
                    && result.getDescriptor().equals("Ljava/lang/String;")
                    && args.length == 1 && isClientPacketListener(args[0]);
            case PREFIX + "VoxelMapHostNameMixin", PREFIX + "VoxelMapServerIdentityMixin" ->
                    !isStatic && descriptor.equals("()Ljava/lang/String;");
            case PREFIX + "VoxyStoragePathMixin" -> isStatic && descriptor.equals("()Ljava/nio/file/Path;");
            default -> false;
        };
    }

    /** Mojmap (including Forge), Fabric intermediary and Yarn development names. */
    private static boolean isClientPacketListener(Type type) {
        return switch (type.getDescriptor()) {
            case "Lnet/minecraft/client/multiplayer/ClientPacketListener;",
                 "Lnet/minecraft/class_634;",
                 "Lnet/minecraft/client/network/ClientPlayNetworkHandler;" -> true;
            default -> false;
        };
    }
}
