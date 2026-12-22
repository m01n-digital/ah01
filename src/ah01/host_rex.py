"""Rex adapter: every call to the Rex CLI, the status collector of the conductor and the pane layout.

RexHost      one-shot queries and actions (context, list, spawn, prompt, close, ...)
RexCollector the one status collector per conductor, fed by `rex events`
RexStatus    keeps the label of the conductor block and the tab names up to date

A failed query is always an error (HostError or agent_status "error"). It is never reported as an
empty result and never as "idle".
"""
import contextlib
import hashlib
import itertools
import json
import ntpath
import os
import re
import signal
import subprocess
import threading
import time

from . import _platform, agents, config, core, protocol, runs
from .i18n import language, t

WORKING_GRACE_S = 3.0   # for this long after spawn or prompt a working record without spinner still counts as working
CODEX_SPAWN_GRACE_S = 15.0   # a fresh Codex spawn (app-server, hook, banner) shows the composer long before the first spinner
CODEX_FRAME_ONLY = re.compile(r"^[\s\u2500-\u257f\-=_|+]*$")  # blank or border line, no content
CODEX_COMPOSER = re.compile(r"^\s*›(?!\s*\d+[.)]\s)")  # input line, not the menu option "› 1. Yes"
AGY_WORKING = re.compile(r"^\s*esc to cancel\b(?!.*\benter\b)", re.I)  # agy's working footer, not a dialog footer
NO_AUTOSTART = "--autostart=false"  # global rex option: answer from a running server or fail, never start one
DIRECTIONS = {"down": "below", "up": "above", "right": "right", "left": "left", "below": "below", "above": "above"}
SNAPSHOT_NAME = "rex-status-snapshot.json"  # state of the collector in the runtime directory, for --watch
SNAPSHOT_FRESH_S = 2.5         # for this long --watch reads the collector's state instead of querying itself
COLLECTOR_INTERVAL_S = 1.0
RECONCILE_S = 12.0             # sparse safety reconcile while the event stream is running
RECONCILE_WITHOUT_STREAM_S = 3.0  # without a stream: query everything regularly
CAPTURE_INTERVAL_S = 2.0       # read the scrollback of an active block at most this often
STREAM_PAUSE_S = (1.0, 2.0, 5.0, 10.0)  # waiting times before reconnecting the event stream
# After an unclear answer to `rex split` or `rex window new`: how often the session is looked at for the
# new block, half a second apart. The worker launcher in it needs a moment to report in the registry.
FIND_NEW_BLOCK_POLLS = 12
PROMPT_CHECK_LINES = 60        # screen lines read before a prompt to find unsent text in the target's input field
# Session events that change neither windows nor blocks nor layout.
EVENTS_WITHOUT_STRUCTURE = ("client_connected", "client_disconnected", "block_owner_changed")


def active_conductor(ctx):
    return (runs.read_manifest(ctx.get("bus_dir")) or {}).get("conductor_block_id")


def previous_conductor(ctx):
    if ctx.get("bus_dir"):
        return core.load_state(core.runtime(ctx["bus_dir"], "previous-conductor.json")).get("conductor_block_id")
    return None


WINDOWS_SHELL = re.compile(r"pwsh|powershell|cmd|windowsterminal|windows powershell", re.I)


def automatic_tab(label, previous):
    if _platform.IS_WINDOWS and WINDOWS_SHELL.fullmatch(_platform.strip_exe(ntpath.basename(label.strip()))):
        return True
    return (not label.strip() or label == previous or label.strip().lower() in runs.GENERIC_TOPICS
            or re.fullmatch(r"window(?:\s+(?:\d+|[0-9a-f]{8}))?|shell|zsh|bash|fish", label.strip(), re.I))


def last_tab_name(bus_dir, role):
    if bus_dir:
        data = runs.read_regular(core.runtime(bus_dir, f"rex-{role}-tab.txt"), 4096)
        if data:
            return data.decode("utf-8", errors="replace")
    return ""


def remember_tab(bus_dir, role, name):
    if bus_dir and not core.dry_run() and os.path.isdir(bus_dir) and core.run_open(bus_dir):
        try:
            runs.write_atomic(core.runtime(bus_dir, f"rex-{role}-tab.txt"), name)
        except OSError:
            pass  # a label bookkeeping failure must not interrupt a successful worker spawn


def conductor_topic(bus_dir, current, folder=None):
    if current and not automatic_tab(current, last_tab_name(bus_dir, "conductor")):
        return current
    return RexStatus.topic(bus_dir, folder)



def rex_argv(args, command=(), json_output=False):
    """Builds a Rex call. Our own options always come before the separator `--`, never after the command.

    args     subcommand and options for Rex
    command  the command Rex starts in the new block (put unchanged after `--`)

    The program stays the plain name "rex", also on Windows: autostart, dry runs and messages rely on it.
    Its path is looked up at the start itself (run_program, popen_program)."""
    argv = ["rex", *args]
    if json_output:
        argv.append("--json")
    if command:
        argv += ["--", *command]
    return argv


def run_program(argv, **kwargs):
    """subprocess.run, on Windows never with a program from the current directory (program_argv)."""
    return subprocess.run(_platform.program_argv(argv), **kwargs)


def popen_program(argv, **kwargs):
    return subprocess.Popen(_platform.program_argv(argv), **kwargs)


def pid_alive(pid):
    """_platform.pid_alive, but a value that is no process id proves nothing: it counts as alive."""
    try:
        pid = int(pid)
    except (TypeError, ValueError, OverflowError):
        return True
    return _platform.pid_alive(pid)


# Pi's working line: a rule with a Braille spinner, "── ⠋ Working ────". It has no "(" after the word.
PI_WORKING = re.compile(r"[─━]\s*[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]\s+Working\b")


def tail_working(tail):
    text = "\n".join(tail)
    low = text.lower()
    return ("Working (" in text or "esc to interrupt" in low or "percolating" in low
            or PI_WORKING.search(text) is not None)


def codex_idle(tail):
    """Visible Codex screen without a running turn: input line present, no spinner, no open question."""
    if tail_working(tail):
        return False
    start = max(0, len(tail) - 12)
    composer = [i for i in range(start, len(tail)) if CODEX_COMPOSER.match(tail[i])]
    if not composer:
        return False
    # A bare composer (cold start, flat pane) proves no finished turn: some real output must stand above it.
    if not any(CODEX_FRAME_ONLY.match(line) is None for line in tail[:composer[-1]]):
        return False
    return core.find_question(tail)[0] is None


def ratio_cli(new_share):
    """Rex CLI `rex split --ratio PCT`: percentage of the NEW block, 1 to 99."""
    return str(max(1, min(99, int(round(new_share * 100)))))


def ratio_api(direction, rear_share):
    """Rex API `ratio` (session.new_split, session.resize_pane): share of the `before` part, 0 to 1.

    The core always names the share of the rear part (new or lower block). For a block on the right or
    below (side=after) `before` is the old block, on the left or above (side=before) the new one."""
    value = rear_share if direction in ("left", "above") else 1 - rear_share
    return min(0.99, max(0.01, round(value, 4)))


def working_visible(tail, echo=""):
    """Visible working indicator of a running turn: like tail_working, plus agy's footer "esc to cancel".

    Lines that only show the text just sent (echo in the input line) do not count: a task that itself
    contains "esc to interrupt" is no evidence of a running turn."""
    source = " ".join(echo.split())
    lines = []
    for line in tail:
        core_text = " ".join(re.sub(r"^[\s│┃|║╎>❯›»]+|[\s│┃|║╎]+$", "", line).split())
        if not (source and core_text and core_text in source):
            lines.append(line)
    return tail_working(lines) or any(AGY_WORKING.match(line) for line in lines[-4:])


COMPOSER_PLACEHOLDERS = ("Ask Codex to do anything", "Type your message", "Type your message...",
                         "Try \"fix lint errors\"")
# agy (Antigravity CLI 1.5.x) shows the mode as grey placeholder text in an empty input field.
AGY_MODE_PLACEHOLDERS = (
    "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)",
    "Plan mode: research & plan only (shift+tab to cycle)",
    "Accept-edits mode: file edits auto-approved (shift+tab to cycle)",
    "Best-of-N mode: parallel arms, /model to pick models (shift+tab to cycle)",
)
AGY_MODE_GENERIC = re.compile(r"[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)* mode: [^()]{3,80} \(shift\+tab to cycle\)")
AGY_HINT_REST = "shift+tab to cycle)"
# Claude Code fills an empty input field with a grey example that changes ("Try \"fix lint errors\"").
CLAUDE_TRY_PLACEHOLDER = re.compile(r'Try "[^"\n]{1,120}"')
FRAME_LINE = re.compile(r"^[─━╭╮┌┐┬╰╯└┘┴]+$")
# A cut-off placeholder ("...") only counts from this many characters: "Auto mode: ..." stays input.
PLACEHOLDER_MIN_PREFIX = 20
PLACEHOLDER_MAX_LINES = 6


def _frame_line(line):
    return FRAME_LINE.match(line.strip().strip("│┃║╎").strip()) is not None


def _unwrapped(lines):
    """Every text a terminal may have wrapped into these lines: a line break splits a word ("") or sits
    on a word boundary (" "), but never changes the blanks within a visible line."""
    for seps in itertools.product(("", " "), repeat=len(lines) - 1):
        yield "".join(line + sep for line, sep in zip(lines, seps)) + lines[-1]


def empty_placeholder(value):
    """True if the input text is exactly a known placeholder of an empty field, never real input.

    A narrow terminal wraps placeholders softly (even in the middle of a word) or cuts them off on the
    right with an ellipsis. Anything else (extra lines, other text, a missing blank) counts as typed input."""
    if value in COMPOSER_PLACEHOLDERS or CLAUDE_TRY_PLACEHOLDER.fullmatch(value):
        return True
    lines = [line.strip() for line in value.split("\n")]
    if not 1 <= len(lines) <= PLACEHOLDER_MAX_LINES or not all(lines):
        return False
    known = COMPOSER_PLACEHOLDERS + AGY_MODE_PLACEHOLDERS
    for text in _unwrapped(lines):
        if text in known or AGY_MODE_GENERIC.fullmatch(text):
            return True
        for mark in ("…", "..."):
            if text.endswith(mark):
                prefix = text[:-len(mark)]
                if len(prefix) >= PLACEHOLDER_MIN_PREFIX and any(item.startswith(prefix) for item in known):
                    return True
    return False


