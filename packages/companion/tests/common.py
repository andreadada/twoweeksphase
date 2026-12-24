"""Synthetic test fixtures; none are real Minecraft or plugin artifacts."""
import hashlib
from twp_companion import demo, instance


def artifact(content, name="fixture"):
    return {"sha256": hashlib.sha256(content).hexdigest(), "size": len(content),
            "source": f"https://example.invalid/{name}.jar", "license": "Synthetic test data"}


SERVER = b"synthetic-paper-fixture"
CORE = b"synthetic-core-fixture"
FEATURE = b"synthetic-feature-fixture"


def descriptor_raw():
    return {
        "schemaVersion": 1, "worldId": "world-fixture", "revisionId": "rev-2",
        "parentRevisionId": "rev-1",
        "runtime": {"type": "paper", "minecraftVersion": "1.21.1", "build": "123",
                    "javaMajor": 21, "server": artifact(SERVER, "paper")},
        "plugins": [
            {"id": "feature", "version": "2.0", "artifact": artifact(FEATURE, "feature"),
             "dependsOn": ["core"]},
            {"id": "core", "version": "1.0", "artifact": artifact(CORE, "core"), "dependsOn": []},
        ],
        "crossplay": {"enabled": False, "geyserPluginId": None, "floodgatePluginId": None},
    }


def descriptor():
    return instance.Instance.parse(descriptor_raw())


def world_wire():
    world, _, _ = demo.sample()
    return dict(world, lastSnapshotMinecraftVersion=world["minecraftVersion"],
                ownerUuid="private-owner", activeJoinTarget="private-address",
                storageAccountEmail="private-mail", customIconDownload={"url": "private-url"})


def snapshot_wire():
    _, rows, _ = demo.sample()
    return [dict(row, createdByUuid="private-player") for row in rows]
