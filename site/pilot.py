"""Compile the public pilot exercise in an isolated p2o process for GitHub Pages."""

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample-data" / "project-records"
sys.path.insert(0, str(ROOT / "backend"))

from p2o.ontology.evidence import source_reader, verified_excerpt  # noqa: E402
from p2o.ontology.model import Changes, Schema  # noqa: E402
from p2o.ontology.store import Ontology  # noqa: E402

AT = "2026-03-20T00:00:00Z"


def records(db, snapshot):
    view, data = db.population(snapshot)
    read = source_reader(SAMPLE)
    rows = {}
    for row in [*data.facts.values(), *data.relations.values()]:
        if row.id in rows:
            raise ValueError("The pilot diagram requires unique public record IDs")
        ref, = row.evidence
        if ref.source not in ("brief.md", "reassessment.md") or not ref.sha256:
            raise ValueError("Expected a pinned, public pilot citation")
        excerpt, _ = verified_excerpt(ref, read)
        rows[row.id] = {**row.data(), "excerpt": excerpt}
    return {**view.summary(), **view.provenance().model_dump(), "records": rows}


def compile_pilot():
    def rows(name):
        return [json.loads(line) for line in (SAMPLE / name).read_bytes().splitlines() if line.strip()]

    db = Ontology("pilot")
    db.create(Schema.model_validate_json((SAMPLE / "schema.json").read_bytes()))
    baseline = Changes.model_validate({
        "facts": rows("facts.jsonl"), "relations": rows("relations.jsonl"),
        **json.loads((SAMPLE / "decisions.json").read_bytes()),
    })
    base = db.apply(baseline, source_root=SAMPLE)
    snapshots = {"original": records(db, base["snapshot_id"])}
    # Both changes start from the approved brief. Neither inherits the other edit.
    for key in ("missing-review", "rejected"):
        change = Changes.model_validate_json((SAMPLE / f"{key}.json").read_bytes())
        preview = db.apply(change, dry_run=True, source_root=SAMPLE)
        result = db.apply(change, expected=base["revision"], candidate=preview["snapshot_id"], source_root=SAMPLE)
        snapshots[key] = records(db, result["snapshot_id"])
        if key == "missing-review":
            db.rollback(base["revision"], expected=result["revision"])

    comparisons = {}
    for left, before in snapshots.items():
        comparisons[left] = {}
        for right, after in snapshots.items():
            report = db.impact(None, snapshot_id=before["snapshot_id"], compare_to=after["snapshot_id"],
                               at=datetime.fromisoformat(AT), show="all")
            item, = report["items"]
            if item["decision"] != "delivery-ready" or item["subject_id"] != "P1":
                raise ValueError("Unexpected pilot decision")
            if left == right:
                # Gap states belong to a comparison. The inspector shows this snapshot alone.
                decision = item["after"]
                for gap in decision["gaps"]:
                    gap.pop("state", None)
                after["result"] = decision
            comparisons[left][right] = {k: item[k] for k in ("change", "changed_rules", "edited_records")}
    return {"at": AT, "snapshots": snapshots, "comparisons": comparisons}


if __name__ == "__main__":
    # Only this child process can see the disposable SQLite workspace.
    with TemporaryDirectory() as home:
        os.environ["P2O_HOME"] = str(Path(home).resolve())
        print(json.dumps(compile_pilot(), ensure_ascii=False))
