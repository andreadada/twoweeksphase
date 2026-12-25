"""Explicit LAN gameplay pilot and fenced stop/capture/publish workflow.

The host binds a private IPv4 interface only. No router changes, tunnel,
public join advertisement, or automatic account mapping. A local operator
must review the executable artifacts, bridge configuration and whitelist.
"""
from dataclasses import dataclass
import ipaddress
import json
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time
import uuid

from . import api, instance, model, revisions, runtime

LAN_NETWORKS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
NAME = re.compile(r"[A-Za-z0-9_.+ -]{1,32}")


def private_address(value):
    try:
        addr = ipaddress.IPv4Address(value)
    except (ValueError, TypeError):
        raise runtime.RuntimeFailure("Use an explicit private IPv4 LAN interface.") from None
    if not any(addr in network for network in LAN_NETWORKS):
        raise runtime.RuntimeFailure("Only private IPv4 LAN interfaces are supported.")
    return str(addr)


def whitelist(raw):
    data = instance.exact(raw, {"schemaVersion", "players"})
    if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
        raise model.InvalidData("Invalid local whitelist version.")
    rows = model.array(data["players"])
    if not 1 <= len(rows) <= 16:
        raise model.InvalidData("A reviewed local whitelist of 1–16 accounts is required.")
    result, seen = [], set()
    for row in rows:
        item = instance.exact(row, {"uuid","name"})
        try:
            key = str(uuid.UUID(item["uuid"]))
        except (ValueError, TypeError, AttributeError):
            raise model.InvalidData("Invalid verified player UUID.") from None
        name = item["name"]
        if not isinstance(name,str) or not NAME.fullmatch(name) or key in seen or key != item["uuid"]:
            raise model.InvalidData("Invalid or duplicate whitelist entry.")
        seen.add(key)
        result.append({"uuid":key,"name":name})
    return result


@dataclass(frozen=True)
class LanOptions:
    address: str
    java_port: int = 25565
    bedrock_port: int = 19132
    play_seconds: int = 600

    def validate(self):
        private_address(self.address)
        for port in (self.java_port,self.bedrock_port):
            if type(port) is not int or not 1024 <= port <= 65535:
                raise runtime.RuntimeFailure("Invalid local game port.")
        if self.java_port == self.bedrock_port:
            raise runtime.RuntimeFailure("Java and Bedrock ports must differ.")
        if type(self.play_seconds) is not int or not 30 <= self.play_seconds <= 1800:
            raise runtime.RuntimeFailure("LAN pilot duration must be 30–1800 seconds.")
        return self


def bridge_config(revision, raw, opts):
    """Review upstream-generated config for the exact pinned plugin build.

    Accept JSON representation of the local generated YAML only. Do not fetch
    it from a revision, copy a Floodgate key, or guess a plugin config version.
    """
    if not revision.descriptor.crossplay.enabled:
        if raw is not None:
            raise model.InvalidData("Bridge configuration supplied for a Java-only revision.")
        return None
    bridge = revision.descriptor.crossplay
    if any(entry.plugin_id in {bridge.geyser_id,bridge.floodgate_id}
           for entry in revision.policy.plugins.entries):
        raise model.InvalidData("Geyser and Floodgate state must remain host-local in this pilot.")
    data = model.obj(raw)
    if ("java" in data) == ("remote" in data):
        raise model.InvalidData("Use the generated configuration for the exact Geyser build.")
    java = model.obj(data["java"] if "java" in data else data["remote"])
    if java.get("auth-type") != "floodgate":
        raise model.InvalidData("The local bridge must use Floodgate authentication.")
    bedrock = model.obj(data.get("bedrock"))
    if bedrock.get("port") != opts.bedrock_port or bedrock.get("clone-remote-port") is not False:
        raise model.InvalidData("Geyser port configuration must match the LAN pilot.")
    if bedrock.get("transport") not in (None,"nethernet","raknet"):
        raise model.InvalidData("Unsupported bridge transport for this pilot.")
    # Modern NetherNet requires built-in signaling and a reachable private
    # address when running in a container. No external signaling is configured.
    if bedrock.get("transport") == "nethernet":
        signaling = model.obj(data.get("signaling"))
        if signaling.get("mode") != "builtin":
            raise model.InvalidData("Only local built-in signaling is supported.")
    return data


def write_json_new(path, value):
    with path.open("x",encoding="utf-8") as stream:
        json.dump(value,stream,ensure_ascii=True,indent=2,allow_nan=False)
        stream.write("\n")


