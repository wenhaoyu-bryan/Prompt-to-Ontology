"""Generate schema-valid, synthetic decision questions in memory, independently of answer keys."""

from collections import Counter
from datetime import date, timedelta
from itertools import combinations
import math

from ..declarative import compare_value
from .evaluation import BoundValues, Graph, evaluate_policy
from .model import Changes, Evidence, Identity, canonical
from .repair_selection import digest


MAX_SUBJECTS = 8


def _bounds(prop, threshold):
    if prop.type == "integer":
        yield "below", math.ceil(threshold) - 1
        if int(threshold) == threshold:
            yield "at", int(threshold)
        yield "above", math.floor(threshold) + 1
    elif prop.type == "number":
        if type(threshold) is int and abs(threshold) >= 2 ** 53:
            yield "below", threshold - 1
            yield "at", threshold
            yield "above", threshold + 1
        else:
            yield "below", math.nextafter(threshold, -math.inf)
            yield "at", threshold
            yield "above", math.nextafter(threshold, math.inf)


def _values(prop, test, observed):
    """Sample both sides of the original predicate. Never widen a closed vocabulary."""
    literals = test["value"] if test["op"] == "in" else [test["value"]]
    candidates = [*observed, *literals]
    if prop.type == "enum":
        candidates.extend(prop.enum_values)
    elif prop.type == "boolean":
        candidates.extend([True, False])
    elif prop.type in ("integer", "number"):
        for value in literals:
            candidates.extend(v for _, v in _bounds(prop, value))
    else:
        # More distinct candidates than the maximum number of occupied literals.
        for i in range(len(literals) + 2):
            if prop.type == "string":
                candidates.append(f"synthetic-value-{i}")
            else:
                day = (date(2000, 1, 1) + timedelta(days=i)).isoformat()
                candidates.append(day if prop.type == "date" else day + "T00:00:00Z")
    buckets = {True: [], False: []}
    for value in candidates:
        if not prop.accepts(value) or (isinstance(value, float) and not math.isfinite(value)):
            continue
        bucket = buckets[compare_value(value, test["op"], test["value"])]
        if len(bucket) < 2 and value not in bucket:
            bucket.append(value)
    return buckets[True], buckets[False]


def _plans(prop, test, observed, limits):
    """A pair assigns the first owner one value and all remaining owners the other."""
    yield "no_path", []
    if not test:
        yield "equal_values", [observed[0], observed[0]]
        limits["no_direct_comparison"] += 1
        return
    yes, no = _values(prop, test, observed)
    if not yes or not no:
        limits["no_matching_value" if not yes else "no_failing_value"] += 1
    if yes and no:
        yield "mixed", [yes[0], no[0]]
    for label, values in (("match", yes), ("miss", no)):
        if values:
            yield "single_" + label, [values[0]]
            yield "same_" + label, [values[0], values[0]]
        if len(values) > 1 and label == "match":
            yield "different_matches", values
    if not prop.required:
        yield "partial", [(yes or no)[0], None]
        if yes and no:
            yield "partial_miss", [no[0], None]
    if test["op"] != "in":
        for kind, value in _bounds(prop, test["value"]):
            if not isinstance(value, float) or math.isfinite(value):
                yield kind, [value]


def _edit(record, attributes):
    # A hypothetical property has no real citation, even in a saved regression fixture.
    values = record.properties.copy()
    for name, value in attributes.items():
        if value is None:
            values.pop(name, None)
        else:
            values[name] = value
    return record.model_copy(update={"properties": values,
                                     "evidence": [Evidence(source="synthetic://rule-test", locator="trial")]})


