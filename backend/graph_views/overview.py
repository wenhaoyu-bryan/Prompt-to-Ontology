"""Read-only review of applied CLI ontology snapshots, independent of any domain package."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import chain

from p2o.ontology.evaluation import Evaluator, Query
from p2o.ontology.evidence import line_digest, source_reader
from p2o.ontology.impact import compare
from p2o.ontology.model import Fact, canonical
from p2o.ontology.store import MAPPING, View
from p2o.storage import SnapshotRecord
from p2o.workspace import Workspace, WorkspaceError

from .projection import source_label


def _history(workspace, db):
    # Read at most 100 activations, including rollbacks. Only load schema/count metadata here.
    events = workspace.activations(db)
    if not events:
        return []
    ids = {ref for event in events for ref in (event["revision"], event["previous"]) if ref}
    marks = ",".join("?" for _ in ids)
    rows = db.execute(f"""SELECT p.revision, p.snapshot_id, s.mapping_version, s.payload
                          FROM p2o_packages p JOIN snapshots s ON p.snapshot_id = s.snapshot_id
                          WHERE p.revision IN ({marks})""", tuple(ids))
    summaries = {}
    for revision, sid, mapping, payload in rows:
        record = SnapshotRecord.build(mapping, payload)
        if record.snapshot_id != sid or mapping != MAPPING:
            raise WorkspaceError("Invalid version history")
        view = View.from_record(record)
        if view.ref.id != revision:
            raise WorkspaceError("Invalid version history")
        summaries[revision] = view.summary()
    return [{**event, **summaries[event["revision"]],
             "previous_snapshot_id": summaries[event["previous"]]["snapshot_id"] if event["previous"] else None}
            for event in events]


def _validation(data, root):
    try:
        read = source_reader(root) if root else None
    except (ValueError, OSError):
        read = None
    totals = Counter(citations=0, pinned=0, verified=0, stale=0, unverified=0)
    sources = defaultdict(totals.copy)
    uncited = 0
    for row in chain(data.facts.values(), data.relations.values()):
        uncited += not row.evidence
        for citation in row.evidence:
            counts = sources[source_label(citation.source)]
            counts["citations"] += 1
            counts["pinned"] += citation.sha256 is not None
            state = "unverified"
            if read and citation.sha256:
                try:
                    digest = line_digest(citation, read)
                    if digest:
                        state = "verified" if digest == citation.sha256 else "stale"
                except (ValueError, OSError, OverflowError):
                    pass
            counts[state] += 1
    for counts in sources.values():
        totals.update(counts)
    return (dict(status="valid", uncited=uncited, **totals),
            [dict(source=source, **sources[source]) for source in sorted(sources)])


def _fields(row):
    if row is None:
        return {}
    fields = row.model_dump(mode="json", exclude_defaults=True)
    fields.pop("name", None)
    fields.pop("id", None)
    fields.pop("type", None)
    props = fields.pop("properties", {})
    if not isinstance(row, Fact):
        props = {prop["name"]: prop for prop in props}
    fields.update({f"properties.{name}": value for name, value in props.items()})
    if "policy" in fields:
        rules = fields.pop("policy")["rules"]
        fields["rule_order"] = [rule["id"] for rule in rules]
        fields.update({f"rules.{rule['id']}": rule for rule in rules})
        fields.update({f"bindings.{name}": binding for name, binding in fields.pop("bindings").items()})
    return fields


def _short(value):
    if isinstance(value, (dict, list)):
        value = canonical(value)
    if isinstance(value, str) and len(value) > 256:
        return value[:255] + "…"
    return value


def _citations(refs, *, hashes=False):
    labels = []
    for ref in refs or []:
        label = f"{source_label(ref['source'])} · {source_label(ref['locator'])}"
        if hashes and ref.get("sha256"):
            label += " · " + ref["sha256"][:12]
        labels.append(label)
    return ", ".join(labels) or None


def _field_edit(name, before, after):
    if name == "evidence":
        # The inspector holds the full pin. Show it here only to disambiguate an edited line.
        hashes = _citations(before) == _citations(after)
        before, after = _citations(before, hashes=hashes), _citations(after, hashes=hashes)
    return dict(name=name, before=_short(before), after=_short(after))


def _delta(old, new):
    """Count all edits, with a stable bounded preview of field changes for each group."""
    counts = Counter(added=0, updated=0, removed=0)
    items = []
    for key in sorted(old.keys() | new.keys()):
        left, right = old.get(key), new.get(key)
        if left is right or (left and right and canonical(left.model_dump()) == canonical(right.model_dump())):
            continue
        change = "added" if left is None else "removed" if right is None else "updated"
        counts[change] += 1
        if len(items) >= 50:
            continue
        a, b = _fields(left), _fields(right)
        edits = [k for k in sorted(a.keys() | b.keys()) if canonical(a.get(k)) != canonical(b.get(k))]
        fields = [_field_edit(k, a.get(k), b.get(k)) for k in edits[:20]]
        items.append(dict(type=key[0], id=key[1], change=change, fields=fields, truncated=len(edits) > 20))
    return dict(**counts, items=items, truncated=sum(counts.values()) > len(items))


def _groups(data):
    return dict(facts=data.facts, relations=data.relations,
                object_types={("object_type", row.name): row for row in data.schema.object_types},
                link_types={("link_type", row.name): row for row in data.schema.link_types},
                decisions={("decision", name): row for name, row in data.decisions.items()})


def _rule_inputs(evaluator, item, at):
    """Only expose field paths actually read, without copying raw citations or source text."""
    result = evaluator.run(Query(item["decision"], (item["subject_id"],), at)).decisions[0]
    fields = {}
    for name, evidence in result.evidence.bindings.items():
        binding = evidence.binding
        rows = []
        for path in evidence.paths[:20]:
            edge = not path.gap and (binding.edge_property or binding.select == "exists")
            owner = path.links[-1] if edge else path.endpoint
            rows.append(dict(record=owner.data(), relationship=bool(edge), gap=path.gap,
                             value=_short(path.value), links=[link.data() for link in path.links]))
        fields[name] = dict(property=binding.property or binding.edge_property, paths=rows,
                            ambiguous=evidence.ambiguous, total=len(evidence.paths))
    return dict(fields=fields, rules={rule.id: list(rule.facts) for rule in result.rule_evaluation.results})


def ontology_overview(name, *, root=None, snapshot_id=None, compare_to=None, offset=0, limit=50, show="all"):
    workspace = Workspace(name)
    with workspace.reader() as db:
        active = workspace.resolve(db)
        ref = workspace.resolve(db, snapshot_id=snapshot_id) if snapshot_id else active
        view = View.open(db, ref)
        data = view.load(db)
        before, original = view, data
        if compare_to and compare_to != ref.snapshot_id:
            before = View.open(db, workspace.resolve(db, snapshot_id=compare_to))
            original = before.load(db)
        history = _history(workspace, db)

    validation, sources = _validation(data, root)
    definitions = [dict(name=d.name, subject_type=d.subject_type,
                        rules=[r.model_dump(mode="json", exclude_defaults=True) for r in d.policy.rules])
                   for d in data.decisions.values()]
    delta = None
    if compare_to:
        previous = _groups(original)
        delta = {k: _delta(previous[k], rows) for k, rows in _groups(data).items()}

    # Both sides run with the CLI evaluator at the same instant, without applying a change.
    at = datetime.now(timezone.utc)
    impact, impact_error = None, None
    try:
        baseline = Evaluator(name, original, before.provenance())
        trial = baseline if before is view else Evaluator(name, data, view.provenance())
        report = compare(baseline, trial, at, show=show, limit=limit, offset=offset, details=False)
        # The full impact details contain all citations. Project just the current page instead.
        if not compare_to:
            for item in report["items"]:
                item["inputs"] = _rule_inputs(trial, item, at)
        impact = dict(requested_at=at.isoformat(), base_snapshot_id=before.ref.snapshot_id,
                      snapshot_id=ref.snapshot_id, **report)
    except (ValueError, OverflowError):
        # An oversized traversal must not hide the underlying structural changes.
        impact_error = "evaluation_unavailable"
    return {**view.summary(), **view.provenance().model_dump(), "workspace": name,
            "active_snapshot": active.snapshot_id, "history": history, "definitions": definitions,
            "validation": validation, "sources": sources, "delta": delta,
            "impact": impact, "impact_error": impact_error}
