package link.sharedworld.screen;

import link.sharedworld.sync.WorldCanonicalizer;
import link.sharedworld.sync.WorldSyncProgressListener;
import link.sharedworld.versioned.NbtCompat;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.network.chat.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.LinkOption;
import java.nio.file.FileAlreadyExistsException;
import java.util.Comparator;
import java.util.List;
import java.util.stream.Stream;

/**
 * Exports a shared world into the vanilla saves folder as a normal singleplayer
 * save: sync the working copy to the latest snapshot (host path, so the
 * exporting owner's playerdata is materialized back into level.dat), copy it
 * out minus local-only files, and rename the level to match its new folder.
 */
final class SharedWorldExportFlow {
    private final SyncAccess syncAccess;
    private final Path savesDirectory;

    SharedWorldExportFlow(SyncAccess syncAccess, Path savesDirectory) {
        this.syncAccess = syncAccess;
        this.savesDirectory = savesDirectory;
    }

    ExportResult export(String worldId, String worldName, String playerUuid, ProgressSink progressSink) throws Exception {
        progressSink.updateIndeterminate(Component.translatable("screen.sharedworld.export_progress_syncing"), "export_sync");
        Path worldDirectory = this.syncAccess.ensureSynchronizedWorkingCopy(worldId, playerUuid, progress -> {
        });

        // Reserve a new directory atomically. Never clean up an existing save.
        Path target = reserveFolder(this.savesDirectory, sanitizeFolderName(worldName));
        String folderName = target.getFileName().toString();
        try {
            progressSink.updateIndeterminate(Component.translatable("screen.sharedworld.export_progress_copying"), "export_copy");
            copyIntoReservedWorld(worldDirectory, target);
            rewriteLevelName(target.resolve("level.dat"), folderName);
        } catch (Exception exception) {
            link.sharedworld.sync.WorldSyncSupport.deleteRecursivelyQuietly(target);
            throw exception;
        }
        return new ExportResult(folderName, target);
    }

    static String sanitizeFolderName(String worldName) {
        String cleaned = worldName == null ? "" : worldName.replaceAll("[\\\\/:*?\"<>|]", "_").trim();
        // Windows also refuses names ending in dots.
        cleaned = cleaned.replaceAll("\\.+$", "").trim();
        cleaned = cleaned.replaceAll("[\\p{Cntrl}]", "_");
        if (cleaned.matches("(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\\..*)?$")) cleaned = "_" + cleaned;
        return cleaned.isBlank() ? "SharedWorld Export" : cleaned;
    }

    static String uniqueFolderName(Path savesDirectory, String base) {
        if (!Files.exists(savesDirectory.resolve(base), LinkOption.NOFOLLOW_LINKS)) {
            return base;
        }
        for (int suffix = 2; ; suffix++) {
            String candidate = base + " (" + suffix + ")";
            if (!Files.exists(savesDirectory.resolve(candidate), LinkOption.NOFOLLOW_LINKS)) {
                return candidate;
            }
        }
    }

    static Path reserveFolder(Path saves, String base) throws IOException {
        Files.createDirectories(saves);
        for (int suffix = 1; suffix <= 10000; suffix++) {
            Path candidate = saves.resolve(suffix == 1 ? base : base + " (" + suffix + ")");
            try { return Files.createDirectory(candidate); }
            catch (FileAlreadyExistsException collision) { /* retry, never overwrite */ }
        }
        throw new IOException("No free export folder.");
    }

    static void copyWorld(Path source, Path target) throws IOException {
        Files.createDirectories(target.toAbsolutePath().getParent());
        Files.createDirectory(target);
        try { copyIntoReservedWorld(source, target); }
        catch (IOException | RuntimeException error) {
            link.sharedworld.sync.WorldSyncSupport.deleteRecursivelyQuietly(target);
            throw error;
        }
    }

    private static void copyIntoReservedWorld(Path source, Path target) throws IOException {
        if (!Files.isDirectory(source, LinkOption.NOFOLLOW_LINKS) || Files.isSymbolicLink(source)) {
            throw new IOException("Invalid export source.");
        }
        if (target.toRealPath().startsWith(source.toRealPath())) {
            throw new IOException("Export target is inside the source.");
        }
        List<Path> paths;
        try (Stream<Path> stream = Files.walk(source)) {
            paths = stream.sorted(Comparator.naturalOrder()).toList();
        }
        for (Path path : paths) {
            if (Thread.currentThread().isInterrupted()) {
                // Cancel support: a large world copy must notice the interrupt
                // between files, not only during network I/O.
                throw new IOException("Export cancelled.");
            }
            Path relative = source.relativize(path);
            if (relative.toString().isBlank()) {
                continue;
            }
            if (Files.isSymbolicLink(path)) throw new IOException("Symbolic links are not allowed in exports.");
            if (Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS) && WorldCanonicalizer.isLocalOnlyFileName(path.getFileName().toString())) {
                continue;
            }
            Path destination = target.resolve(relative.toString());
            if (Files.isDirectory(path, LinkOption.NOFOLLOW_LINKS)) {
                Files.createDirectories(destination);
                continue;
            }
            if (destination.getParent() != null) {
                Files.createDirectories(destination.getParent());
            }
            if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Unsupported export file.");
            Files.copy(path, destination, StandardCopyOption.COPY_ATTRIBUTES, LinkOption.NOFOLLOW_LINKS);
            if (Files.isSymbolicLink(destination)) throw new IOException("Symbolic links are not allowed in exports.");
        }
    }

    /**
     * Vanilla's world list shows {@code Data.LevelName}, not the folder name;
     * without the rewrite the export would masquerade as the original save.
     */
    static void rewriteLevelName(Path levelDat, String levelName) throws IOException {
        if (!Files.exists(levelDat)) {
            return;
        }
        CompoundTag levelTag = NbtCompat.readCompressed(levelDat);
        CompoundTag dataTag = NbtCompat.getCompoundOrEmpty(levelTag, "Data").copy();
        dataTag.putString("LevelName", levelName);
        // Hosting locks the managed world's difficulty; an exported save is an
        // ordinary singleplayer world again and must not inherit the lock.
        dataTag.putBoolean("DifficultyLocked", false);
        // On 26.x the played copy points at whoever hosted last; the exporter
        // must load their own player file, and vanilla re-writes the key on save.
        dataTag.remove(WorldCanonicalizer.MODERN_OWNER_UUID_KEY);
        levelTag.put("Data", dataTag);
        NbtCompat.writeCompressed(levelTag, levelDat);
    }

    record ExportResult(String folderName, Path targetDirectory) {
    }

    interface SyncAccess {
        Path ensureSynchronizedWorkingCopy(String worldId, String hostPlayerUuid, WorldSyncProgressListener progressListener)
                throws IOException, InterruptedException;
    }

    interface ProgressSink {
        void updateIndeterminate(Component label, String phase);
    }
}
