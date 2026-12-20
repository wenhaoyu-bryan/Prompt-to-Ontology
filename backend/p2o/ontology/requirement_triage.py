"""Build a complete, deterministic review queue. A group is a reading aid, never an approval."""

from collections import Counter, defaultdict
from itertools import combinations
from typing import Annotated, Literal

from pydantic import Field

from ..workspace import WorkspaceError
from . import repair_log, requirement_discovery as discovery
from .model import Model, RecordId
from .repair_selection import digest
from .requirement_semantics import classify, comparison, compatible, meaning, metadata, norm
from .source_index import SourceIndex, Sources


Identifier = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Category = Literal["business", "historical", "opinion", "uncertain"]


class Label(Model):
    candidate_id: Identifier
    category: Category
    reason: RecordId


class Pair(Model):
    left: Identifier
    right: Identifier
    relation: Literal["equivalent", "conflict", "related"]
    reason: RecordId


class Analysis(Model):
    """Agent interpretations can only reference current, independently verifiable candidate IDs."""

    format: Literal["p2o.triage-analysis.v1"]
    corpus_id: Identifier
    labels: list[Label] = Field(default_factory=list, max_length=2000)
    pairs: list[Pair] = Field(default_factory=list, max_length=5000)


def _interpret(rows, corpus_id, analysis):
    pairs = {}
    if analysis is None:
        return pairs
    if analysis.corpus_id != corpus_id:
        raise WorkspaceError("Stale analysis. Run triage again on the current corpus")
    for label in analysis.labels:
        row = rows.get(label.candidate_id)
        if not row or "agent_label" in row:
            raise ValueError("Each label must refer to one distinct candidate in this corpus")
        row["agent_label"] = label.data()
        if (row["category"] != label.category and row["category"] not in ("historical", "opinion")
                and row["basis"] not in ("scope_to_verify", "unconfirmed_document", "unconfirmed_section")):
            # The agent can escalate ambiguity but cannot silently bury a rule or resurrect a retired one.
            row["category"] = label.category if row["category"] == "uncertain" else "uncertain"
    for pair in analysis.pairs:
        key = tuple(sorted((pair.left, pair.right)))
        if pair.left == pair.right or not set(key) <= rows.keys() or key in pairs:
            raise ValueError("A pair requires two distinct current candidates and a single interpretation")
        pairs[key] = pair.data()
    return pairs


def _auto_key(row, signature):
    item = row["candidate"]
    pin = item["rule"]["citation"]
    # Without a known subject, collapse literal repetitions only within the same section of the same file.
    if not signature.scope:
        scope_check = row["classification_source"]["text"] if row["basis"] == "scope_to_verify" else None
        return row["category"], pin["source"], item["context_id"], scope_check, norm(item["rule"]["text"])
    if row["category"] == "business" and signature.polarity != "unknown" and signature.action:
        return row["category"], signature.key
    return row["category"], signature.guard, norm(item["rule"]["text"])


def _groups(rows, signatures, annotations):
    buckets = defaultdict(list)
    for key, row in rows.items():
        buckets[_auto_key(row, signatures[key])].append(key)
    # An explicit disagreement must stay visible even when normalisation would group both lines.
    split = {i for pair, note in annotations.items() if note["relation"] != "equivalent" for i in pair}
    groups = []
    for members in buckets.values():
        rest = [i for i in members if i not in split]
        if rest:
            groups.append(rest)
        groups.extend([i] for i in members if i in split)

    # Only join proposals backed by every pair. A-B and B-C alone say nothing about A-C.
    owners = {i: group for group in groups for i in group}
    for pair, note in sorted(annotations.items()):
        if note["relation"] != "equivalent":
            continue
        left, right = (owners[k] for k in pair)
        if left is right:
            continue
        if any(rows[i]["category"] != "business" for i in pair):
            continue
        if all(annotations.get(tuple(sorted((i, j))), {}).get("relation") == "equivalent"
               and compatible(signatures[i], signatures[j]) for i in left for j in right):
            for i in right:
                owners[i] = left
            left.extend(right)
            right.clear()
    return [sorted(g, key=lambda i: rows[i]["offset"]) for g in groups if g]


def _make_group(members, signatures, rows):
    if len(members) == 1:
        kind = "single"
    elif not signatures[members[0]].scope:
        kind = "repeated_wording"
    elif len({norm(rows[k]["candidate"]["rule"]["text"]) for k in members}) == 1:
        kind = "duplicate"
    elif len({signatures[k].key for k in members}) == 1:
        kind = "normalized_equivalence"
    else:
        kind = "agent_equivalence"
    return dict(group_id=digest(sorted(members)), kind=kind, members=members,
                category=rows[members[0]]["category"], comparisons=[])


