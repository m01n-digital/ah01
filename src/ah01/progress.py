"""Live progress of the running workers, for the board (`ah01 --board`).

Read only: no Rex call and no write to board.md or the run. The board asks `WorkerTracker.poll()` every
second or so and shows one line per worker under the ⟳ item it belongs to (or in a LIVE section).

Where the facts come from, in this order:
  rex-status-snapshot.json   the conductor's collector: status, blocked kind, context percent, the
                             client's own activity line (claude). Used while it is at most 15 s old.
  workers.json               fallback without a fresh snapshot: workers whose process is alive, and when
                             the current task was given (created_at, last_prompt_at).
  .ctx/<name>.json           names the transcript of the client (agy, claude, codex, pi), only used when its
                             block_id is the block of the worker: a new worker with the same name never
                             inherits an old transcript.
  the transcript itself      read incrementally and only its new complete lines: the last tool calls, how
                             many of them, and a real step list where the client keeps one (agy
                             update_steps, claude TodoWrite/TaskCreate/TaskUpdate, codex update_plan).
                             A Pi worker's session file also gives its context against the context window
                             stored in .ctx (Pi keeps no step list).

Nothing is estimated: no percentages for the steps, only what the client wrote. Everything read from a
transcript is stripped of terminal control sequences before it is shown.
"""
import json
import os
import re
import stat
import time
import unicodedata

from . import _platform, core, host_rex, runs
from .i18n import t

SNAPSHOT_MAX_AGE_S = 15.0        # an older collector state is not trusted: workers.json decides then
QUIET_S = 120                    # a working client that wrote nothing for this long is shown as quiet
FIRST_TAIL_BYTES = 2 * 1024 * 1024   # a file that is bigger when first opened is only read from its end
TAIL_BYTES = core.ROLLOUT_READ_LIMIT  # ... the last 8 MB, from the first line break on
MAX_PARSE_BYTES = 1024 * 1024    # longer lines (api blobs, tool output) are never parsed
TEXT_MAX = 160
CLOCK_SLACK_S = 5                # a snapshot written this much "in the future" still counts as fresh
NAME_MAX = 120                   # as long as a name that --spawn accepts and runs.ctx_key keeps apart
BAR_CELLS = 6
BAR_MIN_COLUMNS = 36             # narrower columns show "2/4" without the bar
TEXT_MIN_COLUMNS = 16            # the text of a line keeps this much before time, tools and context stay
SEPARATOR = " · "

STATUS_MAP = {"working": "working", "idle": "idle", "done": "done", "blocked": "blocked"}
STEP_STATUS = {"done": "done", "completed": "done", "skipped": "done", "in_progress": "active",
               "active": "active", "running": "active"}   # anything else is a step still to do


# ---------------------------------------------------------------------------
# Texts from foreign files
# ---------------------------------------------------------------------------

CONTROLS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(value, limit=TEXT_MAX):
    """One line of plain text: no escape sequences, no control or format characters, single spaces."""
    if not isinstance(value, str):
        return ""
    text = CONTROLS.sub(" ", core.TERMINAL_SEQUENCES.sub("", value))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return " ".join(text.split())[:limit]


def _basename(path):
    return clean(os.path.basename(str(path).rstrip("/"))) if isinstance(path, str) else ""


HEREDOC = re.compile(r"\s*<<-?\s*['\"]?\w+['\"]?.*$")
ENV_PREFIX = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+")
BARE_INTERPRETER = re.compile(r"^(?:env\s+)?(?:python3?|node|bash|sh|zsh|ruby|perl)(?:\s+-\S*)*$")


