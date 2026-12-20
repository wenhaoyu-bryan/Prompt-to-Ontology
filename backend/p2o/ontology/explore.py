"""Read-only discovery over a verified snapshot. Connectivity alone never proves a decision."""

from collections import Counter, deque
from functools import cached_property
from itertools import islice

from ..execution import SnapshotRequestError, SubjectNotFoundError
from .declarations import Definition
from .evaluation import Graph
from .model import Key, Population, Relation


MAX_EDGE_VISITS = 50_000


def _fields(expr):
    """Visit every branch of a validated condition, including short-circuited ones."""
    if "field" in expr:
        yield expr["field"]
    elif "not" in expr:
        yield from _fields(expr["not"])
    else:
        for part in next(iter(expr.values())):
            yield from _fields(part)


def rule_fields(rule):
    fields = set(_fields(rule.require))
    if rule.when:
        fields.update(_fields(rule.when))
    return fields


def _page(rows, limit, offset):
    items = list(islice(rows, offset, offset + limit + 1))
    return {"items": items[:limit], "next_offset": offset + limit if len(items) > limit else None}


class Explorer:
    def __init__(self, data: Population):
        self.data = data
        self.links = {link.name: link for link in data.schema.link_types}

    @cached_property
    def graph(self):
        return Graph(self.data)

    def _fact(self, key: Key):
        if key not in self.data.facts:
            self.data.schema.lookup(key[0])
            raise SubjectNotFoundError(f"Missing {key[0]}/{key[1]} in this snapshot")
        return self.data.facts[key].data()

    def _edge(self, edge: Relation):
        spec = self.links[edge.type]
        return {**edge.data(), "source_type": spec.source_type, "target_type": spec.target_type}

    @cached_property
    def samples(self):
        ids = {}
        for kind, ident in sorted(self.data.facts):
            sample = ids.setdefault(kind, [])
            if len(sample) < 3:
                sample.append(ident)
        return ids

    def _decision(self, definition: Definition):
        return {"name": definition.name, "subject_type": definition.subject_type,
                "sample_ids": self.samples.get(definition.subject_type, []),
                "rule_ids": [rule.id for rule in definition.policy.rules]}

    def overview(self):
        facts = Counter(k for k, _ in self.data.facts)
        edges = Counter(k for k, _ in self.data.relations)
        return {
            "object_types": [
                {**t.model_dump(), "count": facts[t.name], "sample_ids": self.samples.get(t.name, [])}
                for t in sorted(self.data.schema.object_types, key=lambda t: t.name)
            ],
            "link_types": [
                {**t.model_dump(), "count": edges[name]}
                for name, t in sorted(self.links.items())
            ],
            "decisions": [self._decision(d) for _, d in sorted(self.data.decisions.items())],
        }

    def search(self, text, *, kind, limit, offset):
        term = text.strip().casefold()
        if not term:
            raise SnapshotRequestError("Supply nonblank search text")

        def matches(*values):
            return any(term in str(v).casefold() for v in values)

        def rows():
            for category, records in (("object", self.data.facts), ("relation", self.data.relations)):
                if kind and kind != category:
                    continue
                for key, row in sorted(records.items()):
                    extra = ()
                    if category == "relation":
                        spec = self.links[row.type]
                        extra = (row.source_id, row.target_id, spec.source_type, spec.target_type)
                    if matches(*key, *extra, *row.properties, *row.properties.values()):
                        record = self._edge(row) if category == "relation" else row.data()
                        yield {"kind": category, "record": record}
            if kind in (None, "decision"):
                for _, definition in sorted(self.data.decisions.items()):
                    if matches(definition.model_dump_json(exclude_defaults=True)):
                        yield {"kind": "decision", "record": self._decision(definition)}

        return _page(rows(), limit, offset)

    def rules(self, *, subject=None, link=None, decision=None, limit, offset):
        """Find policies by subject or dependency, even when a required link is missing."""
        if subject is not None:
            self.data.schema.lookup(subject)
        if link is not None:
            self.data.schema.lookup(link, relation=True)
        if decision is not None and decision not in self.data.decisions:
            raise SnapshotRequestError(f"Unknown decision {decision} in this snapshot")

        def rows():
            for name, d in sorted(self.data.decisions.items()):
                if decision is not None and name != decision:
                    continue
                dependencies = []
                for rule in d.policy.rules:
                    fields = rule_fields(rule)
                    links = {s.link for f in fields for s in d.bindings[f].path}
                    types = {d.subject_type}
                    for k in links:
                        types.update((self.links[k].source_type, self.links[k].target_type))
                    if (subject is None or subject in types) and (link is None or link in links):
                        dependencies.append({"rule_id": rule.id, "fields": sorted(fields),
                                             "object_types": sorted(types), "link_types": sorted(links)})
                if dependencies:
                    yield {**self._decision(d), "matched_rules": dependencies,
                           "definition": d.model_dump(exclude_none=True)}

        return _page(rows(), limit, offset)

    def neighbors(self, start: Key, *, direction, link, limit, offset):
        focus = self._fact(start)
        if link is not None:
            self.data.schema.lookup(link, relation=True)
        rows = ({"direction": side, "relation": self._edge(edge), "object": self._fact(other)}
                for side, edge, other in self.graph.neighbors(start, direction, link))
        return {"focus": focus, "direction": direction, "link": link,
                "decisions": [self._decision(d) for _, d in sorted(self.data.decisions.items())
                              if d.subject_type == start[0]], **_page(rows, limit, offset)}

    def path(self, start: Key, end: Key, *, direction, link, max_hops):
        """BFS by typed identity. A partial search must not claim disconnection."""
        self._fact(start)
        self._fact(end)
        if link is not None:
            self.data.schema.lookup(link, relation=True)
        if not 1 <= max_hops <= 32:
            raise SnapshotRequestError("Expected --max-hops 1-32")
        scope = {"direction": direction, "link": link, "max_hops": max_hops,
                 "start": {"type": start[0], "id": start[1]}, "end": {"type": end[0], "id": end[1]}}
        parents = {start: None}
        queue = deque([(start, 0)])
        visits = 0

        def result(status, reason=None):
            objects, steps = [], []
            if status == "found":
                node = end
                objects.append(self._fact(node))
                while node != start:
                    node, side, edge = parents[node]
                    steps.append({"direction": side, "relation": self._edge(edge)})
                    objects.append(self._fact(node))
            return {**scope, "status": status, "limit_reason": reason, "edge_visits": visits,
                    "hops": len(steps) if objects else None, "objects": objects[::-1], "steps": steps[::-1]}

        if start == end:
            return result("found")
        while queue:
            current, depth = queue.popleft()
            for side, edge, other in self.graph.neighbors(current, direction, link):
                if visits >= MAX_EDGE_VISITS:
                    return result("limit_reached", "edge_visits")
                visits += 1
                if other in parents:
                    continue
                # BFS has exhausted every shorter route by the time the first boundary node is popped.
                if depth == max_hops:
                    return result("limit_reached", "max_hops")
                parents[other] = current, side, edge
                if other == end:
                    return result("found")
                queue.append((other, depth + 1))
        return result("unreachable")
