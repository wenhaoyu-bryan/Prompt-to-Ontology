"""Propose bounded rule alternatives. Reuse the decision evaluator for every independent trial."""

from collections import Counter, defaultdict
from copy import deepcopy
import sys

from ..runtime import parse_utc
from . import repair, repair_log, rule_cases, rule_history
from .declarations import Definition
from .diagnostic_checks import diagnose_gap
from .evaluation import Evaluator
from .impact import compare
from .model import Changes
from .repair_selection import compose, digest
from .store import trial_evaluator


MAX_GROUPS = 8
LEGACY = "p2o.rule-comparison.v1"
FORMAT = "p2o.rule-comparison.v2"
TRADEOFFS = {
    "keep": "Keep the original requirement. Unresolved cases still need review.",
    "consensus": "Equal values suffice even on distinct targets. Identity may matter independently of value.",
    "all_match": "One counterexample can fail the check. Confirm that every linked record is relevant.",
    "any_match": "One match can hide conflicting or missing evidence. Confirm that one witness suffices.",
    "rebind": "A matching name and type do not establish meaning. Check existing populated rows too.",
}


def _uses(expr, field):
    if not expr:
        return 0
    if "field" in expr:
        return int(expr["field"] == field)
    if "not" in expr:
        return _uses(expr["not"], field)
    return sum(_uses(item, field) for item in expr.get("any", expr.get("all", [])))


def _variants(definition, field, finding):
    """Never invent thresholds, change the data, or distribute a comparison across complex logic."""
    yield "keep", None
    original = definition.model_dump(exclude_defaults=True)
    if finding["code"] == "alternate_property":
        original["bindings"][field] = finding["alternative"]
        yield "rebind", original
        return
    consensus = deepcopy(original)
    consensus["bindings"][field]["select"] = "consensus"
    yield "consensus", consensus
    rules = original["policy"]["rules"]
    if sum(_uses(r.get("when"), field) + _uses(r["require"], field) for r in rules) != 1:
        return
    for index, rule in enumerate(rules):
        test = rule["require"]
        if test.get("field") != field:
            continue
        for mode in ("all", "any"):
            variant = deepcopy(original)
            variant["bindings"][field]["select"] = {"mode": mode, "op": test["op"], "value": test["value"]}
            variant["policy"]["rules"][index]["require"] = {"field": field, "op": "eq", "value": True}
            yield mode + "_match", variant


def _impact(left, right, at, show="changed"):
    return compare(left, right, at, show=show, limit=sys.maxsize, offset=0, details=False)


def _groups(engine, index, at, rows, decision, field):
    recovery = repair.Recovery(engine.data, index)
    groups = defaultdict(dict)
    skipped = Counter()
    blocked = set()
    for row in rows:
        name = row["decision"]
        if decision and decision != name:
            continue
        for gap in row["after"]["gaps"]:
            key = name, gap.get("field")
            if field and field != key[1]:
                continue
            reason = gap["reason"].split(":")[0]
            if reason not in ("ambiguous_binding", "missing_property"):
                skipped[reason] += 1
                continue
            cause = recovery.resolve(name, gap)
            if not isinstance(cause, str):
                skipped["source_value_not_loaded"] += 1
                continue
            subject = {k: row[k] for k in ("decision", "subject_type", "subject_id")}
            finding = diagnose_gap(engine, index, at, {**subject, "gap": gap}, [], {"reason": cause})
            code = finding["code"]
            if code in ("single_path_assumption", "alternate_property"):
                groups[key][row["subject_id"]] = finding
            else:
                skipped[code] += 1
                if code in ("stale_path_evidence", "unverified_path_evidence", "conflicting_alternative"):
                    blocked.add(key)
    for key, findings in list(groups.items()):
        if key in blocked or len({f["code"] for f in findings.values()}) > 1:
            # Resolve contrary evidence or competing explanations before suggesting a rewrite.
            skipped["blocked_binding"] += len(groups.pop(key))
    return groups, {k: v for k, v in skipped.items() if v}


