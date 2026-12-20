"""Conservative, explainable review signals. These comparisons never evaluate a live decision."""

from dataclasses import dataclass
from decimal import Decimal
import re
from unicodedata import normalize

from .source_index import _citation


_HISTORY = re.compile(
    r"已废(?:止|弃)|已失效|已取消|历史(?:要求|版本|规则|记录|回顾)|原规定|旧(?:版|要求|规则|政策)|曾经|以前要求|"
    r"(?:当时|原来|此前|以前)[^，。；\n]{0,16}(?:要求|必须|需要)|不再(?:要求|适用|执行)|"
    r"\b(?:deprecated|retired|obsolete|superseded|archived?|former(?:ly)?|previously|historical|used to|no longer)\b",
    re.I)
_OPINION = re.compile(
    r"我(?:个人)?(?:觉得|认为|希望|倾向|打算|更喜欢|想要|想让|看来)|在我看来|个人(?:观点|看法|偏好|想法|计划)|"
    r"我的(?:看法|观点|偏好|想法|计划)|观点分享|"
    r"\b(?:i (?:think|believe|feel|prefer|want|would|wish|hope)|in my view|my (?:opinion|preference|plan)|"
    r"personal (?:preference|view)|opinions?)\b", re.I)
_POLICY = re.compile(r"业务(?:规则|需求)|操作规程|制度|政策|强制要求|验收标准|规范|"
                     r"\b(?:sop|policy|policies|requirements|procedure|mandatory)\b", re.I)
_STATUS = re.compile(r"^(?:适用状态|状态|效力|status|validity)\s*[:：]", re.I)
_HEADER = re.compile(r"""^(status|状态|type|类型):[ \t]*['"]?([\w-]+)['"]?\s*(?:#.*)?$""", re.I)
_ARCHIVED = {"archive", "archived", "historical", "legacy", "retired", "superseded", "deprecated", "expired",
             "obsolete", "已归档", "过期", "已废止", "历史"}
_DRAFT = {"draft", "proposal", "proposed", "tentative", "草案", "待确认", "草稿", "拟定"}


def metadata(name, lines):
    """Read only explicit scalar lifecycle markers. Never load arbitrary YAML or infer dates."""
    result = {}
    if lines[0].strip() == "---":
        for n, line in enumerate(lines[1:], 2):
            if line.strip() in ("---", "..."):
                break
            if marker := _HEADER.fullmatch(line):
                key = "status" if marker[1].casefold() in {"status", "状态"} else "type"
                if key in result:
                    result[key]["value"] = "ambiguous"
                else:
                    result[key] = dict(value=marker[2].casefold(), citation=_citation(name, n, line).data())
    return result


def classify(item, source, header):
    name, lines, rows, row = source
    contexts = [dict(text=lines[n - 1], citation=_citation(name, n, lines[n - 1]).data()) for n in row.headings]
    marker = False
    for prior in reversed(rows):
        if prior.number >= row.number:
            continue
        if prior.section == row.section and not marker and _STATUS.match(prior.text):
            contexts.append(dict(text=prior.text, citation=_citation(name, prior.number, lines[prior.number - 1]).data()))
            marker = True
        if prior.role == "scope" and (not prior.section or prior.section in row.headings):
            if prior.tentative:
                # An omitted, qualified scope (e.g. "Draft orders") must not fall back to a broader subject hint.
                return "uncertain", "scope_to_verify", dict(
                    text=prior.text, citation=_citation(name, prior.number, lines[prior.number - 1]).data())
            break
    # A date, filename or repetition count alone cannot establish authority or expiry.
    evidence = [item["rule"], *reversed(contexts)]
    status = header.get("status", {}).get("value")
    if header.get("type", {}).get("value") in {"opinion", "preference", "个人观点", "个人偏好"}:
        return "opinion", "document_type", header["type"]
    if _OPINION.search(item["rule"]["text"]):
        return "opinion", "opinion_language", item["rule"]
    if status in _ARCHIVED:
        return "historical", "archived_document", header["status"]
    if status in _DRAFT or status == "ambiguous":
        return "uncertain", "unconfirmed_document", header["status"]
    for pattern, kind in ((_HISTORY, "historical"), (_OPINION, "opinion")):
        for part in evidence:
            if pattern.search(part["text"]):
                return kind, kind + "_language", part
    if any(re.match(r"^(?:状态|status)\s*[:：]\s*(?:草案|草稿|draft|proposed)", c["text"], re.I) for c in contexts):
        return "uncertain", "unconfirmed_section", contexts[-1]
    if item["signal"] == "labeled_rule":
        return "business", "explicit_clause", item["rule"]
    if item["signal"] == "weak_language":
        return "uncertain", "weak_obligation", item["rule"]
    for part in reversed(contexts):
        if _POLICY.search(part["text"]):
            return "business", "policy_context", part
    if item["applies_to"] and not re.search(r"(?:我|本人)|\b(?:we|i|you)\b", item["applies_to"]["text"], re.I):
        return "business", "subject_and_obligation", item["rule"]
    return "uncertain", "authority_or_subject_unclear", item["rule"]


def norm(text):
    """Change typography only. Preserve comparisons, signs, numbers and logical operators."""
    return re.sub(r"\s+", " ", normalize("NFKC", text).casefold()).strip().rstrip("。.")


