"""Review and publish a Retail Returns build against its exact reviewed inputs."""

from contextlib import contextmanager
import csv
from datetime import UTC, datetime
from hashlib import sha256
from io import StringIO
from itertools import islice
import json
from pathlib import Path
from uuid import uuid4

from .bindings import DeliveryBindingError
from .build_inputs import BuildProposal, validate_build
from .service import (
    Dataset,
    EVALUATION_VERSION,
    OrderLineNotFoundError,
    PublishedAcceptance,
    PublishedBuild,
    RetailReturnsService,
    ReturnBeforeOrderError,
    build_snapshot,
    evaluate,
)
from .snapshots import SnapshotStore


FILE_KINDS = {".csv": "csv", ".sql": "ddl", ".ddl": "ddl", ".md": "sop"}
MAX_FILES = 8
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_TEXT_PREVIEW = 24_000
MAX_CSV_PREVIEW_COLUMNS = 40
MAX_CSV_PREVIEW_CELL = 160


class BuildError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value) -> str:
    return sha256(_canonical(value).encode("utf-8")).hexdigest()


def _summarize_source(source_id: str, name: str, kind: str, payload: bytes) -> dict:
    source = {"id": source_id, "name": name, "kind": kind}
    content = payload.decode("utf-8-sig")
    if kind != "csv":
        return {**source, "text_preview": content[:MAX_TEXT_PREVIEW], "truncated": len(content) > MAX_TEXT_PREVIEW}
    try:
        rows = list(islice(csv.reader(StringIO(content, newline=""), strict=True), 4))
    except csv.Error:
        rows = []
    preview = [[cell[:MAX_CSV_PREVIEW_CELL] for cell in row[:MAX_CSV_PREVIEW_COLUMNS]] for row in rows]
    return {**source, "columns": preview[0] if preview else [], "example_rows": preview[1:]}


def _outcome(decision) -> dict:
    return {
        "status": decision.status,
        "reason_code": decision.reason_code,
        "policy_id": decision.policy.policy_id,
        "deadline_at": decision.model_dump(mode="json")["deadline_at"],
    }


