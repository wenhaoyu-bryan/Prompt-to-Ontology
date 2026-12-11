"""Connect the bundled acceptance cases to rules and preview a draft return window."""

import csv
import logging
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from . import api
from .service import (
    ComparisonRequest,
    Eligibility,
    EvaluationVersionUnavailableError,
    Evidence,
    Key,
    OrderLineNotFoundError,
    PolicyVersion,
    ReturnBeforeOrderError,
    SnapshotProvenance,
    SnapshotRequestError,
    SnapshotUnavailableError,
    UtcTimestamp,
    evaluate,
    require_unique,
)


router = APIRouter(prefix="/api/retail-returns", tags=["Retail returns"])
logger = logging.getLogger(__name__)
BUNDLED_REVIEW_DIR = api.BACKEND.parent / "sample-data" / "retail-returns"


class ReviewQuestion(ComparisonRequest):
    order_line_ids: Annotated[tuple[Key, ...], Field(min_length=1)]
    question_en: Key
    question_zh: Key


class QuestionBank(BaseModel):
    questions: Annotated[list[ReviewQuestion], Field(min_length=1)]


class RuleSource(BaseModel):
    file: Literal["orders.csv", "fulfillment_events.csv", "policies.json", "order_lines.csv"]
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


def _load_rule_coverage() -> RuleCoverage:
    manifest = RuleManifest.model_validate_json((BUNDLED_REVIEW_DIR / "rules.json").read_bytes())
    bank = QuestionBank.model_validate_json((BUNDLED_REVIEW_DIR / "questions.json").read_bytes())
    require_unique([question.id for question in bank.questions], "acceptance question ID")
    require_unique([rule.id for rule in manifest.rules], "return rule ID")
    questions_by_id = {question.id: question for question in bank.questions}
    rules = []
    for rule in manifest.rules:
        require_unique(rule.question_ids, f"acceptance question ID for {rule.id}")
        rules.append(CoveredRule(
            **rule.model_dump(exclude={"question_ids"}),
            questions=[questions_by_id[question_id] for question_id in rule.question_ids],
        ))
    return RuleCoverage(requirements_version=manifest.requirements_version, rules=rules)


@router.get("/rule-coverage")
def rule_coverage() -> RuleCoverage:
    try:
        return _load_rule_coverage()
    except (OSError, ValueError, KeyError):
        logger.exception("Retail Returns rule coverage could not be loaded")
        raise HTTPException(503, "Retail Returns rule coverage is unavailable") from None


@router.get("/policy-impact")
def policy_impact(
    policy_id: Annotated[str, Query(min_length=1)],
    return_window_days: Annotated[int, Query(ge=0)],
    snapshot_id: Annotated[str | None, Query(min_length=1)] = None,
    evaluation_version: Annotated[str | None, Query(min_length=1)] = None,
) -> PolicyImpact:
    try:
        coverage = _load_rule_coverage()
        snapshot = api.service.load_snapshot(snapshot_id, evaluation_version)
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
        questions = {question.id: question for rule in coverage.rules for question in rule.questions}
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
    except (OSError, ValueError, KeyError, csv.Error, OverflowError, sqlite3.Error):
        logger.exception("Retail Returns policy impact could not be evaluated")
        raise HTTPException(503, "Retail Returns policy impact is unavailable") from None
