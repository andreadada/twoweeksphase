package link.sharedworld.util;

import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.IOException;
import java.io.InputStream;
import java.util.function.BiPredicate;

/**
 * Answers "does this class, as loaded from the classpath, define this method?"
 * without initializing it: the gate for mixins into other mods, whose
 * internals may move between their releases.
 */
public final class ClassProbe {
    private static final Logger LOGGER = LoggerFactory.getLogger(ClassProbe.class);

    private ClassProbe() {
    }

    /** {@code methodDescriptor} may be null to accept any overload of {@code methodName}. */
    public static boolean definesMethod(String className, ClassLoader classLoader, String methodName, String methodDescriptor) {
        return definesMethodMatching(className, classLoader, methodName,
                (access, descriptor) -> methodDescriptor == null || methodDescriptor.equals(descriptor));
    }

    /** Inspect method flags and descriptors without resolving foreign classes. */
    public static boolean definesMethodMatching(String className, ClassLoader classLoader, String methodName,
            BiPredicate<Integer, String> shape) {
        String resourcePath = className.replace('.', '/') + ".class";
        try (InputStream inputStream = classLoader.getResourceAsStream(resourcePath)) {
            if (inputStream == null) {
                return false;
            }
            return bytesDefineMethodMatching(inputStream.readAllBytes(), methodName, shape);
        } catch (IOException | RuntimeException exception) {
            LOGGER.warn("SharedWorld could not inspect class {}", className, exception);
            return false;
        }
    }

    static boolean bytesDefineMethod(byte[] classBytes, String methodName, String methodDescriptor) {
        return bytesDefineMethodMatching(classBytes, methodName,
                (access, descriptor) -> methodDescriptor == null || methodDescriptor.equals(descriptor));
    }

    static boolean bytesDefineMethodMatching(byte[] classBytes, String methodName, BiPredicate<Integer, String> shape) {
        if (classBytes == null || classBytes.length == 0) {
            return false;
        }
        boolean[] found = {false};
        new ClassReader(classBytes).accept(new ClassVisitor(Opcodes.ASM9) {
            @Override
            public MethodVisitor visitMethod(int access, String name, String descriptor, String signature, String[] exceptions) {
                if (methodName.equals(name) && shape.test(access, descriptor)) {
                    found[0] = true;
                }
                return null;
            }
        }, ClassReader.SKIP_CODE | ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        return found[0];
    }
}
