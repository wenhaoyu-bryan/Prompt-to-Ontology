"""Portable definitions and typed data. No domain registry or database dependencies."""

from dataclasses import dataclass, field
from datetime import date, datetime
import json
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from ..declarative import OPERATORS
from .declarations import DecisionName, Definition, FieldName


def _text(value: str) -> str:
    if not value.strip() or value != value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError("Expected nonblank text without outer whitespace or control characters")
    return value


Name = FieldName
RecordId = Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_text)]
Scalar = str | bool | int | float
Key = tuple[str, str]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    def data(self):
        return self.model_dump(mode="json", by_alias=True, exclude_defaults=True)


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError(f"Duplicate JSON key {k!r}")
        result[k] = v
    return result


def _constant(_):
    raise ValueError("Non-finite JSON numbers are not allowed")


def decode_json(text):
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
        # Reject escaped lone surrogates and numeric overflow before SQLite or stdout.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        return value
    except RecursionError:
        raise ValueError("JSON nesting is too deep") from None


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class Property(Model):
    """Omit missing optional values. Use YYYY-MM-DD for date and ISO 8601 with an offset for datetime."""

    name: Name
    type: Literal["string", "boolean", "integer", "number", "date", "datetime", "enum"]
    required: bool = False
    enum_values: list[RecordId] = Field(default_factory=list)
    description: str = ""

    @model_validator(mode="after")
    def choices(self):
        if (self.type == "enum") != bool(self.enum_values) or len(set(self.enum_values)) != len(self.enum_values):
            raise ValueError("Only enum properties take a nonempty list of unique enum_values")
        return self

    def accepts(self, value):
        if self.type == "number":
            return type(value) in (int, float)
        if self.type == "integer":
            return type(value) is int
        if self.type == "boolean":
            return type(value) is bool
        if not isinstance(value, str):
            return False
        if self.type == "enum":
            return value in self.enum_values
        try:
            if self.type == "date":
                return date.fromisoformat(value).isoformat() == value
            if self.type == "datetime":
                return bool(re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value)
                            and datetime.fromisoformat(value).utcoffset() is not None)
        except ValueError:
            return False
        return not self.required or bool(value.strip())


def _by_name(definitions):
    result = {}
    for item in definitions:
        if item.name in result:
            raise ValueError(f"Duplicate definition {item.name}")
        result[item.name] = item
    return result


class ObjectType(Model):
    name: Name
    label: str = ""
    description: str = ""
    properties: list[Property] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique(self):
        _by_name(self.properties)
        return self

    def check(self, values, *, partial=False):
        specs = _by_name(self.properties)
        for key, value in values.items():
            if key not in specs:
                raise ValueError(f"Unknown property {self.name}.{key}")
            if not specs[key].accepts(value):
                raise ValueError(f"Expected {specs[key].type} for {self.name}.{key}")
        if not partial:
            for attr in self.properties:
                if attr.required and attr.name not in values:
                    raise ValueError(f"Missing required property {self.name}.{attr.name}")


class LinkType(ObjectType):
    """Directed endpoints. MANY_TO_ONE limits each source to one edge of this type."""

    source_type: Name
    target_type: Name
    cardinality: Literal["MANY_TO_MANY", "ONE_TO_MANY", "MANY_TO_ONE", "ONE_TO_ONE"] = "MANY_TO_MANY"


class Schema(Model):
    """Full definitions, including all existing types still in use. Type and property names are identifiers."""

    object_types: list[ObjectType]
    link_types: list[LinkType] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_definitions(self):
        types = _by_name(self.object_types)
        for link in _by_name(self.link_types).values():
            if link.source_type not in types or link.target_type not in types:
                raise ValueError(f"Unknown endpoint type in {link.name}")
        return self

    def lookup(self, kind: str, *, relation=False):
        for definition in self.link_types if relation else self.object_types:
            if definition.name == kind:
                return definition
        raise ValueError(f"Unknown {'relation' if relation else 'object'} type {kind}")


class Evidence(Model):
    """Cite an explicit source. For --source-root use a relative UTF-8 filename and L3 or L3-L5."""

    source: RecordId
    locator: RecordId
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class Identity(Model):
    type: Name
    id: RecordId

    @property
    def key(self) -> Key:
        return self.type, self.id


class Fact(Identity):
    """One full object, keyed by (type, id). Reuse the same stable ID when updating it."""

    properties: dict[Name, Scalar] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)


class Relation(Fact):
    """One explicit claim with a stable edge ID. Omit uncertain links. Endpoint types come from link_types."""

    source_id: RecordId
    target_id: RecordId
    evidence: list[Evidence] = Field(min_length=1)


