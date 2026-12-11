"""Connect snapshot acceptance cases to rules and preview a draft return window."""

import csv
import logging
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import api
from .bindings import DELIVERY_RELATIONSHIP, DELIVERY_TIME, DeliveryBindingError, delivery_binding_issues
from .service import (
    ComparisonRequest,
    Dataset,
    Eligibility,
    EvaluationVersionUnavailableError,
    Evidence,
    Key,
    OrderLineNotFoundError,
    PolicyVersion,
    PublishedAcceptance,
    PublishedBuild,
    ReturnBeforeOrderError,
    SnapshotProvenance,
    SnapshotRequestError,
    SnapshotUnavailableError,
    StoredSnapshot,
    UtcTimestamp,
    evaluate,
    require_unique,
)


router = APIRouter(prefix="/api/retail-returns", tags=["Retail returns"])
logger = logging.getLogger(__name__)
BUNDLED_REVIEW_DIR = api.BACKEND.parent / "sample-data" / "retail-returns"
DELIVERY_QUESTION_ID = "RET-Q03"
DELIVERY_ACCEPTANCE_LINE = "LINE-C"
RULE_SOURCE_ROLES = {
    "orders.csv": "orders",
    "fulfillment_events.csv": "fulfillment_events",
    "order_lines.csv": "order_lines",
    "policies.json": "sop",
}
REASONS_BY_RULE = {
    "RET-R02": {"within_window", "outside_window", "before_delivery", "missing_delivery"},
    "RET-R03": {"missing_delivery"},
    "RET-R04": {"final_sale"},
}


class ReviewQuestion(ComparisonRequest):
    order_line_ids: Annotated[tuple[Key, ...], Field(min_length=1)]
    question_en: Key
    question_zh: Key


class QuestionBank(BaseModel):
    questions: Annotated[list[ReviewQuestion], Field(min_length=1)]


class RuleSource(BaseModel):
    file: Key
    fields: Annotated[list[Key], Field(min_length=1)]


class RuleMetadata(BaseModel):
    id: Key
    title_en: Key
    title_zh: Key
    rationale_en: Key
    rationale_zh: Key
    sources: Annotated[list[RuleSource], Field(min_length=1)]


class RuleDefinition(RuleMetadata):
    question_ids: Annotated[list[Key], Field(min_length=1)]


class RuleManifest(BaseModel):
    requirements_version: Key
    rules: Annotated[list[RuleDefinition], Field(min_length=1)]


class CoveredRule(RuleMetadata):
    questions: list[ReviewQuestion]


class RuleCoverage(BaseModel):
    requirements_version: str
    rules: list[CoveredRule]


class RequirementCheck(BaseModel):
    id: Literal["delivery_relationship", "delivery_time"]
    code: str
    status: Literal["covered", "missing"]
    message_en: str
    message_zh: str
    sources: list[str]


class RequirementAcceptance(BaseModel):
    question_id: Key | None = DELIVERY_QUESTION_ID
    order_line_id: Key | None = DELIVERY_ACCEPTANCE_LINE
    status: Literal["passed", "failed", "blocked", "missing"]
    expected_status: Literal["unknown"] = "unknown"
    actual_status: Literal["eligible", "ineligible", "unknown"] | None = None
    reason_code: str | None = None
    web_path: str | None = None


class RequirementCoverage(SnapshotProvenance):
    requirement_id: Literal["RET-R02"] = api.DELIVERY_REQUIREMENT_ID
    title_en: str = "Start the return window at delivery"
    title_zh: str = "签收后开始计时"
    status: Literal["covered", "not_covered"]
    checks: list[RequirementCheck]
    acceptance: RequirementAcceptance


class ImpactDecision(BaseModel):
    status: Literal["eligible", "ineligible", "unknown"]
    reason_code: str
    policy_id: str
    return_window_days: int
    deadline_at: UtcTimestamp | None
    evidence: Evidence
    missing_evidence: list[Literal["delivery_event"]]

    @classmethod
    def from_eligibility(cls, decision: Eligibility) -> "ImpactDecision":
        # An in-memory draft has no persisted snapshot or evidence URL of its own.
        return cls(
            status=decision.status,
            reason_code=decision.reason_code,
            policy_id=decision.policy.policy_id,
            return_window_days=decision.policy.return_window_days,
            deadline_at=decision.deadline_at,
            evidence=decision.evidence,
            missing_evidence=decision.missing_evidence,
        )


