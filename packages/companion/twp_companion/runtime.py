"""Isolated local Paper startup/shutdown smoke adapter.

This deliberately does not advertise a multiplayer endpoint or acquire the
remote engine lease. A reviewed local image and reviewed pinned JARs are
required. No image pulls, downloads, shell commands from manifests, host
network, arbitrary mounts, or automatic EULA acceptance.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import threading
import time

from . import cache, instance, model, revisions

IMAGE = re.compile(r"[a-z0-9][a-z0-9./:_-]{0,255}@sha256:[0-9a-f]{64}")
CONTAINER = re.compile(r"twp-paper-[0-9a-f]{32}")
READY_FIRST = b"Done ("
READY_SECOND = b"For help, type"
RUNTIME_MARKER_SUFFIX = ".twp-runtime"
LABEL = "com.twoweeksphase.local-smoke"
MAX_DOCKER_OUTPUT = 64 * 1024


class RuntimeFailure(RuntimeError):
    """Fixed diagnostic. Never return private server output or credentials."""


@dataclass(frozen=True)
class Options:
    image: str
    uid: int
    gid: int
    memory_mib: int = 2048
    cpus: int = 2
    startup_seconds: int = 180
    shutdown_seconds: int = 60

    def validate(self):
        if not isinstance(self.image, str) or not IMAGE.fullmatch(self.image):
            raise RuntimeFailure("Use an explicitly reviewed image pinned by registry digest.")
        for value, low, high in ((self.uid, 1, 2**31 - 1), (self.gid, 1, 2**31 - 1),
                                 (self.memory_mib, 1024, 16384), (self.cpus, 1, 8),
                                 (self.startup_seconds, 10, 600), (self.shutdown_seconds, 10, 180)):
            if type(value) is not int or not low <= value <= high:
                raise RuntimeFailure("Runtime resource or timeout setting is invalid.")
        if os.name == "posix" and (self.uid != os.getuid() or self.gid != os.getgid()):
            raise RuntimeFailure("Runtime must use the current non-root operator UID and GID.")
        return self


def marker_directory(stage):
    stage = Path(stage)
    return stage.parent / (stage.name + RUNTIME_MARKER_SUFFIX)


def has_pending_runtime(stage):
    try:
        marker_directory(stage).lstat()
        return True
    except FileNotFoundError:
        return False


def _stage_files(stage):
    result = set()
    for current, dirs, names in os.walk(stage, followlinks=False):
        for dirname in dirs:
            if not stat.S_ISDIR((Path(current) / dirname).lstat().st_mode):
                raise RuntimeFailure("Stage contains a symbolic link or special directory.")
        for name in names:
            path = Path(current) / name
            if not stat.S_ISREG(path.lstat().st_mode):
                raise RuntimeFailure("Stage contains a symbolic link or special file.")
            result.add(path.relative_to(stage).as_posix())
            if len(result) > revisions.MAX_FILES + instance.MAX_PLUGINS + 3:
                raise RuntimeFailure("Unexpected number of staged files.")
    return result


def verify_stage(store, manifest_id, stage, approvals, approved_policy):
    stage = Path(stage)
    cache._private_directory(stage)
    if stage.resolve().is_relative_to(store.root.resolve()) or store.root.resolve().is_relative_to(stage.resolve()):
        raise RuntimeFailure("Working directory must be separate from the revision store.")
    if has_pending_runtime(stage):
        raise RuntimeFailure("Previous runtime has pending recovery; do not launch or overwrite this stage.")
    rev = store.get(manifest_id)
    if rev.policy.digest != instance.digest(approved_policy):
        raise RuntimeFailure("State policy is not locally approved.")
    if set(rev.descriptor.artifacts()) - approvals:
        raise RuntimeFailure("Executable artifact approvals are incomplete.")
    expected = {"portable-receipt.json"}
    expected.update(path for path, _ in rev.descriptor.destinations())
    expected.update(file.path for file in rev.files)
    if _stage_files(stage) != expected:
        raise RuntimeFailure("Stage must be freshly materialized, with no extra or missing files.")
    receipt = revisions.decode(revisions.read_bounded(stage / "portable-receipt.json", 4096))
    wanted = {"schemaVersion": 1, "manifestId": manifest_id, "worldId": store.world_id,
              "revisionId": rev.descriptor.revision_id, "policyDigest": rev.policy.digest,
              "verifiedStateFiles": len(rev.files), "launchReady": False}
    if revisions.canonical(receipt) != revisions.canonical(wanted):
        raise RuntimeFailure("Stage receipt does not match the requested revision.")
    for relative, artifact in rev.descriptor.destinations():
        cache.verified_copy(stage / relative, artifact)
    for file in rev.files:
        # Same streaming verifier, no trust in an earlier materialization.
        class Expected:
            size = file.size
            sha256 = file.sha256
        cache.verified_copy(stage / file.path, Expected)
    return rev


def docker_command(stage, name, options, java_major):
    options.validate()
    stage = Path(stage).resolve()
    if not CONTAINER.fullmatch(name) or any(c in str(stage) for c in (",", "\r", "\n")):
        raise RuntimeFailure("Invalid local container name or mount path.")
    model.integer(java_major, 99)
    heap = options.memory_mib - 512
    # Fixed executable and arguments. Only the newly materialized instance
    # is mounted; the private store, cache, credentials and Docker socket are
    # not. Network disabled by design: this is a startup smoke, not gameplay.
    return [
        "docker", "--context", "default", "run", "--rm", "-i", "--init",
        "--pull=never", "--name", name, "--label", f"{LABEL}={name}",
        "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--pids-limit", "256",
        "--memory", f"{options.memory_mib}m", "--memory-swap", f"{options.memory_mib}m",
        "--cpus", str(options.cpus), "--user", f"{options.uid}:{options.gid}",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m",
        "--mount", f"type=bind,source={stage},target=/instance",
        "--workdir", "/instance", "--entrypoint", "java", options.image,
        f"-Xms{min(heap, 512)}M", f"-Xmx{heap}M", "-jar", "server.jar", "nogui",
    ]


def _docker_env():
    # Keep Docker's normal local authentication/configuration mechanism, but
    # reject overrides that could send a bind mount to a remote daemon.
    env = os.environ.copy()
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        env.pop(key, None)
    return env


def _docker_output(arguments, *, combined=False):
    try:
        completed = subprocess.run(["docker", "--context", "default", *arguments],
                                   env=_docker_env(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT if combined else subprocess.DEVNULL,
                                   timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeFailure("Local Docker command was unavailable or timed out.") from None
    if completed.returncode != 0 or len(completed.stdout) > MAX_DOCKER_OUTPUT:
        raise RuntimeFailure("Local Docker command failed.")
    return completed.stdout


class Docker:
    """Small adapter, injectable for tests. No shell is ever invoked."""

    def preflight(self, options, java_major):
        context = _docker_output(["context", "inspect", "default", "--format", "{{json .Endpoints.docker.Host}}"])
        endpoint = revisions.decode(context)
        if not isinstance(endpoint, str) or not endpoint.startswith(("unix://", "npipe://")):
            raise RuntimeFailure("Only a local Unix socket or named pipe Docker endpoint is supported.")
        digests = revisions.decode(_docker_output(["image", "inspect", options.image,
                                                   "--format", "{{json .RepoDigests}}"]))
        if not isinstance(digests, list) or options.image not in digests:
            raise RuntimeFailure("The reviewed pinned runtime image is not available locally.")
        # Verify the actual JVM in the reviewed image with no mounts/network.
        version = _docker_output(["run", "--rm", "--pull=never", "--network", "none",
                                  "--read-only", "--cap-drop", "ALL",
                                  "--security-opt", "no-new-privileges",
                                  "--memory", "256m", "--pids-limit", "64",
                                  "--user", f"{options.uid}:{options.gid}",
                                  "--entrypoint", "java", options.image, "-version"], combined=True)
        if java_version(version) != java_major:
            raise RuntimeFailure("Local runtime image Java major does not match the pinned descriptor.")

    def start(self, command):
        try:
            return subprocess.Popen(command, env=_docker_env(), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    bufsize=0, shell=False)
        except OSError:
            raise RuntimeFailure("Could not start the isolated Paper process.") from None

    def container_absent(self, name):
        if not CONTAINER.fullmatch(name):
            raise RuntimeFailure("Invalid runtime identity.")
        # Listing rather than inspect failure distinguishes an unavailable
        # daemon from a successful observation that no matching container exists.
        output = _docker_output(["container", "ls", "-a", "--filter", f"name=^{name}$",
                                 "--format", "{{.Names}}"])
        return not output.strip()


def java_version(output):
    match = re.search(rb'(?:openjdk|java) version "([0-9]+)(?:\.([0-9]+))?[^"]*"', output)
    if not match:
        raise RuntimeFailure("Could not verify local image Java version.")
    first = int(match.group(1))
    return int(match.group(2)) if first == 1 and match.group(2) else first


def _readiness(stream, event):
    """Bounded rolling window. Discard output; do not expose private logs."""
    window = b""
    try:
        while True:
            data = stream.read(4096)
            if not data:
                return
            window = (window + data)[-8192:]
            # Observation only, not independent evidence that a world loaded.
            start = window.find(READY_FIRST)
            if start >= 0 and READY_SECOND in window[start:]:
                event.set()
    except OSError:
        return


def _create_local_settings(stage):
    # These are host-local, never accepted from the portable descriptor.
    # No public listener, no offline authentication mode, no RCON/query.
    properties = (
        "level-name=world\nserver-ip=127.0.0.1\nserver-port=25565\n"
        "online-mode=true\nwhite-list=true\nenforce-whitelist=true\n"
        "enable-rcon=false\nenable-query=false\nenable-command-block=false\n"
        "max-players=4\nmotd=TwoWeeksPhase isolated smoke\n"
    )
    for name, text in (("eula.txt", "eula=true\n"), ("server.properties", properties)):
        with (stage / name).open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())


def run_smoke(store, manifest_id, stage, approvals, approved_policy, options, *,
              accepted_eula=False, reviewed_image=False, backend=None, cancel=None):
    if accepted_eula is not True or reviewed_image is not True:
        raise RuntimeFailure("Explicit EULA acceptance and local runtime-image review are required.")
    options.validate()
    stage = Path(stage)
    rev = verify_stage(store, manifest_id, stage, approvals, approved_policy)
    if rev.descriptor.crossplay.enabled:
        # Bridge key provisioning and authenticated player mapping are not
        # implemented. Do not start cross-play configs as though they were safe.
        raise RuntimeFailure("Cross-play runtime launch requires the separate bridge identity integration.")
    backend = backend or Docker()
    backend.preflight(options, rev.descriptor.runtime.java_major)
    name = "twp-paper-" + secrets.token_hex(16)
    command = docker_command(stage, name, options, rev.descriptor.runtime.java_major)
    marker = marker_directory(stage)
    marker.mkdir(mode=0o700)
    receipt = {"schemaVersion": 1, "worldId": store.world_id, "manifestId": manifest_id,
               "containerName": name, "phase": "starting", "cleanStop": False,
               "readinessObserved": False, "gameplayVerified": False}

    def record():
        revisions.atomic_write(marker / "runtime.json", revisions.canonical(receipt))

    record()
    process = None
    reader = None
    ready = threading.Event()
    successful = False
    try:
        _create_local_settings(stage)
        process = backend.start(command)
        reader = threading.Thread(target=_readiness, args=(process.stdout, ready), daemon=True)
        reader.start()
        deadline = time.monotonic() + options.startup_seconds
        while process.poll() is None and not ready.is_set() and time.monotonic() < deadline:
            if cancel is not None and cancel.is_set():
                break
            ready.wait(.1)
        if ready.is_set() and process.poll() is None and not (cancel and cancel.is_set()):
            receipt["readinessObserved"] = True
            receipt["phase"] = "stopping"
            record()
            process.stdin.write(b"stop\n")
            process.stdin.flush()
            try:
                code = process.wait(timeout=options.shutdown_seconds)
            except subprocess.TimeoutExpired:
                raise RuntimeFailure("Graceful stop timed out; stage is retained for explicit recovery.") from None
            if code != 0 or not backend.container_absent(name):
                raise RuntimeFailure("Clean runtime exit could not be established.")
            receipt["cleanStop"] = True
            receipt["phase"] = "stopped"
            record()
            successful = True
        else:
            raise RuntimeFailure("Paper readiness was not observed; stage is retained for explicit recovery.")
    finally:
        if not successful:
            receipt["phase"] = "recovery-required"
            receipt["cleanStop"] = False
            record()
            # Best-effort graceful request only. Never force-remove an
            # unknown container or delete the working directory.
            if process is not None and process.poll() is None:
                try:
                    process.stdin.write(b"stop\n")
                    process.stdin.flush()
                    process.wait(timeout=options.shutdown_seconds)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        if process is not None:
            if process.stdin:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            # Do not close a stream while a possibly still-running reader
            # holds its lock; retain marker and let the operator recover.
            if reader is not None and process.poll() is not None:
                reader.join(timeout=2)
                if not reader.is_alive() and process.stdout:
                    process.stdout.close()
    # Persist a clean receipt outside the mounted instance. Never mark the
    # new game state as published; capture and local CAS are separate steps.
    return dict(receipt)


def capture_allowed(stage):
    """A marker may only permit capture after an observed clean stop.

    No automatic recovery or removal; a crashed/incomplete marker blocks
    publication from this working tree, even if the Docker CLI has exited.
    """
    if not has_pending_runtime(stage):
        return True
    marker = marker_directory(stage)
    if not stat.S_ISDIR(marker.lstat().st_mode):
        return False
    try:
        value = revisions.decode(revisions.read_bounded(marker / "runtime.json", 4096))
        return (value.get("schemaVersion") == 1 and value.get("phase") == "stopped"
                and value.get("cleanStop") is True and value.get("readinessObserved") is True)
    except (OSError, ValueError, RuntimeFailure, revisions.RevisionFailure, cache.CacheFailure, AttributeError):
        return False