class RetailBuildStore(SnapshotStore):
    def __init__(self, service: RetailReturnsService):
        super().__init__(service.store.path)
        self.service = service

    @contextmanager
    def _build_transaction(self):
        with self._write() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS retail_build_sources (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, content BLOB NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS retail_build_drafts (
                    id TEXT PRIMARY KEY, record TEXT NOT NULL, candidate TEXT
                )
            """)
            connection.execute("""
                CREATE INDEX IF NOT EXISTS retail_build_drafts_updated
                ON retail_build_drafts(json_extract(record, '$.updated_at'))
            """)
            yield connection

    @staticmethod
    def _source(connection, source_id: str):
        row = connection.execute(
            "SELECT name, kind, content FROM retail_build_sources WHERE id = ?", (source_id,),
        ).fetchone()
        if row is None:
            raise BuildError(404, f"Uploaded source not found: {source_id}")
        return row

    @staticmethod
    def _draft(connection, draft_id: str):
        row = connection.execute(
            "SELECT record, candidate FROM retail_build_drafts WHERE id = ?", (draft_id,),
        ).fetchone()
        if row is None:
            raise BuildError(404, "Retail build draft not found")
        draft = json.loads(row[0])
        draft.setdefault("updated_at", None)
        return draft, row[1]

    @staticmethod
    def _save(connection, draft: dict, candidate: str | None) -> None:
        draft["updated_at"] = datetime.now(UTC).isoformat(timespec="microseconds")
        connection.execute(
            """INSERT INTO retail_build_drafts(id, record, candidate) VALUES (?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET record = excluded.record, candidate = excluded.candidate""",
            (draft["id"], _canonical(draft), candidate),
        )

    def register(self, uploads: list[tuple[str, bytes]]) -> list[dict]:
        if not uploads or len(uploads) > MAX_FILES or sum(len(body) for _, body in uploads) > MAX_UPLOAD_BYTES:
            raise BuildError(413, "Upload 1–8 files with at most 8 MiB total")
        records = []
        summaries = []
        for submitted_name, body in uploads:
            name = Path(submitted_name.replace("\\", "/")).name
            kind = FILE_KINDS.get(Path(name).suffix.lower())
            if kind is None or len(name) > 160 or any(ord(char) < 32 for char in name):
                raise BuildError(422, "Source filenames must identify CSV, SQL, DDL, or Markdown files")
            if not body or len(body) > MAX_FILE_BYTES:
                raise BuildError(413, "Each source file must be nonempty and at most 2 MiB")
            source_id = f"src-{uuid4().hex}"
            try:
                summary = _summarize_source(source_id, name, kind, body)
            except UnicodeDecodeError:
                raise BuildError(422, f"Source {name} must be UTF-8 text") from None
            records.append((source_id, name, kind, body))
            summaries.append({key: summary[key] for key in ("id", "name", "kind")})
        with self._build_transaction() as connection:
            connection.executemany("INSERT INTO retail_build_sources VALUES (?, ?, ?, ?)", records)
        return summaries

    def create(self, goal: str, source_ids: list[str]) -> dict:
        if len(set(source_ids)) != len(source_ids):
            raise BuildError(422, "Use each uploaded source ID once")
        with self._build_transaction() as connection:
            sources = [
                _summarize_source(source_id, *self._source(connection, source_id))
                for source_id in source_ids
            ]
            draft = {
                "id": f"build-{uuid4().hex}", "goal": goal, "sources": sources,
                "revision": 1, "status": "draft", "proposal": None, "preview": None,
                "snapshot_id": None, "evaluation_version": None,
            }
            self._save(connection, draft, None)
            return draft

    def get(self, draft_id: str) -> dict:
        with self._build_transaction() as connection:
            draft, _ = self._draft(connection, draft_id)
            return draft

    def list_recent(self, limit: int) -> list[dict]:
        with self._build_transaction() as connection:
            rows = connection.execute(
                """SELECT record FROM retail_build_drafts
                   ORDER BY json_extract(record, '$.updated_at') DESC, rowid DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        drafts = []
        for (record,) in rows:
            draft = json.loads(record)
            preview = draft["preview"]
            drafts.append({
                "id": draft["id"],
                "goal": draft["goal"],
                "revision": draft["revision"],
                "status": draft["status"],
                "updated_at": draft.get("updated_at"),
                "sources": [
                    {key: source[key] for key in ("id", "name", "kind")}
                    for source in draft["sources"]
                ],
                "blocking_issues": preview["issues"] if preview else [],
                "has_preview": preview is not None,
                "snapshot_id": draft["snapshot_id"],
            })
        return drafts

    @staticmethod
    def _check_draft(draft: dict, revision: int) -> None:
        if draft["status"] != "draft" or draft["revision"] != revision:
            raise BuildError(409, "Draft changed or was already submitted. Reload its current revision")

    def preview(self, draft_id: str, revision: int, proposal: BuildProposal) -> dict:
        with self._build_transaction() as connection:
            draft, _ = self._draft(connection, draft_id)
            self._check_draft(draft, revision)
            source_ids = {row["id"] for row in draft["sources"]}
            if set(proposal.files.values()) - source_ids:
                raise BuildError(422, "Proposals can only reference sources attached to this draft")
            sources = {}
            for source_id in set(proposal.files.values()):
                name, _, payload = self._source(connection, source_id)
                sources[source_id] = (name, payload)

        baseline = self.service.load_snapshot()
        validated = validate_build(proposal, sources)
        preview = validated.model_dump(mode="json", exclude={"dataset"})
        preview.update(baseline_snapshot_id=baseline.snapshot_id, evaluation_version=EVALUATION_VERSION, impact=[])
        candidate = None
        if validated.dataset is not None and not validated.issues:
            build = PublishedBuild(
                draft_id=draft_id,
                source_files={role: sources[source_id][0] for role, source_id in proposal.files.items()},
                mappings=proposal.mappings,
                acceptance=[PublishedAcceptance.model_validate(case.model_dump()) for case in proposal.acceptance],
            )
            dataset = validated.dataset.model_copy(update={"build": build})
            candidate = dataset.model_dump_json()
            before_version = baseline.provenance()
            draft_version = build_snapshot(dataset).provenance()
            for case in build.acceptance:
                try:
                    before = _outcome(evaluate(baseline.dataset, case.order_line_id, case.requested_at, provenance=before_version))
                except (OrderLineNotFoundError, ReturnBeforeOrderError, DeliveryBindingError):
                    before = None
                after = _outcome(evaluate(dataset, case.order_line_id, case.requested_at, provenance=draft_version))
                preview["impact"].append({"id": case.id, "order_line_id": case.order_line_id, "before": before, "after": after})

        proposed = proposal.model_dump(mode="json")
        preview["hash"] = _digest([draft_id, revision + 1, proposed, preview, candidate])
        with self._build_transaction() as connection:
            latest, _ = self._draft(connection, draft_id)
            self._check_draft(latest, revision)
            latest.update(revision=revision + 1, proposal=proposed, preview=preview)
            self._save(connection, latest, candidate)
            return latest

    @staticmethod
    def _approved_preview(draft: dict, candidate: str | None, revision: int, preview_hash: str) -> dict:
        preview = draft["preview"]
        if draft["revision"] != revision or not preview or preview["hash"] != preview_hash:
            raise BuildError(409, "Use the exact current revision and preview hash")
        if preview["issues"] or candidate is None:
            raise BuildError(422, "Resolve the blocking validation issues before review")
        if preview["evaluation_version"] != EVALUATION_VERSION:
            raise BuildError(409, "The evaluation version changed. Create a fresh preview")
        return preview

    def submit(self, draft_id: str, revision: int, preview_hash: str) -> dict:
        with self._build_transaction() as connection:
            draft, candidate = self._draft(connection, draft_id)
            preview = self._approved_preview(draft, candidate, revision, preview_hash)
            if draft["status"] in {"submitted", "published"}:
                return draft
            active = self._read(connection)
            if active is None or active.snapshot_id != preview["baseline_snapshot_id"]:
                raise BuildError(409, "The active version changed. Preview against current data")
            draft["status"] = "submitted"
            self._save(connection, draft, candidate)
            return draft

    def publish(self, draft_id: str, revision: int, preview_hash: str) -> dict:
        with self._build_transaction() as connection:
            draft, candidate = self._draft(connection, draft_id)
            preview = self._approved_preview(draft, candidate, revision, preview_hash)
            if draft["status"] == "published":
                return draft
            if draft["status"] != "submitted":
                raise BuildError(409, "Submit this preview for review before publishing")
            active = self._read(connection)
            if active is None or active.snapshot_id != preview["baseline_snapshot_id"]:
                raise BuildError(409, "The active version changed since review. Create and review a new draft")
            dataset = Dataset.model_validate_json(candidate)
            snapshot = build_snapshot(dataset, f"retail-build-v1-{preview_hash}")
            self._activate(connection, snapshot.record)
            draft.update(status="published", snapshot_id=snapshot.snapshot_id, evaluation_version=EVALUATION_VERSION)
            self._save(connection, draft, candidate)
            return draft
