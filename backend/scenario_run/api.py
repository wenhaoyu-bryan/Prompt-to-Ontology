"""Scenario catalog and persisted demo runs."""

from fastapi import APIRouter, HTTPException

from . import service


router = APIRouter(prefix="/api/scenario-runs")


@router.get("/scenarios")
def api_list_scenarios():
    """List predefined demo scenarios."""
    return {"scenarios": [s.model_dump() for s in service.list_predefined_scenarios()]}


@router.post("")
def api_create_scenario_run(body: dict):
    """Create a new scenario run."""
    scenario_id = body.get("scenario_id", "")
    if not scenario_id:
        raise HTTPException(400, "scenario_id required")
    try:
        run = service.create_run(scenario_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("")
def api_list_scenario_runs():
    """List recent scenario runs."""
    return {"runs": [r.model_dump() for r in service.list_runs()]}


@router.get("/{run_id}")
def api_get_scenario_run(run_id: str):
    """Get a specific scenario run."""
    run = service.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run.model_dump()


@router.post("/{run_id}/steps/{step_id}/start")
def api_start_step(run_id: str, step_id: str):
    """Start a scenario step."""
    try:
        run = service.start_step(run_id, step_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{run_id}/steps/{step_id}/complete")
def api_complete_step(run_id: str, step_id: str, body: dict = None):
    """Complete a scenario step."""
    try:
        result_summary = (body or {}).get("result_summary", "")
        run = service.complete_step(run_id, step_id, result_summary)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{run_id}/steps/{step_id}/skip")
def api_skip_step(run_id: str, step_id: str):
    """Skip a scenario step."""
    try:
        run = service.skip_step(run_id, step_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{run_id}/attach-artifact")
def api_attach_artifact(run_id: str, body: dict):
    """Attach an artifact to a scenario run."""
    artifact_type = body.get("artifact_type", "")
    artifact_id = body.get("artifact_id", "")
    if not artifact_type or not artifact_id:
        raise HTTPException(400, "artifact_type and artifact_id required")
    try:
        run = service.attach_artifact(run_id, artifact_type, artifact_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/{run_id}/complete")
def api_complete_scenario_run(run_id: str):
    """Mark a scenario run as completed."""
    try:
        run = service.complete_run(run_id)
        return run.model_dump()
    except ValueError as e:
        raise HTTPException(400, str(e))
