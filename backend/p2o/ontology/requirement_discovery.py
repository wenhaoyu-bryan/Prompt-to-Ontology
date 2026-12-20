"""Find reviewable clauses locally. All assertions point to visible lines in one source."""

from collections import Counter
from dataclasses import dataclass
import re

from pydantic import Field, PositiveInt

from . import repair_log
from .model import Model, RecordId
from .repair_selection import digest
from .source_index import SourceIndex, Sources, _citation, visible_lines


class Extraction(Model):
    """An agent can identify implicit requirements by pointing to text, without supplying new facts."""

    source: RecordId
    rule: PositiveInt
    scope: PositiveInt | None = None
    exceptions: list[PositiveInt] = Field(default_factory=list, max_length=32)
    acceptance: list[PositiveInt] = Field(default_factory=list, max_length=32)


_LABELS = {
    "scope": r"适用(?:范围|对象)|对象|scope|applies to|applicable to|subject",
    "exception": r"例外(?:条件|情况)?|豁免|exceptions?|exemptions?",
    "acceptance": r"验收(?:题|标准|条件|用例)?|acceptance(?: criteria| tests?)?|test cases?",
    "rule": r"规则|业务需求|要求|需求|rules?|requirements?|policy",
}
_LABEL = re.compile("|".join(f"(?P<{k}>{v})" for k, v in _LABELS.items()), re.I)
_MODAL = re.compile(r"\b(?:must|shall|required to|may only|cannot|never|only if|is prohibited)\b|"
                    r"必须|不得|禁止|严禁|应当|须在|仅当|方可|只有.+才|若.+则|应(?=在|由|当|及时|按)|"
                    r"(?P<weak>\bshould\b|需要|(?<!必)需(?=在|由|按|提供|完成))", re.I)
_EXCEPT = re.compile(r"\b(?:unless|except(?: for)?|excluding)\b|除非|但(?:是)?(?:以下|若|当|已|不含)|"
                     r"除.{1,60}?外|例外[：:]|(?:^|(?<=[，。；,;]))[^，。；,;]{1,40}除外",
                     re.I)
_CONDITION = re.compile(r"^(?:if |when |若|如果|当|仅当|只有)(.+?)(?:[,，]|则|才|时)", re.I)
_TENTATIVE = re.compile(r"[?？]|待定|待确认|^草稿|建议|例如|示例|假设|可能需要|是否|考虑|"
                        r"^draft\b|\b(?:todo|tbd|example|proposed|maybe|consider|might|could|what if)\b", re.I)
_BULLET = re.compile(r"^(?:[-+*]|\d+[.)、])\s*")
_WIKI_LINK = re.compile(r"\[\[[^\[\]]+\]\]")


@dataclass(frozen=True)
class Line:
    number: int
    text: str
    role: str | None
    headings: tuple[int, ...]
    tentative: bool

    @property
    def section(self):
        return self.headings[-1] if self.headings else 0


def _classified(lines):
    start = 0
    if lines and lines[0].strip() == "---":
        start = next((i + 1 for i, s in enumerate(lines[1:], 1) if s.strip() in ("---", "...")), len(lines))
    headings = {}
    default_role, previous = None, 0
    for number, line in visible_lines(lines, start):
        if previous and previous + 1 != number:
            default_role = None
        # Never stitch a sentence across code. A reviewer sees the full, original line.
        if "\0" in line or len(line) > 2048 or "![" in line:
            default_role = None
            continue
        title = re.match(r"^ {0,3}(#{1,6})\s+(.+)", line)
        raw = title[2].strip() if title else line.strip()
        text = _BULLET.sub("", raw).replace("**", "").strip()
        if not text or text.startswith(("[ ]", "[x]", "<")) or not _WIKI_LINK.sub("", text).strip():
            default_role = None
            continue
        prefix, sep, rest = text.replace("：", ":", 1).partition(":")
        match = _LABEL.fullmatch(prefix.strip()) if title or sep else None
        role = match.lastgroup if match else None
        if title:
            depth = len(title[1])
            headings = {k: v for k, v in headings.items() if k < depth}
            default_role = role
            if not role:
                headings[depth] = number
                continue
        if role and (not sep or not rest.strip()):
            # A heading labels the next paragraph or contiguous list, never the rest of the file.
            default_role, previous = role, 0
            continue
        if role:
            text = rest.strip()
            default_role = None
        elif default_role:
            if not previous or _BULLET.match(raw):
                role = default_role
            if not _BULLET.match(raw):
                default_role = None
            previous = number
        if not match and _EXCEPT.match(text) and not _MODAL.search(text):
            role = "exception"
        tentative = bool((role != "acceptance" and _TENTATIVE.search(text)) or
                         any(_TENTATIVE.search(lines[i - 1].lstrip("# ")) for i in headings.values()))
        yield Line(number, text, role, tuple(headings.values()), tentative)


