"use strict";

const byId = (id) => document.getElementById(id);
const { demo, interface: words } = JSON.parse(byId("site-data").textContent);
const locale = document.documentElement.lang;
const query = new URLSearchParams(location.search);
const featured = demo.cases.find((item) => item.id === demo.featured);
let selected = demo.cases.find((item) => item.id === query.get("line")) || featured;
let policyMode = query.get("policy") === "draft" ? "draft" : "current";

const format = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key]);
const date = new Intl.DateTimeFormat(locale, {
  timeZone: "UTC",
  month: "short",
  day: "numeric",
});
const number = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 });
const timestamp = (value) => {
  const datetime = new Date(value);
  return date.format(datetime) + " · " + datetime.toISOString().slice(11, 16);
};
const windowText = (days) => format(words.days, { days });

const menu = byId("menu");
const nav = byId("navigation");
function showMenu(open) {
  menu.setAttribute("aria-expanded", String(open));
  nav.classList.toggle("expanded", open);
}
menu.addEventListener("click", () => showMenu(menu.getAttribute("aria-expanded") !== "true"));
document.addEventListener("click", event => {
  if (!menu.contains(event.target)) showMenu(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && nav.classList.contains("expanded")) {
    showMenu(false);
    menu.focus();
  }
});

const dialog = byId("record-dialog");
const recordLink = byId("record-link");
const evaluatorUrl = recordLink.href;

function showRecord(title, note, record, url, linkText) {
  byId("record-title").textContent = title;
  byId("record-note").textContent = note;
  byId("record-json").textContent = JSON.stringify(record, null, 2);
  recordLink.href = url;
  recordLink.textContent = linkText;
  dialog.showModal();
  dialog.scrollTop = 0;
}

function showSource(source, note = words.rawSource) {
  showRecord(source.file + " · L" + source.line, note, source.record, source.url, words.sourceLink);
}

const facts = byId("facts");
function addFact(label, value, source, recordId, note = words.rawSource) {
  const row = document.createElement("div");
  row.className = "fact";
  const term = document.createElement("dt");
  term.textContent = label;
  const detail = document.createElement("dd");
  const text = document.createElement("span");
  text.textContent = value;
  detail.append(text);
  if (source) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "source";
    button.textContent = recordId;
    button.setAttribute("aria-label", format(words.sourceAction, { field: label, id: recordId }));
    button.addEventListener("click", () => showSource(source, note));
    detail.append(button);
  }
  row.append(term, detail);
  facts.append(row);
}

const lines = demo.cases.map((item) => {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "line-option";
  const name = document.createElement("span");
  name.className = "line-name";
  const id = document.createElement("b");
  id.textContent = item.id;
  name.append(id);
  const status = document.createElement("span");
  button.append(name, status);
  button.addEventListener("click", () => {
    selected = item;
    renderDecision();
  });
  byId("line-options").append(button);
  return { item, button, status };
});

const windowButtons = Array.from(byId("policy-switch").querySelectorAll("button"));
const draftImpact = byId("draft-impact");
const changes = demo.cases.filter(item => item.current.status !== item.draft.status);
const changeList = new Intl.ListFormat(locale).format(changes.map(item =>
  format(words.draft_changes.line, {
    id: item.id, before: words.statuses[item.current.reason_code], after: words.statuses[item.draft.reason_code],
  })));
const draftImpactText = format(words.draft_changes[changes.length === 0 ? "none" : changes.length === 1 ? "one" : "many"], {
  count: changes.length, changes: changeList,
});
const languageLink = byId("language-switch");
const otherPage = new URL(languageLink.href);
const defaultScope = matchMedia("(max-width: 650px)").matches ? "path" : "all";
let setupMode = ["cli", "web", "agent", "claude"].includes(query.get("setup")) ? query.get("setup") : "pilot";
let currentView;
let graphScope;

function syncNavigation() {
  const page = new URL(location.href);
  for (const [key, value, initial] of [
    ["line", selected.id, featured.id],
    ["policy", policyMode, "current"],
    ["view", currentView, "graph"],
    ["scope", graphScope, defaultScope],
    ["setup", setupMode, "pilot"],
  ]) {
    if (value === initial) page.searchParams.delete(key);
    else page.searchParams.set(key, value);
  }
  if (page.href !== location.href) history.replaceState(null, "", page);
  otherPage.search = page.search;
  otherPage.hash = page.hash;
  languageLink.href = otherPage;
}

function chooseLine(id) {
  selected = demo.cases.find(item => item.id === id);
  renderDecision();
}

