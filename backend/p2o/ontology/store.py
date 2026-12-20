"""Immutable, indexed SQLite rows under the same local revision protocol as decision packages."""

from dataclasses import dataclass
from hashlib import sha256
from itertools import chain, islice
import json

from ..execution import SnapshotProvenance, SnapshotRequestError, SubjectNotFoundError
from ..packages import Manifest, PackageMaterial
from ..storage import SnapshotRecord, SnapshotStore
from ..workspace import Revision, Workspace, WorkspaceError
from . import repair_log, rule_history
from .declarations import Definition
from .evaluation import Evaluator, Query, VERSION
from .evidence import verify_sources
from .impact import compare
from .model import Changes, Fact, Population, Relation, Schema, canonical


MAPPING = "p2o.ontology.v1"
MATERIAL = PackageMaterial(manifest=Manifest(
    format="p2o.package.v1", name="ontology", version="1.0.0", capability="records",
    mapping_version=MAPPING, evaluation_version="validation-v1",
))


def _tables(db):
    # Avoid executescript, which commits the current transaction.
    db.execute("""CREATE TABLE ontology_facts (
        snapshot TEXT NOT NULL REFERENCES snapshots(snapshot_id),
        kind TEXT NOT NULL, id TEXT NOT NULL, properties TEXT NOT NULL, evidence TEXT NOT NULL,
        PRIMARY KEY(snapshot, kind, id)
    ) WITHOUT ROWID""")
    db.execute("""CREATE TABLE ontology_relations (
        snapshot TEXT NOT NULL REFERENCES snapshots(snapshot_id),
        kind TEXT NOT NULL, id TEXT NOT NULL, properties TEXT NOT NULL, evidence TEXT NOT NULL,
        source_type TEXT NOT NULL, source_id TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT NOT NULL,
        PRIMARY KEY(snapshot, kind, id),
        FOREIGN KEY(snapshot, source_type, source_id) REFERENCES ontology_facts(snapshot, kind, id),
        FOREIGN KEY(snapshot, target_type, target_id) REFERENCES ontology_facts(snapshot, kind, id)
    ) WITHOUT ROWID""")
    for side in ("source", "target"):
        db.execute(f"CREATE INDEX ontology_{side} ON ontology_relations(snapshot, {side}_id, {side}_type, kind)")


def _snapshot(data: Population) -> SnapshotRecord:
    digest = sha256()
    for label, records in (("facts", data.facts), ("relations", data.relations)):
        digest.update(label.encode())
        for key in sorted(records):
            digest.update(canonical(records[key].data()).encode())
            digest.update(b"\n")
    info = {
        "schema": data.schema.data(), "facts": len(data.facts), "relations": len(data.relations),
        "records_sha256": digest.hexdigest(),
    }
    # Omitting an empty collection preserves all pre-decision snapshot IDs.
    if data.decisions:
        info["decisions"] = [data.decisions[name].model_dump(exclude_defaults=True)
                             for name in sorted(data.decisions)]
    return SnapshotRecord.build(MAPPING, canonical(info))


def _save(db, record, data):
    sid = record.snapshot_id
    if SnapshotStore.read_record(db, sid):
        # Reapplying a historical version must not silently reuse damaged rows.
        View.open(db, MATERIAL.revision_for(sid)).load(db)
        return
    SnapshotStore.save_record(db, record)

    def columns(row):
        return sid, row.type, row.id, canonical(row.properties), canonical([x.data() for x in row.evidence])

    db.executemany("INSERT INTO ontology_facts VALUES (?,?,?,?,?)",
                   (columns(row) for row in data.facts.values()))
    links = {d.name: d for d in data.schema.link_types}
    db.executemany("INSERT INTO ontology_relations VALUES (?,?,?,?,?,?,?,?,?)", (
        (*columns(r), links[r.type].source_type, r.source_id, links[r.type].target_type, r.target_id)
        for r in data.relations.values()
    ))