def prepare(stage, players, config, opts):
    # Local-only files; never part of the portable manifest.
    settings=("level-name=world\nserver-ip=\nserver-port=25565\n"
              "online-mode=true\nwhite-list=true\nenforce-whitelist=true\n"
              "enable-rcon=false\nenable-query=false\nenable-command-block=false\n"
              "max-players=16\nmotd=TwoWeeksPhase LAN pilot\n")
    for name,value in (("eula.txt","eula=true\n"),("server.properties",settings)):
        with (stage/name).open("x",encoding="utf-8") as stream:
            stream.write(value)
    write_json_new(stage/"whitelist.json",players)
    if config is not None:
        folder=stage/"plugins"/"Geyser-Spigot"
        folder.mkdir(mode=0o700)
        # JSON is a YAML-compatible serialization. The exact upstream build
        # must still be exercised with real clients before shipping.
        write_json_new(folder/"config.yml",config)


def command(stage, name, options, java_major, opts, crossplay):
    opts.validate()
    address=private_address(opts.address)
    args=runtime.docker_command(stage,name,options,java_major)
    args[args.index("--network")+1]="bridge"
    index=args.index("--workdir")
    ports=["--publish",f"{address}:{opts.java_port}:25565/tcp"]
    if crossplay:
        ports += ["--publish",f"{address}:{opts.bedrock_port}:{opts.bedrock_port}/udp",
                  "--publish",f"{address}:{opts.bedrock_port}:{opts.bedrock_port}/tcp"]
    args[index:index]=ports
    if crossplay:
        idx=args.index("-jar")
        args[idx:idx]=[f"-DgeyserUdpPort={opts.bedrock_port}",
                       "-DgeyserUdpAddress=0.0.0.0",
                       "-DgeyserSignalingMode=builtin",
                       f"-DgeyserAdvertiseAddresses={address}:{opts.bedrock_port}"]
    return args


def run(store, mid, stage, approvals, approved_policy, options, lan, players_raw, geyser_raw,
        *, accepted_eula=False, reviewed_image=False, reviewed_lan=False,
        lost=None, stop=None, backend=None, on_ready=None, on_stopping=None):
    if not (accepted_eula is True and reviewed_image is True and reviewed_lan is True):
        raise runtime.RuntimeFailure("Explicit local LAN, EULA, image and identity review are required.")
    options.validate()
    lan.validate()
    stage=Path(stage)
    rev=runtime.verify_stage(store,mid,stage,approvals,approved_policy)
    players=whitelist(players_raw)
    config=bridge_config(rev,geyser_raw,lan)
    backend=backend or runtime.Docker()
    backend.preflight(options,rev.descriptor.runtime.java_major)
    name="twp-paper-"+secrets.token_hex(16)
    args=command(stage,name,options,rev.descriptor.runtime.java_major,lan,config is not None)
    marker=runtime.marker_directory(stage)
    marker.mkdir(mode=0o700)
    receipt={"schemaVersion":1,"worldId":store.world_id,"manifestId":mid,
             "containerName":name,"phase":"starting","cleanStop":False,
             "readinessObserved":False,"gameplayVerified":False,"mode":"lan-pilot"}
    def record():
        revisions.atomic_write(marker/"runtime.json",revisions.canonical(receipt))
    record()
    ready=threading.Event()
    process=reader=None
    clean=False
    def check_lease():
        if lost is not None and lost.is_set():
            raise runtime.RuntimeFailure("Lease renewal failed; local play stopped and no revision published.")
    try:
        check_lease()
        prepare(stage,players,config,lan)
        process=backend.start(args)
        reader=threading.Thread(target=runtime._readiness,args=(process.stdout,ready),daemon=True)
        reader.start()
        deadline=time.monotonic()+options.startup_seconds
        while not ready.is_set() and process.poll() is None and time.monotonic()<deadline:
            check_lease()
            ready.wait(.1)
        check_lease()
        if not ready.is_set() or process.poll() is not None:
            raise runtime.RuntimeFailure("Paper readiness was not observed.")
        receipt["readinessObserved"]=True
        receipt["phase"]="playing"
        record()
        if on_ready is not None:
            on_ready()
        deadline=time.monotonic()+lan.play_seconds
        while time.monotonic()<deadline and process.poll() is None and not (stop and stop.is_set()):
            check_lease()
            time.sleep(.1)
        check_lease()
        if process.poll() is not None:
            raise runtime.RuntimeFailure("Paper ended before the requested clean stop.")
        if on_stopping is not None:
            on_stopping()
        receipt["phase"]="stopping"
        record()
        process.stdin.write(b"stop\n")
        process.stdin.flush()
        code=process.wait(timeout=options.shutdown_seconds)
        check_lease()
        if code!=0 or not backend.container_absent(name):
            raise runtime.RuntimeFailure("Clean Paper exit could not be established.")
        clean=True
        receipt["phase"]="stopped"
        receipt["cleanStop"]=True
        record()
        return dict(receipt)
    except subprocess.TimeoutExpired:
        raise runtime.RuntimeFailure("Paper shutdown timed out; manual recovery required.") from None
    finally:
        if on_stopping is not None:
            on_stopping()
        if not clean:
            receipt["phase"]="recovery-required"
            receipt["cleanStop"]=False
            record()
            if process is not None and process.poll() is None:
                try:
                    process.stdin.write(b"stop\n")
                    process.stdin.flush()
                    process.wait(timeout=options.shutdown_seconds)
                except (OSError,subprocess.TimeoutExpired):
                    pass
        if process is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
            if reader is not None and process.poll() is not None:
                reader.join(timeout=2)
                if not reader.is_alive():
                    process.stdout.close()


