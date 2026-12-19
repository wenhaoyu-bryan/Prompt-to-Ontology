"""Read-only gap recovery and impact preview, followed by a separately confirmed activation."""

from hashlib import sha256
import sys

from ..runtime import parse_utc
from ..workspace import ApprovalRequired, WorkspaceError
from .declarations import DecisionName
from .model import Changes, Model, RecordId, Relation, canonical
from .source_index import SourceIndex, Sources


class Target(Model):
    decision: DecisionName | None = None
    id: RecordId | None = None

    def check(self, data):
        if self.decision is not None and self.decision not in data.decisions:
            raise ValueError("Unknown repair decision")
        if self.id is not None:
            if not self.decision or (data.decisions[self.decision].subject_type, self.id) not in data.facts:
                raise ValueError("Select an existing --decision and its subject --id")

    def includes(self, item):
        return ((not self.decision or item["decision"] == self.decision)
                and (not self.id or item["subject_id"] == self.id))


def _digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def _risks(impact):
    rows = impact["items"] if impact else []
    return {
        "became_unknown": sum(r["before"]["status"] != "unknown" and r["after"]["status"] == "unknown"
                              for r in rows),
        "new_ambiguities": sum(gap["reason"] == "ambiguous_binding" and gap["state"] == "new"
                               for row in rows for gap in row["after"]["gaps"]),
    }


class Recovery:
    """Consider observed gaps only. The expected rule outcome never selects a source."""

    def __init__(self, data, index):
        self.data = data
        self.index = index
        self.edits = {}
        self.occupied = set()
        for edge in data.relations.values():
            self.occupied.add((edge.type, "out", edge.source_id))
            self.occupied.add((edge.type, "in", edge.target_id))

    def _link(self, kind, gap, select):
        token = kind, gap["direction"], gap["at"]["id"]
        matches = self.index.links[token]
        if token in self.index.blocked:
            return "unresolved_reference"
        if not matches:
            return "no_explicit_source"
        if len(matches) > 1 and select != "exists":
            return "multiple_candidates"
        # Existence supports a set of independently cited edges. Never pick a winner.
        pending = []
        for key in sorted(matches):
            candidate = self._candidate(key)
            if isinstance(candidate, str):
                return candidate
            pending.append(candidate)
        self.edits.update({(True, row.key): row for row, _ in pending})
        return [self._match(row, [claim]) for row, claim in pending]

    def _candidate(self, key):
        kind = key[0]
        claims = self.index.claims[True, key]
        first = claims[0]
        if key in self.data.relations or any(
            c.ends != first.ends or canonical(c.values) != canonical(first.values) for c in claims
        ):
            return "conflicting_link"
        spec = self.data.schema.lookup(kind, relation=True)
        source, target = first.ends
        if (spec.source_type, source) not in self.data.facts or (spec.target_type, target) not in self.data.facts:
            return "missing_endpoint"
        if any(p.required and p.name not in first.values for p in spec.properties):
            return "incomplete_link"
        for side, endpoint, limit in (("out", source, "MANY_TO_ONE"), ("in", target, "ONE_TO_MANY")):
            slot = kind, side, endpoint
            if spec.cardinality in ("ONE_TO_ONE", limit) and (
                slot in self.occupied or len(self.index.links[slot]) > 1
            ):
                return "cardinality_conflict"
        row = Relation(type=kind, id=key[1], source_id=source, target_id=target,
                       properties=first.values, evidence=[first.citation])
        return row, first

    def _property(self, edge, key, prop):
        records = self.data.relations if edge else self.data.facts
        old = records[key]
        claims = self.index.claims[edge, key]
        if not any(prop in c.values for c in claims):
            return "no_explicit_source"
        # A citation is record-level. Do not grant an uncited row credibility for unrelated fields.
        required = {prop}
        if not old.evidence:
            required.update(old.properties)
        matched = []
        values = old.properties.copy()
        for c in claims:
            if edge and c.ends != (old.source_id, old.target_id):
                return "conflicting_link"
            for field, value in c.values.items():
                if field in values and canonical(values[field]) != canonical(value):
                    return "conflicting_value"
                if field in required:
                    if value is None or (isinstance(value, str) and not value.strip()):
                        return "unsupported_value"
                    values[field] = value
            if required.intersection(c.values):
                matched.append(c)
        if not required.issubset({p for c in matched for p in c.values}):
            return "incomplete_citation"
        spec = self.data.schema.lookup(key[0], relation=edge)
        try:
            spec.check(values)
        except ValueError:
            return "unsupported_value"
        row = self.edits.setdefault((edge, key), old.model_copy(deep=True))
        row.properties[prop] = values[prop]
        for c in matched:
            if c.citation not in row.evidence:
                row.evidence.append(c.citation)
        return [self._match(row, matched, prop)]

    @staticmethod
    def _match(row, claims, prop=None):
        return {"record": {"type": row.type, "id": row.id, "kind": "relation" if claims[0].ends else "fact"},
                "property": prop, "evidence": [c.citation.data() for c in claims]}

    def resolve(self, decision, gap):
        reason, _, target = gap["reason"].partition(":")
        if reason == "missing_link":
            binding = self.data.decisions[decision].bindings[gap["field"]]
            return self._link(target, gap, binding.select)
        if reason in ("missing_property", "uncited_property"):
            binding = self.data.decisions[decision].bindings[gap["field"]]
            kind, prop = target.split(".")
            return self._property(bool(binding.edge_property), (kind, gap["at"]["id"]), prop)
        return "manual_review"

    def leads(self, decision, gap):
        if "at" not in gap:
            return {}
        ident = gap["at"]["id"]
        reason, _, target = gap["reason"].partition(":")
        if reason == "missing_link":
            keys = self.index.links[target, gap["direction"], ident]
            possible = [claim for key in sorted(keys) for claim in self.index.claims[True, key]]
        else:
            binding = self.data.decisions[decision].bindings[gap["field"]]
            key = gap["at"]["type"], ident
            possible = [c for c in self.index.claims[bool(binding.edge_property), key]
                        if target.partition(".")[2] in c.values]
        if possible:
            return {"candidates": [c.citation.data() for c in possible[:3]], "more": len(possible) > 3}
        return self.index.leads(ident)

    def changes(self):
        if self.edits:
            return Changes(facts=[v for (edge, _), v in sorted(self.edits.items()) if not edge],
                           relations=[v for (edge, _), v in sorted(self.edits.items()) if edge])


