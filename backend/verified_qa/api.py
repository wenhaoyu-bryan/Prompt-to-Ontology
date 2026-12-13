"""Verified question catalog, answers, evaluations and feedback."""

from pathlib import Path

from fastapi import APIRouter, HTTPException

from .evaluation import VerifiedEvaluator
from .service import VerifiedQAService


BACKEND = Path(__file__).resolve().parents[1]
verified_qa_service = VerifiedQAService(BACKEND.parent)
verified_evaluator = VerifiedEvaluator(BACKEND.parent, BACKEND / ".runtime/verified-evaluations.json")
router = APIRouter(prefix="/api/verified-qa")


@router.get("/questions")
def api_verified_questions():
    """Public bounded question catalog; reference answers are never returned."""
    return {"version": verified_qa_service.catalog_version, "questions": verified_qa_service.questions()}


@router.post("/answer")
def api_verified_answer(body: dict):
    """Read-only deterministic answer over the current Pet Food sample files."""
    question_id = body.get("question_id", "")
    try:
        return verified_qa_service.answer(question_id).model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.post("/evaluations")
def api_run_verified_evaluation(body: dict):
    try:
        return verified_evaluator.run(body.get("changed_assets"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("/evaluations")
def api_list_verified_evaluations():
    return {"runs": verified_evaluator.list_runs()}


@router.get("/evaluations/compare")
def api_compare_verified_evaluations(before: str, after: str):
    try:
        return verified_evaluator.compare(before, after)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get("/evaluations/{run_id}")
def api_get_verified_evaluation(run_id: str):
    try:
        return verified_evaluator.get(run_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.post("/feedback")
def api_verified_feedback(body: dict):
    try:
        return verified_evaluator.propose_question(body.get("question", ""), body.get("reason", ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
