"""Build the bilingual GitHub Pages site from the pilot and Retail Returns samples."""

import argparse
import csv
import json
from shlex import quote
import shutil
import subprocess
import sys
from datetime import datetime
from html import escape
from pathlib import Path
from string import Template

from pydantic import TypeAdapter

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
SAMPLE = ROOT / "sample-data" / "retail-returns"
sys.path.insert(0, str(ROOT / "backend"))

from retail_returns.service import (  # noqa: E402
    EVENTS,
    ORDER_LINES,
    ORDERS,
    POLICIES,
    Dataset,
    FulfillmentEvent,
    Order,
    OrderLine,
    PolicyVersion,
    UtcTimestamp,
    bind_returns,
    build_snapshot,
    policy_at_purchase,
    read_dataset,
)

REPOSITORY = "https://github.com/wenhaoyu-bryan/Prompt-to-Ontology"
SITE_URL = "https://wenhaoyu-bryan.github.io/Prompt-to-Ontology/"
DRAFT_POLICY = "RET-02"
DRAFT_DAYS = 21
FEATURED_LINE = "LINE-B"
ARCHIVE_IMAGES = ("build-preview.png", "review-queue.png", "query-evidence.png")
CSV_IDS = {ORDERS: "order_id", ORDER_LINES: "order_line_id", EVENTS: "event_id"}


def source_revision(ref: str) -> str:
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=ROOT,
        text=True,
    ).strip()
    inputs = [SAMPLE / name for name in (*CSV_IDS, POLICIES, "questions.json", "rules.json")]
    inputs.extend(ROOT / "backend" / "retail_returns" / name for name in ("service.py", "snapshots.py", "fields.py", "examples.py", "lookup.py"))
    inputs.extend(ROOT / "backend" / "p2o" / name for name in ("declarative.py", "execution.py", "rules.py", "storage.py"))
    inputs.extend(ROOT / "sample-data" / "project-records" / name for name in (
        "brief.md", "reassessment.md", "facts.jsonl", "relations.jsonl", "schema.json",
        "decisions.json", "rejected.json", "missing-review.json",
    ))
    inputs.extend(ROOT / "backend" / "p2o" / "ontology" / name for name in (
        "model.py", "store.py", "evidence.py", "evaluation.py", "declarations.py", "impact.py",
    ))
    for path in inputs:
        tracked = subprocess.check_output(
            ["git", "show", f"{revision}:{path.relative_to(ROOT).as_posix()}"], cwd=ROOT
        )
        if tracked != path.read_bytes():
            raise ValueError(f"{path.relative_to(ROOT)} differs from {ref}; update the source revision")
    return revision


def source_records(revision: str) -> dict:
    source_base = f"{REPOSITORY}/blob/{revision}/sample-data/retail-returns"
    records = {}

    def document(name: str, line: int, record: dict) -> dict:
        return {"file": name, "line": line, "url": f"{source_base}/{name}#L{line}", "record": record}

    for name, id_field in CSV_IDS.items():
        with (SAMPLE / name).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            records[name] = {
                record[id_field]: document(name, reader.line_num, record) for record in reader
            }

    policy_text = (SAMPLE / POLICIES).read_text(encoding="utf-8")
    records[POLICIES] = {}
    for policy in json.loads(policy_text)["versions"]:
        policy_id = policy["policy_id"]
        marker = '"policy_id": ' + json.dumps(policy_id)
        line = next(i for i, row in enumerate(policy_text.splitlines(), 1) if marker in row)
        records[POLICIES][policy_id] = document(POLICIES, line, policy)
    return records


def workspace_catalog(records: dict, dataset: Dataset) -> list:
    """Project the bundled sources into the four columns of the read-only graph."""
    columns = []
    for kind, model, filename, key in (
        ("policy", PolicyVersion, POLICIES, "policy_id"),
        ("order", Order, ORDERS, "order_id"),
        ("order_line", OrderLine, ORDER_LINES, "order_line_id"),
        ("event", FulfillmentEvent, EVENTS, "event_id"),
    ):
        fields = model.model_json_schema()["properties"]
        objects = []
        for identifier, source in records[filename].items():
            parent = None
            if kind == "order":
                order = dataset.orders[identifier]
                parent = policy_at_purchase(dataset.policies.versions, order.ordered_at).policy_id
            elif columns:
                parent = source["record"][columns[-1]["key"]]
            if columns and parent not in records[columns[-1]["file"]]:
                raise ValueError(f"Unresolved relationship for {identifier}")
            objects.append({"id": identifier, "parent": parent, "source": source})
        columns.append({
            "kind": kind,
            "key": key,
            "file": filename,
            "fields": {
                name: "enum" if "enum" in field else field.get("format", field["type"])
                for name, field in fields.items()
            },
            "objects": objects,
        })
    return columns


