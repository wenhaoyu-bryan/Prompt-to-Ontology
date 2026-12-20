"""Resolve a declarative vocabulary against a schema, independently of the current records."""

from typing import Annotated, Literal, TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..declarative import Fact as RuleField, RuleSet, Scalar, validate_comparison

if TYPE_CHECKING:
    from .model import Schema


DecisionName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,62}$")]
FieldName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]


class Step(BaseModel):
    """Follow one named link from the current object. Use in to follow the link backwards."""

    model_config = ConfigDict(extra="forbid", strict=True)
    link: FieldName
    direction: Literal["out", "in"] = "out"


class PathMatch(BaseModel):
    """Apply one typed comparison per path before reducing its three-valued results."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    mode: Literal["any", "all"]
    op: str
    value: Scalar | list[Scalar]


class Binding(BaseModel):
    """Read a property on the reached object or last edge. Use exists for the path itself."""

    model_config = ConfigDict(extra="forbid", strict=True)
    path: list[Step] = Field(default_factory=list, max_length=8)
    property: FieldName | None = None
    edge_property: FieldName | None = None
    select: Literal["one", "exists", "all", "any", "consensus"] | PathMatch = "one"

    @model_validator(mode="after")
    def projection(self):
        count = sum(x is not None for x in (self.property, self.edge_property))
        if (self.select == "consensus" or isinstance(self.select, PathMatch)) and not self.path:
            raise ValueError("Path comparisons and consensus require a nonempty path")
        if self.select == "exists":
            if count or not self.path:
                raise ValueError("exists requires a nonempty path and no property")
        elif count != 1 or (self.edge_property and not self.path):
            raise ValueError("Choose one property or an edge_property on a nonempty path")
        return self

    def resolve(self, schema: "Schema", subject_type: str):
        obj = schema.lookup(subject_type)
        link = None
        for step in self.path:
            link = schema.lookup(step.link, relation=True)
            start, end = link.source_type, link.target_type
            if step.direction == "in":
                start, end = end, start
            if start != obj.name:
                raise ValueError(f"Cannot follow {step.direction} {step.link} from {obj.name}, expected {start}")
            obj = schema.lookup(end)
        if self.select == "exists":
            return None
        owner = link if self.edge_property and link is not None else obj
        key = self.edge_property or self.property
        prop = next((item for item in owner.properties if item.name == key), None)
        if prop is None:
            raise ValueError(f"Unknown property {owner.name}.{key}")
        if self.select in ("any", "all") and prop.type != "boolean":
            raise ValueError(f"{self.select} requires a boolean property, got {owner.name}.{key}")
        return prop


class Definition(BaseModel):
    """One named decision. Bind fields to existing types and use the shared p2o.rules.v1 language."""

    model_config = ConfigDict(extra="forbid", strict=True)
    name: DecisionName
    subject_type: FieldName
    bindings: dict[FieldName, Binding] = Field(min_length=1, max_length=64)
    policy: RuleSet

    def validate_schema(self, schema: "Schema") -> dict[str, RuleField]:
        fields, properties = {}, {}
        for name, binding in self.bindings.items():
            prop = binding.resolve(schema, self.subject_type)
            if prop is None:
                kind = "boolean"
            else:
                properties[name] = prop
                kind = {"integer": "number", "number": "number", "boolean": "boolean"}.get(prop.type, "string")
            fields[name] = RuleField(kind=kind, description=prop.description if prop else "Path exists")

        def check_literal(name, value):
            prop = properties.get(name)
            if prop and prop.type in ("enum", "date", "datetime") and not prop.accepts(value):
                raise ValueError(f"{name} requires a valid {prop.type} literal")

        for name, binding in self.bindings.items():
            test = binding.select
            if isinstance(test, PathMatch):
                validate_comparison({"field": name, "op": test.op, "value": test.value}, fields,
                                    f"{name}.select", check_literal=check_literal)
                properties.pop(name)
                fields[name] = RuleField(kind="boolean", description=fields[name].description)

        for rule in self.policy.rules:
            if rule.when is None and "when" in rule.model_fields_set:
                raise ValueError(f"{rule.id}.when: supply a condition or omit when")
        self.policy.validate_fields(fields, check_literal=check_literal)
        return fields