def _command_line(command):
    """The first real line of a shell command, without a leading `cd dir &&`, variable assignments and
    the marker of a here-document."""
    if isinstance(command, list):
        command = command[-1] if command else ""
    for line in str(command or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            line = ENV_PREFIX.sub("", HEREDOC.sub("", re.sub(r"^cd\s+\S+\s*&&\s*", "", line)))
            return clean(line)
    return ""


def _tool_text(turn, ts, text):
    """A step that ran a command. A bare interpreter (a script on stdin) says nothing: it is counted, and
    the last line that said something stays."""
    if not text or (BARE_INTERPRETER.match(text) and turn["activity"]):
        turn["tools"] += 1
        _touch(turn, ts)
    else:
        _tool(turn, ts, ("text", text))


JS_COMMAND = re.compile(r"""cmd\s*:\s*(["'`])(.*?)(?<!\\)\1""", re.S)
JS_CODE = re.compile(r"\s*(?:const|let|var|for|await|text|tools|//)\b")
JS_LIST = re.compile(r"""\[\s*(["'`])(.*?)(?<!\\)\1""", re.S)


def _exec_summary(code):
    """What a codex `exec` call (JavaScript around shell commands) runs first, as a short command."""
    code = code if isinstance(code, str) else ""
    found = JS_COMMAND.search(code) or JS_LIST.search(code)
    if not found and JS_CODE.match(code):
        return ""                                   # script logic and no command: nothing to say
    return _command_line((found.group(2) if found else code).split("\\n")[0])


def _first_sentence(text):
    text = clean(text, 400)
    return clean(re.split(r"(?<=[.!?:])\s", text, maxsplit=1)[0], 120)


def _steps(raw, title_key, status_key):
    """[(title, "done" | "active" | "pending")] or None. A list that was cut off into a string stays out."""
    if not isinstance(raw, list):
        return None
    steps = []
    for entry in raw:
        if isinstance(entry, dict):
            title = clean(entry.get(title_key), 80)
            if title:
                steps.append((title, STEP_STATUS.get(str(entry.get(status_key)).lower(), "pending")))
    return steps or None


# ---------------------------------------------------------------------------
# Transcripts: one parser per client, each fed with whole lines
# ---------------------------------------------------------------------------

def _new_turn(keep=None):
    turn = {"start": None, "last_ts": None, "tools": 0, "activity": None, "act_ts": None, "steps": None,
            "tasks": {}, "task_seq": 0, "full": False, "context": None, "limit": None, "start_model": None,
            "model": None}
    turn.update(keep or {})
    return turn


def _reset(turn, ts):
    """A new prompt: everything counts from here (what was read of the file as a whole stays)."""
    turn.update(_new_turn({"task_seq": turn["task_seq"], "full": turn["full"], "context": turn["context"],
                           "limit": turn["limit"], "start_model": turn["start_model"], "model": turn["model"]}),
                start=ts, last_ts=ts)


def _touch(turn, ts):
    if ts is not None and (turn["last_ts"] is None or ts > turn["last_ts"]):
        turn["last_ts"] = ts


def _say(turn, ts, activity):
    turn["activity"], turn["act_ts"] = activity, ts
    _touch(turn, ts)


def _tool(turn, ts, activity):
    turn["tools"] += 1
    _say(turn, ts, activity)


def _loads(line):
    """A line as a dict, or None. Deeply nested brackets in a line (RecursionError) are no reason to
    stop reading the transcript."""
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _stamp(match):
    return core.timestamp(match.group(1).decode("ascii", "replace")) if match else None


AGY_PROMPT = re.compile(rb'"type"\s*:\s*"USER_INPUT"')
AGY_STAMP = re.compile(rb'"created_at"\s*:\s*"([^"]+)"')


def _agy_activity(name, args):
    path = _basename(args.get("Path") or args.get("path") or args.get("AbsolutePath"))
    if name == "run_command":
        return ("text", clean(args.get("toolSummary")) or _command_line(args.get("CommandLine")) or name)
    if name in ("read_file", "view_file") and path:
        return ("read", path)
    if name in ("edit_file", "replace_file_content") and path:
        return ("edit", path)
    if name in ("write_file", "write_to_file") and path:
        return ("write", path)
    if name == "search_web" and clean(args.get("query")):
        return ("search", clean(args.get("query")))
    return ("text", clean(name.replace("_", " ")))


def _agy(line, turn):
    if AGY_PROMPT.search(line, 0, 300):
        _reset(turn, _stamp(AGY_STAMP.search(line, 0, 1000)))
        return
    if b'"tool_calls"' not in line or len(line) > MAX_PARSE_BYTES:
        return
    obj = _loads(line)
    if not obj or obj.get("type") != "PLANNER_RESPONSE" or not isinstance(obj.get("tool_calls"), list):
        return
    ts = core.timestamp(obj.get("created_at"))
    for call in obj["tool_calls"]:
        name = call.get("name") if isinstance(call, dict) else None
        if not isinstance(name, str):
            continue
        args = call.get("args") if isinstance(call.get("args"), dict) else {}
        if name == "update_steps":
            steps = _steps(args.get("steps"), "title", "status")
            if steps:
                turn["steps"] = steps
                _touch(turn, ts)
        else:
            _tool(turn, ts, _agy_activity(name, args))


CLAUDE_USER = re.compile(rb'"type"\s*:\s*"user"')
CLAUDE_RESULT = re.compile(rb'"type"\s*:\s*"tool_result"')
CLAUDE_STAMP = re.compile(rb'"timestamp"\s*:\s*"([^"]+)"')
CLAUDE_SYSTEM_TEXT = ("<task-notification", "<system-reminder", "<local-command", "<command-")


def _claude_activity(name, inp):
    path = _basename(inp.get("file_path") or inp.get("notebook_path"))
    if name == "Bash":
        return ("text", clean(inp.get("description")) or _command_line(inp.get("command")) or name)
    if name == "Read" and path:
        return ("read", path)
    if name in ("Edit", "MultiEdit", "NotebookEdit") and path:
        return ("edit", path)
    if name == "Write" and path:
        return ("write", path)
    if name == "Grep" and clean(inp.get("pattern")):
        return ("search", clean(inp.get("pattern")))
    if name == "Glob" and clean(inp.get("pattern")):
        return ("files", clean(inp.get("pattern")))
    if name in ("Agent", "Task") and clean(inp.get("description")):
        return ("text", clean(inp.get("description")))
    return ("text", clean(name.split("__")[-1]))


def _claude_tasks(turn, ts, name, inp):
    """TaskCreate/TaskUpdate: ids are numbered in the order of creation, which is only known for a file
    that was read from its first line on. Anything else is left out rather than guessed."""
    if not turn["full"]:
        return
    if name == "TaskCreate":
        turn["task_seq"] += 1
        title = clean(inp.get("subject"), 80)
        if title:
            turn["tasks"][str(turn["task_seq"])] = (title, "pending")
    else:
        key = str(inp.get("taskId"))
        task = turn["tasks"].get(key)
        if task and inp.get("status") == "deleted":
            del turn["tasks"][key]
        elif task and isinstance(inp.get("status"), str):
            turn["tasks"][key] = (task[0], STEP_STATUS.get(inp["status"], "pending"))
    turn["steps"] = list(turn["tasks"].values()) or None
    _touch(turn, ts)


def _claude_prompt(obj):
    """True for a prompt a person gave, False for tool results and for what the client injects."""
    if obj.get("isMeta") or not isinstance(obj.get("message"), dict):
        return False
    content = obj["message"].get("content")
    if isinstance(content, list):
        if any(isinstance(part, dict) and part.get("type") == "tool_result" for part in content):
            return False
        content = next((part.get("text") for part in content if isinstance(part, dict)), "")
    return isinstance(content, str) and not content.lstrip().startswith(CLAUDE_SYSTEM_TEXT)


def _claude(line, turn):
    user = CLAUDE_USER.search(line, 0, 1500) is not None
    if user and CLAUDE_RESULT.search(line, 0, 3000):
        return                                  # a tool result: the most common and the biggest lines
    if len(line) > MAX_PARSE_BYTES:
        if user:                                # too big to read: a prompt with a pasted file
            at = line.rfind(b'"timestamp"')     # the one of the line itself stands after its message
            _reset(turn, _stamp(CLAUDE_STAMP.search(line, at) if at >= 0 else None))
        return
    if not user and b'"tool_use"' not in line:
        return
    obj = _loads(line)
    if not obj or obj.get("isSidechain") is True:
        return
    ts = core.timestamp(obj.get("timestamp"))
    if obj.get("type") == "user":
        if _claude_prompt(obj):
            _reset(turn, ts)
        return
    message = obj.get("message")
    content = message.get("content") if obj.get("type") == "assistant" and isinstance(message, dict) else None
    for part in content if isinstance(content, list) else ():
        if not isinstance(part, dict) or part.get("type") != "tool_use" or not isinstance(part.get("name"), str):
            continue
        name, inp = part["name"], part.get("input") if isinstance(part.get("input"), dict) else {}
        if name == "TodoWrite":
            steps = _steps(inp.get("todos"), "content", "status")
            if steps:
                turn["steps"] = steps
                _touch(turn, ts)
        elif name in ("TaskCreate", "TaskUpdate"):
            _claude_tasks(turn, ts, name, inp)
        else:
            _tool(turn, ts, _claude_activity(name, inp))


CODEX_PROMPT = re.compile(rb'"type"\s*:\s*"task_started"')
CODEX_STAMP = re.compile(rb'"timestamp"\s*:\s*"([^"]+)"')
CODEX_QUIET_CALLS = ("wait", "write_stdin")      # waiting for another command is no step of its own


def _codex_context(line, turn):
    """The context percent of a token_count line (the last request against the window), kept across
    prompts: the one place the fallback gets this number from, so the rollout is opened only once."""
    try:
        state = core._token_line(line)
    except RecursionError:
        return
    if state and state["used"] is not None and state["used"] >= 0 and state["limit"]:
        turn["context"] = round(state["used"] / state["limit"] * 100, 1)


def _codex(line, turn):
    if CODEX_PROMPT.search(line, 0, 600):
        _reset(turn, _stamp(CODEX_STAMP.search(line, 0, 200)))
        return
    if b'"token_count"' in line and len(line) <= MAX_PARSE_BYTES:
        _codex_context(line, turn)
        return
    if len(line) > MAX_PARSE_BYTES or not (b'"custom_tool_call"' in line or b'"function_call"' in line
                                            or b'"commentary"' in line):
        return
    obj = _loads(line)
    payload = obj.get("payload") if obj else None
    if not isinstance(payload, dict):
        return
    ts, kind, name = core.timestamp(obj.get("timestamp")), payload.get("type"), payload.get("name")
    if kind == "message":
        parts = payload.get("content")
        if payload.get("role") == "assistant" and payload.get("phase") == "commentary" and isinstance(parts, list):
            sentence = _first_sentence(next((p.get("text") for p in parts if isinstance(p, dict) and p.get("text")), ""))
            if sentence:
                _say(turn, ts, ("text", sentence))
    elif kind == "custom_tool_call" and isinstance(name, str):
        _tool_text(turn, ts, _exec_summary(payload.get("input")) if name == "exec" else clean(name))
    elif kind == "function_call" and isinstance(name, str) and name not in CODEX_QUIET_CALLS:
        try:
            args = json.loads(payload.get("arguments") or "{}")
        except (ValueError, TypeError, RecursionError):
            args = {}
        args = args if isinstance(args, dict) else {}
        if name == "update_plan":
            steps = _steps(args.get("plan"), "step", "status")
            if steps:
                turn["steps"] = steps
                _touch(turn, ts)
        else:
            _tool_text(turn, ts, _command_line(args.get("cmd") or args.get("command")) or clean(name))


PI_HEAD = 600                                     # role and timestamp stand near the start of a Pi line
PI_ROLE = re.compile(rb'"role"\s*:\s*"(user|assistant|toolResult)"')
PI_STAMP = re.compile(rb'"timestamp"\s*:\s*"([^"]+)"')
PI_PATH_TOOLS = {"read": "read", "edit": "edit", "write": "write", "ls": "files"}
PI_PATTERN_TOOLS = {"grep": "search", "find": "files"}


def _pi_call(turn, ts, name, args):
    """One toolCall of a Pi assistant message (parameter names as Pi's built-in tools have them)."""
    if name == "bash":
        _tool_text(turn, ts, _command_line(args.get("command")) or "bash")
    elif name in PI_PATH_TOOLS and _basename(args.get("path")):
        _tool(turn, ts, (PI_PATH_TOOLS[name], _basename(args.get("path"))))
    elif name in PI_PATTERN_TOOLS and clean(args.get("pattern")):
        _tool(turn, ts, (PI_PATTERN_TOOLS[name], clean(args.get("pattern"))))
    else:
        _tool(turn, ts, ("text", clean(name)))


def _pi(line, turn):
    """A line of a Pi session file (--session): a user message starts a turn, the toolCalls of an assistant
    message are its steps, and its usage is the context against the window of its model: the start model
    keeps the window stored in .ctx, another one (the message's own provider/model, otherwise the last
    model_change) gets its window from Pi's models.json, or none. Everything else (session header,
    compactions, tool results) says nothing here."""
    if b'"model_change"' in line[:PI_HEAD] and len(line) <= MAX_PARSE_BYTES:
        obj = _loads(line)
        if obj and obj.get("type") == "model_change":
            turn["model"] = core.pi_change_model(obj) or core.PI_UNKNOWN_MODEL
            return
    role = PI_ROLE.search(line, 0, PI_HEAD)
    if role is None or role.group(1) == b"toolResult":
        return
    if len(line) > MAX_PARSE_BYTES:
        if role.group(1) == b"user":            # too big to read: a prompt with a pasted file
            _reset(turn, _stamp(PI_STAMP.search(line, 0, PI_HEAD)))
        return
    obj = _loads(line)
    message = obj.get("message") if obj and obj.get("type") == "message" else None
    if not isinstance(message, dict):
        return
    ts = core.timestamp(obj.get("timestamp"))
    if message.get("role") == "user":
        _reset(turn, ts)
        return
    if message.get("role") != "assistant":
        return
    content = message.get("content")
    for part in content if isinstance(content, list) else ():
        if isinstance(part, dict) and part.get("type") == "toolCall" and isinstance(part.get("name"), str):
            _pi_call(turn, ts, part["name"], part.get("arguments") if isinstance(part.get("arguments"), dict) else {})
    used = core.pi_usage(message)
    if used is not None:
        limit = core.pi_limit(core.pi_message_model(message) or turn["model"], turn["start_model"], turn["limit"])
        turn["context"] = round(used / limit * 100, 1) if limit else None


PARSERS = {"agy": _agy, "claude": _claude, "codex": _codex, "pi": _pi}


# ---------------------------------------------------------------------------
# Reading a transcript: only what is new, never anything that is not a regular file
# ---------------------------------------------------------------------------

# O_BINARY: without it Windows changes line breaks while reading, and every offset would be wrong.
OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
              | getattr(os, "O_BINARY", 0))


