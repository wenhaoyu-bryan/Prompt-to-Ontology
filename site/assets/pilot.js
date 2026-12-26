/* Read-only projection of the public pilot snapshots. All outcomes come from p2o. */
"use strict";

function createPilot({ pilot, labels: t, syncNavigation, copied }) {
  const { snapshots, comparisons } = pilot;
  const names = ["original", "rejected", "missing-review"];
  const root = byId("lab");
  const content = byId("pilot-content");
  const fullscreen = byId("pilot-full");
  const detail = byId("pilot-detail");
  const body = byId("pilot-detail-body");
  const tabs = [...root.querySelectorAll("[data-panel]")];
  const expand = byId("expand-pilot");
  const ids = ["snapshot_id", "compare_to", "panel", "record", "side", "path"];
  const resultKey = id => names.find(key => snapshots[key].snapshot_id === id);
  let view, current, previous, path, selection, invalid;

  function el(tag, cls, ...children) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    node.append(...children);
    return node;
  }

  function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const use = document.createElementNS(ns, "use");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-" + name);
    svg.append(use);
    return svg;
  }

  function button(cls, handler, ...children) {
    const node = el("button", cls, ...children);
    node.type = "button";
    node.addEventListener("click", handler);
    return node;
  }

  function link(href, text) {
    const node = el("a", "text-link", text, icon("up"));
    node.href = href;
    node.target = "_blank";
    node.rel = "noopener";
    return node;
  }

  const short = key => snapshots[key].snapshot_id.slice(0, 8);
  const chip = status => el("span", "verdict " + status, icon(status === "passed" ? "done" : status), t.statuses[status]);
  const sourceURL = ref => pilot.source + ref.source + "#" + ref.locator;
  const recordIcon = { Project: "folder", Person: "user", Acceptance: "approve", Deliverable: "policy", Release: "box" };

  function restore() {
    const q = new URLSearchParams(location.search);
    current = q.has("snapshot_id") ? resultKey(q.get("snapshot_id")) : "rejected";
    previous = q.has("compare_to") ? resultKey(q.get("compare_to")) : (current === "original" ? "rejected" : "original");
    view = q.get("panel") || "graph";
    path = q.get("path") !== "all";
    const side = q.get("side") || "after";
    const id = q.get("record");
    const key = side === "before" ? previous : current;
    invalid = ids.some(k => q.getAll(k).length > 1) || !current || !previous ||
      !tabs.some(tab => tab.dataset.panel === view) ||
      (q.has("record") && !Object.hasOwn(snapshots[key].records, id)) ||
      (q.has("side") && (!id || side !== "before" || view !== "changes"));
    selection = null;
    render();
    if (!invalid && id) inspect(id, side);
  }

  function address(pinned = false) {
    const url = new URL(location.href);
    if (pinned) url.search = "";
    const q = url.searchParams;
    const keepPin = pinned || q.has("snapshot_id") || current !== "rejected" || view !== "graph" || selection;
    ids.forEach(k => q.delete(k));
    if (keepPin) q.set("snapshot_id", snapshots[current].snapshot_id);
    if (view !== "graph") q.set("panel", view);
    if (view === "changes" || previous !== "original" || current === "original") q.set("compare_to", snapshots[previous].snapshot_id);
    if (!path) q.set("path", "all");
    if (selection) {
      q.set("record", selection.id);
      if (selection.side === "before") q.set("side", "before");
    }
    if (pinned) url.hash = "playground";
    return url;
  }

  function sync() {
    if (invalid) return;
    const url = address();
    if (location.href !== url.href) history.replaceState(null, "", url);
    syncNavigation();
  }

  function close() {
    if (detail.open) detail.close();
    selection = null;
  }

  function navigate(next, key = current) {
    close();
    view = next;
    if (key !== current) previous = current;
    current = key;
    render();
    if (fullscreen.open) {
      fullscreen.scrollTop = 0;
    } else if (root.getBoundingClientRect().top < document.querySelector(".site-header").getBoundingClientRect().bottom) {
      root.scrollIntoView({ block: "start" });
    }
  }

  function modal(title, cls, ...children) {
    detail.className = "pilot-detail " + cls;
    byId("pilot-dialog-title").textContent = title;
    body.replaceChildren(...children);
    if (!detail.open) detail.showModal();
    detail.scrollTop = 0;
  }

  function showDirectory() {
    const entry = (name, meta, glyph, action) =>
      button("lab-entry", action, icon(glyph), el("strong", "", name), el("span", "", meta), icon("right"));
    function visit(target) {
      close();
      if (fullscreen.open) fullscreen.close();
      if (target === "demo") {
        location.hash = "demo";
        byId("demo").scrollIntoView();
      } else byId("open-tour").click();
    }
    modal(t.directory, "directory",
      entry("pilot", t.pilot, "agent", () => navigate("overview")),
      entry(t.returns, "RET-02", "sources", () => visit("demo")),
      entry(t.archive, t.old, "book", () => visit("archive")));
  }

  async function copy(node, value) {
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      const text = el("textarea", "manual-copy");
      text.readOnly = true;
      text.value = value;
      text.setAttribute("aria-label", t.manual);
      node.parentElement.append(text);
      text.select();
      text.addEventListener("blur", () => text.remove(), { once: true });
      return;
    }
    const notice = el("span", "copied", icon("done"), copied);
    notice.setAttribute("role", "status");
    (detail.open ? detail : fullscreen.open ? fullscreen : document.body).append(notice);
    setTimeout(() => notice.remove(), 1800);
  }

  function agentPrompt() {
    return t.task + "\n\n" + format(t.prompt, {
      before: snapshots[previous].snapshot_id, after: snapshots[current].snapshot_id, at: pilot.at,
    });
  }

  function showPrompt() {
    if (invalid) return;
    const text = agentPrompt();
    const stage = key => el("div", "", el("span", "", t.scenarios[key]),
      el("code", "", short(key)), chip(snapshots[key].result.status));
    modal(t.agent, "agent-prompt",
      el("h3", "", t.task), el("p", "", t.instructions),
      el("div", "prompt-pair", stage(previous), icon("arrow"), stage(current)),
      el("details", "", el("summary", "", t.showPrompt), el("pre", "", text)),
      button("button primary", e => copy(e.currentTarget, text), icon("copy"), t.copyPrompt));
  }

  function inspect(id, side = "after") {
    const key = side === "before" ? previous : current;
    const snapshot = snapshots[key];
    const row = snapshot.records[id];
    const ref = row.evidence[0];
    const title = row.type + " · " + row.id;
    const cite = ref.source + " · " + ref.locator;
    const fields = { ...row.properties };
    if (row.source_id) Object.assign(fields, { source_id: row.source_id, target_id: row.target_id });
    const list = el("dl", "lab-fields");
    for (const [field, value] of Object.entries(fields)) {
      list.append(el("dt", "", field), el("dd", "", String(value)));
    }
    const versions = el("details", "versions", el("summary", "", t.version + " · " + short(key)));
    for (const field of ["snapshot_id", "revision", "mapping_version", "evaluation_version"]) {
      versions.append(el("small", "", field), el("code", "", snapshot[field]));
    }
    versions.append(el("small", "", "SHA-256"), el("code", "", ref.sha256));
    selection = { id, side };
    sync();
    const reference = [title, sourceURL(ref), ref.excerpt, "pilot @ " + snapshot.snapshot_id].join("\n");
    const payload = { workspace: "pilot", snapshot_id: snapshot.snapshot_id, requested_at: pilot.at,
      mapping_version: snapshot.mapping_version, evaluation_version: snapshot.evaluation_version,
      decision: snapshot.decision_names[0], result: snapshot.result, record: row,
      source_url: sourceURL(ref), url: address(true).href };
    const context = JSON.stringify(payload, null, 2);
    const agent = el("details", "agent-data", el("summary", "", t.agentData), el("pre", "", context));
    modal(t.evidence, "drawer",
      el("div", "record-name", el("small", "", "pilot / " + (t.typeNames[row.type] || row.type)),
        el("h3", "", id), el("span", "verified", icon("done"), t.verified)),
      el("h4", "", t.source), link(sourceURL(ref), cite), el("blockquote", "", row.excerpt),
      el("h4", "", t.fields), list, versions, agent,
      el("div", "drawer-actions",
        button("button secondary", e => copy(e.currentTarget, reference), icon("link"), t.copyRef),
        button("button primary", e => copy(e.currentTarget, context), icon("agent"), t.copyAgent)),
      button("text-link", () => {
        if (id === "U2") path = false;
        navigate("graph", key);
        const target = byId("pilot-" + id);
        target.focus({ preventScroll: true });
        target.classList.add("traced");
        target.scrollIntoView({ block: "nearest" });
      }, t.see_graph, icon("arrow")));
  }

  function scenarioBar() {
    const choices = el("div", "lab-choices");
    choices.setAttribute("role", "group");
    choices.setAttribute("aria-label", t.snapshot);
    for (const key of names) {
      const control = button("", () => {
        if (key !== current) {
          navigate(view, key);
          byId("choose-" + key).focus({ preventScroll: true });
        }
      }, t.scenarios[key]);
      control.id = "choose-" + key;
      control.setAttribute("aria-pressed", String(current === key));
      choices.append(control);
    }
    return el("div", "lab-control", choices,
      el("span", "lab-pin", icon("clock"), short(current)),
      el("div", "compact-result", t.decision, chip(snapshots[current].result.status)));
  }

  function decision(snapshot) {
    const result = snapshot.result;
    const ruleIds = { has_owner: "U1", has_release: "V1", acceptance: "A1" };
    const checks = el("div", "lab-rules");
    const gap = result.gaps.length > 0;
    for (const [name, status] of Object.entries(result.rule_outcomes)) {
      const question = status === "unknown";
      const target = question ? result.gaps[0].at.id : ruleIds[name];
      const rule = button("lab-rule " + status, () => inspect(target),
        icon(status === "passed" ? "done" : status), question ? t.missing : t.ruleNames[name],
        el("code", "", target), icon("right"));
      rule.setAttribute("aria-label", [t.ruleNames[name], t.statuses[status], target].join(" · "));
      checks.append(rule);
    }
    return el("aside", "lab-decision",
      el("div", "outcome-heading", el("code", "", "delivery-ready"), chip(result.status)),
      el("h3", "", t.query), el("p", "", t.about[result.status]), checks,
      gap ? button("button secondary", () => navigate("changes"), t.snapshots, icon("arrow")) :
        button("button secondary", () => inspect("A1"), t.inspect, icon("arrow")));
  }

  // This diagram is laid out for the five typed objects involved in delivery-ready.
  // The sixth object is a meeting attendee with no assigned role.
  const resize = new ResizeObserver(() => drawEdges());

  function drawEdges() {
    const map = byId("pilot-map");
    if (!map) return;
    const svg = map.querySelector("svg.wires");
    const ns = svg.namespaceURI;
    svg.replaceChildren();
    const frame = map.getBoundingClientRect();
    const point = id => {
      const r = byId("pilot-" + id).getBoundingClientRect();
      return { x: r.x + r.width / 2 - frame.x, y: r.y + r.height / 2 - frame.y, w: r.width, h: r.height };
    };
    for (const label of map.querySelectorAll("[data-from]")) {
      const a = point(label.dataset.from);
      const b = point(label.dataset.to);
      const vertical = Math.abs(a.x - b.x) < 1;
      const sign = Math.sign(vertical ? b.y - a.y : b.x - a.x);
      const x1 = a.x + (vertical ? 0 : sign * a.w / 2);
      const y1 = a.y + (vertical ? sign * a.h / 2 : 0);
      const x2 = b.x - (vertical ? 0 : sign * b.w / 2);
      const y2 = b.y - (vertical ? sign * b.h / 2 : 0);
      const x = (x1 + x2) / 2;
      const y = (y1 + y2) / 2;
      const wire = document.createElementNS(ns, "path");
      wire.setAttribute("d", "M" + x1 + " " + y1 + "C" + x + " " + y1 + " " + x + " " + y2 + " " + x2 + " " + y2);
      svg.append(wire);
      if (label.classList.contains("broken")) wire.setAttribute("stroke-dasharray", "4 5");
      else {
        const arrow = document.createElementNS(ns, "path");
        arrow.setAttribute("d", "M-6 -4 0 0 -6 4");
        arrow.setAttribute("transform", "translate(" + x2 + " " + y2 + ") rotate(" + (vertical ? sign * 90 : sign < 0 ? 180 : 0) + ")");
        svg.append(arrow);
      }
      label.style.left = x + "px";
      label.style.top = y + "px";
    }
  }

  function diagram(snapshot) {
    const map = el("div", "pilot-map", document.createElementNS("http://www.w3.org/2000/svg", "svg"));
    map.id = "pilot-map";
    map.firstChild.classList.add("wires");
    map.firstChild.setAttribute("aria-hidden", "true");
    map.setAttribute("role", "group");
    map.setAttribute("aria-label", t.graph);
    const rows = snapshot.records;
    for (const id of ["P1", "U1", "D1", "V1", "A1", "U2"]) {
      if (path && id === "U2") continue;
      const { type, properties } = rows[id];
      let title = t.records[id] || properties.name || "v" + properties.version;
      if (id === "A1") title = t.scenarios[properties.approved ? "original" : "rejected"];
      const node = button("entity " + type, () => inspect(id),
        el("span", "node-icon", icon(recordIcon[type])),
        el("span", "node-body", el("small", "", t.typeNames[type] + " · " + id), el("strong", "", title)));
      node.id = "pilot-" + id;
      node.title = properties.name || properties.title || title;
      map.append(node);
    }
    for (const id of ["R1", "R2", "R3", "R4"]) {
      const relation = rows[id];
      const label = relation ? button("lab-edge", () => inspect(id), t.links[id]) :
        button("lab-edge broken", () => navigate("changes"), icon("unknown"), t.missing);
      label.id = "pilot-" + id;
      label.title = relation?.type || t.missingDetail;
      label.dataset.from = relation?.source_id ?? "A1";
      label.dataset.to = relation?.target_id ?? "V1";
      map.append(label);
    }
    const scope = button("scope-toggle", () => {
      path = !path;
      render();
      byId("path-mode").focus({ preventScroll: true });
    }, icon(path ? "objects" : "focus"), path ? t.all : t.path);
    scope.id = "path-mode";
    resize.observe(map);
    return el("div", "lab-canvas" + (path ? " focused" : ""),
      scenarioBar(), map,
      el("div", "lab-legend", scope, el("span", "", t.graphNote)));
  }

  function overview(snapshot) {
    const model = el("div", "overview-list", el("h3", "", t.model));
    const sources = el("div", "overview-list", el("h3", "", t.citations));
    const rows = Object.values(snapshot.records);
    const groups = new Map();
    for (const row of rows) {
      const file = row.evidence[0].source;
      if (!groups.has(file)) groups.set(file, []);
      groups.get(file).push(row);
      if (row.source_id) continue;
      const links = rows.filter(r => r.source_id === row.id).map(r => r.type + " → " + r.target_id);
      model.append(button("overview-row", () => inspect(row.id),
        icon(recordIcon[row.type]), el("span", "", el("strong", "", row.type + " · " + row.id),
          el("small", "", links.join(" · ") || row.properties.name || Object.keys(row.properties).join(" · "))), icon("right")));
    }
    for (const [file, records] of groups) {
      const group = el("details", "file-group", el("summary", "", file, el("small", "", String(records.length))));
      for (const row of records) {
        group.append(button("overview-row", () => inspect(row.id),
          el("code", "", row.evidence[0].locator), row.type + " · " + row.id, icon("right")));
      }
      sources.append(group);
    }
    sources.append(el("span", "verified", icon("done"), t.verified + " · " + rows.length + " / " + rows.length));
    const counts = format(t.counts, { types: snapshot.object_types, objects: snapshot.facts, links: snapshot.relations });
    return el("div", "lab-overview", scenarioBar(), el("p", "counts", counts),
      el("div", "overview-body", model, sources));
  }

  function changes() {
    const delta = comparisons[previous][current];
    function side(label, key, left) {
      const select = el("select");
      select.id = left ? "before-snapshot" : "after-snapshot";
      for (const k of names) select.add(new Option(t.scenarios[k] + " · " + short(k), k));
      select.value = key;
      select.addEventListener("change", () => {
        if (left) previous = select.value;
        else current = select.value;
        render();
        byId(select.id).focus({ preventScroll: true });
      });
      const result = snapshots[key].result;
      return el("div", "change-side", el("label", "", label, select), chip(result.status), el("p", "", t.about[result.status]));
    }
    const swap = button("swap", () => {
      [current, previous] = [previous, current];
      render();
      byId("swap").focus({ preventScroll: true });
    }, icon("swap"));
    swap.id = "swap";
    swap.setAttribute("aria-label", t.swap);
    swap.title = t.swap;
    const table = el("div", "diff-table");
    if (delta.edited_records.length) table.append(el("h4", "", t.edited + " · " + delta.changed_rules.join(", ")));
    for (const change of delta.edited_records) {
      const row = el("div", "diff-row", el("strong", "", change.type + " · " + change.id), el("span", "", t.edit[change.change]));
      for (const [key, position, label] of [[previous, "before", t.beforeEvidence], [current, "after", t.afterEvidence]]) {
        const record = snapshots[key].records[change.id];
        if (!record) {
          row.append(el("span", "missing-row", "—"));
          continue;
        }
        const value = change.id === "A1" ? "approved = " + record.properties.approved : record.evidence[0].source;
        row.append(button("inspect-side", () => inspect(change.id, position),
          el("code", "", value), el("span", "", label, icon("right"))));
      }
      table.append(row);
    }
    if (snapshots[current].result.gaps.length) table.append(el("p", "gap-reason", t.missingDetail));
    const command = "p2o ontology impact --workspace pilot --snapshot-id " + snapshots[previous].snapshot_id +
      " --compare-to " + snapshots[current].snapshot_id + " --at " + pilot.at + " --details --json";
    const cli = el("details", "diff-cli", el("summary", "", t.cli), el("p", "", t.cliNote),
      el("pre", "", command), button("text-link", showPrompt, icon("agent"), t.agentLink));
    return el("div", "lab-diff",
      el("div", "diff-heading", el("h3", "", t.changeTitle), el("code", "", "P1 · delivery-ready")),
      el("div", "comparison", side(t.before, previous, true), swap, side(t.after, current, false)),
      current === previous ? el("p", "", t.same) : table, cli);
  }

  function render() {
    resize.disconnect();
    for (const tab of tabs) {
      tab.disabled = invalid;
      tab.setAttribute("aria-pressed", String(tab.dataset.panel === view && !invalid));
    }
    byId("directory-btn").disabled = byId("share-pilot").disabled = byId("ask-agent").disabled = invalid;
    if (invalid) {
      const reset = button("text-link", () => {
        invalid = false;
        previous = "original";
        current = "rejected";
        path = true;
        navigate("graph");
      }, t.reset, icon("arrow"));
      content.replaceChildren(el("div", "snapshot-error", el("p", "", t.invalid), reset));
      return;
    }
    const snapshot = snapshots[current];
    if (view === "changes") content.replaceChildren(changes());
    else content.replaceChildren(view === "graph" ? diagram(snapshot) : overview(snapshot), decision(snapshot));
    byId("pilot-status").textContent = t.scenarios[current] + " · " + t.statuses[snapshot.result.status] + " · " + t.about[snapshot.result.status];
    sync();
  }

  function toggleSize(open) {
    expand.setAttribute("aria-label", open ? t.collapse : t.expand);
    expand.title = open ? t.collapse : t.expand;
    expand.replaceChildren(icon(open ? "close" : "expand"));
    if (open) {
      fullscreen.append(root);
      fullscreen.showModal();
    } else byId("playground").prepend(root);
    expand.focus({ preventScroll: true });
  }

  for (const tab of tabs) tab.addEventListener("click", () => navigate(tab.dataset.panel));
  byId("directory-btn").addEventListener("click", showDirectory);
  byId("ask-agent").addEventListener("click", showPrompt);
  byId("share-pilot").addEventListener("click", e => copy(e.currentTarget, address(true).href));
  expand.addEventListener("click", () => fullscreen.open ? fullscreen.close() : toggleSize(true));
  fullscreen.addEventListener("close", () => toggleSize(false));
  detail.addEventListener("close", () => {
    if (!detail.open && selection) {
      selection = null;
      sync();
    }
  });
  detail.addEventListener("click", event => {
    if (event.target !== detail) return;
    const rect = detail.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) detail.close();
  });
  for (const part of document.querySelectorAll("[data-flow]")) {
    part.addEventListener("click", e => {
      e.preventDefault();
      if (invalid) {
        byId("playground").scrollIntoView();
        return;
      }
      if (part.dataset.flow === "source") inspect("A1");
      else if (part.dataset.flow === "agent") showPrompt();
      else {
        navigate("graph");
        location.hash = "playground";
        byId("playground").scrollIntoView();
      }
    });
  }
  byId("playground").hidden = false;
  restore();
}