class ImpactCase(BaseModel):
    question_id: str
    order_line_id: str
    before: ImpactDecision
    after: ImpactDecision


class UnavailableCase(BaseModel):
    question_id: str
    order_line_id: str
    reason: Literal["missing_order_line", "request_before_order"]


class PolicyImpact(SnapshotProvenance):
    requirements_version: str
    policy_id: str
    current_return_window_days: int
    draft_return_window_days: int
    cases: list[ImpactCase]
    unavailable: list[UnavailableCase]


def _load_rule_manifest() -> RuleManifest:
    manifest = RuleManifest.model_validate_json((BUNDLED_REVIEW_DIR / "rules.json").read_bytes())
    require_unique([rule.id for rule in manifest.rules], "return rule ID")
    return manifest


def _load_review_inputs() -> tuple[RuleManifest, dict[str, ReviewQuestion]]:
    manifest = _load_rule_manifest()
    bank = QuestionBank.model_validate_json((BUNDLED_REVIEW_DIR / "questions.json").read_bytes())
    require_unique([question.id for question in bank.questions], "acceptance question ID")
    return manifest, {question.id: question for question in bank.questions}


def _published_question(case: PublishedAcceptance) -> ReviewQuestion:
    expectation = f"{case.expected_status} · {case.expected_reason_code}" if case.expected_reason_code else case.expected_status
    return ReviewQuestion(
        id=case.id, order_line_ids=(case.order_line_id,), requested_at=case.requested_at,
        question_en=f"Check the reviewed expectation for {case.order_line_id}: {expectation}.",
        question_zh=f"验证订单明细 {case.order_line_id} 的审核预期：{expectation}。",
    )


def _published_rule_source(source: RuleSource, build: PublishedBuild) -> RuleSource:
    role = RULE_SOURCE_ROLES.get(source.file)
    if role is None:
        return source
    return RuleSource(
        file=build.source_files.get(role, source.file),
        fields=["policy text"] if role == "sop" else [
            build.mappings.get(role, {}).get(field, field) for field in source.fields
        ],
    )


def _load_rule_coverage(snapshot: StoredSnapshot | None = None) -> RuleCoverage:
    build = snapshot.dataset.build if snapshot is not None else None
    if build is not None:
        manifest = _load_rule_manifest()
        return RuleCoverage(
            requirements_version=f"{manifest.requirements_version}:{build.draft_id}",
            rules=[
                CoveredRule(
                    **rule.model_dump(exclude={"question_ids", "sources"}),
                    sources=[_published_rule_source(source, build) for source in rule.sources],
                    questions=[
                        _published_question(case) for case in build.acceptance
                        if case.expected_reason_code in REASONS_BY_RULE.get(rule.id, ())
                    ],
                )
                for rule in manifest.rules
            ],
        )

    manifest, questions_by_id = _load_review_inputs()
    rules = []
    for rule in manifest.rules:
        require_unique(rule.question_ids, f"acceptance question ID for {rule.id}")
        rules.append(CoveredRule(
            **rule.model_dump(exclude={"question_ids"}),
            questions=[questions_by_id[question_id] for question_id in rule.question_ids],
        ))
    return RuleCoverage(requirements_version=manifest.requirements_version, rules=rules)