def _effect(impact, focus, findings, kind):
    risks = Counter()
    affected = []
    resolved = []
    for row in impact["items"]:
        before, after = row["before"], row["after"]
        old, new = before["status"], after["status"]
        ident = row["subject_id"]
        mixed = findings.get(ident, {}).get("rule_outcomes_differ", False)
        warnings = []
        if old == "unknown" and new != old:
            resolved.append(ident)
        if old != "unknown" and new != old:
            warnings.append("became_unknown" if new == "unknown" else "verdict_reversed")
        if new == "passed" and old != new and after["gaps"]:
            warnings.append("new_pass_with_gaps")
        if new == "passed" and mixed and kind == "any_match":
            warnings.append("passing_with_counterexample")
        if old != new and ident not in focus:
            warnings.append("changed_outside_focus")
        risks.update(warnings)
        added = [g for g in after["gaps"] if g["state"] == "new"]
        removed = [g for g in before["gaps"] if g["state"] == "removed"]
        if warnings or added or removed or old != new:
            affected.append(dict(subject_id=ident, before=old, after=new, gaps_added=added, gaps_removed=removed,
                                 warnings=warnings))
    return dict(resolved_unknown=len(resolved), resolved_in_focus=len(focus.intersection(resolved)),
                affected=affected, risks=dict(risks))


def _group(engine, at, audit, key, findings, focus, include_cases):
    name, field = key
    definition = engine.data.decisions[name]
    witness = findings[min(focus)]
    options = []
    definitions = {"keep": definition}
    for kind, variant in _variants(definition, field, witness):
        effect = audit
        snapshot = engine.source.snapshot_id
        changes = None
        if variant is not None:
            candidate = Definition.model_validate(variant)
            candidate.validate_schema(engine.data.schema)
            definitions[kind] = candidate
            delta = Changes(decisions=[candidate])
            trial = trial_evaluator(engine, delta, None)
            snapshot = trial.source.snapshot_id
            changes = delta.data()
            effect = _impact(engine, trial, at)
        details = _effect(effect, focus, findings, kind)
        changed = {row["subject_id"]: row["after"] for row in details["affected"]}
        options.append(dict(
            option_id=digest([name, field, kind, snapshot]), kind=kind, tradeoff=TRADEOFFS[kind],
            changes=changes, snapshot_id=snapshot, summary=effect["summary"], decisions=effect["decisions"],
            focus=[dict(subject_id=i, before=findings[i]["status"], after=changed.get(i, findings[i]["status"]),
                        mixed_outcomes=findings[i].get("rule_outcomes_differ", False)) for i in sorted(focus)],
            **details,
        ))
    # Compare alternatives directly. Identical totals can conceal opposite verdicts on different records.
    verdicts = defaultdict(dict)
    original = {}
    for option in options:
        for row in option["affected"]:
            ident = row["subject_id"]
            original[ident] = row["before"]
            verdicts[ident][option["kind"]] = row["after"]
    disagreements = []
    for ident, changes in sorted(verdicts.items()):
        results = {o["kind"]: changes.get(o["kind"], original[ident]) for o in options}
        if len(set(results.values())) > 1:
            disagreements.append(dict(subject_id=ident, in_focus=ident in focus, verdicts=results))
    coverage = None
    if any(o["kind"] == "any_match" for o in options):
        different = [d for d in disagreements if d["verdicts"]["all_match"] != d["verdicts"]["any_match"]]
        coverage = dict(distinguishing_cases=len(different), in_focus=sum(d["in_focus"] for d in different),
                        next_test=None if different else "Test one matching and one failing path on the same subject.")
    result = dict(decision=name, field=field, subject_type=definition.subject_type, diagnosis=witness["code"],
                  original=definition.model_dump(exclude_defaults=True), example=witness,
                  triggered=len(findings), disagreements=disagreements, all_vs_any=coverage, options=options)
    if include_cases:
        result["acceptance"] = rule_cases.generate(engine, result, definitions, focus)
        if coverage and not coverage["distinguishing_cases"]:
            pair = next(p for p in result["acceptance"]["pairs"] if p["options"] == ["all_match", "any_match"])
            coverage["next_test"] = ("Review the synthetic counterexample " + pair["witness_id"]
                                     if pair["witness_id"] else "Review the limits and request another valid case.")
    return result