def _subject(text):
    """A literal subject hint only. Never assume a section title names a schema type."""
    condition = _CONDITION.search(text)
    body = text[condition.end():].strip() if condition else text
    match = _MODAL.search(_WIKI_LINK.sub(lambda link: " " * len(link[0]), body))
    if match:
        subject = body[:match.start()].strip(" ，,:：。")
        if subject and len(subject) <= 100 and not re.search(r"[,，。;；]|\b(if|when|it|you|we)\b", subject, re.I):
            return subject
    return None


def _questions(rule, exceptions, acceptance):
    zh = bool(re.search(r"[\u3400-\u9fff]", rule))
    prompts = [
        ("satisfied", f"满足「{rule}」且无例外时，应如何判定？" if zh else
         f"When the clause is satisfied and no exception applies, what is the outcome for “{rule}”?"),
        ("violated", f"不满足「{rule}」且无例外时，应如何判定？" if zh else
         f"When the clause is violated and no exception applies, what is the outcome for “{rule}”?"),
        ("missing_evidence", "缺少验证该规则的依据时，应如何判定？" if zh else
         "What should happen if the evidence needed to evaluate this clause is missing?"),
    ]
    if re.search(r"\d", rule):
        prompts.append(("boundary", "在原文数值边界、刚低于和刚高于边界时，结果分别是什么？" if zh else
                        "What should happen just below, exactly at and just above the stated boundary?"))
    for item in exceptions:
        prompts.append(("exception", f"「{item['text']}」成立时，原规则是否仍然适用？" if zh else
                        f"Does the clause still apply when “{item['text']}” holds?"))
    prompts.extend(("source_case", item["text"]) for item in acceptance)
    return [dict(scenario=kind, question=text, expected=None) for kind, text in prompts]


def _group(rows, rule):
    """Use an explicit scope in this section or above it. Attach notes to the closest preceding rule."""
    scope = None
    extras = {"exception": [], "acceptance": []}
    for row in rows:
        if row.number < rule.number and row.role == "scope" and not row.tentative and (
                not row.section or row.section in rule.headings):
            scope = row
        if row.number <= rule.number:
            continue
        if row.section != rule.section or row.role == "scope" or _signal(row):
            break
        if row.role in extras and not row.tentative:
            extras[row.role].append(row)
    return scope, extras


