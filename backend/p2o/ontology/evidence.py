"""Opt-in local verification of a source line range. No source text goes into the snapshot."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re


def _resolve(path):
    try:
        return path.resolve(strict=True)
    except RuntimeError:
        raise ValueError("Could not resolve source path") from None


def source_reader(root: Path):
    root = _resolve(root)
    if not root.is_dir():
        raise ValueError("Expected a directory for --source-root")

    @lru_cache(maxsize=32)
    def read(name):
        path = Path(name)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("Evidence sources must be relative to --source-root")
        resolved = _resolve(root / path)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise ValueError("Evidence source is outside --source-root or is not a file")
        return resolved.read_text(encoding="utf-8-sig").split("\n")

    def extract(item, label):
        match = re.fullmatch(r"L([1-9][0-9]*)(?:-L([1-9][0-9]*))?", item.locator)
        if not match:
            raise ValueError("Use L3 or L3-L5 for --source-root")
        first, last = int(match[1]), int(match[2] or match[1])
        lines = read(item.source)
        text = "\n".join(lines[first - 1:last])
        if last > len(lines) or not text.strip():
            raise ValueError(f"Empty or invalid evidence range for {label}")
        digest = sha256(text.encode()).hexdigest()
        if item.sha256 is not None and item.sha256 != digest:
            raise ValueError(f"Evidence changed for {label} at {item.locator}")
        return text, digest

    return extract


def verify_sources(rows, root: Path, *, pin=False):
    extract = source_reader(root)
    checked = pinned = 0
    for row in rows:
        if not row.evidence:
            raise ValueError(f"{row.type}/{row.id} needs evidence for source verification")
        for item in row.evidence:
            _, digest = extract(item, f"{row.type}/{row.id}")
            if pin:
                item.sha256 = digest
            checked += 1
            pinned += item.sha256 is not None
    return {"checked": checked, "pinned": pinned}