def simulate(active, root, doc, ids):
    """Reconstruct the preview graph without promoting any proposed evidence."""
    items = doc["items"]
    accepted = trial_evaluator(active, compose(active.data, items), root,
                               doc["impact"]["snapshot_id"] if doc["impact"] else None)
    evidence = accepted
    if ids:
        augmented = [{**i, "choice": "accept"} if i["item_id"] in ids else i for i in items]
        evidence = trial_evaluator(active, compose(active.data, augmented), root)
    return accepted, evidence


def compare_options(db, root, selection, *, item_ids=None, all_pending=False, decision=None, field=None,
                    include_cases=True):
    doc, _, index = repair.verified(db, root, selection)
    if doc["schema_version"] != repair.SELECTION:
        raise ValueError("Use repair select to prepare a reviewed subset first")
    items = doc["items"]
    pending = {i["item_id"] for i in items if i["choice"] == "pending"}
    ids = set(item_ids or [])
    if (len(ids) != len(item_ids or []) or not ids <= pending or (ids and all_pending)):
        raise ValueError("Specify distinct pending item IDs or --all-pending")
    if all_pending:
        ids = pending
    with db.ws.reader() as conn:
        view = db._current(conn, doc["base_revision"])
        repair_log.check_position(db.ws, conn, doc)
        active = Evaluator(db.ws.name, view.load(conn), view.provenance())
    definitions = active.data.decisions
    if decision is not None and (not isinstance(decision, str) or decision not in definitions):
        raise ValueError("Unknown decision")
    if field is not None and (not isinstance(field, str) or decision is None
                              or field not in definitions[decision].bindings):
        raise ValueError("Specify a known --decision and its --field")
    at = parse_utc(doc["requested_at"])
    accepted, evidence = simulate(active, root, doc, ids)
    pending_effect = _impact(accepted, evidence, at)
    audit = _impact(evidence, evidence, at, "gaps")
    groups, skipped = _groups(evidence, index, at, audit["items"], decision, field)
    new = defaultdict(set)
    for row in pending_effect["items"]:
        for gap in row["after"]["gaps"]:
            if gap["state"] == "new":
                new[row["decision"], gap.get("field")].add(row["subject_id"])
    ordered = sorted(groups, key=lambda k: (not new[k], k))
    proposals = []
    for key in ordered[:MAX_GROUPS]:
        focus = new[key].intersection(groups[key])
        group = _group(evidence, at, audit, key, groups[key], focus or set(groups[key]), include_cases)
        group["focus_scope"] = "new_pending_gaps" if focus else "all_triggers"
        proposals.append(group)
    if proposals:
        with db.ws.reader() as conn:
            repair_log.check_position(db.ws, conn, doc)
            entries = rule_history.load(db.ws, conn)
            if entries:
                for group in proposals:
                    for option in group["options"]:
                        candidate = active.data
                        if option["changes"]:
                            candidate, _ = candidate.merge(Changes.model_validate(option["changes"]))
                        option["regression"] = db.regression(conn, candidate, entries)
    report = {k: doc[k] for k in ("workspace", "position", "proposal_id", "base_revision", "base_snapshot_id",
                                  "requested_at", "evaluation_version", "sources_sha256", "counts")}
    report.update(schema_version=FORMAT if include_cases else LEGACY, dry_run=True, semantics_checked=False,
                  state="needs_review" if proposals else "no_proposal", decision=decision, field=field,
                  pending_item_ids=sorted(ids), accepted_snapshot_id=accepted.source.snapshot_id,
                  accepted_effect=doc["impact"]["summary"] if doc["impact"] else None,
                  evidence_snapshot_id=evidence.source.snapshot_id, pending_effect=pending_effect,
                  baseline=audit["summary"]["after"], groups=proposals, skipped=skipped,
                  omitted_groups=[dict(decision=n, field=f) for n, f in ordered[MAX_GROUPS:]])
    return {**report, "comparison_id": digest(report)}
