"""Compare local citations with the approved text pins. Source files are never executed."""

from collections import Counter
from functools import lru_cache
from hashlib import sha256

from .evaluation import BoundValues, Graph
from .evidence import line_range, source_reader
from .model import Evidence


def inspector(root, *, read=None):
    read = read or source_reader(root)

    @lru_cache(maxsize=32)
    def positions(source, width):
        """Index equal-length windows once per document. Keep two hits to detect ambiguity."""
        lines = read(source)
        found = {}
        for i in range(len(lines) - width + 1):
            value = sha256("\n".join(lines[i:i + width]).encode()).hexdigest()
            hits = found.setdefault(value, [])
            if len(hits) < 2:
                hits.append(f"L{i + 1}" if width == 1 else f"L{i + 1}-L{i + width}")
        return found

    def inspect(citation, *, excerpts=False):
        result = {"citation": citation.data()}
        if not citation.sha256:
            return dict(result, status="unpinned")
        try:
            first, last = line_range(citation)
            lines = read(citation.source)
        except FileNotFoundError:
            return dict(result, status="missing")
        except (OSError, ValueError):
            # Includes invalid UTF-8, non-line sources and paths outside the approved root.
            return dict(result, status="unreadable")
        text = "\n".join(lines[first - 1:last]) if last <= len(lines) else ""
        actual = sha256(text.encode()).hexdigest() if text.strip() else None
        if actual == citation.sha256:
            return dict(result, status="unchanged")
        hits = positions(citation.source, last - first + 1).get(citation.sha256, [])
        if len(hits) > 1:
            return dict(result, status="ambiguous")
        if hits:
            return dict(result, status="moved", observed=dict(result["citation"], locator=hits[0]))
        if not actual:
            return dict(result, status="removed")
        if excerpts:
            result["untrusted_excerpt"] = text
        return dict(result, status="changed", observed=dict(result["citation"], sha256=actual))

    return inspect


def _affected(data, changed):
    """Find current rule reads of a changed record, without modifying frozen test inputs."""
    graph = Graph(data)
    for name, definition in sorted(data.decisions.items()):
        for (kind, key), subject in sorted(data.facts.items()):
            if kind != definition.subject_type:
                continue
            values = BoundValues(graph, subject, definition)
            trace = definition.policy.evaluate(values)
            indices = set()
            rules = set()
            for rule in trace.results:
                reads = set(changed.get(("fact", subject.key), ()))
                for field in rule.facts:
                    for path in values.fields[field].paths:
                        reads.update(changed.get(("fact", path.endpoint.key), ()))
                        for edge in path.links:
                            link = graph.links[edge.type]
                            record = data.relations[edge.key]
                            reads.update(changed.get(("relation", edge.key), ()))
                            reads.update(changed.get(("fact", (link.source_type, record.source_id)), ()))
                            reads.update(changed.get(("fact", (link.target_type, record.target_id)), ()))
                if reads:
                    indices.update(reads)
                    rules.add(rule.id)
            if indices:
                yield dict(decision=name, subject_type=kind, subject_id=key, rule_ids=sorted(rules),
                           records=sorted(indices))


def _pending_links(entries, inspect):
    """A simulated route can be stale even though the live graph never used it."""
    counts, changes, untracked = Counter(), [], []
    for entry in entries:
        suite = entry["suite"]
        if not suite:
            continue
        if "pending_links" not in suite and entry["origin"].get("pending_item_ids"):
            untracked.append(entry["version"])
        for link in suite.get("pending_links", []):
            issues = []
            for citation in link["evidence"]:
                check = inspect(Evidence.model_validate(citation))
                counts[check["status"]] += 1
                if check["status"] != "unchanged":
                    issues.append(check)
            if issues:
                changes.append(dict(version=entry["version"], item_id=link["item_id"],
                                    decision=entry["decision"], field=entry["origin"]["field"],
                                    question_ids=link["question_ids"], sources=issues))
    return dict(counts=dict(counts), changes=changes, untracked_versions=untracked)


def evidence_report(data, root, entries):
    """Data edits require evidence review. They never authorize a change of answers."""
    inspect = inspector(root)
    indexed = {}
    records = []
    counts = Counter()
    for kind, rows in (("fact", data.facts), ("relation", data.relations)):
        for key, row in sorted(rows.items()):
            changes = []
            if not row.evidence:
                counts["uncited_records"] += 1
            for citation in row.evidence:
                check = inspect(citation)
                counts[check["status"]] += 1
                if check["status"] != "unchanged":
                    changes.append(check)
            if changes:
                indexed[kind, key] = (len(records),)
                records.append(dict(kind=kind, type=row.type, id=row.id, sources=changes))
    pending = _pending_links(entries, inspect)
    return dict(counts=dict(counts), records=records, affected=list(_affected(data, indexed)) if indexed else [],
                simulated_links=pending, action="review_evidence" if records or pending["changes"] else "none")