function compare(id) {
  chooseLine(id);
  location.hash = "demo";
  windowButtons.find(button => button.getAttribute("aria-pressed") === "true").focus({ preventScroll: true });
}

const workspace = createWorkspace({
  demo, words,
  initialView: query.get("view"),
  initialScope: query.get("scope") ?? defaultScope,
  onLine: chooseLine,
  onCompare: compare,
  onSource(source) {
    const draft = policyMode === "draft" && source.record.policy_id === demo.policyId;
    showSource(source, draft ? format(words.draftSource, { days: demo.draftDays }) : words.rawSource);
  },
  onChange(view, scope) {
    currentView = view;
    graphScope = scope;
    syncNavigation();
  },
});
// The original retail graph stays available from existing links and from each case.
const retail = byId("workbench");
retail.hidden = location.hash !== "#workbench" && !query.has("view") && !query.has("scope");
byId("see-graph").addEventListener("click", () => {
  retail.hidden = false;
  workspace.showView("graph");
});
window.addEventListener("hashchange", () => {
  if (location.hash === "#workbench" && retail.hidden) {
    retail.hidden = false;
    retail.scrollIntoView();
  }
  syncNavigation();
});

const maxWindow = Math.max(...demo.cases.flatMap(item =>
  [item.current.policy.return_window_days, item.draft.policy.return_window_days, item.current.elapsed_days]));
function updateTimeline(result) {
  const chart = byId("window-chart");
  chart.hidden = result.elapsed_days == null || result.reason_code === "final_sale";
  if (chart.hidden) return;
  const days = result.policy.return_window_days;
  chart.style.setProperty("--window", days / maxWindow * 100 + "%");
  chart.style.setProperty("--request", result.elapsed_days / maxWindow * 100 + "%");
  byId("start-day").textContent = format(words.due, { days });
  byId("end-day").textContent = format(words.elapsed, { day: number.format(result.elapsed_days) });
}

function renderDecision() {
  const impactText = policyMode === "draft" ? draftImpactText : "";
  if (draftImpact.textContent !== impactText) draftImpact.textContent = impactText;
  for (const button of windowButtons) {
    button.setAttribute("aria-pressed", String(policyMode === button.dataset.policy));
  }
  for (const { item, button, status } of lines) {
    const result = item[policyMode];
    status.textContent = words.statuses[result.reason_code];
    status.className = "decision-status " + result.status;
    button.setAttribute("aria-pressed", String(item === selected));
    button.setAttribute("aria-label", format(words.rowLabel, { id: item.id, status: status.textContent }));
  }

  const result = selected[policyMode];
  const source = selected.sources;
  const field = words.fields;
  const policy = result.policy;
  const usesDraft = policyMode === "draft" && policy.policy_id === demo.policyId;
  const policyNote = usesDraft
    ? format(words.draftSource, { days: policy.return_window_days })
    : words.rawSource;

  byId("result-title").textContent = selected.id + " / " + words.statuses[result.reason_code];
  byId("result-explanation").textContent = format(words.reasons[result.reason_code], {
    elapsed: number.format(result.elapsed_days),
    days: policy.return_window_days,
  });

  facts.replaceChildren();
  addFact(field.ordered, timestamp(result.ordered_at), source.order, result.order_id);
  addFact(field.policy, windowText(policy.return_window_days), source.policy,
    policy.policy_id + (usesDraft ? " · " + words.draftSuffix : ""), policyNote);
  addFact(field.delivered, result.delivered_at ? timestamp(result.delivered_at) : words.noDelivery,
    source.delivery, result.evidence.delivery?.record_id);
  if (source.shipment) {
    addFact(field.shipped, timestamp(source.shipment.record.event_at), source.shipment,
      source.shipment.record.event_id, words.shipmentSource);
  }
  addFact(field.finalSale, result.final_sale_at_purchase ? words.yes : words.no, source.order_line, selected.id);
  addFact(field.deadline, result.deadline_at ? timestamp(result.deadline_at) : "—");
  byId("request").textContent = field.requested + " · " + timestamp(result.requested_at) + " UTC";

  updateTimeline(result);
  workspace.update(selected, policyMode, byId("result-explanation").textContent);
  if (setupMode === "cli") renderSetup("cli");
  syncNavigation();
}

for (const button of windowButtons) {
  button.addEventListener("click", () => {
    policyMode = button.dataset.policy;
    renderDecision();
  });
}
byId("result-json").addEventListener("click", () => {
  const isDraft = policyMode === "draft";
  showRecord(
    selected.id + " / " + (isDraft ? words.draftResult : words.currentResult),
    isDraft ? words.draftResultNote : words.activeResultNote,
    selected[policyMode],
    evaluatorUrl,
    words.engineLink,
  );
});

