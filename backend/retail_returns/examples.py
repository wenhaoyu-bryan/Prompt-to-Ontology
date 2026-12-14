"""Optional display and acceptance inputs, separate from the decision snapshot."""

import logging
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from .fields import Key, UtcTimestamp, require_unique


logger = logging.getLogger(__name__)
COMPARISON_IDS = ("RET-Q01", "RET-Q02")


class ComparisonRequest(BaseModel):
    id: Key
    requested_at: UtcTimestamp
    order_line_ids: Annotated[tuple[Key, ...], Field(min_length=1)]


class ReviewQuestion(ComparisonRequest):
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


class ReviewInputs(BaseModel):
    questions: list[ReviewQuestion] = Field(default_factory=list)
    manifest: RuleManifest | None = None
    legacy_requests: list[ComparisonRequest] = Field(default_factory=list, exclude=True)

    def serialize(self) -> str | None:
        return self.model_dump_json() if self.questions else None

    def comparison_pair(self) -> list[ComparisonRequest]:
        by_id = {question.id: question for question in self.questions or self.legacy_requests}
        if not all(key in by_id for key in COMPARISON_IDS):
            return []
        pair = [by_id[key] for key in COMPARISON_IDS]
        if (any(len(case.order_line_ids) != 1 for case in pair)
                or pair[0].order_line_ids == pair[1].order_line_ids
                or pair[0].requested_at != pair[1].requested_at):
            return []
        return pair


def read_examples(directory: Path, *, strict: bool = False) -> ReviewInputs:
    """Views can skip broken optional files. A package install validates all supplied files."""
    try:
        bank = QuestionBank.model_validate_json((directory / "questions.json").read_bytes())
        require_unique([q.id for q in bank.questions], "acceptance question ID")
    except FileNotFoundError:
        if strict and (directory / "rules.json").exists():
            raise ValueError("rules.json requires questions.json") from None
        return ReviewInputs()
    except (OSError, ValueError):
        if strict:
            raise
        logger.warning("Skipping unreadable Retail Returns questions.json")
        return ReviewInputs()

    review = ReviewInputs(questions=bank.questions)
    try:
        manifest = RuleManifest.model_validate_json((directory / "rules.json").read_bytes())
        require_unique([rule.id for rule in manifest.rules], "return rule ID")
        known = {question.id for question in bank.questions}
        for rule in manifest.rules:
            require_unique(rule.question_ids, "acceptance question ID")
            if not known.issuperset(rule.question_ids):
                raise ValueError("Missing acceptance question")
        review.manifest = manifest
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        if strict:
            raise
        logger.warning("Skipping unreadable Retail Returns rules.json")
    return review


def read_legacy_examples(rows: list[dict], directory: Path) -> ReviewInputs:
    """Old snapshots embedded just the two requests. Match them before attaching richer review data."""
    try:
        legacy = ReviewInputs(legacy_requests=rows)
    except ValueError:
        return ReviewInputs()
    bundled = read_examples(directory)

    def signature(review: ReviewInputs):
        return [(q.id, q.order_line_ids, q.requested_at) for q in review.comparison_pair()]

    saved = signature(legacy)
    return bundled if saved and signature(bundled) == saved else legacy
