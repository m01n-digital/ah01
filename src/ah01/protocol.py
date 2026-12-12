"""The bus protocol: file names, status markers and start prompts.

English is the primary form. The German forms are accepted everywhere a marker or a file is read, so
existing German-language runs keep working.
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re

# Files in the bus directory of a run. The first name is the one ah01 creates, the aliases are read
# when they already exist.
BRIEF_FILE = "brief.md"
BRIEF_ALIASES = ("steckbrief.md",)
GALLERY_FILE = "gallery.json"
GALLERY_CROWDED_THRESHOLD = 12
IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
VIDEOS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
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

# Header line of a task file: ROLE (German: ROLLE) and REVIEW PROFILE (German: PRÜFPROFIL).
ROLE_LINE = re.compile(r"^[\s>*_-]*(?:ROLE|ROLLE)\s*:[\s*_]*(builder|reviewer|scout)\b", re.IGNORECASE)
PROFILE_LINE = re.compile(
    r"^[\s>*_-]*[*_`]*(?:REVIEW\s+PROFILE|PRÜFPROFIL)[*_`]*\s*:[\s*_`]*(code|text|web-ui|app-build|server-live)(?![A-Za-z0-9_-])",
    re.IGNORECASE,
)

# The prompt the launcher sends to a fresh conductor and to a successor. The hook recognises both
# languages, whatever language is configured when the session started.
SOLO_START_PROMPTS = {"en": "▶ Solo: get ready", "de": "▶ Solo bereitmachen"}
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


def strip_solo_card(text):
    """The inline fallback separates its card from the actual prompt with a blank line."""
    if text.startswith("[AH01 Solo |") and "\n\n" in text:
        return text.partition("\n\n")[2].strip()
    return text


def subagent_source(source):
    if isinstance(source, str):
        source = source.strip()
        if source in ("subagent", "memory_consolidation"):
            return True
        if not source.startswith("{"):
            return False
        try:
            source = json.loads(source)
        except ValueError:
            return False
    return isinstance(source, dict) and "subagent" in source


def claude_subagent(payload):
    # Claude also sets agent_type in main sessions started with a named agent.
    return bool(f"{os.sep}subagents{os.sep}" in str(payload.get("transcript_path") or "")
                or payload.get("isSidechain") is True or payload.get("agent_id"))


def is_start_prompt(text):
    return any(prompt.lstrip("▶ ") in (text or "") for prompt in (*START_PROMPTS.values(), *SOLO_START_PROMPTS.values()))


def is_handover_prompt(text):
    return any(prompt.lstrip("▶ ") in (text or "") for prompt in HANDOVER_PROMPTS.values())


def bus_file(bus_dir, name, dir_fd=None):
    """Path of brief.md or board.md in a bus directory. If only the German-named file exists
    (steckbrief.md, offen.md), that one is returned, so an existing run keeps its files. With `dir_fd`
    (the bus directory as an open descriptor) the answer is the bare file name, to be opened relative to
    it, so that no path is resolved a second time."""
    aliases = {BRIEF_FILE: BRIEF_ALIASES, BOARD_FILE: BOARD_ALIASES}.get(name, ())

    def exists(candidate):
        if dir_fd is None:
            return os.path.lexists(os.path.join(bus_dir, candidate))
        try:
            os.lstat(candidate, dir_fd=dir_fd)
            return True
        except OSError:
            return False

    place = (lambda n: n) if dir_fd is not None else (lambda n: os.path.join(bus_dir, n))
    if not exists(name):
        for alias in aliases:
            if exists(alias):
                return place(alias)
    return place(name)


COMMENT = re.compile(r"<!--.*?-->", re.S)
LINE_BREAKS = "\n\r\v\f\x1c\x1d\x1e\x85  "   # everything str.splitlines() splits at
HEADING = re.compile(r"##+\s+(.*)")
CHECKBOX = re.compile(r"(\s*)[-*+]\s+\[( |x|X|\?)\]\s+(.*)")
BULLET = re.compile(r"(\s*)[-*+]\s+(.*)")
BOARD_SCAN_BYTES = 1024 * 1024


def gallery_note(text):
    if text is None:
        return ""
    line = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(line.split())[:300].rstrip()


def _utc_timestamp(value):
    if not isinstance(value, str):
        return False
    try:
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        return datetime.fromisoformat(value).utcoffset() == timedelta(0)
    except ValueError:
        return False


def gallery_counts(items):
    up = sum(item.get("vote") == "up" for item in items)
    down = sum(item.get("vote") == "down" for item in items)
    return {"total": len(items), "up": up, "down": down, "neutral": len(items) - up - down,
            "notes": sum(bool(item.get("note")) for item in items)}


def validate_gallery(data):
    if not (isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1
            and type(data.get("revision")) is int and data["revision"] >= 0
            and isinstance(data.get("items"), list) and type(data.get("current")) is int
            and 0 <= data["current"] < max(1, len(data["items"]))):
        raise ValueError("Invalid gallery manifest.")
    for item in data["items"]:
        if not (isinstance(item, dict) and isinstance(item.get("path"), str)
                and os.path.isabs(item["path"]) and "\x00" not in item["path"]
                and isinstance(item.get("caption"), str)
                and ((item.get("kind") == "image" and Path(item["path"]).suffix.lower() in IMAGES)
                     or (item.get("kind") == "video" and Path(item["path"]).suffix.lower() in VIDEOS))):
            raise ValueError("Invalid gallery manifest.")
        if item.get("vote") not in (None, "up", "down"):
            raise ValueError("Invalid gallery vote.")
        if item.get("voted_at") is not None and not _utc_timestamp(item["voted_at"]):
            raise ValueError("Invalid vote timestamp.")
        if item.get("note") is not None:
            if not isinstance(item["note"], str):
                raise ValueError("Invalid gallery note.")
            item["note"] = gallery_note(item["note"])
    review = data.get("review")
    if review is not None:
        if not (isinstance(review, dict) and type(review.get("revision")) is int
                and review["revision"] >= 1 and _utc_timestamp(review.get("completed_at"))
                and isinstance(review.get("summary"), dict) and data["items"]):
            raise ValueError("Invalid gallery review.")
        summary = review["summary"]
        if any(type(summary.get(k)) is not int or summary[k] != v for k, v in gallery_counts(data["items"]).items()):
            raise ValueError("Invalid gallery review summary.")
    return data


def gallery_review_summary(path):
    """Read a bounded snapshot for the watcher and role card without loading the viewer."""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as source:
            raw = source.read(BOARD_SCAN_BYTES + 1)
        if len(raw) > BOARD_SCAN_BYTES:
            return None
        data = validate_gallery(json.loads(raw.decode("utf-8")))
    except (OSError, TypeError, ValueError, RecursionError):
        return None
    if not data["items"]:
        return None
    review = data.get("review") or {}
    return {**gallery_counts(data["items"]), "completed": bool(review),
            "review_revision": review.get("revision"), "completed_at": review.get("completed_at")}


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


def _board_summary(path, max_items, max_chars):
    """Count active and parked items and collect a bounded preview of the latter."""
    try:
        if not os.path.isfile(path):
            return 0, 0, []
        with open(path, "rb") as handle:
            data = handle.read(BOARD_SCAN_BYTES + 1)
    except OSError:
        return 0, 0, []
    text = data[:BOARD_SCAN_BYTES].decode("utf-8", errors="replace")
    if len(data) > BOARD_SCAN_BYTES:
        # Drop the potentially partial last line and close any comment cut by the limit.
        lines = text.splitlines(keepends=True)
        if lines and lines[-1][-1] not in LINE_BREAKS:
            lines.pop()
        text = "".join(lines) + "-->"
    active, parked, preview = 0, 0, []
    for _, _, item in scan_board(text):
        if item is None:
            continue
        _, mark, body = item
        if mark in ("x", "?"):
            continue
        if "⟳" in body:
            active += 1
            continue
        parked += 1
        if len(preview) < max_items:
            body = body.strip()
            if len(body) > max_chars:
                body = body[:max_chars - 1].rstrip() + "…" if max_chars > 0 else ""
            preview.append(body)
    return active, parked, preview


def board_counts(path) -> tuple[int, int]:
    """Count active and parked open board items within the first MiB."""
    active, parked, _ = _board_summary(path, 0, 0)
    return active, parked


def parked_board_summary(path, max_items=20, max_chars=140):
    """Count open items without ⟳ and preview them in file order. On oversized boards
    only complete lines within the first MiB count."""
    _, parked, preview = _board_summary(path, max_items, max_chars)
    return parked, preview


def parked_board_items(path, max_items=20, max_chars=140):
    """A bounded preview of the board's parked items."""
    return parked_board_summary(path, max_items, max_chars)[1]