@dataclass(frozen=True)
class View:
    ref: Revision
    schema: Schema
    facts: int
    relations: int
    decisions: dict[str, Definition]

    @classmethod
    def open(cls, db, ref):
        if ref != MATERIAL.revision_for(ref.snapshot_id):
            raise WorkspaceError("Expected a generic ontology workspace")
        record = SnapshotStore.read_record(db, ref.snapshot_id)
        if record is None or record.mapping_version != MAPPING:
            raise WorkspaceError("Missing or incompatible ontology snapshot")
        return cls.from_record(record)

    @classmethod
    def from_record(cls, record):
        info = json.loads(record.payload)
        definitions = [Definition.model_validate(item) for item in info.get("decisions", [])]
        return cls(MATERIAL.revision_for(record.snapshot_id), Schema.model_validate(info["schema"]),
                   info["facts"], info["relations"], {d.name: d for d in definitions})

    def summary(self):
        return {"revision": self.ref.id, "snapshot_id": self.ref.snapshot_id,
                "object_types": len(self.schema.object_types), "link_types": len(self.schema.link_types),
                "facts": self.facts, "relations": self.relations, "decision_names": sorted(self.decisions)}

    def provenance(self):
        return SnapshotProvenance(snapshot_id=self.ref.snapshot_id, mapping_version=MAPPING,
                                  evaluation_version=VERSION)

    def rows(self, db, relation, *, kind=None, row_id=None, source_id=None, target_id=None,
             source_type=None, target_type=None, where=None):
        """Type, identity and endpoint predicates use indexes. Property matches scan only those candidates."""
        table = "ontology_relations" if relation else "ontology_facts"
        params = {"snapshot": self.ref.snapshot_id, "kind": kind, "id": row_id}
        if relation:
            params.update(source_id=source_id, target_id=target_id, source_type=source_type, target_type=target_type)
            for endpoint in (source_type, target_type):
                if endpoint is not None:
                    self.schema.lookup(endpoint)
        if kind is not None:
            self.schema.lookup(kind, relation=relation).check(where or {}, partial=True)
        elif where:
            raise ValueError("--where requires --type")
        query = " AND ".join(f"{key}=?" for key, val in params.items() if val is not None)
        args = tuple(val for val in params.values() if val is not None)
        for row in db.execute(f"SELECT * FROM {table} WHERE {query} ORDER BY kind, id", args):
            props = json.loads(row[3])
            if where and any(props.get(k) != v for k, v in where.items()):
                continue
            fields = dict(type=row[1], id=row[2], properties=props, evidence=json.loads(row[4]))
            if relation:
                link = self.schema.lookup(row[1], relation=True)
                if (row[5], row[7]) != (link.source_type, link.target_type):
                    raise WorkspaceError("Stored endpoints disagree with the schema")
                yield Relation(**fields, source_id=row[6], target_id=row[8])
            else:
                yield Fact(**fields)

    def load(self, db):
        data = Population(self.schema, {r.key: r for r in self.rows(db, False)},
                          {r.key: r for r in self.rows(db, True)}, self.decisions)
        data.validate()
        if _snapshot(data).snapshot_id != self.ref.snapshot_id:
            raise WorkspaceError("Stored rows do not match this ontology snapshot")
        return data

    def find(self, db, relation, *, offset=0, limit=50, **query):
        records = self.rows(db, relation, **query)
        items = [row.model_dump(mode="json") for row in islice(records, offset, offset + limit + 1)]
        if query.get("row_id") is not None and not items:
            raise SubjectNotFoundError("No matching record in this snapshot")
        return {"items": items[:limit], "next_offset": offset + limit if len(items) > limit else None}


def _pin_sources(change, source_root):
    if source_root is None:
        return change, None
    change = change.model_copy(deep=True)
    return change, verify_sources(chain(change.facts, change.relations), source_root, pin=True)


def _propose(original, change, candidate):
    data, diff = original.merge(change)
    record = _snapshot(data)
    if candidate is not None and candidate != record.snapshot_id:
        raise WorkspaceError("Candidate differs from --expect-snapshot. Preview the inputs again")
    return data, diff, record


def trial_evaluator(baseline, change, source_root, candidate=None):
    """Build a verified in-memory trial from the same base for each independent experiment."""
    if change is None:
        return baseline
    change, _ = _pin_sources(change, source_root)
    data, _, record = _propose(baseline.data, change, candidate)
    return Evaluator(baseline.workspace, data, View.from_record(record).provenance())


def _requires_revision(before, change, diff):
    return (diff["schema_changed"] and bool(before.schema.object_types)) or any(
        d["removed"] or d["updated"] for d in (diff["facts"], diff["relations"])
    ) or bool(change.remove_decisions or diff.get("decisions", {}).get("updated"))