byId("policy-controls").hidden = false;
byId("decision-panel").hidden = false;

byId("open-evidence").addEventListener("click", () => compare(selected.id));
byId("open-tour").addEventListener("click", () => byId("tour").showModal());
const steps = Array.from(byId("workbench-steps").querySelectorAll("button"));
const shot = byId("workbench-shot");
const stepNote = byId("step-note");
function renderWorkbench(index) {
  steps.forEach((button, position) => button.setAttribute("aria-pressed", String(position === index)));
  stepNote.textContent = words.steps[index].note;
  steps[index].children[1].append(stepNote);
  shot.src = shot.dataset.assets + demo.workbenchImages[index];
  shot.alt = words.steps[index].alt;
  byId("workbench-shot-link").href = shot.src;
}
for (const [index, button] of steps.entries()) {
  button.addEventListener("click", () => renderWorkbench(index));
}
renderWorkbench(0);

const setupTabs = Array.from(document.querySelectorAll("[data-setup]"));
const setupCode = byId("setup-code");
const setupDetail = byId("setup-detail");
const cliCommands = setupCode.textContent;
const pilotCommands = cliCommands.split("p2o check ")[0] + byId("pilot-commands").content.textContent;
const cliHeading = byId("start-heading").textContent;
const cliDescription = byId("start-description").textContent;
const webCommands = byId("web-commands").content.textContent;
const copyButton = byId("copy-commands");
const copyStatus = byId("copy-status");
const copyText = copyButton.querySelector("span");
const copyLabel = copyText.textContent;
let copyTimer;

function renderSetup(mode) {
  setupMode = mode;
  syncNavigation();
  setupTabs.forEach((tab) => tab.setAttribute("aria-pressed", String(tab.dataset.setup === mode)));
  const cli = mode === "cli";
  const pilot = mode === "pilot";
  byId("start-heading").textContent = pilot ? words.pilotHeading : cli ? cliHeading : words.setup_heading;
  byId("start-description").textContent = pilot ? words.pilotDescription : cli ? cliDescription : words.setup_description;
  byId("cli-guide").hidden = !cli;
  byId("pilot-guide").hidden = !pilot;
  byId("mcp-guide").hidden = cli || pilot;
  if (pilot) {
    setupCode.textContent = pilotCommands;
    setupDetail.textContent = words.pilotDetail;
  } else if (cli) {
    setupCode.textContent = cliCommands.replace(featured.cli, () => selected.cli);
    setupDetail.textContent = format(words.cli_detail, { id: selected.id, status: selected.current.status });
  } else if (mode !== "web") {
    const command = mode === "agent"
      ? "codex mcp add retail-returns --url http://127.0.0.1:8767/mcp"
      : "claude mcp add --transport http --scope local retail-returns http://127.0.0.1:8767/mcp";
    setupCode.textContent = webCommands.replace(
      "docker compose up",
      "docker compose --profile mcp up",
    ) + "\n" + command;
    setupDetail.textContent = format(words.agent_detail, { requested: featured.current.requested_at });
  } else {
    setupCode.textContent = webCommands;
    setupDetail.textContent = words.web_detail;
  }
  copyButton.querySelector("use").setAttribute("href", "#i-copy");
  copyText.textContent = copyLabel;
  copyStatus.textContent = "";
  setupCode.parentElement.scrollLeft = 0;
}

renderDecision();
if (setupMode !== "cli") renderSetup(setupMode);
for (const link of document.querySelectorAll("[data-start-pilot]")) {
  link.addEventListener("click", () => renderSetup("pilot"));
}
for (const link of document.querySelectorAll("[data-cli]")) {
  link.addEventListener("click", () => renderSetup("cli"));
}
for (const tab of setupTabs) {
  tab.addEventListener("click", () => renderSetup(tab.dataset.setup));
}
copyButton.addEventListener("click", async () => {
  let status = words.copied;
  try {
    await navigator.clipboard.writeText(setupCode.textContent);
  } catch {
    const range = document.createRange();
    range.selectNodeContents(setupCode);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    status = words.selected;
  }
  copyButton.querySelector("use").setAttribute("href", status === words.copied ? "#i-done" : "#i-copy");
  copyText.textContent = status;
  copyStatus.textContent = status;
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copyButton.querySelector("use").setAttribute("href", "#i-copy");
    copyText.textContent = copyLabel;
    copyStatus.textContent = "";
  }, 2200);
});

createPilot({ pilot: demo.pilot, labels: words.lab, syncNavigation, copied: words.copied });
