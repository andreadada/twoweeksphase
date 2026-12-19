# Standalone two-player acceptance

1. Pick a green revision and one loader/Minecraft combination shared by both testers. Build or collect the matching production JAR using [the candidate guide](docs/BETA-CANDIDATE.md). Give both testers the same game version, loader and compatible mod set.
2. Deploy the standalone image to an unused environment with a fresh data volume and a trusted HTTPS API origin. Follow [the self-host guide](docs/SELF-HOSTING.md). Configure that same API origin in both clients. Use e4mc or an operator-configured direct connection or VPN for gameplay.
3. Use a disposable world. Have A import and host it, B join from a separate network, and both make identifiable inventory and world changes. Close A cleanly. Have B take over while A stays offline and verify both players' saved data when they next connect.
4. Repeat with an interrupted upload, an unexpected host exit and reconnection. Verify the last complete snapshot remains playable, a stale host cannot publish, and the original local unsynchronized work remains available for recovery.
5. Stop the test backend, create and verify an offline backup, and restore it into a new volume. Start the isolated restored backend, open the world in Minecraft and check the same markers and inventories.
6. Record the engine commit, JAR checksum, loader, exact Minecraft version, connection method, steps and results. Keep logs private and redact account data and tokens before sharing. Repeat on each combination for which runtime compatibility will be claimed.

If the mod reports unreadable local recovery information, close Minecraft and copy the entire `twoweeksphase/worlds/<world-id>/` folder somewhere safe. The folder contains the working save, its sync metadata and the recovery marker. Keep those together for recovery. To resume from the shared snapshot using a fresh local copy, first verify the separate copy and then move the old world folder out of the managed directory while Minecraft is closed.
