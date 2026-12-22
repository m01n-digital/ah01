"""The built-in live board: `ah01 --board`.

The board of a run is a plain Markdown checklist (board.md in the bus directory). This module shows
such a file as a live view in a Rex block: sections next to each other in up to three columns, open
items with a box, questions for the user highlighted, done items hidden. The view reloads when the
file changes, follows the open items an agent marks as active (⟳), shows them in yellow and lets you
tick items off with the keyboard or the mouse. A legend in the header names the marks. Agents and scripts use the same file through
`ah01 --board list`, `add`, `check` and `uncheck`.

What the view reads:

    # Title            skipped
    ## Section         a section heading (### and deeper as well)
    - [ ] item         open
    - [x] item         done: green tick, struck through, hidden until you press x
    - [?] item         a question for the user: highlighted in red (also with ⟳), counts as open
    - item             a plain bullet, counts as open
    - [ ] item ⟳       open and marked with ⟳ (anywhere in the text): yellow, the view follows it
    <!-- comment -->   skipped

The parts, in this order: where the file is, the Markdown model, layout and viewport, input, the
editor, the TUI loop, the board block in Rex and the command line.
"""
import contextlib
import errno
import hashlib
import json
import math
import ntpath
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata

from . import _platform, _win_console, config, core, host_rex, progress, protocol, runs
from .i18n import t

if not _platform.IS_WINDOWS:   # there run_tui uses _win_console
    import termios
    import tty

PANE_LABEL = "board"                 # label and title of the board block, see core.BOARD_LABELS
LOCAL_NAMES = ("board.md", "BOARD.md", "TODO.md", "offen.md")  # looked for in the working directory
DEFAULT_NAME = "default.md"          # the board outside of any run and project
BOARDS_DIR = "boards"                # in the state directory: default board, state and control files
SWITCH_TIMEOUT_S = 2.5               # how long --open-pane waits for a running board to change its file
LOCK_TIMEOUT_S = 10.0                # how long a change waits for another change of the same board

RESET, BOLD, DIM, STRIKE = "\x1b[0m", "\x1b[1m", "\x1b[2m", "\x1b[9m"
# Text colours come from the 16 colour palette of the terminal, never as RGB: every light or dark
# theme, and a terminal that maps colours onto its theme palette, keeps them apart and readable.
HEAD = "\x1b[2;36m"            # section headings: a calm cyan
ACCENT = "\x1b[1;36m"          # the selection marker and the flash message in the header
HIGHLIGHT = "\x1b[1;31m"       # urgent sections, the question marker, errors
QUESTION = "\x1b[31m"          # the text of a question
ACTIVE_BULLET = "\x1b[1;33m"   # the ⟳ marker of the item an agent works on
ACTIVE = "\x1b[33m"            # its text: plain, so **bold** inside still stands out
BOX = "\x1b[90m"               # the box of an open item
DONE = "\x1b[32m"              # the tick of a done item; its text is dimmed and struck through
SELECTED = "\x1b[48;2;45;52;70m"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
URGENT = re.compile(r"urgent|today|heute|dringend", re.I)


class BoardUsage(Exception):
    """A usage problem of `ah01 --board`: message to stderr, exit code 2."""


class BoardHelp(Exception):
    """-h or --help among the options of a command: print the help, exit code 0, change nothing."""


# ---------------------------------------------------------------------------
# Where the board file is
# ---------------------------------------------------------------------------

def boards_dir(env=None):
    return os.path.join(runs.state_dir(env), BOARDS_DIR)


def private_dir(folder):
    """Creates the folder for the owner only (0700) and closes one that is open to others."""
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        if _platform.is_posix_mode_enforced() and os.stat(folder).st_mode & 0o077:
            os.chmod(folder, 0o700)
    except OSError:
        pass
    return folder


def ensure_file(path, private=False):
    """Creates an empty board at `path` if nothing is there yet."""
    if not os.path.lexists(path):
        folder = os.path.dirname(path) or "."
        if private:
            private_dir(folder)
        else:
            os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("# Board\n")
    return path


def _bus_dir(env, host=None, ctx=None):
    """The run of this window, or None. Rex is only asked inside a Rex block whose window is unknown."""
    if ctx is not None:
        return ctx.get("bus_dir") or core.resolve_bus_dir(env, ctx.get("window_id"))
    if env.get("BUS_DIR"):
        return env["BUS_DIR"]
    window = (env.get("REX_WINDOW_ID") or "").strip()
    if not window and ((env.get("REX_SESSION") or "").strip() or (env.get("REX_BLOCK") or "").strip()):
        try:
            window = (host or host_rex.RexHost(env=env)).context().get("window_id") or ""
        except core.HostError:
            window = ""
    return core.resolve_bus_dir(env, window) if window else None


def resolve_path(explicit=None, create=False, env=None, cwd=None, host=None, ctx=None):
    """The board file this call is about.

    1. the file named on the command line, 2. $AH01_BOARD_FILE, 3. the board of the run this window
    belongs to (board.md, or offen.md in an older run), 4. board.md, BOARD.md, TODO.md or offen.md in
    the working directory, 5. boards/default.md in the state directory.

    create=True creates a file that is named explicitly, and the default board, if it is missing."""
    env = os.environ if env is None else env
    for named in (explicit, env.get("AH01_BOARD_FILE")):
        if named:
            path = os.path.abspath(os.path.expanduser(named))
            return ensure_file(path) if create else path
    bus_dir = _bus_dir(env, host, ctx)
    if bus_dir:
        path = protocol.bus_file(bus_dir, protocol.BOARD_FILE)
        if os.path.isfile(path):
            return path
    folder = cwd or os.getcwd()
    for name in LOCAL_NAMES:
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    path = os.path.join(boards_dir(env), DEFAULT_NAME)
    return ensure_file(path, private=True) if create else path


# ---------------------------------------------------------------------------
# The Markdown model: parse, tick off, add
# ---------------------------------------------------------------------------

CHECKBOX_LINE = re.compile(r"^(\s*[-*+]\s+\[)( |x|X|\?)(\]\s+.*)$", re.S)
BULLET_LINE = re.compile(r"^(\s*)[-*+](\s+.*)$", re.S)


def _read(path, errors="strict"):
    # newline="" keeps every line ending as it is: line numbers and a rewritten file stay exact.
    with _platform.retry_sharing(open, path, encoding="utf-8", errors=errors, newline="") as handle:
        return handle.read()


def parse(path, show_done=False):
    """Reads the board. Returns (entries, items, sections).

    entries   what is shown, in order: ("error", text), ("head", title), ("empty", title) for a
              section without any item, ("item", item)
    items     the visible items: dicts with id, line_idx (the line in the file, for ticking off),
              level, text, done, question and section
    sections  the titles of all sections"""
    try:
        text = _read(path, errors="replace")
    except OSError as exc:
        return [("error", t("Cannot read {path}: {error}", path=path, error=exc.strerror or exc))], [], []
    blocks, items, sections, section = [], [], [], None
    for line_idx, title, found in protocol.scan_board(text):
        if found is None:
            sections.append(title)
            section = {"title": title, "items": [], "total": 0}
            blocks.append(section)
            continue
        indent, mark, body = found
        if section is None:
            # Items before the first heading: a section without a title, so a bare checklist shows too.
            section = {"title": None, "items": [], "total": 0}
            blocks.append(section)
        section["total"] += 1
        if mark == "x" and not show_done:
            continue
        item = {"id": len(items), "line_idx": line_idx, "level": len(indent.expandtabs(4)) // 2, "text": body,
                "done": mark == "x", "question": mark == "?", "section": section["title"]}
        items.append(item)
        section["items"].append(item)

    entries = []
    for block in blocks:
        if block["items"]:
            if block["title"] is not None:
                entries.append(("head", block["title"]))
            entries.extend(("item", item) for item in block["items"])
        elif block["total"] == 0 and block["title"] is not None:
            entries.append(("head", block["title"]))  # a fresh, still empty section stays visible
            entries.append(("empty", block["title"]))
    return entries, items, sections


def _write_lines(path, lines):
    """Replaces the file atomically through a temp file next to it. A symlink keeps pointing to the
    same file, and the file keeps its permission bits."""
    real = os.path.realpath(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(real) or ".", prefix=os.path.basename(real) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.writelines(lines)
        try:
            shutil.copymode(real, tmp)
        except OSError:
            pass
        _platform.replace_atomic(tmp, real)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _file_lines(path):
    """The lines of the file with their endings, or None if it cannot be read as UTF-8."""
    try:
        return _read(path).splitlines(keepends=True)
    except (OSError, UnicodeDecodeError):
        return None


class StaleItem(Exception):
    """The item is no longer in the state the caller saw: someone else changed the file in between."""


def lock_file(path, env=None):
    """The lock file of a board. It is in the state directory and carries the hash of the real path of
    the board, so a link and its target share one lock and nothing is ever put into a project folder."""
    real = os.path.realpath(path)
    if _platform.IS_WINDOWS:
        # A concurrent replace can make realpath return the extended spelling of the same path.
        real = os.path.normcase(real)
        if real.startswith("\\\\?\\unc\\"):
            real = "\\\\" + real[8:]
        elif real.startswith("\\\\?\\") and real[5:7] == ":\\":
            real = real[4:]
    digest = hashlib.sha256(os.fsencode(real)).hexdigest()
    return os.path.join(boards_dir(env), f"lock-{digest}.lock")


@contextlib.contextmanager
def locked(path, env=None, timeout=None):
    """Holds the exclusive lock of a board. Every change takes it around its whole read, change and
    replace, so two changes at the same time never lose each other's lines. The lock is advisory
    (_platform.lock_fd): it ends with the process and never blocks an editor. Raises OSError if it cannot be
    taken, TimeoutError after `timeout` seconds of waiting."""
    target = lock_file(path, env)
    private_dir(os.path.dirname(target))
    fd = _platform.open_file(target, os.O_RDWR | os.O_CREAT)
    try:
        if _platform.is_posix_mode_enforced() and os.fstat(fd).st_mode & 0o077:
            os.fchmod(fd, 0o600)
        deadline = time.monotonic() + (LOCK_TIMEOUT_S if timeout is None else timeout)
        while True:
            try:
                _platform.lock_fd(fd, blocking=False)
                break
            except OSError as exc:
                if exc.errno not in (errno.EAGAIN, errno.EACCES, errno.EINTR):
                    raise
                if time.monotonic() >= deadline:
                    raise TimeoutError(errno.EAGAIN, t("another process is changing the board"), path) from None
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)  # closing the file gives the lock back


def _is_item_line(lines, index):
    return 0 <= index < len(lines) and bool(CHECKBOX_LINE.match(lines[index]) or BULLET_LINE.match(lines[index]))


