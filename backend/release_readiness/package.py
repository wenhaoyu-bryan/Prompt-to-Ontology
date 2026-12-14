"""Data-only release package, with acceptance expectations outside the snapshot."""

from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from p2o.execution import SnapshotProvenance
from p2o.packages import Manifest as BaseManifest, PackageWorkspace, acceptance_report, canonical, check_files
from p2o.storage import SnapshotRecord
from p2o.workspace import Revision, WorkspaceError

from .service import CAPABILITY, EVALUATOR, MAPPING, Capture, Inputs, Policy, Sha, evaluate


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


class Material(BaseModel):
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
        return Revision(self.record.snapshot_id, canonical(self.material))

    @classmethod
    def read(cls, directory: Path, *, with_tests=True):
        manifest, policy = read_definition(directory)
        check_files(directory, ["evidence.json"])
        capture = Capture.model_validate_json((directory / "evidence.json").read_bytes())
        inputs = Inputs(policy=policy, capture=capture)
        record = SnapshotRecord.build(MAPPING, canonical(inputs))
        expected = None
        if with_tests:
            check_files(directory, ["expected.json"])
            path = directory / "expected.json"
            if path.exists():
                expected = Expected.model_validate_json(path.read_bytes())
        return cls(record, inputs, Material(manifest=manifest, expected=expected))

    @classmethod
    def restore(cls, record, metadata, store, db, subject_ids):
        material = Material.model_validate_json(metadata)
        if record.mapping_version != material.manifest.mapping_version:
            raise WorkspaceError("Incompatible input mapping")
        return cls(record, Inputs.model_validate_json(record.payload), material)

    def bind(self):
        provenance = SnapshotProvenance(snapshot_id=self.record.snapshot_id, mapping_version=MAPPING,
                                        evaluation_version=EVALUATOR)
        return provenance, partial(evaluate, self.inputs, provenance)

    def describe(self):
        provenance, _ = self.bind()
        return {
            "package": self.material.manifest.name, "version": self.material.manifest.version,
            "revision": self.revision.id, "repository": self.inputs.policy.repository,
            "commit": self.inputs.capture.commit, "captured_at": self.inputs.capture.captured_at.isoformat(),
            **provenance.model_dump(),
        }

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
    evaluation_version = EVALUATOR
    package_type = ReleasePackage

    @staticmethod
    def bind_source(directory, db, pin, subject_ids):
        return ReleasePackage.read(directory, with_tests=False).bind()
