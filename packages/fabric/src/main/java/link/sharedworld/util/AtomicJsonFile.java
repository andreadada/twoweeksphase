package link.sharedworld.util;

import com.google.gson.Gson;

import java.io.IOException;
import java.io.Writer;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.util.UUID;

/**
 * Durable replacement of small client metadata files. Each writer owns a
 * unique sibling temporary file; readers observe only a complete document.
 * The destination directory is assumed to belong to the local game user.
 */
public final class AtomicJsonFile {
    private AtomicJsonFile() {}

    public static void write(Path file, Gson gson, Object value) throws IOException {
        Path target = file.toAbsolutePath().normalize();
        Path parent = target.getParent();
        Files.createDirectories(parent);
        if (Files.isSymbolicLink(target)
                || (Files.exists(target, LinkOption.NOFOLLOW_LINKS)
                    && !Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS))) {
            throw new IOException("Unexpected metadata file type.");
        }
        Path temp = Files.createTempFile(parent, ".twp-json-", ".tmp");
        try {
            // Flush JSON encoding before forcing the underlying file to disk.
            try (FileChannel channel = FileChannel.open(temp, StandardOpenOption.WRITE);
                 Writer writer = Channels.newWriter(channel, StandardCharsets.UTF_8.newEncoder(), -1)) {
                gson.toJson(value, writer);
                writer.flush();
                channel.force(true);
            }
            replace(temp, target);
            forceDirectory(parent);
        } finally {
            deleteQuietly(temp);
        }
    }

    /** Publish already-validated bytes without opening/truncating the target. */
    public static void replace(Path source, Path target) throws IOException {
        try {
            Files.move(source, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } catch (AtomicMoveNotSupportedException exception) {
            // Some filesystems (notably network shares) cannot promise atomic
            // replacement. Never implement the fallback by truncating target.
            Files.move(source, target, StandardCopyOption.REPLACE_EXISTING);
        }
    }

    /** Preserve invalid recovery metadata for manual diagnostics, not reuse. */
    public static Path quarantine(Path file) throws IOException {
        if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("Recovery marker is not a regular file.");
        }
        Path target = file.resolveSibling(file.getFileName() + ".invalid-" + UUID.randomUUID());
        Files.move(file, target);
        forceDirectory(target.toAbsolutePath().getParent());
        return target;
    }

    private static void forceDirectory(Path directory) {
        // Linux supports directory fsync. Windows and some network providers
        // reject opening directories; the data file has already been forced.
        try (FileChannel channel = FileChannel.open(directory, StandardOpenOption.READ)) {
            channel.force(true);
        } catch (IOException | UnsupportedOperationException | SecurityException ignored) {
            // Best-effort directory durability on the current filesystem.
        }
    }

    public static void deleteQuietly(Path file) {
        try {
            if (Files.deleteIfExists(file)) forceDirectory(file.toAbsolutePath().getParent());
        } catch (IOException | SecurityException ignored) {
        }
    }
}
