"""Lossless wiki front matter, visible Markdown spans and page validation."""
import datetime
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass

from .i18n import t

FOLDERS = {
    "de": dict(project="Projekte", knowledge="Wissen", concept="Konzepte", idea="Ideen"),
    "en": dict(project="Projects", knowledge="Knowledge", concept="Concepts", idea="Ideas"),
}
TYPES = tuple(FOLDERS["en"])
STATUSES = ("draft", "active", "parked", "done", "superseded", "archived")
FIELDS = {"type", "summary", "status", "updated", "created", "aliases", "superseded_by"}
MAX_NOTE_BYTES = 2 * 1024 * 1024
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PLACEHOLDER = re.compile(
    r"\b(?:todo|tbd|fixme|lorem\s+ipsum|placeholder\s+text|(?:insert|add)\s+placeholder|platzhaltertext|"
    r"platzhalter\s+(?:einfügen|ersetzen|ergänzen)|(?:nur|ist)\s+ein\s+platzhalter|"
    r"hier\s+(?:noch\s+)?(?:ergänzen|einfügen)|"
    r"insert\s+(?:text|summary)\s+here|fill\s+in\s+later)\b", re.I)


def summary_sentences(text):
    """Split at most twice. Mask ordinals and abbreviations without changing offsets."""
    masked = re.sub(r"(?<![\w.])\d{1,3}\.(?=\s)|\b(?:z\.\s*b|d\.\s*h|u\.\s*a|bzw|ca|nr|usw|e\.g|i\.e)\.",
                    lambda m: m[0].replace(".", " "), text, flags=re.I)
    parts = []
    start = 0
    for gap in re.finditer(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])", masked):
        parts.append(text[start:gap.start()])
        start = gap.end()
        if len(parts) == 2:
            break
    return parts + [text[start:]]


class VaultError(Exception):
    code = "invalid"
    exit_code = 1


class Conflict(VaultError):
    code = "conflict"
    exit_code = 3


class SecretError(VaultError):
    """Never expose the rejected input, even for an explicit raw read."""


def key(text):
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def valid_date(value):
    if DATE.fullmatch(value):
        try:
            datetime.date.fromisoformat(value)
            return True
        except ValueError:
            pass
    return False


# Obvious secrets. A hit refuses the page without echoing any content.
SECRETS = (
    ("private key", re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}")),
    ("GitHub token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}")),
    ("API key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{16,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}")),
    ("bearer token", re.compile(r"\b[Bb]earer [A-Za-z0-9._~+/-]{20,}")),
)
# `name = value` with a secret-like name. Whether the value is a secret is decided in _plain_secret: a
# quoted literal or a bare value is, code (a call, an attribute, None) and placeholders are not.
ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|passwort|pwd|api[_-]?key|apikey|secret|token|access[_-]?key|client[_-]?secret)"
    r"""["']?[ \t]*[=:][ \t]*("[^"\n]*"|'[^'\n]*'|[^\s,;)\]}]+)""")
_CODE_WORDS = {"none", "null", "nil", "true", "false", "undefined", "self", "this"}


def _plain_secret(name, value):
    """True if `value`, assigned to a secret-like `name`, looks like the secret itself."""
    if value[:1] in "\"'":
        inner = value[1:-1].strip()
        return len(inner) >= 3 and inner[:1] not in "<${*" and not inner.startswith("%(")
    if value[:1] in "<${*%" or value.casefold() in _CODE_WORDS:
        return False
    if re.match(r"^[A-Za-z_][\w.]*\(", value):
        return False  # a call: token = next(iterator), secret = load_key()
    if re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+", value):
        return False  # an attribute: token = self.token, key = os.environ
    if len(value) < 3:
        return False
    folded = name.casefold()
    if folded.startswith(("pass", "pwd")) or re.search(r"key|client", folded) or name.isupper():
        return True  # passwords, API and access keys, and SETTINGS=style names: any plain value
    # token, secret: a value with a digit or a long one; a plain word (token = iterator) is code.
    return bool(re.search(r"\d", value)) or len(value) >= 16


def find_secret(*texts):
    """The kind of the first obvious secret in the texts, or None. The secret itself is never returned."""
    for text in texts:
        if not text:
            continue
        for kind, pattern in SECRETS:
            if pattern.search(text):
                return kind
        for match in ASSIGNMENT.finditer(text):
            if _plain_secret(match.group(1), match.group(2)):
                return "password or key in plain text"
    return None


def check_secret(*texts):
    if find_secret(*texts):
        raise SecretError(t("Possible secret detected. Remove it before using the wiki."))