@router.get("/rule-coverage")
def rule_coverage(
    snapshot_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    evaluation_version: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> RuleCoverage:
    try:
        if snapshot_id is None and evaluation_version is None:
            record = api.service.store.read()
            snapshot = StoredSnapshot(record, Dataset.model_validate_json(record.payload)) if record else None
        else:
            snapshot = api.service.load_snapshot(snapshot_id, evaluation_version)
        return _load_rule_coverage(snapshot)
    except SnapshotRequestError as exc:
        raise HTTPException(422, str(exc)) from None
    except EvaluationVersionUnavailableError as exc:
        raise HTTPException(409, str(exc)) from None
    except SnapshotUnavailableError as exc:
        raise HTTPException(410, str(exc)) from None
    except (OSError, ValueError, KeyError, sqlite3.Error):
        logger.exception("Retail Returns rule coverage could not be loaded")
        raise HTTPException(503, "Retail Returns rule coverage is unavailable") from None


def _binding_source(snapshot: StoredSnapshot, role: str, field: str, fallback: str) -> str:
    build = snapshot.dataset.build
    if build is not None:
        file = build.source_files.get(role)
        column = build.mappings.get(role, {}).get(field)
        if file and column:
            return f"{file}.{column}"
    return fallback


def _delivery_checks(snapshot: StoredSnapshot) -> list[RequirementCheck]:
    issues = {issue.id: issue for issue in delivery_binding_issues(snapshot.dataset.bindings)}
    checks = [
        RequirementCheck(
            id="delivery_relationship",
            code="delivery_relationship_bound",
            status="covered",
            message_en="Order lines are linked to delivery events",
            message_zh="订单明细已关联签收事件",
            sources=[
                _binding_source(snapshot, "order_lines", "order_line_id", DELIVERY_RELATIONSHIP.source_key),
                _binding_source(snapshot, "fulfillment_events", "order_line_id", DELIVERY_RELATIONSHIP.target_key),
            ],
        ),
        RequirementCheck(
            id="delivery_time",
            code="delivery_time_bound",
            status="covered",
            message_en="Delivery time is bound",
            message_zh="签收时间已绑定",
            sources=[_binding_source(snapshot, "fulfillment_events", "event_at", DELIVERY_TIME)],
        ),
    ]
    return [
        check.model_copy(update={**issues[check.id].model_dump(), "status": "missing"})
        if check.id in issues
        else check
        for check in checks
    ]


def _published_delivery_case(build: PublishedBuild) -> PublishedAcceptance | None:
    candidates = [case for case in build.acceptance if case.expected_status == "unknown"]
    return next(
        (case for case in candidates if case.expected_reason_code == "missing_delivery"),
        next((case for case in candidates if case.expected_reason_code is None), None),
    )


def _delivery_acceptance(snapshot: StoredSnapshot, bindings_covered: bool) -> RequirementAcceptance:
    if snapshot.dataset.build is not None:
        case = _published_delivery_case(snapshot.dataset.build)
        if not bindings_covered or case is None:
            return RequirementAcceptance(
                question_id=case.id if case else None,
                order_line_id=case.order_line_id if case else None,
                status="missing" if bindings_covered else "blocked",
            )
        return _evaluate_delivery_case(
            snapshot, case.id, case.order_line_id, case.requested_at,
            reason_asserted=case.expected_reason_code == "missing_delivery",
        )

    if not bindings_covered:
        return RequirementAcceptance(status="blocked")
    manifest, questions = _load_review_inputs()
    rule = next((rule for rule in manifest.rules if rule.id == api.DELIVERY_REQUIREMENT_ID), None)
    question = questions.get(DELIVERY_QUESTION_ID)
    if (
        rule is None
        or DELIVERY_QUESTION_ID not in rule.question_ids
        or question is None
        or DELIVERY_ACCEPTANCE_LINE not in question.order_line_ids
    ):
        return RequirementAcceptance(status="missing")
    return _evaluate_delivery_case(
        snapshot, question.id, DELIVERY_ACCEPTANCE_LINE, question.requested_at, reason_asserted=True,
    )


def _evaluate_delivery_case(
    snapshot: StoredSnapshot, question_id: str, line_id: str, requested_at: UtcTimestamp, *, reason_asserted: bool,
) -> RequirementAcceptance:
    identity = {"question_id": question_id, "order_line_id": line_id}
    try:
        decision = evaluate(
            snapshot.dataset,
            line_id,
            requested_at,
            provenance=snapshot.provenance(),
        )
    except OrderLineNotFoundError:
        return RequirementAcceptance(**identity, status="missing")
    except ReturnBeforeOrderError:
        return RequirementAcceptance(**identity, status="failed", reason_code="request_before_order")

    passed = (
        decision.status == "unknown"
        and decision.reason_code == "missing_delivery"
        and "delivery_event" in decision.missing_evidence
    )
    status = "failed"
    if passed:
        status = "passed" if reason_asserted else "missing"
    return RequirementAcceptance(
        **identity,
        status=status,
        actual_status=decision.status,
        reason_code=decision.reason_code,
        web_path=decision.web_path,
    )


@router.get("/requirement-coverage")
def requirement_coverage(
    snapshot_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    evaluation_version: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> RequirementCoverage:
    try:
        snapshot = api.service.load_snapshot(snapshot_id, evaluation_version)
        checks = _delivery_checks(snapshot)
        bindings_covered = all(check.status == "covered" for check in checks)
        acceptance = _delivery_acceptance(snapshot, bindings_covered)
        return RequirementCoverage(
            **snapshot.provenance().model_dump(),
            status="covered" if bindings_covered and acceptance.status == "passed" else "not_covered",
            checks=checks,
            acceptance=acceptance,
        )
    except SnapshotRequestError as exc:
        raise HTTPException(422, str(exc)) from None
    except EvaluationVersionUnavailableError as exc:
        raise HTTPException(409, str(exc)) from None
    except SnapshotUnavailableError as exc:
        raise HTTPException(410, str(exc)) from None
    except (OSError, ValueError, KeyError, csv.Error, OverflowError, sqlite3.Error):
        logger.exception("Retail Returns requirement coverage could not be evaluated")
        raise HTTPException(503, "Retail Returns requirement coverage is unavailable") from None


@router.get("/policy-impact")
def policy_impact(
    policy_id: Annotated[str, Query(min_length=1)],
    return_window_days: Annotated[int, Query(ge=0)],
    snapshot_id: Annotated[str | None, Query(min_length=1)] = None,
    evaluation_version: Annotated[str | None, Query(min_length=1)] = None,
) -> PolicyImpact:
    try:
        snapshot = api.service.load_snapshot(snapshot_id, evaluation_version)
        coverage = _load_rule_coverage(snapshot)
        dataset = snapshot.dataset
        baseline_policy = next((policy for policy in dataset.policies.versions if policy.policy_id == policy_id), None)
        if baseline_policy is None:
            raise HTTPException(404, "Return policy not found in this snapshot")
        draft_policy = PolicyVersion.model_validate({
            **baseline_policy.model_dump(),
            "return_window_days": return_window_days,
        })
        versions = [draft_policy if policy.policy_id == policy_id else policy for policy in dataset.policies.versions]
        draft = dataset.model_copy(update={"policies": dataset.policies.model_copy(update={"versions": versions})})
        questions = (
            {case.id: _published_question(case) for case in dataset.build.acceptance}
            if dataset.build else
            {question.id: question for rule in coverage.rules for question in rule.questions}
        )
        cases = []
        unavailable = []
        provenance = snapshot.provenance()
        for question_id in sorted(questions):
            question = questions[question_id]
            for line_id in question.order_line_ids:
                identity = {"question_id": question_id, "order_line_id": line_id}
                try:
                    before = evaluate(dataset, line_id, question.requested_at, provenance=provenance)
                except OrderLineNotFoundError:
                    unavailable.append(UnavailableCase(**identity, reason="missing_order_line"))
                    continue
                except ReturnBeforeOrderError:
                    unavailable.append(UnavailableCase(**identity, reason="request_before_order"))
                    continue
                try:
                    after = evaluate(draft, line_id, question.requested_at)
                except OverflowError:
                    raise HTTPException(422, "Draft return window exceeds the supported date range") from None
                cases.append(ImpactCase(
                    **identity,
                    before=ImpactDecision.from_eligibility(before),
                    after=ImpactDecision.from_eligibility(after),
                ))
        return PolicyImpact(
            **provenance.model_dump(),
            requirements_version=coverage.requirements_version,
            policy_id=policy_id,
            current_return_window_days=baseline_policy.return_window_days,
            draft_return_window_days=return_window_days,
            cases=cases,
            unavailable=unavailable,
        )
    except SnapshotRequestError as exc:
        raise HTTPException(422, str(exc)) from None
    except EvaluationVersionUnavailableError as exc:
        raise HTTPException(409, str(exc)) from None
    except SnapshotUnavailableError as exc:
        raise HTTPException(410, str(exc)) from None
    except DeliveryBindingError as exc:
        raise api.delivery_coverage_error(exc) from None
    except (OSError, ValueError, KeyError, csv.Error, OverflowError, sqlite3.Error):
        logger.exception("Retail Returns policy impact could not be evaluated")
        raise HTTPException(503, "Retail Returns policy impact is unavailable") from None
