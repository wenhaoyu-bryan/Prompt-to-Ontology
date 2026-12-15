"""Data-only release package, with acceptance expectations outside the snapshot."""

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from p2o.execution import SnapshotProvenance, SnapshotRequestError
from p2o.packages import (
    Manifest as BaseManifest, PackageMaterial, PackageWorkspace, acceptance_report, bound_mapping,
    canonical, check_files, read_rules,
)
from p2o.storage import SnapshotRecord

from .service import CAPABILITY, EVALUATOR, MAPPING, RULE_FIELDS, Capture, Inputs, Policy, Sha, evaluate


class Manifest(BaseManifest):
    name: Literal["release-readiness"]
    capability: Literal["release-readiness"]
    mapping_version: Literal[MAPPING]
    evaluation_version: Literal[EVALUATOR]


class Expected(BaseModel):
    model_config = ConfigDict(extra="forbid")
    commit: Sha
    version: str | None
    status: Literal["ready", "blocked", "unknown"]
    reason_code: str
    failed_requirements: list[str]
    missing_evidence: list[str]
    run_id: int | None


class Material(PackageMaterial):
    manifest: Manifest
    expected: Expected | None = None


def read_definition(directory: Path):
    check_files(directory, ["p2o.json", "policy.json"])
    return (Manifest.model_validate_json((directory / "p2o.json").read_bytes()),
            Policy.model_validate_json((directory / "policy.json").read_bytes()))


@dataclass(frozen=True)
class ReleasePackage:
    record: SnapshotRecord
    inputs: Inputs
    material: Material

    @property
    def revision(self):
        return self.material.revision_for(self.record.snapshot_id)

    @classmethod
    def read(cls, directory: Path, *, with_tests=True):
        manifest, policy = read_definition(directory)
        check_files(directory, ["evidence.json"])
        capture = Capture.model_validate_json((directory / "evidence.json").read_bytes())
        inputs = Inputs(policy=policy, capture=capture)
        rules = read_rules(directory, RULE_FIELDS)
        record = SnapshotRecord.build(bound_mapping(MAPPING, rules), canonical(inputs))
        expected = None
        if with_tests:
            check_files(directory, ["expected.json"])
            path = directory / "expected.json"
            if path.exists():
                expected = Expected.model_validate_json(path.read_bytes())
        return cls(record, inputs, Material(manifest=manifest, expected=expected, decision_rules=rules))

    @classmethod
    def restore(cls, record, metadata, store, db, subject_ids):
        material = Material.model_validate_json(metadata)
        material.verify_mapping(record, RULE_FIELDS)
        return cls(record, Inputs.model_validate_json(record.payload), material)

    def review_policies(self):
        return [self.inputs.policy.model_dump(mode="json")]

    def review_cases(self):
        yield "capture", self.inputs.capture.commit, self.inputs.capture.captured_at

    def bind(self):
        provenance = SnapshotProvenance(
            snapshot_id=self.record.snapshot_id, mapping_version=self.record.mapping_version,
            evaluation_version=EVALUATOR,
        )
        return provenance, partial(evaluate, self.inputs, provenance, rules=self.material.decision_rules)

    def describe(self):
        provenance, _ = self.bind()
        return {
            "package": self.material.manifest.name, "version": self.material.manifest.version,
            "revision": self.revision.id, "repository": self.inputs.policy.repository,
            "commit": self.inputs.capture.commit, "captured_at": self.inputs.capture.captured_at.isoformat(),
            **provenance.model_dump(), **self.material.rule_details(),
        }

    def with_rules(self, rules):
        record, material = self.material.with_rules(self.record, rules)
        return ReleasePackage(record, self.inputs, material)

    def preview_cases(self, directory, lines, at):
        if lines:
            raise SnapshotRequestError("--line is only available for return eligibility")
        capture = self.inputs.capture
        yield None, (capture.commit,), at or capture.captured_at

    def test(self):
        capture = self.inputs.capture
        _, check = self.bind()
        row = check(capture.commit, capture.captured_at)
        expected = self.material.expected
        failures = []
        if expected:
            actual = row.model_dump(mode="json", include=set(Expected.model_fields))
            actual["run_id"] = row.evidence.run.id if row.evidence.run else None
            fields = [key for key, value in expected.model_dump().items() if actual[key] != value]
            if fields:
                failures.append({"commit": capture.commit, "fields": fields, "actual": actual})
        return acceptance_report(int(expected is not None), 1, int(expected is not None), failures)


class ReleaseWorkspace(PackageWorkspace):
    domain = CAPABILITY
    rule_fields = RULE_FIELDS
    evaluation_version = EVALUATOR
    package_type = ReleasePackage

    @staticmethod
    def bind_source(directory, db, pin, subject_ids):
        return ReleasePackage.read(directory, with_tests=False).bind()
