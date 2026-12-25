"""Explicit local commands for the experimental Companion."""
import argparse
import getpass
import json
import os
import sys
import warnings

from . import api, bridge, cache, demo, instance, instance_report, mobile, model, report, state, revisions, exchange, runtime, remote, artifact_fetch, lan, workspace


def print_json(data):
    print(json.dumps(data, indent=2, ensure_ascii=True))


def _api_parser(sub, name, description):
    parser = sub.add_parser(name, help=description)
    parser.add_argument("--api", required=True, help="Trusted engine HTTPS origin or literal loopback HTTP")
    return parser


def _world(parser):
    parser.add_argument("--world", required=True, help="Authorized world ID")


def _pair(parser, required=False):
    parser.add_argument("--before", required=required, help="Earlier or comparison-source snapshot ID")
    parser.add_argument("--after", required=required, help="Comparison-target snapshot ID")


def _cache_parser(sub, name, description):
    parser = sub.add_parser(name, help=description)
    parser.add_argument("--manifest", required=True, help="Local experimental Paper instance descriptor")
    parser.add_argument("--cache", required=True, help="Dedicated private artifact cache directory")
    parser.add_argument("--cache-limit", type=int, default=cache.DEFAULT_LIMIT, help="Maximum cache bytes")
    return parser


def _revision_parser(sub, name, description):
    parser = sub.add_parser(name, help=description)
    parser.add_argument("--store", required=True, help="Private per-world local revision store")
    parser.add_argument("--world", required=True)
    parser.add_argument("--store-limit", type=int, default=revisions.DEFAULT_STORE_LIMIT)
    return parser


def _manifest_id(parser):
    parser.add_argument("--manifest-id", required=True)


