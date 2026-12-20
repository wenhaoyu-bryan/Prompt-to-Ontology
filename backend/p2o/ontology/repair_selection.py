"""Turn verified matches into independently selectable edits. Caller input contains choices only."""

from hashlib import sha256
from typing import Literal

from pydantic import Field

from .model import Changes, Evidence, Model, RecordId, Relation, canonical


class CitationRequired(ValueError):
    """The proposed property depends on a separate record citation."""


class Choice(Model):
    item_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    choice: Literal["accept", "reject", "pending"]
    reason: RecordId | None = None


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def choices(rows):
    if not isinstance(rows, list):
        raise ValueError("Expected an array of item choices")
    result = {}
    for row in rows:
        choice = Choice.model_validate(row)
        if choice.item_id in result:
            raise ValueError("Specify a repair item only once per selection")
        result[choice.item_id] = choice
    return result


def _key(record):
    return record["kind"], (record["type"], record["id"])


def catalog(data, full):
    """One link, missing field or record-level citation per item, regardless of trigger count."""
    rows = {(kind, (r["type"], r["id"])): r for kind, group in (("fact", "facts"), ("relation", "relations"))
            for r in (full["changes"] or {}).get(group, [])}
    items = {}
    for match in full["matches"]:
        record, gap = match["record"], match["gap"]
        kind, key = _key(record)
        row = rows[kind, key]
        claim = {"record": record, "evidence": match["evidence"]}
        if gap["reason"].startswith("missing_link:"):
            claim.update(action="add_relation", source_id=row["source_id"], target_id=row["target_id"],
                         properties=row.get("properties", {}))
        elif gap["reason"].startswith("uncited_property:"):
            # An object has a single citation list. Multiple reads of that row need one joint review.
            claim.update(action="cite_record", properties=data.facts[key].properties)
        else:
            prop = match["property"]
            claim.update(action="set_property", property=prop, value=row["properties"][prop])
        item_id = digest(claim)
        item = items.setdefault(item_id, {"item_id": item_id, **claim, "triggers": []})
        item["triggers"].append({k: match[k] for k in ("decision", "subject_type", "subject_id", "gap")})
    return items


def mark(catalogue, previous, updates, *, default="pending"):
    if (previous.keys() | updates.keys()) - catalogue.keys():
        raise ValueError("Unknown or unavailable repair item. Use the IDs of this proposal")
    result = []
    for ident, item in catalogue.items():
        pick = updates.get(ident) or previous.get(ident)
        result.append({**item, "choice": pick.choice if pick else default, "reason": pick.reason if pick else None})
    return result


def compose(data, items):
    """Start at the active rows, never at a full proposal containing unselected properties."""
    edits = {}
    withheld = {_key(i["record"]) for i in items if i["action"] == "cite_record" and i["choice"] != "accept"}
    for item in items:
        if item["choice"] != "accept":
            continue
        kind, key = _key(item["record"])
        if (kind, key) in withheld:
            raise CitationRequired("Accept the record citation before adding a property to this uncited record")
        evidence = [Evidence.model_validate(c) for c in item["evidence"]]
        if item["action"] == "add_relation":
            row = Relation(type=key[0], id=key[1], source_id=item["source_id"], target_id=item["target_id"],
                           properties=item["properties"], evidence=evidence)
            edits[kind, key] = row
            continue
        if (kind, key) not in edits:
            rows = data.facts if kind == "fact" else data.relations
            edits[kind, key] = rows[key].model_copy(deep=True)
        row = edits[kind, key]
        if item["action"] == "set_property":
            row.properties[item["property"]] = item["value"]
        for citation in evidence:
            if citation not in row.evidence:
                row.evidence.append(citation)
    if edits:
        return Changes(facts=[row for (kind, _), row in sorted(edits.items()) if kind == "fact"],
                       relations=[row for (kind, _), row in sorted(edits.items()) if kind == "relation"])