def _line_done(line):
    match = CHECKBOX_LINE.match(line)
    return bool(match) and match.group(2).lower() == "x"


ANY_SECTION = object()   # the caller does not know the section of the item


def _same_items(lines, text, section=ANY_SECTION):
    """The lines of all items whose parsed text is exactly `text`, within `section` if one is given."""
    return [index for index, title, found in protocol.scan_board("".join(lines))
            if found is not None and found[2] == text and (section is ANY_SECTION or title == section)]


def _locate(lines, line_idx, text, section=ANY_SECTION):
    """The line of an item in the file as it is now. An agent may have changed the file since it was
    parsed, so the item is identified by its whole parsed text, never by a part of it: the line
    itself if it still holds that item, otherwise the one item with that text (in `section`, if
    given) that the line moved to. None if there is no such item or more than one: a changed or
    ambiguous item is never touched."""
    if text is None:
        return line_idx if _is_item_line(lines, line_idx) else None
    same = [index for index in _same_items(lines, text, section) if _is_item_line(lines, index)]
    if line_idx in same:
        return line_idx
    return same[0] if len(same) == 1 else None


def _switch_item(path, line_idx, text=None, expect_done=None, section=ANY_SECTION):
    """The change behind toggle_item_in_file. The caller holds the lock of the board."""
    lines = _file_lines(path)
    if lines is None:
        return None
    found = _locate(lines, line_idx, text, section)
    if found is None:
        return None
    if expect_done is not None and _line_done(lines[found]) != expect_done:
        raise StaleItem(path)
    old = lines[found]
    match = CHECKBOX_LINE.match(old)
    if match:
        new = f"{match.group(1)}{' ' if match.group(2).lower() == 'x' else 'x'}{match.group(3)}"
    else:
        match = BULLET_LINE.match(old)
        if not match:
            return None
        new = f"{match.group(1)}- [x]{match.group(2)}"
    lines[found] = new
    try:
        _write_lines(path, lines)
    except OSError:
        return None
    return found, old, new


def toggle_item_in_file(path, line_idx, text=None, expect_done=None, section=ANY_SECTION):
    """Switches the item in line `line_idx` of the file: [ ] and [?] become [x], [x] becomes [ ], a
    plain bullet becomes a ticked box. `text` is the item text as parsed and `section` the title of
    its section; with them the item is found again if the file changed in between, and nothing is
    switched if its text changed or the match is not unique. `expect_done` is the state the caller
    saw: the item is only switched while it still is in that state, so a tick somebody else set in
    between is never taken back. The file is read, changed and replaced under its lock. Returns
    (line, old line, new line), or None if nothing was changed."""
    try:
        with locked(path):
            return _switch_item(path, line_idx, text, expect_done, section)
    except (OSError, StaleItem):
        return None


def restore_line_in_file(path, line_idx, old, new=None, section=ANY_SECTION):
    """Undo: puts the old line back. With `new` given, only where the line still is what the tick
    made of it, so an edit made in between is never overwritten. If lines were added or removed
    above, the line is taken only if exactly one item line (in `section`, if given) still equals
    `new`: an equal line of another section is never touched. The file is read, changed and replaced
    under its lock."""
    try:
        with locked(path):
            lines = _file_lines(path)
            if lines is None:
                return False
            if new is not None:
                same = [index for index, title, found in protocol.scan_board("".join(lines))
                        if found is not None and lines[index] == new
                        and (section is ANY_SECTION or title == section)]
                if line_idx not in same:
                    if len(same) != 1:
                        return False
                    line_idx = same[0]
            if not 0 <= line_idx < len(lines):
                return False
            lines[line_idx] = old
            _write_lines(path, lines)
    except OSError:
        return False
    return True


def add_item_to_file(path, text, section=None):
    """Adds `- [ ] text`: at the end of the named section (created if missing), without a name at the
    end of the first section, and in a board without sections at the end of the list. The file is
    read, changed and replaced under its lock."""
    text = " ".join(text.split())
    if not text:
        return False
    with locked(path):
        return _add_item(path, text, section)


def _add_item(path, text, section):
    """The change behind add_item_to_file. The caller holds the lock of the board."""
    if not os.path.lexists(path):
        ensure_file(path)
    lines = _file_lines(path)
    if lines is None:
        return False
    ending = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    new_line = f"- [ ] {text}{ending}"
    insert_at, in_target, has_sections = None, False, False
    for index, raw in enumerate(lines):
        match = protocol.HEADING.match(raw.rstrip())
        if match:
            has_sections = True
            if in_target:
                insert_at = index
                while insert_at > 0 and not lines[insert_at - 1].strip():
                    insert_at -= 1
                break
            if section is None or match.group(1).strip().lower() == section.strip().lower():
                in_target, insert_at = True, index + 1
        elif in_target and raw.strip():
            insert_at = index + 1
    if insert_at is None and section is None and not has_sections:
        insert_at = max((index + 1 for index, raw in enumerate(lines) if raw.strip()), default=len(lines))
    if insert_at is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += ending
        if lines and lines[-1].strip():
            lines.append(ending)
        lines += [f"## {section or t('Open')}{ending}", new_line]
    else:
        if insert_at > 0 and not lines[insert_at - 1].endswith(("\n", "\r")):
            lines[insert_at - 1] += ending
        lines.insert(insert_at, new_line)
    _write_lines(path, lines)
    return True


# ---------------------------------------------------------------------------
# Text: width, wrapping, clipping
# ---------------------------------------------------------------------------

