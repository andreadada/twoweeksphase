package link.sharedworld.sync;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.InvalidPathException;

/** Portable relative world paths; never follow a link outside the managed copy. */
final class SafeWorldPath {
    private SafeWorldPath() {}

    static Path resolve(Path root, String relative) throws IOException {
        if (relative == null || relative.isEmpty() || relative.indexOf('\\') >= 0
                || relative.indexOf(':') >= 0 || relative.indexOf('\0') >= 0) {
            throw new IOException("SharedWorld invalid world path: " + relative);
        }
        try {
            Path base = root.toAbsolutePath().normalize();
            Path cursor = base;
            if (Files.isSymbolicLink(cursor)) throw new IOException("SharedWorld world root is a symbolic link.");
            for (String segment : relative.split("/", -1)) {
                if (segment.isEmpty() || segment.equals(".") || segment.equals("..")) {
                    throw new IOException("SharedWorld invalid world path: " + relative);
                }
                cursor = cursor.resolve(segment);
                if (Files.isSymbolicLink(cursor)) throw new IOException("SharedWorld world path contains a symbolic link: " + relative);
            }
            if (!cursor.normalize().startsWith(base) || cursor.equals(base)) {
                throw new IOException("SharedWorld world path escapes the managed directory.");
            }
            return cursor;
        } catch (InvalidPathException invalid) {
            throw new IOException("SharedWorld invalid world path: " + relative, invalid);
        }
    }
}
