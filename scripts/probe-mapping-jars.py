#!/usr/bin/env python3
"""Offline inventory of optional SharedWorld mixin targets in actual mod JARs.
Run with: python scripts/probe-mapping-jars.py /path/to/instance/mods
This inspects class files using only Python's standard library. It does not
execute mods, mutate files or claim runtime compatibility.
"""
import argparse
import io
import pathlib
import struct
import zipfile

TARGETS = {
    "xaero/map/world/MapWorld": ("convertWorldFolderToRootId",),
    "xaero/hud/minimap/world/container/MinimapWorldContainerUtil": ("convertWorldFolderToContainerNode",),
    "xaero/hud/minimap/world/state/MinimapWorldStateUpdater": ("getPotentialWorldNode",),
    "xaeroplus/util/DataFolderResolveUtil": ("resolveDataFolder",),
    "com/mamiyaotaru/voxelmap/WaypointManager": ("getMapName", "resolveServerWorldName"),
    "de/johni0702/minecraft/bobby/FakeChunkManager": ("getCurrentWorldOrServerName",),
    "me/cortex/voxy/client/VoxyClientInstance": ("getBasePath",),
}


def methods(data):
    stream = io.BytesIO(data)

    def number(fmt):
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, stream.read(size))[0]

    def skip(n):
        stream.seek(n, 1)

    if number(">I") != 0xCAFEBABE:
        raise ValueError("not a class")
    skip(4)
    count = number(">H")
    pool = {}
    i = 1
    while i < count:
        tag = number(">B")
        if tag == 1:
            pool[i] = stream.read(number(">H")).decode("utf-8", "replace")
        elif tag in (3, 4, 9, 10, 11, 12, 17, 18):
            skip(4)
        elif tag in (5, 6):
            skip(8)
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            skip(2)
        elif tag == 15:
            skip(3)
        else:
            raise ValueError(f"unknown constant pool tag {tag}")
        i += 1
    skip(6)
    skip(2 * number(">H"))

    def member():
        flags = number(">H")
        name, descriptor = pool[number(">H")], pool[number(">H")]
        for _ in range(number(">H")):
            skip(2)
            skip(number(">I"))
        return flags, name, descriptor

    for _ in range(number(">H")):
        member()
    return [member() for _ in range(number(">H"))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mods", type=pathlib.Path)
    args = parser.parse_args()
    if not args.mods.is_dir():
        parser.error("mods directory does not exist")
    seen = set()
    for jar in sorted(args.mods.glob("*.jar")):
        try:
            with zipfile.ZipFile(jar) as archive:
                names = set(archive.namelist())
                for target, wanted in TARGETS.items():
                    entry = target + ".class"
                    if entry not in names:
                        continue
                    found = methods(archive.read(entry))
                    for method in wanted:
                        key = (target, method)
                        seen.add(key)
                        matches = [(flags, desc) for flags, name, desc in found if name == method]
                        if not matches:
                            print(f"MISSING METHOD {jar.name}: {target}#{method}")
                        for flags, desc in matches:
                            print(f"FOUND {jar.name}: {target}#{method}{desc} "
                                  f"({'static' if flags & 8 else 'instance'})")
        except (OSError, ValueError, KeyError, struct.error, zipfile.BadZipFile) as error:
            print(f"WARNING {jar.name}: {error}")
    for target, wanted in TARGETS.items():
        for method in wanted:
            if (target, method) not in seen:
                print(f"CLASS NOT FOUND (optional mod or different version): {target}#{method}")


if __name__ == "__main__":
    main()
