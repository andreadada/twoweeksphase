package link.sharedworld.util;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.JsonSerializer;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.ArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.CountDownLatch;

import static org.junit.jupiter.api.Assertions.*;

final class AtomicJsonFileTest {
    @TempDir Path temp;
    record Record(String name, String content) {}

    @Test void concurrentWritersNeverShareStagingName() throws Exception {
        Gson gson = new Gson();
        Path file = temp.resolve("recovery.json");
        var pool = Executors.newFixedThreadPool(6);
        var start = new CountDownLatch(1);
        List<Future<?>> tasks = new ArrayList<>();
        try {
            for (int i = 0; i < 24; i++) {
                String name = Integer.toString(i);
                tasks.add(pool.submit(() -> {
                    start.await();
                    AtomicJsonFile.write(file, gson, new Record(name, name.repeat(4096)));
                    return null;
                }));
            }
            start.countDown();
            for (Future<?> task : tasks) task.get();
        } finally {
            pool.shutdownNow();
        }
        Record record = gson.fromJson(Files.readString(file), Record.class);
        assertEquals(record.name().repeat(4096), record.content());
        try (var listing = Files.list(temp)) { assertEquals(1, listing.count()); }
    }

    @Test void failedSerializationRetainsPreviousDocument() throws Exception {
        Path file = temp.resolve("state.json");
        Gson normal = new Gson();
        AtomicJsonFile.write(file, normal, new Record("old", "valid"));
        Gson failing = new GsonBuilder().registerTypeAdapter(Record.class,
                (JsonSerializer<Record>) (value, type, context) -> { throw new IllegalStateException("test failure"); }).create();
        assertThrows(IllegalStateException.class, () -> AtomicJsonFile.write(file, failing, new Record("new", "invalid")));
        assertEquals(new Record("old", "valid"), normal.fromJson(Files.readString(file), Record.class));
        try (var listing = Files.list(temp)) { assertEquals(1, listing.count()); }
    }

    @Test void quarantinePreservesExactBytesAndDoesNotReplaceOtherMarkers() throws Exception {
        Path file = temp.resolve("broken.json");
        byte[] original = {0, 1, 2, 3};
        Files.write(file, original);
        Path first = AtomicJsonFile.quarantine(file);
        assertFalse(Files.exists(file));
        assertArrayEquals(original, Files.readAllBytes(first));
        Files.writeString(file, "second");
        Path second = AtomicJsonFile.quarantine(file);
        assertNotEquals(first, second);
        assertEquals("second", Files.readString(second));
        assertArrayEquals(original, Files.readAllBytes(first));
    }

    @Test void supportsRelativePathsAndRejectsDirectoryTargets() throws Exception {
        Path target = temp.resolve("new/nested/state.json");
        AtomicJsonFile.write(target, new Gson(), new Record("a", "b"));
        assertTrue(Files.isRegularFile(target));
        Path directory = Files.createDirectory(temp.resolve("directory"));
        assertThrows(java.io.IOException.class, () -> AtomicJsonFile.write(directory, new Gson(), "x"));
        assertTrue(Files.isDirectory(directory));
    }
}
