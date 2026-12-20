"""Find explicit, line-addressable claims in a caller-selected local source directory."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re

from pydantic import Field

from .evidence import resolve_source
from .model import Evidence, Identity, Key, Model, Name, RecordId, Scalar, canonical, decode_json


class Sources(Model):
    records: list[RecordId] = Field(default_factory=list)
    markdown_type: Name | None = None
    wiki_link: Name | None = None
    properties: list[Name] = Field(default_factory=list)

    def check(self, schema):
        if len(set(self.records)) != len(self.records) or len(set(self.properties)) != len(self.properties):
            raise ValueError("Specify each input file and property once")
        if self.markdown_type is None:
            if self.wiki_link or self.properties:
                raise ValueError("Specify --markdown-type with --wiki-link or --property")
            return
        obj = schema.lookup(self.markdown_type)
        if set(self.properties) - {p.name for p in obj.properties}:
            raise ValueError("Unknown Markdown property")
        if self.wiki_link:
            link = schema.lookup(self.wiki_link, relation=True)
            if link.source_type != obj.name or link.target_type != obj.name or any(p.required for p in link.properties):
                raise ValueError("A wiki link must reference the same object type with no required edge fields")


class RawRecord(Identity):
    """An authoritative source row, without pointers to other documents or change operations."""

    properties: dict[Name, Scalar] = Field(default_factory=dict)
    source_id: RecordId | None = None
    target_id: RecordId | None = None


@dataclass
class Claim:
    key: Key
    values: dict
    citation: Evidence
    ends: tuple[str, str] | None = None


def _citation(name, number, line):
    return Evidence(source=name, locator=f"L{number}", sha256=sha256(line.encode()).hexdigest())


def _documents(root):
    def fail(exc):
        raise exc

    for folder, dirs, names in os.walk(root, onerror=fail):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(folder) / d).is_symlink())
        for name in sorted(names):
            path = Path(folder) / name
            if not name.startswith(".") and path.suffix.lower() in (".md", ".txt") and not path.is_symlink():
                yield path.relative_to(root).as_posix()


def _scalar(text):
    # Only flat, unambiguous scalars. Never execute tags, references or templates.
    text = text.strip()
    if not text or text.lower() in {"null", "unknown", "tbd", "n/a", "none", "yes", "no", "on", "off"}:
        return None
    if text.startswith('"') or text in ("true", "false") or re.fullmatch(r"-?\d+(\.\d+)?", text):
        try:
            return decode_json(text)
        except ValueError:
            return None
    if re.fullmatch(r"[\w][\w ./+-]*", text):
        return text
    return None


_HIDDEN = re.compile(r"<!--|-->|%%|~{2}|</?(?:pre|code|script|style|textarea|del|s|strike)\b[^>]*>", re.I)


def visible_lines(lines, start=0):
    """Yield numbered Markdown lines outside examples and hidden passages. NUL marks inline code."""
    fence = comment = inline = None
    for number, line in enumerate(lines[start:], start + 1):
        if not line.strip() or line.lstrip().startswith(">"):
            inline = None
            continue
        if fence:
            if len(line.strip()) >= len(fence) and set(line.strip()) == {fence[0]}:
                fence = None
            continue
        if not comment and not inline and (match := re.match(r" {0,3}(\x60{3,}|~{3,})", line)):
            fence = match[1]
            continue
        # An inline code span can cross lines. Keep unrelated links elsewhere in a table row.
        if not comment and ("\x60" in line or inline):
            visible = []
            for part in re.split(r"(\x60+)", line):
                if part.startswith("\x60"):
                    if inline == part:
                        inline = None
                    elif inline is None:
                        inline = part
                        visible.append("\0")
                elif not inline:
                    visible.append(part)
            line = "".join(visible)
        hidden = bool(comment)
        for marker in _HIDDEN.findall(line):
            marker = marker.lower()
            hidden = True
            if comment == marker:
                comment = None
            elif comment is None and marker in ("<!--", "%%"):
                comment = "-->" if marker == "<!--" else marker
            elif comment is None and marker.startswith("<") and not marker.startswith("</"):
                comment = "</" + marker[1:-1].split()[0] + ">"
        if hidden or line.startswith(("    ", "\t")):
            continue
        yield number, line


def _links(lines, start):
    """Accept literal wiki references. Omit examples, embeds and hidden passages."""
    for number, line in visible_lines(lines, start):
        for match in re.finditer(r"(?<![!\\\[])\[\[([^\[\]]+)\]\](?!\])", line):
            target = match[1].replace(r"\|", "|").split("|", 1)[0].split("#", 1)[0].strip().removesuffix(".md")
            if target and "\\" not in target:
                yield number, target


class SourceIndex:
    """Bind the complete file set to a review, including negative searches."""

    def __init__(self, data, root: Path, scope: Sources):
        scope.check(data.schema)
        root = resolve_source(root)
        if not root.is_dir():
            raise ValueError("Expected a directory for --source-root")
        self.lines = {}
        self.claims = defaultdict(list)
        self.links = defaultdict(set)
        self.blocked = set()
        self._leads = {}
        names = set(scope.records)
        if scope.markdown_type or not names:
            names.update(_documents(root))
        hashes = {}
        total = 0
        for name in sorted(names):
            path = Path(name)
            if (path.is_absolute() or path.as_posix() != name or "\\" in name
                    or any(part.startswith(".") for part in path.parts)
                    or (name in scope.records and path.suffix != ".jsonl")):
                raise ValueError("Expected a relative .jsonl source under --source-root")
            file = root / path
            if resolve_source(file) != file or not file.is_file():
                raise ValueError("Use regular source files under --source-root without symlinks")
            total += file.stat().st_size
            if total > 64 * 1024 * 1024 or len(self.lines) >= 10000:
                raise ValueError("Source scope exceeds 64 MiB or 10000 files. Select a smaller directory")
            raw = file.read_bytes()
            hashes[name] = sha256(raw).hexdigest()
            self.lines[name] = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.digest = sha256(canonical(hashes).encode()).hexdigest()
        self._records(scope, data.schema)
        if scope.markdown_type:
            self._markdown(scope, data)

    def _records(self, scope, schema):
        for name in sorted(scope.records):
            for number, line in enumerate(self.lines[name], 1):
                if not line.strip():
                    continue
                row = RawRecord.model_validate(decode_json(line))
                edge = bool(row.model_fields_set & {"target_id", "source_id"})
                if edge and not (row.source_id and row.target_id):
                    raise ValueError("Each raw link needs two endpoint IDs")
                spec = schema.lookup(row.type, relation=edge)
                spec.check(row.properties, partial=True)
                self._add(Claim(row.key, row.properties, _citation(name, number, line),
                                (row.source_id, row.target_id) if edge else None))

    def _add(self, claim):
        self.claims[claim.ends is not None, claim.key].append(claim)
        if claim.ends:
            for direction, endpoint in zip(("out", "in"), claim.ends):
                self.links[claim.key[0], direction, endpoint].add(claim.key)

    def _markdown(self, scope, data):
        # Only bind a unique filename stem to an existing ID. Aliases cannot override identity.
        paths = defaultdict(list)
        for name in self.lines:
            if name.endswith(".md"):
                paths[Path(name).stem].append(name)
        for stem, files in paths.items():
            key = scope.markdown_type, stem
            if len(files) != 1 or key not in data.facts:
                continue
            name = files[0]
            lines = self.lines[name]
            start = 0
            if lines[0] == "---":
                if "---" not in lines[1:]:
                    continue
                start = lines.index("---", 1) + 1
                for number, line in enumerate(lines[1:start - 1], 2):
                    field, sep, value = line.partition(":")
                    if sep and field in scope.properties:
                        scalar = _scalar(value) if value.startswith((" ", "\t")) else None
                        self._add(Claim(key, {field: scalar}, _citation(name, number, line)))
            if not scope.wiki_link:
                continue
            for number, target in _links(lines, start):
                dest = Path(target).name
                if (len(paths.get(dest, [])) != 1 or (scope.markdown_type, dest) not in data.facts
                        or target not in (dest, paths[dest][0][:-3])):
                    self.blocked.add((scope.wiki_link, "out", stem))
                    continue
                if dest == stem:
                    continue
                token = canonical([scope.wiki_link, stem, dest]).encode()
                edge = scope.wiki_link, "wiki-" + sha256(token).hexdigest()
                self._add(Claim(edge, {}, _citation(name, number, lines[number - 1]), (stem, dest)))

    def leads(self, ident):
        """Literal mentions help a reader find prose. They never participate in a match."""
        if ident not in self._leads:
            pattern = re.compile(r"(?<!\w)" + re.escape(ident) + r"(?!\w)")
            result = []
            for name, lines in self.lines.items():
                for number, line in enumerate(lines, 1):
                    if pattern.search(line):
                        result.append(_citation(name, number, line).data())
                        if len(result) == 4:
                            break
                if len(result) == 4:
                    break
            self._leads[ident] = {"mentions": result[:3], "more": len(result) > 3}
        return self._leads[ident]
