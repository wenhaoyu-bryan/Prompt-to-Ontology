"""Opt-in local verification of a source line range. No source text goes into the snapshot."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re


def resolve_source(path):
    try:
        return path.resolve(strict=True)
    except RuntimeError:
        raise ValueError("Could not resolve source path") from None


def line_range(citation):
    match = re.fullmatch(r"L([1-9][0-9]*)(?:-L([1-9][0-9]*))?", citation.locator)
    if not match:
        raise ValueError("Use L3 or L3-L5 for --source-root")
    first, last = int(match[1]), int(match[2] or match[1])
    if last < first:
        raise ValueError("Invalid evidence range")
    return first, last


def _lines(citation, read):
    first, last = line_range(citation)
    lines = read(citation.source)
    text = "\n".join(lines[first - 1:last])
    if last > len(lines) or not text.strip():
        return None
    return text


def line_digest(citation, read):
    text = _lines(citation, read)
    return sha256(text.encode()).hexdigest() if text else None


def source_reader(root: Path):
    root = resolve_source(root)
    if not root.is_dir():
        raise ValueError("Expected a directory for --source-root")

    @lru_cache(maxsize=32)
    def read(name):
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("Evidence sources must be relative to --source-root")
        resolved = resolve_source(root / path)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("Evidence source is outside --source-root or is not a file")
        return resolved.read_text(encoding="utf-8-sig").split("\n")

    return read


def requirement_excerpt(citation, root: Path):
    """Return the exact cited text for local review. Persist only its location and digest."""
    text = _lines(citation, source_reader(root))
    if not text:
        raise ValueError("Empty or invalid requirement citation")
    actual = sha256(text.encode()).hexdigest()
    if citation.sha256 and citation.sha256 != actual:
        raise ValueError("Requirement source changed. Review the original text again")
    return text, citation.model_copy(update={"sha256": actual})


def verify_sources(rows, root: Path, *, pin=False):
    read = source_reader(root)
    checked = pinned = 0
    for row in rows:
        if not row.evidence:
            raise ValueError(f"{row.type}/{row.id} needs evidence for source verification")
        for item in row.evidence:
            digest = line_digest(item, read)
            if digest is None:
                raise ValueError(f"Empty or invalid evidence range for {row.type}/{row.id}")
            if item.sha256 is not None and item.sha256 != digest:
                raise ValueError(f"Evidence changed for {row.type}/{row.id} at {item.locator}")
            if pin:
                item.sha256 = digest
            checked += 1
            pinned += item.sha256 is not None
    return {"checked": checked, "pinned": pinned}
