"""Bind a captured GitHub main commit to this project's automatic publication policy."""

from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import PrivateAttr, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from p2o.declarative import Fact, RuleSet, RuleTrace
from p2o.execution import Scope, SnapshotProvenance, SnapshotRequestError, SubjectNotFoundError
from p2o.rules import Requirement, decide

from .versions import RESET_VERSION, parse_version, tag_status, validate_tag


CAPABILITY = Scope("release-readiness", "release-readiness", "GitCommit")
MAPPING = "github-actions-v1"
EVALUATOR = "release-readiness-v1"
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
Text = Annotated[str, Field(min_length=1)]
VERSION_KEYS = ("VERSION", "frontend/package.json", "frontend/package-lock.json", "frontend/package-lock.json#packages-root")

RULE_FIELDS = {
    "repository": Fact(kind="string", description="Repository owner/name"),
    "version": Fact(kind="string", description="Candidate version from VERSION", missing_key="VERSION"),
    "required_check_count": Fact(kind="number", description="Number of checks required by the package policy"),
    "ci_attempt": Fact(kind="number", description="Attempt of the matching main push run", missing_key="main_push_ci"),
    "capture_age_minutes": Fact(kind="number", description="Fractional minutes from capture to query"),
}


class CommitNotFoundError(SubjectNotFoundError):
    pass


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Policy(Model):
    policy_id: Text
    repository: str = Field(pattern=r"^[a-zA-Z0-9_-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")
    branch: Literal["main"]
    workflow: Literal["ci.yml"]
    required_checks: list[Text] = Field(min_length=1)

    @model_validator(mode="after")
    def unique(self):
        if len(set(self.required_checks)) != len(self.required_checks) or any(
            name != name.strip() for name in self.required_checks
        ):
            raise ValueError("Required check names must be unique and trimmed")
        return self


class Job(Model):
    id: int = Field(gt=0, strict=True)
    name: Text
    status: Text
    conclusion: Text | None = None


class Run(Model):
    id: int = Field(gt=0, strict=True)
    attempt: int = Field(gt=0, strict=True)
    head_sha: Sha
    event: Text
    branch: Text
    workflow: Text
    status: Text
    conclusion: Text | None = None
    jobs: list[Job]

    @model_validator(mode="after")
    def unique(self):
        for values in ([j.name for j in self.jobs], [j.id for j in self.jobs]):
            if len(set(values)) != len(values):
                raise ValueError("Ambiguous CI job identity in one run")
        return self


class Capture(Model):
    repository: Text
    captured_at: AwareDatetime
    commit: Sha
    main_sha: Sha | None = None
    versions: dict[str, Text] = Field(default_factory=dict)
    tags: dict[str, Sha] | None = None
    legacy_tags: dict[str, Sha] | None = None
    published: list[Text] | None = None
    run: Run | None = None
    protected_checks: list[Text] | None = None

    @model_validator(mode="after")
    def validate_capture(self):
        if self.captured_at.utcoffset() != timedelta(0):
            raise ValueError("Use UTC for capture time")
        if self.versions.keys() - set(VERSION_KEYS):
            raise ValueError("Unrecognized version file binding")
        return self


class Inputs(Model):
    policy: Policy
    capture: Capture

    @model_validator(mode="after")
    def bind_repository(self):
        if self.policy.repository != self.capture.repository:
            raise ValueError("Source repository differs from the installed policy")
        return self


class Evidence(Model):
    captured_at: AwareDatetime
    commit_url: str
    main_sha: Sha | None
    versions: dict[str, str]
    tag_object: Sha | None
    release_url: str | None
    run_url: str | None
    run: Run | None
    protected_checks: list[str] | None
    tag_detail: str | None


class Readiness(SnapshotProvenance):
    # Retain the executed checks for inspection without changing the public decision payload.
    _checks: tuple[Requirement, ...] = PrivateAttr(default=())

    repository: str
    commit: Sha
    requested_at: AwareDatetime
    version: str | None
    status: Literal["ready", "blocked", "unknown"]
    reason_code: str
    policy: Policy
    failed_requirements: list[str]
    missing_evidence: list[str]
    evidence: Evidence

    @property
    def subject_id(self):
        return self.commit


class ConfiguredReadiness(Readiness):
    rule_evaluation: RuleTrace


def _success(status, conclusion):
    if status != "completed" or conclusion is None:
        return None
    return conclusion == "success"


def _matching_run(inputs: Inputs):
    capture, policy = inputs.capture, inputs.policy
    run = capture.run
    if run and (run.head_sha, run.branch, run.event, run.workflow) == (
        capture.commit, policy.branch, "push", policy.workflow,
    ):
        return run
    return None


