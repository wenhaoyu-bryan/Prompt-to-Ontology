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
    button.addEventListener("click", () => {
      showRecord(source.file + " · L" + source.line, note, source.record, source.url, words.sourceLink);
    });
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
  const product = document.createElement("small");
  product.textContent = item.current.product_name;
  name.append(id, product);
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
const languageLink = byId("language-switch");
const otherPage = new URL(languageLink.href);
function updateLanguageLink() {
  const url = new URL(otherPage);
  if (selected.id !== featured.id) url.searchParams.set("line", selected.id);
  if (policyMode === "draft") url.searchParams.set("policy", "draft");
  url.hash = location.hash;
  languageLink.href = url;
}
window.addEventListener("hashchange", updateLanguageLink);

function renderDecision() {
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

  const illustrated = featured[policyMode];
  byId("trail-policy-label").textContent = policyMode === "draft" ? words.draftPolicy : words.activePolicy;
  byId("trail-window").textContent = windowText(illustrated.policy.return_window_days);
  byId("trail-decision").textContent = words.statuses[illustrated.reason_code];
  updateLanguageLink();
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

renderDecision();
byId("policy-switch").hidden = false;
byId("decision-panel").hidden = false;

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
const webCommands = setupCode.textContent;
const webDetail = setupDetail.textContent;
const copyButton = byId("copy-commands");
const copyStatus = byId("copy-status");
const copyLabel = copyButton.textContent;
let copyTimer;

function renderSetup(mode) {
  setupTabs.forEach((tab) => tab.setAttribute("aria-pressed", String(tab.dataset.setup === mode)));
  if (mode === "agent") {
    setupCode.textContent = webCommands.replace(
      "docker compose up",
      "docker compose --profile mcp up",
    ) + "\ncodex mcp add retail-returns --url http://127.0.0.1:8767/mcp";
    setupDetail.textContent = format(words.agent_detail, { requested: featured.current.requested_at });
  } else {
    setupCode.textContent = webCommands;
    setupDetail.textContent = webDetail;
  }
  copyButton.textContent = copyLabel;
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
  copyButton.textContent = status;
  copyStatus.textContent = status;
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => {
    copyButton.textContent = copyLabel;
    copyStatus.textContent = "";
  }, 2200);
});
