package link.sharedworld;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;

import java.io.IOException;
import java.io.Reader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.LinkOption;
import link.sharedworld.util.AtomicJsonFile;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public final class SharedWorldRecoveryStore implements SharedWorldSessionCoordinator.RecoveryPersistence {
    private static final Logger LOGGER = LoggerFactory.getLogger("twoweeksphase-recovery");
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().create();
    private final Path file;

    public SharedWorldRecoveryStore() {
        this(link.sharedworld.platform.SharedWorldPlatform.get().configDir().resolve("sharedworld-recovery.json"));
    }

    SharedWorldRecoveryStore(Path file) {
        this.file = file;
    }

    @Override
    public synchronized RecoveryRecord load() {
        if (!Files.isRegularFile(this.file, LinkOption.NOFOLLOW_LINKS)) return null;
        try (Reader reader = Files.newBufferedReader(this.file)) {
            RecoveryRecord record = GSON.fromJson(reader, RecoveryRecord.class);
            if (record != null && record.worldId() != null && !record.worldId().isBlank()
                    && record.runtimeEpoch() >= 0L) return record;
        } catch (IOException exception) {
            LOGGER.warn("Recovery marker could not be read; retaining it.");
            return null;
        } catch (RuntimeException exception) {
            // Invalid JSON must never be treated as an authoritative recovery.
        }
        try {
            AtomicJsonFile.quarantine(this.file);
            LOGGER.warn("Invalid recovery marker preserved for diagnostics.");
        } catch (IOException exception) {
            LOGGER.warn("Invalid recovery marker could not be quarantined; retaining it.");
        }
        return null;
    }

    @Override
    public synchronized void save(RecoveryRecord record) throws IOException {
        link.sharedworld.util.AtomicJsonFile.write(this.file, GSON, record);
    }

    @Override
    public synchronized void clear() {
        link.sharedworld.util.AtomicJsonFile.deleteQuietly(this.file);
    }

    public record RecoveryRecord(
            String worldId,
            String worldName,
            long runtimeEpoch,
            String flowKind,
            String previousJoinTarget,
            String waiterSessionId
    ) {
    }
}