def _read_range(path, ident, start):
    """The bytes from start to the end of a regular file that still is the file `ident` names, with its
    fstat(), or None. Opened without blocking, so a FIFO put in place of a transcript is refused
    instead of waited for."""
    fd = os.open(path, OPEN_FLAGS)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (info.st_dev, info.st_ino) != ident:
            return None
        chunks, offset = [], start
        while offset < info.st_size:
            chunk = _platform.pread(fd, min(info.st_size - offset, 1 << 20), offset)
            if not chunk:
                break
            chunks.append(chunk)
            offset += len(chunk)
        return b"".join(chunks), info
    finally:
        os.close(fd)


def _advance(feed, path, agent, limit=None, start_model=None):
    """The feed of a transcript after reading what was added since the last call.

    feed is None or the state of the last call: (dev, ino, offset, size, mtime_ns) and the turn. With the
    same stat() as before, nothing is read. A file that is replaced or cut starts again. The first time a
    big file is seen, only its end is read, from the first line break on. limit is the context window a
    Pi worker's .ctx names (its session file has none), otherwise None."""
    info = os.stat(path)
    if not stat.S_ISREG(info.st_mode):
        return None                                # a FIFO, a device, a directory: never opened
    ident = (info.st_dev, info.st_ino)
    if feed is None or feed["path"] != path or feed["ident"] != ident or info.st_size < feed["offset"]:
        feed = {"path": path, "agent": agent, "ident": ident, "offset": 0, "size": None, "mtime_ns": None,
                "turn": _new_turn(), "seen": False}
    if (info.st_size, info.st_mtime_ns) == (feed["size"], feed["mtime_ns"]):
        return feed
    first, start = not feed["seen"], feed["offset"]
    tail = (first and info.st_size > FIRST_TAIL_BYTES) or info.st_size - start > TAIL_BYTES
    if tail:
        start = max(0, info.st_size - TAIL_BYTES)
    got = _read_range(path, ident, start)
    if got is None:
        return None
    data, opened = got
    feed.update(size=opened.st_size, mtime_ns=opened.st_mtime_ns, seen=True)
    if tail:
        feed["turn"] = _new_turn()                 # lines were skipped: the turn so far is not known
        if start > 0:                              # the end of a file begins inside a line
            cut = data.find(b"\n")
            if cut < 0:                            # not one line break in all of it: nothing to read
                feed["offset"] = start + len(data)
                return feed
            start, data = start + cut + 1, data[cut + 1:]
    if first:
        feed["turn"]["full"] = start == 0          # task ids are only known for a file read from line 1
    feed["turn"]["limit"] = limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else None
    feed["turn"]["start_model"] = start_model if isinstance(start_model, str) and start_model else None
    end = data.rfind(b"\n") + 1                    # only whole lines: the rest is read again next time
    feed["offset"] = start + end
    parse = PARSERS[agent]
    for raw in data[:end].split(b"\n"):
        if raw.strip():
            parse(raw, feed["turn"])
    return feed


