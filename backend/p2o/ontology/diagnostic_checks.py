"""Read-only probes for gaps observed by the decision evaluator. No rule rewriting."""

from collections import Counter

from .evaluation import BoundValues, Query, evaluate_policy
from .evidence import line_digest
from .model import canonical


def _finding(category, code, confidence, action, **details):
    return dict(category=category, code=code, confidence=confidence, next_step=action, **details)


def _citation_state(index, citation):
    """Only check bytes already inside the user's selected source set."""
    if citation.source not in index.lines:
        return "outside_scope"
    if not citation.sha256:
        return "unpinned"
    try:
        actual = line_digest(citation, index.lines.__getitem__)
    except ValueError:
        return "invalid_locator"
    return "verified" if actual == citation.sha256 else "changed"


def _probe(definition, values, rule_ids):
    trace, verdict = evaluate_policy(definition, values)
    return {"status": verdict.status, "rule_outcomes": {
        rule.id: rule.outcome for rule in trace.results if rule.id in rule_ids
    }}


def _ambiguity(engine, index, result, gap):
    """Vary one input per complete path, leaving all other inputs under normal resolution."""
    field = gap["field"]
    definition = engine.data.decisions[result.decision]
    subject = engine.data.facts[definition.subject_type, result.subject_id]
    observed = result.evidence.bindings[field]
    paths = observed.paths
    complete = [p for p in paths if not p.gap]
    probes = {}
    states, statuses = Counter(), Counter()
    samples = []
    for path in complete:
        key = canonical(path.value)
        if key not in probes:
            values = BoundValues(engine.graph, subject, definition)
            values[field] = path.value
            probes[key] = _probe(definition, values, gap["rule_ids"])
        statuses[probes[key]["status"]] += 1
        route = []
        for ref in path.links:
            edge = engine.data.relations[ref.key]
            for citation in edge.evidence:
                states[_citation_state(index, citation)] += 1
            route.append({**ref.data(), "citation": edge.evidence[0].data()})
        sample = {"links": route, "endpoint": path.endpoint.data(), "value": path.value, **probes[key]}
        if len(samples) < 2:
            samples.append(sample)
        elif samples[0]["value"] == samples[1]["value"] and path.value != samples[0]["value"]:
            samples[1] = sample
    stats = {
        "paths": len(paths), "complete_paths": len(complete),
        "distinct_targets": len({p.endpoint.key for p in complete}), "distinct_values": len(probes),
        "path_status_counts": dict(statuses), "path_examples": samples,
        "rule_outcomes_differ": len({canonical(p["rule_outcomes"]) for p in probes.values()}) > 1,
        "link_citation_checks": dict(states),
        "steps": [{**step.model_dump(), "cardinality": engine.graph.links[step.link].cardinality}
                  for step in observed.binding.path],
    }
    if len(complete) != len(paths):
        return _finding("inconclusive", "incomplete_paths", "unresolved",
                        "Resolve missing steps or values before interpreting multiplicity.", **stats)
    if states["changed"] or states["invalid_locator"]:
        return _finding("inconclusive", "stale_path_evidence", "unresolved",
                        "Recheck the changed path citations before interpreting multiplicity.", **stats)
    if states["outside_scope"] or states["unpinned"]:
        return _finding("inconclusive", "unverified_path_evidence", "unresolved",
                        "Verify the original link citations before attributing ambiguity to the rule.", **stats)
    if observed.binding.select == "consensus":
        return _finding("rule_design", "conflicting_path_values", "review",
                        "The paths disagree. Check the values and the requirement for consensus.", **stats)
    return _finding("rule_design", "single_path_assumption", "review",
                    "Check whether the decision needs a unique path, a narrower role or a set of targets. "
                    "Keep supported links until the owner clarifies the requirement.", **stats)


def _alternative(engine, index, result, gap):
    """An exact logical field name, observed on the same record and corroborated by the source."""
    field = gap["field"]
    definition = engine.data.decisions[result.decision]
    observed = result.evidence.bindings[field]
    binding = observed.binding
    if len(observed.paths) != 1 or binding.select != "one":
        return None
    edge = bool(binding.edge_property)
    owner = gap["at"]
    key = owner["type"], owner["id"]
    row = (engine.data.relations if edge else engine.data.facts)[key]
    if field not in row.properties:
        return None
    claims = [c for c in index.claims[edge, key] if field in c.values]
    if not claims:
        return None
    if any(canonical(c.values[field]) != canonical(row.properties[field]) or
           (edge and c.ends != (row.source_id, row.target_id)) for c in claims):
        return _finding("inconclusive", "conflicting_alternative", "unresolved",
                        "Reconcile the alternative field with the original record before testing a binding.",
                        evidence=[c.citation.data() for c in claims[:3]])
    part = "edge_property" if edge else "property"
    alternative = binding.model_copy(update={part: field})
    check = definition.model_copy(update={"bindings": {**definition.bindings, field: alternative}})
    try:
        check.validate_schema(engine.data.schema)
    except ValueError:
        return None
    subject = engine.data.facts[definition.subject_type, result.subject_id]
    probe = _probe(check, BoundValues(engine.graph, subject, check), gap["rule_ids"])
    return _finding("field_binding", "alternate_property", "review",
                    "Check the field definition against the cited source before changing the binding.",
                    alternative=alternative.model_dump(exclude_none=True), probe=probe,
                    evidence=[claims[0].citation.data()])


def diagnose_gap(engine, index, at, trigger, matches, problem):
    """Distinguish an observed omission from hypotheses about business intent."""
    name, ident, gap = trigger["decision"], trigger["subject_id"], trigger["gap"]
    reason = gap["reason"].split(":", 1)[0]
    definition = engine.data.decisions[name]
    base = dict(trigger)
    if "field" in gap:
        base["binding"] = definition.bindings[gap["field"]].model_dump(exclude_none=True)
    if matches:
        base["candidates"] = matches
        if reason == "missing_link":
            finding = _finding("missing_relation", "explicit_link_not_loaded", "observed",
                               "Review the cited link and preview its impact on other decisions.")
        elif reason == "missing_property":
            finding = _finding("inconclusive", "source_value_not_loaded", "observed",
                               "A matching value exists. Check ingestion before changing the binding.")
        else:
            finding = _finding("inconclusive", "citation_not_attached", "observed",
                               "Review the source before attaching the missing record citation.")
        return {**base, **finding}

    cause = problem["reason"]
    base["source_check"] = problem
    if reason == "no_applicable_rules":
        return {**base, **_finding("rule_design", "no_applicable_rules", "review",
                                  "Check whether this subject should be in scope. All rule conditions skipped it.")}
    if reason == "ambiguous_binding" or (reason == "missing_property" and cause == "no_explicit_source"):
        result, = engine.run(Query(name, (ident,), at)).decisions
        base["status"] = result.status
        if reason == "ambiguous_binding":
            return {**base, **_ambiguity(engine, index, result, gap)}
        alternative = _alternative(engine, index, result, gap)
        if alternative:
            return {**base, **alternative}
    if cause == "no_explicit_source":
        return {**base, **_finding("missing_source", cause, "scope_only",
                                  "Check source coverage or obtain the relevant record. Mentions prove no link.")}
    return {**base, **_finding("inconclusive", cause, "unresolved",
                              "Inspect conflicting, incomplete or ambiguous source records before deciding.")}
