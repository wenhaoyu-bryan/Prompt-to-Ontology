"""Dry-run a complete replacement rule file on the same subjects, times and facts."""

from pathlib import Path

from .execution import ExecutionRequest, execute
from .packages import read_rule_file


def _failed_rules(row):
    return [key for key in row.get("failed_requirements", []) if key.startswith("rule:")]


def preview_rules(adapter, directory: Path, proposal: Path, *, lines=None, at=None):
    rules = read_rule_file(proposal, adapter.rule_fields)
    package = adapter.package_type.read(directory, with_tests=False)
    baseline = package.bind()
    candidate = package.with_rules(rules).bind()

    def evaluate(request, binding):
        result = execute(
            request, scope=adapter.domain, evaluation_version=adapter.evaluation_version,
            resolve=lambda _: binding,
        )
        return result.as_json()["decisions"]

    cases = []
    for question, subjects, when in package.preview_cases(directory, lines, at):
        request = ExecutionRequest(adapter.domain, subjects, when)
        before = evaluate(request, baseline)
        after = evaluate(request, candidate)
        for subject, old, new in zip(subjects, before, after, strict=True):
            changed = [key for key in ("status", "reason_code", "missing_evidence") if old[key] != new[key]]
            # A second blocker matters even if a built-in check already prevented approval.
            if _failed_rules(old) != _failed_rules(new):
                changed.append("failed_rules")
            cases.append({
                "question_id": question, "subject_id": subject, "changes": changed,
                "before": old, "after": new,
            })
    return {
        "schema_version": "p2o.rule-preview.v1", "capability": adapter.domain.capability,
        "rules_sha256": rules.digest, "compared": len(cases),
        "status_changed": sum("status" in case["changes"] for case in cases),
        "cases": cases,
    }
