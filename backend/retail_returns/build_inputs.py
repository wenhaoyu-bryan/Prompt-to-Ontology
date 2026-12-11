"""Validate a Retail Returns draft against immutable uploaded sources."""

import csv
import io
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from assisted_build.ddl_design import resolve_reference
from assisted_build.design_documents import document_lines, prepare_documents
from assisted_build.sql_ddl import parse_ddl

from .service import (
    ComparisonRequest,
    Dataset,
    FulfillmentEvent,
    Order,
    OrderLine,
    OrderLineNotFoundError,
    PolicyBook,
    PolicyVersion,
    ReturnBeforeOrderError,
    UtcTimestamp,
    build_snapshot,
    evaluate,
)


TextKey = Annotated[str, Field(min_length=1, max_length=160)]
ShortExcerpt = Annotated[str, Field(min_length=1, max_length=1200)]
Outcome = Literal["eligible", "ineligible", "unknown"]
RECORDS = {
    "orders": (Order, "order_id", "Order"),
    "order_lines": (OrderLine, "order_line_id", "OrderLine"),
    "fulfillment_events": (FulfillmentEvent, "event_id", "FulfillmentEvent"),
}
FILE_TYPES = {"ddl": {".sql", ".ddl"}, "sop": {".md"}, **{role: {".csv"} for role in RECORDS}}
FIELD_TYPES = {
    "ordered_at": {"datetime"},
    "event_at": {"datetime"},
    "final_sale_at_purchase": {"boolean", "integer"},
    "product_name": {"string"},
    "event_type": {"string"},
}
REFERENCES = (
    ("order_lines", "order_id", "orders", "order_id"),
    ("fulfillment_events", "order_line_id", "order_lines", "order_line_id"),
)
MAX_CSV_ROWS = 5000
MAX_CSV_BYTES = 2 * 1024 * 1024


class BuildCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: TextKey
    order_line_id: TextKey
    requested_at: UtcTimestamp
    expected_status: Outcome
    expected_reason_code: TextKey | None = None


class BuildProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop: TextKey = "Retail Returns"
    dialect: Literal["postgres", "mysql"] = "postgres"
    files: dict[TextKey, TextKey] = Field(default_factory=dict, max_length=8)
    tables: dict[TextKey, TextKey] = Field(default_factory=dict, max_length=8)
    mappings: dict[TextKey, Annotated[dict[TextKey, TextKey], Field(max_length=24)]] = Field(
        default_factory=dict, max_length=8
    )
    policies: list[PolicyVersion] = Field(default_factory=list, max_length=30)
    policy_evidence: dict[TextKey, ShortExcerpt] = Field(default_factory=dict, max_length=30)
    acceptance: list[BuildCase] = Field(default_factory=list, max_length=30)


class BuildValidation(BaseModel):
    dataset: Dataset | None = None
    issues: list[dict] = Field(default_factory=list)
    cases: list[dict] = Field(default_factory=list)
    definitions: dict = Field(default_factory=lambda: {"objects": [], "relationships": []})
    policy_sources: dict[str, dict] = Field(default_factory=dict)


def _issue(report, code, message, role=None, **details):
    issue = {"code": code, "message": message, **details}
    if role is not None:
        issue["role"] = role
    report.issues.append(issue)


def _source_texts(proposal, sources, report):
    texts = {}
    for role, extensions in FILE_TYPES.items():
        source = sources.get(proposal.files.get(role, ""))
        if source is None:
            _issue(report, "missing_source", f"Select an uploaded source for {role}.", role)
            continue
        name, content = source
        try:
            if Path(name).suffix.lower() not in extensions or len(content) > MAX_CSV_BYTES:
                raise ValueError
            value = content.decode("utf-8-sig")
            if not value.strip() or "\0" in value:
                raise ValueError
        except ValueError:
            _issue(report, "invalid_source", f"Use a nonempty UTF-8 {', '.join(sorted(extensions))} source.", role)
        else:
            texts[role] = (name, value)
    return texts


