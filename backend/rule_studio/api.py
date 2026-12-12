"""Read-only rule inspection and simulation endpoints."""

from fastapi import APIRouter, HTTPException

from . import service
from .models import SimulationRequest


router = APIRouter(prefix="/api/rule-studio")


@router.get("/rules")
def api_rule_studio_list():
    """List all rules."""
    rules = service.list_rules()
    return {"rules": [r.model_dump() for r in rules]}


@router.get("/rules/{rule_id}")
def api_rule_studio_detail(rule_id: str):
    """Get rule detail with explanation and examples."""
    try:
        detail = service.get_rule_detail(rule_id)
        return detail.model_dump()
    except (KeyError, ValueError) as e:
        raise HTTPException(404, str(e))


@router.get("/evaluation-summary")
def api_rule_studio_evaluation():
    """Get rule evaluation coverage summary."""
    try:
        summary = service.get_evaluation_summary()
        return summary.model_dump()
    except Exception as e:
        raise HTTPException(500, f"Failed to evaluate rules: {e}")


@router.get("/products/{product_id}/rules")
def api_rule_studio_product_rules(product_id: str):
    """Get all rule results for a specific product."""
    try:
        results = service.get_product_rules(product_id)
        return {"product_id": product_id, "results": results}
    except Exception as e:
        raise HTTPException(500, f"Failed to get product rules: {e}")


@router.post("/simulate")
def api_rule_studio_simulate(body: dict):
    """Simulate a rule against custom input. Does NOT write to graph."""
    rule_id = body.get("rule_id", "")
    if not rule_id:
        raise HTTPException(400, "rule_id is required")
    try:
        req = SimulationRequest(
            rule_id=rule_id,
            object_type=body.get("object_type", "PetFoodProduct"),
            properties=body.get("properties", {}),
            ingredient_names=body.get("ingredient_names", []),
            ingredients_complete=body.get("ingredients_complete", False),
        )
        result = service.simulate_rule(req)
        return result.model_dump()
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Simulation failed: {e}")
