"""Private, self-contained HTML revision reports. No remote assets or tokens."""
from datetime import datetime, timezone
from html import escape
import base64
import hashlib
import os
from pathlib import Path

from . import model

STYLE = """
:root{color-scheme:dark;--bg:#101722;--panel:#192433;--border:#334155;--muted:#a9bacd;--fg:#edf3f9;--green:#73e5aa;--amber:#fbd389;--red:#fda4af}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 system-ui,sans-serif}
main{max-width:1120px;margin:auto;padding:28px 20px 48px}header{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;flex-wrap:wrap}
h1,h2,h3,p{margin:0}h1{font-size:clamp(25px,4vw,36px);line-height:1.2;overflow-wrap:anywhere}h2{font-size:20px;margin-bottom:12px}
h3{font-size:15px}.eyebrow{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#9bcaff}
.muted{color:var(--muted);font-size:13px}.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:20px;margin-top:18px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-top:14px}
.metric{background:var(--bg);border-radius:10px;padding:14px;min-width:0}.metric strong{display:block;font-size:26px;line-height:1.2;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
.added{color:var(--green)}.modified{color:var(--amber)}.removed{color:var(--red)}
.tag{border:1px solid var(--border);border-radius:30px;padding:5px 10px;color:var(--muted);font-size:12px;white-space:nowrap}
.notice{border-left:3px solid #e8b75b;padding:10px 12px;margin:12px 0;background:#302a22;color:#fde2ad;border-radius:4px}
.scroll{overflow:auto}table{border-collapse:collapse;width:100%;margin-top:12px;text-align:left}th,td{padding:10px;border-bottom:1px solid var(--border);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600}td{font-variant-numeric:tabular-nums}.id{font-family:ui-monospace,monospace;font-size:12px;overflow-wrap:anywhere;max-width:250px}
label{display:block;margin:12px 0 4px}input{width:100%;max-width:450px;background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:8px;padding:10px}
input:focus{outline:2px solid #9bcaff}summary{cursor:pointer;padding:7px 0;color:#9bcaff}footer{margin-top:22px;color:var(--muted);font-size:12px}
@media(max-width:520px){main{padding:16px 12px}.panel{padding:14px}th,td{padding:8px}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media print{:root{color-scheme:light;--bg:white;--panel:white;--fg:#111827;--muted:#475569;--border:#cbd5e1;--green:#166534;--amber:#92400e;--red:#991b1b}.panel{break-inside:avoid}input,label{display:none}.eyebrow{color:#1e40af}.notice{background:#fff7ed;color:#78350f}main{padding:0}}
"""
SCRIPT = """
(() => {
  const input = document.getElementById("revision-filter");
  const count = document.getElementById("visible-count");
  if (!input || !count) return;
  const rows = Array.from(document.querySelectorAll("#timeline tbody tr"));
  function update() {
    const query = input.value.trim().toLowerCase();
    let visible = 0;
    for (const row of rows) {
      const match = row.textContent.toLowerCase().includes(query);
      row.hidden = !match;
      if (match) visible += 1;
    }
    count.textContent = visible + " of " + rows.length + " retained revisions";
  }
  input.addEventListener("input", update);
  update();
})();
"""


def e(value):
    return escape(str(value), quote=True)


def byte_label(value):
    for unit, divisor in (("TiB", 2**40), ("GiB", 2**30), ("MiB", 2**20), ("KiB", 2**10)):
        if value >= divisor:
            return f"{value / divisor:.2f} {unit}"
    return f"{value:,} B"


def metric(label, number, detail, css=""):
    return (f'<div class="metric"><span class="muted">{e(label)}</span>'
            f'<strong class="{e(css)}">{e(number)}</strong>'
            f'<span class="muted">{e(detail)}</span></div>')