def composer_input(tail):
    """The last composer including multi-line text and the visible queue. None means: no composer found."""
    parts = _composer_parts(tail)
    if parts is None:
        return None
    value, queue = parts
    return ([value] if value else []) + (["\n".join(queue)] if queue else [])


def composer_text(tail):
    """Only the unsent text in the input field of the last composer, without the queue: "" for an empty
    field or a known placeholder, None if no composer is recognisable."""
    parts = _composer_parts(tail)
    return None if parts is None else parts[0]


class ComposerBusyError(core.HostError):
    """The target's input field already holds unsent text (someone is typing there): a prompt was neither
    pasted nor submitted. pending_input is the text found there."""

    def __init__(self, block_id, pending_input):
        self.block_id = block_id
        self.pending_input = pending_input
        excerpt = " ".join(pending_input.split())
        excerpt = excerpt if len(excerpt) <= 80 else excerpt[:79] + "…"
        super().__init__(t("Not sent: the input field of {block} already holds unsent text ({excerpt}). "
                           "Read the pane first; send anyway only with force.", block=block_id, excerpt=excerpt))


_PROMPT_LINE = re.compile(r"^[\s│┃|║╎]*[›❯>]\s?(.*?)[│┃║╎]*$")
_NUMBERED_PROMPT = re.compile(r"^[\s│┃|║╎]*[›❯>]\s*\d+[.)]\s")
# The key hints a selection menu shows below its options and an input field never does.
_MENU_HINT = re.compile(r"enter to (?:select|confirm|choose)|esc to (?:cancel|go back|exit|close)|↑\s*/?\s*↓"
                        r"|arrow keys|to navigate", re.I)
# The form of a menu's hint line: nothing but key hints ("Enter to select · ↑/↓ to navigate · Esc to
# cancel", "Press enter to confirm or esc to cancel"). Each part names one key and what it does; a line of
# typed text that merely quotes such a hint ("2. Bitte „Esc to cancel“ übersetzen") has other words.
_HINT_SEPARATOR = re.compile(r"\s*(?:[·•|,;]|\s{2,}|\bor\b|\band\b)\s*", re.I)
_HINT_KEY = r"(?:enter|return|esc|tab|space|shift\+tab|ctrl\+\w+|arrow keys|[↑↓←→](?:\s*/?\s*[↑↓←→])*|\([a-z0-9]\))"
_HINT_PART = re.compile(rf"(?:press\s+|use\s+)?{_HINT_KEY}(?:(?:\s*/\s*|\s+){_HINT_KEY})*(?:\s+to\s+\w+(?:\s+\w+)?)?",
                        re.I)


def _menu_hint_line(line):
    """True if the whole line (frame bars aside) is a menu's hint line: only key hints, at least one of
    them a hint no input field shows (_MENU_HINT)."""
    clean = line.strip().strip("│┃║╎").strip()
    if not clean or not _MENU_HINT.search(clean):
        return False
    parts = [part for part in _HINT_SEPARATOR.split(clean) if part]
    return bool(parts) and all(_HINT_PART.fullmatch(part) for part in parts)


def _menu_option(tail, i):
    """True if tail[i], a cursor line with a numbered item ("❯ 1. Yes", "› 2) No"), is the cursor of a
    selection menu, not a numbered draft in the input field.

    Only an unmistakable input frame keeps such a line as input: a frame line right above it, a closing
    frame line below, and no hint line of a menu where a menu shows it: as the last line inside the frame
    or in the two lines after the closing frame. A hint counts only by position and form (_menu_hint_line):
    the cursor line and the other lines of a multi-line draft may quote "Esc to cancel" or mention arrow
    keys and stay typed text. Everything else stays a menu option as before, so a dialog never counts as
    typed text."""
    if not _NUMBERED_PROMPT.match(tail[i]):
        return False
    if i == 0 or not _frame_line(tail[i - 1]):
        return True
    closing = next((n for n in range(i + 1, len(tail)) if _frame_line(tail[n])), None)
    if closing is None:
        return True
    inside = [line for line in tail[i + 1:closing] if line.strip().strip("│┃║╎").strip()]
    footer = inside[-1:] + tail[closing + 1:closing + 3]
    return any(_menu_hint_line(line) for line in footer)


def _composer_parts(tail):
    """(value, queue lines) of the last composer, or None if no composer is found."""
    prompt = _PROMPT_LINE
    indices = [i for i, line in enumerate(tail) if prompt.match(line) and not _menu_option(tail, i)]
    if not indices:
        return None
    i = indices[-1]
    # A framed composer (frame line, input, frame line) holds everything up to its closing frame as input,
    # even further lines starting with ">" or mentioning "shift+tab". Start at its first prompt line.
    frames = [n for n in range(i) if _frame_line(tail[n])]
    framed = bool(frames) and any(_frame_line(line) for line in tail[i + 1:])
    start = i
    if framed:
        first = next((n for n in indices if n > frames[-1]), i)
        if first == frames[-1] + 1:
            start = first
        else:
            framed = False
    text = [prompt.match(tail[start]).group(1).rstrip()]
    for line in tail[start + 1:]:
        clean = line.strip().strip("│┃║╎").strip()
        if _frame_line(line) or clean.startswith("Press up to edit queued messages"):
            break
        if not framed:
            # A narrow terminal can wrap agy's "(shift+tab to cycle)" right behind the "(" and over several
            # lines, or cut it off with an ellipsis: that is still the placeholder, no footer.
            core = clean.rstrip("…").removesuffix("...") if text[-1].rstrip().endswith("(") else ""
            hint = bool(core) and (AGY_HINT_REST.startswith(core) or core.startswith(AGY_HINT_REST))
            if not hint and (re.match(r"(?:\d+\s*%\s+context (?:left|used)|\? for shortcuts|shift\+tab|esc to |ctrl\+"
                                      r"|Ctx Used:\s*\d|←\s+for agents(?:\s*·|\s|$))", clean, re.I)
                             or re.match(r"(?:gpt-\d|claude-|gemini \d"
                                         r"|(?:o\d[\w.-]*|codex-[\w.-]+)\b.*\s·\s)", clean, re.I)
                             # agy footer of a name without digit ("Gemini Helium · high", "auto · Gemini
                             # Helium · high", "Gemini Helium (high)"): the effort level closes the line.
                             or re.match(r"(?:[\w-]+\s+·\s+)?gemini\s+[\w.-]+(?:\s+[\w.-]+){0,3}"
                                         r"(?:\s+·\s+|\s+\()(?:low|medium|high|xhigh|max)\)?$", clean, re.I)):
                break
        text.append(line.rstrip().strip("│┃║╎"))
    value = "\n".join(text).strip()
    # Known empty input field of Codex, Claude Code or agy; any other text counts as unsent.
    if empty_placeholder(value):
        value = ""
    queue = []
    region = tail[max(0, start - 12):start]
    for n, line in enumerate(region):
        marker = re.search(r"alt\+m to send immediately|\b(?:queued|pending message|eingereiht|warteschlange)\b",
                           line, re.I)
        bullet = re.match(r"^\s*▸\s+", line)
        # agy and Codex reuse the queue bullet for completed work summaries.
        if bullet and not marker:
            summary = line[bullet.end():].strip()
            duration = r"(?:\s+\d+(?:\.\d+)?(?:ms|[smh]))+"
            if (re.match(r"Thought for" + duration + r"\s*(?:$|[,(])", summary, re.I)
                    or re.fullmatch(r"Worked for" + duration + r"(?:\s+•\s+.+|[,(].*)?", summary)):
                continue
        if marker or bullet:
            qstart = n if bullet else max(0, n - 1)
            queue.extend(region[qstart:])
            break
    for line in tail[start + 1:]:
        if line.strip().startswith("Press up to edit queued messages"):
            queue.append(line)
            break
    return value, queue


def collect_layout_rects(node, out=None):
    if out is None:
        out = {}
    if not isinstance(node, dict):
        return out
    bid = node.get("block_id")
    rect = node.get("rect")
    if bid and isinstance(rect, list) and len(rect) == 4:
        out[bid] = {"x": float(rect[0]), "y": float(rect[1]), "w": float(rect[2]), "h": float(rect[3])}
    split = node.get("split")
    if isinstance(split, dict):
        collect_layout_rects(split.get("before"), out)
        collect_layout_rects(split.get("after"), out)
    return out