def check_name(name, kind):
    check_secret(name)
    if (not name or name != name.strip() or name.startswith(".") or name.endswith(".")
            or key(name).endswith(".md") or key(name) in ("_index", "_schema")
            or len(name.encode()) > 240 or re.search(r'[\\/:*?"<>|#^\[\]`\x00-\x1f\x7f]', name)
            or DATE.fullmatch(name)
            or (kind != "project" and len(name) <= 3 and name.isalnum() and name.islower())):
        raise VaultError(t("Choose a descriptive file name without dates, paths or short tags."))


def _scalar(value):
    """Single-line YAML strings only. JSON escapes for double quotes."""
    try:
        if value.startswith('"'):
            result = json.loads(value)
        elif re.fullmatch(r"'(?:[^']|'')*'", value):
            result = value[1:-1].replace("''", "'")
        elif value and value[0] not in "'|>!&*[{%@" and ": " not in value:
            result = value
        else:
            raise ValueError
        if not result.strip() or re.search(r"[\x00-\x1f\x7f]", result):
            raise ValueError
        result.encode()
    except (ValueError, RecursionError):
        raise VaultError(t("Invalid YAML string. Quote special characters.")) from None
    check_secret(result)
    return result


def _comment_at(text):
    quote = ""
    for i, char in enumerate(text):
        if quote:
            if char == quote and (quote == "'" or not _escaped(text, i)):
                quote = ""
        elif char in "\"'" and (not i or text[i-1] in "[, "):
            quote = char
        elif char == "#" and (not i or text[i-1].isspace()):
            return i
    return len(text)


def _alias(raw):
    if re.fullmatch(r"(?i:true|false|null|~|[-+]?\d+(?:\.\d+)?)", raw):
        raise VaultError(t("Use a list of strings for aliases."))
    return _scalar(raw)


def _aliases(value):
    if not (value.startswith("[") and value.endswith("]")):
        raise VaultError(t("Use a list of strings for aliases."))
    rest = value[1:-1].strip()
    result = []
    while rest:
        item = re.match(r'''(?:"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^,'"\[\]]+)\s*(?:,|$)''', rest)
        if not item:
            raise VaultError(t("Use a list of strings for aliases."))
        raw = item[0].removesuffix(",").strip()
        result.append(_alias(raw))
        rest = rest[item.end():].lstrip()
    return result


@dataclass
class Header:
    values: dict
    spans: dict
    extra: dict
    comments: list
    end: int
    newline: str

    def add_alias(self, text, name):
        if key(name) in map(key, self.values.get("aliases", [])):
            return text
        quoted = json.dumps(name, ensure_ascii=False)
        if "aliases" not in self.spans:
            at = self.end
            value = "aliases: [" + quoted + "]" + self.newline
        else:
            start, end = self.spans["aliases"]
            if start != end:
                at = end - 1
                separator = "" if text[start:at].rstrip().endswith(("[", ",")) else ", "
                value = separator + quoted
            else:
                at = text.index("\n", start) + 1
                match = re.search(r"^([ ]*)- +", text[at:self.end], re.M)
                value = (match[1] if match else "  ") + "- " + quoted + self.newline
        return text[:at] + value + text[at:]


def header(text):
    """Keep offsets into the original text. Unknown fields are opaque blocks."""
    match = re.match(r"---[ \t]*(\r?\n)(.*?)^---[ \t]*\r?\n", text, re.S | re.M)
    if not match:
        raise VaultError(t("Expected YAML front matter between two --- lines."))
    result = Header({}, {}, {}, [], match.start(2), match[1])
    current = None
    for number, line in enumerate(match[2].splitlines(keepends=True), 2):
        start = result.end
        result.end += len(line)
        if not line.strip() or line.lstrip().startswith("#"):
            if current in result.extra:
                result.extra[current] += line
                continue
            if line.strip():
                result.comments.append(line)
            continue
        field = re.match(r"([^ \t:#][^:\r\n]*?):(?=[ \t\r\n])[ \t]*", line)
        if field:
            current = field[1].strip()
            if current in result.spans or (current.strip("'\"") in FIELDS and current not in FIELDS):
                raise VaultError(t("Duplicate or ambiguous YAML field on line {n}.", n=number))
            raw = line[field.end():]
            stop = _comment_at(raw)
            value = raw[:stop].rstrip()
            offset = start + field.end()
            result.spans[current] = (offset, offset + len(value))
            if current not in FIELDS:
                result.extra[current] = line
                if value.startswith('"') and value != '""':
                    _scalar(value)
                continue
            if stop < len(raw):
                result.comments.append(raw[stop:])
            if current == "aliases":
                result.values[current] = _aliases(value) if value else []
            elif current == "superseded_by" and value.startswith("[[") and value.endswith("]]"):
                result.values[current] = value
            else:
                result.values[current] = _scalar(value)
        elif current in result.extra and line.startswith((" ", "\t", "- ")):
            result.extra[current] += line
        elif current == "aliases" and result.spans[current][0] == result.spans[current][1] and re.match(r"^ *- +", line):
            at = _comment_at(line)
            if at < len(line):
                result.comments.append(line[at:])
            item = line[:at].strip()[1:].strip()
            result.values[current].append(_alias(item))
        else:
            raise VaultError(t("Unsupported YAML on line {n}.", n=number))
    if not {"type", "summary", "status", "updated"} <= result.values.keys():
        raise VaultError(t("Required fields are type, summary, status and updated."))
    if (result.values["status"] not in STATUSES
            or any(not valid_date(result.values[k]) for k in ("updated", "created") if k in result.values)):
        raise VaultError(t("Invalid status or date. Use YYYY-MM-DD."))
    if "aliases" in result.values and not result.values["aliases"]:
        start, end = result.spans["aliases"]
        if start == end:
            raise VaultError(t("Use a list of strings for aliases."))
    return result