def width(text):
    """Columns the text takes in the terminal: wide East Asian characters count twice."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def clip_terminal_line(text, cols):
    """Cuts a line with colour codes at the terminal width: a line that is too long would wrap and
    push the header out of the block."""
    out, used = [], 0
    for token in re.findall(r"\x1b\[[0-?]*[ -/]*[@-~]|[^\x1b]", text):
        if token.startswith("\x1b"):
            out.append(token)
            continue
        advance = 0 if unicodedata.combining(token) else width(token)
        if used + advance > max(0, cols - 1):
            return "".join(out) + RESET + "\x1b[K"
        out.append(token)
        used += advance
    return "".join(out)


def fit(text, columns):
    """Plain text cut to at most `columns` columns, with an ellipsis if something was cut."""
    if width(text) <= columns:
        return text
    out, used = [], 0
    for ch in text:
        if used + width(ch) > max(0, columns - 1):
            break
        out.append(ch)
        used += width(ch)
    return "".join(out) + "…"


BOLD_SPAN = re.compile(r"\*\*(.+?)\*\*")


def inline(text, base=""):
    """**bold** as a terminal attribute. `base` is the colour the text goes on in afterwards."""
    return base + BOLD_SPAN.sub(BOLD + r"\1" + RESET + base, text) + (RESET if base else "")


def _wrap_spans(text, columns):
    """The lines of wrap() as (start, end) ranges of the words, or word parts, of `text`."""
    columns = max(1, columns)
    lines, current, used = [], [], 0
    for match in re.finditer(r"\S+", text):
        start, end = match.span()
        while width(text[start:end]) > columns:
            if current:
                lines.append(current)
                current, used = [], 0
            cut, cut_width = start, 0
            while cut < end and (cut == start or cut_width + width(text[cut]) <= columns):
                cut_width += width(text[cut])
                cut += 1
            lines.append([(start, cut)])
            start = cut
        if start == end:
            continue
        word_width = width(text[start:end])
        if current and used + 1 + word_width > columns:
            lines.append(current)
            current, used = [], 0
        used += (1 if current else 0) + word_width
        current.append((start, end))
    if current:
        lines.append(current)
    return lines


def wrap(text, columns):
    """Breaks the text at spaces. A word wider than the column (a URL) is cut hard."""
    return [" ".join(text[start:end] for start, end in line) for line in _wrap_spans(text, columns)] or [""]


def wrap_inline(text, columns, base=""):
    """wrap() and inline() in one: the ** marks take no columns, and a bold span that is broken
    across lines stays bold on each of them. Every line starts in `base`."""
    plain, bold, pos = [], [], 0
    for match in BOLD_SPAN.finditer(text):
        plain += [text[pos:match.start()], match.group(1)]
        bold += [False] * (match.start() - pos) + [True] * len(match.group(1))
        pos = match.end()
    plain.append(text[pos:])
    bold += [False] * (len(text) - pos)
    plain = "".join(plain)
    lines = []
    for line in _wrap_spans(plain, columns) or [[]]:
        out, on, last = [base], False, None
        for start, end in line:
            if last is not None:
                # The space between two words is bold only inside a span, so a span ends right after its word.
                if on and not bold[start]:
                    out.append(RESET + base)
                    on = False
                out.append(" ")
            for index in range(start, end):
                if bold[index] != on:
                    out.append(BOLD if bold[index] else RESET + base)
                    on = bold[index]
                out.append(plain[index])
            last = end
        if on or base:
            out.append(RESET)
        lines.append("".join(out))
    return lines


# ---------------------------------------------------------------------------
# Layout: lines per section, sections into columns
# ---------------------------------------------------------------------------

HEADER_ROWS = 2    # title line and one empty line stay in place while the rest scrolls
WHEEL_ROWS = 3     # lines per step of the mouse wheel
ACTIVE_MARK = "⟳"  # an agent puts this into the item it is working on right now
BLANK = ("", "", None)
LEADING_MARKS = re.compile("^(?:" + re.escape(ACTIVE_MARK) + r"\s*)+")


def is_active(item):
    """An open item with the active mark. Done and question win: they keep their own look."""
    return not item["done"] and not item["question"] and ACTIVE_MARK in item["text"]


def shown_text(item):
    """The text as the view shows it. The bullet of an active item already is ⟳, so leading marks are
    left out there; an item of nothing but marks shows one. The file and item["text"] keep them."""
    if is_active(item):
        return LEADING_MARKS.sub("", item["text"]) or ACTIVE_MARK
    return item["text"]


def live_lines(entries, colw, live):
    """The live part of the board: (workers per active item id, the LIVE section for the workers that
    belong to no item). live is {"workers": views of progress.py, "now": time} or None."""
    if not live or not live.get("workers"):
        return {}, []
    active = [entry[1] for entry in entries if entry[0] == "item" and is_active(entry[1])]
    by_item, loose = progress.match_workers(active, live["workers"])
    if not loose:
        return by_item, []
    section = [(HEAD, fit(t("LIVE"), colw), None)]
    section += [("progress", progress.format_progress_line(view, colw, live["now"], loose=True), None)
                for view in loose]
    if entries and entries[0][0] != "head":
        section.append(BLANK)   # items without a heading of their own do not join the LIVE section
    return by_item, section


def render_lines(entries, colw, selected_id=None, live=None):
    """The logical lines of the board for a column of width colw: (kind, text, item id).

    kind is "item" for a line of an item, "" for the empty line between sections, "progress" for the
    live line of a worker (it carries the id of its item, but is no part of the item for the mouse and the
    selection), and otherwise the colour of a heading or notice. live adds those lines, see live_lines.
    Returns (lines, number of open items)."""
    by_item, lines = live_lines(entries, colw, live)
    open_count = 0
    for entry in entries:
        if entry[0] == "error":
            lines += [(HIGHLIGHT, part, None) for part in wrap(entry[1], colw)]
        elif entry[0] == "head":
            if lines:
                lines.append(BLANK)
            lines.append((HIGHLIGHT if URGENT.search(entry[1]) else HEAD, fit(entry[1].upper(), colw), None))
        elif entry[0] == "empty":
            lines.append((DIM, "  " + t("(empty)"), None))
        else:
            item = entry[1]
            if not item["done"]:
                open_count += 1
            indent = "  " * min(item["level"], max(0, (colw - 12) // 2))
            active = is_active(item)
            text_cols = max(1, colw - len(indent) - 2)
            if item["done"]:
                body = [DIM + STRIKE + part + RESET for part in wrap(item["text"], text_cols)]
            else:
                base = QUESTION if item["question"] else ACTIVE if active else ""
                body = wrap_inline(shown_text(item), text_cols, base)
            if item["id"] == selected_id:
                bullet = ACCENT + "▸ " + RESET
            elif item["done"]:
                bullet = DONE + "✓ " + RESET
            elif item["question"]:
                bullet = HIGHLIGHT + "? " + RESET
            elif active:
                bullet = ACTIVE_BULLET + ACTIVE_MARK + " " + RESET
            else:
                bullet = BOX + "□ " + RESET
            for index, shown in enumerate(body):
                lines.append(("item", indent + (bullet if index == 0 else "  ") + shown, item["id"]))
            for view in by_item.get(item["id"], ()):
                lines.append(("progress", indent + progress.format_progress_line(
                    view, colw - len(indent), live["now"]), item["id"]))
    return lines, open_count


def split_sections(lines):
    sections, current = [], []
    for line in lines:
        if line[0] == "" and line[1] == "":
            sections.append(current)
            current = []
        else:
            current.append(line)
    if current:
        sections.append(current)
    return sections


def distribute_sections(sections, ncols, body_rows, colw=None):
    """Spreads the sections over up to ncols columns: free columns are used side by side, and with
    more sections than columns they are packed so that as little as possible overflows.

    body_rows is the height a column aims for. A section that does not fit goes on in the next
    column under its heading with a continuation mark (cut to colw columns). A wrapped item always
    stays in one column."""
    if not sections:
        return [[]]
    all_fit = all(len(section) <= body_rows for section in sections)
    ncols = max(1, min(ncols, len(sections))) if all_fit else max(1, ncols)
    if len(sections) <= ncols and all_fit:
        return [list(section) for section in sections]  # every section gets its own column

    columns = [[]]
    remaining = len(sections)
    for section in sections:
        column = columns[-1]
        need = len(section) + (1 if column else 0)
        free_columns = ncols - len(columns)
        # A new column begins when this one would overflow, or when exactly as many sections are left
        # as there are free columns.
        if column and len(columns) < ncols and (len(column) + need > body_rows or remaining <= free_columns):
            columns.append([])
            column = columns[-1]
        if column:
            column.append(BLANK)
        for index, entry in enumerate(section):
            item_start = entry[2] is None or index == 0 or section[index - 1][2] != entry[2]
            if len(column) >= body_rows and len(columns) < ncols and item_start:
                columns.append([])
                column = columns[-1]
                if index > 0 and section[0][0] != "item":
                    again = section[0][1] + t(" (CONT.)")
                    column.append((section[0][0], fit(again, colw) if colw else again, None))
            column.append(entry)
        remaining -= 1
    return columns


def compute_layout(entries, cols, rows, selected_id=None, live=None):
    """Every logical line per column, uncut, plus the measures of the viewport.

    If the content does not fit into body_rows, the columns grow evenly instead of being cut off.
    item_rows names per item (column, first line, last line) including its wrapped lines."""
    ncols = 3 if cols >= 150 else 2 if cols >= 50 else 1
    gap = 4 if cols >= 80 else 2
    body_rows = max(0, rows - HEADER_ROWS)

    def arrange(count):
        colw = max(1, (cols - 2 - gap * (count - 1)) // count)
        lines, open_count = render_lines(entries, colw, selected_id=selected_id, live=live)
        if not lines:
            lines = [(DIM, t("No open items (e = edit)"), None)]
        sections = split_sections(lines)
        total = sum(len(section) for section in sections) + max(0, len(sections) - 1)
        target = max(1, body_rows, -(-total // count))
        return distribute_sections(sections, count, target, colw), colw, open_count

    columns, colw, open_count = arrange(ncols)
    while len(columns) < ncols:
        # Fewer columns than planned: they are wider, so the wrapping is computed again.
        ncols = len(columns)
        columns, colw, open_count = arrange(ncols)

    item_rows = {}
    for ci, column in enumerate(columns):
        for row, (_, _, item_id) in enumerate(column):
            if item_id is None:
                continue
            if item_id not in item_rows:
                item_rows[item_id] = (ci, row, row)
            elif item_rows[item_id][0] == ci:
                item_rows[item_id] = (ci, item_rows[item_id][1], row)
    total_rows = max(len(column) for column in columns)
    return {"columns": columns, "colw": colw, "gap": gap, "ncols": len(columns), "open_count": open_count,
            "body_rows": body_rows, "total_rows": total_rows, "max_scroll": max(0, total_rows - body_rows),
            "item_rows": item_rows,
            "item_positions": {item_id: (ci, first) for item_id, (ci, first, _) in item_rows.items()}}


# ---------------------------------------------------------------------------
# Viewport: one shared line offset for all columns, selection, auto-follow
# ---------------------------------------------------------------------------

def clamp_scroll(offset, max_scroll):
    return max(0, min(int(offset), max_scroll))


def reveal_offset(layout, item_id, offset):
    """The offset at which the item and its wrapped lines are in view, as far as body_rows allows."""
    position = layout["item_rows"].get(item_id)
    body_rows = layout["body_rows"]
    if position is None or body_rows <= 0:
        return clamp_scroll(offset, layout["max_scroll"])
    ci, first, last = position
    above = layout["columns"][ci][first - 1] if first > 0 else None
    if above and above[2] is None and above[1] and last - first + 2 <= body_rows:
        first -= 1  # the section heading right above stays in view
    if last >= offset + body_rows:
        offset = last - body_rows + 1
    if first < offset:
        offset = first
    return clamp_scroll(offset, layout["max_scroll"])


def item_key(items, item_id):
    """(line in the file, text) of an item: stable across every new parse, unlike the item id."""
    if item_id is None or not 0 <= item_id < len(items):
        return None
    return items[item_id]["line_idx"], items[item_id]["text"]


def match_item(items, key, fallback_id):
    """Finds the selection again after a new parse: the same text in the nearest line, otherwise the
    old position (after a tick the next item moves into the selection)."""
    if fallback_id is None or not items:
        return None
    if key is not None:
        same = [item for item in items if item["text"] == key[1]]
        if same:
            return min(same, key=lambda item: abs(item["line_idx"] - key[0]))["id"]
    return max(0, min(fallback_id, len(items) - 1))


def active_items(items):
    """Open items that carry the active mark, in file order."""
    return [item for item in items if not item["done"] and ACTIVE_MARK in item["text"]]


def active_signature(items):
    """Signature of the active items: only their texts. New lines above them move line_idx but do
    not change the target, so they trigger no jump."""
    return tuple(sorted({item["text"] for item in active_items(items)}))


def follow_target(items, old_signature):
    """The item the viewport jumps to when the active signature has changed, otherwise None: the
    first item that became active, otherwise the first active one."""
    signature = active_signature(items)
    if not signature or signature == old_signature:
        return None
    active = active_items(items)
    new = [item for item in active if item["text"] not in (old_signature or ())]
    return (new or active)[0]["id"]


LEGEND_GAP = "   "


def legend(show_done=False):
    """The colour key of the header: the full form first, then the short one. Each translation keeps
    its labels apart with |, so a short form may use shorter words than the full one."""
    full = t("active|question|open|done") if show_done else t("active|question|open|done (x)")
    forms = []
    for labels in (full, t("active|question|open")):
        labels = labels.split("|")
        parts = [f"{ACTIVE_BULLET}{ACTIVE_MARK}{RESET} {ACTIVE}{labels[0]}{RESET}",
                 f"{HIGHLIGHT}?{RESET} {QUESTION}{labels[1]}{RESET}",
                 f"{BOX}□{RESET} {DIM}{labels[2]}{RESET}"]
        if len(labels) > 3:
            parts.append(f"{DONE}✓{RESET} {DIM}{labels[3]}{RESET}")
        forms.append(f"{DIM} · {RESET}".join(parts))
    return forms


def runtime_text(seconds):
    """A span of time in days, hours and minutes, never with seconds: 0m, <1m, 14m, 3h 20m, 8d 20h 31m.
    Negative, infinite, too large for a float and other unusable values count as 0."""
    try:
        seconds = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
    except (TypeError, ValueError, OverflowError):   # an integer too large for a float
        seconds = 0.0
    seconds = max(0, int(seconds)) if math.isfinite(seconds) else 0
    if seconds == 0:
        return "0m"
    if seconds < 60:
        return "<1m"
    days, rest = divmod(seconds, 86400)
    hours, minutes = rest // 3600, rest % 3600 // 60
    if days:
        return f"{days}d {hours}h {minutes:02d}m"
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


def runtime_sig(timing):
    """(time since the start, active time) as the header shows them, or None. Each part changes at most
    once a minute, so the board repaints the header only then."""
    if not timing:
        return None
    return runtime_text(timing.get("total_s")), runtime_text(timing.get("active_s"))


def runtime_forms(timing):
    """The run time part of the header, longest first, each with its separator: both times with their
    words, both times alone, the time since the start alone. Nothing outside of a run."""
    sig = runtime_sig(timing)
    if sig is None:
        return []
    total, active = sig
    texts = (t("up {total} · active {active}", total=total, active=active),
             t("{total} ({active})", total=total, active=active), t("up {total}", total=total))
    return [f"{DIM} · {text}{RESET}" for text in texts]


def paint(path, selected_id=None, show_done=False, flash_msg=None, scroll_offset=0, selected_key=None,
          reveal=False, follow=None, size=None, out=None, live=None, timing=None, solo=False):
    """Draws the header and the visible part from scroll_offset on. Returns the drawn state.

    selected_key  (line, text) of the selection: finds it again after a new parse
    reveal        True: move the viewport so that the selection is visible
    follow        auto-follow state {"sig": last active signature or None, "manual": bool}; None
                  switches auto-follow off
    live          the workers to show under their items, see progress.py; None shows none
    timing        {"total_s", "active_s"} of the run (runs.read_run_timing); None shows no run time"""
    cols, rows = size or shutil.get_terminal_size((80, 24))
    out = sys.stdout if out is None else out
    entries, items, sections = parse(path, show_done=show_done)
    selected_id = match_item(items, selected_key, selected_id)
    layout = compute_layout(entries, cols, rows, selected_id=selected_id, live=live)
    body_rows, total_rows, max_scroll = layout["body_rows"], layout["total_rows"], layout["max_scroll"]
    columns, colw, gap = layout["columns"], layout["colw"], layout["gap"]

    offset = clamp_scroll(scroll_offset, max_scroll)
    jumped = False
    if follow is not None:
        active = active_items(items)
        target = follow_target(items, follow.get("sig"))
        if target is not None:
            # A new or another active item: jump there, also after manual scrolling.
            offset, jumped = reveal_offset(layout, target, offset), True
            follow = {"sig": active_signature(items), "manual": False}
        else:
            if active and not follow.get("manual") and not reveal:
                offset = reveal_offset(layout, active[0]["id"], offset)
            follow = {"sig": active_signature(items), "manual": bool(follow.get("manual"))}
    if reveal and selected_id is not None and not jumped:
        offset = reveal_offset(layout, selected_id, offset)

    try:
        moment = time.localtime(os.path.getmtime(path))
        stamps = [time.strftime(t("%m-%d %H:%M"), moment), time.strftime(t("%H:%M"), moment)]
    except OSError:
        stamps = ["?"]
    tail = DIM + " · " + t("[incl. done]") + RESET if show_done else ""
    # Scroll indicator at the right edge of the header: visible lines / all lines.
    indicator = (f"↕ {offset + 1}-{min(total_rows, offset + body_rows)}/{total_rows}"
                 if max_scroll and body_rows > 0 else "")
    # The last column stays free, and the indicator needs its own space in front.
    room = cols - 1 - (1 + width(indicator) if indicator else 0)
    summaries = [t("{count} open · updated {stamp}", count=layout["open_count"], stamp=stamp) for stamp in stamps]
    if timing is not None:
        # In the board of a run a stamp that does not fit is never cut in half: first the time alone, then
        # no stamp at all. Outside of a run the header stays as it always was.
        summaries.append(t("{count} open", count=layout["open_count"]))
    else:
        summaries = summaries[:1]
    title = t("Board · Solo") if solo else PANE_LABEL
    for summary in summaries:
        head = f" {BOLD}{title}{RESET}{DIM} · {summary}{RESET}"
        base = width(ANSI.sub("", head + tail))
        if base <= room:
            break
    forms = runtime_forms(timing)
    # The key hint has to fit next to the scroll indicator as well. Outside of a run it stays as it was.
    hint_room = room if forms else cols - 1
    forms.append("")   # the run time shrinks, and goes before anything is cut

    def seen(text):
        return width(ANSI.sub("", text))

    if flash_msg:
        flash = f"  {ACCENT}{flash_msg}{RESET}"
        run = next((form for form in forms if base + seen(form) + seen(flash) <= room), "")
        title = head + run + tail + flash
    elif selected_id is not None:
        hint = "  " + t("(Space: check · u: undo · e: edit · Esc)")
        # Only where the whole hint fits; it is worth more than the longer forms of the run time.
        run = next((form for form in forms if base + seen(form) + width(hint) <= hint_room), None)
        if run is None:
            title = head + next((form for form in forms if base + seen(form) <= room), "") + tail
        else:
            title = head + run + tail + DIM + hint + RESET
    else:
        title = head + tail
        for run in forms:   # the run time first, then the legend as far as it fits: full, short, none
            key = next((form for form in legend(show_done)
                        if base + seen(run) + len(LEGEND_GAP) + seen(form) <= room), None)
            if key is not None or base + seen(run) <= room or not run:
                title = head + run + tail + (LEGEND_GAP + key if key is not None else "")
                break
    if indicator:
        title = clip_terminal_line(title, cols - width(indicator) - 1)
        used = width(ANSI.sub("", title))
        title += RESET + " " * max(1, cols - 1 - width(indicator) - used) + DIM + indicator + RESET

    lines = ["\x1b[?2026h\x1b[H\x1b[2J" + title, "\x1b[K"]
    hit_map = {}  # (screen line, 1-based; column) -> item id, for the visible part only
    for viewport_row in range(body_rows):
        source_row = offset + viewport_row
        row = " "
        for ci, column in enumerate(columns):
            kind, text, item_id = column[source_row] if source_row < len(column) else BLANK
            if kind == "item":      # a live line belongs to its item, but a click on it hits nothing
                hit_map[(viewport_row + HEADER_ROWS + 1, ci)] = item_id
            is_selected = kind == "item" and selected_id is not None and item_id == selected_id
            if kind == "progress":
                cell = text
            elif kind == "item":
                # Every reset inside the line would end the selection colour: it is set again after it.
                cell = SELECTED + text.replace(RESET, RESET + SELECTED) if is_selected else text
            elif kind:
                cell = kind + text + RESET
            else:
                cell = ""
            pad = " " * max(0, colw - width(ANSI.sub("", cell)))
            row += cell + pad + RESET if is_selected else cell + pad
            if ci < len(columns) - 1:
                row += " " * gap
        lines.append(row.rstrip() + "\x1b[K")

    lines = lines[:max(1, rows)]  # a very small block: never write more lines than it has
    out.write("\r\n".join(clip_terminal_line(line, cols) for line in lines) + "\x1b[?2026l")
    out.flush()
    return {"items": items, "sections": sections, "open_count": layout["open_count"],
            "selected_id": selected_id, "selected_key": item_key(items, selected_id), "hit_map": hit_map,
            "item_positions": layout["item_positions"], "item_rows": layout["item_rows"], "colw": colw,
            "gap": gap, "ncols": layout["ncols"], "scroll_offset": offset, "max_scroll": max_scroll,
            "body_rows": body_rows, "total_rows": total_rows, "follow": follow}


# ---------------------------------------------------------------------------
# Input: a buffered parser for keys and SGR mouse reports
# ---------------------------------------------------------------------------

CSI_KEYS = {"A": "UP", "B": "DOWN", "C": "RIGHT", "D": "LEFT", "H": "HOME", "F": "END"}
TILDE_KEYS = {"1": "HOME", "7": "HOME", "4": "END", "8": "END", "5": "PGUP", "6": "PGDN"}
SGR_MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
CSI_SEQUENCE = re.compile(rb"\x1b\[([0-?]*)[ -/]*([@-~])")
ESC_WAIT_S = 0.03       # a single ESC: for this long the rest of a sequence may still follow
SEQUENCE_WAIT_S = 0.3   # total deadline for a sequence that has begun (CSI, SS3, SGR mouse, UTF-8)


class InputBuffer:
    """Splits terminal input into single events, also when one read delivers several or half a one."""

    def __init__(self):
        self.data = b""

    def feed(self, chunk):
        self.data += chunk

    def pending(self):
        return bool(self.data)

    def _take(self, count, event):
        self.data = self.data[count:]
        return event

    def next_event(self, final=False):
        """The next event, or None if the buffer is empty or ends in an incomplete sequence.

        final=True: nothing more is coming. A single ESC is then the Esc key, any other incomplete
        rest is delivered as one raw event."""
        data = self.data
        if not data:
            return None
        if data[0] != 0x1B:
            lead = data[0]
            size = 2 if lead & 0xE0 == 0xC0 else 3 if lead & 0xF0 == 0xE0 else 4 if lead & 0xF8 == 0xF0 else 1
            if len(data) < size and not final:
                return None
            return self._take(size, ("key", data[:size].decode("utf-8", errors="ignore")))
        if len(data) == 1:
            return self._take(1, ("key", "ESC")) if final else None
        second = data[1:2]
        if second == b"\x1b":
            return self._take(1, ("key", "ESC"))  # the second ESC begins an event of its own
        if second == b"[":
            mouse = SGR_MOUSE.match(data)
            if mouse:
                button, x, y = (int(mouse.group(i)) for i in (1, 2, 3))
                return self._take(mouse.end(), ("mouse", (button, x, y, mouse.group(4).decode())))
            sequence = CSI_SEQUENCE.match(data)
            if sequence:
                params, last = sequence.group(1).decode("latin1"), sequence.group(2).decode("latin1")
                key = TILDE_KEYS.get(params.split(";")[0]) if last == "~" else CSI_KEYS.get(last)
                return self._take(sequence.end(), ("key", key or "ESC" + data[1:sequence.end()].decode("latin1")))
        elif second == b"O":
            if len(data) >= 3:  # SS3: arrows, Home and End in application mode
                last = data[2:3].decode("latin1")
                return self._take(3, ("key", CSI_KEYS.get(last) or "ESCO" + last))
        else:
            return self._take(2, ("key", "ESC" + second.decode("latin1")))  # Alt+key
        if final:
            return self._take(len(data), ("key", "ESC" + data[1:].decode("latin1")))
        return None


def _read_input(source, wait):
    """The next input from a descriptor or a ConsoleSession, b"" if the terminal is gone. None if nothing came
    within `wait` seconds (wait None: as long as it takes)."""
    if isinstance(source, _win_console.ConsoleSession):
        while True:
            chunk = source.read_data(1.0 if wait is None else wait)
            if chunk or source.closed:
                return chunk
            if wait is not None:
                return None
    if wait is not None and not select.select([source], [], [], wait)[0]:
        return None
    try:
        return os.read(source, 1024)
    except OSError:
        return b""


def read_key_or_mouse(fd, buffer):
    """Delivers exactly one key or SGR mouse event from fd (on Windows a ConsoleSession). Further events of the same read stay in
    the buffer and come with the next call, without fd having to be readable.

    A single ESC counts as the Esc key after ESC_WAIT_S. Once a sequence has begun (ESC[, ESC O, a
    UTF-8 lead byte), up to SEQUENCE_WAIT_S is waited for the rest: over SSH, a forward or under load
    the parts arrive with a gap and must not fall apart into single keys."""
    deadline = None
    while True:
        event = buffer.next_event()
        if event is not None:
            return event
        wait = None
        if buffer.pending():
            if buffer.data == b"\x1b":
                wait, deadline = ESC_WAIT_S, None
            else:
                if deadline is None:
                    deadline = time.monotonic() + SEQUENCE_WAIT_S
                wait = max(0.0, deadline - time.monotonic())
        chunk = _read_input(fd, wait)
        if chunk is None:
            return buffer.next_event(final=True)
        if not chunk:
            return buffer.next_event(final=True) or ("eof", None)  # the terminal is gone
        buffer.feed(chunk)


# ---------------------------------------------------------------------------
# The Markdown editor behind the key e and `ah01 --board edit`
# ---------------------------------------------------------------------------

# Editors that draw in the terminal: they get the block until they end. Every other command is taken
# for a program with its own window and is started in the background.
TERMINAL_EDITORS = frozenset({
    "vi", "vim", "nvim", "lvim", "view", "nvi", "elvis", "vis", "ex", "ed", "nano", "pico", "micro", "hx",
    "helix", "kak", "joe", "jed", "ne", "mg", "zile", "mcedit", "dte", "tilde", "amp", "edit"})
EMACS_TERMINAL_FLAGS = ("-nw", "-t", "-tty", "--tty", "--no-window-system")
SYSTEM_DEFAULT = "os.startfile"   # in place of a program: Windows opens the file with its default program
_started = []   # editors started in the background, collected again by reap()


def _program_name(path):
    """The name of a program in lower case, on Windows without .exe."""
    if _platform.IS_WINDOWS:
        return _platform.strip_exe(ntpath.basename(path)).lower()
    return os.path.basename(path).lower()


def is_terminal_editor(argv, env=None):
    env = os.environ if env is None else env
    name = _program_name(argv[0]) if argv else ""
    if name in ("emacs", "emacsclient"):
        if any(arg in EMACS_TERMINAL_FLAGS for arg in argv[1:]):
            return True
        # Plain emacs opens a window where there is a display, and draws in the terminal elsewhere.
        return name == "emacs" and sys.platform not in ("darwin", "win32") and not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    return name in TERMINAL_EDITORS


def editor_command(path, cfg=None, env=None):
    """The command that opens the board file for editing: (argv, runs in the terminal), or
    (None, False) if there is none.

    1. editor_command under [board] in config.toml ({file} is replaced by the path; without that
    placeholder the path is appended), 2. $VISUAL, then $EDITOR, 3. the system's default program for
    the file (`open` on macOS, SYSTEM_DEFAULT on Windows, `xdg-open` elsewhere)."""
    env = os.environ if env is None else env
    cfg = config.load(env) if cfg is None else cfg
    argv = list(cfg.board_editor)
    if not argv:
        try:
            command = env.get("VISUAL") or env.get("EDITOR") or ""
            if _platform.IS_WINDOWS:
                # A backslash in a Windows executable path is a separator, not an escape.
                lexer = shlex.shlex(command, posix=True)
                lexer.whitespace_split = True
                lexer.commenters = lexer.escape = ""
                argv = list(lexer)
            else:
                argv = shlex.split(command)
        except ValueError:
            argv = []
    if argv:
        if any("{file}" in part for part in argv):
            argv = [part.replace("{file}", path) for part in argv]
        else:
            argv.append(path)
        argv[0] = os.path.expanduser(argv[0])
        if _platform.IS_WINDOWS:
            argv[0] = os.path.normpath(argv[0])
        return argv, is_terminal_editor(argv, env)
    if _platform.IS_WINDOWS:
        return [SYSTEM_DEFAULT, path], False
    if sys.platform == "darwin":
        return ["open", path], False
    opener = shutil.which("xdg-open", path=env.get("PATH"))
    return ([opener, path], False) if opener else (None, False)


def reap():
    """Collects background editors that have ended, so none of them stays behind as a zombie."""
    _started[:] = [proc for proc in _started if proc.poll() is None]


def _startable(argv):
    """The command as it can be started. On Windows a bare name is looked up on PATH, never in the current
    directory. "notepad.exe" is found like "notepad"."""
    if not _platform.IS_WINDOWS:
        return argv
    name = argv[0] if re.search(r"[\\/:]", argv[0]) else _platform.strip_exe(argv[0])
    return _platform.program_argv([name, *argv[1:]])


def _background_command(argv):
    """The command to start in the background, or None if Windows has opened the file itself."""
    if argv[0] != SYSTEM_DEFAULT:
        return _startable(argv)
    try:
        os.startfile(argv[1])
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1155:    # ERROR_NO_ASSOCIATION: nothing opens .md files yet
            raise
        return [_platform.find_exe("notepad", system=True), argv[1]]
    return None


def open_in_editor(path, cfg=None, env=None, handover=None):
    """Opens the board file in the Markdown editor. Returns (status, detail): "terminal" (the editor
    ran in this terminal and has ended), "background" (started, runs in its own window), "none" (no
    editor known) or "error" (detail says why).

    handover is a context manager that gives the terminal to the editor and takes it back (the TUI
    passes one). Without it the editor simply inherits the terminal."""
    argv, in_terminal = editor_command(path, cfg, env)
    if not argv:
        return "none", ""
    try:
        if in_terminal:
            with (handover() if handover else contextlib.nullcontext()):
                subprocess.call(_startable(argv))
            return "terminal", argv[0]
        reap()
        command = _background_command(argv)
        if command:
            _started.append(subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL, **_platform.detached_popen_kwargs()))
        return "background", argv[0]
    except OSError as exc:
        return "error", f"{argv[0]}: {exc.strerror or exc}"


# ---------------------------------------------------------------------------
# The TUI
# ---------------------------------------------------------------------------

ENTER_SCREEN = f"\x1b]0;{PANE_LABEL}\x07\x1b[?1049h\x1b[?25l\x1b[?1000h\x1b[?1006h"
LEAVE_SCREEN = "\x1b[0m\x1b[?1006l\x1b[?1000l\x1b[?25h\x1b[?1049l"
LIVE_POLL_S = 1.5   # how often the workers of the run are looked at


def new_ui(path, handover=None):
    """The state of the controls. Item ids are valid until the next parse only; selected_key keeps
    the selection."""
    return {"path": path, "selected_id": None, "selected_key": None, "scroll_offset": 0, "reveal": False,
            "follow": {"sig": None, "manual": False}, "show_done": False, "undo_stack": [], "flash_msg": None,
            "flash_until": 0.0, "dirty": True, "handover": handover, "live": None, "live_sig": None,
            "timing": None, "timing_sig": None}


def live_signature(ui, views, now, size=None):
    """What the live lines look like on this screen: every line of a worker as the layout draws it, with
    its place. It changes exactly when the picture of a worker line would, so a part that a narrow column
    leaves out (the tool count) never causes a repaint and a changed name in the LIVE section always does."""
    cols, rows = size or shutil.get_terminal_size((80, 24))
    entries = parse(ui["path"], show_done=ui["show_done"])[0]
    layout = compute_layout(entries, cols, rows, live={"workers": views, "now": now})
    return tuple((ci, row, line[2], line[1]) for ci, column in enumerate(layout["columns"])
                 for row, line in enumerate(column) if line[0] == "progress")


def run_dir_for_board(path):
    """The run folder of a board file for its run time: the folder of the file, if it holds a readable
    .session.json, otherwise None. Unlike progress.bus_dir_for_board (the workers) it needs no .runtime/:
    an archived run (its .runtime/ moved to the work directory) and a fresh run without one still show
    their times."""
    try:
        folder = os.path.dirname(os.path.realpath(path))
    except (OSError, ValueError, TypeError):
        return None
    return folder if runs.read_manifest(folder) is not None else None


def note_activity(path):
    """A change a person makes to the board of a run is real work in it (runs.record_activity). A board
    outside of a run, and any error, change nothing."""
    try:
        bus_dir = run_dir_for_board(path)
        return runs.record_activity(bus_dir) if bus_dir else False
    except Exception:
        return False


def counts_as_work(view, registry):
    """True for a worker of the run that is working right now: registered in workers.json, reported as
    working and with a sign of life less than progress.QUIET_S ago. An unknown time since the last sign
    is never taken for a fresh one, and another agent in the same tab never counts."""
    quiet = view.get("quiet_s")
    return (view.get("status") == "working" and isinstance(quiet, (int, float)) and not isinstance(quiet, bool)
            and 0 <= quiet < progress.QUIET_S and isinstance(registry.get(view.get("block_id")), dict))


def refresh_live(ui, box, now=None, size=None):
    """Looks at the workers of the run this board file belongs to and keeps them in ui["live"], and its run
    time in ui["timing"]. A board outside of a run does nothing. The view is only marked dirty when what it
    shows changed: the run time when one of its minutes moves. A run folder that cannot be read never
    breaks the board: it shows no live lines then. A registered worker that is working and not quiet counts
    as activity of the run (counts_as_work); an idle run writes nothing.

    box holds the tracker between calls, {} at the start. size is the screen (columns, rows), by default
    the terminal. Returns True if the display changed."""
    now = time.time() if now is None else now
    run_dir = run_dir_for_board(ui["path"])
    solo = (runs.read_manifest(run_dir) or {}).get("mode") == "solo"
    bus_dir = None if solo else progress.bus_dir_for_board(ui["path"])
    if bus_dir != box.get("dir") or solo != box.get("solo", False):
        box["solo"] = solo
        box.update(dir=bus_dir, tracker=progress.WorkerTracker() if bus_dir else None)
    views = []
    if box.get("tracker") is not None:
        try:
            views = box["tracker"].poll(bus_dir, now)
        except Exception:
            views = []
    sig = None
    if views:
        try:
            sig = live_signature(ui, views, now, size)
        except Exception:   # a board file that cannot be laid out: the wide signature still tells changes
            sig = progress.live_sig(views, now)
    if bus_dir and views:
        try:
            registry = runs.read_registry(bus_dir)
            if any(counts_as_work(view, registry) for view in views):
                runs.record_activity(bus_dir, now)   # written at once, so every other source sees the moment
        except Exception:
            pass
    timing = None
    if run_dir:
        try:
            timing = runs.read_run_timing(run_dir, now)
        except Exception:
            timing = None
    timing_sig = runtime_sig(timing)
    changed = sig != ui["live_sig"] or timing_sig != ui.get("timing_sig") or solo != ui.get("solo", False)
    ui["solo"] = solo
    ui.update(live={"workers": views, "now": now} if views else None, live_sig=sig, timing=timing,
              timing_sig=timing_sig)
    if changed:
        ui["dirty"] = True
    return changed


def repaint(ui, size=None, out=None):
    """Draws again and takes over what paint decided: selection, clamped offset, follow state."""
    state = paint(ui["path"], selected_id=ui["selected_id"], show_done=ui["show_done"],
                  flash_msg=ui["flash_msg"], scroll_offset=ui["scroll_offset"], selected_key=ui["selected_key"],
                  reveal=ui["reveal"], follow=ui["follow"], size=size, out=out, live=ui["live"],
                  timing=ui.get("timing"), solo=ui.get("solo", False))
    ui.update(selected_id=state["selected_id"], selected_key=state["selected_key"],
              scroll_offset=state["scroll_offset"], follow=state["follow"], reveal=False, dirty=False)
    return state


def page_scroll(state, selected_id, direction):
    """Scrolls by one page (direction -1 or 1). Returns (offset, selection). A selection that leaves
    the viewport moves to the nearest visible item."""
    body_rows = state["body_rows"]
    offset = clamp_scroll(state["scroll_offset"] + direction * max(1, body_rows - 1), state["max_scroll"])
    position = state["item_rows"].get(selected_id)
    if position is None or (position[1] < offset + body_rows and position[2] >= offset):
        return offset, selected_id
    visible = [(item_id, ci, first) for item_id, (ci, first, _) in state["item_rows"].items()
               if offset <= first < offset + body_rows]
    if not visible:
        return offset, selected_id
    return offset, min(visible, key=lambda entry: (entry[1] != position[0], abs(entry[2] - position[1]),
                                                   entry[0]))[0]


def column_neighbor(state, selected_id, step):
    """The item in the neighbouring column at the nearest height, also outside the viewport."""
    position = state["item_positions"].get(selected_id)
    if not position or state["ncols"] <= 1:
        return selected_id
    target = (position[0] + step) % state["ncols"]
    best_id, best_distance = selected_id, None
    for item_id, (ci, row) in state["item_positions"].items():
        if ci == target and (best_distance is None or abs(row - position[1]) < best_distance):
            best_id, best_distance = item_id, abs(row - position[1])
    return best_id


def handle_event(ui, state, event):
    """Applies one input event to the state that was drawn last. Returns True to quit."""
    kind, value = event
    items = state["items"]
    path = ui["path"]

    def select_item(item_id, reveal=True):
        ui.update(selected_id=item_id, selected_key=item_key(items, item_id),
                  reveal=reveal and item_id is not None, dirty=True)

    def manual():
        ui["follow"] = dict(ui["follow"], manual=True)  # own navigation: no jump back to the active item

    def flash(text, seconds=2.0):
        ui.update(flash_msg=text, flash_until=time.time() + seconds, dirty=True)

    def toggle(item):
        # The line in the file, never a screen line, and only while the item still is what the view shows.
        try:
            with locked(path):
                change = _switch_item(path, item["line_idx"], item["text"], bool(item["done"]),
                                      item["section"])
        except StaleItem:
            flash(t("✗ Not changed: the item was changed in the meantime"), 2.5)
            return
        except OSError:
            change = None
        if change:
            ui["undo_stack"].append(change + (item["section"],))
            note_activity(path)
            flash(t("↺ Open again") if item["done"] else t("✓ Checked (u = undo)"), 2.5)
        else:
            flash(t("✗ The file could not be changed"), 2.5)

    if kind == "eof":
        return True

    if kind == "mouse":
        button, x, y, action = value
        if button in (64, 65):  # the wheel moves the viewport, not the selection
            step = -WHEEL_ROWS if button == 64 else WHEEL_ROWS
            ui.update(scroll_offset=clamp_scroll(state["scroll_offset"] + step, state["max_scroll"]), dirty=True)
            manual()
        elif button == 0 and action == "M":
            rel_x = x - 2
            if rel_x >= 0:
                stride = state["colw"] + state["gap"]
                ci, in_column = rel_x // stride, rel_x % stride
                clicked = None
                if ci < state["ncols"] and in_column < state["colw"]:
                    clicked = state["hit_map"].get((y, ci))  # the hit map knows screen lines, no offset needed
                selected_id = ui["selected_id"]
                if clicked is None:
                    if selected_id is not None:
                        select_item(None)
                elif selected_id == clicked or (selected_id is not None and 0 <= in_column <= 3):
                    # The second click on an item, or a click on the box column while something is selected.
                    toggle(items[clicked])
                else:
                    select_item(clicked)
                    manual()
        return False

    key = value
    selected_id = ui["selected_id"]
    if key in ("q", "Q", "\x03"):
        return True
    if key in ("r", "R"):
        ui["dirty"] = True
    elif key == "ESC":
        if selected_id is not None:
            select_item(None)
    elif key in ("j", "DOWN", "k", "UP"):
        if items:
            if key in ("j", "DOWN"):
                select_item(0 if selected_id is None else min(len(items) - 1, selected_id + 1))
            else:
                select_item(len(items) - 1 if selected_id is None else max(0, selected_id - 1))
            manual()
    elif key in ("PGUP", "PGDN"):
        offset, selected_id = page_scroll(state, selected_id, -1 if key == "PGUP" else 1)
        select_item(selected_id, reveal=False)
        ui["scroll_offset"] = offset
        manual()
    elif key in ("g", "HOME", "G", "END"):
        top = key in ("g", "HOME")
        # The beginning or end that was asked for wins over showing the selection: with columns of
        # unequal height the last item is at the top of the last column, the end of the board is lower.
        select_item((0 if top else len(items) - 1) if items else None, reveal=False)
        ui["scroll_offset"] = 0 if top else state["max_scroll"]
        manual()
    elif key in ("l", "RIGHT", "h", "LEFT"):
        if items:
            step = 1 if key in ("l", "RIGHT") else -1
            select_item(0 if selected_id is None else column_neighbor(state, selected_id, step))
            manual()
    elif key in (" ", "\r", "\n"):
        if selected_id is not None and 0 <= selected_id < len(items):
            toggle(items[selected_id])
    elif key in ("u", "U"):
        if ui["undo_stack"]:
            line_idx, old, new, section = ui["undo_stack"].pop()
            if restore_line_in_file(path, line_idx, old, new, section):
                note_activity(path)
                flash(t("↺ Undone"))
            else:
                flash(t("✗ Not undone: the line has changed since"), 2.5)
    elif key in ("x", "X"):
        ui.update(show_done=not ui["show_done"], reveal=selected_id is not None, dirty=True)
    elif key in ("e", "E"):
        status, detail = open_in_editor(path, handover=ui.get("handover"))
        if status in ("terminal", "background"):
            note_activity(path)
        if status == "background":
            flash(t("↗ Opened in the editor"))
        elif status == "none":
            flash(t("✗ No editor: set editor_command under [board] or $EDITOR"), 4.0)
        elif status == "error":
            flash(t("✗ Editor failed: {error}", error=detail), 4.0)
        ui["dirty"] = True
    return False


def _file_stamp(path):
    try:
        st = os.stat(path)
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def run_tui(path, env=None):
    """The live view of one board file in this terminal, until q or Ctrl-C."""
    if not _platform.IS_WINDOWS:
        return _run_tui(path, env)
    try:
        console = _win_console.ConsoleSession()
    except OSError:
        return _run_tui(path, env)   # input or output is redirected: drawn without keys, as on POSIX
    with console:
        return _run_tui(path, env, console)


def _run_tui(path, env=None, console=None):
    """run_tui. console is the entered ConsoleSession on Windows, None on POSIX or without a console."""
    env = os.environ if env is None else env
    posix = not _platform.IS_WINDOWS
    fd = sys.stdin.fileno() if posix else None
    tty_in = os.isatty(fd) if posix else console is not None
    saved = termios.tcgetattr(fd) if posix and tty_in else None
    resized = [True]
    inbuf = InputBuffer()

    def enter():
        if console:
            console.resume()
        elif tty_in:
            tty.setcbreak(fd)
        sys.stdout.write(ENTER_SCREEN)
        sys.stdout.flush()

    def leave():
        try:
            sys.stdout.write(LEAVE_SCREEN)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass  # the terminal is already gone
        if saved:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            except termios.error:
                pass
        if console:
            console.suspend()

    @contextlib.contextmanager
    def handover():
        """Gives the terminal to an editor: normal screen, no mouse reports, the old line settings."""
        report_board(ui["path"], env=env, editing=True)
        leave()
        try:
            yield
        finally:
            enter()
            inbuf.data = b""
            resized[0] = True
            report_board(ui["path"], env=env)

    def stop(*_):
        sys.exit(0)

    if posix:   # on Windows the console reports a resize and its end
        # A signal does not end a waiting select(): the wakeup pipe does, so a resize is drawn at once.
        wake_r, wake_w = os.pipe()
        for end in (wake_r, wake_w):
            os.set_blocking(end, False)
        old_wakeup = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
        signal.signal(signal.SIGWINCH, lambda *_: resized.__setitem__(0, True))
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGHUP, stop)

    prune_states(env)
    report_board(path, env=env)
    _, seen = poll_target(None, env)  # an older request is not meant for this board
    ui = new_ui(path, handover)
    state, last_stamp = None, None
    live_box, live_ui, live_next = {}, None, 0.0
    try:
        enter()
        while not (console and console.closed):
            now = time.time()
            if ui["flash_msg"] and now >= ui["flash_until"]:
                ui.update(flash_msg=None, dirty=True)
            reap()

            target, seen = poll_target(seen, env)
            if target and os.path.realpath(target) != os.path.realpath(ui["path"]):
                # --open-pane with another file (a new run in the same window): the same block shows
                # it at once, without a selection, from the top and with a fresh auto-follow.
                try:
                    ui = new_ui(ensure_file(target), handover)
                    last_stamp = None
                except OSError:
                    pass
            if target:
                report_board(ui["path"], env=env)

            if ui is not live_ui or now >= live_next:   # another file: its run is looked at at once
                live_ui, live_next = ui, now + LIVE_POLL_S
                refresh_live(ui, live_box, now)

            stamp = _file_stamp(ui["path"])
            if resized[0] or ui["dirty"] or stamp != last_stamp:
                resized[0] = False
                last_stamp = stamp
                state = repaint(ui)

            if not tty_in:
                time.sleep(1.0)
                continue
            if not inbuf.pending():  # buffered events first, only then wait again
                timeout = max(0.1, min(1.0, (ui["flash_until"] - now) if ui["flash_msg"] else 1.0,
                                       live_next - now))
                if console:
                    data, changed = console.read_bytes(timeout)
                    inbuf.feed(data)
                    resized[0] = resized[0] or changed
                    if not data:
                        continue
                else:
                    ready, _, _ = select.select([fd, wake_r], [], [], timeout)
                    if wake_r in ready:
                        try:
                            os.read(wake_r, 1024)
                        except OSError:
                            pass
                    if fd not in ready:
                        continue
            if handle_event(ui, state, read_key_or_mouse(console or fd, inbuf)):
                break
    except KeyboardInterrupt:
        pass
    finally:
        forget_board(env)
        leave()
        if posix:
            signal.set_wakeup_fd(old_wakeup)
            os.close(wake_r)
            os.close(wake_w)
    return 0


# ---------------------------------------------------------------------------
# The board block in Rex: which file a running board shows, and changing it without a second block
# ---------------------------------------------------------------------------

def own_block(env=None):
    env = os.environ if env is None else env
    return (env.get("REX_BLOCK") or "").strip()


def state_file(block_id, kind="json", env=None):
    """State file (kind "json") or control file (kind "target") of the board in a Rex block."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", block_id)
    return os.path.join(boards_dir(env), f"rex-{safe}.{kind}")