class RexHost:
    NAME = "rex"
    TARGET_ID = "BLOCK_ID"

    def __init__(self, env=None, run=None, sleep=None, now=None, popen=None):
        self.env = os.environ if env is None else env
        self._run = run or run_program
        self._sleep = sleep or time.sleep
        self._now = now or time.time
        self._popen = popen or popen_program
        # False: no call of this host may start a Rex server. Every `rex` call then carries
        # --autostart=false, whichever method builds it (a preview such as --resume-all --dry-run).
        self.autostart = True

    @staticmethod
    def no_context():
        return t("No active Rex session found.")

    # -- Calls -----------------------------------------------------------------

    def call(self, argv, timeout=3.0):
        """Runs a Rex call. Every failure becomes a HostError, never an empty result. With
        self.autostart switched off the call is told not to start a missing server."""
        argv = list(argv)
        own = argv[:argv.index("--")] if "--" in argv else argv  # after `--` comes the block's command
        if not self.autostart and argv and argv[0] == "rex" and NO_AUTOSTART not in own:
            argv.insert(1, NO_AUTOSTART)
        try:
            proc = self._run(argv, capture_output=True, timeout=timeout, **_platform.UTF8_SUBPROCESS)
        except subprocess.TimeoutExpired:
            raise core.HostTimeout(t("Timeout after {timeout:g} s: {command}", timeout=timeout,
                                     command=" ".join(argv[:3])))
        except OSError as exc:
            raise core.HostError(t("{program} cannot be executed: {error}", program=argv[0], error=exc))
        if proc.returncode != 0:
            raise core.HostError((proc.stderr or "").strip()
                                 or t("{command}: exit {code}", command=" ".join(argv[:3]), code=proc.returncode))
        return proc.stdout

    def rex_json(self, args, command=(), timeout=3.0):
        out = self.call(rex_argv(args, command, json_output=True), timeout=timeout)
        return self._json(out, " ".join(args[:2]))

    @staticmethod
    def _json(text, what):
        if not text.strip():
            raise core.HostError(t("rex {what}: empty answer", what=what))
        try:
            return json.loads(text)
        except ValueError:
            raise core.HostError(t("rex {what}: not valid JSON ({excerpt})", what=what,
                                   excerpt=repr(text.strip()[:80])))

    def block_call(self, ctx, block_id, method, timeout=2.5):
        out = self.call(["rex", "block", "call", "-s", ctx["session_id"], "-b", block_id, method], timeout=timeout)
        data = self._json(out, f"block call {method}")
        if not isinstance(data, dict):
            raise core.HostError(t("rex block call {method}: unexpected answer", method=method))
        return data

    def api_call(self, ctx, method, payload, timeout=3.0):
        """`rex api call -s <session> <method> <json>`. Rex adds the session to the call itself."""
        return self.call(["rex", "api", "call", "-s", ctx["session_id"], method, json.dumps(payload)], timeout=timeout)

    # -- Context ---------------------------------------------------------------

    def whoami(self):
        """`rex whoami` as a dict, {} when Rex gives no answer. Rex finds the caller through the stable
        REX_BLOCK, also when REX_SESSION and REX_WINDOW_ID are missing or left over from before its tab
        moved to another session. The question never starts a Rex server."""
        try:
            who = self.rex_json([NO_AUTOSTART, "whoami"])
        except core.HostError:
            return {}
        return who if isinstance(who, dict) else {}

    def context(self, fresh=False):
        """Where this process runs: session, window and block from the environment Rex sets, with
        `rex whoami` and `rex session inspect` as fallbacks, plus the bus directory of the window.

        The block id is the stable part: when a tab moves to another session, the REX_SESSION and
        REX_WINDOW_ID of the processes in it are out of date, REX_BLOCK is not. So whenever whoami is
        asked and answers for this very block, its session and window count and not the inherited ones.
        It is asked when a value is missing, and with fresh=True also when all three are set (the start
        of an agent, which hands its place on to everything it starts). Later calls notice a move by
        themselves, see session()."""
        env = self.env
        session_id = (env.get("REX_SESSION") or "").strip()
        block_id = (env.get("REX_BLOCK") or "").strip()
        window_id = (env.get("REX_WINDOW_ID") or "").strip()
        if not session_id or not block_id or not window_id or fresh:
            who = self.whoami()
            if block_id and who.get("block_id") == block_id:
                session_id = who.get("session_id") or session_id
                window_id = who.get("window_id") or window_id
            elif not block_id or not who.get("block_id"):
                session_id = session_id or (who.get("session_id") or "")
                block_id = block_id or (who.get("block_id") or "")
                window_id = window_id or (who.get("window_id") or "")
            # else: Rex answered for another block than ours. Nothing of that place is taken over.
        if session_id and (not window_id or not block_id):
            try:
                info = self.rex_json(["session", "inspect", session_id])
            except core.HostError:
                info = {}
            info = info if isinstance(info, dict) else {}
            windows = info.get("windows") or []
            if block_id and not window_id:
                for w in windows:
                    if any(b.get("block_id") == block_id for b in self.blocks_of(w)):
                        window_id = w.get("window_id") or ""
                        break
            if not window_id:
                window_id = info.get("active_window_id") or (windows[0].get("window_id") if windows else "") or ""
            if not block_id and window_id:
                block_id = next((w.get("focused_block_id") or "" for w in windows
                                 if w.get("window_id") == window_id), "")
        # Where the run comes from is noted with it: named explicitly (an inherited BUS_DIR), or found
        # through the binding of the window. Only the second kind follows the block to another window
        # (relocate), and only as long as nobody put another run into the context since.
        bus_dir = core.resolve_bus_dir(env, window_id or "default")
        from_binding = not env.get("BUS_DIR")
        return {"host": self.NAME, "session_id": session_id, "window_id": window_id, "block_id": block_id,
                "bus_dir": bus_dir, "bus_from_binding": from_binding,
                "bound_bus_dir": bus_dir if from_binding else None}

    def relocate(self, ctx):
        """Brings a context of this process up to date after its tab moved to another session: asks Rex
        where the own block is today and writes session and window into ctx and into the environment
        that later Rex calls and child processes inherit. True if the place changed.

        The run goes with the window where it was found through the window: a bus directory that came
        from the binding of the old window (bindings/<window>.json) is replaced by the binding of the
        window the block is in today, the same answer a fresh context() gives there. Whether it came
        from a binding is what context() noted in ctx (bus_from_binding, bound_bus_dir), not what the
        old binding says now: that file may have been given to another run in the meantime. A run that
        was named explicitly (an inherited BUS_DIR, a bus the caller put into ctx itself) is never
        touched.

        Only the own context is ever touched, recognised by the stable block id of this process
        (REX_BLOCK). A context that names another session on purpose (the explicit targets of --park
        and --resume-all) carries no such block id and is never rewritten."""
        own = (self.env.get("REX_BLOCK") or "").strip()
        if not own or ctx.get("block_id") != own:
            return False
        who = self.whoami()
        session_id, window_id = who.get("session_id") or "", who.get("window_id") or ctx.get("window_id") or ""
        if who.get("block_id") != own or not session_id:
            return False
        if (session_id, window_id) == (ctx.get("session_id"), ctx.get("window_id") or ""):
            return False  # Rex still names the same place: the failure has another cause
        bound = (ctx.get("bus_from_binding") is True and not self.env.get("BUS_DIR")
                 and ctx.get("bus_dir") == ctx.get("bound_bus_dir"))
        ctx["session_id"], ctx["window_id"] = session_id, window_id
        self.env["REX_SESSION"] = session_id
        if window_id:
            self.env["REX_WINDOW_ID"] = window_id
        if bound:
            ctx["bus_dir"] = ctx["bound_bus_dir"] = core.resolve_bus_dir(self.env, window_id or "default")
        return True

    def _inspect(self, session_id):
        info = self.rex_json(["session", "inspect", session_id])
        if not isinstance(info, dict):
            raise core.HostError(t("rex session inspect: unexpected answer"))
        return info

    def session(self, ctx):
        """`rex session inspect` of the own session: all windows with blocks and layout, one call.

        If that fails, or the answer no longer holds the window of this context, the own tab may have
        moved to another session since the environment was set. The place is then asked once more
        through the stable block id (relocate) and the session the block is in today is inspected."""
        if not ctx.get("session_id"):
            raise core.HostError(self.no_context())
        try:
            info = self._inspect(ctx["session_id"])
        except core.HostError:
            if not self.relocate(ctx):
                raise
            return self._inspect(ctx["session_id"])
        windows = {w.get("window_id") for w in (info.get("windows") or []) if isinstance(w, dict)}
        if ctx.get("window_id") and ctx["window_id"] not in windows and self.relocate(ctx):
            info = self._inspect(ctx["session_id"])
        return info

    def window(self, ctx, info=None):
        """The window of the conductor. info is the result of session(), otherwise it is queried fresh."""
        info = self.session(ctx) if info is None else info
        win = next((w for w in (info.get("windows") or []) if w.get("window_id") == ctx.get("window_id")), None)
        if win is None:
            raise core.HostError(t("Window {window!r} does not exist in the Rex session.",
                                   window=ctx.get("window_id")))
        return win

    @staticmethod
    def blocks_of(win):
        blocks = []
        for layer in (win.get("layers") or []):
            blocks.extend(layer.get("blocks") or [])
        return blocks

    @staticmethod
    def rects_of(win):
        rects = {}
        for layer in (win.get("layers") or []):
            collect_layout_rects(layer.get("layout"), rects)
        return rects

    def run_blocks(self, ctx, info, reg):
        """Blocks that count for this run, as (block, window id): all blocks in the conductor's window,
        plus the blocks registered in workers.json in other windows of the same session (worker tab)."""
        main = self.window(ctx, info)
        pairs = [(b, main.get("window_id")) for b in self.blocks_of(main)]
        for win in info.get("windows") or []:
            if isinstance(win, dict) and win.get("window_id") != main.get("window_id"):
                pairs += [(b, win.get("window_id")) for b in self.blocks_of(win) if b.get("block_id") in reg]
        return pairs

    def worker_window(self, ctx, info, reg):
        """The "<topic> workers" window of this run, if it still exists and has blocks, otherwise None.

        The remembered id (manifest, workers.json) is never trusted unchecked: it only counts if Rex
        still has the window in this session."""
        bus_dir = ctx.get("bus_dir")
        candidates = [(runs.read_manifest(bus_dir) or {}).get("worker_window_id")] if bus_dir else []
        candidates += [e.get("window_id") for e in reg.values() if isinstance(e, dict) and e.get("worker_tab")]
        windows = {w.get("window_id"): w for w in (info.get("windows") or []) if isinstance(w, dict)}
        for window_id in candidates:
            win = windows.get(window_id)
            if win is not None and window_id != ctx.get("window_id") and self.blocks_of(win):
                return win
        return None

    def live_ids(self, ctx):
        info = self.session(ctx)  # before the registry: it may correct the place and the run (relocate)
        reg = core.registry_load(ctx["bus_dir"]) if ctx.get("bus_dir") else {}
        return {b.get("block_id") for b, _ in self.run_blocks(ctx, info, reg) if b.get("block_id")}

    def block_gone(self, own_block, old_block):
        """Confirm absence anywhere on the server that currently holds the caller's block."""
        block_id = re.compile(r"block:[A-Za-z0-9-]+")
        if not own_block or not isinstance(old_block, str) or not block_id.fullmatch(old_block):
            return False
        out = self.call(["rex", NO_AUTOSTART, "block", "ls", "--all", "--quiet", "--short=false"])
        ids = set(out.splitlines())
        return own_block in ids and old_block not in ids and all(block_id.fullmatch(bid) for bid in ids)

    def all_ids(self, session_id):
        """All block ids of a session across all windows, including a separate worker tab.

        An empty set only if Rex lists its sessions and this one is missing. Every query failure is a
        HostError. `--autostart=false`: the question never starts a Rex server."""
        if not session_id:
            raise core.HostError(t("The run names no Rex session."))
        listing = self._json(self.call(["rex", "--autostart=false", "ls", "--json"]), "ls")
        sessions = listing.get("sessions") if isinstance(listing, dict) else None
        if not isinstance(sessions, list):
            raise core.HostError(t("rex ls: unexpected answer"))
        if session_id not in {s.get("session_id") for s in sessions if isinstance(s, dict)}:
            return set()
        info = self._json(self.call(["rex", "--autostart=false", "session", "inspect", session_id, "--json"]),
                          "session inspect")
        windows = info.get("windows") if isinstance(info, dict) else None
        if not isinstance(windows, list):
            raise core.HostError(t("rex session inspect: unexpected answer"))
        return {b.get("block_id") for w in windows if isinstance(w, dict) for b in self.blocks_of(w)
                if b.get("block_id")}

    def protection_reason(self, ctx, block_id, previous_conductor=False):
        """Why this block is never closed, or None. Checked against the current state of the run's windows."""
        if block_id == ctx.get("block_id"):
            return t("the own conductor block is never closed")
        info = self.session(ctx)  # before the registry: it may correct the place and the run (relocate)
        reg = core.registry_load(ctx["bus_dir"]) if ctx.get("bus_dir") else {}
        block = next((b for b, _ in self.run_blocks(ctx, info, reg) if b.get("block_id") == block_id), None)
        if block is not None and core.is_reserved(block.get("label")):
            if not previous_conductor or (block.get("label") or "").strip().lower() in core.VIEWER_LABELS:
                return t("the block carries a protected ah01 label and is never closed")
        return None

    @staticmethod
    def is_raw_id(target):
        return target.startswith("block:")

    def watch_precondition(self, ctx, targets):
        if not ctx.get("session_id") or not ctx.get("window_id"):
            return t("No active Rex session or window id found.")
        return None

    # -- Reading ---------------------------------------------------------------

    def read(self, ctx, block_id, lines=40):
        """The last `lines` visible lines of a block (0 = everything Rex captured)."""
        out = self.call(["rex", "capture", "-s", ctx["session_id"], "-b", block_id, "--trim"])
        rows = [line.rstrip() for line in out.splitlines()]
        while rows and not rows[-1].strip():
            rows.pop()
        return rows[-lines:] if lines else rows

    @staticmethod
    def _foreground_agent(proc):
        fg = (proc or {}).get("foreground") or {}
        for raw in (fg.get("name"), fg.get("invoked_path"), fg.get("argv0")):
            agent = agents.agent_of_program(raw)
            if agent:
                return agent
        invoked = (ntpath if _platform.IS_WINDOWS else os.path).basename(fg.get("invoked_path") or "")
        return "claude" if "claude" in invoked.lower() else None

    def query(self, ctx, block_id, parts=("program_status", "process")):
        """Status record and process of a block. Returns ({part: answer or None}, list of errors)."""
        data, errors = {}, []
        for part in parts:
            try:
                data[part] = self.block_call(ctx, block_id, part)
            except core.HostError as exc:
                data[part] = None
                errors.append(f"{part}: {exc}")
        return data, errors

    def assess(self, ctx, block_id, label, reg_entry, window_id=None):
        """Status of a worker block, queried fresh. Query failures give "error" with query_error, never "idle"."""
        data, errors = self.query(ctx, block_id)
        return self.evaluate(ctx, block_id, label, reg_entry, data["program_status"], data["process"], errors,
                             lambda active=False: self.read(ctx, block_id, 20), window_id)

    def evaluate(self, ctx, block_id, label, reg_entry, pstat, proc, errors, tail, window_id=None):
        """Assesses a block from answers that are already there (direct query or the collector's state).

        tail(active) returns the visible text and is only called when the assessment needs it.
        active=True means: the block is working according to its record, the text decides now (Codex)."""
        errors = list(errors)
        records = (pstat or {}).get("records") or []
        rec = records[0] if records and isinstance(records[0], dict) else {}
        fg = (proc or {}).get("foreground") or {}
        fg_agent = self._foreground_agent(proc)
        app = (rec.get("effective_app") or rec.get("app") or "").lower()
        reg_entry = reg_entry if isinstance(reg_entry, dict) else None
        agent = (reg_entry or {}).get("agent") or core.AGENT_MAP.get(app) or fg_agent
        state = rec.get("state")
        kind = rec.get("kind") or ""
        updated_at = rec.get("updated_at") or ""

        def without_record(owner_dead=False):
            # No usable status record: process and visible text decide.
            if proc is None:
                if not errors:
                    errors.append("process: no answer")   # not queried yet: a query problem, never the client's
                return "error"
            if fg_agent:
                try:
                    return "working" if tail_working(tail()) else "idle"
                except core.HostError as exc:
                    errors.append(f"capture: {exc}")
                    return "error"
            if owner_dead or proc.get("last_exit") is not None:
                return "done"
            return "unknown"

        if pstat is None:
            # No answer (yet) to the status query, for example a collector entry before its first query:
            # an error of the query, never one the client reported (see query_error and --watch).
            if not errors:
                errors.append("program_status: no answer")
            state = "error"
        elif state == "working":
            owner_pid = (rec.get("owner") or {}).get("pid")
            if owner_pid and owner_pid != fg.get("pid") and not pid_alive(owner_pid):
                # The record belongs to a process that no longer exists.
                state = without_record(owner_dead=True)
            elif agent == "codex":
                # Codex sets working once at start and does not clear it after the turn.
                stamps = [ts for ts in ((reg_entry or {}).get("created_at"), (reg_entry or {}).get("last_prompt_at"))
                          if isinstance(ts, (int, float))]
                if not stamps:
                    stamps = [ts for ts in (core.timestamp(updated_at),) if ts is not None]
                now = self._now()
                fresh = bool(stamps) and now - max(stamps) < WORKING_GRACE_S
                spawned = (reg_entry or {}).get("created_at")
                if isinstance(spawned, (int, float)) and now - spawned < CODEX_SPAWN_GRACE_S:
                    fresh = True  # fresh spawn: Codex needs longer than a follow-up prompt to show its spinner
                if not fresh:
                    try:
                        if codex_idle(tail(active=True)):
                            state = "done"
                    except core.HostError as exc:
                        errors.append(f"capture: {exc}")
        elif not state:
            state = without_record()

        if errors:
            # Any failed partial query (program_status, process, capture) makes the answer unreliable.
            # Then it is "error", never "done", "idle" or "working" with an error field on the side.
            state = "error"

        name = (reg_entry or {}).get("name") or label or block_id
        seq_seed = f"{state}:{kind}:{updated_at}:{fg.get('pid')}"
        if (reg_entry or {}).get("last_prompt_at"):
            seq_seed += f":{reg_entry['last_prompt_at']}"  # every follow-up prompt starts a new section
        seq = int(hashlib.sha1(seq_seed.encode()).hexdigest()[:8], 16)
        window = window_id or ctx["window_id"]
        info = {
            "block_id": block_id, "window_id": window, "name": name, "label": label,
            "agent": agent or "unknown", "agent_status": state, "blocked_kind": kind, "updated_at": updated_at,
            "state_change_seq": seq, "completion_seq": seq, "revision": seq,
            "foreground_pid": fg.get("pid"), "foreground_name": fg.get("name"),
            "registered": reg_entry is not None, "model": (reg_entry or {}).get("model"),
            "effort": (reg_entry or {}).get("effort"), "effective_effort": (reg_entry or {}).get("effective_effort"),
        }
        if window != ctx["window_id"]:
            info["worker_tab"] = True  # the block lives in the "<topic> workers" tab, not in the conductor's window
        msg = rec.get("msg") or rec.get("title")
        if isinstance(msg, str):
            # What the client says it does right now (Claude keeps it current): one clean line for the board.
            msg = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", core.TERMINAL_SEQUENCES.sub("", msg)).split())[:160]
            if msg:
                info["program_msg"] = msg
        for key in ("created_at", "last_prompt_at"):
            stamp = (reg_entry or {}).get(key)
            if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
                info[key] = stamp  # when the task was given: the board counts the running time from here
        if errors:
            info["query_error"] = "; ".join(errors)
        return info

    @staticmethod
    def is_foreign(ctx, block_id, label):
        """True for the own block and for board and conductor: they are never workers."""
        label = label or ""
        return (not block_id or block_id == ctx.get("block_id") or label.strip().lower() in core.VIEWER_LABELS
                or core.is_conductor_label(label) or core.is_retired_conductor_label(label)
                or block_id == previous_conductor(ctx))

    @staticmethod
    def is_worker(info, label, bus_dir):
        return bool(info["registered"] or info["agent"] != "unknown"
                    or (bus_dir and label and "/" not in label
                        and os.path.isfile(os.path.join(bus_dir, f"task-{label}.md"))))

    def list_workers(self, ctx):
        """All workers of the run: in the conductor's window and, through workers.json, in the worker tab.

        Read only: workers.json and .ctx/ are never written here. One `rex session inspect` for all windows."""
        info = self.session(ctx)  # first: it may correct session, window and with them the run (relocate)
        bus_dir = ctx["bus_dir"]
        reg = core.registry_load(bus_dir)
        workers = []
        for block, window_id in self.run_blocks(ctx, info, reg):
            bid = block.get("block_id")
            label = (block.get("label") or "").strip()
            if self.is_foreign(ctx, bid, label):
                continue
            info = self.assess(ctx, bid, label, reg.get(bid), window_id)
            if self.is_worker(info, label, bus_dir):
                workers.append(info)
        return workers

    def observe(self, ctx):
        """Worker state for --watch: preferably the fresh state of the conductor's collector, else list_workers().

        The state only counts if it is at most SNAPSHOT_FRESH_S old, comes from the same session and
        window and carries no query error. AH01_WATCH_DIRECT=1 forces the direct query."""
        if self.env.get("AH01_WATCH_DIRECT") != "1":
            state = self.collector_state(ctx)
            if state is not None:
                return state
        return self.list_workers(ctx)

    def collector_state(self, ctx):
        """Worker list from the collector's state, or None (missing, stale, foreign or with an error)."""
        bus_dir = ctx.get("bus_dir")
        if not bus_dir:
            return None
        try:
            with open(core.runtime(bus_dir, SNAPSHOT_NAME), encoding="utf-8") as handle:
                state = json.load(handle)
            age = self._now() - float(state["written_at"])
        except (OSError, ValueError, KeyError, TypeError):
            return None
        workers = state.get("workers")
        if (state.get("error") or not isinstance(workers, list) or not 0 <= age <= SNAPSHOT_FRESH_S
                or state.get("session_id") != ctx.get("session_id") or state.get("window_id") != ctx.get("window_id")):
            return None
        return workers

    # -- Acting ----------------------------------------------------------------

    def spawn(self, ctx, name, kind, direction="", anchor="", cwd=None, prompt="", model=None, effort=None,
              launcher=None, dry=False):
        """Opens a visible worker block without taking focus and starts the launcher there as `--worker`."""
        core.require_team(ctx.get("bus_dir"), self.env)
        if core.is_reserved(name):
            raise core.HostError(t("The name {name!r} is reserved by ah01 and is not available "
                                   "for workers.", name=name))
        info = self.session(ctx)
        core.require_team(ctx.get("bus_dir"), self.env)
        win = self.window(ctx, info)
        blocks = self.blocks_of(win)
        own = ctx.get("block_id")
        reg = core.registry_load(ctx["bus_dir"])
        tab = self.worker_window(ctx, info, reg)
        tab_id = tab.get("window_id") if tab else None
        places = [(b, None) for b in blocks] + [(b, tab_id) for b in (self.blocks_of(tab) if tab else [])]
        existing = next(((b.get("block_id"), place) for b, place in places
                         if (b.get("label") or "").strip() == name and b.get("block_id") != own), None)
        if existing:
            entry = reg.get(existing[0])
            if not isinstance(entry, dict):
                # The label alone proves nothing: this block may be somebody else's pane that merely
                # carries the name. Without an entry in this run's registry it is never taken over.
                raise core.HostError(t("A block labelled {name!r} already exists ({block}) and is not part "
                                       "of this run. It was left untouched. Choose another worker name, or "
                                       "rename or close that block yourself.", name=name, block=existing[0]))
            if entry.get("name"):
                raise core.HostError(t("Worker {name!r} is already running as {block}. Run `--close {name}` "
                                       "first or choose another name.", name=name, block=existing[0]))
            # An earlier attempt already created the block, and its worker launcher reported itself in
            # this run's registry (an entry with only a PID): adopt it instead of creating a second one.
            res = {"block_id": existing[0], "adopted": True, "reused": True, "prompt_sent": False,
                   "note": t("Adopted the existing block with this label, no new split. Check with --read "
                             "whether the start prompt arrived.")}
            return dict(res, window_id=existing[1], worker_tab=True) if existing[1] else res

        direction = DIRECTIONS.get(direction, direction)
        cwd = cwd or os.getcwd()
        worker_cmd = [launcher or core.launcher_path(), "--worker", name, "--kind", kind]
        if model:
            worker_cmd += ["--model", model]
        if effort:
            worker_cmd += ["--effort", effort]
        if core.memory_disabled(ctx.get("bus_dir"), self.env):
            worker_cmd.append("--no-memory")
        worker_cmd += core.bus_argument(ctx)
        if prompt:
            worker_cmd += ["--", prompt]
        before = {b.get("block_id") for w in (info.get("windows") or []) if isinstance(w, dict)
                  for b in self.blocks_of(w)}

        # Automatic placement uses a separate worker tab once the configured limit (default six) is reached.
        in_window = [b for b in blocks if not self.is_foreign(ctx, b.get("block_id"), b.get("label"))
                     and (reg.get(b.get("block_id")) or {}).get("name")]
        if not anchor and not direction and len(in_window) >= config.load().max_workers_in_window:
            return self._spawn_in_tab(ctx, tab, win.get("label"), name, worker_cmd, cwd, bool(prompt), before, dry)

        rects = self.rects_of(win)
        board = next((b.get("block_id") for b in blocks
                      if (b.get("label") or "").strip().lower() in core.BOARD_LABELS), None)
        gallery = next((b.get("block_id") for b in blocks
                        if (b.get("label") or "").strip().lower() in core.GALLERY_LABELS), None)
        note = None
        if anchor or direction:
            # Explicit place. Only the conductor block gets a ratio here: it keeps 65 % and never falls
            # below 60 %. If that cannot be held, the worker is attached gently according to the plan.
            plan = {"anchor": anchor or own, "direction": direction or "right", "new_share": None,
                    "kind": "explicit", "equalize": []}
            if plan["anchor"] == own and plan["direction"] in ("right", "left"):
                plan["new_share"] = round(1 - core.CONDUCTOR_SHARE, 4)
                if not core.conductor_stays_wide(rects, own, own, plan["direction"], plan["new_share"]):
                    plan = core.plan_split(rects, own, board, gallery=gallery)
                    note = t("With this split the conductor would fall below 60 % width. The worker was "
                             "attached to {anchor} instead.", anchor=plan["anchor"])
        else:
            plan = core.plan_split(rects, own, board, gallery=gallery)
        args = ["split", "-s", ctx["session_id"], "-b", plan["anchor"], f"--split={plan['direction']}"]
        if plan["new_share"] is not None:
            args += ["--ratio", ratio_cli(plan["new_share"])]
        args += ["--focus=false", "--keep-open", "--label", name, "-c", cwd]
        layout = {k: plan[k] for k in ("anchor", "direction", "new_share", "kind")}
        if dry:
            return {"block_id": None, "dry_run": True, "layout": layout,
                    "host_argv": rex_argv(args, worker_cmd, json_output=True)}
        answered = []
        try:
            res = self._split_json(args, worker_cmd, answered)
            out = {"block_id": res["block_ids"][0], "prompt_sent": bool(prompt), "layout": layout}
        except (core.HostError, KeyError, IndexError, TypeError) as exc:
            # Timeout or unreadable answer: the block may exist all the same. Look first, and take it
            # over only with the same proof as before the split: its launcher reported in this run.
            new, unconfirmed = self._find_new_block(ctx, name, before)
            if not new:
                raise self._failure(exc, answered, unconfirmed)(self._unclear(
                    t("rex split for worker {name!r} failed: {error}", name=name, error=exc), name, unconfirmed))
            return {"block_id": new[0], "adopted": True, "prompt_sent": bool(prompt),
                    "note": t("rex split without a clear result ({error}). The new block was found by its "
                              "label and has reported itself in this run.", error=exc)}
        for upper, lower, lower_share in plan["equalize"]:
            # A worker stack that was equally high stays equally high. Cosmetics only: an error here does not count.
            try:
                self.api_call(ctx, "session.resize_pane", {
                    "direction": "vertical", "before_block_id": upper, "after_block_id": lower,
                    "ratio": ratio_api("below", lower_share)}, timeout=2.0)
            except core.HostError:
                break
        if note:
            out["note"] = note
        return out

    def _spawn_in_tab(self, ctx, tab, main_label, name, worker_cmd, cwd, with_prompt, before, dry):
        """Starts the worker in the "<topic> workers" tab of the same session, without taking focus.

        If the tab does not exist (any more), `rex window new` creates it. Otherwise the largest block
        there is split, alternating to the right and downwards."""
        if tab is None:
            title = f"{conductor_topic(ctx.get('bus_dir'), main_label)[:120]} workers"
            args = ["window", "new", "-s", ctx["session_id"], title, "--focus=false", "--keep-open", "-c", cwd]
        else:
            rects = self.rects_of(tab)
            block_ids = [b.get("block_id") for b in self.blocks_of(tab) if b.get("block_id")]
            anchor = max(block_ids, key=lambda b: (round(rects[b]["w"] * rects[b]["h"], 4), -rects[b]["y"],
                                                   -rects[b]["x"]) if b in rects else (0, 0, 0))
            size = rects.get(anchor, {"w": 1, "h": 1})
            direction = "right" if size["w"] >= size["h"] else "below"
            args = ["split", "-s", ctx["session_id"], "-b", anchor, f"--split={direction}", "--focus=false",
                    "--keep-open", "--label", name, "-c", cwd]
        if dry:
            return {"block_id": None, "dry_run": True, "worker_tab": True,
                    "host_argv": rex_argv(args, worker_cmd, json_output=True)}
        answered = []
        try:
            res = self._split_json(args, worker_cmd, answered)
            block = res["block_ids"][0]
            window_id = tab.get("window_id") if tab else res["window_id"]
            out = {"block_id": block, "window_id": window_id, "worker_tab": True, "prompt_sent": with_prompt}
        except (core.HostError, KeyError, IndexError, TypeError) as exc:
            new, unconfirmed = self._find_new_block(ctx, name, before, only_other_windows=True)
            if not new:
                raise self._failure(exc, answered, unconfirmed)(self._unclear(
                    t("Worker tab for {name!r} failed: {error}", name=name, error=exc), name, unconfirmed))
            if tab is None:
                remember_tab(ctx.get("bus_dir"), "worker", title)
            return {"block_id": new[0], "window_id": new[1], "worker_tab": True, "adopted": True,
                    "prompt_sent": with_prompt,
                    "note": t("rex without a clear result ({error}). The new block in the worker tab has "
                              "reported itself in this run.", error=exc)}
        if tab is None:
            remember_tab(ctx.get("bus_dir"), "worker", title)
            self.label(ctx, block, name)  # `rex window new` names only the window, not the block
        return out

    def _split_json(self, args, worker_cmd, answered):
        """`rex split` / `rex window new` with JSON answer. Appends True to `answered` once Rex exited 0."""
        text = self.call(rex_argv(args, worker_cmd, json_output=True), timeout=5.0)
        answered.append(True)
        return self._json(text, " ".join(args[:2]))

    @staticmethod
    def _failure(exc, answered, unconfirmed):
        """The error class of a failed split: SpawnUncertain if a worker may run all the same (Rex timed
        out, answered success without a readable block, or an unconfirmed new block appeared), otherwise
        HostError (Rex refused the split, nothing was started)."""
        if answered or unconfirmed or isinstance(exc, core.HostTimeout) or not isinstance(exc, core.HostError):
            return core.SpawnUncertain
        return core.HostError

    @staticmethod
    def _unclear(message, name, unconfirmed):
        """The error after an unclear Rex answer. Names blocks that appeared but were not taken over."""
        if not unconfirmed:
            return message
        return message.rstrip(". ") + ". " + t(
            "New block(s) appeared meanwhile ({blocks}), but none of them has reported itself in this run's "
            "registry. Nothing was taken over or registered. Look at them yourself (--read, or close them in "
            "Rex) before you start worker {name!r} again.", blocks=", ".join(unconfirmed), name=name)

    def _find_new_block(self, ctx, name, before, only_other_windows=False):
        """After an unclear result: ((block, window) or None, [unconfirmed block ids]).

        A block is only returned with the proof that it belongs to this run: it did not exist before,
        and the worker launcher that Rex started in it has reported itself in this run's registry (an
        entry under the block id, see core.start). The label alone proves nothing, and neither does a
        new id in some other window: such a block may be anybody's pane. In the conductor's window the
        block must also carry the worker's label, which `rex split --label` gives it. In another window
        the label may still be empty (`rex window new` assigns none, the worker sets it at start), but a
        different label rules the block out.

        Blocks that look like the result but stay without the registry entry are listed as unconfirmed.
        They are never taken over."""
        candidates = {}
        for _ in range(FIND_NEW_BLOCK_POLLS):
            try:
                info = self.session(ctx)
            except core.HostError:
                info = {}
            reg = core.registry_load(ctx.get("bus_dir"))
            candidates = {}
            for win in info.get("windows") or []:
                if not isinstance(win, dict):
                    continue
                other = win.get("window_id") != ctx.get("window_id")
                if only_other_windows and not other:
                    continue
                for b in self.blocks_of(win):
                    bid = b.get("block_id")
                    label = (b.get("label") or "").strip()
                    if not bid or bid in before or bid == ctx.get("block_id"):
                        continue
                    if label != name and not (only_other_windows and other and not label):
                        continue
                    entry = reg.get(bid)
                    if isinstance(entry, dict) and entry.get("name") in (None, "", name):
                        return (bid, win.get("window_id")), []
                    candidates[bid] = True
            self._sleep(0.5)
        return None, sorted(candidates)

    def send_keys(self, ctx, block_id, keys):
        self.call(["rex", "send-key", "-s", ctx["session_id"], "-b", block_id, *keys])

    def prompt(self, ctx, block_id, text, force=False):
        """Sends the text as one paste event (block.event) and then Enter separately.

        Rex hands over a paste in one piece and, if the program asks for it, as a bracketed paste. So a
        multi-line text stays whole and is not submitted in the middle. The pasted text ends without a
        line break, the submit is the Enter after it alone.

        Before that the target's current screen is read: if its input field already holds unsent text
        (the user is typing there), nothing is pasted or sent and ComposerBusyError carries that text.
        force=True and a dry run skip the check; an unreadable screen or no recognisable composer sends
        as before."""
        if not force and not core.dry_run():
            self.check_composer_free(ctx, block_id)
        self.api_call(ctx, "block.event", {"block_id": block_id, "event": {
            "type": "paste", "payload": {"text": text.rstrip("\r\n")}}})
        self._sleep(0.15)
        self.call(["rex", "send-key", "-s", ctx["session_id"], "-b", block_id, "enter"])

    def check_composer_free(self, ctx, block_id, lines=PROMPT_CHECK_LINES):
        """Raises ComposerBusyError when the input field of the block holds unsent text. A failed capture or
        a screen without a recognisable composer is no evidence of typing and lets the prompt through."""
        try:
            tail = self.read(ctx, block_id, lines)
        except core.HostError:
            return
        pending = composer_text(tail)
        if pending:
            raise ComposerBusyError(block_id, pending)

    def prompt_state(self, ctx, block_id, text=""):
        """The real state of a block for --prompt --wait: status record of the server (state, kind,
        updated_at, owner.pid), foreground process and visible text, queried fresh.

        Timestamps from the registry (last_prompt_at) deliberately do not count here: a value computed
        locally proves no acceptance. text is the prompt just sent, its echo never counts as a working
        indicator."""
        data, errors = self.query(ctx, block_id)
        try:
            tail = self.read(ctx, block_id, 20)
        except core.HostError as exc:
            tail = []
            errors.append(f"capture: {exc}")
        proc = data["process"]
        records = (data["program_status"] or {}).get("records") or []
        rec = records[0] if records and isinstance(records[0], dict) else {}
        fg = (proc or {}).get("foreground") or {}
        fg_agent = self._foreground_agent(proc)
        agent = core.AGENT_MAP.get((rec.get("effective_app") or rec.get("app") or "").lower()) or fg_agent
        state = rec.get("state") or ""
        owner_pid = (rec.get("owner") or {}).get("pid")
        if state and owner_pid and owner_pid != fg.get("pid") and not pid_alive(owner_pid):
            state = ""  # the record belongs to a process that no longer exists
        visible = working_visible(tail, text)
        if errors:
            status = "error"
        elif state == "working":
            # Codex does not clear its working record after the turn: then the text decides.
            status = "done" if agent == "codex" and not visible and codex_idle(tail) else "working"
        elif state in ("idle", "done", "blocked"):
            status = state
        elif state or not fg_agent:
            status = "unknown"
        else:
            status = "working" if visible else "idle"
        return {"status": status, "idle": status in ("idle", "done") and not visible, "state": state or None,
                "kind": rec.get("kind") or None, "updated_at": rec.get("updated_at") or None,
                "record": [rec.get(field) for field in ("id", "title", "msg", "kind", "progress")],
                "owner_pid": owner_pid, "foreground_pid": fg.get("pid"), "foreground_name": fg.get("name"),
                "agent": agent, "working_visible": visible, "tail": tail[-8:], "error": "; ".join(errors) or None}

    def handover_state(self, ctx, block_id):
        """prompt_state of the previous conductor plus its unsent input (pending_input)."""
        state = self.prompt_state(ctx, block_id)
        # Not the last 20 lines: a long, unsent multi-line text must be kept in full.
        tail = self.read(ctx, block_id, 0)
        pending = composer_input(tail)
        state["pending_input"] = pending or []
        if pending is None:
            state["error"] = state.get("error") or t("Composer not reliably recognisable")
        state["working_visible"] = state.get("working_visible") or working_visible(tail[-20:])
        return state

    def prompt_transition(self, before, after):
        """Evidence that `after` shows an accepted turn compared to the idle state `before`, otherwise None.

        A newer updated_at alone proves nothing: Rex stamps every incoming message anew, even if a
        program only repeats its old state and discards the input. So only these count:
          - an observed start of work: the record changes to working and prompt_state rates the block as
            working, or the terminal shows a working indicator that was not there before. A working
            record that was already there (Codex never clears it) proves nothing even when freshly
            stamped: there the working indicator alone decides.
          - a new completion of the same process, in case a very fast turn lies between two queries: a
            fresh done record that does not merely repeat the old done message, or a fresh change from
            idle to blocked (a question).
        idle never proves a turn, not even with a new timestamp."""
        if after.get("error") or after.get("status") in ("error", "unknown"):
            return None
        old, new = core.timestamp(before.get("updated_at")), core.timestamp(after.get("updated_at"))
        if old is not None and new is not None:
            fresh = new > old
        else:
            fresh = bool(after.get("updated_at")) and after.get("updated_at") != before.get("updated_at")
        state, previous = after.get("state"), before.get("state")
        if after.get("status") == "working" and state == "working" and previous != "working":
            return t("status record changed to working after sending (updated_at {updated_at})",
                     updated_at=after.get("updated_at"))
        if after.get("working_visible") and not before.get("working_visible"):
            return t("working indicator in the terminal after sending")
        pid_old, pid_new = before.get("owner_pid"), after.get("owner_pid")
        if not fresh or (pid_old and pid_new and pid_old != pid_new):
            return None
        if state == "done" and (previous != "done" or after.get("record") != before.get("record")):
            return t("new completion after sending: status record done (updated_at {updated_at})",
                     updated_at=after.get("updated_at"))
        if state == "blocked" and previous not in ("blocked", "working"):
            return t("question after sending: status record changed to blocked (updated_at {updated_at})",
                     updated_at=after.get("updated_at"))
        return None

    def close(self, ctx, block_id):
        self.call(["rex", "block", "close", "-s", ctx["session_id"], block_id], timeout=5.0)

    def label(self, ctx, block_id, text):
        try:
            self.api_call(ctx, "session.set_block_label", {"block_id": block_id, "label": text}, timeout=2.0)
            return True
        except core.HostError:
            return False

    def window_name(self, ctx, window_id, text):
        """The real tab name in the sidebar: `rex window rename`, at most 128 characters."""
        try:
            self.call(["rex", "window", "rename", "-s", ctx["session_id"], window_id, text[:128]], timeout=2.0)
            return True
        except core.HostError:
            return False

    def tab_name(self, ctx):
        """The name of the conductor's Rex tab as the sidebar shows it ("" if Rex cannot tell). A new run
        started at home or in a folder of several projects takes its name from there."""
        try:
            return str(self.window(ctx).get("label") or "")
        except core.HostError:
            return ""

    def successor(self, ctx, kind, handover_file, launcher, model=None, effort=None, cwd=None, dry=False):
        """Opens the successor block below the conductor, with focus, and starts the launcher there with
        --handover in the same run."""
        command = [launcher, "--agent", kind]
        if ctx.get("mode") == "solo":
            command.append("--solo")
        if model:
            command += ["--model", model]
        if effort:
            command += ["--effort", effort]
        if core.memory_disabled(ctx.get("bus_dir"), self.env):
            command.append("--no-memory")
        command += core.bus_argument(ctx) + ["--handover", handover_file]
        args = ["split", "-s", ctx["session_id"], "-b", ctx["block_id"], "--split=below", "--focus=true",
                "-c", cwd or os.getcwd()]
        if dry:
            return {"block_id": None, "dry_run": True, "host_argv": rex_argv(args, command, json_output=True)}
        res = self.rex_json(args, command, timeout=5.0)
        try:
            return {"block_id": res["block_ids"][0]}
        except (KeyError, IndexError, TypeError):
            raise core.HostError(t("rex split for the successor returned no block id."))

    # -- Start -------------------------------------------------------------------

    def start_context(self):
        ctx = self.context(fresh=True)
        if not ctx["session_id"] or not ctx["block_id"]:
            raise core.UsageError(t("Error: 'ah01' must be started inside a Rex terminal "
                                    "(REX_SESSION / REX_BLOCK missing)."), 1)
        return ctx

    def start_environment(self, ctx, launcher, worker):
        """What every agent started by ah01 inherits: where it runs in Rex, the launcher and its role."""
        env = self.env
        env["REX_SESSION"], env["REX_WINDOW_ID"], env["REX_BLOCK"] = ctx["session_id"], ctx["window_id"], ctx["block_id"]
        env["AH01_ENV"] = "1"
        env["AH01_EXECUTABLE"] = launcher
        core.set_role(env, worker, ctx.get("mode", "team"))

    def start_mark(self, ctx, worker, folder):
        if worker:
            self.label(ctx, ctx["block_id"], worker)
            return
        try:
            window = self.window(ctx)
        except core.HostError:
            window = {}
        topic = conductor_topic(ctx.get("bus_dir"), window.get("label"), folder)
        if ctx.get("handover") and active_conductor(ctx) == ctx["block_id"]:
            old = previous_conductor(ctx)
            if old and old != ctx["block_id"] and any(
                    b.get("block_id") == old and core.is_conductor_label(b.get("label"), env=self.env)
                    for b in self.blocks_of(window)):
                self.label(ctx, old, core.retired_conductor_label(topic, language(self.env)))
        if ctx.get("mode") == "solo" or self.env.get("AH01_SOLO") == "1":
            topic = "Solo · " + topic
        self.label(ctx, ctx["block_id"], core.conductor_label(topic, env=self.env))

    def status_sync(self, worker_mode):
        return None if worker_mode else RexStatus(self)