def _policy_digest(parser):
    parser.add_argument("--approved-policy", required=True, help="Locally reviewed policy digest")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m twp_companion",
        description="Read-only Companion dashboard and offline Paper artifact preparation preview.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    _api_parser(sub, "worlds", "List authorized worlds without identity or credential details")
    history = _api_parser(sub, "history", "List a world's retained snapshots")
    _world(history)
    compare = _api_parser(sub, "compare", "Compare two authorized snapshots")
    _world(compare)
    _pair(compare, required=True)
    dashboard = _api_parser(sub, "dashboard", "Create a private offline HTML revision report")
    _world(dashboard)
    _pair(dashboard)
    dashboard.add_argument("--output", required=True, help="New HTML file; never overwritten")
    serve = _api_parser(sub, "serve", "Open the interactive local read-only dashboard")
    serve.add_argument("--port", type=int, default=0, help="Loopback port; 0 chooses an available port")

    live_demo = sub.add_parser("serve-demo", help="Open the interactive dashboard with synthetic fixtures only")
    live_demo.add_argument("--port", type=int, default=0)
    example = sub.add_parser("demo", help="Generate an explicitly synthetic offline dashboard")
    example.add_argument("--output", required=True)
    plan = _cache_parser(sub, "instance-plan", "Inspect verified artifact availability and local approvals")
    plan.add_argument("--approvals", help="Local approval JSON; absent means nothing is approved")
    instance_dashboard = _cache_parser(sub, "instance-dashboard", "Create a private offline plugin/cache/state dashboard")
    instance_dashboard.add_argument("--approvals")
    instance_dashboard.add_argument("--before-manifest")
    instance_dashboard.add_argument("--state-before")
    instance_dashboard.add_argument("--state-after")
    instance_dashboard.add_argument("--mobile-evidence")
    instance_dashboard.add_argument("--output", required=True)
    fetch = _cache_parser(sub, "cache-fetch", "Fetch approved pinned artifacts from exact reviewed HTTPS sources")
    fetch.add_argument("--approvals", required=True)
    fetch.add_argument("--sources", required=True)
    fetch.add_argument("--confirm-reviewed-downloads", action="store_true")
    sub.add_parser("desktop", help="Open the local graphical dashboard launcher")
    add = _cache_parser(sub, "cache-add", "Verify and store an explicitly supplied local artifact")
    add.add_argument("--digest", required=True)
    add.add_argument("--file", required=True)
    stage = _cache_parser(sub, "instance-stage", "Stage approved cached JARs in a new directory without execution")
    stage.add_argument("--approvals", required=True)
    stage.add_argument("--destination", required=True)
    diff = sub.add_parser("instance-compare", help="Compare two local instance descriptors")
    diff.add_argument("--before", required=True)
    diff.add_argument("--after", required=True)
    inventory = sub.add_parser("state-inventory", help="Inventory explicitly reviewed offline plugin data")
    inventory.add_argument("--manifest", required=True)
    inventory.add_argument("--policy", required=True, help="Local exact-path allowlist, not a downloaded policy")
    inventory.add_argument("--instance-root", required=True)
    inventory.add_argument("--output", required=True)
    inventory.add_argument("--confirm-reviewed-offline", action="store_true")
    state_diff = sub.add_parser("state-compare", help="Compare two local inventories made with the same policy")
    state_diff.add_argument("--before", required=True)
    state_diff.add_argument("--after", required=True)
    capture = _revision_parser(sub, "revision-capture", "Capture a stopped Paper instance into immutable chunks")
    capture.add_argument("--manifest", required=True)
    capture.add_argument("--policy", required=True)
    capture.add_argument("--instance-root", required=True)
    capture.add_argument("--parent")
    capture.add_argument("--confirm-reviewed-offline", action="store_true")
    head = _revision_parser(sub, "revision-head", "Read the local published revision")
    publish = _revision_parser(sub, "revision-publish", "Compare-and-swap local HEAD")
    _manifest_id(publish)
    publish.add_argument("--expected-head", required=True, help="Expected digest or literal none")
    verify = _revision_parser(sub, "revision-verify", "Verify a complete portable revision")
    _manifest_id(verify)
    offer = _revision_parser(sub, "revision-offer", "Write canonical manifest for the receiving host")
    _manifest_id(offer)
    offer.add_argument("--output", required=True)
    need = _revision_parser(sub, "revision-request", "Request only missing verified objects")
    need.add_argument("--offer", required=True)
    _policy_digest(need)
    need.add_argument("--output", required=True)
    export = _revision_parser(sub, "revision-export", "Export an offline incremental exchange directory")
    _manifest_id(export)
    export.add_argument("--request", help="Receiver missing-object request; absent sends all objects")
    export.add_argument("--destination", required=True)
    imp = _revision_parser(sub, "revision-import", "Verify and import an offline exchange directory")
    imp.add_argument("--bundle", required=True)
    _policy_digest(imp)
    restore = _revision_parser(sub, "revision-stage", "Materialize a complete revision into a new working directory")
    _manifest_id(restore)
    _policy_digest(restore)
    restore.add_argument("--cache", required=True)
    restore.add_argument("--approvals", required=True)
    restore.add_argument("--destination", required=True)
    smoke = _revision_parser(sub, "runtime-smoke", "Run a reviewed Paper instance in a network-disabled local container")
    _manifest_id(smoke)
    _policy_digest(smoke)
    smoke.add_argument("--stage", required=True)
    smoke.add_argument("--approvals", required=True)
    smoke.add_argument("--image", required=True, help="Reviewed locally installed image pinned by registry digest")
    smoke.add_argument("--uid", type=int, default=os.getuid() if hasattr(os, "getuid") else 1000)
    smoke.add_argument("--gid", type=int, default=os.getgid() if hasattr(os, "getgid") else 1000)
    smoke.add_argument("--memory-mib", type=int, default=2048)
    smoke.add_argument("--cpus", type=int, default=2)
    smoke.add_argument("--startup-seconds", type=int, default=180)
    smoke.add_argument("--shutdown-seconds", type=int, default=60)
    smoke.add_argument("--accept-minecraft-eula", action="store_true")
    smoke.add_argument("--confirm-reviewed-image", action="store_true")
    lan_status = _api_parser(sub, "paper-lan-status", "Read current private LAN join hint")
    _world(lan_status)
    usage_paper = _api_parser(sub, "paper-usage", "Inspect bounded remote storage usage")
    _world(usage_paper)
    discard = _api_parser(sub, "paper-discard-unreferenced", "Discard abandoned remote uploads only")
    _world(discard)
    discard.add_argument("--expected-head",required=True)
    discard.add_argument("--confirm-discard",action="store_true")
    _api_parser(sub, "paper-worlds", "List experimental Paper workspaces")
    create = _api_parser(sub, "paper-create", "Create a separate Paper workspace")
    create.add_argument("--name", required=True)
    history_paper = _api_parser(sub, "paper-history", "List published Paper revisions")
    _world(history_paper)
    push = _revision_parser(sub, "paper-push", "Publish reviewed state to the opt-in transfer pilot")
    push.add_argument("--api", required=True)
    _manifest_id(push)
    _policy_digest(push)
    push.add_argument("--confirm-reviewed-transfer", action="store_true")
    recovery = _revision_parser(sub, "paper-recover-status", "Check whether an interrupted candidate was committed")
    recovery.add_argument("--api", required=True)
    _manifest_id(recovery)
    pull = _revision_parser(sub, "paper-pull", "Import a published revision without changing local HEAD")
    pull.add_argument("--api", required=True)
    pull.add_argument("--manifest-id")
    _policy_digest(pull)
    play = _revision_parser(sub, "paper-lan-handoff", "Play a bounded private LAN session, then review and publish its stopped state")
    play.add_argument("--api", required=True)
    _manifest_id(play)
    _policy_digest(play)
    play.add_argument("--stage", required=True)
    play.add_argument("--approvals", required=True)
    play.add_argument("--image", required=True)
    play.add_argument("--uid", type=int, default=os.getuid() if hasattr(os,"getuid") else 1000)
    play.add_argument("--gid", type=int, default=os.getgid() if hasattr(os,"getgid") else 1000)
    play.add_argument("--address", required=True)
    play.add_argument("--java-port", type=int, default=25565)
    play.add_argument("--bedrock-port", type=int, default=19132)
    play.add_argument("--play-seconds", type=int, default=600)
    play.add_argument("--whitelist", required=True)
    play.add_argument("--geyser-config")
    play.add_argument("--next-revision-id", required=True)
    play.add_argument("--accept-minecraft-eula", action="store_true")
    play.add_argument("--confirm-reviewed-image", action="store_true")
    play.add_argument("--confirm-reviewed-private-lan", action="store_true")
    play.add_argument("--share-lan-with-members",action="store_true")
    evidence = sub.add_parser("mobile-template", help="Create a not-run acceptance matrix for actual pinned client versions")
    evidence.add_argument("--commit", required=True)
    evidence.add_argument("--runtime", required=True)
    evidence.add_argument("--versions", required=True)
    evidence.add_argument("--output", required=True)
    check = sub.add_parser("mobile-check", help="Evaluate recorded Java/Bedrock mobile acceptance evidence")
    check.add_argument("--input", required=True)
    check.add_argument("--require-handoff", action="store_true")
    return parser