def _draft(name, lines, rows, rule, extraction=None):
    scope, extras = _group(rows, rule)
    context = _context(lines, rule, scope, extras)
    if extraction:
        by_number = {r.number: r for r in rows}
        numbers = [rule.number, *extraction.exceptions, *extraction.acceptance]
        if extraction.scope:
            numbers.append(extraction.scope)
        if len(numbers) != len(set(numbers)) or not set(numbers) <= by_number.keys():
            raise ValueError("Choose distinct visible content lines from the selected document")
        if any(by_number[n].tentative for n in [*extraction.exceptions, extraction.scope] if n):
            raise ValueError("Scope and exceptions require non-tentative sources")
        if extraction.scope:
            scope = by_number[extraction.scope]
        for role, numbers in (("exception", extraction.exceptions), ("acceptance", extraction.acceptance)):
            extras[role] = sorted(set(extras[role]) | {by_number[n] for n in numbers}, key=lambda r: r.number)

    def cite(number, text):
        return dict(text=text, citation=_citation(name, number, lines[number - 1]).data())

    exceptions = [cite(r.number, r.text) for r in extras["exception"]]
    if match := _EXCEPT.search(rule.text):
        clause = rule.text[match.start():]
        if not match.start():
            clause = re.split("[,，]", clause, maxsplit=1)[0]
        exceptions.insert(0, cite(rule.number, clause))
    acceptance = [cite(r.number, r.text) for r in extras["acceptance"]]
    subject = _subject(rule.text)
    applicable = cite(scope.number, scope.text) if scope else cite(rule.number, subject) if subject else None
    condition = _CONDITION.search(rule.text)
    signal = "agent_selected" if extraction else _signal(rule)
    focus = "check_clause" if applicable else "clarify_scope"
    result = dict(
        rule=cite(rule.number, rule.text), applies_to=applicable,
        signal=signal, review_focus="verify_intent" if signal == "weak_language" else focus,
        scope_basis="explicit" if scope else "subject_hint" if subject else "unresolved",
        section=cite(rule.section, lines[rule.section - 1].strip()) if rule.section else None,
        context_id=context,
        condition=cite(rule.number, condition[0].strip()) if condition else None,
        exceptions=exceptions, exception_status="cited" if exceptions else "not_stated",
        acceptance=acceptance, questions=_questions(rule.text, exceptions, acceptance),
    )
    return dict(result, candidate_id=digest(result))


def _context(lines, rule, scope, extras):
    return digest([[lines[n - 1] for n in rule.headings], rule.tentative, rule.role,
                   scope.text if scope else None, *[(r.role, r.text) for group in extras.values() for r in group]])


def context_id(lines, number):
    """Re-evaluate surrounding scope and exceptions even when the cited rule line stayed identical."""
    rows = list(_classified(lines))
    rule = next((r for r in rows if r.number == number), None)
    if not rule:
        return None
    return _context(lines, rule, *_group(rows, rule))


def _signal(row):
    if row.role:
        return "labeled_rule" if row.role == "rule" else None
    # A link title may itself contain an obligation. Only consider surrounding prose.
    result = None
    for match in _MODAL.finditer(_WIKI_LINK.sub(" ", row.text)):
        if not match.lastgroup:
            return "obligation"
        result = "weak_language"
    return result


def scan(index, hint, counts):
    """Keep the same source order and candidate identities for paging and cross-file triage."""
    if hint and hint.source not in index.lines:
        raise ValueError("Choose a visible .md or .txt source under --source-root")
    for name in [hint.source] if hint else index.lines:
        lines = index.lines[name]
        rows = list(_classified(lines))
        for row in rows:
            if hint:
                if row.number != hint.rule:
                    continue
            elif not _signal(row):
                continue
            if row.tentative:
                counts["uncertain"] += 1
                continue
            yield name, lines, rows, row


def discover(db, conn, root, *, extraction=None, limit=50, offset=0, index=None):
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or offset < 0:
        raise ValueError("Expected a discovery page of 1–1000 candidates and a nonnegative offset")
    view = db._current(conn, None)
    index = index or SourceIndex(view, root, Sources())
    hint = Extraction.model_validate(extraction) if extraction is not None else None
    counts = Counter()
    candidates = []
    total = 0
    for total, source in enumerate(scan(index, hint, counts), 1):
        if total <= offset or total > offset + limit:
            continue
        candidate = _draft(*source, hint)
        candidates.append(candidate)
        counts[candidate["review_focus"]] += 1
    if hint and not total:
        raise ValueError("Choose a visible, non-tentative rule line from this document")
    result = dict(schema_version="p2o.discovery.v1", workspace=db.ws.name, base_revision=view.ref.id,
                  position=repair_log.position(db.ws, conn),
                  total=total, offset=offset, limit=limit, next_offset=offset + limit if total > offset + limit else None,
                  base_snapshot_id=view.ref.snapshot_id, sources_sha256=index.digest, documents=len(index.lines),
                  extraction=hint.data() if hint else None, candidates=candidates, counts=dict(counts),
                  dry_run=True, semantics_checked=False, state="needs_review" if total else "no_candidates")
    return dict(result, discovery_id=digest(result))
