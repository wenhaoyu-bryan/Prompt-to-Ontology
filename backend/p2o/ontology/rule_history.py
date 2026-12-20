"""Local rule releases. Replay pinned examples against new definitions, never new examples."""

import json

from ..packages import AcceptanceError
from ..workspace import ApprovalRequired, WorkspaceError
from .evaluation import BoundValues, Graph, VERSION, evaluate_policy
from .model import Changes, Population, canonical
from .repair_selection import digest


def load(ws, conn):
    """An empty legacy workspace needs no migration until its first publication."""
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    entries = []
    if "ontology_rule_releases" in tables:
        rows = conn.execute("SELECT version, release_id, payload FROM ontology_rule_releases ORDER BY version")
        for version, release_id, payload in rows:
            record = json.loads(payload)
            parent = entries[-1]["release_id"] if entries else None
            if (not isinstance(record, dict) or digest(record) != release_id
                    or version != len(entries) + 1 or record.get("version") != version
                    or record.get("workspace") != ws.name or record.get("previous_release_id") != parent):
                raise WorkspaceError("Invalid rule release history")
            entries.append(dict(record, release_id=release_id))
    activations = []
    if "p2o_activations" in tables:
        activations = conn.execute("""SELECT id, previous, revision, created_at FROM p2o_activations
            WHERE kind='rule_publish' ORDER BY id""").fetchall()
    if len(entries) != len(activations):
        raise WorkspaceError("Incomplete rule release history")
    for release, (ident, previous, revision, created) in zip(entries, activations):
        if (release["position"]["activation"] + 1, release["base_revision"], release["revision"]) != (
                ident, previous, revision):
            raise WorkspaceError("Rule release does not match its activation")
        release["published_at"] = created
    return entries


def append(conn, record):
    conn.execute("""CREATE TABLE IF NOT EXISTS ontology_rule_releases (
        version INTEGER PRIMARY KEY, release_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)""")
    conn.execute("INSERT INTO ontology_rule_releases VALUES (?,?,?)",
                 (record["version"], digest(record), canonical(record)))


def summary(entry, *, details=False):
    result = {k: v for k, v in entry.items() if k not in ("suite", "definition", "original", "amendments")}
    result["added_questions"] = len(entry["suite"]["questions"]) if entry["suite"] else 0
    if "amendments" in entry:
        result["adjusted_questions"] = len(entry["amendments"])
        if details:
            result["amendments"] = entry["amendments"]
    if details:
        result.update(original=entry["original"], definition=entry["definition"])
        result["synthetic_questions"] = True
        result["questions"] = [{k: v for k, v in q.items() if k != "delta"}
                               for q in (entry["suite"] or {}).get("questions", [])]
    return result


def _apply(data, delta):
    return data.merge(Changes.model_validate(delta))[0] if delta else data


def _verdict(base, question, definition, schema):
    graph = Graph(_apply(base, question["delta"]))
    subject = graph.objects[question["subject_type"], question["subject_id"]]
    values = BoundValues(graph, subject, definition)
    _, verdict = evaluate_policy(definition, values)
    if schema != base.schema:
        # Revalidate the rows actually read. A stricter cardinality can make a mixed case impossible.
        Population(schema, values.objects, values.edges).validate()
    return verdict.status


def _incompatible(definition, schema, historical, subject_type):
    if definition is None:
        return "decision_removed"
    if definition.subject_type != subject_type:
        return "subject_type_changed"
    try:
        definition.validate_schema(historical)
        for binding in definition.bindings.values():
            for step in binding.path:
                old = historical.lookup(step.link, relation=True)
                new = schema.lookup(step.link, relation=True)
                if (old.source_type, old.target_type) != (new.source_type, new.target_type):
                    return "link_endpoints_changed"
            old = binding.resolve(historical, subject_type)
            new = binding.resolve(schema, subject_type)
            if old and old.type != new.type:
                return "property_type_changed"
    except ValueError:
        return "incompatible_historical_schema"
    return None


def answers(entries):
    """Apply approved answer changes in order, without mutating any retained question."""
    current = {}
    for entry in entries:
        version, name = entry["version"], entry["decision"]
        for q in (entry["suite"] or {}).get("questions", []):
            current[version, q["question_id"]] = name, version, q["expected"]
        for change in entry.get("amendments", []):
            key = change["version"], change["question_id"]
            if (key[0] >= version or current.get(key) != (name, change["expected_since"], change["previous"])
                    or change["expected"] not in ("passed", "failed", "unknown")
                    or change["previous"] == change["expected"]):
                raise WorkspaceError("Rule amendment does not match the historical answer")
            current[key] = name, version, change["expected"]
    return current


def replay(entries, candidate, load_base, *, observations=None):
    """Each case starts at the same immutable inputs. A missing rule cannot skip a test."""
    failures, suites = [], []
    effective = answers(entries)
    covered = set()
    checked = 0
    for entry in entries:
        if not entry["suite"]:
            continue  # A subsequent edit inherits all earlier suites.
        name = entry["decision"]
        covered.add(name)
        definition = candidate.decisions.get(name)
        suite = entry["suite"]
        base = _apply(load_base(entry["base_revision"]), suite["overlay"])
        reason = _incompatible(definition, candidate.schema, base.schema, entry["definition"]["subject_type"])
        start = len(failures)
        for q in suite["questions"]:
            checked += 1
            actual, problem = None, reason
            if not problem:
                try:
                    actual = _verdict(base, q, definition, candidate.schema)
                except ValueError:
                    problem = "cannot_evaluate_fixture"
            _, since, expected = effective[entry["version"], q["question_id"]]
            row = dict(version=entry["version"], decision=name, question_id=q["question_id"],
                       scenario=q["scenario"], subject_id=q["subject_id"], expected=expected, actual=actual)
            if since != entry["version"]:
                row["expected_since"] = since
            if observations is not None:
                observations.append(dict(row, field=q["field"], question=q["question"], inputs=q["inputs"],
                                         expected_since=since, problem=problem))
            if actual != expected or problem:
                failures.append(dict(row, reason=problem or "verdict_changed"))
        suites.append(dict(version=entry["version"], decision=name, checked=len(suite["questions"]),
                           failed=len(failures) - start, published_evaluator=entry["evaluation_version"]))
    status = "failed" if failures else "passed" if checked else "no_tests"
    return dict(status=status, checked=checked, passed=checked - len(failures), failed=len(failures),
                through_version=len(entries), evaluation_version=VERSION, covered_decisions=sorted(covered),
                uncovered_decisions=sorted(candidate.decisions.keys() - covered),
                suites=suites, failures=failures)


def require_pass(report):
    if report["failures"]:
        raise AcceptanceError(report["failures"])


def guard(report, original, candidate):
    require_pass(report)
    for name in report["covered_decisions"]:
        old = original.decisions.get(name)
        if old is None or canonical(old.model_dump()) != canonical(candidate.decisions[name].model_dump()):
            raise ApprovalRequired("Published decisions require human review. Use ontology publish --dry-run")
