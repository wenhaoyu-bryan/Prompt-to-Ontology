"use strict";

// A self-contained, read-only projection of the snapshot supplied by build.py.
function createWorkspace({ demo, words, initialView, initialScope, onLine, onSource, onCompare, onChange }) {
  const { catalog } = demo;
  const tabs = [...document.querySelectorAll("[data-view]")];
  const compactView = byId("mobile-view");
  const scopes = [...document.querySelectorAll("[data-scope]")];
  const views = { model, sources, objects, rules };
  const list = byId("records");
  const network = byId("network");
  const lineSelect = byId("active-line");
  const overview = byId("graph-body");
  const testLines = new Set(demo.cases.map(item => item.id));
  const icons = { policy: "policy", order: "invoice", order_line: "box", event: "truck" };
  const ns = "http://www.w3.org/2000/svg";
  let scope = initialScope === "path" ? "path" : "all";
  const firstView = tabs.some(tab => tab.dataset.view === initialView) ? initialView : "graph";
  let selectedCase;
  let filter = "order_line";
  const annotations = {};
  const nodes = [];
  const edges = [];

  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function icon(name) {
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("icon");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#i-" + name);
    svg.append(use);
    return svg;
  }

  function action(label, handler, className = "text-link") {
    const button = element("button", label, className);
    button.type = "button";
    button.addEventListener("click", handler);
    return button;
  }

  function point(column, index) {
    return { x: 125 + column * 250, y: 1000 * (index + 0.5) / catalog[column].objects.length };
  }

  function drawGraph() {
    const lines = document.createElementNS(ns, "svg");
    lines.setAttribute("viewBox", "0 0 1000 1000");
    lines.setAttribute("aria-hidden", "true");
    lines.setAttribute("preserveAspectRatio", "none");
    network.append(lines);
    catalog.forEach(({ kind, objects }, col) => {
      const group = element("div", null, "node-group");
      annotations[kind] = element("span", null, "annotation");
      group.append(element("div", words.types[kind], "column-name"), annotations[kind]);
      objects.forEach(({ id, parent, source }, row) => {
        const here = point(col, row);
        const isLine = kind === "order_line" && testLines.has(id);
        const button = action(id, () => {
          if (isLine && id !== selectedCase.id) onLine(id);
          else onSource(source);
        }, "node");
        button.prepend(icon(source.record.event_type === "delivered" ? "done" : icons[kind]));
        button.style.setProperty("--row", here.y / 10 + "%");
        button.setAttribute("aria-label", format(isLine ? words.choose : words.inspect, { id }));
        group.append(button);
        nodes.push({ button, kind, id, isLine });
        if (parent !== null) {
          const from = point(col - 1, catalog[col - 1].objects.findIndex(item => item.id === parent));
          const bend = (here.x + from.x) / 2;
          const path = document.createElementNS(ns, "path");
          path.setAttribute("vector-effect", "non-scaling-stroke");
          path.setAttribute("d", "M" + from.x + "," + from.y + " C" + bend + "," + from.y +
            " " + bend + "," + here.y + " " + here.x + "," + here.y);
          edges.push({ path, kind, id });
          lines.append(path);
        }
      });
      if (kind === "event") {
        group.append(element("span", words.missing, "missing-node"));
      }
      network.append(group);
    });
  }

  function updatePath() {
    // Drafts change the deadline only. Both scenarios cite the same input IDs.
    const decision = selectedCase.current;
    const cited = {
      policy: decision.policy.policy_id,
      order: decision.order_id,
      order_line: selectedCase.id,
      event: decision.evidence.delivery?.record_id,
    };
    for (const { button, kind, id, isLine } of nodes) {
      const active = cited[kind] === id;
      button.classList.toggle("on-path", active);
      if (isLine) {
        button.setAttribute("aria-pressed", String(active));
        button.setAttribute("aria-label", format(active ? words.inspect : words.choose, { id }));
      }
    }
    for (const { path, kind, id } of edges) {
      path.classList.toggle("on-path", cited[kind] === id);
    }
    network.classList.toggle("path-only", scope === "path");
    network.classList.toggle("incomplete", !cited.event);
    byId("network-meta").textContent = scope === "path"
      ? format(words.decisionPath, { id: selectedCase.id })
      : format(words.graphCounts, { count: nodes.length, links: edges.length });
    for (const toggle of scopes) toggle.setAttribute("aria-pressed", String(toggle.dataset.scope === scope));
  }

  function update(item, mode, explanation) {
    selectedCase = item;
    lineSelect.value = item.id;
    const decision = item[mode];
    const policy = decision.policy;
    const area = byId("summary-facts");
    const field = words.fields;
    const title = byId("summary-status");
    title.replaceChildren(icon(decision.status === "eligible" ? "done" : "clock"), words.statuses[decision.reason_code]);
    byId("summary-reason").textContent = explanation;
    const draft = mode === "draft" && policy.policy_id === demo.policyId;
    annotations.policy.textContent = windowText(policy.return_window_days) + (draft ? " · " + words.draftSuffix : "");
    annotations.order.textContent = timestamp(decision.ordered_at);
    annotations.order_line.textContent = decision.sku;
    annotations.event.textContent = decision.delivered_at ? timestamp(decision.delivered_at) : "";
    const info = [
      [field.policy, policy.policy_id + (draft ? " · " + words.draftSuffix : "")],
      [field.delivered, decision.delivered_at ? date.format(new Date(decision.delivered_at)) : words.noDelivery],
      [field.deadline, decision.deadline_at ? date.format(new Date(decision.deadline_at)) : "—"],
      [field.requested, date.format(new Date(decision.requested_at))],
    ];
    area.replaceChildren(...info.flatMap(([key, value]) => [element("dt", key), element("dd", value)]));
    updatePath();
  }

  function model() {
    list.append(element("p", words.modelHint));
    for (const { kind, key, fields } of catalog) {
      const group = element("details");
      const title = element("summary", words.types[kind]);
      title.append(element("code", key));
      group.append(title);
      const fieldList = element("dl", null, "fields");
      for (const [field, type] of Object.entries(fields)) {
        fieldList.append(element("dt", field), element("dd", field === key ? type + " · " + words.modelKey : type));
      }
      group.append(fieldList);
      list.append(group);
    }
  }

  function sources() {
    list.append(element("p", words.sourceHint));
    const table = element("table", null, "sources");
    const headings = table.createTHead().insertRow();
    for (const text of [words.file, words.type, words.count, words.modelKey]) headings.append(element("th", text));
    const body = table.createTBody();
    for (const { kind, key, file, objects: rows } of catalog) {
      const row = body.insertRow();
      const link = element("a", file, "text-link");
      link.href = rows[0].source.url.split("#")[0];
      link.target = "_blank";
      link.rel = "noopener";
      link.append(icon("up"));
      row.insertCell().append(link);
      row.insertCell().textContent = words.types[kind];
      row.insertCell().textContent = rows.length;
      row.insertCell().append(element("code", key));
    }
    list.append(table);
  }

  function objects() {
    list.append(element("p", words.objectHint));
    const filters = element("div", null, "object-types");
    const table = element("table", null, "objects");
    const headings = table.createTHead().insertRow();
    for (const text of [words.record, words.link, words.file, words.action]) headings.append(element("th", text));
    const body = table.createTBody();
    function show(kind) {
      filter = kind;
      const column = catalog.find(item => item.kind === filter);
      for (const choice of filters.children) choice.setAttribute("aria-pressed", String(choice.dataset.type === filter));
      body.replaceChildren();
      for (const { source, id, parent } of column.objects) {
        const row = body.insertRow();
        row.insertCell().append(action(id, () => onSource(source)));
        row.insertCell().textContent = parent ?? "—";
        row.insertCell().textContent = source.file;
        const cell = row.insertCell();
        if (filter === "order_line" && testLines.has(id)) {
          cell.append(action(words.showGraph, () => {
            showView("graph");
            onLine(id);
            lineSelect.focus({ preventScroll: true });
          }));
        } else {
          cell.append(action(words.viewSource, () => onSource(source)));
        }
      }
    }
    for (const { kind } of catalog) {
      const button = action(words.types[kind], () => show(kind), "choice");
      button.dataset.type = kind;
      filters.append(button);
    }
    show(filter);
    list.append(filters, table);
  }

  function rules() {
    list.append(element("p", words.rulesHint));
    const lang = locale === "zh-CN" ? "zh" : "en";
    for (const rule of demo.rules) {
      const item = element("div", null, "rule");
      const name = element("details");
      const title = element("summary", rule["title_" + lang]);
      name.append(title, element("p", rule["rationale_" + lang]));
      const tests = element("div");
      for (const sample of demo.cases.filter(entry => rule.question_ids.includes(entry.question))) {
        tests.append(action(sample.question + " · " + sample.id, () => onCompare(sample.id), "case"));
      }
      item.append(name, tests);
      list.append(item);
    }
  }

  function showView(view) {
    compactView.value = view;
    for (const tab of tabs) {
      const active = tab.dataset.view === view;
      tab.setAttribute("aria-pressed", String(active));
      if (active) byId("view-title").textContent = tab.textContent;
    }
    byId("graph-scope").hidden = overview.hidden = view !== "graph";
    list.hidden = !overview.hidden;
    list.replaceChildren();
    views[view]?.();
    list.scrollTop = 0;
    onChange(view, scope);
  }

  for (const tab of tabs) {
    compactView.add(new Option(tab.textContent, tab.dataset.view));
    tab.addEventListener("click", () => showView(tab.dataset.view));
  }
  compactView.addEventListener("change", () => showView(compactView.value));
  for (const toggle of scopes) {
    toggle.addEventListener("click", () => {
      scope = toggle.dataset.scope;
      updatePath();
      onChange("graph", scope);
    });
  }
  for (const entry of demo.cases) lineSelect.add(new Option(entry.id, entry.id));
  lineSelect.addEventListener("change", () => onLine(lineSelect.value));
  drawGraph();
  showView(firstView);
  byId("workbench").hidden = false;
  return { update, showView };
}