def _ci_facts(policy: Policy, run: Run | None):
    if not run:
        yield Requirement("main_push_ci", None, "ci_failed", "missing_main_push_ci")
        return
    jobs = {j.name: j for j in run.jobs}
    for name in policy.required_checks:
        job = jobs.get(name)
        yield Requirement(
            f"check:{name}", _success(job.status, job.conclusion) if job else None,
            "required_check_failed", "required_check_pending" if job else "missing_required_check",
        )
    yield Requirement("main_push_ci", _success(run.status, run.conclusion), "ci_failed", "ci_pending")


def _tag_fact(capture: Capture, version: str):
    """Use the tag ordering and archive logic used by the real release script."""
    try:
        _, suffix = parse_version(version)
    except ValueError as exc:
        return Requirement("version", False, "invalid_version"), str(exc)
    if suffix or version == RESET_VERSION:
        return Requirement("automatic_release", False, "manual_release_required"), None
    tags, legacy = capture.tags, capture.legacy_tags
    if tags is None or legacy is None:
        return Requirement("tag_history", None, "invalid_tag", "missing_tag_history"), None
    tag = f"v{version}"
    if tag_status(version, tags, legacy) == "active":
        if capture.published is None:
            return Requirement("release_list", None, "release_exists", "missing_release_list"), None
        reason = "version_already_released" if tag in capture.published else "tag_without_release"
        return Requirement("unused_version", False, reason), None
    if capture.published is not None and tag in capture.published:
        return Requirement("unused_version", False, "release_without_tag"), None
    try:
        validate_tag(version, tags, legacy)
    except ValueError as exc:
        return Requirement("tag_order", False, "tag_policy_failed"), str(exc)
    if capture.published is None:
        return Requirement("release_list", None, "release_exists", "missing_release_list"), None
    return Requirement("unused_version", True, "release_exists"), None


def evaluate(
    inputs: Inputs, provenance: SnapshotProvenance, commit: str, at: datetime, *, rules: RuleSet | None = None,
) -> Readiness:
    capture, policy = inputs.capture, inputs.policy
    if commit != capture.commit:
        raise CommitNotFoundError("Commit is absent from this capture. Use the full recorded SHA.")
    if at < capture.captured_at:
        raise SnapshotRequestError("Request precedes the captured GitHub evidence")
    version = capture.versions.get("VERSION")
    facts = [Requirement("main_head", capture.main_sha == commit if capture.main_sha else None,
                         "main_advanced", "missing_main_head")]
    for key in VERSION_KEYS:
        seen = capture.versions.get(key)
        if seen and not version:
            continue  # A present field cannot be compared until the root version is available.
        facts.append(Requirement(key, seen == version if seen else None,
                                 "version_mismatch", "missing_version_file"))
    protection = capture.protected_checks
    facts.append(Requirement("protected_checks", set(protection) == set(policy.required_checks)
                             if protection is not None else None, "check_policy_changed", "missing_check_policy"))
    matched = _matching_run(inputs)
    facts.extend(_ci_facts(policy, matched))
    detail = None
    if version:
        tag_fact, detail = _tag_fact(capture, version)
        facts.append(tag_fact)
    trace = None
    if rules:
        trace = rules.evaluate({
            "repository": policy.repository, "version": version, "required_check_count": len(policy.required_checks),
            "ci_attempt": matched.attempt if matched else None,
            "capture_age_minutes": (at - capture.captured_at) / timedelta(minutes=1),
        })
        facts.extend(trace.requirements())
    verdict = decide(facts, allow="ready", deny="blocked", success="publication_checks_passed")
    base = f"https://github.com/{policy.repository}"
    tag = f"v{version}"
    run = capture.run
    evidence = Evidence(
        captured_at=capture.captured_at, commit_url=f"{base}/commit/{commit}", main_sha=capture.main_sha,
        versions=capture.versions, tag_object=(capture.tags or {}).get(tag),
        release_url=f"{base}/releases/tag/{tag}" if tag in (capture.published or []) else None,
        run_url=f"{base}/actions/runs/{run.id}/attempts/{run.attempt}" if run else None,
        run=run, protected_checks=protection, tag_detail=detail,
    )
    output = ConfiguredReadiness if trace else Readiness
    result = output(
        **provenance.model_dump(), repository=policy.repository, commit=commit, requested_at=at,
        version=version, status=verdict.status, reason_code=verdict.reason_code, policy=policy,
        failed_requirements=list(verdict.failed), evidence=evidence,
        missing_evidence=trace.missing_evidence(verdict.missing, RULE_FIELDS) if trace else list(verdict.missing),
        **({"rule_evaluation": trace} if trace else {}),
    )
    result._checks = tuple(facts)
    return result