def _client(origin, client_type=api.Client):
    # No token argument, environment lookup, shell history, automatic access
    # to the mod's credential store or credential file. Require a real TTY.
    origin = api.origin(origin)
    if not sys.stdin.isatty():
        raise model.InvalidData("An interactive terminal is required for the session prompt.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("Authorized engine session token (hidden): ")
    except (getpass.GetPassWarning, EOFError):
        raise model.InvalidData("Secure interactive session input is unavailable.") from None
    return client_type(origin, token)


def execute_revision(args):
    store = revisions.Store(args.store, args.world, args.store_limit)
    command = args.command
    if command == "revision-capture":
        descriptor = instance.load_instance(args.manifest)
        policy = revisions.Policy.parse(instance.read_json(args.policy), descriptor)
        print_json(store.capture(args.instance_root, descriptor, policy, args.parent,
                                 reviewed_offline=args.confirm_reviewed_offline))
    elif command == "revision-head":
        print_json({"worldId": store.world_id, "manifestId": store.head(), "scope": "local"})
    elif command == "revision-publish":
        expected = None if args.expected_head == "none" else instance.digest(args.expected_head)
        print_json({"manifestId": store.publish(args.manifest_id, expected), "scope": "local"})
    elif command == "revision-verify":
        value = store.get(args.manifest_id)
        store.verify(value)
        print_json({"manifestId": value.manifest_id, "verifiedFiles": len(value.files),
                    "policyDigest": value.policy.digest, "scope": "local"})
    elif command == "revision-offer":
        print_json(exchange.offer(store, args.manifest_id, args.output))
    elif command == "revision-request":
        revision = exchange.manifest_from_file(args.offer, store.world_id)
        value = exchange.request(store, revision, args.approved_policy)
        report.write_new(args.output, json.dumps(value, indent=2) + "\n")
        print_json({"manifestId": revision.manifest_id, "missingObjects": len(value["missingObjects"])})
    elif command == "revision-export":
        missing = instance.read_json(args.request, limit=revisions.MAX_MANIFEST) if args.request else None
        print_json(exchange.export_bundle(store, args.manifest_id, args.destination, missing))
    elif command == "revision-import":
        print_json(exchange.import_bundle(store, args.bundle, args.approved_policy))
    elif command == "revision-stage":
        print_json(store.stage(args.manifest_id, cache.Cache(args.cache),
                               instance.load_approvals(args.approvals), args.approved_policy, args.destination))
    elif command == "runtime-smoke":
        options = runtime.Options(args.image, args.uid, args.gid, args.memory_mib,
                                  args.cpus, args.startup_seconds, args.shutdown_seconds)
        print_json(runtime.run_smoke(store, args.manifest_id, args.stage,
                                     instance.load_approvals(args.approvals), args.approved_policy,
                                     options, accepted_eula=args.accept_minecraft_eula,
                                     reviewed_image=args.confirm_reviewed_image))
    else:
        raise model.InvalidData("Unsupported revision command.")
    return 0


def execute(args):
    command = args.command
    if command in {"paper-worlds", "paper-create", "paper-history", "paper-push", "paper-pull", "paper-recover-status", "paper-usage", "paper-discard-unreferenced", "paper-lan-status"}:
        client = _client(args.api, remote.PaperClient)
        if command == "paper-worlds":
            print_json(client.paper_worlds())
        elif command == "paper-create":
            print_json(client.create(args.name))
        elif command == "paper-history":
            print_json(client.history(args.world))
        elif command == "paper-lan-status":
            print_json(workspace.lan_status(client,args.world))
        elif command == "paper-usage":
            print_json(client.usage(args.world))
        elif command == "paper-discard-unreferenced":
            print_json(client.discard_unreferenced(args.world,None if args.expected_head=="none" else args.expected_head,confirmed=args.confirm_discard))
        else:
            store = revisions.Store(args.store, args.world, args.store_limit)
            if command == "paper-recover-status":
                print_json(workspace.recover_status(client, store, args.manifest_id))
            elif command == "paper-push":
                print_json(client.push(store, args.manifest_id, approved_policy=args.approved_policy,
                                       confirmed=args.confirm_reviewed_transfer))
            else:
                print_json(client.pull(store, args.manifest_id, approved_policy=args.approved_policy))
        return 0
    if command.startswith("revision-") or command == "runtime-smoke":
        return execute_revision(args)
    if command == "paper-lan-handoff":
        client = _client(args.api, remote.PaperClient)
        client._timeout = 5
        store = revisions.Store(args.store,args.world,args.store_limit)
        result = lan.handoff(client,store,args.manifest_id,args.stage,instance.load_approvals(args.approvals),
            args.approved_policy,runtime.Options(args.image,args.uid,args.gid),
            lan.LanOptions(args.address,args.java_port,args.bedrock_port,args.play_seconds),
            instance.read_json(args.whitelist),instance.read_json(args.geyser_config) if args.geyser_config else None,
            revision_id=args.next_revision_id,
            review_after_stop=lambda: input("Stopped. Review all selected state locally. Type PUBLISH to confirm: ") == "PUBLISH",
            accepted_eula=args.accept_minecraft_eula,reviewed_image=args.confirm_reviewed_image,
            reviewed_lan=args.confirm_reviewed_private_lan,share_lan=args.share_lan_with_members,
            on_ready=lambda: print("Paper readiness observed. Private LAN session active for the selected duration.",flush=True))
        print_json(result)
        return 0
    if command == "desktop":
        from . import desktop
        return desktop.main()
    if command == "serve-demo":
        bridge.serve(demo.DemoClient(), args.port, demo=True)
        return 0
    if command == "demo":
        world, revisions, comparison = demo.sample()
        report.write_new(args.output, report.render(world, revisions, comparison, demo=True))
        print("Created synthetic dashboard. Open the new HTML file locally.")
        return 0
    if command in {"worlds", "history", "compare", "dashboard", "serve"}:
        # Validate IDs before prompting for credentials.
        if hasattr(args, "world"):
            model.identifier(args.world)
        if hasattr(args, "before"):
            if (args.before is None) != (args.after is None):
                raise model.InvalidData("Provide both revision identifiers or neither.")
            if args.before is not None:
                model.identifier(args.before)
                model.identifier(args.after)
        client = _client(args.api)
        if command == "worlds":
            print_json(client.worlds())
        elif command == "history":
            print_json(client.history(args.world))
        elif command == "compare":
            print_json(client.compare(args.world, args.before, args.after))
        elif command == "serve":
            bridge.serve(client, args.port)
        else:
            world = next((w for w in client.worlds() if w["id"] == args.world), None)
            if world is None:
                raise model.InvalidData("Selected world is not accessible.")
            revisions = client.history(args.world)
            pair = model.choose_pair(revisions, args.before, args.after)
            comparison = client.compare(args.world, *pair) if pair else None
            report.write_new(args.output, report.render(world, revisions, comparison))
            print("Created private offline dashboard. Open the new HTML file locally.")
        return 0
    if command == "mobile-template":
        value = mobile.template(args.commit, instance.read_json(args.runtime), instance.read_json(args.versions))
        report.write_new(args.output, json.dumps(value, indent=2) + "\n")
        print_json({"recordedPairs": 0, "requiredPairs": len(value["records"]), "verified": False})
        return 0
    if command == "mobile-check":
        value = mobile.evaluate(instance.read_json(args.input))
        print_json(value)
        ready = value["recordedHandoffChecksPass" if args.require_handoff else "recordedCrossplayChecksPass"]
        return 0 if ready else 3
    if command == "state-inventory":
        descriptor = instance.load_instance(args.manifest)
        policy = state.Policy.parse(instance.read_json(args.policy), descriptor)
        value = state.inventory(args.instance_root, descriptor, policy,
                                reviewed_offline=args.confirm_reviewed_offline)
        report.write_new(args.output, json.dumps(value, indent=2, ensure_ascii=True) + "\n")
        print_json({"entries": len(value["entries"]), "consistentBackupVerified": False})
        return 0
    if command == "state-compare":
        print_json(state.compare(instance.read_json(args.before, limit=4 * 1024 * 1024),
                                 instance.read_json(args.after, limit=4 * 1024 * 1024)))
        return 0
    if command == "instance-compare":
        print_json(instance.compare_instances(instance.load_instance(args.before),
                                              instance.load_instance(args.after)))
        return 0
    descriptor = instance.load_instance(args.manifest)
    local_cache = cache.Cache(args.cache, args.cache_limit)
    if command == "instance-dashboard":
        before = instance.load_instance(args.before_manifest) if args.before_manifest else None
        old_state = instance.read_json(args.state_before, limit=4 * 1024 * 1024) if args.state_before else None
        new_state = instance.read_json(args.state_after, limit=4 * 1024 * 1024) if args.state_after else None
        evidence = instance.read_json(args.mobile_evidence) if args.mobile_evidence else None
        value = instance_report.assemble(descriptor, local_cache, instance.load_approvals(args.approvals),
                                         before=before, state_before=old_state, state_after=new_state,
                                         evidence=evidence)
        report.write_new(args.output, instance_report.render(value))
        print("Created private offline instance dashboard.")
    elif command == "cache-fetch":
        print_json(artifact_fetch.fetch(descriptor, local_cache, instance.load_approvals(args.approvals),
                                       instance.read_json(args.sources), confirmed=args.confirm_reviewed_downloads))
    elif command == "cache-add":
        artifact = descriptor.artifacts().get(instance.digest(args.digest))
        if artifact is None:
            raise model.InvalidData("Digest not declared by this instance.")
        result = local_cache.add(args.file, artifact)
        print_json({"status": result, "sha256": artifact.sha256, "size": artifact.size})
    elif command == "instance-plan":
        print_json(local_cache.plan(descriptor, instance.load_approvals(args.approvals)))
    elif command == "instance-stage":
        receipt = local_cache.stage(descriptor, instance.load_approvals(args.approvals), args.destination)
        print_json({"stagedArtifactCount": receipt["stagedArtifactCount"],
                    "launchReady": False, "worldAndPluginStatePresent": False})
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return execute(args)
    except (api.ApiFailure, cache.CacheFailure, model.InvalidData, revisions.RevisionFailure, runtime.RuntimeFailure) as error:
        print("Companion: " + str(error), file=sys.stderr)
        return 2
    except (OSError, UnicodeError, RecursionError):
        print("Companion: local I/O or data error; no automatic recovery was attempted.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Companion: stopped.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