def read_state(path):
    try:
        with _platform.retry_sharing(open, path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_private(path, data):
    private_dir(os.path.dirname(path))
    runs.write_atomic(path, json.dumps(data), mode=0o600)


def report_board(path, env=None, editing=False):
    """The running board writes down which file it shows. --open-pane reads that instead of trusting
    the label of the block. editing=True: an editor has the terminal right now."""
    block = own_block(env)
    if not block:
        return
    data = {"pid": os.getpid(), "file": os.path.realpath(path), "block": block, "updated_at": time.time()}
    if editing:
        data["editing"] = True
    try:
        _write_private(state_file(block, "json", env), data)
    except OSError:
        pass


def forget_board(env=None):
    """Removes the state and control file of the own block when the board ends."""
    block = own_block(env)
    if block and read_state(state_file(block, "json", env)).get("pid") == os.getpid():
        for kind in ("json", "target"):
            try:
                os.unlink(state_file(block, kind, env))
            except OSError:
                pass


def prune_states(env=None):
    """Removes state and control files whose board no longer runs (a closed block ends it at once)."""
    folder = boards_dir(env)
    try:
        names = [name for name in os.listdir(folder) if name.startswith("rex-") and name.endswith(".json")]
    except OSError:
        return
    for name in names:
        path = os.path.join(folder, name)
        if not runs.pid_alive(read_state(path).get("pid")):
            for stale in (path, path[:-len(".json")] + ".target"):
                try:
                    os.unlink(stale)
                except OSError:
                    pass


def poll_target(seen, env=None):
    """Reads the control file of the own block. Returns (new target file or None, the mtime seen)."""
    block = own_block(env)
    if not block:
        return None, seen
    path = state_file(block, "target", env)
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return None, seen
    if mtime == seen:
        return None, seen
    target = read_state(path).get("file")
    return (target if isinstance(target, str) and target else None), mtime


def board_shows(block_id, env=None):
    """The real path of the file a living board in this block shows according to its state file, or None."""
    state = read_state(state_file(block_id, "json", env))
    return _live_board_file(state)


def _live_board_file(state):
    if not isinstance(state.get("file"), str) or not runs.pid_alive(state.get("pid")):
        return None
    return os.path.realpath(state["file"])


def switch_timeout(env=None):
    env = os.environ if env is None else env
    try:
        return max(0.0, float(env.get("AH01_BOARD_SWITCH_TIMEOUT") or SWITCH_TIMEOUT_S))
    except ValueError:
        return SWITCH_TIMEOUT_S


def request_switch(block_id, target_file, env=None, sleep=time.sleep, now=time.time):
    """Asks the running board through its control file to show another file. True once it confirms."""
    target = os.path.realpath(target_file)
    try:
        _write_private(state_file(block_id, "target", env), {"file": target, "requested_at": now()})
    except OSError:
        return False
    deadline = now() + switch_timeout(env)
    while True:
        if board_shows(block_id, env) == target:
            return True
        if now() >= deadline:
            return False
        sleep(0.1)


def board_file_from_command(cmd):
    """What a command line says about a live board: the file named after `ah01 --board` as it was
    typed, "" if it names none, and None if the command line is not a live board at all (another
    program, or one of the short commands such as `ah01 --board list`)."""
    return viewer_file_from_command(cmd, "--board", CLI_WORDS)


def viewer_file_from_command(cmd, option, subcommands):
    """Return the optional path from a long-running ah01 viewer, excluding its CLI subcommands."""
    if _platform.IS_WINDOWS:
        return _viewer_file_from_windows_command(cmd, option, subcommands)
    # ps prints flattened argv. Consume the launcher and options, leaving the file (including spaces) intact.
    env = r"(?:(?:\S*/)?env\s+(?:[A-Za-z_]\w*=\S*\s+)*)?"
    python = r"(?:\S*/)?(?i:python)(?:\d+(?:\.\d+)*)?\s+(?:-[bBdEIOPqRsSuvx]+\s+)*"
    script = r"(?:\S*/)?ah01(?:/__main__\.py)?"
    launcher = rf"(?:{python}(?:-m\s+ah01|{script})|{script})"
    language = r"(?:\s+--lang(?:=|\s+)\S+)*"
    match = re.match(rf"^\s*{env}{launcher}{language}\s+{re.escape(option)}(?=\s|$)", cmd or "")
    if not match:
        return None
    rest = cmd[match.end():].strip()
    if not rest:
        return ""
    if rest.split()[0] in subcommands or rest.startswith("-"):
        return None
    return os.path.expanduser(rest)


def _viewer_file_from_windows_command(cmd, option, subcommands):
    """viewer_file_from_command for a Windows command line, where the arguments are quoted: ah01.exe itself or
    python.exe with the launcher, -m ah01 or ah01\\__main__.py."""
    args = _win_console.split_cmdline(cmd or "")

    def is_script(arg):
        return _program_name(arg) == "ah01" or arg.replace("\\", "/").lower().endswith("ah01/__main__.py")

    if args and _program_name(args[0]) == "env":
        args = args[1:]
        while args and re.match(r"[A-Za-z_]\w*=", args[0]):
            args = args[1:]
    if args and re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", _program_name(args[0])):
        args = args[1:]
        while args and re.fullmatch(r"-[bBdEIOPqRsSuvx]+", args[0]):
            args = args[1:]
        if args[:1] == ["-m"]:
            args = args[1:] if args[1:2] == ["ah01"] else []
    if not args or not is_script(args[0]):
        return None
    args = args[1:]
    while args and (args[0] == "--lang" or args[0].startswith("--lang=")):
        args = args[2 if args[0] == "--lang" else 1:]
    if args[:1] != [option]:
        return None
    rest = args[1:]
    if rest and (rest[0] in subcommands or rest[0].startswith("-")):
        return None
    return os.path.expanduser(" ".join(rest))


def _board_argument(pid, run):
    if _platform.IS_WINDOWS:
        return board_file_from_command(_win_console.process_cmdline(pid))
    try:
        result = run(["ps", "-ww", "-o", "args=", "-p", str(int(pid))], capture_output=True, text=True, timeout=2.0)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None
    return board_file_from_command(result.stdout) if result.returncode == 0 else None


def file_from_process(pid, run=subprocess.run):
    named = _board_argument(pid, run)
    # A relative path belongs to the working directory of that process, which is not known here.
    return os.path.realpath(named) if named and os.path.isabs(named) else None


def board_program(host, ctx, block_id, run=subprocess.run):
    """(does ah01 run in the foreground of the block?, its pid). The first value is None if Rex
    could not be asked."""
    try:
        foreground = host.block_call(ctx, block_id, "process").get("foreground") or {}
    except core.HostError:
        return None, None
    if not isinstance(foreground, dict):
        return None, None
    script = str(foreground.get("script") or "").replace(os.sep, "/")
    names = {_program_name(str(foreground.get(key) or ""))
             for key in ("script", "name", "argv0", "invoked_path")}
    pid = foreground.get("pid")
    recognised = "ah01" in names or script.endswith("ah01/__main__.py")
    return recognised or (pid is not None and _board_argument(pid, run) is not None), pid


def _close_quietly(host, ctx, block_id):
    try:
        host.close(ctx, block_id)
        return True
    except core.HostError:
        return False


def _new_block(host, args, command):
    """Runs `rex split` for a board block. Returns the new block ids, raises HostError without one."""
    answer = host.rex_json(args, command, timeout=5.0)
    ids = answer.get("block_ids") if isinstance(answer, dict) else None
    if not isinstance(ids, list) or not ids:
        raise core.HostError(t("rex split for the board returned no block id."))
    return ids


def open_or_toggle_pane_rex(toggle=False, explicit_file=None, launcher=None, host=None, env=None, ctx=None,
                            err=None, create=True):
    """Opens the board block of the current Rex window, points it at the right file, or closes it.

    There is at most one board block per window (a block labelled "board"); further ones are closed.
    toggle=True closes an existing board. toggle=False leaves a board alone that already shows the
    file, asks a board that shows another file to change it, and replaces in place whatever else
    sits in the block (a dead or orphaned board, another program). Without a board block a new one
    is opened at the top right with a quarter of the height, without taking the focus; with
    create=False nothing is opened then (a board the user closed stays closed).
    Returns the exit code: 0, or 1 with a message on `err`."""
    env = os.environ if env is None else env
    err = sys.stderr if err is None else err
    host = host or host_rex.RexHost(env=env)
    run, sleep, now = (getattr(host, "_run", subprocess.run), getattr(host, "_sleep", time.sleep),
                       getattr(host, "_now", time.time))

    def fail(message):
        print(message, file=err)
        return 1

    try:
        if ctx is None:
            # Rex sets both variables in every block. Outside of a block Rex is not asked at all: the
            # question alone could start a server that is not running.
            if not (env.get("REX_SESSION") or "").strip() and not (env.get("REX_BLOCK") or "").strip():
                return fail(t("No active Rex window found. Open the board here with: ah01 --board"))
            ctx = host.context()
        if not ctx.get("session_id") or not ctx.get("window_id"):
            return fail(t("No active Rex window found. Open the board here with: ah01 --board"))
        win = host.window(ctx)
    except core.HostError as exc:
        return fail(t("The Rex window could not be read ({error}).", error=exc))
    blocks = [block for block in host.blocks_of(win) if isinstance(block, dict) and block.get("block_id")]
    session_id = ctx["session_id"]
    existing = [block["block_id"] for block in blocks
                if (block.get("label") or "").strip().lower() in core.BOARD_LABELS]
    for extra in existing[1:]:
        _close_quietly(host, ctx, extra)
    if existing and toggle:
        try:
            host.close(ctx, existing[0])
        except core.HostError as exc:
            return fail(t("The board block {block} could not be closed ({error}).", block=existing[0], error=exc))
        return 0
    if not existing and not create:
        return 0

    try:
        target = resolve_path(explicit_file, create=True, env=env, host=host, ctx=ctx)
    except OSError as exc:
        return fail(t("The board file cannot be created ({error}).", error=exc.strerror or exc))
    command = [launcher or core.launcher_path(), "--board", target]
    try:
        if existing:
            block = existing[0]
            if block == ctx.get("block_id"):
                return fail(t("This block itself carries the board label. Start the board in it with: "
                              "ah01 --board"))
            # The label alone proves nothing: look at the program and at the file it shows.
            wanted = os.path.realpath(target)
            state = read_state(state_file(block, "json", env))
            shows = _live_board_file(state)
            if shows and state.get("editing"):
                # The board has given its terminal to an editor: the editor is in the foreground now
                # and the board cannot answer. The block is never replaced under an open editor.
                if shows == wanted:
                    return 0
                return fail(t("The board in {block} has an editor open. Close the editor, then try again.",
                              block=block))
            running, pid = board_program(host, ctx, block, run)
            trusted = running is not False or (pid is not None and state.get("pid") == pid)
            if trusted and shows == wanted:
                return 0  # the board already runs on exactly this file
            if trusted and shows and request_switch(block, target, env, sleep=sleep, now=now):
                return 0  # the same board now shows the new file
            if running and not shows and file_from_process(pid, run) == wanted:
                return 0  # a board without a state file, on the same file according to its command line
            # An orphaned shell, another program or a board that did not change its file: replace it
            # at the same place.
            new = _new_block(host, ["split", "-s", session_id, "-b", block, "--split=above", "--focus=false",
                                    "--label", PANE_LABEL], command)
            try:
                host.close(ctx, block)
            except core.HostError as exc:
                # The old block could not be closed: take the replacement away again, no silent
                # second board.
                if new[0] != block:
                    _close_quietly(host, ctx, new[0])
                return fail(t("The board block {block} could not be replaced ({error}).", block=block, error=exc))
            return 0

        # The same layout plan as for a new worker: the conductor stays on the left with 65 %, the
        # board goes to the top right and gets about a quarter of that column.
        own = ctx.get("block_id")
        labels = {block["block_id"]: block.get("label") for block in blocks}
        conductor = own if core.is_conductor_label(labels.get(own), env=env) else next(
            (block_id for block_id, label in labels.items() if core.is_conductor_label(label, env=env)), None)
        conductor = conductor or own or win.get("focused_block_id") or next(iter(labels), None)
        if not conductor:
            return fail(t("The Rex window has no block to put the board next to."))
        plan = core.plan_split(host.rects_of(win), conductor, what="board")
        _new_block(host, ["split", "-s", session_id, "-b", plan["anchor"], f"--split={plan['direction']}",
                          "--ratio", host_rex.ratio_cli(plan["new_share"]), "--focus=false",
                          "--label", PANE_LABEL], command)
        return 0
    except core.HostError as exc:
        return fail(t("The board block could not be opened ({error}).", error=exc))


# ---------------------------------------------------------------------------
# Command line: ah01 --board ...
# ---------------------------------------------------------------------------

CLI_WORDS = frozenset({"--open-pane", "--toggle-pane", "--path", "path", "--print", "list", "ls", "add", "check",
                       "done", "uncheck", "reopen", "edit", "--edit", "-h", "--help", "help"})


def help_text():
    return t("""Usage: ah01 --board [FILE]                       the live board in this terminal
       ah01 --board --open-pane [FILE]           open the board block of this Rex window, or point it
                                                 at FILE (safe to repeat)
       ah01 --board --toggle-pane [FILE]         show or hide the board block of this Rex window
       ah01 --board --path [FILE]                print the path of the board file
       ah01 --board list [FILE]                  print the open items as Markdown (also: --print, ls)
       ah01 --board add [-s SECTION] TEXT...     add an open item: - [ ] TEXT
       ah01 --board check QUERY...               tick off the first open item that contains QUERY
                                                 (also: done)
       ah01 --board uncheck QUERY...             reopen the first done item that contains QUERY
                                                 (also: reopen)
       ah01 --board edit [FILE]                  open the file in your Markdown editor
       ah01 --board --help

add, check and uncheck take -f FILE (or --file FILE) before the text to name the file.

The board is a Markdown file: `## Section`, `- [ ] open`, `- [x] done`, `- [?] question for the user`.
Sections named `## Today` or `Urgent` (`## Heute`/`Dringend`) are highlighted. Done items are hidden
until you press x. The view follows open items marked with ⟳. These items appear in yellow, while
[?] questions stay red and done items get a green tick. A legend in the header names the marks.
In the board of a run, a worker shows one live line under its item: what it does right now, for how
long, how full its context is, and a step bar where the client keeps a real step list. Workers that no
item names are listed under LIVE. The header shows how long the run has been up and how long it was
active (in days, hours and minutes; gaps over 5 minutes such as breaks and nights don't count).

Which file: FILE, otherwise $AH01_BOARD_FILE, otherwise the board of the run in this window, otherwise
board.md, BOARD.md, TODO.md or offen.md in the working directory, otherwise boards/default.md in the
state directory.

Keys in the board:
  j k or ↓ ↑        select an item (the view moves along)
  h l or ← →        change the column
  Space or Enter    tick the selected item off ([ ] or [?] -> [x]); again to reopen it
  u                 undo the last tick
  x                 show or hide done items
  e                 open the file in the Markdown editor: editor_command under [board] in config.toml,
                    otherwise $VISUAL or $EDITOR, otherwise the system's default program
  PgUp PgDn         scroll by a page         g or Home, G or End   to the top, to the end
  Mouse             wheel scrolls, a click selects, a second click (or one on the box) ticks off
  Esc               clear the selection      r   reload      q or Ctrl-C   quit
""")


def print_summary(path, out=None, err=None):
    """`list`: the visible items as Markdown. Exit code 1 if the file cannot be read."""
    out = sys.stdout if out is None else out
    entries, _, _ = parse(path)
    if entries and entries[0][0] == "error":
        print(entries[0][1], file=sys.stderr if err is None else err)
        return 1
    print(f"# Board ({path})", file=out)
    for entry in entries:
        if entry[0] == "head":
            print(f"\n## {entry[1]}", file=out)
        elif entry[0] == "item":
            item = entry[1]
            mark = "x" if item["done"] else "?" if item["question"] else " "
            print(f"{'  ' * item['level']}- [{mark}] {item['text']}", file=out)
    return 0


def match_and_set(path, query, done=True, out=None, err=None):
    """`check` and `uncheck`: switches the first item whose text contains the query. The board is read
    and changed under its lock, so the item is chosen in the file as it is right now."""
    out = sys.stdout if out is None else out
    needle = query.strip().lower()
    with locked(path):
        _, items, _ = parse(path, show_done=True)
        for item in items:
            if item["done"] != done and needle in item["text"].lower():
                try:
                    changed = _switch_item(path, item["line_idx"], item["text"], not done, item["section"])
                except StaleItem:
                    changed = None
                if not changed:
                    break
                print((t("✓ checked [x]: {text}", text=item["text"]) if done
                       else t("✓ reopened [ ]: {text}", text=item["text"])), file=out)
                note_activity(path)
                return 0
    print(t("No matching item for {query!r} in {path}.", query=query, path=path),
          file=sys.stderr if err is None else err)
    return 1


def _one_file(args, usage):
    """At most one FILE argument after a command."""
    for arg in args:
        if arg == "--":
            break
        if arg in ("-h", "--help"):
            raise BoardHelp
    if len(args) > 1 or (args and args[0].startswith("-")):
        raise BoardUsage(t("Usage: {usage}", usage=usage))
    return args[0] if args else None


def _text_options(args, usage, with_section=False):
    """Options in front of the text of add, check and uncheck. Returns (file, section, text).

    The section of `add` may also follow the text (`add "Text" -s Section`), unless a `--` says that
    everything after it is text."""
    file, section, i, literal = None, None, 0, False
    while i < len(args):
        arg = args[i]
        name, sep, value = arg.partition("=")
        if arg == "--":
            i, literal = i + 1, True
            break
        if arg in ("-h", "--help"):
            raise BoardHelp
        if name in ("-f", "--file") or (with_section and name in ("-s", "--section")):
            if not sep:
                if i + 1 >= len(args):
                    raise BoardUsage(t("Usage: {usage}", usage=usage))
                value, i = args[i + 1], i + 1
            if name in ("-f", "--file"):
                file = value
            else:
                section = value
            i += 1
        else:
            break
    words = args[i:]
    if with_section and section is None and not literal and len(words) >= 3 and words[-2] in ("-s", "--section"):
        section, words = words[-1], words[:-2]
    text = " ".join(words).strip()
    if not text:
        raise BoardUsage(t("Usage: {usage}", usage=usage))
    return file, section, text


def main(argv=None):
    """`ah01 --board ...`: argv is everything after --board."""
    args = list(argv or [])
    first, rest = (args[0] if args else ""), args[1:]
    try:
        if first in ("-h", "--help", "help"):
            print(help_text(), end="")
            return 0
        if first in ("--open-pane", "--toggle-pane"):
            return open_or_toggle_pane_rex(toggle=first == "--toggle-pane",
                                           explicit_file=_one_file(rest, f"ah01 --board {first} [FILE]"))
        if first in ("--path", "path"):
            print(resolve_path(_one_file(rest, "ah01 --board --path [FILE]")))
            return 0
        if first in ("--print", "list", "ls"):
            return print_summary(resolve_path(_one_file(rest, "ah01 --board list [FILE]")))
        if first == "add":
            file, section, text = _text_options(rest, "ah01 --board add [-f FILE] [-s SECTION] TEXT...", True)
            path = resolve_path(file, create=True)
            if not add_item_to_file(path, text, section):
                print(t("✗ The file could not be changed"), file=sys.stderr)
                return 1
            print(t("✓ Added to {path}: - [ ] {text}", path=path, text=" ".join(text.split())))
            note_activity(path)
            return 0
        if first in ("check", "done", "uncheck", "reopen"):
            file, _, query = _text_options(rest, f"ah01 --board {first} [-f FILE] QUERY...")
            return match_and_set(resolve_path(file), query, done=first in ("check", "done"))
        if first in ("edit", "--edit"):
            path = resolve_path(_one_file(rest, "ah01 --board edit [FILE]"), create=True)
            status, detail = open_in_editor(path)
            if status in ("terminal", "background"):
                note_activity(path)
            if status == "none":
                print(t("✗ No editor: set editor_command under [board] or $EDITOR"), file=sys.stderr)
            elif status == "error":
                print(t("✗ Editor failed: {error}", error=detail), file=sys.stderr)
            return 0 if status in ("terminal", "background") else 1
        if first.startswith("-"):
            raise BoardUsage(t("Unknown option {option}. Help: ah01 --board --help", option=first))
        path = resolve_path(_one_file(args, "ah01 --board [FILE]"), create=True)
    except BoardHelp:
        print(help_text(), end="")
        return 0
    except BoardUsage as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except OSError as exc:
        print(t("Error: {message}", message=exc), file=sys.stderr)
        return 1
    return run_tui(path)
