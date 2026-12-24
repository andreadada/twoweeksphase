"use strict";

(() => {
  // All remote strings enter the document through textContent. No HTML
  // interpolation, localStorage, token or remote resource is used.
  const $ = id => document.getElementById(id);
  const fields = {
    world: $("world-select"), refresh: $("refresh"), worldMessage: $("world-message"),
    worldMetrics: $("world-metrics"), before: $("before"), after: $("after"),
    compare: $("compare"), compareMessage: $("compare-message"), changeMetrics: $("change-metrics"),
    categorySection: $("category-section"), categoryRows: $("category-rows"),
    filter: $("filter"), historyRows: $("history-rows"), historyMessage: $("history-message"),
    previous: $("previous"), next: $("next"), pageStatus: $("page-status"),
  };
  const labels = {
    regions: "Regions and chunks", players: "Player data", datapacks: "Datapacks",
    configuration: "Configuration", worldData: "World data", plugins: "Plugin directories",
    other: "Other files",
  };
  const PAGE_SIZE = 30;
  let worlds = [];
  let revisions = [];
  let selectedWorld = null;
  let shownComparison = null;
  let page = 0;
  let worldRequest = 0;
  let compareRequest = 0;
  let refreshRequest = 0;
  let loading = false;
  let comparing = false;

  function element(tag, value, css = "") {
    const node = document.createElement(tag);
    if (css) node.className = css;
    if (value !== undefined) node.textContent = String(value);
    return node;
  }

  function message(node, value, isError = false) {
    node.textContent = value;
    node.classList.toggle("error", isError);
  }

  function bytes(value) {
    for (const [unit, scale] of [["TiB", 2 ** 40], ["GiB", 2 ** 30], ["MiB", 2 ** 20], ["KiB", 2 ** 10]]) {
      if (value >= scale) return (value / scale).toFixed(2) + " " + unit;
    }
    return value.toLocaleString() + " B";
  }

  function metric(label, number, detail, css = "") {
    const node = element("div", undefined, "metric");
    node.append(element("span", label, "muted"), element("strong", number, css),
      element("span", detail, "muted"));
    return node;
  }

  function route(...parts) {
    return "api/" + parts.map(encodeURIComponent).join("/");
  }

  async function get(path) {
    let response;
    try {
      response = await fetch(path, { method: "GET", cache: "no-store", credentials: "same-origin", redirect: "error" });
    } catch {
      throw new Error("Local Companion is unreachable. Check that the process is still running.");
    }
    if (!response.ok) {
      const known = {
        401: "Session expired. Restart Companion with an authorized session.",
        403: "Access denied. World membership may have changed.",
        404: "World or revision not found. Refresh retained history.",
        422: "Unsupported or invalid revision metadata.",
        429: "Backend comparison busy. Retry later.",
      };
      throw new Error(known[response.status] || "Backend request failed. Check the configured API.");
    }
    try {
      return await response.json();
    } catch {
      throw new Error("The local bridge returned an invalid response.");
    }
  }

  function option(value, label) {
    const node = element("option", label);
    node.value = value;
    return node;
  }

  function syncControls() {
    const ready = Boolean(selectedWorld) && revisions.length > 0 && !loading;
    fields.before.disabled = !ready;
    fields.after.disabled = !ready;
    fields.filter.disabled = !ready;
    fields.compare.disabled = !ready || comparing || !fields.before.value || !fields.after.value;
  }

  function resetComparison() {
    ++compareRequest;
    comparing = false;
    shownComparison = null;
    fields.changeMetrics.replaceChildren();
    fields.categoryRows.replaceChildren();
    fields.categorySection.hidden = true;
    message(fields.compareMessage, "");
    syncControls();
  }

  function resetHistory() {
    revisions = [];
    page = 0;
    fields.filter.value = "";
    fields.before.replaceChildren();
    fields.after.replaceChildren();
    resetComparison();
    renderHistory();
  }

  function renderWorld(world) {
    fields.worldMetrics.replaceChildren();
    if (!world) return;
    fields.worldMetrics.append(
      metric("State at refresh", world.status, "Not a live subscription"),
      metric("Members", world.memberCount, "Authorized world"),
      metric("Online players", world.onlinePlayerCount, "At refresh"),
      metric("Minecraft", world.minecraftVersion || "Unknown", "Latest snapshot version"),
    );
  }

  function renderHistory() {
    const query = fields.filter.value.trim().toLowerCase();
    const filtered = revisions.filter(row =>
      (row.snapshotId + " " + row.createdAt + " " + (row.minecraftVersion || "")).toLowerCase().includes(query));
    const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    page = Math.max(0, Math.min(page, pageCount - 1));
    const visible = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
    fields.historyRows.replaceChildren();
    for (const row of visible) {
      const tr = element("tr");
      const compared = shownComparison &&
        [shownComparison.beforeSnapshotId, shownComparison.afterSnapshotId].includes(row.snapshotId);
      if (compared) tr.classList.add("selected");
      const state = [row.isLatest ? "Latest" : "", compared ? "Compared" : ""].filter(Boolean).join(" · ") || "Retained";
      tr.append(element("td", row.snapshotId, "id"), element("td", row.createdAt),
        element("td", row.minecraftVersion || "Unknown"), element("td", row.fileCount.toLocaleString()),
        element("td", bytes(row.totalSize)), element("td", state));
      fields.historyRows.append(tr);
    }
    fields.pageStatus.textContent = filtered.length ? "Page " + (page + 1) + " of " + pageCount : "";
    fields.previous.disabled = page === 0;
    fields.next.disabled = page + 1 >= pageCount;
    if (!loading) message(fields.historyMessage, filtered.length + " of " + revisions.length + " retained revisions");
  }

  function populateComparisonSelectors(defaultPair) {
    for (const row of revisions) {
      const label = row.createdAt + " — " + row.snapshotId + (row.isLatest ? " (latest)" : "");
      fields.before.append(option(row.snapshotId, label));
      fields.after.append(option(row.snapshotId, label));
    }
    if (Array.isArray(defaultPair) && defaultPair.length === 2) {
      fields.before.value = defaultPair[0];
      fields.after.value = defaultPair[1];
    } else {
      fields.before.selectedIndex = -1;
      fields.after.selectedIndex = -1;
    }
  }

  async function loadWorld(id) {
    const request = ++worldRequest;
    selectedWorld = worlds.find(world => world.id === id) || null;
    loading = Boolean(selectedWorld);
    resetHistory();
    renderWorld(selectedWorld);
    syncControls();
    if (!selectedWorld) return;
    message(fields.historyMessage, "Loading retained history…");
    try {
      const result = await get(route("worlds", id, "history"));
      if (request !== worldRequest) return;
      if (result.worldId !== id || !Array.isArray(result.revisions)) throw new Error("Unexpected world history.");
      revisions = result.revisions;
      populateComparisonSelectors(result.defaultComparison);
      loading = false;
      renderHistory();
      syncControls();
      if (result.defaultComparison) await compare();
      else message(fields.compareMessage, "Select a retained revision pair when available.");
    } catch (error) {
      if (request !== worldRequest) return;
      loading = false;
      resetHistory();
      message(fields.historyMessage, error.message, true);
      syncControls();
    }
  }

  async function refresh() {
    const request = ++refreshRequest;
    ++worldRequest;
    const previous = selectedWorld?.id;
    selectedWorld = null;
    loading = true;
    resetHistory();
    renderWorld(null);
    fields.world.disabled = true;
    fields.refresh.disabled = true;
    fields.world.replaceChildren(option("", "Loading…"));
    message(fields.worldMessage, "Checking authorized worlds…");
    try {
      const result = await get(route("worlds"));
      if (request !== refreshRequest) return;
      if (!Array.isArray(result.worlds)) throw new Error("Unexpected world list.");
      worlds = result.worlds;
      fields.world.replaceChildren();
      for (const world of worlds) fields.world.append(option(world.id, world.name));
      fields.world.disabled = !worlds.length;
      message(fields.worldMessage, worlds.length + " authorized world(s)");
      if (!worlds.length) {
        fields.world.append(option("", "No accessible worlds"));
        loading = false;
        renderHistory();
        return;
      }
      fields.world.value = worlds.some(world => world.id === previous) ? previous : worlds[0].id;
      await loadWorld(fields.world.value);
    } catch (error) {
      if (request !== refreshRequest) return;
      worlds = [];
      loading = false;
      fields.world.replaceChildren(option("", "Unavailable"));
      message(fields.worldMessage, error.message, true);
      renderHistory();
    } finally {
      if (request === refreshRequest) fields.refresh.disabled = false;
      syncControls();
    }
  }

  function renderComparison(value) {
    const { added, removed, modified, unchanged } = value.totals;
    fields.changeMetrics.replaceChildren(
      metric("Added", added.files, bytes(added.bytes), "added"),
      metric("Modified", modified.files, bytes(modified.beforeBytes) + " → " + bytes(modified.afterBytes), "modified"),
      metric("Removed", removed.files, bytes(removed.bytes), "removed"),
      metric("Unchanged", unchanged.files, bytes(unchanged.bytes)),
    );
    fields.categoryRows.replaceChildren();
    for (const [key, label] of Object.entries(labels)) {
      if (!(key in value.categories)) continue;
      const row = value.categories[key];
      const tr = element("tr");
      tr.append(element("td", label), element("td", row.added.files), element("td", row.modified.files),
        element("td", row.removed.files), element("td", row.unchanged.files),
        element("td", bytes(row.added.bytes + row.modified.afterBytes)));
      fields.categoryRows.append(tr);
    }
    fields.categorySection.hidden = !fields.categoryRows.childElementCount;
    shownComparison = value;
    message(fields.compareMessage, "Compared " + value.beforeSnapshotId + " → " + value.afterSnapshotId);
    renderHistory();
  }

  async function compare() {
    if (!selectedWorld || !fields.before.value || !fields.after.value || loading) return;
    resetComparison();
    const request = ++compareRequest;
    const id = selectedWorld.id;
    const before = fields.before.value;
    const after = fields.after.value;
    comparing = true;
    syncControls();
    message(fields.compareMessage, "Comparing logical file metadata…");
    try {
      const value = await get(route("worlds", id, "compare", before, after));
      if (request !== compareRequest) return;
      if (value.worldId !== id || value.beforeSnapshotId !== before || value.afterSnapshotId !== after)
        throw new Error("Comparison identity mismatch.");
      renderComparison(value);
    } catch (error) {
      if (request !== compareRequest) return;
      message(fields.compareMessage, error.message, true);
    } finally {
      if (request === compareRequest) {
        comparing = false;
        syncControls();
      }
    }
  }

  fields.world.addEventListener("change", () => loadWorld(fields.world.value));
  fields.refresh.addEventListener("click", refresh);
  fields.compare.addEventListener("click", compare);
  for (const node of [fields.before, fields.after]) {
    node.addEventListener("change", () => {
      resetComparison();
      message(fields.compareMessage, "Selection changed. Choose Compare to refresh.");
      renderHistory();
    });
  }
  fields.filter.addEventListener("input", () => { page = 0; renderHistory(); });
  fields.previous.addEventListener("click", () => { page -= 1; renderHistory(); });
  fields.next.addEventListener("click", () => { page += 1; renderHistory(); });
  refresh();
})();