def handoff(client, store, mid, stage, approvals, approved_policy, options, lan, players, geyser,
            *, revision_id, review_after_stop, accepted_eula=False, reviewed_image=False,
            reviewed_lan=False, backend=None, stop=None, on_ready=None, share_lan=False):
    # Use one existing server-issued authority from before launch until the
    # candidate is committed; do not acquire a second lease at publication.
    rev=store.get(mid)
    revision_id=model.identifier(revision_id)
    if revision_id==rev.descriptor.revision_id or client.head(store.world_id)!=mid:
        raise api.ApiFailure("Remote head or next revision identity does not match.")
    if not (accepted_eula and reviewed_image and reviewed_lan):
        raise runtime.RuntimeFailure("Explicit LAN pilot approvals required.")
    options.validate()
    lan.validate()
    if stop is not None and stop.is_set():
        raise runtime.RuntimeFailure("Session cancelled before acquiring host authority.")
    authority=client.acquire(store.world_id)
    path=client.path(store.world_id)
    lost,finished=threading.Event(),threading.Event()
    playing=threading.Event()
    endpoint={"address":private_address(lan.address),"javaPort":lan.java_port,
              "bedrockPort":lan.bedrock_port if rev.descriptor.crossplay.enabled else None}
    def ready():
        playing.set()
        if on_ready is not None:
            on_ready()
    def renew():
        announced=False
        while not finished.is_set():
            try:
                result=client._request("POST",path+"/renew",value=authority)
                if result.get("phase")!="host-starting" or result.get("runtimeEpoch")!=authority["runtimeEpoch"]:
                    raise api.ApiFailure("Lease no longer current.")
            except Exception:
                lost.set()
                break
            if share_lan is True:
                visible=playing.is_set() and not (stop and stop.is_set())
                if visible or announced:
                    try:
                        client._request("POST",path+"/lan",value=dict(authority,endpoint=endpoint if visible else None))
                        announced=visible
                    except api.ApiFailure:
                        # Short server TTL expires an interrupted announcement.
                        pass
            if finished.wait(3):
                break
        if announced:
            try:
                client._request("POST",path+"/lan",value=dict(authority,endpoint=None))
            except api.ApiFailure:
                pass
    worker=threading.Thread(target=renew,daemon=True)
    worker.start()
    success=False
    result=None
    released=False
    try:
        if client.head(store.world_id)!=mid:
            raise api.ApiFailure("Remote head changed before launch.")
        run(store,mid,stage,approvals,approved_policy,options,lan,players,geyser,
            accepted_eula=accepted_eula,reviewed_image=reviewed_image,reviewed_lan=reviewed_lan,
            lost=lost,stop=stop,backend=backend,on_ready=ready,on_stopping=playing.clear)
        if lost.is_set() or review_after_stop() is not True:
            raise runtime.RuntimeFailure("Stopped state retained locally; no publication was authorized.")
        raw=rev.descriptor.as_dict()
        raw["parentRevisionId"]=rev.descriptor.revision_id
        raw["revisionId"]=revision_id
        desc=instance.Instance.parse(raw)
        captured=store.capture(stage,desc,rev.policy,mid,reviewed_offline=True)
        if lost.is_set():
            raise runtime.RuntimeFailure("Lease lost after capture; candidate retained locally.")
        result=client.push(store,captured["manifestId"],approved_policy=approved_policy,
                           confirmed=True,authority=authority)
        success=True
    finally:
        playing.clear()
        finished.set()
        worker.join(timeout=8)
        if success and not lost.is_set() and not worker.is_alive():
            # Only release after a confirmed clean stop and publication.
            try:
                client._request("POST",path+"/release",value=authority)
                released=True
            except api.ApiFailure:
                pass
    return dict(result, gameplayVerified=False, handoffPublished=True, leaseReleaseConfirmed=released)
