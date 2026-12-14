package link.sharedworld.host;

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

public final class SharedWorldReleaseStore implements SharedWorldReleaseCoordinator.ReleasePersistence {
    private static final Logger LOGGER = LoggerFactory.getLogger("twoweeksphase-release-store");
    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().create();
    private final Path file;

    public SharedWorldReleaseStore() {
        this(link.sharedworld.platform.SharedWorldPlatform.get().configDir().resolve("sharedworld-release.json"));
    }

    SharedWorldReleaseStore(Path file) {
        this.file = file;
    }

    @Override
    public synchronized ReleaseRecord load() {
        if (!Files.isRegularFile(this.file, LinkOption.NOFOLLOW_LINKS)) return null;
        try (Reader reader = Files.newBufferedReader(this.file)) {
            ReleaseRecord record = GSON.fromJson(reader, ReleaseRecord.class);
            if (record != null && record.worldId != null && !record.worldId.isBlank()
                    && record.hostUuid != null && !record.hostUuid.isBlank()
                    && record.runtimeEpoch >= 0L && record.phase != null
                    && record.hostToken != null && !record.hostToken.isBlank()) return record;
        } catch (IOException exception) {
            LOGGER.warn("Release marker could not be read; retaining it.");
            return null;
        } catch (RuntimeException exception) {
            // A corrupt release marker cannot authorize a backend mutation.
        }
        try {
            AtomicJsonFile.quarantine(this.file);
            LOGGER.warn("Invalid release marker preserved for diagnostics.");
        } catch (IOException exception) {
            LOGGER.warn("Invalid release marker could not be quarantined; retaining it.");
        }
        return null;
    }

    @Override
    public synchronized ReleaseRecord loadFor(String worldId, String hostUuid) {
        ReleaseRecord record = load();
        if (record == null) {
            return null;
        }
        if (!equalsIgnoreCase(record.worldId, worldId) || !equalsIgnoreCase(record.hostUuid, hostUuid)) {
            return null;
        }
        return record;
    }

    @Override
    public synchronized void save(ReleaseRecord record) throws IOException {
        link.sharedworld.util.AtomicJsonFile.write(this.file, GSON, record);
    }

    @Override
    public synchronized void clear() {
        link.sharedworld.util.AtomicJsonFile.deleteQuietly(this.file);
    }

    static boolean equalsIgnoreCase(String left, String right) {
        return left != null && right != null && left.equalsIgnoreCase(right);
    }

    public static final class ReleaseRecord {
        public String worldId;
        public String worldName;
        public String hostUuid;
        public long runtimeEpoch;
        public String hostToken;
        public long releaseAttemptId;
        public SharedWorldReleasePhase phase;
        public boolean backendFinalizationStarted;
        public boolean localDisconnectObserved;
        public boolean vanillaDisconnectExpected;
        public boolean finalUploadCompleted;
        public boolean backendFinalizationCompleted;
        public SharedWorldReleasePhase pendingTerminalPhase;
        public int autoRetryCount;
        public String createdAt;
        public String updatedAt;

        public ReleaseRecord copy() {
            ReleaseRecord copy = new ReleaseRecord();
            copy.worldId = this.worldId;
            copy.worldName = this.worldName;
            copy.hostUuid = this.hostUuid;
            copy.runtimeEpoch = this.runtimeEpoch;
            copy.hostToken = this.hostToken;
            copy.releaseAttemptId = this.releaseAttemptId;
            copy.phase = this.phase;
            copy.backendFinalizationStarted = this.backendFinalizationStarted;
            copy.localDisconnectObserved = this.localDisconnectObserved;
            copy.vanillaDisconnectExpected = this.vanillaDisconnectExpected;
            copy.finalUploadCompleted = this.finalUploadCompleted;
            copy.backendFinalizationCompleted = this.backendFinalizationCompleted;
            copy.pendingTerminalPhase = this.pendingTerminalPhase;
            copy.autoRetryCount = this.autoRetryCount;
            copy.createdAt = this.createdAt;
            copy.updatedAt = this.updatedAt;
            return copy;
        }
    }
}