_MODAL = re.compile(
    r"(?P<optional>\b(?:need not|do(?:es)? not have to|(?:is |are )?not required to)\b|无需|不必|不需要)|"
    r"(?P<forbid>\b(?:(?:must|shall|may|should) (?:not|never)|cannot|never|(?:is |are )?prohibited from)\b|"
    r"(?:不得|禁止|严禁|不能|不允许|不可|不应|不准)(?!超过|少于|低于|高于))|"
    r"(?P<require>\b(?:must|shall|(?:is |are )?required to)\b|必须|应当|须(?=在|由|于|按)|需(?=在|由|按|提供|完成)|需要)|"
    r"(?P<permit>\b(?:may|(?:is |are )?allowed to)\b|允许|可以)", re.I)
_QUANTITY = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(hours?|hrs?|days?|minutes?|mins?|weeks?|%)(?![a-z])|"
                       r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*(小时|天|分钟|周|%)")
_UNITS = {"hour": 60, "hr": 60, "小时": 60, "day": 1440, "天": 1440, "week": 10080, "周": 10080,
          "minute": 1, "min": 1, "分钟": 1}
_BOUND = re.compile(r"(?P<max>at most|no more than|within|不超过|不得超过|至多|最多|<=|≤)|"
                    r"(?P<min>at least|no less than|不少于|不得少于|不得低于|至少|>=|≥)|"
                    r"(?P<under>less than|少于|低于|<)|(?P<over>more than|大于|高于|>)")
_QUALIFIER = re.compile(r"\b(?:unless|except|if|when|before|after|without|only|and|or|not)\b|"
                        r"如果|仅当|除非|(?:之|以)[前后]|不含|同时|或者|仅限|若|但|且|或|非|未")
_SPACE = re.compile(r"\s+")
_DIGIT = re.compile(r"\d+(?:\.\d+)?")
_TOKEN = re.compile(r"[a-z]+|\d+(?:\.\d+)?|[\u3400-\u9fff]")


def _words(text):
    words = _TOKEN.findall(text)
    return frozenset(zip(words, words[1:]))


def compatible(a, b):
    """A proposed synonym cannot erase a boundary, embedded qualifier or differing units."""
    if (not a.scope or a.guard != b.guard or a.values != b.values or a.polarity != b.polarity
            or a.polarity == "unknown" or not a.action or not b.action):
        return False
    if a.action != b.action and (_QUALIFIER.search(a.action) or _QUALIFIER.search(b.action)):
        return False

    def limits(action):
        return re.findall(r"\b(?:min|max|under|over)\b|#\s*(?:[a-z%]+|[\u3400-\u9fff]{1,2})?", action)

    return limits(a.action) == limits(b.action)


@dataclass(frozen=True)
class Meaning:
    scope: str
    condition: str
    exceptions: tuple
    polarity: str
    action: str
    values: tuple
    tokens: frozenset

    @property
    def guard(self):
        return self.scope, self.condition, self.exceptions

    @property
    def key(self):
        return self.guard, self.polarity, self.action, self.values


def meaning(item, *, unresolved=False):
    def phrase(key):
        return norm(item[key]["text"]) if item[key] else ""

    text = phrase("rule")
    condition = phrase("condition")
    if condition:
        text = text.removeprefix(condition).strip()
    scope = phrase("applies_to")
    exceptions = tuple(sorted(norm(e["text"]) for e in item["exceptions"]))
    # Only a simple, single obligation is eligible for an automatic paraphrase.
    modes = list(_MODAL.finditer(text))
    polarity = modes[0].lastgroup if len(modes) == 1 else "unknown"
    if polarity != "unknown":
        verb = modes[0]
        subject = text[:verb.start()].strip(" :,")
        if subject == scope:
            subject = ""
        text = (subject + " " + text[verb.end():]).strip()
    text = re.sub(r"\b(?:be )?dispatched\b|\bdispatch\b|\bbe shipped\b", "ship", text)
    text = re.sub(r"\b(?:be approved|obtain approval)\b", "receive approval", text)
    text = text.replace("完成发货", "发货").replace("之内", "内")
    text = re.sub(r"\s*([<>≤≥]=?)\s*", r" \1 ", text)

    def quantity(match):
        amount, unit = (match[1], match[2]) if match[1] else (match[3], match[4])
        unit = unit.rstrip("s")
        if unit not in _UNITS or len(amount) > 20:
            return amount + unit
        return format(Decimal(amount) * _UNITS[unit], "f") + "min"

    text = _QUANTITY.sub(quantity, text)
    text = _BOUND.sub(lambda m: f" {m.lastgroup} ", text)
    text = _SPACE.sub(" ", text).strip()
    values = tuple(_DIGIT.findall(text))
    return Meaning("" if unresolved else scope, condition, exceptions, polarity,
                   _DIGIT.sub("#", text), values, _words(text))


def comparison(a, b):
    """Return evidence for a pair. A changed bound is a review question, not a proof of inconsistency."""
    if a.guard != b.guard:
        if a.action and a.action == b.action:
            return "context_difference"
        return None
    same = bool(a.action and a.action == b.action)
    if same and a.polarity != "unknown" and b.polarity != "unknown":
        pair = {a.polarity, b.polarity}
        if pair in ({"require", "forbid"}, {"permit", "forbid"}, {"require", "optional"}):
            return "opposite_obligations"
        if a.polarity == b.polarity and a.values != b.values:
            return "different_values"
    if a.values and b.values and a.polarity == b.polarity != "unknown":
        def bare(text):
            return re.sub(r"\b(?:min|max|over|under) (?=#)", "", text)
        if not same and bare(a.action) == bare(b.action):
            return "different_bounds"
    # Lexical overlap can suggest a pair for a reader. It cannot establish equivalence.
    if min(len(a.tokens), len(b.tokens)) >= 4:
        if 2 * len(a.tokens & b.tokens) >= 0.8 * (len(a.tokens) + len(b.tokens)):
            return "similar_wording"
    return None
