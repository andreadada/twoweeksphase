import copy
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from twp_companion import cache, instance, revisions, runtime
from test_revisions import descriptor, policy_raw, working


class FakeProcess:
    def __init__(self, output, *, alive=True, returncode=0):
        self.stdout = io.BytesIO(output)
        self.stdin = io.BytesIO()
        self.alive = alive
        self.returncode = returncode

    def poll(self):
        return None if self.alive else self.returncode

    def wait(self, timeout=None):
        self.alive = False
        return self.returncode


class FakeDocker:
    def __init__(self, process, absent=True):
        self.process = process
        self.absent = absent
        self.calls = []
        self.command = None

    def preflight(self, options, java_major):
        self.calls.append(("preflight", java_major))

    def start(self, command):
        self.calls.append(("start",))
        self.command = command
        return self.process

    def container_absent(self, name):
        self.calls.append(("absent", name))
        return self.absent


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = working(self.root / "work")
        self.descriptor = descriptor()
        self.policy = revisions.Policy.parse(policy_raw(), self.descriptor)
        self.store = revisions.Store(self.root / "store", self.descriptor.world_id)
        self.cache = cache.Cache(self.root / "cache")
        for path, artifact in self.descriptor.destinations():
            self.cache.add(self.work / path, artifact)
        self.approvals = set(self.descriptor.artifacts())
        self.mid = self.store.capture(self.work, self.descriptor, self.policy, None,
                                      reviewed_offline=True)["manifestId"]
        self.stage = self.root / "stage"
        self.store.stage(self.mid, self.cache, self.approvals, self.policy.digest, self.stage)
        if os.name == "posix":
            self.uid, self.gid = os.getuid(), os.getgid()
            if self.uid == 0 or self.gid == 0:
                # The adapter's real policy rejects root; only the fake
                # Docker test uses these synthetic local identity functions.
                self.uid, self.gid = 1000, 1000
                uid_patch = patch.object(runtime.os, "getuid", return_value=self.uid)
                gid_patch = patch.object(runtime.os, "getgid", return_value=self.gid)
                # Avoid changing global os.getuid during private filesystem
                # checks. Patch Options.validate's identity test only below.
                self.identity_patch = (uid_patch, gid_patch)
            else:
                self.identity_patch = ()
        else:
            self.uid, self.gid = 1000, 1000
            self.identity_patch = ()
        self.options = runtime.Options("example.invalid/java@sha256:" + "a" * 64, self.uid, self.gid)

    def invoke(self, backend, **kwargs):
        # CI runs unprivileged. For developer test runs as root, exercise only
        # the simulated backend and skip real lifecycle assertions.
        if self.identity_patch:
            self.skipTest("Runtime supervisor requires a non-root local operator.")
        return runtime.run_smoke(self.store, self.mid, self.stage, self.approvals,
                                 self.policy.digest, self.options, backend=backend,
                                 accepted_eula=True, reviewed_image=True, **kwargs)

    def test_java_major_parser(self):
        self.assertEqual(runtime.java_version(b'openjdk version "21.0.5" 2026-01-01'), 21)
        self.assertEqual(runtime.java_version(b'java version "1.8.0_251"'), 8)
        self.assertEqual(runtime.java_version(b'openjdk version "25"'), 25)
        with self.assertRaises(runtime.RuntimeFailure):
            runtime.java_version(b"unknown")

    def test_fixed_command_does_not_mount_store_or_enable_network(self):
        if self.identity_patch:
            self.skipTest("Runtime options require a non-root operator.")
        cmd = runtime.docker_command(self.stage, "twp-paper-" + "0" * 32, self.options, 21)
        self.assertIn("--pull=never", cmd)
        self.assertIn("--read-only", cmd)
        self.assertEqual(cmd[cmd.index("--network") + 1], "none")
        self.assertEqual(cmd[cmd.index("--cap-drop") + 1], "ALL")
        self.assertEqual(cmd.count("--mount"), 1)
        self.assertIn(str(self.stage.resolve()), cmd[cmd.index("--mount") + 1])
        self.assertNotIn(str(self.store.root), " ".join(cmd))
        self.assertNotIn("--privileged", cmd)
        self.assertNotIn("--publish", cmd)
        self.assertEqual(cmd[-3:], ["-jar", "server.jar", "nogui"])
        for bad in ("latest", "java:21", "a@sha256:wrong"):
            with self.assertRaises(runtime.RuntimeFailure):
                runtime.Options(bad, self.uid, self.gid).validate()

    def test_readiness_and_clean_shutdown_receipt(self):
        backend = FakeDocker(FakeProcess(b'[Server thread/INFO]: Done (1.2s)! For help, type "help"'))
        result = self.invoke(backend)
        self.assertTrue(result["readinessObserved"])
        self.assertTrue(result["cleanStop"])
        self.assertFalse(result["gameplayVerified"])
        self.assertTrue(runtime.capture_allowed(self.stage))
        self.assertTrue(runtime.has_pending_runtime(self.stage))
        self.assertIsNone(self.store.head())
        settings = (self.stage / "server.properties").read_text()
        self.assertIn("online-mode=true", settings)
        self.assertIn("white-list=true", settings)
        self.assertIn("enable-rcon=false", settings)
        self.assertIn("server-ip=127.0.0.1", settings)
        with self.assertRaises(runtime.RuntimeFailure):
            runtime.verify_stage(self.store, self.mid, self.stage, self.approvals, self.policy.digest)

    def test_early_exit_requires_recovery_and_blocks_capture(self):
        backend = FakeDocker(FakeProcess(b"startup error", alive=False, returncode=1))
        with self.assertRaises(runtime.RuntimeFailure):
            self.invoke(backend)
        self.assertTrue(runtime.has_pending_runtime(self.stage))
        self.assertFalse(runtime.capture_allowed(self.stage))
        with self.assertRaises(revisions.RevisionFailure):
            self.store.capture(self.stage, descriptor("rev-2", "rev-1"), self.policy, self.mid,
                               reviewed_offline=True)

    def test_unverified_container_exit_is_not_clean(self):
        backend = FakeDocker(FakeProcess(b'Done (1s)! For help, type "help"'), absent=False)
        with self.assertRaises(runtime.RuntimeFailure):
            self.invoke(backend)
        self.assertFalse(runtime.capture_allowed(self.stage))

    def test_consent_extra_file_and_modified_file_block_before_docker(self):
        backend = FakeDocker(FakeProcess(b""))
        with self.assertRaises(runtime.RuntimeFailure):
            runtime.run_smoke(self.store, self.mid, self.stage, self.approvals, self.policy.digest,
                              self.options, backend=backend)
        self.assertEqual(backend.calls, [])
        extra = self.stage / "plugins/undeclared.jar"
        extra.write_bytes(b"synthetic extra")
        with self.assertRaises(runtime.RuntimeFailure):
            runtime.verify_stage(self.store, self.mid, self.stage, self.approvals, self.policy.digest)
        extra.unlink()
        (self.stage / "world/level.dat").write_bytes(b"changed")
        with self.assertRaises(cache.CacheFailure):
            runtime.verify_stage(self.store, self.mid, self.stage, self.approvals, self.policy.digest)
        self.assertFalse(runtime.has_pending_runtime(self.stage))

    def test_reject_remote_docker_context(self):
        output = [b'"tcp://remote.invalid:2376"']
        with patch.object(runtime, "_docker_output", side_effect=output) as call:
            with self.assertRaises(runtime.RuntimeFailure):
                runtime.Docker().preflight(self.options, 21)
            self.assertEqual(call.call_count, 1)

    def test_local_image_and_java_version_are_checked(self):
        output = [b'"unix:///var/run/docker.sock"',
                  ('["' + self.options.image + '"]').encode(),
                  b'openjdk version "21.0.5"']
        with patch.object(runtime, "_docker_output", side_effect=output) as call:
            runtime.Docker().preflight(self.options, 21)
            self.assertEqual(call.call_count, 3)
            command = call.call_args.args[0]
            self.assertNotIn("--mount", command)
            self.assertIn("--pull=never", command)
        output[-1] = b'openjdk version "17.0.5"'
        with patch.object(runtime, "_docker_output", side_effect=output):
            with self.assertRaises(runtime.RuntimeFailure):
                runtime.Docker().preflight(self.options, 21)


if __name__ == "__main__":
    unittest.main()
