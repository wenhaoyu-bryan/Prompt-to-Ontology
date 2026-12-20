"""Resolve explicit paths in one immutable population, then run the shared decision kernel."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from typing import Literal

from pydantic import BaseModel

from ..declarative import RuleTrace, combine, compare_value
from ..execution import (
    ExecutionRequest, ExecutionResult, Scope, SnapshotProvenance, SnapshotRequestError,
    SubjectNotFoundError, execute,
)
from ..rules import Requirement, decide
from .declarations import Binding, Definition, PathMatch
from .model import Evidence, Fact, Identity, Key, Population, Relation, Scalar


VERSION = "ontology-rules-v1"
MAX_PATHS = 1024


class RecordRef(Identity):
    citations: list[Evidence]


class LinkRef(RecordRef):
    source_type: str
    target_type: str
    source_id: str
    target_id: str


class Observation(BaseModel):
    links: list[Identity]
    endpoint: Identity
    value: Scalar | None
    gap: str | None


class FieldEvidence(BaseModel):
    binding: Binding
    paths: list[Observation]
    ambiguous: bool = False


class DecisionEvidence(BaseModel):
    bindings: dict[str, FieldEvidence]
    objects: list[RecordRef]
    relations: list[LinkRef]


class Decision(SnapshotProvenance):
    decision: str
    subject_id: str
    requested_at: datetime
    status: Literal["passed", "failed", "unknown"]
    reason_code: str
    failed_requirements: list[str]
    missing_evidence: list[str]
    rule_evaluation: RuleTrace
    evidence: DecisionEvidence


def _identity(row):
    return Identity(type=row.type, id=row.id)


def _reduce(binding, observations):
    """Return both the projected scalar and whether competing paths prevented a unique answer."""
    values = [item.value for item in observations]
    select = binding.select
    if select == "one":
        return (values[0], False) if len(values) == 1 else (None, True)
    if select == "consensus":
        disagreement = len({value for value in values if value is not None}) > 1
        return (None if disagreement or None in values else values[0]), disagreement
    if isinstance(select, PathMatch):
        tests = (compare_value(v, select.op, select.value) for v in values)
        return combine(select.mode, tests), False
    # An incomplete branch always contributes unknown, including to an existence check.
    return combine("any" if select == "exists" else select, values), False


class Graph:
    """One typed, directed index for both discovery and explicit decision bindings."""

    def __init__(self, data: Population):
        self.objects = data.facts
        self.adjacent = defaultdict(lambda: defaultdict(list))
        self.links = {link.name: link for link in data.schema.link_types}
        for key in sorted(data.relations):
            edge = data.relations[key]
            link = self.links[edge.type]
            source = link.source_type, edge.source_id
            target = link.target_type, edge.target_id
            self.adjacent[source][edge.type, "out"].append((edge, target))
            self.adjacent[target][edge.type, "in"].append((edge, source))

    def neighbors(self, key: Key, direction: str, link: str | None):
        """Keep parallel claims and their original orientation, returning a self-loop once."""
        groups = self.adjacent.get(key, {})
        for kind, side in sorted(groups):
            if (link and kind != link) or direction not in ("both", side):
                continue
            for edge, other in groups[kind, side]:
                if direction == "both" and side == "in" and key == other:
                    continue
                yield side, edge, other

    def walk(self, start: Key, binding: Binding):
        # A missing branch must survive subsequent joins. Dropping it could turn a partial
        # set of approvals into a positive "all" result.
        frontier = [(start, ())]
        gaps = []
        for step in binding.path:
            following = []
            for key, route in frontier:
                matches = self.adjacent.get(key, {}).get((step.link, step.direction))
                if len(following) + len(gaps) + (len(matches) if matches else 1) > MAX_PATHS:
                    raise ValueError(f"Binding exceeds {MAX_PATHS} paths. Narrow the decision scope")
                if not matches:
                    gaps.append((key, route, f"missing_link:{step.link}"))
                    continue
                following.extend((target, (*route, edge)) for edge, target in matches)
            frontier = following
        yield from gaps
        for key, route in frontier:
            yield key, route, None


class BoundValues(dict):
    """Only resolve bindings read by RuleSet, including its short-circuit behavior."""

    def __init__(self, graph: Graph, subject: Fact, definition: Definition):
        super().__init__()
        self.graph = graph
        self.subject = subject.key
        self.definition = definition
        self.fields: dict[str, FieldEvidence] = {}
        self.objects = {self.subject: subject}
        self.edges: dict[Key, Relation] = {}

    def __missing__(self, name):
        binding = self.definition.bindings[name]
        observations = []
        for key, route, gap in self.graph.walk(self.subject, binding):
            obj = self.graph.objects[key]
            value = None
            if not gap:
                if binding.select == "exists":
                    value = True
                else:
                    owner = route[-1] if binding.edge_property else obj
                    prop = binding.edge_property or binding.property
                    value = owner.properties.get(prop)
                    if value is None:
                        gap = f"missing_property:{owner.type}.{prop}"
            observations.append(Observation(links=[_identity(r) for r in route], endpoint=_identity(obj),
                                            value=value, gap=gap))
            self.objects[key] = obj
            for edge in route:
                link = self.graph.links[edge.type]
                for ident in ((link.source_type, edge.source_id), (link.target_type, edge.target_id)):
                    self.objects[ident] = self.graph.objects[ident]
                self.edges[edge.key] = edge
        value, ambiguous = _reduce(binding, observations)
        self.fields[name] = FieldEvidence(binding=binding, paths=observations, ambiguous=ambiguous)
        self[name] = value
        return self[name]

    def evidence(self):
        return DecisionEvidence(
            bindings=self.fields,
            objects=[RecordRef(type=o.type, id=o.id, citations=o.evidence) for o in self.objects.values()],
            relations=[LinkRef(type=e.type, id=e.id, source_id=e.source_id, target_id=e.target_id,
                               source_type=self.graph.links[e.type].source_type,
                               target_type=self.graph.links[e.type].target_type, citations=e.evidence)
                       for e in self.edges.values()],
        )


def evaluate_policy(definition, values):
    """Keep observed checks and isolated field probes on the same three-valued policy."""
    trace = definition.policy.evaluate(values)
    requirements = list(trace.requirements())
    if not requirements:
        # No applicable rule cannot establish a positive decision.
        requirements.append(Requirement("applicable_rule", None, "no_applicable_rules", "no_applicable_rules"))
    return trace, decide(requirements, allow="passed", deny="failed", success="requirements_met")


@dataclass(frozen=True)
class Query:
    name: str
    ids: tuple[str, ...]
    at: datetime
    snapshot_id: str | None = None
    evaluation_version: str | None = None

    def run(self, workspace: str, data: Population, source: SnapshotProvenance) -> ExecutionResult[Decision]:
        return Evaluator(workspace, data, source).run(self)


@dataclass
class Evaluator:
    """Share the graph index across decision batches in one verified population."""

    workspace: str
    data: Population
    source: SnapshotProvenance

    @cached_property
    def graph(self):
        return Graph(self.data)

    def run(self, query: Query) -> ExecutionResult[Decision]:
        definition = self.data.decisions.get(query.name)
        if definition is None:
            raise SnapshotRequestError(f"Unknown decision {query.name} in this snapshot")
        scope = Scope(self.workspace, "ontology", definition.subject_type)
        request = ExecutionRequest(scope, query.ids, query.at, query.snapshot_id, query.evaluation_version)

        def resolve(_):
            graph = self.graph
            fields = definition.validate_schema(self.data.schema)

            def evaluate(subject_id, at):
                subject = graph.objects.get((scope.subject_type, subject_id))
                if subject is None:
                    raise SubjectNotFoundError(f"Missing {scope.subject_type}/{subject_id} in this snapshot")
                values = BoundValues(graph, subject, definition)
                trace, verdict = evaluate_policy(definition, values)
                return Decision(
                    **self.source.model_dump(), decision=query.name, subject_id=subject_id, requested_at=at,
                    status=verdict.status, reason_code=verdict.reason_code, failed_requirements=list(verdict.failed),
                    missing_evidence=trace.missing_evidence(verdict.missing, fields),
                    rule_evaluation=trace, evidence=values.evidence(),
                )

            return self.source, evaluate

        return execute(request, scope=scope, evaluation_version=VERSION, resolve=resolve)