def _graphs(engine, definitions, field, subject, limits):
    original = definitions["keep"]
    data = engine.data
    binding = original.bindings[field]
    prop = binding.resolve(data.schema, original.subject_type)
    edge = bool(binding.edge_property)
    records = data.relations if edge else data.facts
    routes = list(engine.graph.walk(subject, binding))
    # Parallel paths may share an endpoint. Each actual property owner gets one value.
    owners = list(dict.fromkeys(route[-1].key if edge else key for key, route, _ in routes))
    tests = [r.require for r in original.policy.rules if r.require.get("field") == field]
    test = tests[0] if len(tests) == 1 else None
    if "rebind" in definitions:
        alternative = definitions["rebind"].bindings[field].resolve(data.schema, original.subject_type)
        row = records[owners[0]]
        if not test:
            limits["no_direct_comparison"] += 1
            return
        other = row.properties[alternative.name]
        yes, no = _values(prop, test, [other])
        for kind, value in [("original_match", yes), ("original_miss", no)]:
            if not value:
                limits["no_" + kind] += 1
                continue
            inputs = {prop.name: value[0], alternative.name: other}
            simulated = _edit(row, inputs)
            delta = Changes(relations=[simulated]) if edge else Changes(facts=[simulated])
            yield kind, inputs, Graph(data.merge(delta)[0]), delta
        return

    observed = [records[key].properties[prop.name] for key in owners]
    for kind, values in _plans(prop, test, observed, limits):
        if len(owners) == 1 and len(values) == 2 and values[0] != values[1]:
            limits["shared_owner"] += 1
            continue
        removed = set()
        if not values:
            removed = {route[0].key for _, route, _ in routes}
        elif len(values) == 1:
            # Preserve the first complete route. Joins or cycles can prevent isolating it.
            keep = {r.key for r in routes[0][1]}
            for _, route, _ in routes[1:]:
                for link in route:
                    if link.key not in keep:
                        removed.add(link.key)
                        break
        edits = [_edit(records[key], {prop.name: values[min(i, 1)]})
                 for i, key in enumerate(owners if len(values) == 2 else owners[:len(values)])]
        delta = Changes(facts=[] if edge else edits, relations=edits if edge else [],
                        remove_relations=[Identity(type=t, id=i) for t, i in sorted(removed)])
        graph = Graph(data.merge(delta)[0])
        paths = list(graph.walk(subject, binding))
        if len(values) == 1 and (len(paths) != 1 or paths[0][2]):
            limits["cannot_isolate_one_path"] += 1
            continue
        yield kind, {"property": prop.name, "paths": len(paths) if values else 0,
                     "owners": len(owners) if len(values) == 2 else len(values), "values": values}, graph, delta


def _question(name, ident, field, inputs, *, rebind):
    if rebind:
        scenario = "the same record has " + " and ".join(
            f"{key} = {canonical(value)}" for key, value in inputs.items())
    elif not inputs["paths"]:
        scenario = f"there is no path for {field}"
    else:
        values = inputs["values"]
        attr = inputs["property"]
        if inputs["paths"] == 1:
            scenario = f"the only path has {attr} = {canonical(values[0])}"
        elif values[0] == values[1]:
            scenario = f"all {inputs['paths']} paths have {attr} = {canonical(values[0])}"
        else:
            other = "lack that property" if values[1] is None else "have " + canonical(values[1])
            scenario = f"one record has {attr} = {canonical(values[0])} and the others {other}"
    return f"If {scenario}, should {name} for {canonical(ident)} pass, fail or remain unknown?"


def trials(engine, group, definitions, selected, limits):
    """Pair each question with its exact input mutation so publishing can freeze it."""
    name, field = group["decision"], group["field"]
    for ident in selected:
        subject = group["subject_type"], ident
        for kind, inputs, graph, delta in _graphs(engine, definitions, field, subject, limits):
            spec = dict(decision=name, subject_type=subject[0], subject_id=ident, field=field,
                        scenario=kind, inputs=inputs)
            key = digest([engine.source.snapshot_id, spec])
            prompt = _question(name, ident, field, inputs, rebind="rebind" in definitions)
            yield dict(**spec, question_id=key, question=prompt, expected=None), graph, delta


def generate(engine, group, definitions, focus):
    """Score candidate policies on identical shadow inputs. Never suggest a correct answer."""
    limits = Counter()
    questions = []
    selected = sorted(focus)[:MAX_SUBJECTS]
    for case, graph, _ in trials(engine, group, definitions, selected, limits):
        subject = case["subject_type"], case["subject_id"]
        results = {}
        for label, policy in definitions.items():
            bound = BoundValues(graph, graph.objects[subject], policy)
            _, verdict = evaluate_policy(policy, bound)
            results[label] = verdict.status
        questions.append(dict(**case, verdicts=results))
    pairs = []
    for a, b in combinations(definitions, 2):
        observed = sum(r["verdicts"][a] != r["verdicts"][b] for r in group["disagreements"])
        examples = [q for q in questions if q["verdicts"][a] != q["verdicts"][b]]
        pairs.append(dict(options=[a, b], observed_differences=observed, synthetic_differences=len(examples),
                          witness_id=examples[0]["question_id"] if examples else None,
                          status="observed" if observed else "counterexample" if examples else "unresolved"))
    return dict(synthetic=True, subjects=selected, omitted_subjects=len(focus) - len(selected),
                limitations=dict(limits), pairs=pairs, questions=questions)