def _csv_records(text, role, model, id_field, mapping, report):
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    records = {}
    try:
        headers = reader.fieldnames or []
        if not headers or len(set(headers)) != len(headers):
            _issue(report, "invalid_csv_header", "CSV headers must be present and unique.", role)
            return records
        for field, column in mapping.items():
            if column not in headers:
                code = "delivery_time_unbound" if field == "event_at" else "csv_field_unbound"
                _issue(report, code, f"CSV column {column!r} for {field} is missing.", role, field=field)
                return records
        for index, row in enumerate(reader, start=1):
            if index > MAX_CSV_ROWS:
                _issue(report, "csv_size_exceeded", f"Use at most {MAX_CSV_ROWS} data rows.", role)
                break
            record_id = row[mapping[id_field]]
            if None in row or any(value is None for value in row.values()) or record_id in records:
                _issue(report, "invalid_csv_row", f"Missing or extra cells, or duplicate ID, at line {reader.line_num}.", role)
                break
            try:
                record = model.model_validate({field: row[column] for field, column in mapping.items()})
            except ValidationError as exc:
                field = exc.errors(include_input=False)[0]["loc"][0]
                _issue(report, "invalid_csv_value", f"Invalid {field} at CSV line {reader.line_num}.", role, field=field)
                break
            records[record_id] = record
    except csv.Error:
        _issue(report, "invalid_csv", f"CSV could not be parsed near line {reader.line_num}.", role)
    return records


def _bind_tables(proposal, tables, report):
    bound = {}
    used = set()
    for role, (model, id_field, name) in RECORDS.items():
        table_name = proposal.tables.get(role)
        table = tables.get(table_name)
        if table is None or table_name in used:
            _issue(report, "ddl_table_unbound", f"Select a distinct declared DDL table for {name}.", role)
            continue
        used.add(table_name)
        mapping = proposal.mappings.get(role, {})
        columns = {column["name"]: column for column in table["columns"]}
        valid = {}
        for field in model.model_fields:
            column = columns.get(mapping.get(field, ""))
            allowed_types = FIELD_TYPES.get(field, {"string", "integer"})
            if column is None or column["type"] not in allowed_types:
                code = "delivery_time_unbound" if field == "event_at" else "ddl_field_unbound"
                _issue(report, code, f"Bind {field} to a compatible DDL column in {table_name}.", role, field=field)
                continue
            valid[field] = column["name"]
        if mapping.keys() - model.model_fields.keys() or len(set(valid.values())) != len(valid):
            _issue(report, "invalid_mapping", "Use one distinct source column per supported field.", role)
        if id_field in valid and table["primary_key"] != [valid[id_field]]:
            _issue(report, "invalid_primary_key", f"{id_field} must use the declared single-column primary key.", role)
        report.definitions["objects"].append({
            "name": name, "table": table_name, "fields": valid,
            "source_id": proposal.files["ddl"], "data_source_id": proposal.files.get(role),
        })
        if valid.keys() == model.model_fields.keys():
            bound[role] = (table, valid)
    return bound


def _check_relationships(proposal, tables, bound, report):
    for origin, source_field, target, target_field in REFERENCES:
        if origin not in bound or target not in bound:
            continue
        from_table, from_mapping = bound[origin]
        to_table, to_mapping = bound[target]
        from_column = from_mapping[source_field]
        to_column = to_mapping[target_field]
        if not any(
            key["columns"] == [from_column]
            and resolve_reference(from_table["name"], key["target_table"], tables) == to_table["name"]
            and (key["target_columns"] or to_table["primary_key"]) == [to_column]
            for key in from_table["foreign_keys"]
        ):
            code = "delivery_relationship_unbound" if origin == "fulfillment_events" else "order_relationship_unbound"
            _issue(report, code, f"DDL must declare the relationship {from_table['name']}.{from_column} to {to_table['name']}.{to_column}.", origin)
        else:
            report.definitions["relationships"].append({
                "source": RECORDS[origin][2], "source_column": from_column,
                "target": RECORDS[target][2], "target_column": to_column,
                "source_id": proposal.files["ddl"],
            })


def _check_policy_sources(proposal, sop, report):
    if not proposal.policies:
        _issue(report, "missing_policies", "Propose at least one policy version backed by the SOP.", "sop")
    name, content = sop
    try:
        prepare_documents([{"name": name, "content": content}])
    except ValueError as exc:
        _issue(report, "invalid_sop", str(exc), "sop")
        return
    text = "\n".join(document_lines(content))
    if proposal.policy_evidence.keys() - {policy.policy_id for policy in proposal.policies}:
        _issue(report, "unknown_policy_citation", "Policy citations must refer to proposed policy IDs.", "sop")
    for policy in proposal.policies:
        quote = "\n".join(document_lines(proposal.policy_evidence.get(policy.policy_id, ""))).strip()
        offset = text.find(quote)
        if not quote or offset < 0 or text.find(quote, offset + 1) >= 0:
            _issue(report, "invalid_policy_citation", f"Provide a unique verbatim SOP excerpt for {policy.policy_id}.", "sop")
            continue
        start = text.count("\n", 0, offset) + 1
        report.policy_sources[policy.policy_id] = {
            "source_id": proposal.files["sop"], "file": name,
            "start_line": start, "end_line": start + quote.count("\n"), "excerpt": quote,
        }