class Changes(Model):
    """One atomic change. Omitted rows stay. Supply complete rows by (type, id) and decisions by name."""

    definition: Schema | SkipJsonSchema[None] = Field(default_factory=lambda: None, alias="schema")
    facts: list[Fact] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    remove_facts: list[Identity] = Field(default_factory=list)
    remove_relations: list[Identity] = Field(default_factory=list)
    decisions: list[Definition] = Field(default_factory=list)
    remove_decisions: list[DecisionName] = Field(default_factory=list)

    @model_validator(mode="after")
    def distinct(self):
        if self.definition is None and "definition" in self.model_fields_set:
            raise ValueError("Omit schema to preserve the existing definitions")
        if self.definition is None and not (self.facts or self.relations or self.remove_facts or self.remove_relations
                                            or self.decisions or self.remove_decisions):
            raise ValueError("Supply a schema, records, decisions or explicit removals")
        names = [item.name for item in self.decisions] + self.remove_decisions
        if len(names) != len(set(names)):
            raise ValueError("Duplicate decision change")
        for records, removals in ((self.facts, self.remove_facts), (self.relations, self.remove_relations)):
            changed = set()
            for row in [*records, *removals]:
                if row.key in changed:
                    raise ValueError(f"Duplicate change for {row.type}/{row.id}")
                changed.add(row.key)
        return self

    @classmethod
    def contract(cls):
        spec = cls.model_json_schema()
        spec["anyOf"] = [{"required": ["schema"]}] + [
            {"required": [name], "properties": {name: {"minItems": 1}}}
            for name in ("facts", "relations", "remove_facts", "remove_relations", "decisions", "remove_decisions")
        ]
        spec["x-rule-syntax"] = {"comparison": ["field", "op", "value"], "operators": OPERATORS,
                                 "groups": ["all", "any", "not"]}
        return spec


@dataclass
class Population:
    schema: Schema
    facts: dict[Key, Fact]
    relations: dict[Key, Relation]
    decisions: dict[str, Definition] = field(default_factory=dict)

    def review_relations(self, result, change, limit):
        """Expose the changed claims for review without copying any source text."""
        items = []
        total = 0
        for row in [*change.relations, *change.remove_relations]:
            old = self.relations.get(row.key)
            new = result.relations.get(row.key)
            if old and new and canonical(old.data()) == canonical(new.data()):
                continue
            total += 1
            if len(items) < limit:
                items.append({"before": old.data() if old else None, "after": new.data() if new else None})
        return {"items": items, "total": total, "truncated": total > len(items), "semantics_checked": False}

    def validate(self):
        """Validate the entire post-write state, including unchanged rows after a schema edit."""
        objects = _by_name(self.schema.object_types)
        links = _by_name(self.schema.link_types)
        for definition in self.decisions.values():
            definition.validate_schema(self.schema)
        unique = set()
        for obj in self.facts.values():
            if obj.type not in objects:
                raise ValueError(f"Unknown object type {obj.type}")
            objects[obj.type].check(obj.properties)
        for edge in self.relations.values():
            link = links.get(edge.type)
            if not link:
                raise ValueError(f"Unknown relation type {edge.type}")
            link.check(edge.properties)
            endpoints = (
                ("source", link.source_type, edge.source_id, link.cardinality in ("MANY_TO_ONE", "ONE_TO_ONE")),
                ("target", link.target_type, edge.target_id, link.cardinality in ("ONE_TO_MANY", "ONE_TO_ONE")),
            )
            for side, kind, key, _ in endpoints:
                if (kind, key) not in self.facts:
                    raise ValueError(f"{edge.type}/{edge.id} missing {side} {kind}/{key}")
            for side, _, key, limited in endpoints:
                if limited:
                    token = edge.type, side, key
                    if token in unique:
                        raise ValueError(f"{link.cardinality} violation on {edge.type} {side} {key}")
                    unique.add(token)

    def merge(self, change: Changes):
        schema = change.definition or self.schema
        before = _by_name(self.schema.link_types)
        after = _by_name(schema.link_types)
        facts, relations = self.facts.copy(), self.relations.copy()
        stats = {}
        for label, records, edits, deletes in (
            ("facts", facts, change.facts, change.remove_facts),
            ("relations", relations, change.relations, change.remove_relations),
        ):
            counts = dict(added=0, updated=0, removed=len(deletes), unchanged=0)
            for item in deletes:
                if records.pop(item.key, None) is None:
                    raise ValueError(f"Cannot remove missing {label} record {item.type}/{item.id}")
            for item in edits:
                old = records.get(item.key)
                if old is None:
                    counts["added"] += 1
                elif canonical(old.data()) == canonical(item.data()):
                    counts["unchanged"] += 1
                else:
                    counts["updated"] += 1
                records[item.key] = item
            stats[label] = counts
        # An endpoint ID can exist under multiple types. Never silently redirect stored edges.
        for row in relations.values():
            if row.key in self.relations and row.type in after:
                a, b = before[row.type], after[row.type]
                if (a.source_type, a.target_type) != (b.source_type, b.target_type):
                    raise ValueError(f"Remove existing {row.type} relations before changing endpoint types")
        decisions = self.decisions.copy()
        for name in change.remove_decisions:
            if decisions.pop(name, None) is None:
                raise ValueError(f"Cannot remove missing decision {name}")
        for item in change.decisions:
            decisions[item.name] = item
        if change.decisions or change.remove_decisions:
            stats["decisions"] = {
                "added": sorted(decisions.keys() - self.decisions.keys()),
                "removed": sorted(self.decisions.keys() - decisions.keys()),
                "updated": sorted(
                    name for name in decisions.keys() & self.decisions.keys()
                    if canonical(decisions[name].model_dump()) != canonical(self.decisions[name].model_dump())
                ),
            }
        result = Population(schema, facts, relations, decisions)
        result.validate()
        return result, {**stats, "schema_changed": schema != self.schema}