def edit(text, replacements):
    """Apply non-overlapping edits to original offsets, including CRLF."""
    chunks = []
    pos = 0
    for start, end, value in sorted(replacements):
        chunks.extend((text[pos:start], value))
        pos = end
    return "".join(chunks) + text[pos:]


def preserve(old, text):
    """Carry omitted user metadata forward even for a newly composed replacement."""
    if old.text == text:
        return text
    text = text.replace("\r\n", "\n").replace("\n", old.header.newline)
    new = header(text)
    missing = [block for field, block in old.header.extra.items() if field not in new.extra]
    for field, block in old.header.extra.items():
        if field in new.extra and block.rstrip() != new.extra[field].rstrip():
            raise Conflict(t("Preserve existing custom YAML fields and comments when saving."))
    for line in old.header.comments:
        if line.strip() not in text[:new.end]:
            missing.append(line)
    return text[:new.end] + "".join(missing) + text[new.end:]


@dataclass(frozen=True)
class Link:
    target: str
    anchor: str
    relation: str
    context: str
    start: int
    end: int


@dataclass(frozen=True)
class Heading:
    level: int
    title: str
    start: int


@dataclass
class Page:
    path: str
    text: str
    header: Header
    headings: list
    links: list
    prose: str
    revision: str

    @property
    def name(self):
        return self.path.split("/")[-1][:-3]

    @property
    def title(self):
        return self.headings[0].title

    @property
    def meta(self):
        return self.header.values

    @property
    def names(self):
        return [self.name, self.title, *self.meta.get("aliases", [])]

    def section(self, name):
        matches = [h for h in self.headings if key(h.title) == key(name)]
        if len(matches) != 1:
            raise VaultError(t("Section missing or ambiguous."))
        h = matches[0]
        end = next((x.start for x in self.headings if x.start > h.start and x.level <= h.level), None)
        return self.text[h.start:end]


RELATIONS = {"löst problem", "solves", "baut auf", "builds on", "entstanden aus", "originated in",
             "genutzt in", "used in", "nutzt", "uses", "grenzt ab gegen", "contrasts with", "ersetzt", "supersedes"}
WIKI = re.compile(r"\[\[([^\[\]#|]*)(?:#([^\[\]#|]+))?(?:\|([^\[\]|]+))?\]\]")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
MARK = re.compile(r"<!--|`+|\\\[\[[^\[\]]*\]\]|\\[\[\]`\\]")


def _escaped(text, pos):
    start = pos
    while start and text[start - 1] == "\\":
        start -= 1
    return (pos - start) % 2


def visible_lines(body):
    """Mask examples without changing offsets used for safe link rewrites."""
    fence = None
    comment = False
    for raw in body.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                fence = None
            yield "", raw
            continue
        opening = FENCE.match(line)
        if not comment and line.startswith(("    ", "\t")):
            yield "", raw
            continue
        if opening and not comment:
            fence = opening[1]
            yield "", raw
            continue
        parts = []
        pos = 0
        while pos < len(line):
            if comment:
                end = line.find("-->", pos)
                comment = end < 0
                end = len(line) if comment else end + 3
                parts.append(" " * (end - pos))
                pos = end
                continue
            token = MARK.search(line, pos)
            if not token:
                parts.append(line[pos:])
                break
            parts.append(line[pos:token.start()])
            pos = token.end()
            if token[0] == "<!--":
                comment = True
            elif token[0].startswith("`"):
                close = re.search(r"(?<!`)" + token[0] + "(?!`)", line[pos:])
                if close:
                    pos += close.end()
            parts.append(" " * (pos - token.start()))
        yield "".join(parts), raw


