"""Approve a decision and its frozen acceptance cases as one workspace-local release."""

from collections import Counter
from datetime import datetime, timezone
import getpass

from pydantic import TypeAdapter

from ..workspace import ApprovalRequired, WorkspaceError
from . import repair_log, rule_cases, rule_evolution, rule_history, rule_options, rule_review, rule_tests
from .evaluation import Evaluator, VERSION
from .explore import rule_fields
from .impact import compare
from .model import Changes, RecordId, canonical
from .repair_selection import digest
from .store import View, _propose


def _overlay(original, evidence):
    """Share the retained snapshot across cases. Only store hypothetical input differences."""
    delta = {}
    for kind in ("facts", "relations"):
        previous = getattr(original, kind)
        rows = []
        for key, row in sorted(getattr(evidence, kind).items()):
            if previous.get(key) is row:
                continue
            rows.append({**row.data(), "evidence": [{"source": "synthetic://rule-test", "locator": "overlay"}]})
        if rows:
            delta[kind] = rows
    return delta


def _freeze(active, root, selection, report, group, answers):
    """Freeze inputs once. Future tests do not need the source files, generator or option predictions."""
    pending = set(report["pending_item_ids"])
    _, evidence = rule_options.simulate(active, root, selection, pending)
    if evidence.source.snapshot_id != report["evidence_snapshot_id"]:
        raise WorkspaceError("Evidence changed while preparing the rule release")
    definitions = {"keep": active.data.decisions[group["decision"]]}
    for option in group["options"]:
        if option["changes"]:
            definitions[option["kind"]] = Changes.model_validate(option["changes"]).decisions[0]
    expected = {q["question_id"]: q["expected"] for q in answers["items"]}
    cases = []
    suite = group["acceptance"]
    # Store source pins separately from synthetic inputs. A pending link never becomes a fact.
    links = {(i["record"]["type"], i["record"]["id"]): dict(item_id=i["item_id"], evidence=i["evidence"],
                                                          question_ids=[])
             for i in selection["items"] if i["item_id"] in pending and i["action"] == "add_relation"}
    binding = definitions["keep"].bindings[group["field"]]
    for question, graph, delta in rule_cases.trials(evidence, group, definitions, suite["subjects"], Counter()):
        key = question["question_id"]
        if not expected.get(key):
            raise WorkspaceError("Missing expectation for a release fixture")
        if links:
            subject = question["subject_type"], question["subject_id"]
            used = {edge.key for _, path, _ in graph.walk(subject, binding) for edge in path}
            for link in used & links.keys():
                links[link]["question_ids"].append(key)
        cases.append(dict(question, expected=expected[key], delta=delta.data()))
    if not cases or [q["question_id"] for q in cases] != [q["question_id"] for q in suite["questions"]]:
        raise WorkspaceError("Cannot reproduce the reviewed question set")
    return dict(synthetic=True, overlay=_overlay(active.data, evidence.data), questions=cases,
                pending_links=[r for r in links.values() if r["question_ids"]])


def _decision(change):
    edits = Changes.model_validate(change)
    if len(edits.decisions) != 1 or set(edits.data()) != {"decisions"}:
        raise ValueError("Provide exactly one decision and no schema, data or removal edits")
    return edits.decisions[0]


def _publish(db, conn, before, original, definition, suite, origin, reviewer, reason, confirmed_id,
             *, evolution=None):
    entries = rule_history.load(db.ws, conn)
    name = definition.name
    if not suite:
        if not any(r["decision"] == name for r in entries):
            raise ApprovalRequired("Use repair publish with a complete answer sheet to start testing this decision")
        unchanged = canonical(definition.model_dump()) == canonical(original.decisions[name].model_dump())
        if unchanged and origin["kind"] != "source_review":
            raise ValueError("No change to the published decision")
    data, _, snapshot = _propose(original, Changes(decisions=[definition]), None)
    after = View.from_record(snapshot)
    label = TypeAdapter(RecordId)
    record = dict(
        schema_version="p2o.rule-release.v1", workspace=db.ws.name, version=len(entries) + 1,
        previous_release_id=entries[-1]["release_id"] if entries else None,
        position=repair_log.position(db.ws, conn), base_revision=before.ref.id, revision=after.ref.id,
        base_snapshot_id=before.ref.snapshot_id, snapshot_id=snapshot.snapshot_id, evaluation_version=VERSION,
        decision=name, original=original.decisions[name].model_dump(exclude_defaults=True),
        definition=definition.model_dump(exclude_defaults=True), suite=suite, origin=origin,
        reviewer=label.validate_python(getpass.getuser() if reviewer is None else reviewer),
        reason=label.validate_python(reason), evidence_approved=False,
    )
    if evolution is not None:
        record["amendments"] = evolution["adjustments"]
    tests = db.regression(conn, data, [*entries, record])
    rule_history.require_pass(tests)
    if not tests["checked"]:
        raise ApprovalRequired("A rule release requires at least one complete acceptance case")
    record["regression"] = tests
    # The actual effect excludes every simulated selection edit, including those marked accept.
    if evolution is not None:
        record["active_impact"] = evolution["live"]["summary"]
    else:
        record["active_impact"] = compare(
            Evaluator(db.ws.name, original, before.provenance()), Evaluator(db.ws.name, data, after.provenance()),
            datetime.now(timezone.utc), show="changed", limit=1, offset=0, details=False,
        )["summary"]
    release_id = digest(record)
    if confirmed_id is None:
        return dict(rule_history.summary(record, details=True), release_id=release_id, dry_run=True)
    if confirmed_id != release_id:
        raise ApprovalRequired("The rule release changed during review. Preview it again")
    # Even a keep choice activates a release. Invalidate older previews without changing the facts.
    db._activate(conn, snapshot, data, after.ref, "rule_publish")
    rule_history.append(conn, record)
    return dict(rule_history.summary(rule_history.load(db.ws, conn)[-1], details=True), dry_run=False)