# ---------------------------------------------------------------------------
# The workers of a run
# ---------------------------------------------------------------------------

def bus_dir_for_board(path):
    """The run folder a board file lies in (it has .session.json and .runtime/), otherwise None: a
    checklist of its own such as TODO.md costs nothing here, and Rex is never asked."""
    try:
        folder = os.path.dirname(os.path.realpath(path))
    except (OSError, ValueError):
        return None
    if os.path.isfile(os.path.join(folder, runs.MANIFEST)) and os.path.isdir(os.path.join(folder, runs.RUNTIME)):
        return folder
    return None


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value else None


def _fresh_snapshot(bus_dir, now):
    """The workers of the collector's state, or None if it is missing, too old or reports an error."""
    try:
        with open(core.runtime(bus_dir, host_rex.SNAPSHOT_NAME), encoding="utf-8") as handle:
            state = json.load(handle)
        age = now - float(state["written_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    workers = state.get("workers") if isinstance(state, dict) else None
    if state.get("error") or not isinstance(workers, list) or not -CLOCK_SLACK_S <= age <= SNAPSHOT_MAX_AGE_S:
        return None
    return workers


def load_workers(bus_dir, now):
    """The living workers of the run as dicts: the fresh snapshot, enriched from workers.json, otherwise
    workers.json alone with the workers whose process still runs (their status comes from the transcript)."""
    registry = runs.read_registry(bus_dir)
    snapshot = _fresh_snapshot(bus_dir, now)
    found = []
    if snapshot is not None:
        entries = [(entry.get("block_id"), entry, "snapshot") for entry in snapshot if isinstance(entry, dict)]
    else:
        entries = [(bid, reg, "registry") for bid, reg in registry.items()
                   if isinstance(reg, dict) and runs.pid_alive(reg.get("pid"))]
    for bid, entry, source in entries:
        if not isinstance(bid, str):
            continue
        reg = registry.get(bid) if isinstance(registry.get(bid), dict) else {}
        name = clean(entry.get("name") or reg.get("name") or entry.get("label") or "", NAME_MAX)
        if not name:
            continue
        stamps = [_number(src.get(key)) for src in (reg, entry) for key in ("last_prompt_at", "created_at")]
        worker = {"block_id": bid, "name": name, "source": source,
                  "agent": entry.get("agent") or reg.get("agent"),
                  "status": STATUS_MAP.get(entry.get("agent_status"), "unknown") if source == "snapshot" else None,
                  "blocked_kind": clean(entry.get("blocked_kind"), 24), "updated_ts": core.timestamp(entry.get("updated_at")),
                  "prompt_ts": max([ts for ts in stamps if ts is not None], default=None),
                  "program_msg": clean(entry.get("program_msg")), "context_percent": None}
        worker["context_percent"] = _number(entry.get("context_percent")) if source == "snapshot" \
            else _stored_percent(bus_dir, worker)
        found.append(worker)
    return found


def _stored_percent(bus_dir, worker):
    """The context percent a hook stored for this very block, or None. Only the small .ctx file is read:
    core.context_fields would open the rollout of a codex worker, which this module reads on its own and
    only as a regular file (see _advance)."""
    entry = runs.read_ctx(bus_dir, runs.ctx_key("worker", worker["name"], worker["block_id"]))
    if not entry or entry.get("block_id") != worker["block_id"] or entry.get("status") != "ok":
        return None
    return _number(entry.get("percent_used"))


class WorkerTracker:
    """Follows the workers of one run. Holds the read position of every transcript, so a poll costs
    one stat() per worker and reads only what was appended."""

    def __init__(self):
        self.feeds = {}

    def _follow(self, bus_dir, worker):
        bid = worker["block_id"]
        ctx = runs.read_ctx(bus_dir, runs.ctx_key("worker", worker["name"], bid))
        agent = worker["agent"] if worker["agent"] in PARSERS else (ctx or {}).get("agent")
        path = (ctx or {}).get("transcript_path") or (ctx or {}).get("rollout_path")
        if not ctx or ctx.get("block_id") != bid or agent not in PARSERS or not isinstance(path, str) \
                or not os.path.isabs(path):
            self.feeds.pop(bid, None)
            return None
        try:
            feed = _advance(self.feeds.get(bid), path, agent, ctx.get("limit"), ctx.get("model"))
        except (OSError, ValueError, RecursionError):
            feed = None
        if feed is None:
            self.feeds.pop(bid, None)
        else:
            self.feeds[bid] = feed
        return feed

    def poll(self, bus_dir, now=None):
        """One view per living worker (see _view), in the order of the collector."""
        now = time.time() if now is None else now
        workers = load_workers(bus_dir, now)
        views = [_view(worker, self._follow(bus_dir, worker), now) for worker in workers]
        for gone in set(self.feeds) - {worker["block_id"] for worker in workers}:
            del self.feeds[gone]
        return views


def _context(worker, feed):
    """The context percent: the collector's own value from a snapshot. Without one (workers.json alone) a
    codex rollout that was followed gives the newest measurement, otherwise what a hook stored."""
    measured = feed["turn"]["context"] if feed and worker["source"] == "registry" else None
    return measured if measured is not None else worker["context_percent"]


def _view(worker, feed, now):
    """What the board needs to know about one worker, as plain values."""
    prompt_ts = worker["prompt_ts"]
    turn = feed["turn"] if feed else None
    # A turn that ends before the current prompt is the previous task: its data does not belong here, however
    # shortly before the prompt it ended. Nothing of it shows until an event after the prompt arrives.
    if turn and (turn["last_ts"] is None or (prompt_ts is not None and turn["last_ts"] < prompt_ts)):
        turn = None
    activity = turn["activity"] if turn else None
    msg = worker["program_msg"]
    if worker["agent"] == "pi" and msg == worker["name"]:
        msg = ""                                    # Pi's status message is only its session name
    updated = worker["updated_ts"]
    current = msg and (prompt_ts is None or (updated or 0) >= prompt_ts)   # not from an earlier task
    if current and (activity is None or (worker["agent"] == "claude" and updated is not None
                                          and updated >= (turn["act_ts"] or 0))):
        activity = ("text", msg)
    last = max([ts for ts in ((feed["mtime_ns"] / 1e9) if feed else None, worker["updated_ts"], prompt_ts)
                if ts is not None], default=None)
    quiet = max(0.0, now - last) if last is not None else None
    status = worker["status"] or ("working" if quiet is not None and quiet < QUIET_S else "unknown")
    return {"block_id": worker["block_id"], "name": worker["name"], "agent": worker["agent"], "status": status,
            "blocked_kind": worker["blocked_kind"], "started": prompt_ts or (turn["start"] if turn else None),
            "quiet_s": quiet, "activity": activity, "tools": turn["tools"] if turn else 0,
            "steps": turn["steps"] if turn else None, "context_percent": _context(worker, feed)}


# ---------------------------------------------------------------------------
# Assigning workers to the items of the board
# ---------------------------------------------------------------------------

def _mentions(text, name):
    return re.search(r"(?<![A-Za-z0-9_-])" + re.escape(name) + r"(?![A-Za-z0-9_-])", text, re.I) is not None


def match_workers(items, workers):
    """(workers per item id, workers without an item), deterministic and without a change to the board.

    items are the open ⟳ items in file order. 1. A worker belongs to the first item that names it (the
    name as a whole word). 2. If exactly one worker and exactly one item are left, they belong together.
    3. Whoever is left goes into the LIVE section."""
    by_item, rest = {}, list(workers)
    for item in items:
        named = [worker for worker in rest if _mentions(item["text"], worker["name"])]
        if named:
            by_item[item["id"]] = named
            rest = [worker for worker in rest if worker not in named]
    open_items = [item for item in items if item["id"] not in by_item]
    if len(rest) == 1 and len(open_items) == 1:
        by_item[open_items[0]["id"]], rest = rest, []
    return by_item, rest


# ---------------------------------------------------------------------------
# The line of one worker
# ---------------------------------------------------------------------------

def duration(seconds):
    """Calm in the display: 10 second steps below a minute, then 3m, then 1h 05m."""
    seconds = max(0, int(seconds))
    if seconds < 10:
        return "<10s"
    if seconds < 60:
        return f"{seconds // 10 * 10}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


def activity_text(activity):
    kind, arg = activity
    if kind == "read":
        return t("read {name}", name=arg)
    if kind == "edit":
        return t("edit {name}", name=arg)
    if kind == "write":
        return t("write {name}", name=arg)
    if kind == "search":
        return t("search: {query}", query=arg)
    if kind == "files":
        return t("files: {query}", query=arg)
    return arg


def _bar(b, steps):
    """The steps as cells: ▓ for the one in progress, █ done, ░ to do. Up to six steps one cell each,
    more steps share the six cells. Counts only what the client reports."""
    states = [state for _, state in steps]
    if len(states) > BAR_CELLS:
        done = states.count("done")
        done_cells = max(1 if done else 0, done * BAR_CELLS // len(states))
        states = ["done"] * done_cells + (["active"] if "active" in states and done_cells < BAR_CELLS else [])
        states += ["pending"] * (BAR_CELLS - len(states))
    glyph = {"done": (b.DONE, "█"), "active": (b.ACTIVE_BULLET, "▓"), "pending": (b.BOX, "░")}
    return [(glyph[state][1], glyph[state][0]) for state in states]


def _step_line(b, steps, colw):
    """(head segments, active step title) of a worker that keeps a step list."""
    done = sum(1 for _, state in steps if state == "done")
    current = next((title for title, state in steps if state == "active"), None) \
        or next((title for title, state in steps if state == "pending"), steps[-1][0])
    bar = _bar(b, steps) + [(" ", "")] if colw >= BAR_MIN_COLUMNS else []
    return bar + [(f"{done}/{len(steps)}", "")], current


def format_progress_line(view, colw, now, loose=False):
    """The one-line display of a worker, at most `colw` columns, 16 colour codes only.

    Under its item:  `  ↳ …`. In the LIVE section (loose=True): `<name>: …`. The most important parts stay
    when the column is narrow: first the context percent goes, then the tool count, then the time."""
    from . import board as b   # the board imports this module, so the import cannot be at the top
    colw = max(1, colw)
    status, started = view["status"], view.get("started")
    elapsed = duration(now - started) if started else None
    percent = view.get("context_percent")
    ctx = f"{round(percent)}%" if percent is not None else None
    head, body, tails = [], "", []
    if status == "blocked":
        kind = view.get("blocked_kind")
        head = [("! " + t("blocked") + (f" ({kind})" if kind else ""), b.HIGHLIGHT)]
        tails = [(elapsed, 1, 0)]
    elif status == "done":
        head = [("✓ " + t("finished"), b.DONE)]
        tails = [(elapsed, 1, 0), (ctx, 3, 1)]
    elif status == "working" and (view.get("quiet_s") or 0) >= QUIET_S:
        head = [("⚠ " + t("quiet {age}", age=duration(view["quiet_s"])), b.HIGHLIGHT)]
        body = activity_text(view["activity"]) if view.get("activity") else ""
        tails = [(elapsed, 1, 0)]
    elif status == "working" and view.get("steps") and len(view["steps"]) >= 2:
        head, body = _step_line(b, view["steps"], colw)
        tails = [(elapsed, 1, 0), (ctx, 3, 1)]
    elif status == "working":
        body = activity_text(view["activity"]) if view.get("activity") else \
            (t("starting…") if started is not None and now - started < 60 else t("working"))
        tails = [(f"{view['tools']}×" if view.get("tools") else None, 2, 0), (elapsed, 1, 1), (ctx, 3, 2)]
    else:
        head = [(t("waiting"), b.DIM)]
        tails = [(elapsed, 1, 0), (ctx, 3, 1)]
    lead = [("  ↳ ", b.DIM)] if not loose else [(b.fit(view["name"], max(4, colw // 3)), ""), (": ", b.DIM)]
    return _assemble(b, lead, head, body, [tail for tail in tails if tail[0]], colw)


def _assemble(b, lead, head, body, tails, colw):
    """Puts the parts together in as many columns as there are: tails by priority, the text takes the rest."""
    def pieces_width(pieces):
        return sum(b.width(text) for piece in pieces for text, _ in piece) + len(SEPARATOR) * max(0, len(pieces) - 1)

    fixed = [head] if head else []
    room = colw - pieces_width([lead])
    kept = []
    for tail in sorted(tails, key=lambda tail: tail[1]):
        trial = fixed + ([[("x" * min(b.width(body), TEXT_MIN_COLUMNS), "")]] if body else []) + \
            [[(text, b.DIM)] for text, _, _ in sorted(kept + [tail], key=lambda tail: tail[2])]
        if pieces_width(trial) > room:
            break
        kept.append(tail)
    pieces = fixed + [[(text, b.DIM)] for text, _, _ in sorted(kept, key=lambda tail: tail[2])]
    if body:
        space = room - pieces_width(pieces) - (len(SEPARATOR) if pieces else 0)
        if space >= 2 or not pieces:
            pieces.insert(len(fixed), [(b.fit(body, max(1, space if pieces else room)), "")])
    out = "".join(style + text + b.RESET if style else text for text, style in lead)
    out += (b.DIM + SEPARATOR + b.RESET).join("".join(style + text + b.RESET if style else text
                                                       for text, style in piece) for piece in pieces)
    plain = b.ANSI.sub("", out)
    return out if b.width(plain) <= colw else b.DIM + b.fit(plain, colw) + b.RESET


def live_sig(views, now, colw=10 ** 4):
    """A value that only changes when the lines of the workers change as drawn at colw columns (their
    formatted values, not the clock). Wide, it covers every part a line can show. The board itself uses
    board.live_signature, which takes the lines as the screen really draws them."""
    return tuple((view["block_id"], format_progress_line(view, colw, now)) for view in views)
