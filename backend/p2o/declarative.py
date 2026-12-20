"""A small, closed condition language. Adapters supply typed facts to the same decision kernel."""

from functools import cached_property
from hashlib import sha256
import json
import math
import operator
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .rules import Requirement


FILENAME = "decision-rules.json"
FORMAT = "p2o.rules.v1"
COMPARISONS = {
    "eq": operator.eq, "ne": operator.ne, "in": lambda actual, choices: actual in choices,
    "gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le,
}
OPERATORS = {
    "string": ("eq", "ne", "in"), "boolean": ("eq", "ne"),
    "number": tuple(COMPARISONS),
}
Scalar = str | int | float | bool


class Fact(BaseModel):
    kind: Literal["string", "number", "boolean"]
    description: str
    missing_key: str | None = None


def _matches(value, kind):
    if kind == "number":
        return type(value) is int or (type(value) is float and math.isfinite(value))
    return type(value) is (str if kind == "string" else bool)


def _validate(expr, fields, path, depth=1, *, check_literal=None):
    if depth > 8 or not isinstance(expr, dict):
        raise ValueError(f"{path}: expected a condition object, at most 8 levels deep")
    if set(expr) == {"not"}:
        return _validate(expr["not"], fields, path + ".not", depth + 1, check_literal=check_literal)
    for group in ("all", "any"):
        if set(expr) == {group}:
            items = expr[group]
            if not isinstance(items, list) or not 1 <= len(items) <= 32:
                raise ValueError(f"{path}.{group}: expected 1 to 32 conditions")
            for i, child in enumerate(items):
                _validate(child, fields, f"{path}.{group}[{i}]", depth + 1, check_literal=check_literal)
            return
    validate_comparison(expr, fields, path, check_literal=check_literal)


def validate_comparison(expr, fields, path, *, check_literal=None):
    """Validate one scalar test, including literals restricted by the caller's schema."""
    if set(expr) != {"field", "op", "value"}:
        raise ValueError(f"{path}: use field/op/value or a single all, any or not group")
    name, op, value = expr["field"], expr["op"], expr["value"]
    if not isinstance(name, str) or name not in fields:
        raise ValueError(f"{path}: unknown field {name!r}")
    kind = fields[name].kind
    if op not in OPERATORS[kind]:
        raise ValueError(f"{path}: invalid operator {op!r} for {name} ({kind})")
    values = value if op == "in" else [value]
    if not isinstance(values, list) or not 1 <= len(values) <= 64 or not all(_matches(v, kind) for v in values):
        expected = f"a list of 1 to 64 {kind} values" if op == "in" else f"a {kind} value"
        raise ValueError(f"{path}: {name} requires {expected}")
    if check_literal:
        for literal in values:
            check_literal(name, literal)


def combine(group, values):
    """Three-valued all/any over a nonempty set. Stop as soon as the outcome is known."""
    decisive = {"all": False, "any": True}[group]
    unknown = False
    for value in values:
        if value is decisive:
            return decisive
        unknown |= value is None
    return None if unknown else not decisive


def compare_value(actual, op, expected):
    return None if actual is None else COMPARISONS[op](actual, expected)


def _evaluate(expr, facts, used):
    """Retain unknowns under negation. Only a decisive operand resolves a mixed group."""
    if "not" in expr:
        value = _evaluate(expr["not"], facts, used)
        return None if value is None else not value
    for group in ("all", "any"):
        if group in expr:
            return combine(group, (_evaluate(item, facts, used) for item in expr[group]))
    name = expr["field"]
    used[name] = actual = facts[name]
    return compare_value(actual, expr["op"], expr["value"])


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,62}$")
    when: dict | None = None
    require: dict


class RuleResult(Rule):
    outcome: Literal["passed", "failed", "unknown", "skipped"]
    facts: dict[str, Scalar | None]


class RuleTrace(BaseModel):
    format: Literal[FORMAT] = FORMAT
    sha256: str
    results: list[RuleResult]

    def requirements(self):
        for result in self.results:
            if result.outcome == "skipped":
                continue
            value = {"passed": True, "failed": False, "unknown": None}[result.outcome]
            yield Requirement(f"rule:{result.id}", value, f"rule_failed:{result.id}", f"rule_unknown:{result.id}")

    def missing_evidence(self, missing, fields):
        # Report source gaps once, even if several rules depend on the same absent event.
        gaps = [key for key in missing if not key.startswith("rule:")]
        for result in self.results:
            if result.outcome == "unknown":
                gaps.extend(fields[key].missing_key or key for key, value in result.facts.items() if value is None)
        return list(dict.fromkeys(gaps))


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    format: Literal[FORMAT]
    rules: list[Rule] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def distinct_ids(self):
        if len({rule.id for rule in self.rules}) != len(self.rules):
            raise ValueError("Rule IDs must be unique")
        return self

    def validate_fields(self, fields: dict[str, Fact], *, check_literal=None):
        for rule in self.rules:
            if rule.when is not None:
                _validate(rule.when, fields, f"{rule.id}.when", check_literal=check_literal)
            _validate(rule.require, fields, f"{rule.id}.require", check_literal=check_literal)
        return self

    @cached_property
    def digest(self):
        payload = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"), allow_nan=False)
        return sha256(payload.encode()).hexdigest()

    def evaluate(self, facts: dict[str, Scalar | None]) -> RuleTrace:
        results = []
        for rule in self.rules:
            used = {}
            applies = True if rule.when is None else _evaluate(rule.when, facts, used)
            if applies is True:
                value = _evaluate(rule.require, facts, used)
                outcome = {True: "passed", False: "failed", None: "unknown"}[value]
            else:
                outcome = "skipped" if applies is False else "unknown"
            results.append(RuleResult(**rule.model_dump(), outcome=outcome, facts=used))
        return RuleTrace(sha256=self.digest, results=results)