def demo_data(revision: str) -> dict:
    dataset = read_dataset(SAMPLE)
    snapshot = build_snapshot(dataset).provenance()
    policy = next(p for p in dataset.policies.versions if p.policy_id == DRAFT_POLICY)
    versions = [
        version.model_copy(update={"return_window_days": DRAFT_DAYS})
        if version.policy_id == policy.policy_id else version
        for version in dataset.policies.versions
    ]
    draft = dataset.model_copy(update={"policies": dataset.policies.model_copy(update={"versions": versions})})
    draft.validate_deadlines()
    check = bind_returns(dataset, snapshot)
    preview_check = bind_returns(draft, build_snapshot(draft).provenance())

    records = source_records(revision)
    questions = json.loads((SAMPLE / "questions.json").read_bytes())["questions"]
    cases = []
    utc_timestamp = TypeAdapter(UtcTimestamp)
    for question in questions:
        requested_at = utc_timestamp.validate_python(question["requested_at"])
        for line_id in question["order_line_ids"]:
            current = check(line_id, requested_at)
            preview = preview_check(line_id, requested_at)
            sources = {
                key: records[record["file"]][record["record_id"]]
                for key, record in current.evidence.model_dump().items()
                if record is not None
            }
            if current.evidence.delivery is None:
                shipment = next(
                    (event for event in dataset.events.values()
                     if event.order_line_id == line_id and event.event_type == "shipped"),
                    None,
                )
                if shipment:
                    sources["shipment"] = records[EVENTS][shipment.event_id]

            # A draft is evaluated in memory against the bundled snapshot. It has no app replay URL.
            preview_json = preview.model_dump(mode="json", exclude={"web_path", "snapshot_id"})
            preview_json["input_snapshot_id"] = current.snapshot_id
            cases.append({
                "id": line_id,
                "question": question["id"],
                "cli": f"--line {quote(line_id)} --at {quote(current.model_dump(mode='json')['requested_at'])}",
                "current": current.model_dump(mode="json", exclude={"web_path"}),
                "draft": preview_json,
                "sources": sources,
            })

    pilot = json.loads(subprocess.check_output([sys.executable, "-B", str(SITE / "pilot.py")], cwd=ROOT))
    pilot["source"] = f"{REPOSITORY}/blob/{revision}/sample-data/project-records/"
    return {
        "pilot": pilot,
        "featured": FEATURED_LINE,
        "policyId": policy.policy_id,
        "currentDays": policy.return_window_days,
        "draftDays": DRAFT_DAYS,
        "policyEffectiveFrom": policy.effective_from.isoformat(),
        "cases": cases,
        "catalog": workspace_catalog(records, dataset),
        "rules": json.loads((SAMPLE / "rules.json").read_bytes())["rules"],
        "workbenchImages": ARCHIVE_IMAGES,
    }


def render(output: Path, demo: dict, revision: str) -> None:
    markup = (SITE / "index.template.html").read_text(encoding="utf-8")
    artwork = (SITE / "flow.svg").read_text(encoding="utf-8")
    template = Template(markup.replace("$flow", artwork))
    effective = datetime.fromisoformat(demo["policyEffectiveFrom"])
    for lang, page, prefix, switch in (("en", "", "./", "./zh/"), ("zh-CN", "zh/", "../", "../")):
        translation = json.loads((SITE / "locales" / f"{lang}.json").read_bytes())
        interface = translation.pop("interface")
        current_label = interface["windows"]["current"].format(days=demo["currentDays"])
        draft_label = interface["windows"]["draft"].format(days=demo["draftDays"])
        policy_date = (
            effective.strftime("%b ") + str(effective.day)
            if lang == "en" else f"{effective.month} 月 {effective.day} 日"
        )
        translation["demo_heading"] = translation["demo_heading"].format(draft=demo["draftDays"])
        translation["demo_description"] = translation["demo_description"].format(
            date=policy_date, current=demo["currentDays"], draft=demo["draftDays"]
        )
        featured = next(item for item in demo["cases"] if item["id"] == demo["featured"])
        interface["web_detail"] = translation["web_detail"]
        interface["setup_heading"] = translation["setup_heading"]
        interface["setup_description"] = translation["setup_description"]
        template_values = {
            **translation,
            "lang": lang,
            "cli_query": featured["cli"],
            "pilot_at": demo["pilot"]["at"],
            "cli_detail": interface["cli_detail"].format(id=featured["id"], status=featured["current"]["status"]),
            "asset": f"{prefix}assets/",
            "switch": switch,
            "canonical": f"{SITE_URL}{page}",
            "site_url": SITE_URL,
            "repo": REPOSITORY,
            "source": f"{REPOSITORY}/tree/{revision}/sample-data/retail-returns",
            "engine": f"{REPOSITORY}/blob/{revision}/backend/retail_returns/service.py",
            "current_window": current_label,
            "draft_window": draft_label,
            "first_workbench_image": ARCHIVE_IMAGES[0],
        }
        data = json.dumps({"demo": demo, "interface": interface}, ensure_ascii=False, separators=(",", ":"))
        html = template.substitute(
            {key: escape(value, quote=True) for key, value in template_values.items()},
            payload=data.replace("<", r"\u003c"),
        )
        target = output / page / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")


def build(output: Path, ref: str) -> None:
    revision = source_revision(ref)
    render(output, demo_data(revision), revision)
    assets = output / "assets"
    assets.mkdir(exist_ok=True)
    for name in ("site.css", "site.js", "workspace.js", "pilot.js", "pilot.css"):
        shutil.copyfile(SITE / "assets" / name, assets / name)
    shutil.copyfile(ROOT / "frontend" / "public" / "brand" / "favicon.svg", assets / "brand.svg")
    for name in ARCHIVE_IMAGES:
        shutil.copyfile(ROOT / "media" / name, assets / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=SITE / "dist")
    parser.add_argument("--source-ref", default="HEAD", help="Published Git revision for the linked evidence")
    args = parser.parse_args()
    build(args.output, args.source_ref)
    print(f"Built English and Chinese pages in {args.output}")