def _context(line, match):
    left = re.split(r"(?<=[.!?])\s+", line[:match.start()])[-1]
    right = re.split(r"(?<=[.!?])\s+", line[match.end():])[0]
    return (left[-160:] + match[0] + right[:160]).strip()


def scan(text, offset):
    headings, links, prose = [], [], []
    structured = False
    for line, raw in visible_lines(text[offset:]):
        start = offset
        offset += len(raw)
        if not line.strip():
            continue
        heading = re.match(r"^ {0,3}(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            level = len(heading[1])
            title = re.sub(r"\s+#+$", "", heading[2]).strip()
            headings.append(Heading(level, title, start))
            if level <= 2:
                structured = level == 2 and key(title) in ("verknüpfungen", "connections")
        elif not headings:
            raise VaultError(t("Start the page with one H1 title."))
        matches = list(WIKI.finditer(line))
        plain = WIKI.sub(" ", line)
        if "[[" in plain or "]]" in plain:
            raise VaultError(t("Malformed wikilink."))
        relation = reason = ""
        if structured and not heading:
            if len(matches) == 1:
                link = matches[0]
                relation = re.sub(r"^[-*+]\s+", "", line[:link.start()].strip()).rstrip(": ").strip()
                tail = re.fullmatch(r"(?:\s+[-–—]\s+|\s*:\s+)(.+)", line[link.end():])
                reason = tail[1].strip() if tail else ""
            if key(relation) not in RELATIONS or len(reason) < 15:
                raise VaultError(t("Use a known relation, one wikilink and a reason of at least 15 characters."))
        elif not heading:
            clean = re.sub(r"!?\[[^\]]*\]\([^)]*\)|https?://\S+", " ", plain)
            if re.search(r"\w", clean) and not (matches and re.match(r"^\s*[-+*]\s", line)):
                prose.append(clean.strip())
        for match in matches:
            target = match[1].strip()
            anchor = (match[2] or "").strip()
            if (not target and not anchor) or (match[2] and not anchor) or (match[3] and not match[3].strip()):
                raise VaultError(t("Malformed wikilink."))
            links.append(Link(target, anchor, relation, reason or _context(line, match),
                              start + match.start(1), start + match.end(1)))
    if not headings or headings[0].level != 1 or not headings[0].title or any(h.level == 1 for h in headings[1:]):
        raise VaultError(t("Start the page with one H1 title."))
    return headings, links, " ".join(" ".join(prose).split())


def parse_page(path, text, lang):
    data = text.encode()
    if len(data) > MAX_NOTE_BYTES or "\x00" in text:
        raise VaultError(t("Expected a regular UTF-8 file of at most 2 MiB."))
    check_secret(path, text)
    front = header(text)
    meta = front.values
    kind = meta["type"]
    if kind not in TYPES or path.split("/")[0] != FOLDERS[lang][kind]:
        raise VaultError(t("Invalid type or folder. Use move --type to change the type."))
    check_name(path.split("/")[-1][:-3], kind)
    headings, links, prose = scan(text, text.index("\n", front.end) + 1)
    page = Page(path, text, front, headings, links, prose, digest(data))
    summary = meta["summary"].strip()
    words = key(summary).strip(".!? ")
    if marker := PLACEHOLDER.search(summary):
        raise VaultError(t("Remove the placeholder expression “{marker}” from the summary.",
                           marker=" ".join(marker[0].split())))
    if not 40 <= len(summary) <= 240:
        raise VaultError(t("The summary has {n} characters. Use 40 to 240.", n=len(summary)))
    if len(summary_sentences(summary)) > 2:
        raise VaultError(t("The summary has more than two sentences. Use one or two."))
    if (not re.search(r"[^\W\d_]", summary)
            or len(set(words)) < 4
            or re.search(r"\[\[|\]\]|`|^#|\*\*", summary)
            or any(words == key(name).strip(".!? ") for name in (page.title, page.name))):
        raise VaultError(t("Write a distinct plain summary that differs from the title."))
    minimum = 100 if kind == "idea" else 200
    if len(prose) < minimum or re.search(r"(?m)^(?:## \d\d:\d\d · |<!-- ah01:sync |[-*] \[\d{4}-\d\d-\d\d \d\d:\d\d\])", text):
        raise VaultError(t("Write at least {n} characters of independent prose without run logs.", n=minimum))
    if "superseded_by" in meta:
        value = meta["superseded_by"]
        match = WIKI.fullmatch(value)
        target = match[1].strip() if match else value
        if meta["status"] != "superseded" or not target or not match and re.search(r"[\[\]#|]", value):
            raise VaultError(t("Check superseded_by and the superseded status."))
        start, end = front.spans["superseded_by"]
        links.append(Link(target, (match[2] or "") if match else "", "superseded_by", "", start, end))
    return page