def _comparison_cases(cases, report):
    groups = {}
    for case in cases:
        if case.expected_status != "unknown":
            groups.setdefault(case.requested_at, {}).setdefault(case.order_line_id, case)
    for group in groups.values():
        if len(group) >= 2:
            by_status = {case.expected_status: case for case in reversed(tuple(group.values()))}
            ordered = (
                (by_status["eligible"], by_status["ineligible"])
                if len(by_status) == 2 else tuple(group.values())[:2]
            )
            return tuple(
                ComparisonRequest(id=case.id, order_line_ids=(case.order_line_id,), requested_at=case.requested_at)
                for case in ordered
            )
    _issue(report, "missing_comparison_cases", "Provide two distinct accepted or declined order lines at the same request time.")
    return None


def _run_acceptance(dataset, cases, report):
    missing_delivery_passed = False
    provenance = build_snapshot(dataset).provenance()
    for case in cases:
        result = None
        try:
            result = evaluate(dataset, case.order_line_id, case.requested_at, provenance=provenance)
        except (OrderLineNotFoundError, ReturnBeforeOrderError) as exc:
            _issue(report, "invalid_acceptance_case", str(exc), case_id=case.id)
        passed = result is not None and result.status == case.expected_status and (
            case.expected_reason_code is None or result.reason_code == case.expected_reason_code
        )
        report.cases.append({
            **case.model_dump(mode="json"),
            "actual_status": result.status if result else None,
            "actual_reason_code": result.reason_code if result else None,
            "passed": passed,
        })
        if result and not passed:
            _issue(report, "acceptance_failed", f"{case.id} did not produce its expected decision.", case_id=case.id)
        if passed and case.expected_status == "unknown" and case.expected_reason_code == "missing_delivery":
            missing_delivery_passed = True
    if not missing_delivery_passed:
        _issue(report, "missing_delivery_case_required", "Include a passing case that expects unknown with reason missing_delivery.")


def validate_build(proposal: BuildProposal, sources: dict[str, tuple[str, bytes]]) -> BuildValidation:
    """Resolve source IDs, check the mapping, and run the real decision logic."""
    report = BuildValidation()
    texts = _source_texts(proposal, sources, report)
    unknown = (
        (proposal.files.keys() - FILE_TYPES.keys())
        | (proposal.tables.keys() - RECORDS.keys())
        | (proposal.mappings.keys() - RECORDS.keys())
    )
    if unknown:
        _issue(report, "unknown_source_role", f"Unsupported role: {', '.join(sorted(unknown))}.")
    if len(set(proposal.files.values())) != len(proposal.files):
        _issue(report, "reused_source", "Select a distinct uploaded file for each source role.")
    if "sop" in texts:
        _check_policy_sources(proposal, texts["sop"], report)
    if "ddl" not in texts:
        return report
    try:
        tables = {table["name"]: table for table in parse_ddl(texts["ddl"][1], dialect=proposal.dialect)}
    except ValueError as exc:
        _issue(report, "invalid_ddl", str(exc), "ddl")
        return report
    bound = _bind_tables(proposal, tables, report)
    _check_relationships(proposal, tables, bound, report)
    if report.issues:
        return report
    records = {
        role: _csv_records(texts[role][1], role, model, id_field, bound[role][1], report)
        for role, (model, id_field, _) in RECORDS.items()
    }
    if len({case.id for case in proposal.acceptance}) != len(proposal.acceptance):
        _issue(report, "duplicate_acceptance_id", "Acceptance cases must have unique IDs.")
    comparison = _comparison_cases(proposal.acceptance, report)
    if report.issues:
        return report
    try:
        dataset = Dataset(
            orders=records["orders"],
            order_lines=records["order_lines"],
            events=records["fulfillment_events"],
            policies=PolicyBook(
                shop=proposal.shop, timezone="UTC", policy_selected_by="ordered_at",
                window_start_event="delivered", deadline_inclusive=True, versions=proposal.policies,
            ),
            comparison=comparison,
        )
        dataset.validate_deadlines()
    except (ValueError, IndexError) as exc:
        message = exc.errors(include_input=False)[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
        _issue(report, "invalid_dataset", message)
        return report
    _run_acceptance(dataset, proposal.acceptance, report)
    if not report.issues:
        report.dataset = dataset
    return report
