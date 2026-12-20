"""Blind question sheets and scoring against independent, reviewable expectations."""

from ..packages import AcceptanceError
from . import rule_history
from .model import canonical
from .rule_options import FORMAT


def sheet(report):
    if report["schema_version"] != FORMAT:
        raise ValueError("Regenerate this older comparison to generate rule questions")
    items = []
    for group in report["groups"]:
        for case in group["acceptance"]["questions"]:
            items.append({k: v for k, v in case.items() if k != "verdicts"})
    return dict(schema_version="p2o.rule-answers.v1", comparison_id=report["comparison_id"],
                workspace=report["workspace"], synthetic=True, items=items)


def _expectations(report, answers):
    expected = sheet(report)
    if (not isinstance(answers, dict) or not isinstance(answers.get("items"), list)
            or len(answers["items"]) != len(expected["items"])):
        raise ValueError("Use the complete question sheet for this comparison")
    labels = {}
    for row in answers["items"]:
        if not isinstance(row, dict) or not isinstance(row.get("question_id"), str):
            raise ValueError("Invalid question ID")
        key = row["question_id"]
        if key in labels or row.get("expected") not in (None, "passed", "failed", "unknown"):
            raise ValueError("Each question requires one expected verdict or null")
        labels[key] = row.get("expected")
    for item in expected["items"]:
        item["expected"] = labels.get(item["question_id"])
    if canonical(answers) != canonical(expected):
        raise ValueError("Only edit expected verdicts on a question sheet for this exact comparison")
    return labels


def score(report, answers, option_id=None):
    labels = _expectations(report, answers)
    results = []
    for group in report["groups"]:
        cases = group["acceptance"]["questions"]
        for option in group["options"]:
            if option_id is not None and option_id != option["option_id"]:
                continue
            failures = []
            checked = 0
            for case in cases:
                key = case["question_id"]
                if labels[key] is None:
                    continue
                checked += 1
                actual = case["verdicts"][option["kind"]]
                if actual != labels[key]:
                    failures.append(dict(question_id=key, scenario=case["scenario"], subject_id=case["subject_id"],
                                         expected=labels[key], actual=actual))
            if option_id is not None:
                if not checked or checked < len(cases):
                    raise ValueError("Answer every question for the specified option before testing it")
                if failures:
                    raise AcceptanceError(failures)
                if "regression" in option:
                    rule_history.require_pass(option["regression"])
            status = "unanswered" if not checked else "partial" if checked < len(cases) else "passed"
            history = option.get("regression")
            if failures or (history and history["failed"]):
                status = "failed"
            results.append(dict(decision=group["decision"], field=group["field"], option_id=option["option_id"],
                                kind=option["kind"], total=len(cases), checked=checked, failures=failures,
                                status=status, **({"regression": history} if history else {})))
    if option_id is not None and not results:
        raise ValueError("Specify a full option ID from this comparison")
    return dict(schema_version="p2o.rule-test.v1", comparison_id=report["comparison_id"],
                workspace=report["workspace"], dry_run=True, synthetic=True, results=results)