class Ontology:
    def __init__(self, workspace: str):
        self.ws = Workspace(workspace)

    def create(self, schema: Schema):
        if self.ws.path.exists():
            raise WorkspaceError("Workspace already exists. Choose another name or inspect it before editing")
        data = Population(schema, {}, {})
        record = _snapshot(data)
        view = View.from_record(record)
        with self.ws.destination(install=True) as path, SnapshotStore(path).writer() as db:
            _tables(db)
            _save(db, record, data)
            self.ws.activate(db, view.ref, install=True)
        return view.summary()

    def _write(self):
        if not self.ws.path.is_file():
            raise WorkspaceError(f"Workspace {self.ws.name} is not installed")
        return SnapshotStore(self.ws.path).writer()

    def _current(self, db, expected):
        ref = self.ws.resolve(db)
        if expected is not None and expected != ref.id:
            raise WorkspaceError("Stale --expect-revision. Read the current revision and preview again")
        return View.open(db, ref)

    def _activate(self, db, record, data, ref, operation):
        _save(db, record, data)
        self.ws.activate(db, ref, operation=operation)

    def retained(self, db, revision):
        return View.open(db, self.ws.resolve(db, revision=revision)).load(db)

    def regression(self, db, data, entries=None, *, observations=None):
        if entries is None:
            entries = rule_history.load(self.ws, db)
        return rule_history.replay(entries, data, lambda revision: self.retained(db, revision),
                                   observations=observations)

    def population(self, snapshot_id=None):
        """Resolve once and verify the entire snapshot before traversing links."""
        with self.ws.reader() as db:
            view = View.open(db, self.ws.resolve(db, snapshot_id=snapshot_id))
            return view, view.load(db)

    def check(self, query: Query):
        view, data = self.population(query.snapshot_id)
        return query.run(self.ws.name, data, view.provenance())

    def impact(self, change, *, at, snapshot_id=None, compare_to=None, source_root=None,
               expected=None, candidate=None, show=None, limit=50, offset=0, details=False):
        if change is not None and compare_to is not None:
            raise SnapshotRequestError("Choose a proposed change or --compare-to")
        if change is None and (source_root is not None or candidate is not None):
            raise SnapshotRequestError("--source-root and --expect-snapshot require a proposed change")
        mode = "proposal" if change is not None else "compare" if compare_to is not None else "audit"
        change, sources = _pin_sources(change, source_root)
        tests = {}
        with self.ws.reader() as db:
            before = View.open(db, self.ws.resolve(db, snapshot_id=snapshot_id))
            if expected is not None and before.ref.id != expected:
                raise WorkspaceError("Stale --expect-revision. Read the base revision and preview again")
            original = before.load(db)
            if compare_to is not None:
                after = View.open(db, self.ws.resolve(db, snapshot_id=compare_to))
                data = after.load(db)
            elif change is not None:
                data, _, record = _propose(original, change, candidate)
                after = View.from_record(record)
            else:
                after, data = before, original
            if change and (change.decisions or change.remove_decisions or change.definition):
                tests["regression"] = self.regression(db, data)
        baseline = Evaluator(self.ws.name, original, before.provenance())
        trial = baseline if before.ref == after.ref else Evaluator(self.ws.name, data, after.provenance())
        report = compare(baseline, trial, at, show=show or ("gaps" if mode == "audit" else "changed"),
                         limit=limit, offset=offset, details=details)
        return {"schema_version": "p2o.impact.v1", "workspace": self.ws.name, "mode": mode, "dry_run": True,
                "base_revision": before.ref.id, "base_snapshot_id": before.ref.snapshot_id,
                "revision": after.ref.id, **after.provenance().model_dump(), "requested_at": at.isoformat(),
                "sources": sources, **report, **tests}

    def apply(self, change: Changes, *, expected=None, candidate=None, dry_run=False, source_root=None,
              review_limit=20, preview: Query | None = None):
        if preview and not dry_run:
            raise SnapshotRequestError("Decision previews require --dry-run")
        change, sources = _pin_sources(change, source_root)
        with (self.ws.reader() if dry_run else self._write()) as db:
            before = self._current(db, expected)
            original = before.load(db)
            data, diff, record = _propose(original, change, candidate)
            after = View.from_record(record)
            guarded = _requires_revision(before, change, diff)
            if not dry_run and guarded and expected is None:
                raise WorkspaceError("Changing existing data requires --expect-revision. Preview with --dry-run")
            changed = before.ref != after.ref
            comparison = {}
            if change.decisions or change.remove_decisions or change.definition:
                tests = self.regression(db, data)
                comparison["regression"] = tests
                if not dry_run:
                    rule_history.guard(tests, original, data)
            if changed and not dry_run:
                self._activate(db, record, data, after.ref, "apply")
            review = original.review_relations(data, change, review_limit) if dry_run else None
            if preview:
                trial = preview.run(self.ws.name, data, after.provenance())
                old = original.decisions.get(preview.name)
                baseline = None
                if old and old.subject_type == trial.scope.subject_type and all(
                    (old.subject_type, key) in original.facts for key in preview.ids
                ):
                    baseline = preview.run(self.ws.name, original, before.provenance()).as_json()
                comparison["decision_preview"] = {"before": baseline, "after": trial.as_json()}
            return {**after.summary(), **comparison, "base_revision": before.ref.id,
                    "changes": diff, "relation_review": review,
                    "requires_revision": guarded, "changed": changed, "dry_run": dry_run, "sources": sources}

    def commit_repair(self, report, source_root, reviewer):
        """Commit a regenerated selection and its receipt together, including rejection-only reviews."""
        with self._write() as db:
            before = self._current(db, report["base_revision"])
            repair_log.check_position(self.ws, db, report)
            after, sources, diff, guarded = before, None, {}, False
            if report["changes"]:
                change, sources = _pin_sources(Changes.model_validate(report["changes"]), source_root)
                data, diff, record = _propose(before.load(db), change, report["impact"]["snapshot_id"])
                guarded = _requires_revision(before, change, diff)
                after = View.from_record(record)
                self._activate(db, record, data, after.ref, "repair")
            approval = repair_log.append(db, report, reviewer, after.ref)
            return {**after.summary(), "base_revision": before.ref.id, "changes": diff, "sources": sources,
                    "relation_review": None, "requires_revision": guarded,
                    "changed": before.ref != after.ref, "dry_run": False, "approval_id": approval,
                    "counts": report["counts"]}

    def rollback(self, revision, *, expected):
        with self._write() as db:
            previous = self._current(db, expected)
            target = View.open(db, self.ws.resolve(db, revision=revision))
            data = target.load(db)
            tests = self.regression(db, data)
            rule_history.guard(tests, previous, data)
            if previous.ref != target.ref:
                self.ws.activate(db, target.ref, operation="rollback")
            return {**target.summary(), "base_revision": previous.ref.id, "changed": previous.ref != target.ref,
                    "regression": tests}

    def read(self, operation, *, snapshot_id=None, source_root=None, **filters):
        with self.ws.reader() as db:
            view = View.open(db, self.ws.resolve(db, snapshot_id=snapshot_id))
            summary = view.summary()
            if operation == "history":
                return {**summary, "activations": self.ws.activations(db), "history": self.ws.history(db)}
            if operation == "schema":
                return {**summary, "schema": view.schema.data(), "decisions": [
                    item.model_dump(exclude_defaults=True) for item in view.decisions.values()
                ]}
            if operation == "show":
                if snapshot_id is None:
                    releases = rule_history.load(self.ws, db)
                    if releases:
                        latest = releases[-1]
                        summary["rule_release"] = dict(version=latest["version"], release_id=latest["release_id"],
                                                       covered_decisions=latest["regression"]["covered_decisions"])
                return summary
            if operation in ("facts", "relations"):
                return {**summary, **view.find(db, operation == "relations", **filters)}
            data = view.load(db)
            if operation == "validate":
                rows = chain(data.facts.values(), data.relations.values())
                sources = verify_sources(rows, source_root) if source_root is not None else None
                return {**summary, "status": "valid", "sources": sources}
            if operation == "export":
                return {**summary, "data": Changes(schema=data.schema, facts=list(data.facts.values()),
                                                   relations=list(data.relations.values()),
                                                   decisions=list(data.decisions.values())).data()}
            raise ValueError("Unknown ontology operation")
