package link.sharedworld.sync;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import static org.junit.jupiter.api.Assertions.*;

class SafeWorldPathTest {
    @TempDir Path temp;

    @Test void rejectsNonPortableAndEscapingPaths() throws Exception {
        for (String bad : new String[]{"../outside", "/absolute", "a/../outside", "a//b", "C:/file", "a\\b", "a/./b", "a/"}) {
            assertThrows(IOException.class, () -> SafeWorldPath.resolve(temp, bad), bad);
        }
        assertEquals(temp.resolve("DIM-1/region/r.0.0.mca"), SafeWorldPath.resolve(temp, "DIM-1/region/r.0.0.mca"));
    }

    @Test void refusesSymbolicLink() throws Exception {
        Path outside = Files.createDirectory(temp.resolve("outside"));
        Path root = Files.createDirectory(temp.resolve("root"));
        try {
            Files.createSymbolicLink(root.resolve("linked"), outside);
        } catch (UnsupportedOperationException | IOException | SecurityException unavailable) {
            org.junit.jupiter.api.Assumptions.assumeTrue(false, "symlinks unavailable");
        }
        assertThrows(IOException.class, () -> SafeWorldPath.resolve(root, "linked/file"));
    }
}