def _compare(groups, rows, signatures, annotations):
    owner = {i: g for g in groups for i in g["members"]}
    pairs = {}
    # A paraphrase can match an opposing clause even when the group's first wording does not.
    representatives = {}
    for key, group in owner.items():
        representatives.setdefault((group["group_id"], signatures[key].key), key)
    frequency = Counter(t for i in representatives.values() for t in signatures[i].tokens)
    for left, right in combinations(representatives.values(), 2):
        if owner[left] is owner[right]:
            continue
        a, b = signatures[left], signatures[right]
        signal = comparison(a, b)
        if not signal and min(len(a.tokens), len(b.tokens)) >= 4:
            common = a.tokens & b.tokens
            if (4 * len(common) >= len(a.tokens) + len(b.tokens)
                    and sum(frequency[t] <= 12 for t in common) >= 3):
                signal = "shared_phrases"
        if signal:
            pairs[tuple(sorted((left, right)))] = signal
            if len(pairs) > 10000:
                raise ValueError("Too many comparisons to review. Narrow the source directory")
    for key in annotations:
        pairs.setdefault(key, comparison(*(signatures[i] for i in key)))

    findings = []
    for (left, right), signal in sorted(pairs.items()):
        first, second = owner[left], owner[right]
        note = annotations.get((left, right))
        if first is second:
            if note:
                first.setdefault("agent_links", []).append(note)
            continue
        a, b = signatures[left], signatures[right]
        relation = note["relation"] if note else None
        categories = {first["category"], second["category"]}
        original_business = all(rows[i]["inferred_category"] == "business" for i in (left, right))
        if categories & {"opinion", "historical"}:
            kind = "background"
        elif not a.scope or a.guard != b.guard:
            kind = "check_scope"
        elif "uncertain" in categories and not original_business:
            kind = "check_intent"
        elif signal in ("opposite_obligations", "different_values", "different_bounds") or relation == "conflict":
            kind = "possible_conflict"
        elif relation == "equivalent":
            kind = "check_equivalence"
        else:
            kind = "related"
        finding = dict(left=left, right=right, kind=kind, signal=signal, agent=note)
        for g in (first, second):
            g["comparisons"].append(len(findings))
        findings.append(finding)
        if len(findings) > 10000:
            raise ValueError("Too many comparisons to review. Narrow the source directory")
    return findings


def _rank(group, rows, findings):
    kinds = {findings[n]["kind"] for n in group["comparisons"]}
    if "possible_conflict" in kinds:
        return "P0", "resolve_conflict"
    if group["category"] in ("historical", "opinion"):
        return "P3", "retain_as_context"
    if group["category"] == "uncertain":
        return "P2", "verify_intent"
    if not rows[group["members"][0]]["candidate"]["applies_to"]:
        return "P2", "clarify_scope"
    return "P1", "review_group" if len(group["members"]) > 1 else "review_requirement"


def triage(db, conn, root, *, analysis=None, index=None):
    view = db._current(conn, None)
    index = index or SourceIndex(view, root, Sources())
    rows, signatures = {}, {}
    headers = {name: metadata(name, lines) for name, lines in index.lines.items()}
    for n, source in enumerate(discovery.scan(index, None, Counter())):
        if n >= 2000:
            raise ValueError("More than 2000 candidates. Choose a smaller review scope")
        item = discovery._draft(*source)
        key = item["candidate_id"]
        header = headers[source[0]]
        category, basis, evidence = classify(item, source, header)
        signature = meaning(item, unresolved=basis == "scope_to_verify")
        signatures[key] = signature
        rows[key] = dict(offset=n, candidate=item, category=category, inferred_category=category,
                         basis=basis, classification_source=evidence, source_status=header.get("status"),
                         comparison_basis=dict(scope=signature.scope, polarity=signature.polarity,
                                               action_pattern=signature.action, values=list(signature.values)))
    base = dict(workspace=db.ws.name, base_revision=view.ref.id, base_snapshot_id=view.ref.snapshot_id,
                position=repair_log.position(db.ws, conn), sources_sha256=index.digest, documents=len(index.lines))
    corpus_id = digest(dict(base, candidate_ids=list(rows)))
    hints = Analysis.model_validate(analysis) if analysis is not None else None
    annotations = _interpret(rows, corpus_id, hints)
    groups = [_make_group(group, signatures, rows) for group in _groups(rows, signatures, annotations)]
    findings = _compare(groups, rows, signatures, annotations)
    for g in groups:
        g["priority"], g["action"] = _rank(g, rows, findings)
    groups.sort(key=lambda g: (g["priority"], -len(g["members"]), rows[g["members"][0]]["offset"]))
    counts = dict(candidates=len(rows), groups=len(groups), grouped_occurrences=len(rows) - len(groups),
                  categories=dict(Counter(r["category"] for r in rows.values())),
                  priorities=dict(Counter(g["priority"] for g in groups)),
                  grouping=dict(Counter(g["kind"] for g in groups)),
                  comparisons=dict(Counter(p["kind"] for p in findings)))
    report = dict(schema_version="p2o.triage.v1", **base, corpus_id=corpus_id, counts=counts, groups=groups,
                  comparisons=findings, candidates=rows, analysis=hints.data() if hints else None,
                  semantics_checked=False, dry_run=True, state="needs_review" if rows else "no_candidates")
    return dict(report, queue_id=digest(report))