def propose(db, root, scope: Sources, target: Target, at, snapshot_id=None):
    view, data = db.population()
    if snapshot_id is not None and view.ref.snapshot_id != snapshot_id:
        raise WorkspaceError("Repair requires the active snapshot. Recheck the current gaps")
    target.check(data)
    audit = db.impact(None, at=at, expected=view.ref.id, limit=sys.maxsize)
    index = SourceIndex(data, root, scope)
    recovery = Recovery(data, index)
    matches, unresolved = [], []
    for item in audit["items"]:
        if not target.includes(item):
            continue
        for gap in item["after"]["gaps"]:
            entry = {k: item[k] for k in ("decision", "subject_type", "subject_id")}
            entry["gap"] = gap
            result = recovery.resolve(item["decision"], gap)
            if isinstance(result, str):
                leads = recovery.leads(item["decision"], gap)
                unresolved.append({**entry, "reason": result, **leads})
            else:
                matches.extend({**entry, **match} for match in result)
    change = recovery.changes()
    impact = None
    if change:
        impact = db.impact(change, at=at, expected=view.ref.id, source_root=root, limit=sys.maxsize)
    report = {
        "schema_version": "p2o.repair.v1", "workspace": db.ws.name,
        "state": "needs_review" if change else "no_proposal", "dry_run": True,
        "base_revision": view.ref.id, "base_snapshot_id": view.ref.snapshot_id,
        "requested_at": at.isoformat(), "evaluation_version": audit["evaluation_version"],
        "target": target.data(), "scope": scope.data(), "files": len(index.lines), "sources_sha256": index.digest,
        "audited": audit["summary"]["total"], "matches": matches, "unresolved": unresolved,
        "changes": change.data() if change else None, "impact": impact, "risks": _risks(impact),
    }
    return {**report, "proposal_id": _digest(report)}, index


def review(db, root, document, *, excerpts=False):
    """Regenerate every claim. Never dispatch changes read from an untrusted proposal file."""
    if (not isinstance(document, dict) or document.get("schema_version") != "p2o.repair.v1"
            or document.get("workspace") != db.ws.name or not isinstance(document.get("requested_at"), str)
            or not isinstance(document.get("base_snapshot_id"), str)):
        raise ValueError("Expected a local repair proposal for this workspace")
    scope = Sources.model_validate(document.get("scope"))
    target = Target.model_validate(document.get("target"))
    current, index = propose(db, root, scope, target, parse_utc(document["requested_at"]), document["base_snapshot_id"])
    if canonical(current) != canonical(document):
        raise WorkspaceError("Sources, proposal or impact changed. Prepare a new proposal")
    if excerpts:
        citations = {}
        for item in current["matches"] + current["unresolved"]:
            for ref in item.get("evidence") or item.get("candidates") or item.get("mentions", []):
                citations[ref["source"], ref["locator"]] = ref
        current["excerpts"] = [
            {**ref, "text": index.lines[name][int(locator[1:]) - 1]}
            for (name, locator), ref in citations.items()
        ]
    return current


def apply_reviewed(db, root, document, *, approved_id):
    if not approved_id or not isinstance(document, dict) or approved_id != document.get("proposal_id"):
        raise ApprovalRequired("A reviewer must confirm this exact proposal")
    current = review(db, root, document)
    if not current["changes"]:
        raise ApprovalRequired("No supported changes to approve")
    result = db.apply(Changes.model_validate(current["changes"]), expected=current["base_revision"],
                      candidate=current["impact"]["snapshot_id"], source_root=root)
    return {"schema_version": "p2o.repair-result.v1", "workspace": db.ws.name, "state": "applied",
            "proposal_id": approved_id, **result}
