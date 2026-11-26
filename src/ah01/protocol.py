"""The bus protocol: file names, status markers and start prompts.

English is the primary form. The German forms are accepted everywhere a marker or a file is read, so
existing German-language runs keep working.
"""
import os
import re

# Files in the bus directory of a run. The first name is the one ah01 creates, the aliases are read
# when they already exist.
BRIEF_FILE = "brief.md"
BRIEF_ALIASES = ("steckbrief.md",)
GALLERY_FILE = "gallery.json"
BOARD_FILE = "board.md"
BOARD_ALIASES = ("offen.md",)
DECISIONS_FILE = "decisions.md"
HANDOVER_FILE = "handover.md"

# First line of result-<name>.md. Key -> (English, German).
STATUS_MARKERS = {
    "done": ("STATUS: DONE", "STATUS: FERTIG"),
    "approved": ("STATUS: APPROVED", "STATUS: ABGENOMMEN"),
    "revision": ("STATUS: REVISION NEEDED", "STATUS: NACHBESSERUNG NÖTIG"),
    "split": ("STATUS: SPLIT RECOMMENDED", "STATUS: AUFTEILUNG EMPFOHLEN"),
    "question": ("QUESTION", "RÜCKFRAGE"),
}
QUESTION_WORDS = STATUS_MARKERS["question"]

_QUESTION = "(?:" + "|".join(QUESTION_WORDS) + ")"
# A question in the visible terminal text: "QUESTION: ..." or a line that consists of the word alone.
PANE_QUESTION = re.compile(rf"(?<![A-Za-zÄÖÜäöü]){_QUESTION}:|^[\s#*>]*{_QUESTION}[\s*]*$")
# A question as the first line of a result file.
RESULT_QUESTION = re.compile(rf"^[\s#>*_]*{_QUESTION}\b", re.IGNORECASE)
_STATUS_LINE = re.compile(r"^[\s#>*_`]*(STATUS\s*:\s*[^*_`]+?)[\s*_`.]*$", re.IGNORECASE)

# Header line of a task file: ROLE (German: ROLLE).
ROLE_LINE = re.compile(r"^[\s>*_-]*(?:ROLE|ROLLE)\s*:[\s*_]*(builder|reviewer|scout)\b", re.IGNORECASE)

# The prompt the launcher sends to a fresh conductor and to a successor. The hook recognises both
# languages, whatever language is configured when the session started.
START_PROMPTS = {"en": "▶ Conductor: get ready", "de": "▶ Dirigent bereitmachen"}
HANDOVER_PROMPTS = {"en": "▶ Take over the handover", "de": "▶ Handover übernehmen"}


def marker(key, lang="en"):
    """The status marker for `key` in the given language."""
    english, german = STATUS_MARKERS[key]
    return german if lang == "de" else english


def parse_status(first_line):
    """Key of the status marker in the first line of a result file ('done', 'approved', 'revision',
    'split', 'question'), or None. Markdown decoration around the marker is ignored."""
    text = (first_line or "").strip()
    if RESULT_QUESTION.match(text):
        return "question"
    match = _STATUS_LINE.match(text)
    if not match:
        return None
    found = " ".join(match.group(1).upper().split()).replace("STATUS :", "STATUS:")
    for key, forms in STATUS_MARKERS.items():
        if any(found == form.upper() for form in forms):
            return key
    return None


def is_start_prompt(text):
    return any(prompt.lstrip("▶ ") in (text or "") for prompt in START_PROMPTS.values())


def is_handover_prompt(text):
    return any(prompt.lstrip("▶ ") in (text or "") for prompt in HANDOVER_PROMPTS.values())


def bus_file(bus_dir, name):
    """Path of brief.md or board.md in a bus directory. If only the German-named file exists
    (steckbrief.md, offen.md), that one is returned, so an existing run keeps its files."""
    aliases = {BRIEF_FILE: BRIEF_ALIASES, BOARD_FILE: BOARD_ALIASES}.get(name, ())
    primary = os.path.join(bus_dir, name)
    if not os.path.lexists(primary):
        for alias in aliases:
            candidate = os.path.join(bus_dir, alias)
            if os.path.lexists(candidate):
                return candidate
    return primary


COMMENT = re.compile(r"<!--.*?-->", re.S)
LINE_BREAKS = "\n\r\v\f\x1c\x1d\x1e\x85  "   # everything str.splitlines() splits at
HEADING = re.compile(r"##+\s+(.*)")
CHECKBOX = re.compile(r"(\s*)[-*+]\s+\[( |x|X|\?)\]\s+(.*)")
BULLET = re.compile(r"(\s*)[-*+]\s+(.*)")
BOARD_SCAN_BYTES = 1024 * 1024


def scan_board(text):
    """Every heading and every item of the board text, in file order, as (line, section, found):
    `found` is None for the line of a heading, whose title is `section`, and (indent, mark, text) for
    an item. Items before the first heading are in the section None.

    A comment is removed in a way that keeps the line numbers: its line breaks stay."""
    # Incomplete comments are literal board text. Avoid repeatedly scanning their tail.
    before, closing, tail = text.rpartition("-->")
    cleaned = COMMENT.sub(lambda match: "".join(ch for ch in match.group(0) if ch in LINE_BREAKS),
                          before + closing) + tail
    section = None
    for line_idx, raw in enumerate(cleaned.splitlines()):
        line = raw.rstrip()
        if line.startswith("# "):
            continue
        match = HEADING.match(line)
        if match:
            section = match.group(1).strip()
            yield line_idx, section, None
            continue
        match = CHECKBOX.match(line)
        if match:
            yield line_idx, section, (match.group(1), match.group(2).lower(), match.group(3))
            continue
        match = BULLET.match(line)
        if match:
            yield line_idx, section, (match.group(1), "", match.group(2))


def parked_board_summary(path, max_items=20, max_chars=140):
    """Count open items without ⟳ and preview them in file order. On oversized boards
    only complete lines within the first MiB count."""
    try:
        if not os.path.isfile(path):
            return 0, []
        with open(path, "rb") as handle:
            data = handle.read(BOARD_SCAN_BYTES + 1)
    except OSError:
        return 0, []
    text = data[:BOARD_SCAN_BYTES].decode("utf-8", errors="replace")
    if len(data) > BOARD_SCAN_BYTES:
        # Drop the potentially partial last line and close any comment cut by the limit.
        lines = text.splitlines(keepends=True)
        if lines and lines[-1][-1] not in LINE_BREAKS:
            lines.pop()
        text = "".join(lines) + "-->"
    total, preview = 0, []
    for _, _, item in scan_board(text):
        if item is None:
            continue
        _, mark, body = item
        if mark in ("x", "?") or "⟳" in body:
            continue
        total += 1
        if len(preview) < max_items:
            body = body.strip()
            if len(body) > max_chars:
                body = body[:max_chars - 1].rstrip() + "…" if max_chars > 0 else ""
            preview.append(body)
    return total, preview


def parked_board_items(path, max_items=20, max_chars=140):
    """A bounded preview of the board's parked items."""
    return parked_board_summary(path, max_items, max_chars)[1]