class StopSignal(threading.Event):
    """Stop signal of the conductor. set() cleans up at once: no event child survives the launcher."""

    def __init__(self, on_set):
        super().__init__()
        self._on_set = on_set

    def set(self):
        super().set()
        self._on_set()


class RexCollector:
    """The one status collector per conductor. Label and --watch read the same state.

    The source is the event stream of `rex events -s <session> --json`. The events say which block has
    to be asked again: program_status_changed, program_status_removed and process_changed per block,
    block and window events for the structure. At start, after every reconnect and at sparse intervals
    everything is reconciled, so that no lost event sticks. Scrollback is only read when something
    happened at a block or when a Codex block is still working according to its record.
    If the stream fails, the collector queries everything regularly instead."""

    def __init__(self, host, ctx):
        self.host, self.ctx = host, ctx
        self.stop = StopSignal(self.close)
        self._lock = threading.Lock()
        self._blocks = {}         # block_id -> label, window, pstat, proc, errors, tail, tail_at, changed
        self._dirty = {}          # block_id -> parts to query again (program_status, process)
        self._structure = True    # read windows and blocks again
        self._full_at = None      # last full reconcile, None forces one
        self._reg_ids = None      # block ids in workers.json when the structure was last read
        self._windows = {}        # window_id -> label according to Rex
        self._worker_window = None
        self._workers, self._error = None, "no state yet"
        self._stream, self._reader, self._closed = None, None, False
        self._stream_session = None  # the session the running event stream is subscribed to
        self._next_start, self._failures = 0.0, 0
        self._ctx_cache = {}
        self._written = None

    # -- Event stream --------------------------------------------------------------

    def stream_running(self):
        proc = self._stream
        return proc is not None and proc.poll() is None

    def _maintain_stream(self, now):
        proc = self._stream
        if proc is not None and proc.poll() is None:
            if self._stream_session == self.ctx.get("session_id"):
                return
            # The conductor's tab moved to another session (RexHost.relocate changed the context): the
            # running stream still listens to the old one. It is replaced at once, without a pause.
            self._stream = None
            self._reap(proc)
        elif proc is not None:
            # The stream has ended: reap it, reconnect with a growing pause, then reconcile everything.
            self._stream = None
            self._reap(proc)
            self._next_start = now + STREAM_PAUSE_S[min(self._failures, len(STREAM_PAUSE_S) - 1)]
            self._failures += 1
        if now < self._next_start or not self.ctx.get("session_id"):
            return
        session_id = self.ctx["session_id"]
        try:
            proc = self.host._popen(["rex", "--autostart=false", "events", "-s", session_id, "--json"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    **_platform.detached_popen_kwargs())
        except OSError:
            self._next_start = now + STREAM_PAUSE_S[-1]
            return
        reader = threading.Thread(target=self._read_stream, args=(proc,), daemon=True)
        with self._lock:
            closed = self._closed
            if not closed:
                self._stream, self._reader, self._stream_session = proc, reader, session_id
        reader.start()
        if closed:
            self._reap(proc, reader)
            return
        self._full_at = None

    def _read_stream(self, proc):
        try:
            for raw in proc.stdout:
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                self._failures = 0  # the stream delivers: reconnect quickly again after the next break
                if isinstance(obj, dict):
                    self._event(obj)
        except (OSError, ValueError):
            pass  # pipe closed while shutting down

    def _event(self, obj):
        """Sorts an event. The names of the block events are under payload.event.payload.name."""
        if obj.get("type") != "session_event":
            return
        ev = (obj.get("payload") or {}).get("event")
        if not isinstance(ev, dict) or ev.get("type") in EVENTS_WITHOUT_STRUCTURE:
            return
        if ev.get("type") != "block_event":
            with self._lock:
                self._structure = True  # block or window created, closed, renamed, layout changed
            return
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        inner = pl.get("payload") if isinstance(pl.get("payload"), dict) else {}
        with self._lock:
            entry = self._blocks.get(pl.get("block_id"))
            if entry is None:
                return  # not a block of this run
            entry["changed"] = True
            name = pl.get("name")
            if name == "program_status_changed":
                record, old = inner.get("record"), (entry.get("pstat") or {}).get("records")
                if (isinstance(record, dict) and record.get("state") and isinstance(old, list) and len(old) <= 1
                        and not entry["errors"]):
                    entry["pstat"] = {"records": [record]}  # a new record replaces the old one completely
                else:
                    self._dirty.setdefault(pl["block_id"], set()).add("program_status")
            elif name == "program_status_removed":
                self._dirty.setdefault(pl["block_id"], set()).add("program_status")
            elif name == "process_changed":
                self._dirty.setdefault(pl["block_id"], set()).add("process")  # last_exit is only in the query

    def _reap(self, proc, reader=None):
        """Ends the own event child: SIGINT, then SIGTERM to its own process group, at last SIGKILL to
        the child only. Windows knows no such signals: the child is ended at once. The Rex server is
        never signalled."""
        reader = reader or self._reader
        if _platform.IS_WINDOWS:
            _platform.terminate_tree(proc)
        elif proc.poll() is None:
            try:
                own_group = os.getpgid(proc.pid) == proc.pid  # start_new_session: the child's group alone
            except OSError:
                own_group = False
            for sig in (signal.SIGINT, signal.SIGTERM):
                try:
                    if own_group:
                        os.killpg(proc.pid, sig)
                    else:
                        proc.send_signal(sig)
                    proc.wait(timeout=1.0)
                    break
                except subprocess.TimeoutExpired:
                    continue
                except OSError:
                    break
            if proc.poll() is None:
                proc.kill()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
        if reader is not None and reader is not threading.current_thread() and reader.is_alive():
            reader.join(timeout=1.0)
        if proc.stdout is not None:
            proc.stdout.close()

    def close(self):
        """Ends event child and reader thread and removes the written state. Can be called repeatedly."""
        with self._lock:
            self._closed = True
            proc, self._stream = self._stream, None
        if proc is not None:
            self._reap(proc)
        if self._written:
            try:
                with runs.locked_run(self.ctx["bus_dir"]) as locked:
                    snapshot = core.load_state(self._written)
                    if (locked and snapshot.get("block_id") == self.ctx.get("block_id")
                            and snapshot.get("pid") == os.getpid()):
                        os.unlink(self._written)
            except OSError:
                pass
            self._written = None

    # -- Reconcile -----------------------------------------------------------------

    def _read_structure(self):
        """Reads windows and blocks of the run again. Returns the block ids that newly appeared."""
        bus_dir = self.ctx.get("bus_dir")
        info = self.host.session(self.ctx)
        reg = core.registry_load(bus_dir) if bus_dir else {}
        blocks, new = {}, []
        for block, window_id in self.host.run_blocks(self.ctx, info, reg):
            bid, label = block.get("block_id"), (block.get("label") or "").strip()
            if self.host.is_foreign(self.ctx, bid, label):
                continue
            entry = self._blocks.get(bid)
            if entry is None:
                entry = {"pstat": None, "proc": None, "errors": [], "tail": None, "tail_at": None,
                         "changed": True}
                new.append(bid)
            entry.update(label=label, window=window_id)
            blocks[bid] = entry
        tab = self.host.worker_window(self.ctx, info, reg)
        with self._lock:
            self._blocks = blocks
            self._reg_ids = frozenset(reg)
            self._windows = {w.get("window_id"): w.get("label") or "" for w in (info.get("windows") or [])
                             if isinstance(w, dict)}
            self._worker_window = tab.get("window_id") if tab else None
        return new

    def _query(self, bid, parts):
        entry = self._blocks.get(bid)
        if entry is None:
            return
        data, errors = self.host.query(self.ctx, bid, sorted(parts))
        remaining = [e for e in entry["errors"] if not e.startswith(tuple(f"{p}:" for p in parts))]
        with self._lock:
            if "program_status" in data:
                entry["pstat"] = data["program_status"]
            if "process" in data:
                entry["proc"] = data["process"]
            entry["errors"] = remaining + errors

    def tick(self):
        """One beat: maintain the stream, ask only what is needed, assess, store the state in memory and
        in the run."""
        if self._closed:
            return
        now = self.host._now()
        self._maintain_stream(now)
        bus_dir = self.ctx.get("bus_dir")
        with self._lock:
            structure, self._structure = self._structure, False
            dirty, self._dirty = self._dirty, {}
        if bus_dir and self._reg_ids is not None and frozenset(core.registry_load(bus_dir)) != self._reg_ids:
            structure = True  # new or removed worker in workers.json, for instance in the worker tab
        with_stream = self.stream_running()
        full = self._full_at is None or now - self._full_at >= (RECONCILE_S if with_stream
                                                                else RECONCILE_WITHOUT_STREAM_S)
        try:
            if structure or full:
                for bid in self._read_structure():
                    dirty[bid] = {"program_status", "process"}
            if full:
                dirty = {bid: {"program_status", "process"} for bid in self._blocks}
                self._full_at = now
                if not with_stream:
                    for entry in self._blocks.values():
                        entry["changed"] = True  # without events every block may have changed
            for bid, parts in dirty.items():
                self._query(bid, parts)
            workers, error = self._assess(now), None
        except core.HostError as exc:
            # Query failure of the session: no state, never an "idle". The next beat reads everything again.
            workers, error = None, str(exc)
            with self._lock:
                self._structure = True
        with self._lock:
            self._workers, self._error = workers, error
        self._store(now, workers, error)

    def _assess(self, now):
        bus_dir = self.ctx.get("bus_dir")
        reg = core.registry_load(bus_dir) if bus_dir else {}
        workers = []
        for bid, entry in list(self._blocks.items()):
            def tail(active=False, entry=entry, bid=bid):
                # Scrollback only when needed: when something happened at the block (event), when a block
                # that works according to its record is checked, or as a sparse cross-check.
                age = None if entry["tail_at"] is None else now - entry["tail_at"]
                if (age is None or age >= RECONCILE_S
                        or ((active or entry["changed"]) and age >= CAPTURE_INTERVAL_S)):
                    entry["tail"] = self.host.read(self.ctx, bid, 20)
                    entry["tail_at"], entry["changed"] = now, False
                return entry["tail"]

            info = self.host.evaluate(self.ctx, bid, entry["label"], reg.get(bid), entry["pstat"],
                                      entry["proc"], entry["errors"], tail, entry["window"])
            if self.host.is_worker(info, entry["label"], bus_dir):
                info.update(core.context_fields(bus_dir, info, self._ctx_cache))
                workers.append(info)
        return workers

    def _store(self, now, workers, error):
        """Writes the state atomically into the runtime directory of the run. --watch reads it while it is fresh."""
        bus_dir = self.ctx.get("bus_dir")
        if not bus_dir or core.dry_run() or not os.path.isdir(bus_dir) or not core.run_open(bus_dir):
            return
        state = {"session_id": self.ctx.get("session_id"), "window_id": self.ctx.get("window_id"),
                 "block_id": self.ctx.get("block_id"), "pid": os.getpid(), "written_at": now,
                 "stream": self.stream_running()}
        state.update({"error": error} if error else {"workers": workers})
        target = core.runtime(bus_dir, SNAPSHOT_NAME)
        try:
            with runs.locked_run(bus_dir) as locked:
                active = active_conductor(self.ctx)
                if not locked or self._closed or (active and active != self.ctx.get("block_id")):
                    return
                runs.write_atomic(target, json.dumps(state, ensure_ascii=False))
                self._written = target
        except OSError:
            return
        # Only a registered worker of this run at work counts, never an idle snapshot and never another
        # agent that merely sits in the same tab. Written at once, so every other source sees the moment.
        if any(isinstance(w, dict) and w.get("registered") is True and not w.get("is_foreign")
               and w.get("agent_status") == "working" for w in workers or ()):
            runs.record_activity(bus_dir, now)

    # -- State for label and tab names ---------------------------------------------

    def workers(self):
        """The current worker state in memory, or None after a query failure of the session."""
        with self._lock:
            return None if self._workers is None else [dict(w) for w in self._workers]

    def error(self):
        with self._lock:
            return self._error

    def set_window_label(self, window_id, label):
        with self._lock:
            self._windows[window_id] = label

    def window_label(self, window_id):
        with self._lock:
            return self._windows.get(window_id)

    def worker_window(self):
        with self._lock:
            return self._worker_window


class RexStatus:
    """Keeps the label of the conductor block and the tab names up to date. The collector delivers the
    state. A pending tab rename is confirmed against the live window label."""

    def __init__(self, host):
        self.host = host
        self.ctx = host.context()
        self.solo = (host.env.get("AH01_SOLO") == "1"
                     or (runs.read_manifest(self.ctx.get("bus_dir")) or {}).get("mode") == "solo")
        self.collector = RexCollector(host, self.ctx)
        self.stop = self.collector.stop
        self.last_label = None
        self.last_topic = None
        self._link_sig = None        # mtimes of brief, board and manifest the projects/ link is up to date for
        self._link_retry = 0.0       # earliest next attempt after a failed one
        self._rename_blocked = {}    # window_id -> earliest next attempt after a failure
        self._thread = None

    @staticmethod
    def topic(bus_dir, folder=None):
        heading = runs.topic_of(bus_dir)
        if heading:
            return heading[:48]
        if bus_dir:
            board = runs.read_regular(protocol.bus_file(bus_dir, protocol.BOARD_FILE), 512 * 1024)
            for line in (board or b"").decode("utf-8", errors="replace").splitlines():
                item = re.match(r"^\s*- \[[ xX?]\]\s*(?:\[[^\]]+\]\s*)?(.*)", line)
                if item and (title := runs.clean_topic(item[1])):
                    return title[:48]
        return folder or os.path.basename(os.getcwd().rstrip("/")) or "conductor"

    def _superseded(self):
        active = active_conductor(self.ctx)
        return active and active != self.ctx["block_id"]

    def _retire(self):
        topic = self.last_topic or self.topic(self.ctx.get("bus_dir"))
        self.host.label(self.ctx, self.ctx["block_id"],
                        core.retired_conductor_label(topic, language(self.host.env)))
        self.stop.set()

    def sync_once(self):
        if not self.ctx.get("session_id") or not self.ctx.get("block_id"):
            return
        if self.stop.is_set():
            return
        if self._superseded():
            self._retire()
            return
        if not self.solo:
            self.collector.tick()
        # Handover may have happened during the Rex queries. Serialize the final label and tab
        # updates with the manifest change, so an in-flight poll finishes before the successor starts.
        bus = self.ctx.get("bus_dir")
        with runs.locked_run(bus) if bus else contextlib.nullcontext():
            current = not self._superseded()
            if current:
                self._sync_labels()
        if current:
            self._sync_project_link()   # after the run lock is let go: a busy projects/ lock never holds a handover
        else:
            self._retire()

    def _sync_labels(self):
        marks = {"working": "●", "blocked": "!", "idle": "·", "done": "✓"}
        labels = []
        for worker in (() if self.solo else self.collector.workers() or []):
            text = f"{marks.get(worker.get('agent_status', 'unknown'), '?')}{worker.get('name') or '?'}"
            if worker.get("context_status") == "ok" and isinstance(worker.get("context_percent"), (int, float)):
                text += f" {int(round(worker['context_percent']))}%"
            labels.append(text)
        suffix = " · " + ", ".join(labels) if labels else ""
        topic = self._rename("conductor", self.ctx.get("window_id"), self.topic(self.ctx.get("bus_dir")))
        self.last_topic = topic
        if self.solo:
            topic = "Solo · " + topic
            entry = core.context_state(self.ctx.get("bus_dir"), "solo", "", self.ctx["block_id"]) or {}
            if entry.get("status") == "ok" and isinstance(entry.get("percent_used"), (int, float)):
                suffix = f" · {round(entry['percent_used'])}%"
        new_label = core.conductor_label(topic, suffix, env=self.host.env)
        if new_label != self.last_label and self.host.label(self.ctx, self.ctx["block_id"], new_label):
            self.last_label = new_label
        if not self.solo:
            self._rename("worker", self.collector.worker_window(), f"{topic[:120]} workers")

    def _sync_project_link(self):
        """Keeps the readable link in <state>/projects/ in step with the run. The signal is the change time
        of brief.md, board.md and the manifest (three stat calls per beat, no reading, no scanning of
        projects/), never a shortened title. It counts as seen only after the sync went through: a failed
        or busy attempt is made again 30 seconds later, and the first one also brings projects/ up for all
        runs of an older state directory. Best effort: never disturbs the label."""
        bus_dir = self.ctx.get("bus_dir")
        state = runs.state_of(bus_dir)
        now = self.host._now()
        if not state or now < self._link_retry:
            return

        def stamp(path):
            try:
                return os.stat(path).st_mtime_ns
            except OSError:
                return None

        signature = tuple(stamp(path) for path in (
            protocol.bus_file(bus_dir, protocol.BRIEF_FILE), protocol.bus_file(bus_dir, protocol.BOARD_FILE),
            os.path.join(bus_dir, runs.MANIFEST)))
        if signature == self._link_sig:
            return
        if runs.refresh_project_links(state, bus_dir):
            self._link_sig = signature
        else:
            self._link_retry = now + 30.0

    def _rename(self, role, window_id, desired):
        desired = desired[:128]
        current = "" if self.solo else self.collector.window_label(window_id)
        if current is None:
            return desired
        bus_dir = self.ctx.get("bus_dir")
        previous = last_tab_name(bus_dir, role)
        if current == desired:
            if not previous:
                remember_tab(bus_dir, role, desired)
            return desired
        if not automatic_tab(current, previous):
            return current
        now = self.host._now()
        if now >= self._rename_blocked.get(window_id, 0):
            # The collector can still show the label from before a user's edit.
            try:
                windows = self.host.session(self.ctx).get("windows") or []
                current = next(w.get("label") or "" for w in windows if w.get("window_id") == window_id)
            except (core.HostError, StopIteration):
                return desired
            if current != desired:
                if not automatic_tab(current, previous):
                    return current
                if not self.host.window_name(self.ctx, window_id, desired):
                    self._rename_blocked[window_id] = now + 30.0
                    return desired
            if current != desired or not previous:
                remember_tab(bus_dir, role, desired)
            self.collector.set_window_label(window_id, desired)
        return desired

    def poll(self):
        self._thread = threading.current_thread()
        try:
            while not self.stop.is_set():
                try:
                    self.sync_once()
                except Exception:
                    pass  # an error in one beat ends neither the conductor nor the collector
                self.stop.wait(COLLECTOR_INTERVAL_S)
        finally:
            self.collector.close()

    def close(self):
        """Stops the collector and waits briefly for the label thread to end."""
        self.stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
