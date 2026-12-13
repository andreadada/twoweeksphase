package link.sharedworld.integration;

import java.io.IOException;
import java.nio.file.FileAlreadyExistsException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.StandardCopyOption;
import java.nio.file.FileVisitResult;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.List;
import java.util.regex.Pattern;

/** Explicit local recovery. Never guesses which old server belonged to a world.
 * Does not delete, move, overwrite, convert map formats or merge binary regions. */
public final class XaeroLegacyRecovery {
    private static final List<String> ROOTS = List.of("XaeroWaypoints", "XaeroWorldMap", "xaero/minimap", "xaero/world-map");
    private static final Pattern SOURCE = Pattern.compile("Multiplayer_[A-Za-z0-9._%$-]{1,240}");
    private static final Pattern WORLD = Pattern.compile("world_[a-fA-F0-9]{32}");
    private static final Pattern DIMENSION_SUFFIX = Pattern.compile("_DIM-?[0-9]+");
    private XaeroLegacyRecovery() {}

    public record Result(int folders, int copied, int skipped) {}

    public static boolean validSource(String name) {
        return name != null && SOURCE.matcher(name).matches() && !name.contains("..")
                && !name.toLowerCase(java.util.Locale.ROOT).endsWith(".sharedworld.link")
                && !DIMENSION_SUFFIX.matcher(name.substring(name.lastIndexOf('_'))).matches();
    }

    public static boolean validWorld(String worldId) {
        return worldId != null && WORLD.matcher(worldId).matches();
    }

    public static Result recover(Path gameDir, String worldId, String sourceName) throws IOException {
        if (!validWorld(worldId) || !validSource(sourceName)) {
            throw new IllegalArgumentException("Invalid world ID or legacy folder name");
        }
        String destinationName = SharedWorldJoinIdentity.xaeroMultiplayerRoot(worldId);
        int[] counts = new int[3];
        for (String rootName : ROOTS) {
            Path root = gameDir.resolve(rootName);
            if (!safeDirectory(gameDir, root)) continue;
            try (var entries = Files.list(root)) {
                for (Path source : entries.toList()) {
                    String name = source.getFileName().toString();
                    String suffix = name.startsWith(sourceName) ? name.substring(sourceName.length()) : null;
                    if (suffix == null || (!suffix.isEmpty() && !DIMENSION_SUFFIX.matcher(suffix).matches())
                            || !Files.isDirectory(source, LinkOption.NOFOLLOW_LINKS)) continue;
                    Path destination = root.resolve(destinationName + suffix);
                    if (source.equals(destination)) continue;
                    counts[0]++;
                    copyMissing(root, source, destination, counts);
                }
            }
        }
        return new Result(counts[0], counts[1], counts[2]);
    }

    private static boolean safeDirectory(Path base, Path dir) {
        Path current = base;
        for (Path part : base.relativize(dir)) {
            current = current.resolve(part);
            if (!Files.isDirectory(current, LinkOption.NOFOLLOW_LINKS)) return false;
        }
        return true;
    }

    private static void copyMissing(Path root, Path source, Path destination, int[] counts) throws IOException {
        Files.walkFileTree(source, new SimpleFileVisitor<>() {
            @Override
            public FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes attrs) throws IOException {
                Path target = destination.resolve(source.relativize(dir));
                if (!safeDirectory(root, target.getParent())) {
                    counts[2]++;
                    return FileVisitResult.SKIP_SUBTREE;
                }
                try {
                    Files.createDirectory(target);
                } catch (FileAlreadyExistsException exists) {
                    if (!Files.isDirectory(target, LinkOption.NOFOLLOW_LINKS)) {
                        counts[2]++;
                        return FileVisitResult.SKIP_SUBTREE;
                    }
                }
                return FileVisitResult.CONTINUE;
            }

            @Override
            public FileVisitResult visitFile(Path file, BasicFileAttributes attrs) throws IOException {
                String name = file.getFileName().toString();
                if (!attrs.isRegularFile() || name.equals(".lock") || name.endsWith(".lock")
                        || name.endsWith(".tmp") || name.endsWith(".outdated")) {
                    counts[2]++;
                    return FileVisitResult.CONTINUE;
                }
                Path target = destination.resolve(source.relativize(file));
                if (!safeDirectory(root, target.getParent())) {
                    counts[2]++;
                    return FileVisitResult.CONTINUE;
                }
                try {
                    if (Files.exists(target, LinkOption.NOFOLLOW_LINKS)) {
                        counts[2]++;
                        return FileVisitResult.CONTINUE;
                    }
                    // A failed copy must not leave a partial destination which
                    // a later recovery would mistake for a complete file.
                    Path temporary = Files.createTempFile(target.getParent(), ".sharedworld-recovery-", ".tmp");
                    try {
                        Files.copy(file, temporary, StandardCopyOption.REPLACE_EXISTING, LinkOption.NOFOLLOW_LINKS);
                        Files.move(temporary, target);
                        counts[1]++;
                    } finally {
                        Files.deleteIfExists(temporary);
                    }
                } catch (FileAlreadyExistsException exists) {
                    counts[2]++;
                }
                return FileVisitResult.CONTINUE;
            }
        });
    }
}