def _comparison_html(compare):
    if compare is None:
        return '<section class="panel"><h2>Revision changes</h2><p>No pair of retained revisions is available for comparison.</p></section>'
    totals = compare["totals"]
    add, remove, mod, same = (totals[k] for k in ("added", "removed", "modified", "unchanged"))
    cards = "".join((
        metric("Added", add["files"], byte_label(add["bytes"]), "added"),
        metric("Modified", mod["files"], f'{byte_label(mod["beforeBytes"])} → {byte_label(mod["afterBytes"])}', "modified"),
        metric("Removed", remove["files"], byte_label(remove["bytes"]), "removed"),
        metric("Unchanged", same["files"], byte_label(same["bytes"])),
    ))
    rows = []
    for key, label in model.CATEGORIES.items():
        if key not in compare["categories"]:
            continue
        c = compare["categories"][key]
        rows.append(f'<tr><td>{e(label)}</td><td>{c["added"]["files"]}</td>'
                    f'<td>{c["modified"]["files"]}</td><td>{c["removed"]["files"]}</td>'
                    f'<td>{c["unchanged"]["files"]}</td>'
                    f'<td>{e(byte_label(c["modified"]["afterBytes"] + c["added"]["bytes"]))}</td></tr>')
    category_table = ("<p class='muted'>No logical files in these revisions.</p>" if not rows else
        "<div class='scroll'><table><thead><tr><th>Category</th><th>Added</th><th>Modified</th>"
        "<th>Removed</th><th>Unchanged</th><th>New/changed logical size</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table></div>")
    return (f'<section class="panel"><h2>Revision changes</h2><p class="id">'
            f'{e(compare["beforeSnapshotId"])} → {e(compare["afterSnapshotId"])}</p>'
            f'<div class="grid">{cards}</div><h3 style="margin-top:18px">By category</h3>{category_table}'
            '<details><summary>What do these numbers mean?</summary><p class="muted">'
            'File hashes and logical sizes, not block edits, network traffic, compressed bytes, '
            'cache hits or verified plugin versions. Repacking identical files is not a change. '
            'Categories are directory-name heuristics. Removed files are counted separately.</p></details></section>')


def render(world, revisions, compare=None, *, demo=False, generated_at=None):
    # All caller-supplied strings are escaped; the only JavaScript is a
    # fixed local text filter authorized by its exact CSP hash.
    generated_at = generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    script_hash = base64.b64encode(hashlib.sha256(SCRIPT.encode("utf-8")).digest()).decode("ascii")
    csp = ("default-src 'none'; base-uri 'none'; form-action 'none'; "
           "style-src 'unsafe-inline'; script-src 'sha256-" + script_hash + "'")
    cards = "".join((
        metric("State at capture", world["status"].title(), "Not live"),
        metric("Members", world["memberCount"], "Authorized world"),
        metric("Players online", world["onlinePlayerCount"], "At capture"),
        metric("Retained revisions", len(revisions), world.get("minecraftVersion") or "Version unknown"),
    ))
    rows = []
    for rev in revisions:
        latest = '<span class="tag">Latest</span>' if rev["isLatest"] else ""
        selected = ""
        if compare and rev["snapshotId"] in (compare["beforeSnapshotId"], compare["afterSnapshotId"]):
            selected = '<span class="tag">Compared</span>'
        rows.append(
            f'<tr><td class="id">{e(rev["snapshotId"])} {latest} {selected}</td>'
            f'<td>{e(rev["createdAt"])}</td><td>{e(rev.get("minecraftVersion") or "Unknown")}</td>'
            f'<td>{rev["fileCount"]:,}</td><td>{e(byte_label(rev["totalSize"]))}</td></tr>')
    timeline = (f'<label for="revision-filter">Filter retained revisions</label>'
                '<input id="revision-filter" type="search" placeholder="Revision ID, date or version">'
                '<p class="muted" id="visible-count" aria-live="polite"></p>'
                '<div class="scroll"><table id="timeline"><thead><tr><th>Revision</th>'
                '<th>Created (UTC)</th><th>Minecraft</th><th>Files</th><th>Logical size</th>'
                '</tr></thead><tbody>' + "".join(rows) + "</tbody></table></div>") if rows else "<p>No retained revisions.</p>"
    banner = ("<p class='notice'>DEMO — synthetic example, not connected to any world.</p>" if demo else
              "<p class='notice'>Private offline report. Do not share without permission; "
              "access revocation cannot recall files already exported.</p>")
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f'<meta http-equiv="Content-Security-Policy" content="{e(csp)}">'
            f'<title>TwoWeeksPhase — {e(world["name"])}</title><style>{STYLE}</style></head>'
            f'<body><main><header><div><p class="eyebrow">TwoWeeksPhase Companion · Preview</p>'
            f'<h1>{e(world["name"])}</h1><p class="muted">Revision dashboard</p></div>'
            '<span class="tag">Read-only report</span></header>'
            f'{banner}<section class="panel"><h2>World overview</h2><div class="grid">{cards}</div></section>'
            f'{_comparison_html(compare)}<section class="panel"><h2>Timeline</h2>{timeline}</section>'
            f'<footer>Captured {e(generated_at)} · No live host control, remote requests, plugin execution '
            f'or mobile compatibility claim. Retention may remove older revisions.</footer></main>'
            f'<script>{SCRIPT}</script></body></html>')


def write_new(path, content):
    """Exclusive creation, no accidental overwrite, owner-only mode on POSIX."""
    path = Path(path)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                   "w", encoding="utf-8", newline="\n") as stream:
        stream.write(content)
