"""Stable typed identities for the three views. No traversal infers a citation."""

from pathlib import PureWindowsPath

from p2o.declarative import FILENAME
from p2o.ontology.evidence import source_reader, verified_excerpt
from p2o.ontology.store import MAPPING, View
from p2o.workspace import Workspace


def key(kind, record_id):
    return f"{kind}:{record_id}"


def link_type(name, source, target, cardinality, **extra):
    return dict(name=name, source_type=source, target_type=target, cardinality=cardinality, **extra)


def link(kind, source, target, *, identity=None, **extra):
    return dict(id=identity or f"{kind}:{target}", type=kind, source=source, target=target, **extra)


def fact(kind, record_id, properties, evidence, **extra):
    return dict(id=key(kind, record_id), record_id=str(record_id), type=kind, properties=properties,
                evidence=evidence, **extra)


def source_label(name):
    # Unpinned citations can be supplied without the CLI's relative-path checks.
    path = PureWindowsPath(name)
    if path.anchor or ".." in path.parts or name.lower().startswith(("file:", "~/")):
        return "[private]"
    return name


def ontology_graph(name, snapshot_id=None, root=None):
    workspace = Workspace(name)
    with workspace.reader() as db:
        view = View.open(db, workspace.resolve(db, snapshot_id=snapshot_id))
        population = view.load(db)  # Revalidate integrity and endpoint types in the same read transaction.
    try:
        read = source_reader(root) if root else None
    except (ValueError, OSError):
        read = None

    def citation(item):
        ref = item.data()
        ref["source"] = source_label(item.source)
        ref["locator"] = source_label(item.locator)
        if root and item.sha256:
            ref["verified"] = False
            if read:
                try:
                    text, _ = verified_excerpt(item, read, label=name)
                    ref.update(excerpt=text[:800], truncated=len(text) > 800, verified=True)
                except (OSError, ValueError, OverflowError):
                    pass  # A stale citation never substitutes the current file.
        return ref

    schema = view.schema.model_dump(mode="json")
    definitions = {item["name"]: item for item in schema["link_types"]}
    for item in schema["object_types"]:
        item["id_field"] = "id"
    nodes = [
        fact(row.type, row.id, row.properties, [citation(item) for item in row.evidence])
        for row in population.facts.values()
    ]
    edges = []
    for row in population.relations.values():
        spec = definitions[row.type]
        edges.append(link(row.type, key(spec["source_type"], row.source_id), key(spec["target_type"], row.target_id),
                          identity=key(row.type, row.id), record_id=row.id, properties=row.properties,
                          evidence=[citation(item) for item in row.evidence]))
    return dict(schema=schema, nodes=nodes, links=edges, snapshot_id=view.ref.snapshot_id, mapping_version=MAPPING)


def trace(decision, subject_type, observed, rule_sources):
    """Read the evaluator's own requirements, including checks suppressed from the final reason."""
    checks = []
    for requirement in decision._checks:
        if requirement.key.startswith("rule:"):
            continue
        values, refs = observed(requirement.key)
        state = {True: "passed", False: "failed", None: "unknown"}[requirement.satisfied]
        checks.append(dict(id=requirement.key, outcome=state, facts=values, refs=refs))
    for result in getattr(getattr(decision, "rule_evaluation", None), "results", []):
        refs = list(dict.fromkeys(ref for field in result.facts for ref in rule_sources.get(field, ())))
        checks.append({**result.model_dump(mode="json"), "id": f"rule:{result.id}", "refs": refs, "source": FILENAME})
    return dict(subject=key(subject_type, decision.subject_id), result=decision.model_dump(mode="json"),
                checks=checks, cited=list(dict.fromkeys(ref for check in checks for ref in check["refs"])))
