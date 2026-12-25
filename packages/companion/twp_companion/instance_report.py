"""Private combined view of local artifact, plugin-state and mobile evidence.

This is deliberately independent of the authenticated snapshot dashboard.
It does not assert that a local descriptor is published by the engine.
"""
from datetime import datetime, timezone

from . import instance, mobile, model, report, state

e = report.e


def _table(headers, rows, empty):
    if not rows:
        return f'<p class="muted">{e(empty)}</p>'
    head = "".join(f"<th>{e(value)}</th>" for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{e(value)}</td>" for value in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _section(title, contents):
    return f'<section class="panel"><h2>{e(title)}</h2>{contents}</section>'


def _artifact_rows(descriptor, plan):
    rows = {r["sha256"]: r for r in plan["artifacts"]}
    runtime = descriptor.runtime
    artifacts = [("Paper server", runtime.build, runtime.server, ())]
    artifacts.extend((p.id, p.version, p.artifact, p.depends_on) for p in descriptor.plugins)
    result = []
    for name, version, artifact, dependencies in artifacts:
        item = rows[artifact.sha256]
        result.append((name, version, report.byte_label(artifact.size), item["status"],
                       "Approved locally" if item["approved"] else "Needs approval",
                       ", ".join(dependencies) or "—"))
    return result


def _plugin_changes(value):
    rows = []
    for kind in ("added", "removed", "modified", "unchanged"):
        for plugin in value["plugins"][kind]:
            if kind == "modified":
                detail = f'{plugin["beforeVersion"]} → {plugin["afterVersion"]}'
                notes = []
                if plugin["artifactChanged"]:
                    notes.append("artifact")
                if plugin["dependencyChanged"]:
                    notes.append("dependencies")
                if plugin["metadataChanged"]:
                    notes.append("artifact metadata")
                rows.append((plugin["id"], kind.title(), detail, ", ".join(notes) or "version"))
            else:
                rows.append((plugin["id"], kind.title(), plugin["version"], "—"))
    caption = ("Runtime descriptor changed." if value["runtimeChanged"] else "Runtime descriptor unchanged.")
    if value["crossplayDeclarationChanged"]:
        caption += " Cross-play declaration changed."
    return (f'<p class="muted">{e(caption)}</p>' +
            _table(("Plugin", "Change", "Version", "Details"), rows, "No declared plugins in this pair."))


def _state_changes(value):
    totals = value["totals"]
    cards = "".join((
        report.metric("Added", totals["added"], report.byte_label(totals["addedBytes"]), "added"),
        report.metric("Modified", totals["modified"],
                      f'{report.byte_label(totals["modifiedBeforeBytes"])} → {report.byte_label(totals["modifiedAfterBytes"])}',
                      "modified"),
        report.metric("Removed", totals["removed"], report.byte_label(totals["removedBytes"]), "removed"),
        report.metric("Unchanged", totals["unchanged"], f'{totals["absentBoth"]} absent in both'),
    ))
    rows = [(name, counts["added"], counts["modified"], counts["removed"],
             counts["unchanged"], counts["absentBoth"])
            for name, counts in value["plugins"].items()]
    return (f'<p class="id">{e(value["beforeRevisionId"])} → {e(value["afterRevisionId"])}</p>'
            f'<div class="grid">{cards}</div>' +
            _table(("Plugin", "Added", "Modified", "Removed", "Unchanged", "Absent both"), rows,
                   "No paths selected in this local policy.") +
            '<p class="muted">Explicitly reviewed closed-file inventory only. '
            'No contents, raw paths, uploads or consistent database backup claim.</p>')


def _mobile_cells(value):
    missing = {(item["platform"], item["topology"]) for item in value["missing"]}
    failed = {(item["platform"], item["topology"]) for item in value["failed"]}
    pending = {(item["platform"], item["topology"]) for item in value["pending"]}
    names = {
        "java-pc": "Java PC", "bedrock-windows": "Bedrock Windows",
        "bedrock-android": "Bedrock Android", "bedrock-ios": "Bedrock iOS / iPadOS",
    }

    def status(platform, topology):
        key = (platform, topology)
        if key in missing:
            return "Not recorded"
        if key in failed:
            return "Failed"
        if key in pending:
            return "Incomplete"
        if topology in value["mixedPlaySessionMismatches"]:
            return "Mixed-session mismatch"
        return "Recorded pass"

    return [(names[platform], status(platform, "lan"), status(platform, "remote"))
            for platform in mobile.PLATFORMS]


def _mobile_html(value):
    if value is None:
        return ('<p class="muted">No matching test evidence selected. Java, Bedrock Windows, '
                'iOS and Android must be verified before a cross-play claim.</p>')
    title = ("Required checks recorded as passing" if value["recordedCrossplayChecksPass"]
             else "Cross-play acceptance incomplete")
    handoff = ("Handoff checks recorded as passing" if value["recordedHandoffChecksPass"]
               else "Handoff acceptance incomplete")
    return (f'<p class="notice">{e(title)}. Self-reported evidence, not independent verification.</p>'
            f'<p class="muted">{e(handoff)}. Source commit: {e(value["sourceCommit"])}</p>' +
            _table(("Required platform", "LAN", "Different network"), _mobile_cells(value), "") +
            '<p class="muted">Console compatibility is not claimed. A checked matrix is not a substitute '
            'for reproducible real gameplay and reviewer acceptance.</p>')


def assemble(descriptor, cache, approvals, *, before=None, state_before=None, state_after=None, evidence=None):
    """Validate all identities before combining independently supplied files."""
    plan = cache.plan(descriptor, approvals)
    changes = instance.compare_instances(before, descriptor) if before else None
    if (state_before is None) != (state_after is None):
        raise model.InvalidData("Provide both local state inventories or neither.")
    state_diff = None
    if state_before is not None:
        state_diff = state.compare(state_before, state_after)
        if (state_diff["worldId"] != descriptor.world_id
                or state_diff["afterRevisionId"] != descriptor.revision_id
                or (before is not None and state_diff["beforeRevisionId"] != before.revision_id)):
            raise model.InvalidData("State inventory revisions do not match the selected descriptors.")
    mobile_result = None
    if evidence is not None:
        mobile_result = mobile.evaluate(evidence)
        runtime = mobile_result["runtime"]
        plugins = {p.id: p for p in descriptor.plugins}
        cross = descriptor.crossplay
        if (not cross.enabled or runtime["minecraftVersion"] != descriptor.runtime.minecraft_version
                or runtime["paperBuild"] != descriptor.runtime.build
                or runtime["geyserVersion"] != plugins[cross.geyser_id].version
                or runtime["floodgateVersion"] != plugins[cross.floodgate_id].version):
            raise model.InvalidData("Mobile evidence does not match the declared runtime and bridge versions.")
    return {"descriptor": descriptor, "plan": plan, "changes": changes,
            "stateDiff": state_diff, "mobile": mobile_result}


def render(value, *, generated_at=None):
    descriptor = value["descriptor"]
    plan = value["plan"]
    generated_at = generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    cards = "".join((
        report.metric("Verified artifacts", f'{plan["verifiedArtifacts"]}/{plan["uniqueArtifacts"]}', "SHA-256 checked"),
        report.metric("Missing / invalid", plan["missingArtifacts"] + plan["invalidArtifacts"],
                      report.byte_label(plan["missingLogicalBytes"])),
        report.metric("Needs approval", plan["unapprovedArtifacts"], "Digest-specific local approval"),
        report.metric("Cache used", report.byte_label(plan["cacheUsedBytes"]),
                      f'Limit {report.byte_label(plan["cacheLimitBytes"])}'),
    ))
    artifact_table = _table(("Artifact", "Pinned version/build", "Size", "Cache", "Approval", "Dependencies"),
                            _artifact_rows(descriptor, plan), "No artifacts.")
    stage = "Artifacts may be staged in a fresh directory." if plan["canStage"] else "Artifact staging is blocked."
    overview = (f'<p class="id">{e(descriptor.world_id)} · {e(descriptor.revision_id)}</p>'
                f'<p>Paper {e(descriptor.runtime.minecraft_version)} · build {e(descriptor.runtime.build)} · '
                f'Java {descriptor.runtime.java_major}</p>'
                f'<p class="muted">Cross-play declaration: {"enabled" if descriptor.crossplay.enabled else "disabled"}. '
                'Declaration is not actual server configuration or gameplay evidence.</p>'
                f'<div class="grid">{cards}</div><p class="notice">{e(stage)} '
                'Launch is not enabled. World and plugin state are not materialized by staging.</p>'
                f'{artifact_table}')
    changes = (_plugin_changes(value["changes"]) if value["changes"] else
               '<p class="muted">No earlier descriptor selected.</p>')
    state_html = (_state_changes(value["stateDiff"]) if value["stateDiff"] else
                  '<p class="muted">No pair of reviewed state inventories selected.</p>')
    csp = "default-src 'none'; base-uri 'none'; form-action 'none'; style-src 'unsafe-inline'"
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f'<meta http-equiv="Content-Security-Policy" content="{e(csp)}">'
            f'<title>TwoWeeksPhase — Local instance dashboard</title><style>{report.STYLE}</style></head>'
            '<body><main><header><div><p class="eyebrow">TwoWeeksPhase Companion · local preview</p>'
            '<h1>Instance dashboard</h1><p class="muted">Pinned artifacts, reviewed plugin data and mobile evidence</p>'
            '</div><span class="tag">Offline · experimental</span></header>'
            '<p class="notice">Private report from operator-selected local files. '
            'Not a published engine revision, trusted plugin catalog or compatibility announcement.</p>'
            f'{_section("Instance and artifact cache", overview)}'
            f'{_section("Plugin descriptor changes", changes)}'
            f'{_section("Plugin configuration and data changes", state_html)}'
            f'{_section("Mobile cross-play acceptance", _mobile_html(value["mobile"]))}'
            f'<footer>Captured {e(generated_at)} · No uploads, execution, gameplay or remote assets.</footer></main></body></html>')