def from_comparison(db, root, selection, report, answers, option_id, *, reviewer, reason, confirmed_id=None):
    report, group, option = rule_review.check(db, root, selection, report, option_id)
    rule_tests.score(report, answers, option_id)
    with (db.ws.reader() if confirmed_id is None else db._write()) as conn:
        before = db._current(conn, report["base_revision"])
        repair_log.check_position(db.ws, conn, selection)
        original = before.load(conn)
        active = Evaluator(db.ws.name, original, before.provenance())
        suite = _freeze(active, root, selection, report, group, answers)
        definition = (_decision(option["changes"]) if option["changes"]
                      else original.decisions[group["decision"]])
        origin = {k: report[k] for k in ("comparison_id", "proposal_id", "sources_sha256", "evidence_snapshot_id",
                                         "pending_item_ids", "counts", "requested_at")}
        origin.update(option_id=option_id, kind=option["kind"], field=group["field"])
        return _publish(db, conn, before, original, definition, suite, origin, reviewer, reason, confirmed_id)


def track(db, root, reference, *, reviewer, reason, confirmed_id=None):
    """Record a reviewed source baseline without changing rules, cases or evidence."""
    request = rule_evolution.Reference.model_validate(reference)
    with (db.ws.reader() if confirmed_id is None else db._write()) as conn:
        before = db._current(conn, None)
        original = before.load(conn)
        definition = original.decisions.get(request.decision)
        if definition is None or not any(request.field in rule_fields(r) for r in definition.policy.rules):
            raise ValueError("Track a field used by an existing rule")
        entries = rule_history.load(db.ws, conn)
        request = rule_evolution.pin(request, root, definition, entries)
        if not any(q["field"] == request.field for e in entries if e["decision"] == request.decision
                   for q in (e["suite"] or {}).get("questions", [])):
            raise ApprovalRequired("Publish acceptance cases for this field before tracking its source")
        origin = dict(kind="source_review", requirement=request.data(), semantics_checked=False)
        return _publish(db, conn, before, original, definition, None, origin, reviewer, reason, confirmed_id)


def evolve(db, change, *, requirement=None, root=None):
    definition = _decision(change)
    with db.ws.reader() as conn:
        before = db._current(conn, None)
        return rule_evolution.plan(db, conn, before, before.load(conn), definition,
                                   requirement=requirement, root=root)


def from_edit(db, change, *, reviewer, reason, confirmed_id=None, proposal=None, requirement=None, root=None):
    definition = _decision(change)
    supplied = (proposal is not None, requirement is not None, root is not None)
    if any(supplied) and not all(supplied):
        raise ValueError("Changing answers requires --proposal, --requirement and --source-root together")
    with (db.ws.reader() if confirmed_id is None else db._write()) as conn:
        before = db._current(conn, None)
        original = before.load(conn)
        origin, evolution = {"kind": "edit"}, None
        if proposal is not None:
            evolution = rule_evolution.plan(db, conn, before, original, definition, requirement=requirement, root=root)
            if canonical(evolution) != canonical(proposal):
                raise WorkspaceError("Proposal, source or workspace changed. Run ontology evolve again")
            if evolution["state"] != "needs_review":
                raise ApprovalRequired("Only a fully explained requirement change can amend acceptance answers")
            origin = dict(kind="requirement_change", proposal_id=evolution["proposal_id"],
                          requirement=evolution["requirement"], scores=evolution["scores"], semantics_checked=False)
        return _publish(db, conn, before, original, definition, None, origin,
                        reviewer, reason, confirmed_id, evolution=evolution)


def inspect(db, *, version=None, regress=False, change=None):
    with db.ws.reader() as conn:
        view = db._current(conn, None)
        entries = rule_history.load(db.ws, conn)
        if version is not None:
            if not 1 <= version <= len(entries):
                raise WorkspaceError("Unknown rule version in this workspace")
            entries = entries[:version]
        if not regress:
            if version is not None:
                return rule_history.summary(entries[-1], details=True)
            return dict(workspace=db.ws.name, items=[rule_history.summary(r) for r in reversed(entries)])
        if version is not None:
            view = View.open(conn, db.ws.resolve(conn, revision=entries[-1]["revision"]))
        data = view.load(conn)
        if change is not None:
            data, _, snapshot = _propose(data, Changes.model_validate(change), None)
            view = View.from_record(snapshot)
        tests = db.regression(conn, data, entries)
        rule_history.require_pass(tests)
        return dict(schema_version="p2o.rule-regression.v1", workspace=db.ws.name, dry_run=True,
                    revision=view.ref.id, snapshot_id=view.ref.snapshot_id, **tests)
