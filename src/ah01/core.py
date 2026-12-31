"""Core of ah01: everything that is not a direct call to Rex.

Bus and run resolution, the worker registry, the layout plan, context state, quota, the model catalog,
question detection, the watch loop, the worker verbs, the start of a conductor or worker on the native
TTY, archiving and the command line. Calls to Rex go through an adapter (host_rex.RexHost); every
function that needs one takes it as a parameter, so tests can pass a fake.
"""
import contextlib
import datetime
import email.utils
import hashlib
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request

from . import __version__, _platform, agents, cards, config, events, i18n, pi_agent, protocol, runs, updater
from ._platform import fcntl   # None on Windows
from .agents import AGENT_MAP, VALID_AGENTS  # noqa: F401  (part of the core interface)
from .i18n import t
from .runs import RunError  # noqa: F401  (part of the core interface)

if not _platform.IS_WINDOWS:
    import termios

RETIRED_CONDUCTOR_PREFIXES = ("old", "alt")
BOARD_LABELS = {"board"}
GALLERY_LABELS = {"gallery"}
VIEWER_LABELS = BOARD_LABELS | GALLERY_LABELS
# A worker's agent_status is one of working, idle, done, blocked, unknown, error.
# "error" means the query failed. That is never "idle".
# Names reserved for viewers and the conductor. A worker may never be called like that, and a block
# with such a label is never adopted as a worker or closed.
RESERVED_NAMES = {"board", "ah01", "conductor", "dirigent"}


def conductor_prefix(cfg=None, env=None):
    return (cfg or config.load(env)).conductor_prefix


def conductor_label(topic, suffix="", cfg=None, env=None):
    return f"{conductor_prefix(cfg, env)} · {topic}{suffix}"[:120]


def retired_conductor_label(topic, lang=None):
    prefix = "alt" if (lang or i18n.language()) == "de" else "old"
    return f"{prefix} · {topic}"[:120]


def is_retired_conductor_label(label):
    return any((label or "").strip().startswith(prefix + " ·") for prefix in RETIRED_CONDUCTOR_PREFIXES)


def is_conductor_label(label, prefix=None, cfg=None, env=None):
    text = (label or "").strip()
    return not is_retired_conductor_label(text) and any(
        text == name or text.startswith(name + " ·")
        for name in (config.DEFAULT_CONDUCTOR_PREFIX, prefix or conductor_prefix(cfg, env)))


def is_reserved(label):
    """True for viewer and conductor labels."""
    text = (label or "").strip()
    if not text:
        return False
    return (text.lower() in VIEWER_LABELS or text.lower() in RESERVED_NAMES
            or is_retired_conductor_label(text) or is_conductor_label(text))


def is_just_a_number(name):
    """True for a name of digits without any letter ("1", "007", "1-2"). It says nothing about the task, so --spawn
    refuses it for a new worker. Only there: workers of older runs that carry one stay usable."""
    return any(c.isnumeric() for c in name) and not any(c.isalpha() for c in name)


class HostError(RuntimeError):
    """A query or action on Rex failed (timeout, exit != 0, invalid JSON)."""


class HostTimeout(HostError):
    """Rex did not answer in time. What it already did is unknown."""


class SpawnUncertain(HostError):
    """A spawn failed after the start was handed to Rex: a worker may already run in the new block."""


class RunLockError(HostError):
    """The run lock (spawn_lock with strict=True) could not be taken: nothing that needs it may happen."""


class UsageError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Bus path, write protection in a dry run, registry
# ---------------------------------------------------------------------------

dry_run = runs.dry_run


def resolve_bus_dir(env=None, window_id=None, explicit=None):
    """The one path resolution for conductor, workers, verbs and hook.

    1. an explicit --bus, 2. an inherited BUS_DIR, 3. the binding of the window in bindings/<window>.json.
    Returns None if there is no run for the window. Nothing is created here."""
    env = os.environ if env is None else env
    if explicit:
        return explicit
    inherited = env.get("BUS_DIR")
    if inherited:
        return inherited
    if not window_id:
        return None
    binding = runs.read_binding(runs.state_dir(env), window_id)
    return binding["bus_dir"] if binding else None


def runtime(bus_dir, name):
    """Path of a runtime file of the run (see runs.runtime_path)."""
    return runs.runtime_path(bus_dir, name)


def run_open(bus_dir):
    """False for an archived run: no runtime state is created there any more."""
    return bool(bus_dir) and (runs.read_manifest(bus_dir) or {}).get("status") != "archived"


def write_atomic(path, text, before_replace=None):
    """Writes through a temp file in the same directory and os.replace. Does nothing in a dry run.
    `before_replace` is called when only the replace is left to do: if it raises, `path` stays as it is."""
    if dry_run():
        return False
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        if before_replace:
            before_replace()
        _platform.replace_atomic(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def write_exclusive(path, text):
    """Writes a new file through a temp file and a hard link: all or nothing, and FileExistsError when the
    name is already taken, so of two concurrent writers exactly one creates it. Never replaces a file.
    On Windows a rename does it: there it refuses an existing target itself and needs no hard links, which
    FAT and exFAT do not know."""
    folder = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        if _platform.IS_WINDOWS:
            _platform.retry_sharing(os.rename, tmp, path)
        else:
            os.link(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def registry_load(bus_dir):
    """Reads workers.json. Read only, without a lock (os.replace is atomic)."""
    if not bus_dir:
        return {}
    return runs.read_registry(bus_dir)


def registry_update(bus_dir, mutate):
    """Read-modify-write of workers.json under an exclusive lock (workers.lock) and atomically.

    mutate(reg) changes the dict in place. Nothing is written in a dry run."""
    if dry_run() or not bus_dir:
        return False
    target = runtime(bus_dir, "workers.json")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    lock_fd = os.open(runtime(bus_dir, "workers.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _platform.lock_fd(lock_fd)
        reg = registry_load(bus_dir)
        mutate(reg)
        write_atomic(target, json.dumps(reg, ensure_ascii=False, indent=2))
    finally:
        os.close(lock_fd)
    return True


def set_role(env, worker, mode="team"):
    """Export exactly one marker. Only the team marker activates the conductor handbook."""
    for key in ("AH01_CONDUCTOR", "AH01_WORKER", "AH01_SOLO"):
        env.pop(key, None)
    if worker:
        env["AH01_WORKER"] = worker
    else:
        env["AH01_SOLO" if mode == "solo" else "AH01_CONDUCTOR"] = "1"


def checked_manifest(bus):
    """Only legacy, unmanaged buses may run without a manifest."""
    manifest = runs.read_manifest(bus)
    if manifest is None:
        if not bus or not (runs.state_of(os.path.realpath(bus)) or os.path.lexists(os.path.join(bus, runs.MANIFEST))):
            return None
    elif manifest.get("mode", "team") in ("solo", "team"):
        return manifest
    raise UsageError(t("Error: unreadable run manifest or unknown mode in {bus}.", bus=bus))


def require_team(bus, env=None):
    env = os.environ if env is None else env
    if env.get("AH01_SOLO") == "1" or (checked_manifest(bus) or {}).get("mode") == "solo":
        raise UsageError(t("Error: worker commands are unavailable in AH01 Solo."))


def worker_context(adapter):
    ctx = adapter.context(fresh=True)
    require_team(ctx.get("bus_dir"), getattr(adapter, "env", None))
    return ctx


def memory_disabled(bus_dir, env):
    return env.get("AH01_NO_MEMORY") == "1" or bool((runs.read_manifest(bus_dir) or {}).get("memory_disabled"))


def bus_argument(ctx):
    """`--bus <path>` for workers and successors, always explicit.

    A worker is told its run at spawn time, not through the window it sits in. Only that makes a
    separate worker tab possible and keeps the workers of an old run on their bus."""
    bus_dir = ctx.get("bus_dir")
    return ["--bus", bus_dir] if bus_dir else []


def belongs_to_run(worker, reg, bus_dir):
    """A target belongs to the run if it is registered or the bus has a task or result file for it."""
    if worker.get("block_id") in reg:
        return True
    if not bus_dir:
        return False
    for name in {worker.get("name"), worker.get("label")}:
        if name and "/" not in name:
            for prefix in ("task", "result"):
                if os.path.isfile(os.path.join(bus_dir, f"{prefix}-{name}.md")):
                    return True
    return False


# ---------------------------------------------------------------------------
# Layout in the conductor's window: one plan for the board and for every new worker
# ---------------------------------------------------------------------------

CONDUCTOR_SHARE = 0.65        # conductor on the left with 62 to 65 % width, the right column gets 35 %
CONDUCTOR_MIN_WIDTH = 0.60    # our splits never push the conductor below that
GALLERY_SHARE = 0.28
BOARD_SHARE = 0.25            # a board block at the top right keeps about 25 % height
MAX_WORKERS_IN_WINDOW = config.DEFAULT_MAX_WORKERS_IN_WINDOW
LAYOUT_TOLERANCE = 0.02


def conductor_stays_wide(rects, conductor, anchor, direction, new_share):
    """False if this split would push the conductor block horizontally below CONDUCTOR_MIN_WIDTH."""
    rect = rects.get(conductor)
    if anchor != conductor or direction not in ("right", "left") or rect is None:
        return True
    return rect["w"] * (1 - new_share) >= CONDUCTOR_MIN_WIDTH - 1e-9


def _worker_columns(right, row, board, conductor_rect):
    """Classify full-width rows and the two half-row columns, or return None for a custom layout."""
    tol = LAYOUT_TOLERANCE
    right_x = min(v["x"] for v in right.values())
    edge = max(v["x"] + v["w"] for v in right.values())
    right_w = edge - right_x
    if abs(right_x - (conductor_rect["x"] + conductor_rect["w"])) > tol:
        return None
    full, left, second = [], [], []
    for block in row:
        v = right[block]
        if abs(v["x"] - right_x) <= tol:
            if abs(v["w"] - right_w) <= tol:
                full.append(block)
            else:
                left.append(block)
        elif abs(v["x"] + v["w"] - edge) <= tol:
            second.append(block)
        else:
            return None
    if board in right and (board not in full or row[0] != board):
        return None
    if left or second:
        if not left or not second:
            return None
        col2_x = right[second[0]]["x"]
        if (any(abs(right[b]["x"] - col2_x) > tol for b in second)
                or any(abs(right[b]["x"] + right[b]["w"] - col2_x) > tol for b in left)):
            return None

    # Each column, including the full-width rows, must tile the same vertical span as the conductor.
    # Below the sixth worker the two columns can have different row heights.
    for column in (left, second):
        y = conductor_rect["y"]
        for b in sorted(full + column, key=lambda b: (right[b]["y"], b)):
            v = right[b]
            if abs(v["y"] - y) > tol or v["h"] <= 0:
                return None
            y = v["y"] + v["h"]
        if abs(y - (conductor_rect["y"] + conductor_rect["h"])) > tol:
            return None
    return [b for b in full if b != board], left, second


def plan_split(rects, conductor, board=None, what="worker", gallery=None):
    """Place a new worker, board or gallery in the conductor's window.

    rects      {block: {"x", "y", "w", "h"}} as shares of the window
    conductor  the block of the caller
    board      the block of the board, or None
    gallery    the block of an existing gallery, or None

    Returns anchor, direction ("right", "below" or "above"), new_share, kind ("standard" or "manual")
    and equalize. new_share is the share of the new block (0..1); the adapter converts it into the
    ratio of the Rex call. equalize names borders (upper block, lower block, share of the lower part)
    that make a worker stack of equal heights equal again after the split.

    In the standard layout the first three workers stack below the full-width board on the right.
    The next three split those rows into two columns. A custom layout only gets a new block at its edge."""
    tol = LAYOUT_TOLERANCE
    plan = {"anchor": conductor, "direction": "right", "new_share": round(1 - CONDUCTOR_SHARE, 4),
            "kind": "standard", "equalize": []}
    rect = rects.get(conductor)
    others = {b: v for b, v in rects.items() if b != conductor}
    if rect is None or not others:
        return plan

    def append(blocks):
        """To the rightmost column of the other blocks: a worker at the bottom, the board on top.
        The conductor stays untouched."""
        edge = max(v["x"] for v in blocks.values())
        column = {b: v for b, v in blocks.items() if v["x"] >= edge - tol}
        if what in ("board", "gallery"):
            top = min(column, key=lambda b: (column[b]["y"], b))
            share = min(0.5, BOARD_SHARE / max(column[top]["h"], BOARD_SHARE))
            return dict(plan, anchor=top, direction="above", new_share=round(share, 4), kind="manual")
        bottom = max(column, key=lambda b: (column[b]["y"], b))
        return dict(plan, anchor=bottom, direction="below", new_share=0.5, kind="manual")

    right = {b: v for b, v in others.items() if v["x"] >= rect["x"] + rect["w"] - tol}
    if not right:
        # Nothing to the right of the conductor: split to the right as long as it keeps at least 60 %.
        if rect["x"] <= tol and conductor_stays_wide(rects, conductor, conductor, "right", plan["new_share"]):
            return plan
        return append(others)
    if rect["x"] > tol or len(right) != len(others):
        return append(right)

    row = sorted(right, key=lambda b: (right[b]["y"], b))
    columns = _worker_columns(right, row, board, rect)
    if columns is None:
        return append(right)
    stack, left, second = ([b for b in column if b != gallery] for column in columns)
    if what == "gallery":
        if board in right:
            if stack and not second:
                # The top worker and gallery will share one branch. Resize its outer
                # borders so the workers below the gallery end up equally tall.
                available = sum(right[b]["h"] for b in stack)
                height = min(GALLERY_SHARE, available / 2)
                worker = (available - height) / len(stack)
                share = height / (height + worker)
                equalize = []
                remaining = available
                for i, (upper, lower) in enumerate(zip(stack, stack[1:])):
                    below = worker * (len(stack) - i - 1)
                    equalize.append((upper, lower, round(below / remaining, 4)))
                    remaining = below
                return dict(plan, anchor=stack[0], direction="above", new_share=round(share, 4),
                            equalize=equalize)
            share = 0.5 if second else 1 - BOARD_SHARE
            return dict(plan, anchor=board, direction="below", new_share=share)
        return dict(plan, anchor=row[0], direction="above", new_share=BOARD_SHARE)
    if what == "board":
        if second:
            return append(right)
        # Above the topmost block of the right column, with a quarter of the height of that column.
        top = row[0]
        if len(row) == 1:
            return dict(plan, anchor=top, direction="above", new_share=BOARD_SHARE)
        height = sum(right[b]["h"] for b in row)
        share = min(0.5, BOARD_SHARE * height / max(right[top]["h"], tol))
        return dict(plan, anchor=top, direction="above", new_share=round(share, 4))
    if second or len(stack) >= 3:
        if stack:
            return dict(plan, anchor=stack[0], direction="right", new_share=0.5)
        column = left if len(left) <= len(second) else second
        return dict(plan, anchor=column[-1], direction="below", new_share=0.5)
    if not stack:
        # Only the board is on the right: the first worker goes below it, the board keeps 25 %.
        share = 1 - BOARD_SHARE
        if gallery in right:
            share = 1 - min(0.5, GALLERY_SHARE / right[gallery]["h"])
        return dict(plan, anchor=row[-1], direction="below", new_share=round(share, 4))
    plan = dict(plan, anchor=row[-1], direction="below", new_share=0.5)
    heights = [right[b]["h"] for b in stack]
    if len(stack) >= 2 and stack == row[-len(stack):] and max(heights) - min(heights) <= tol:
        count = len(stack) + 1
        plan["equalize"] = [(stack[i], stack[i + 1], round(1 - 1 / (count - i), 4))
                            for i in range(len(stack) - 1)]
    return plan


# ---------------------------------------------------------------------------
# Context state (.ctx/): read for --list, label and hook. Never written here.
# ---------------------------------------------------------------------------

CONTEXT_UNKNOWN = {"context_percent": None, "context_status": "unknown", "context_used": None,
                   "context_limit": None, "context_source": "none"}
ROLLOUT_BLOCK = 256 * 1024
ROLLOUT_READ_LIMIT = 8 * 1024 * 1024  # how far from the end of the file the last measurement is searched


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def timestamp(text):
    """Unix time of an ISO timestamp or None. Rex and Codex shorten fractional seconds (5 digits, "Z"):
    older Python versions only read 3 or 6 digits, so the fraction is padded to 6 here."""
    try:
        raw = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], str(text).replace("Z", "+00:00"),
                     count=1)
        return datetime.datetime.fromisoformat(raw).timestamp()
    except (TypeError, ValueError):
        return None


def _token_line(line):
    """Measurement of an event_msg/token_count line with non-empty info, otherwise None."""
    if b'"token_count"' not in line:
        return None
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    payload = obj.get("payload") if isinstance(obj, dict) else None
    if obj.get("type") != "event_msg" or not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    if not isinstance(info, dict) or not info:
        return None
    last = info.get("last_token_usage")
    used = _number(last.get("total_tokens")) if isinstance(last, dict) else None
    limit = _number(info.get("model_context_window"))
    return {"used": used, "limit": limit if limit and limit > 0 else None,
            "measured_at": obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None}


def lines_from_end(path):
    """The complete lines of a JSONL file from its end backwards, at most ROLLOUT_READ_LIMIT bytes, read
    block by block. An incomplete last line (still being written) does not count. OSError while opening
    or reading ends the lines."""
    try:
        with open(path, "rb") as handle:
            end = handle.seek(0, os.SEEK_END)
            read, rest, first = 0, b"", True
            while read < end and read < ROLLOUT_READ_LIMIT:
                size = min(ROLLOUT_BLOCK, end - read)
                handle.seek(end - read - size)
                lines = (handle.read(size) + rest).split(b"\n")
                read += size
                if first:
                    lines.pop()  # after the last line break: empty or a line that is still incomplete
                    first = False
                if not lines:
                    rest = b""
                    continue
                rest = lines[0]  # may be the rear part of a longer line
                yield from reversed(lines[1:] if read < end else lines)
    except OSError:
        return


def last_measurement(path, measure):
    """The first measure(line) that is not None, searched from the end of a JSONL file, or None. Read only
    (see lines_from_end)."""
    for line in lines_from_end(path):
        state = measure(line)
        if state:
            return state
    return None


def codex_token_state(rollout_path):
    """Last complete token_count measurement of a Codex rollout file or None. Read only.

    used is info.last_token_usage.total_tokens (the last request), never the session sum
    total_token_usage; limit is info.model_context_window. Only lines with the word token_count are parsed."""
    return last_measurement(rollout_path, _token_line)


PI_USAGE_PARTS = ("input", "output", "cacheRead", "cacheWrite")


def _tokens(value):
    """A token count: a non-negative whole number (no bool, no float), otherwise None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def pi_usage(message):
    """Tokens of the last request of a Pi assistant message: usage.totalTokens, otherwise the sum of its
    parts. None without a positive value: an aborted turn reports 0 and measures nothing.

    The parts only count as a whole when input is there (above 0, or 0 together with output): a single
    stray counter (only cacheWrite, say) is no size of the context and gives nothing."""
    usage = message.get("usage") if isinstance(message, dict) else None
    if not isinstance(usage, dict):
        return None
    total = _number(usage.get("totalTokens"))
    if total is None or total <= 0:
        given, output = _tokens(usage.get("input")), _tokens(usage.get("output"))
        if given is None or (given == 0 and output is None):
            return None
        total = sum(_tokens(usage.get(key)) or 0 for key in PI_USAGE_PARTS)
    return total if total > 0 else None


def _pi_line(line):
    """The JSON object of a Pi session line, or None."""
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def pi_slug(provider, model_id):
    """"provider/id" of two plain names, otherwise None."""
    provider, model_id = pi_agent.plain(provider), pi_agent.plain(model_id)
    return f"{provider}/{model_id}" if provider and model_id else None


def pi_message_model(message):
    """The model a Pi assistant message names itself ("provider/id"), or None."""
    return pi_slug(message.get("provider"), message.get("model")) if isinstance(message, dict) else None


PI_UNKNOWN_MODEL = "?"   # a model change to a model that names no plain provider/id: its window is unknown


def pi_change_model(obj):
    """The model of a Pi model_change entry ("provider/id"), or None."""
    if not isinstance(obj, dict) or obj.get("type") != "model_change":
        return None
    return pi_slug(obj.get("provider"), obj.get("modelId"))


def pi_limit(model, start_model, start_limit, env=None):
    """The context window a Pi measurement of `model` counts against. The model it started with (or no
    model known at all) keeps the window stored at the start; another model gets its own window from
    Pi's models.json, and without one there is none: never the old window for a new model."""
    if model is None or model == start_model:
        return start_limit
    return pi_agent.window_for(model, env)


def pi_token_state(session_path, limit=None, start_model=None):
    """Last measurement of a Pi session file (--session) or None. Read only.

    used is the usage of the last assistant message (the context of the last request). Pi writes no
    context window into the session: the model of that message (its own provider/model, otherwise the
    last model_change before it) decides which one counts, see pi_limit. Without a known window there is
    no percentage (unknown, never a guess)."""
    found, model = None, None
    for line in lines_from_end(session_path):
        if found is None:
            if b'"assistant"' not in line or b'"usage"' not in line:
                continue
            obj = _pi_line(line)
            message = obj.get("message") if obj and obj.get("type") == "message" else None
            if not isinstance(message, dict) or message.get("role") != "assistant":
                continue
            used = pi_usage(message)
            if used is None:
                continue
            found = {"used": used,
                     "measured_at": obj.get("timestamp") if isinstance(obj.get("timestamp"), str) else None}
            model = pi_message_model(message)
            if model:
                break
        elif b'"model_change"' in line:
            obj = _pi_line(line)
            if obj and obj.get("type") == "model_change":
                model = pi_change_model(obj) or PI_UNKNOWN_MODEL
                break
    if found is None:
        return None
    limit = _number(limit)
    limit = pi_limit(model, start_model, limit if limit and limit > 0 else None)
    return dict(found, limit=limit, model=model)


def codex_home():
    return os.environ.get("CODEX_HOME") or os.path.join(_platform.user_home(), ".codex")


def claude_home():
    """Claude Code's configuration folder."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(_platform.user_home(), ".claude")


def _sqlite_readonly(path, timeout=0.5):
    return sqlite3.connect("file:" + urllib.request.pathname2url(os.path.abspath(path)) + "?mode=ro",
                           uri=True, timeout=timeout)


def _codex_thread_value(session_id, query=None):
    db = os.path.join(codex_home(), "state_5.sqlite")
    if not session_id or not os.path.isfile(db):
        return None
    con = None
    try:
        con = _sqlite_readonly(db)
        con.execute("PRAGMA query_only=ON")
        if query is None:
            columns = {row[1] for row in con.execute("PRAGMA table_info(threads)")}
            fields = [key for key in ("source", "thread_source", "attached_thread_parent_id") if key in columns]
            if not fields:
                return None
            row = con.execute("SELECT " + ", ".join(fields) + " FROM threads WHERE id = ?",
                              (str(session_id),)).fetchone()
            sources = dict(zip(fields, row or ()))
            if sources.get("attached_thread_parent_id"):
                return "subagent"
            for value in (sources.get("thread_source"), sources.get("source")):
                if protocol.subagent_source(value):
                    return "subagent"
            return sources.get("source") or sources.get("thread_source")
        row = con.execute(query, (str(session_id),)).fetchone()
    except sqlite3.Error:
        return "unavailable" if query is None else None
    finally:
        if con is not None:
            con.close()
    return row[0] if row and isinstance(row[0], str) and row[0] else None


def codex_rollout_path(session_id):
    return _codex_thread_value(session_id, "SELECT rollout_path FROM threads WHERE id = ?")


def codex_thread_source(session_id):
    return _codex_thread_value(session_id)


def codex_entry(role, name, block_id, session_id, rollout_path):
    """Context state of a Codex session from its rollout file. Without measurement or denominator: unknown."""
    state = codex_token_state(rollout_path) if rollout_path else None
    state = state or {}
    entry = runs.ctx_entry("codex", role, name, block_id, session_id, used=state.get("used"),
                           limit=state.get("limit"), source="codex_rollout" if state else "none",
                           measured_at=state.get("measured_at"), rollout_path=rollout_path)
    if state:
        entry["source"] = "codex_rollout"  # a measurement without usable numbers still comes from the file
    return entry


def pi_entry(role, name, block_id, session_path, limit, start_model=None):
    """Context state of a Pi session from its session file, measured against the window of the model of
    the last measurement (see pi_token_state). The stored start model and its window stay in the entry."""
    state = pi_token_state(session_path, limit, start_model) or {}
    entry = runs.ctx_entry("pi", role, name, block_id, "", used=state.get("used"),
                           limit=state.get("limit") if state else limit,
                           source="pi_session" if state else "none", measured_at=state.get("measured_at"),
                           transcript_path=session_path, model=start_model)
    entry["start_limit"] = limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else None
    if state.get("model"):
        entry["current_model"] = state["model"]
    return entry


def context_state(bus_dir, role, name, block_id, cache=None):
    """Context state of a session from .ctx/, strictly bound to its block. Read only.

    An entry only counts if its block_id is the block that is asked about: a new block with the same
    name never inherits foreign values. Codex writes new measurements during and after a turn, so its
    bound rollout file is re-read in memory here. cache (dict) saves re-reading an unchanged file."""
    key = runs.ctx_key(role, name, block_id)
    entry = runs.read_ctx(bus_dir, key) if bus_dir and key else None
    if not entry or not block_id or entry.get("block_id") != block_id:
        return None
    if entry.get("agent") == "pi":
        return _pi_context(entry, role, name, block_id, cache)
    path = entry.get("rollout_path")
    if entry.get("agent") == "codex" and isinstance(path, str) and path:
        try:
            st = os.stat(path)
            mark = (st.st_size, st.st_mtime_ns)
        except OSError:
            return entry
        if cache is not None and cache.get(path, (None,))[0] == mark:
            fresh = cache[path][1]
        else:
            fresh = codex_entry(role, name, block_id, entry.get("session_id"), path)
            if cache is not None:
                cache[path] = (mark, fresh)
        if fresh.get("source") != "codex_rollout":
            return entry  # the file holds no measurement: the stored state stays
        if entry.get("source") != "codex_rollout":
            return fresh  # only the binding of the hook is stored, no measurement yet
        # Two measurements of the same file: the newer one wins, whichever way the status changes.
        # A newer unusable measurement (no denominator) replaces an older valid one and vice versa.
        new, old = timestamp(fresh.get("measured_at")), timestamp(entry.get("measured_at"))
        if new is None or old is None or new >= old:
            return fresh
    return entry


def _pi_context(entry, role, name, block_id, cache):
    """A Pi worker writes its session file itself (bound at the start with --session): it is re-read here
    like a Codex rollout. The window stored at the start counts as long as the start model runs; after a
    model change the window of the new model counts (see pi_token_state)."""
    path = entry.get("transcript_path")
    if not isinstance(path, str) or not path:
        return entry
    # The window stored at the start: an entry written by pi_entry keeps it apart from the current limit.
    limit = entry.get("start_limit", entry.get("limit"))
    start_model = entry.get("model") if isinstance(entry.get("model"), str) else None
    try:
        st = os.stat(path)
        mark = (st.st_size, st.st_mtime_ns, limit, start_model, pi_agent.models_mark())
    except OSError:
        return entry
    if cache is not None and cache.get(path, (None,))[0] == mark:
        fresh = cache[path][1]
    else:
        fresh = pi_entry(role, name, block_id, path, limit, start_model)
        if cache is not None:
            cache[path] = (mark, fresh)
    return fresh if fresh.get("source") == "pi_session" else entry


def model_fields(bus_dir, worker, cache=None):
    """actual_model and model_mismatch of a worker for --list and --watch, or {}.

    Only for a worker started with a model (workers.json: model, effort) of agy, claude or codex. The
    running model comes from its context entry (.ctx, strictly bound to its block), where the hook and
    the Claude status line store it; without one, when the transcript changed since the stamp the model was
    stored with (a newer answer, maybe of another model), or for claude and codex without such a stamp,
    from the end of that transcript (transcript_model_state). cache (dict) saves re-reading an unchanged file.
    model_mismatch only for a proven difference (agents.model_matches, as in the hook), with expected_model
    the name the worker should run on. Read only."""
    expected, kind = worker.get("model"), worker.get("agent")
    if not bus_dir or kind not in ("agy", "claude", "codex") or not _model_name(expected):
        return {}
    block = worker.get("block_id")
    key = runs.ctx_key("worker", worker.get("name"), block)
    entry = runs.read_ctx(bus_dir, key) if key and block else None
    if not isinstance(entry, dict) or entry.get("block_id") != block or entry.get("agent") != kind:
        return {}
    stored = _model_name(entry.get("model"))
    path = entry.get("rollout_path") or entry.get("transcript_path")
    try:
        st = os.stat(path) if isinstance(path, str) and path else None
    except OSError:
        st = None
    # The stored model holds while the transcript is the one it was read at (runs.model_stamp: the stamp
    # the hook stored with it, otherwise the one of the Claude status line). A transcript that changed
    # since, or a claude or codex entry without any stamp (an older hook, no ah01 status line): a newer
    # answer may come from another model (a /model switch), so it is read from the transcript (cached).
    stamp = runs.model_stamp(entry)
    if stamp is None:
        stale = st is not None and kind in ("claude", "codex")
    else:
        stale = st is not None and stamp != (st.st_mtime_ns, st.st_size)
    actual = stored
    if (not stored or stale) and st is not None:
        mark = ("model", st.st_size, st.st_mtime_ns)
        if cache is not None and cache.get(("model", path), (None,))[0] == mark:
            actual = cache[("model", path)][1]
        else:
            actual = session_model_state(entry, kind, bus_dir, strict=False)[0]
            if cache is not None:
                cache[("model", path)] = (mark, actual)
        actual = actual or stored
    if not actual:
        return {}
    # The name the worker was really started with (agent_flags): the one the hook compares as well.
    expected = started_model(kind, expected, worker.get("effort"), agy_cached_models(bus_dir) if kind == "agy" else None)
    if agents.model_matches(kind, expected, actual):
        return {"actual_model": actual}
    return {"actual_model": actual, "model_mismatch": True, "expected_model": expected}


def with_model(bus_dir, workers, cache=None):
    """Adds actual_model and, for a proven difference, model_mismatch and expected_model to each worker."""
    for worker in workers:
        worker.update(model_fields(bus_dir, worker, cache))
    return workers


def context_fields(bus_dir, worker, cache=None):
    """The context_* fields of a worker for --list, watch and label. Without a proven value: unknown."""
    entry = context_state(bus_dir, "worker", worker.get("name"), worker.get("block_id"), cache) if bus_dir else None
    if not entry:
        return dict(CONTEXT_UNKNOWN)
    percent = _number(entry.get("percent_used"))
    ok = entry.get("status") == "ok" and percent is not None
    return {"context_percent": float(percent) if ok else None, "context_status": "ok" if ok else "unknown",
            "context_used": entry.get("used"), "context_limit": entry.get("limit"),
            "context_source": entry.get("source") or "none"}


# ---------------------------------------------------------------------------
# Quota
# ---------------------------------------------------------------------------

def cache_home():
    return os.environ.get("XDG_CACHE_HOME") or os.path.join(_platform.user_home(), ".cache")


SESSION_WINDOW_S = 5 * 3600  # length of the rolling short-term window of Claude and Codex


def claude_usage(cfg=None, fetch=True):
    """Claude usage as {"weekly_percent", "weekly_reset_at", "session_percent", "session_reset_at"}:
    the week and the rolling 5 hour window in percent, and the end of each window in Unix seconds. A
    value without a current measurement is None.

    Sources: the cache of the ccstatusline status line (if the user runs it), ah01's own cache and,
    if `quota.fetch_claude_usage` is on, Anthropic's usage endpoint with the login Claude Code stored
    on this machine. Both windows come from the same answer (seven_day and five_hour), so the 5 hour
    window never costs a request of its own. The own cache is shared by all pollers under a lock and
    carries the retry deadline, so a rate limit (HTTP 429) backs off for everyone.

    The two windows are measurements of their own: each one is taken from the newest source that has
    a current value for it, and the own cache keeps each with the time it was seen (observedAt for the
    week, sessionObservedAt for the 5 hour window). A week that has reset therefore never takes a
    5 hour value with it that is still open, a request that fails or is skipped leaves both as they
    were, and an answer of the endpoint that is usable for only one of the windows renews that one.
    A caller that finds the cache locked by another poller still reads what is in it, without
    writing, so two callers at the same moment come to the same answer.

    A 5 hour value counts while its window is open: sessionResetAt lies in the future and the window
    had already begun when the value was seen. Claude names no reset as long as nothing of the window
    is used, so 0 percent without a reset counts while the sample is younger than one window. Once
    the reset has passed, the old window is over and nobody measured the new one: the value is None,
    and None never blocks an agent (see quota_report).

    fetch=False reads the local caches only and never sends a request."""
    cfg = config.load() if cfg is None else cfg
    now = time.time()
    default_dir = os.path.abspath(os.path.join(_platform.user_home(), ".claude"))
    config_dir = os.path.abspath(claude_home())
    default_config = os.path.normcase(config_dir) == os.path.normcase(default_dir)
    config_hash = hashlib.sha256(config_dir.encode()).hexdigest()[:16]

    def weekly(data, observed):
        """(percent, reset in Unix seconds) of the week in a sample, or (None, None)."""
        if not isinstance(data, dict) or type(observed) not in (int, float):
            return None, None
        if not math.isfinite(observed) or observed > now + 60:
            return None, None
        value = data.get("weeklyUsage")
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            return None, None
        try:
            reset = datetime.datetime.fromisoformat(data.get("weeklyResetAt", "").replace("Z", "+00:00"))
            if reset.tzinfo is not None:
                reset_at = reset.timestamp()
                if reset_at - 7 * 86400 <= min(observed, now) and now < reset_at:
                    return value, reset_at
        except (AttributeError, TypeError, ValueError, OverflowError):
            pass
        return None, None

    def session(data, observed):
        """(percent, reset in Unix seconds) of the 5 hour window in a sample, or (None, None)."""
        if not isinstance(data, dict) or type(observed) not in (int, float):
            return None, None
        if not math.isfinite(observed) or observed > now + 60:
            return None, None
        value, raw = data.get("sessionUsage"), data.get("sessionResetAt")
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100:
            return None, None
        if raw is None or raw == "":
            unused = value == 0 and now - observed < SESSION_WINDOW_S
            return (value, None) if unused else (None, None)
        reset_at = runs.epoch(raw) if isinstance(raw, str) else None
        if reset_at is not None and reset_at - SESSION_WINDOW_S <= min(observed, now) and now < reset_at:
            return value, reset_at
        return None, None

    # Every readable source in the format of the own cache: observedAt is the time its week was seen,
    # sessionObservedAt the time its 5 hour window was seen (a cache from before that key: observedAt).
    sources = []

    def newest(read, key):
        """(observed, percent, reset, data) of the newest source with a current value of one window:
        read is weekly or session, key names the time that window was seen. None if no source has one."""
        best = None
        for source in sources:
            observed = source.get(key, source.get("observedAt"))
            percent, reset_at = read(source, observed)
            if percent is not None and (best is None or observed > best[0]):
                best = (observed, percent, reset_at, source)
        return best

    def usage():
        """The answer: every window from the newest source that has a current value for it."""
        week, five = newest(weekly, "observedAt"), newest(session, "sessionObservedAt")
        return {"weekly_percent": week[1] if week else None, "weekly_reset_at": week[2] if week else None,
                "session_percent": five[1] if five else None, "session_reset_at": five[2] if five else None}

    cc_dir = os.path.join(_platform.user_home(), ".cache", "ccstatusline")
    usage_path = os.path.join(cc_dir, "usage-" + config_hash + ".json")
    if default_config and not os.path.exists(usage_path):
        usage_path = os.path.join(cc_dir, "usage.json")
    retry_deadlines = []
    try:
        with open(usage_path, encoding="utf-8") as source:
            data = json.load(source)
            observed = os.fstat(source.fileno()).st_mtime
        if isinstance(data, dict):  # the status line writes both windows at once: the file time counts
            sources.append(dict(data, observedAt=observed, sessionObservedAt=observed))
    except (OSError, ValueError, AttributeError):
        pass
    try:
        with open(os.path.join(cc_dir, "usage-" + config_hash + ".lock"), encoding="utf-8") as source:
            retry_deadlines.append(json.load(source).get("blockedUntil"))
    except (OSError, ValueError, AttributeError):
        pass

    try:
        cache_dir = os.path.join(cache_home(), "ah01")
        os.makedirs(cache_dir, mode=0o700, exist_ok=True)
        cache_name = "claude-usage.json" if default_config else "claude-usage-" + config_hash + ".json"
        with os.fdopen(os.open(os.path.join(cache_dir, cache_name), os.O_RDWR | os.O_CREAT, 0o600),
                       "r+", encoding="utf-8", newline="\n") as cache:
            def stored():
                cache.seek(0)
                try:
                    state = json.load(cache)
                except ValueError:
                    return {}
                return state if isinstance(state, dict) else {}

            # Share both samples and the retry deadline across all status pollers.
            try:
                _platform.lock_fd(cache.fileno(), blocking=False)
            except BlockingIOError:
                # Another poller holds the cache and may be at the request. What was measured so far is
                # in the file: it is read without the lock and never written, so two readers at the
                # same moment judge the same values and come to the same decision.
                state = stored()
                if not state:  # caught in the middle of a write of the holder: one more look
                    time.sleep(0.02)
                    state = stored()
                sources.append(state)
                return usage()
            state = stored()
            sources.append(state)
            week = newest(weekly, "observedAt")
            if week is not None and now - week[0] < 120:
                return usage()
            if not fetch or not cfg.fetch_claude_usage:
                return usage()  # only locally cached values, no request
            retry_deadlines.append(state.get("retryAt"))
            retry_at = max((v for v in retry_deadlines if type(v) in (int, float) and math.isfinite(v)), default=0)
            if retry_at > now:
                return usage()
            failures = state.get("rateLimitFailures", 0)
            failures = min(failures, 3) if type(failures) is int and failures >= 0 else 0
            # The cache takes over the current value of each window with the time it was seen. A window
            # without a current value is stored empty, and never empties the other one.
            five = newest(session, "sessionObservedAt")
            session_reset = five[3].get("sessionResetAt") if five else None
            state = {"weeklyUsage": week[1] if week else None,
                     "weeklyResetAt": week[3].get("weeklyResetAt") if week else None,
                     "observedAt": week[0] if week else None,
                     "sessionUsage": five[1] if five else None,
                     "sessionResetAt": session_reset if isinstance(session_reset, str) and session_reset else None,
                     "sessionObservedAt": five[0] if five else None,
                     "retryAt": now + 120, "rateLimitFailures": failures}
            sources[:] = [state]  # it now holds the best of all sources, and what the request adds

            def save():
                cache.seek(0)
                json.dump(state, cache, allow_nan=False)
                cache.truncate()
                cache.flush()

            # Persist the deadline first, even if the caller times out mid-request.
            save()
            try:
                try:
                    with open(os.path.join(config_dir, ".credentials.json"), encoding="utf-8") as source:
                        credentials = json.load(source)
                except (OSError, ValueError):
                    if sys.platform != "darwin" or os.environ.get("CLAUDE_CONFIG_DIR"):
                        return usage()
                    result = subprocess.run(
                        ["/usr/bin/security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                        capture_output=True, timeout=0.5, check=True, **_platform.UTF8_SUBPROCESS)
                    credentials = json.loads(result.stdout)
                token = credentials.get("claudeAiOauth", {}).get("accessToken")
                if not isinstance(token, str) or not token:
                    return usage()
                request = urllib.request.Request("https://api.anthropic.com/api/oauth/usage", headers={
                    "Authorization": "Bearer " + token, "anthropic-beta": "oauth-2025-04-20"})
                with urllib.request.urlopen(request, timeout=0.75) as response:
                    answer = json.load(response)
                week_now, five_now = answer.get("seven_day"), answer.get("five_hour")
                week_now = week_now if isinstance(week_now, dict) else {}
                five_now = five_now if isinstance(five_now, dict) else {}
                session_reset = five_now.get("resets_at")
                fresh_week = {"weeklyUsage": week_now.get("utilization"), "weeklyResetAt": week_now.get("resets_at")}
                fresh_five = {"sessionUsage": _number(five_now.get("utilization")),
                              "sessionResetAt": session_reset if isinstance(session_reset, str) else None}
                # Each window of the answer is taken on its own: one that is missing or unusable leaves
                # the cached value of that window alone and does not hold back the other one.
                if weekly(fresh_week, now)[0] is not None:
                    state.update(fresh_week, observedAt=now, rateLimitFailures=0)
                if session(fresh_five, now)[0] is not None:
                    state.update(fresh_five, sessionObservedAt=now, rateLimitFailures=0)
            except urllib.error.HTTPError as error:
                if error.code == 429:
                    backoff = min(1800, 300 * 2 ** failures)
                    state.update(retryAt=now + backoff, rateLimitFailures=failures + 1)
                    retry = error.headers.get("Retry-After", "")
                    try:
                        retry_at = now + float(retry)
                    except ValueError:
                        try:
                            retry_at = email.utils.parsedate_to_datetime(retry).timestamp()
                        except (TypeError, ValueError, OverflowError):
                            retry_at = now + backoff
                    if math.isfinite(retry_at):
                        state["retryAt"] = max(now + backoff, retry_at)
                error.close()
            except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                pass
            save()
            return usage()
    except (OSError, ValueError):
        return usage()


def claude_weekly(cfg=None):
    """Weekly Claude usage in percent, or None if there is no current value (see claude_usage)."""
    return claude_usage(cfg)["weekly_percent"]


def claude_session(cfg=None):
    """(percent, reset in Unix seconds) of Claude's rolling 5 hour window, or (None, None).

    Read from the local caches alone: the request that claude_weekly may send stores both windows,
    so this never asks the usage endpoint itself."""
    usage = claude_usage(cfg, fetch=False)
    return usage["session_percent"], usage["session_reset_at"]


CODEX_WEEK_MINUTES = 7 * 24 * 60
CODEX_DAY_MINUTES = 24 * 60
CODEX_SESSION_MINUTES = SESSION_WINDOW_S // 60
# rate_limit_reached_type of a limit that belongs to one of the usage windows. The other values Codex
# knows (workspace credits or usage limits) are not tied to a window of the record.
CODEX_WINDOW_LIMIT = "rate_limit_reached"


def _codex_window(limits, weekly):
    """The weekly (weekly=True) or the short-term window of a Codex rate_limits record, or None.

    Codex reports up to two windows, primary and secondary, and their order says nothing about their
    length: next to a 5 hour window the week is the secondary one, on its own it is the primary one.
    So a window is chosen by its duration (window_minutes): the week is at least a day long, and of
    those the one nearest to seven days; the short-term window is shorter than a day, and of those the
    one nearest to five hours."""
    best, target = None, CODEX_WEEK_MINUTES if weekly else CODEX_SESSION_MINUTES
    for key in ("primary", "secondary"):
        window = limits.get(key) if isinstance(limits, dict) else None
        minutes = _number(window.get("window_minutes")) if isinstance(window, dict) else None
        if minutes is None or (minutes >= CODEX_DAY_MINUTES) != weekly:
            continue
        if best is None or abs(minutes - target) < best[0]:
            best = (abs(minutes - target), window)
    return None if best is None else best[1]


def codex_week(limits, now=None):
    """(used_percent, reset in Unix seconds) of the weekly window in a Codex rate_limits record, or
    (None, None). A record without a window of at least a day has no weekly value: a short-term
    window is never reported as the week.

    The record comes from a rollout file that may be days old. Once the resets_at of its week has
    passed, that week is over and nobody measured the new one: (None, None), so an old file never
    keeps Codex at its last value for good. A week without a readable resets_at keeps its value."""
    now = time.time() if now is None else now
    window = _codex_window(limits, True)
    if window is None:
        return None, None
    reset_at = runs.epoch(window.get("resets_at"))
    if reset_at is not None and now >= reset_at:
        return None, None
    return window.get("used_percent"), reset_at


def codex_weekly_window(limits, now=None):
    """used_percent of the weekly window in a Codex rate_limits record, or None (see codex_week)."""
    return codex_week(limits, now)[0]


def codex_session_window(limits, now=None):
    """(used_percent, reset in Unix seconds) of the short-term window in a Codex rate_limits record,
    or (None, None).

    The record comes from a rollout file that may be hours old, so its value only counts while that
    window is provably still open: resets_at (Unix seconds, an ISO timestamp is read as well) lies in
    the future. Once it has passed, the window is over and nobody measured the new one: (None, None),
    which never blocks. The same goes for a window without a readable resets_at and for a plan that
    has no short-term window at all."""
    now = time.time() if now is None else now
    window = _codex_window(limits, False)
    if window is None:
        return None, None
    percent, reset_at = _number(window.get("used_percent")), runs.epoch(window.get("resets_at"))
    if percent is None or reset_at is None or now >= reset_at:
        return None, None
    return percent, reset_at


def codex_limit(limits, observed=None, now=None):
    """What a Codex rate_limits record says about a limit that was hit (rate_limit_reached_type):
    {"reached", "scope", "reset_at", "until"}.

    scope names what the limit belongs to: "week" or "5h" for a usage window, "workspace" for the
    credits or the usage limit of a workspace, "" where the record does not say. reset_at is the end
    of the hit window in Unix seconds, None for a limit that belongs to no window. until is the moment
    up to which the record counts.

    A hit usage window is a full window of the record: the fullest one, and every window that stands
    at 100 percent. The limit holds as long as one of them is provably still open, until the last of
    those resets. A full window whose reset has passed never decides for one that is still open, and
    if all of them have reset, an old record no longer blocks Codex. A limit that belongs to no window
    (workspace credits or usage, or a record without a readable reset) has no end the record could
    name. It counts for five hours after the record was written (`observed`), so that an old rollout
    file never keeps Codex blocked for good."""
    now = time.time() if now is None else now
    nothing = {"reached": False, "scope": "", "reset_at": None, "until": None}
    kind = limits.get("rate_limit_reached_type") if isinstance(limits, dict) else None
    if not isinstance(kind, str) or not kind.strip():
        return nothing
    kind = kind.strip().lower()
    scope = "workspace" if kind.startswith("workspace") else ""
    if kind == CODEX_WINDOW_LIMIT:
        windows = []  # (used_percent, reset or None, scope)
        for name, window in (("week", _codex_window(limits, True)), ("5h", _codex_window(limits, False))):
            percent = _number(window.get("used_percent")) if isinstance(window, dict) else None
            if percent is not None:
                windows.append((percent, runs.epoch(window.get("resets_at")), name))
        for key in ("primary", "secondary"):  # a window without a duration still shows how full it is
            window = limits.get(key)
            if isinstance(window, dict) and _number(window.get("window_minutes")) is None:
                percent = _number(window.get("used_percent"))
                if percent is not None:
                    windows.append((percent, runs.epoch(window.get("resets_at")), ""))
        if windows:
            full = min(100, max(entry[0] for entry in windows))
            hit = [entry for entry in windows if entry[0] >= full]
            still_open = [entry for entry in hit if entry[1] is not None and now < entry[1]]
            if still_open:
                _, reset_at, scope = max(still_open, key=lambda entry: entry[1])
                return {"reached": True, "scope": scope, "reset_at": reset_at, "until": reset_at}
            undated = {entry[2] for entry in hit if entry[1] is None}
            if not undated:
                return nothing  # every full window has reset since the record was written
            scope = undated.pop() if len(undated) == 1 else ""  # full, but the record names no reset
    observed = _number(observed)
    if observed is None or observed > now + 60 or now - observed >= SESSION_WINDOW_S:
        return nothing
    return {"reached": True, "scope": scope, "reset_at": None, "until": observed + SESSION_WINDOW_S}


def codex_limit_reached(limits, observed=None, now=None):
    """(reached, reset in Unix seconds or None): whether a Codex rate_limits record says that a limit
    was hit and that this still holds (see codex_limit)."""
    limit = codex_limit(limits, observed, now)
    return limit["reached"], limit["reset_at"]


def codex_rate_limits():
    """(rate_limits record, time it was written in Unix seconds) from the most recent Codex rollout
    file, or (None, None). The newest line that really carries a record counts: a line that merely
    mentions the word (a prompt, a tool output) is skipped."""
    codex_db = os.path.join(codex_home(), "state_5.sqlite")
    if not os.path.isfile(codex_db):
        return None, None
    con = None
    try:
        con = _sqlite_readonly(codex_db)
        row = con.execute("SELECT rollout_path FROM threads ORDER BY updated_at DESC LIMIT 1").fetchone()
        if row and os.path.isfile(row[0]):
            with open(row[0], "r", encoding="utf-8", errors="replace") as rollout:
                lines = [line for line in rollout if "rate_limit" in line]
                written = os.fstat(rollout.fileno()).st_mtime
            for line in reversed(lines):
                try:
                    obj = json.loads(line)
                    limits = obj.get("payload", {}).get("rate_limits")
                except (ValueError, AttributeError):
                    continue
                if isinstance(limits, dict):
                    observed = timestamp(obj.get("timestamp"))
                    return limits, written if observed is None else observed
    except Exception:
        pass
    finally:
        if con is not None:
            con.close()
    return None, None


def codex_usage(now=None):
    """Everything ah01 reads about Codex usage, judged from one rate_limits record that is read once
    (codex_rate_limits): {"weekly_percent", "weekly_reset_at"} of the week (codex_week), {"percent",
    "reset_at"} of the short-term window (codex_session_window) and {"limit_reached", "limit_scope",
    "limit_reset_at", "limit_until"} of a reported limit (codex_limit). Week, short-term window and
    limit type can never drift apart, because no second look at the rollout file is taken."""
    limits, observed = codex_rate_limits()
    weekly, weekly_reset_at = codex_week(limits, now)
    percent, reset_at = codex_session_window(limits, now)
    limit = codex_limit(limits, observed, now)
    return {"weekly_percent": weekly, "weekly_reset_at": weekly_reset_at, "percent": percent, "reset_at": reset_at,
            "limit_reached": limit["reached"], "limit_scope": limit["scope"],
            "limit_reset_at": limit["reset_at"], "limit_until": limit["until"]}


def codex_weekly():
    """Weekly usage in percent from the rate_limits of the most recent Codex rollout file, or None."""
    return codex_usage()["weekly_percent"]


def codex_session(now=None):
    """The short-term side of the same record: {"percent", "reset_at"} of the short-term window
    (codex_session_window) and {"limit_reached", "limit_reset_at"} (codex_limit_reached)."""
    usage = codex_usage(now)
    return {key: usage[key] for key in ("percent", "reset_at", "limit_reached", "limit_reset_at")}


def quota_report(cfg=None):
    """Usage, configured limits and recommendation per agent. Disabled agents are only marked as such.

    An agent is spared (allow_normal_use False) as soon as its week is at the weekly limit, its rolling
    5 hour window is at the session limit, or its client reported a limit as reached. The
    recommendation names every window that triggers, each with its own local reset time where that is
    known, and a limit of a workspace as such, without a reset: none of the windows ends it. A 5 hour
    value of None (the plan has no such window, nothing current was measured, the window is over)
    never blocks: then the week decides alone.

    Each client is measured once per report (claude_usage, codex_usage), so week, 5 hour window and a
    reported limit always come from the same reading.

    Antigravity has no usage source: with a limit configured its state is unknown, without one it is free."""
    cfg = config.load() if cfg is None else cfg
    now = time.time()
    nothing = {"weekly_percent": None, "weekly_reset_at": None, "percent": None, "reset_at": None,
               "limit_reached": False, "limit_scope": "", "limit_reset_at": None, "limit_until": None}

    def claude():
        usage = claude_usage(cfg)  # may ask the usage endpoint once; its answer holds both windows
        return dict(nothing, weekly_percent=usage["weekly_percent"], weekly_reset_at=usage.get("weekly_reset_at"),
                    percent=usage["session_percent"], reset_at=usage["session_reset_at"])

    def until(text, reset_at):
        return text if reset_at is None else text + ", " + t("resets {time}", time=runs.clock(reset_at, now))

    def stamp(moment):
        return None if moment is None else runs.iso(moment)

    # Antigravity and Pi have no usage source. Pi only appears once it is enabled or configured.
    measure = {"claude": claude, "codex": lambda: dict(nothing, **codex_usage(now)), "agy": lambda: nothing,
               "pi": lambda: nothing}
    out = {}
    for kind in cfg.listed_agents():
        if not cfg.is_enabled(kind):
            out[kind] = {"enabled": False}
            continue
        limit, session_limit = cfg.quota_limit(kind), cfg.session_limit(kind)
        usage = measure[kind]()
        percent, session_percent = _number(usage["weekly_percent"]), _number(usage["percent"])
        weekly_reset_at = usage["weekly_reset_at"] if percent is not None else None
        reset_at = usage["reset_at"] if session_percent is not None else None
        weekly_hit = limit is not None and percent is not None and percent >= limit
        session_hit = session_limit is not None and session_percent is not None and session_percent >= session_limit
        reached, scope = bool(usage["limit_reached"]), usage["limit_scope"] if usage["limit_reached"] else ""
        reasons = []
        if weekly_hit:
            reasons.append(until(t("week {percent}% >= {limit}%", percent=f"{percent:g}", limit=limit),
                                 weekly_reset_at))
        if session_hit:
            reasons.append(until(f"5h {session_percent:g}% >= {session_limit}%", reset_at))
        if reached and scope == "workspace":
            reasons.append(t("workspace limit reached"))  # no window of the record ends it: no reset time
        elif reached and ((scope == "week" and weekly_hit) or (scope == "5h" and session_hit)):
            reasons.append(t("rate limit reached"))  # its window and the reset are already in the line
        elif reached:
            named = {"week": t("weekly limit reached"), "5h": t("5h limit reached")}
            reasons.append(until(named.get(scope, t("rate limit reached")), usage["limit_reset_at"]))
        if reasons:
            allow, advice = False, t("SPARE ({reasons})", reasons="; ".join(reasons))
        elif limit is None and session_limit is not None and session_percent is not None:
            allow, advice = True, t("FREE (5h below {limit}%)", limit=session_limit)
        elif limit is None and session_limit is not None:
            # A 5 hour limit is set, but nothing current was measured: free, and said as it is.
            allow, advice = True, t("FREE (5h limit {limit}%, no current 5h value)", limit=session_limit)
        elif limit is None:
            allow, advice = True, t("FREE (no limit configured)")
        elif percent is None:
            allow, advice = None, t("UNKNOWN (no current usage data)")
        else:
            allow, advice = True, t("FREE (below {limit}%)", limit=limit)
        out[kind] = {"enabled": True, "weekly_percent": percent, "weekly_reset_at": stamp(weekly_reset_at),
                     "threshold_percent": limit,
                     "session_percent": session_percent, "session_reset_at": stamp(reset_at),
                     "session_threshold_percent": session_limit,
                     "rate_limit_reached": reached, "rate_limit_scope": scope or None,
                     "rate_limit_until": stamp(usage["limit_until"]) if reached else None,
                     "allow_normal_use": allow, "recommendation": advice}
    return out


def publish_quota(bus_dir, out):
    """Mirrors a fresh quota report into the quota.json of the run, which the conductor card reads.

    Every agent of the report replaces its entry, so the card never keeps an older value than
    `--quota` just printed. Other keys of the file stay."""
    if not bus_dir or dry_run() or not run_open(bus_dir):
        return
    try:
        target = runtime(bus_dir, "quota.json")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with os.fdopen(os.open(target, os.O_RDWR | os.O_CREAT, 0o600),
                       "r+", encoding="utf-8", newline="\n") as snapshot:
            _platform.lock_fd(snapshot.fileno(), blocking=False)
            raw = snapshot.read()
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                return
            data.update({kind: out[kind] for kind in VALID_AGENTS if kind in out})
            updated = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
            if updated != raw:
                snapshot.seek(0)
                snapshot.write(updated)
                snapshot.truncate()
    except (OSError, ValueError):
        pass


def cmd_quota():
    out = quota_report()
    env = os.environ
    publish_quota(resolve_bus_dir(env, env.get("REX_WINDOW_ID")), out)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Model catalog, effort and agent command line
# ---------------------------------------------------------------------------

EFFORTS = agents.EFFORTS
AGY_EFFORTS = agents.AGY_LEVELS
AGY_FAMILIES = {
    "gemini-4-neon": ("low", "medium", "high", "xhigh"),
    "gemini-4-carbon": ("low", "medium", "high"),
    "gemini-4-hydrogen": ("low", "medium", "high", "xhigh"),
    "gemini-helium": ("low", "medium", "high", "xhigh"),
    "claude-opus-5-5": ("low", "medium", "high"),
    "claude-sonnet-5-5": ("low", "medium", "high"),
}
# agy models without a level suffix that agy offers as they are (the models cache of a run lists them):
# known without the cache as well, like AGY_FAMILIES.
AGY_STANDALONE = ("gemini-pro-orchestrator-neon", "gemini-pro-orchestrator")
# Internal helpers of the orchestrator that a transcript names but no one can select (gemini-flash-worker-agy).
AGY_HELPER = re.compile(r"(?:^|-)worker(?:-|$)")
CLAUDE_ALIASES = agents.CLAUDE_ALIASES
MODELS_CACHE_TTL_S = 600
AGY_MODELS_TIMEOUT_S = 4
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\r")
# Every terminal control sequence of a foreign text, whole and with its parameters, in the 7 bit form (ESC)
# and the 8 bit form (C1). A control string (OSC, DCS, SOS, PM, APC) runs to ST or BEL, or to the end of the
# text. Without a match the parameters stay behind as visible text ("31m", "0;title", "(B").
TERMINAL_SEQUENCES = re.compile(
    r"(?:\x1b[\]PX^_]|[\x90\x98\x9d-\x9f]).*?(?:\x9c|\x07|\x1b\\|\Z)"   # OSC, DCS, SOS, PM, APC
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"                                 # CSI
    r"|\x1b[ -/]*[0-~]",                                                 # ESC (charset (0 (B), ESC 7, ESC c
    re.S)


def normalize_effort(effort):
    if effort is None or effort == "":
        return None
    value = str(effort).strip().lower()
    if value not in EFFORTS:
        raise UsageError(t("Invalid --effort {effort!r} (allowed: {allowed}).", effort=effort,
                           allowed=", ".join(EFFORTS)), 2)
    return value


def validate_agent(raw):
    kind = (raw or "").lower()
    if kind not in VALID_AGENTS:
        raise UsageError(t("Error: unknown agent '{agent}' (allowed: agy, claude, codex, pi).", agent=raw), 1)
    return kind


def require_conductor_agent(kind, code=1):
    """UsageError for an agent that only works as a worker (pi): it never conducts and is no successor."""
    if kind in agents.WORKER_ONLY_AGENTS:
        raise UsageError(t("Error: {agent} only works as a worker (--spawn NAME --kind {agent}). "
                           "Conductors: {conductors}.", agent=kind, conductors=", ".join(agents.CONDUCTOR_AGENTS)),
                         code)
    return kind


def default_kind():
    """The agent used when none is named: $AH01_AGENT (inherited by workers and successors), otherwise
    the conductor from the configuration (config.default_conductor)."""
    return validate_agent(os.environ.get("AH01_AGENT") or config.default_conductor())


def require_enabled(kind, code=2):
    """UsageError if the agent is switched off in config.toml."""
    cfg = config.load()
    if not cfg.is_enabled(kind):
        raise UsageError(t("Error: {agent} is not enabled in {path} (enabled_agents: {enabled}).", agent=kind,
                           path=cfg.path, enabled=", ".join(cfg.enabled_agents)), code)


def require_installed(kind):
    """HostError if the CLI of the agent is not on this machine. Checked before anything is split."""
    if agents.find_agent_binary(kind) is None:
        raise HostError(t("The {agent} CLI was not found on this machine. Install it or choose another "
                          "agent (check with `ah01 --doctor`).", agent=kind))


def blocked_model(kind, model, effort=None, cfg=None, aliases=None, models=None):
    """(entry of [blocked_models], model it resolves to or None) if `model` is blocked for this agent,
    otherwise None. A Claude alias counts as the model it stands for today (aliases, otherwise the catalog
    of Claude Code; without a catalog only its own name counts), an agy name as the one it starts with at
    this effort (models, otherwise the cache of the run), a Pi model with and without its provider."""
    cfg = config.load() if cfg is None else cfg
    if not isinstance(model, str) or not model.strip() or not cfg.blocked_for(kind):
        return None
    target = None
    if kind == "claude":
        alias = agents.model_key(model)
        if alias in CLAUDE_ALIASES:
            target = ((claude_catalog() or ([], {}))[1] if aliases is None else aliases).get(alias)
    elif kind == "agy":
        target = started_model(kind, model, effort, models)
    elif kind == "pi":
        target = model.strip().partition("/")[2]
    entry = cfg.is_model_blocked(kind, model, target)
    return (entry, target or None) if entry else None


def require_model_allowed(kind, model, effort=None, cfg=None, bus_dir=None):
    """UsageError if the model is blocked in [blocked_models] of config.toml (see blocked_model). Called
    before anything is split, written or started. Without a model there is nothing to check: the client
    then starts with its own default."""
    cfg = config.load() if cfg is None else cfg
    found = blocked_model(kind, model, effort, cfg,
                          models=agy_cached_models(bus_dir) if kind == "agy" and cfg.blocked_for(kind) else None)
    if not found:
        return
    entry, target = found
    shown = model.strip()
    if kind != "pi" and target and target != shown:
        shown = f"{shown} ({target})"
    raise UsageError(t("Error: the model {model} is blocked for {agent}: [blocked_models] in {path} lists {entry}. "
                       "Choose another one with --model (usable models: `ah01 --models`).", model=shown,
                       agent=kind, path=cfg.path, entry=entry), 2)


MODEL_DESCRIPTION_MAX = 140   # characters of a model description passed through by --models


def codex_catalog():
    """Models from models_cache.json of Codex, or None if the file is missing or unreadable."""
    try:
        with open(os.path.join(codex_home(), "models_cache.json"), encoding="utf-8") as handle:
            models = json.load(handle).get("models")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(models, list):
        return None
    out = []
    for model in models:
        if not isinstance(model, dict) or not model.get("slug"):
            continue
        efforts = [level.get("effort") if isinstance(level, dict) else level
                   for level in (model.get("supported_reasoning_levels") or [])]
        entry = {"slug": model["slug"], "display_name": model.get("display_name") or model["slug"],
                 "efforts": [e for e in efforts if e], "visibility": model.get("visibility")}
        description = model.get("description")
        if isinstance(description, str) and description.strip():
            entry["description"] = description.strip()[:MODEL_DESCRIPTION_MAX].rstrip()
        out.append(entry)
    return out


def codex_config_defaults():
    """Top-level values model and model_reasoning_effort from config.toml of Codex (before the first table)."""
    found = {}
    try:
        with open(os.path.join(codex_home(), "config.toml"), encoding="utf-8") as handle:
            for line in handle:
                if line.lstrip().startswith("["):
                    break
                match = re.match(r"\s*(model|model_reasoning_effort)\s*=\s*[\"']([^\"']+)[\"']", line)
                if match:
                    found[match.group(1)] = match.group(2)
    except OSError:
        pass
    return found.get("model"), found.get("model_reasoning_effort")


def effective_effort(kind, effort, model=None):
    """The level the client really gets. `ultra` is clamped where the model cannot do it."""
    effort = normalize_effort(effort)
    if effort != "ultra":
        return effort
    if kind == "agy":
        return "max"
    if kind == "claude":
        return "xhigh"  # ultra = xhigh plus ultracode (max is weaker and far dearer on fable), see agent_flags
    if kind == "pi":
        return pi_agent.thinking(effort)  # Pi has no ultra: max
    catalog = codex_catalog()
    if catalog is None:
        return "ultra"
    target = model or codex_config_defaults()[0]
    entry = next((m for m in catalog if m["slug"] == target), None)
    if entry is not None and "ultra" not in entry["efforts"]:
        return "max"
    return "ultra"


def agy_families(models=None):
    """{family: level suffixes in EFFORTS order} from agy model entries (dicts with "slug", or plain slugs).
    Only a real level suffix is split off (`gemini-4-neon-high` -> gemini-4-neon, high; `gemini-pro-orchestrator-neon`
    stays no family). Without models (None or empty) the known AGY_FAMILIES apply; a non-empty catalog with no
    level-suffixed models returns {}."""
    if not models:
        return {family: tuple(suffixes) for family, suffixes in AGY_FAMILIES.items()}
    found = {}
    for entry in models:
        slug = entry.get("slug") if isinstance(entry, dict) else entry
        if not isinstance(slug, str):
            continue
        family, _, suffix = slug.rpartition("-")
        if family and suffix in AGY_EFFORTS:
            found.setdefault(family, set()).add(suffix)
    return {family: tuple(s for s in AGY_EFFORTS if s in suffixes) for family, suffixes in found.items()}


MODELS_CACHE_MAX_BYTES = 1024 * 1024  # 1 MiB


def _read_agy_models_cache(bus_dir):
    """Read and validate the run's models-cache.json without following symlinks or blocking on a FIFO.
    Returns (fetched_at, models) or None."""
    if not bus_dir:
        return None
    raw = runs.read_regular(runtime(bus_dir, "models-cache.json"), MODELS_CACHE_MAX_BYTES)
    if raw is None:
        return None
    try:
        cached = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(cached, dict):
        return None
    fetched_at = cached.get("fetched_at")
    if isinstance(fetched_at, bool) or not isinstance(fetched_at, (int, float)) or not math.isfinite(fetched_at):
        return None
    models = cached.get("models")
    if not isinstance(models, list) or not models:
        return None
    for entry in models:
        if not isinstance(entry, dict):
            return None
        slug = entry.get("slug")
        if not isinstance(slug, str) or not slug.strip():
            return None
    return fetched_at, models


def agy_cached_models(bus_dir=None):
    """The models of the run's models-cache.json of any age, or None. Reads one file, never starts agy."""
    cached = _read_agy_models_cache(bus_dir or os.environ.get("BUS_DIR"))
    return cached[1] if cached is not None else None


def agy_model_slug(model, effort, models=None):
    """Appends the highest fitting level suffix to a known agy model family (from the models, otherwise
    from the cache of the run, otherwise from AGY_FAMILIES). A full name of a known family with an effort
    of its own (gemini-4-neon-xhigh with --effort high) gets the level of that effort; without an effort
    a full name stays as it is."""
    families = agy_families(models or agy_cached_models())
    suffixes = families.get(model)
    if not suffixes and effort and isinstance(model, str):
        family, _, level = model.rpartition("-")
        if level in AGY_EFFORTS and families.get(family):
            model, suffixes = family, families[family]
    if not suffixes or not effort:
        return model
    rank = EFFORTS.index(effort)
    fitting = [s for s in suffixes if EFFORTS.index(s) <= rank]
    return f"{model}-{fitting[-1] if fitting else suffixes[0]}"


def started_model(kind, model, effort, models=None):
    """The model name a client really starts with for --model and --effort, or "": the one place that
    fixes it for the start (agent_flags) and for every comparison with the running model (hook, --list,
    --watch). agy: the name agent_flags passes, agy_model_slug(model, effort): a family gets the highest
    fitting level of the effort (gemini-4-carbon with xhigh runs as -high), and a full name with an effort
    of its own gets the level of that effort (gemini-4-neon-high with --effort medium starts
    gemini-4-neon-medium). Every other client: the name as given (the effort is no part of it)."""
    model = model.strip() if isinstance(model, str) else ""
    if not model:
        return ""
    if kind == "agy":
        return agy_model_slug(model, _effort_name(effort), models)
    return model


AGY_TIERED = re.compile(r"-tiered(?=-|$)")


def agy_helper(model):
    """True for an internal helper of the agy orchestrator that a transcript names but no one can select
    (gemini-flash-worker-agy): never the model a session runs on."""
    return bool(isinstance(model, str) and AGY_HELPER.search(model.strip().lower()))


def agy_selectable(model, models=None):
    """The name agy takes as --model for a model its transcript reports, or None. The transcript also
    names variants (gemini-4-hydrogen-tiered-high for gemini-4-hydrogen-high) and internal helpers of the
    orchestrator (gemini-flash-worker-agy) that no one can select: a variant becomes its selectable name,
    a helper is None. Checked against the models (the cache of the run), without them against the known
    AGY_FAMILIES with their levels and the known AGY_STANDALONE models (gemini-pro-orchestrator-neon)."""
    if not isinstance(model, str) or not model.strip() or agy_helper(model):
        return None
    names = [model.strip()]
    if AGY_TIERED.sub("", names[0]) != names[0]:
        names.append(AGY_TIERED.sub("", names[0]))
    if models:
        slugs = {entry.get("slug") if isinstance(entry, dict) else entry for entry in models}
        return next((name for name in names if name in slugs), None)
    families = agy_families()
    for name in names:
        family, _, level = name.rpartition("-")
        if level in families.get(family, ()) or name in AGY_STANDALONE:
            return name
    return None


def agy_full_slug(model):
    """True for an agy model name that already carries its level (gemini-4-neon-xhigh)."""
    return bool(isinstance(model, str) and agents.agy_level(model)[1])


def conductor_settings(kind, model, effort, cfg=None):
    """(model, effort) of a conductor (team and Solo): what was given or inherited, otherwise the
    [conductor_models] and [conductor_efforts] of config.toml for this client. An agy model that already
    ends in its level takes no effort from there. Workers never come here."""
    if kind not in agents.CONDUCTOR_AGENTS:
        return model, effort
    cfg = config.load() if cfg is None else cfg
    if not model:
        model = cfg.conductor_model(kind) or None
    if not effort and not (kind == "agy" and agy_full_slug(model)):
        effort = normalize_effort(cfg.conductor_effort(kind) or None)
    return model, effort


def _model_name(value):
    """A model name from a transcript: one word that is no placeholder (Claude's "<synthetic>"), or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if (not text or len(text) > 200 or text[0] in "<-" or any(char.isspace() for char in text)
            or any(unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for char in text)):
        return None
    return text


def _effort_name(value):
    text = value.strip().lower() if isinstance(value, str) else ""
    return text if text in EFFORTS else None


def _transcript_model(obj, agent):
    """(model, effort) of one transcript line of the agent, or None when the line names no model."""
    if agent == "agy":
        if obj.get("type") == "PLANNER_RESPONSE" and _model_name(obj.get("model")):
            return _model_name(obj.get("model")), None
    elif agent == "claude":
        message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        if obj.get("type") == "assistant" and not obj.get("isSidechain"):
            model = _model_name(message.get("model")) or _model_name(obj.get("model"))
            if model:
                return model, _effort_name(obj.get("effort"))
    elif agent == "codex":
        payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
        if obj.get("type") == "turn_context" and _model_name(payload.get("model")):
            return (_model_name(payload.get("model")),
                    _effort_name(payload.get("effort")) or _effort_name(payload.get("reasoning_effort")))
    return None


def transcript_model_state(path, agent, models=None, strict=True):
    """(model, effort) a session really ran last, read from the end of its transcript (the last
    ROLLOUT_READ_LIMIT bytes, see lines_from_end): agy from the last
    model answer (its name carries the level, effort stays None), claude from the last assistant message
    of the main conversation (model and effort), codex from the last turn_context of the rollout file.
    A model switched by hand during the session is what the transcript shows from then on. (None, None)
    for a missing, unreadable or broken file and for a file without a model. Read only.

    agy: an internal helper step of the orchestrator (agy_helper: gemini-flash-worker-agy) is skipped and
    the search goes on backwards. The last model that is no helper is the answer, and the search never
    goes further back than to it: a variant name becomes the selectable one (agy_selectable, against the
    models or the cache of the run, without them the known families and standalone models). A name that is
    not known as selectable gives (None, None) with strict (what a successor may pass on as --model: never
    an older model from behind it), without strict the name itself (what a comparison with the expected
    model needs: another model is a difference, even an unknown one). agy keeps the same steps in
    transcript_full.jsonl next to transcript.jsonl: when one names no model, the other is read."""
    paths = [path] if path else []
    catalog = (models or agy_cached_models()) if agent == "agy" else None
    if agent == "agy" and path:
        folder, name = os.path.split(str(path))
        other = {"transcript.jsonl": "transcript_full.jsonl", "transcript_full.jsonl": "transcript.jsonl"}.get(name)
        if other:
            paths.append(os.path.join(folder, other))
    for candidate in paths:
        try:
            if not os.path.isfile(str(candidate)):
                continue
            for line in lines_from_end(str(candidate)):
                if b'"model"' not in line:
                    continue
                try:
                    obj = json.loads(line.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                found = _transcript_model(obj, agent) if isinstance(obj, dict) else None
                if found and agent == "agy":
                    if agy_helper(found[0]):
                        continue
                    name = agy_selectable(found[0], catalog)
                    if not name and not strict:
                        name = found[0]
                    return name, None
                if found:
                    return found
        except OSError:
            continue
    return None, None


def session_model_state(entry, agent, bus_dir=None, strict=True):
    """(model, effort) a session ran last, from the transcript its context entry (.ctx) names, or
    (None, None). Only an entry of this agent counts. A Codex entry without its rollout file finds it
    through its session id. agy checks the names against the model cache of the run in bus_dir; strict as
    in transcript_model_state."""
    if not isinstance(entry, dict) or entry.get("agent") != agent:
        return None, None
    path = entry.get("rollout_path") or entry.get("transcript_path")
    if not path and agent == "codex" and entry.get("session_id"):
        path = codex_rollout_path(entry["session_id"])
    models = agy_cached_models(bus_dir) if agent == "agy" and bus_dir else None
    return transcript_model_state(path, agent, models, strict) if path else (None, None)


def pi_model(model, cfg=None):
    """(provider, model id, context window or None) of the model a Pi worker runs: --model, otherwise
    [pi] default_model. UsageError without a model or for one that names no provider unambiguously.
    models.json is only read for a bare id and for the context window, never auth.json."""
    cfg = config.load() if cfg is None else cfg
    model = (model or "").strip() or cfg.pi_default_model
    if not model:
        raise UsageError(t("Error: Pi needs a model: --model provider/model, or default_model in the [pi] "
                           "table of {path}.", path=cfg.path), 2)
    models, _ = pi_agent.read_models()
    try:
        provider, model_id = pi_agent.resolve(model, models, pi_agent.models_path())
    except ValueError as exc:
        raise UsageError(t("Error: {message}", message=exc), 2) from None
    return provider, model_id, pi_agent.context_window(provider, model_id, models)


def pi_provider_model(model):
    """(provider, model id) of a model given as "provider/id", split at its first slash. ValueError for
    anything else: a Pi command line never goes without an explicit --provider and --model, so Pi (or a
    wrapper around it) never picks a model of its own."""
    text = pi_agent.plain(model)
    provider, slash, model_id = (text or "").partition("/")
    if not slash or not provider or not model_id:
        raise ValueError(t("A Pi worker needs its model as provider/model, e.g. ollama/qwen3:32b (got {model!r}).",
                           model=model))
    return provider, model_id


def pi_prompt_problem(prompt):
    """Why a first prompt cannot go to Pi, or "". Pi reads an argument that starts with @ as a file to
    attach, even behind `--`: such a prompt would hand Pi a file instead of the text."""
    if isinstance(prompt, str) and prompt.lstrip().startswith("@"):
        return t("Error: a prompt for Pi must not start with @: Pi would attach a file instead of sending the "
                 "text. Write it as '▶ @...' to keep it plain text.")
    return ""


def agent_flags(kind, model=None, effort=None):
    """Model and effort flags of a client, without binary and without prompt.

    Pi always gets an explicit provider: --provider P --model ID (see pi_provider_model), and --thinking."""
    effort = normalize_effort(effort)
    flags = []
    if kind == "pi":
        provider, model_id = pi_provider_model(model)
        flags += ["--provider", provider, "--model", model_id]
        if effort:
            flags += ["--thinking", pi_agent.thinking(effort)]
    elif kind == "codex":
        flags.append("--no-daemon")
        if model:
            flags += ["-m", model]
        if effort:
            flags += ["-c", f'model_reasoning_effort="{effective_effort(kind, effort, model)}"']
    elif kind == "claude":
        if model:
            flags += ["--model", model]
        if effort == "ultra":
            flags += ["--effort", effective_effort(kind, effort), "--settings", '{"ultracode":true}']
        elif effort:
            flags += ["--effort", effort]
    else:
        if model:
            flags += ["--model", started_model(kind, model, effort)]
        if effort:
            flags += ["--effort", effective_effort(kind, effort, model)]
    return flags


CONVERSATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")


def valid_conversation_id(value):
    """The id as text if it looks like a conversation id (no whitespace, no leading dash), otherwise None."""
    text = str(value or "").strip()
    return text if CONVERSATION_ID.match(text) and text.lower() != "unknown" else None


def pi_argv(binary, initial_prompt, model, effort, system_prompt, session_file, name, cfg=None):
    """Command line of a Pi worker, always in this order: binary, --provider/--model, --thinking,
    --tui-mode regular (the normal screen, so --read and the scrollback see everything), --offline, the
    role card through --append-system-prompt, the bound session file and its name, then [pi] extra_args,
    and the prompt behind `--`. ah01's own options come first, so no extra option can take one of them
    as its value. A conversation is never resumed: a Pi worker is spawned fresh.

    ValueError without provider and model, for a prompt that starts with @ (see pi_prompt_problem) and
    for extra_args outside the list of config.pi_extra_args."""
    cfg = config.load() if cfg is None else cfg
    if pi_prompt_problem(initial_prompt):
        raise ValueError(pi_prompt_problem(initial_prompt))
    extra, problems = config.pi_extra_args(cfg.pi_extra_args)
    if problems:
        raise ValueError(t("[pi] extra_args are not passed on: entry {number} {reason}.",
                           number=problems[0][0], reason=problems[0][1]))
    argv = [binary, *agent_flags("pi", model, effort), "--tui-mode", "regular"]
    if cfg.pi_offline:
        argv.append("--offline")
    if system_prompt:
        argv += ["--append-system-prompt", system_prompt]
    if session_file:
        argv += ["--session", session_file]
    if name:
        argv += ["--name", name]
    argv += extra
    return argv + ["--", initial_prompt] if initial_prompt else argv


def build_agent_argv(kind=None, initial_prompt="", model=None, effort=None, resume_id=None, system_prompt="",
                     session_file="", name=""):
    """Command line of the client. With resume_id it resumes exactly that conversation:
    agy --conversation <id>, claude --resume <id>, codex resume <id>. A prompt follows only if one was
    passed: a pure resume starts no turn.

    system_prompt is text for Claude Code's --append-system-prompt (the role card of a Claude without a
    working hook, see start). The other clients have no such flag and ignore it.

    Claude Code gets its prompt behind `--`, the end of its options: the prompt is text of the user and
    may begin with a dash (`ah01 --claude -- --version explained`). Without the boundary Claude Code
    would read such a prompt as one of its own options, with it the text arrives as the prompt.

    Pi (a worker only) is built by pi_argv; session_file and name are its own."""
    kind = (kind or default_kind()).strip().lower()
    if kind == "pi":
        if resume_id:
            raise ValueError(t("A Pi worker resumes no conversation: spawn it fresh."))
        return pi_argv(agents.resolve_agent_binary(kind), initial_prompt, model, effort, system_prompt,
                       session_file, name)
    binary, flags = agents.resolve_agent_binary(kind), agent_flags(kind, model, effort)
    if system_prompt and kind == "claude":
        flags += ["--append-system-prompt", system_prompt]
    if resume_id:
        if kind == "codex":
            argv = [binary, "resume", *flags, resume_id]
        else:
            argv = [binary, *flags, "--conversation" if kind == "agy" else "--resume", resume_id]
    else:
        argv = [binary] + flags
    if not initial_prompt:
        return argv
    if kind == "agy":
        return argv + ["-i", initial_prompt]
    if kind == "claude":
        return argv + ["--", initial_prompt]
    return argv + [initial_prompt]


def agy_models_live():
    """`agy models` with a short timeout. Returns a list, or None on timeout, error or empty output."""
    binary = agents.find_agent_binary("agy")
    if binary is None:
        return None
    try:
        proc = subprocess.run([binary, "models"], capture_output=True, timeout=AGY_MODELS_TIMEOUT_S,
                              stdin=subprocess.DEVNULL, **_platform.UTF8_SUBPROCESS)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    models = []
    for line in ANSI.sub("", proc.stdout).splitlines():
        slug, sep, name = line.strip().partition("\t")
        if sep and slug and " " not in slug:
            models.append({"slug": slug, "display_name": name.strip() or slug, "efforts": list(AGY_EFFORTS)})
    return models or None


def agy_models(bus_dir=None, live=True, store=True):
    """agy models: fresh cache, otherwise live, otherwise the old cache, otherwise the known families.
    A live answer goes into the cache of the run, unless store is False."""
    cache_path = runtime(bus_dir, "models-cache.json") if bus_dir else None
    cached = _read_agy_models_cache(bus_dir) if bus_dir else None
    if cached is not None and 0 <= time.time() - cached[0] < MODELS_CACHE_TTL_S:
        return cached[1], "cache"
    found = agy_models_live() if live else None
    if found:
        if store and cache_path and os.path.isdir(bus_dir) and run_open(bus_dir):
            try:
                write_atomic(cache_path, json.dumps({"fetched_at": time.time(), "models": found}, ensure_ascii=False))
            except OSError:
                pass
        return found, "live"
    if cached is not None:
        return cached[1], "stale-cache"
    fallback = [{"slug": f"{family}-{suffix}", "display_name": f"{family}-{suffix}", "efforts": list(AGY_EFFORTS)}
                for family, suffixes in AGY_FAMILIES.items() for suffix in suffixes]
    return fallback, "fallback"


def pi_models_report(cfg):
    """The Pi block of --models: its settings from [pi] and the models of Pi's models.json (plain facts
    only, never a key, a header or an address of a provider; auth.json is never opened)."""
    models, problem = pi_agent.read_models()
    return {
        "enabled": cfg.is_enabled("pi"), "default_model": cfg.pi_default_model or None,
        "default_effort": cfg.pi_default_effort or None, "efforts": list(pi_agent.EFFORTS),
        "ultra": t("clamped to max"), "source": f"{pi_agent.MODELS_FILE} {problem}" if problem else pi_agent.MODELS_FILE,
        "models": [{"slug": m["slug"], "display_name": m["display_name"], "context_window": m["context_window"],
                    "efforts": list(pi_agent.EFFORTS)} for m in models],
    }


def _claude_json(path, dir_fd=None):
    raw = runs.read_regular(path, MODELS_CACHE_MAX_BYTES, dir_fd)
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _claude_models(catalog):
    if not isinstance(catalog, dict) or catalog.get("surface", "cc") != "cc":
        return None
    config = catalog.get("config")
    if not isinstance(config, dict) or not isinstance(config.get("models"), list):
        return None
    models, families = {}, {}
    for model in config["models"]:
        if not isinstance(model, dict) or model.get("disabled") is True or model.get("section", "main") != "main":
            continue
        slug = _model_name(model.get("id"))
        if not slug or slug in models:
            continue
        runtime = model.get("runtime") if isinstance(model.get("runtime"), dict) else {}
        levels = runtime.get("effort_levels")
        efforts = [level for level in EFFORTS if level in levels] if isinstance(levels, list) else []
        if not efforts:
            efforts = list(EFFORTS)
        elif "xhigh" in efforts and "ultra" not in efforts:
            efforts.append("ultra")
        name = model.get("name")
        display = name.strip() if isinstance(name, str) else ""
        entry = {"slug": slug, "display_name": display or slug, "efforts": efforts}
        description = model.get("description")
        if isinstance(description, str) and description.strip():
            entry["description"] = description.strip()[:MODEL_DESCRIPTION_MAX].rstrip()
        family = runtime.get("family")
        if isinstance(family, str) and family.strip():
            entry["family"] = family.strip()
            families.setdefault(entry["family"], slug)
        if runtime.get("default_effort") in EFFORTS:
            entry["default_effort"] = runtime["default_effort"]
        models[slug] = entry
    if not models:
        return None
    aliases = {}
    targets = config.get("provider_alias_targets")
    for alias in CLAUDE_ALIASES:
        provider = targets.get(alias) if isinstance(targets, dict) else None
        target = _model_name(provider.get("default")) if isinstance(provider, dict) else None
        if target or alias in families:
            aliases[alias] = target or families[alias]
    return list(models.values()), aliases


def claude_catalog(config_dir=None):
    """Active models and alias targets from the newest usable Claude Code catalog."""
    return claude_catalog_file(config_dir)[0]


def claude_catalog_file(config_dir=None):
    """(what claude_catalog returns, the raw data of that catalog file), or (None, {}) without one."""
    config_dir = config_dir or claude_home()
    best, result = None, (None, {})
    try:
        with contextlib.ExitStack() as stack:
            folder = None
            # The configuration root may be a dotfiles link. Keep links out of the cache tree.
            for path in (os.path.realpath(config_dir), "cache", "model-catalog"):
                folder = stack.enter_context(_platform.open_dir(path, folder))
            for name in _platform.listdir(folder):
                if not name.endswith(".json") or name.endswith(".badges.json") or name == "published-floor.json":
                    continue
                try:
                    info = _platform.lstat_entry(folder, name)
                except OSError:
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_size > MODELS_CACHE_MAX_BYTES:
                    continue
                data = _claude_json(name, folder)
                fetched = data.get("fetchedAt", 0)
                if type(fetched) not in (int, float) or (isinstance(fetched, float) and not math.isfinite(fetched)):
                    continue
                rank = (fetched, info.st_mtime_ns, name.endswith("-cc.json"), name)
                if best is None or rank > best:
                    parsed = _claude_models(data.get("catalog"))
                    if parsed:
                        best, result = rank, (parsed, data)
    except OSError:
        pass
    return result


def _claude_report(cfg):
    config_dir = claude_home()
    settings = _claude_json(os.path.realpath(os.path.join(config_dir, "settings.json")))
    catalog = claude_catalog(config_dir)
    models, aliases = catalog or ([], {})
    active = {model["slug"]: model for model in models}
    for alias in CLAUDE_ALIASES:
        target = aliases.get(alias)
        entry = active.get(alias)
        if entry is None:
            efforts = active.get(target, {}).get("efforts", EFFORTS)
            entry = {"slug": alias, "display_name": alias, "efforts": list(efforts)}
            models.append(entry)
        if target:
            entry["resolves_to"] = target
    # Preferences can outlive a model. Only apply them to entries already selected above.
    preferences = settings.get("modelSettings")
    if isinstance(preferences, dict):
        for model in models:
            pref = preferences.get(model["slug"])
            if isinstance(pref, dict) and pref.get("effortLevel") in EFFORTS:
                model["default_effort"] = pref["effortLevel"]
    return {
        "enabled": cfg.is_enabled("claude"), "default_model": settings.get("model"),
        "default_effort": settings.get("effortLevel"),
        "efforts": list(EFFORTS), "ultra": t("--effort xhigh plus ultracode"),
        "source": "model-catalog" if catalog else "aliases", "aliases": aliases, "models": models,
    }


def models_report(bus_dir=None):
    """What `ah01 --models` shows: the catalogs of the agents without the models of [blocked_models]. An
    alias goes with the model it stands for and is back once it stands for another one. An agent with
    blocked models names them under "blocked"."""
    cfg = config.load()
    report = model_catalogs(cfg, bus_dir)
    for kind, block in report.items():
        if not cfg.blocked_for(kind):
            continue
        aliases = block.get("aliases")
        block["models"] = [model for model in block["models"]
                           if not blocked_model(kind, model["slug"], cfg=cfg, aliases=aliases, models=block["models"])]
        if aliases is not None:
            block["aliases"] = {alias: target for alias, target in aliases.items()
                                if not cfg.is_model_blocked(kind, alias, target)}
        if "families" in block:
            block["families"] = {family: list(levels) for family, levels in agy_families(block["models"]).items()
                                 } if block["models"] else {}
        block["blocked"] = list(cfg.blocked_for(kind))
    return report


def model_catalogs(cfg, bus_dir=None, store=True):
    """The catalogs of the agents as the clients offer them, blocked models included."""
    codex = codex_catalog()
    codex_model, codex_effort = codex_config_defaults()
    agy, agy_source = agy_models(bus_dir, live=cfg.is_enabled("agy"), store=store)
    report = {
        "agy": {
            "enabled": cfg.is_enabled("agy"), "default_model": None, "efforts": list(AGY_EFFORTS),
            "ultra": t("clamped to max"),
            "families": {family: list(suffixes) for family, suffixes in agy_families(agy).items()},
            "source": agy_source, "models": agy,
        },
        "claude": _claude_report(cfg),
        "codex": {
            "enabled": cfg.is_enabled("codex"), "default_model": codex_model, "default_effort": codex_effort,
            "efforts": list(EFFORTS), "ultra": t("only models that offer ultra, otherwise max"),
            "source": "models_cache.json" if codex is not None else "models_cache.json missing",
            "models": [{"slug": m["slug"], "display_name": m["display_name"], "efforts": m["efforts"],
                        **({"description": m["description"]} if "description" in m else {})}
                       for m in (codex or []) if m.get("visibility") in (None, "list")],
        },
    }
    if cfg.shows_pi():
        report["pi"] = pi_models_report(cfg)
    return report


def cmd_models(prog, argv, bus_dir=None):
    """`--models` prints models_report as JSON, `--models --check` compares the catalogs (models_check.py)."""
    if argv and argv != ["--json"]:
        from . import models_check
        return models_check.main(prog, argv, bus_dir)
    print(json.dumps(models_report(bus_dir), ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Question detection
# ---------------------------------------------------------------------------

DEFAULT_TIMEOUT_S = 300.0
READ_LINES = 80          # screen lines read: fence and dialog detection sees the whole screen
TAIL_LINES = 25          # visible lines per triggering worker on "event" (cut after find_question)
TIMEOUT_TAIL_LINES = 8   # visible lines per worker on "timeout" (a look for a wrong track)
PROMPT_LINES = 15        # questions sit in the lower part of the TUI
CONTEXT_BELOW = 3        # non-empty lines below the last question line belong to the fingerprint
RESULT_STABLE_S = 2.0
WATCH_CAPTURE_INTERVAL_S = 6.0   # a freshly reported working worker's screen is read at most this often
WATCH_STALL_S = 600.0            # a working worker whose screen has not changed this long counts as silent

# Interactive question and confirmation indicators of claude, codex and agy. Deliberately NOT:
# "? for shortcuts", "bypass permissions on", "› Ask Codex to do anything", "esc to interrupt"
# and agy's working footer "esc to cancel  Gemini …" (so "Esc to cancel" only counts with "Enter").
TRUST_OPTION = re.compile(r"^[\s│┃|║╎>❯›»•●○◦▸▶*·-]*\d+[.)]\s+Trust and continue[\s│┃|║╎]*$")
QUESTION_PATTERNS = (
    ("Trust this folder", re.compile(r"^[\s│┃|║╎]*Trust this (?:folder|directory)\?[\s│┃|║╎]*$")),
    ("Trust and continue", TRUST_OPTION),
    ("? N question", re.compile(r"\?\s*\d+\s+questions?\b")),
    ("Action Required", re.compile(r"\bAction Required\b")),
    ("Press r to retry", re.compile(r"\bPress r to retry\b", re.I)),
    ("Do you want to", re.compile(r"\bDo you want to\b")),
    ("Would you like to", re.compile(r"\bWould you like to\b")),
    ("Allow", re.compile(r"^[\s│┃|║╎>❯›»•●○◦▸▶*·-]*(?:\d+[.)]\s*)?Allow\s")),
    ("Yes, allow", re.compile(r"\bYes,\s+allow\b", re.I)),
    ("Enter to confirm", re.compile(r"\benter to confirm\b", re.I)),
    ("Enter to select", re.compile(r"\benter to select\b", re.I)),
    ("Esc to cancel", re.compile(r"\benter\b.*\besc to cancel\b|\besc to cancel\b.*\benter\b", re.I)),
    ("[y/N]", re.compile(r"\[[yY]/[nN]\]|\([yY]/[nN]\)")),
    ("QUESTION", protocol.PANE_QUESTION),  # the protocol word of a worker, English or German
)
# Codex's start dialog for a new version (with auto_update off, or postponed for a running session) only
# counts as a whole: its head and, below it in the same lines, one of its options. Each line must have the
# real shape and end there, in the binary the option reads "Update now (runs `<command>`)": the head
# "Update available · <old> -> <new>" (0.172.0, no "!") or the older "Update available!" alone or with a
# version change (also with "·"), the options "Update now" (optional "(runs ...)" only) and
# "Skip until next version", frame characters aside. English prose behind them, a quoted line ("> ...") or
# an explaining list line ("- ...", "* ...") is neither head nor option.
_FRAME = "│┃|║╎"
_VERSION = r"v?\d[\w.+-]*"
_CHANGE = r"\s*(?:->|→|=>)\s*"
CODEX_UPDATE_HEAD = re.compile(
    rf"^[\s{_FRAME}]*(?:[^\w\s>*#+-]+\s*)?Update available"
    rf"(?:!(?:\s*·?\s*{_VERSION}(?:{_CHANGE}{_VERSION})?)?|\s*·?\s*{_VERSION}{_CHANGE}{_VERSION})[\s{_FRAME}]*$")
CODEX_UPDATE_OPTION = re.compile(
    rf"^[\s{_FRAME}❯›»●○◦▸▶]*(?:\d+[.)]\s*)?(Update now|Skip until next version)(?:(?<=now)\s*\(runs\b[^)]*\))?[\s{_FRAME}]*$")
QUOTED = (re.compile(r"`[^`]*`"), re.compile(r"[\"„“”][^\"„“”]*[\"„“”]"))
# Below a fence (```) that is still open only real TUI dialog technique counts as a question, never
# quoted code: the dialog heads and options themselves, or a question line with a selection menu or
# confirmation footer below it.
TUI_PROMPT = re.compile(r"\?\s*\d+\s+questions?\b|\bAction Required\b|\b[Pp]ress r to retry\b|\bAllow once\b"
                        r"|\bAllow for this session\b|\[[yY]/[nN]\]|\([yY]/[nN]\)")
TUI_MENU = re.compile(r"^[\s│┃|║╎]*[❯›●▸▶]\s*\d+[.)]\s|\benter to (?:confirm|select)\b"
                      r"|\benter\b.*\besc to cancel\b|\besc to cancel\b.*\benter\b", re.I)

# Ticking parts (run time, clock, percent, token counters) only exist in TUI status, spinner and footer
# lines; only there they are neutralized. Question and command lines keep their digits, times and
# command characters in the fingerprint: "deploy release-1" != "release-2", "timeout 10s make" != "20s",
# "ffmpeg -ss 00:10" != "00:20", "rm -rf ~/build" != "rm -rf /build".
_DUR = r"\d+(?:[.,]\d+)?(?:ms|s|m|h\b|\s?(?:secs?|mins?)\b)"
VOLATILE = (
    (re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?\s?[kKmM]?\s+tokens?\b"), "# tokens"),   # ↓ 1.2k tokens
    (re.compile(rf"(?<![\w.-]){_DUR}(?:\s*{_DUR})*(?![\w.])"), "#t"),              # 12s, 1m 23s, 12.3s
    (re.compile(r"(?<![\w.:])\d{1,2}:\d{2}(?::\d{2})?(?![\w:])"), "#t"),           # 01:23, 13:39:05
    (re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?\s?%"), "#%"),                          # 73% context left
)
# Status, spinner or footer line: "• Working (14s • esc to interrupt)", "✻ Percolating… (12s · ↓ 1.2k
# tokens)", "73% context left", "Ctx Used: 41% | Weekly: 12%", agy's "esc to cancel  Gemini …". Lines
# that are themselves a question or permission line never count as status (see find_question).
STATUS_LINE = re.compile(
    r"\besc to (?:interrupt|cancel)\b|\bWorking\s*\(|\w(?:…|\.{3})\s*\(|\b(?:Percolating|Thinking)\b"
    r"|\bcontext (?:left|used)\b|\bCtx Used:|\bWeekly:|\d\s?[kKmM]?\s+tokens?\b", re.I)


def normalize(line, status=False):
    if status:
        for pattern, repl in VOLATILE:  # ticking timers and counters do not change the fingerprint
            line = pattern.sub(repl, line)
        line = re.sub(r"[^\w\s#.,:;!?()\[\]/'\"<>=+-]", "", line)  # spinner and frame
    else:
        # Only frame and selection markers go (❯ › ● │); ~ $ * | & stay.
        line = re.sub(r"[^\x21-\x7e\w\s]", "", line)
    return " ".join(line.split())


def tui_dialog_line(lines, index):
    """Real dialog line below an open fence: dialog head or option, or a question with menu or
    confirmation below it."""
    line = lines[index]
    if TUI_PROMPT.search(line) or TRUST_OPTION.fullmatch(line):
        return True
    if not any(pattern.search(line) for _, pattern in QUESTION_PATTERNS) and not CODEX_UPDATE_HEAD.search(line):
        return False
    return any(TUI_MENU.search(below) for below in lines[index + 1:])


# A fence of tildes is a line of its own, with at most the name of a language behind it. A row of
# tildes inside other text is none: compilers underline code that way ("    ~~~~^~~~").
CODE_FENCE = re.compile(r"\s*(?:(`{3,})|(~{3,})(?=[ \t]*[\w+#.-]*[ \t]*$))")


def code_block_rows(lines):
    """Rows inside Markdown code blocks over all lines read, tracked from top to bottom. A block is
    fenced with backticks (```) or with tildes (~~~). It ends at a line that holds nothing but a
    fence of the same kind that is at least as long as the opening one: the other kind, a shorter
    fence (a block inside a ````markdown block) and a fence with text behind it are code.

    Closed blocks are code including their fences. A fence still open at the end (a long or streaming
    block) turns everything below it into code, up to the first real TUI dialog line: a dialog is drawn
    below the chat and ends the code display, quoted question text inside the block never triggers."""
    rows, start, fence = set(), None, ""
    for index, line in enumerate(lines):
        mark = CODE_FENCE.match(line)
        if mark is None:
            continue
        run = mark.group(1) or mark.group(2)
        if start is None:
            start, fence = index, run
        elif run[0] == fence[0] and len(run) >= len(fence) and not line[mark.end():].strip():
            rows.update(range(start, index + 1))
            start = None
    if start is not None:
        dialog = next((i for i in range(start + 1, len(lines)) if tui_dialog_line(lines, i)), len(lines))
        rows.update(range(start, dialog))
    return rows


def codex_update_dialog(texts):
    """[(index, label)] of Codex's update dialog in {index: line} (unquoted, not yet a question line): the
    head "Update available!" and the options below it. Nothing without both."""
    heads = [index for index, text in texts.items() if CODEX_UPDATE_HEAD.search(text)]
    options = [(index, match.group(1)) for index, text in texts.items()
               for match in [CODEX_UPDATE_OPTION.search(text)] if match]
    heads = [head for head in heads if any(index > head for index, _ in options)]
    if not heads:
        return []
    return [(index, "Update available!") for index in heads] + [hit for hit in options if hit[0] > min(heads)]


def find_question(tail):
    """(fingerprint, labels) of an open question in the visible lines of a block, or (None, [])."""
    masked = code_block_rows(tail)
    offset = max(0, len(tail) - PROMPT_LINES)
    window = tail[offset:]
    hits, texts = [], {}
    for index, line in enumerate(window):
        if offset + index in masked:  # quoted code in the chat is not an open question
            continue
        text = line
        for quoted in QUOTED:  # quoted rules or code in the chat are not an open question
            text = quoted.sub(" ", text)
        for label, pattern in QUESTION_PATTERNS:
            if pattern.search(text):
                hits.append((index, label))
                break
        else:
            texts[index] = text
    hits += codex_update_dialog(texts)
    hits.sort()
    if not hits:
        return None, []
    hit_rows = {index for index, _ in hits}
    # Fingerprint: up to 3 lines above the first and up to 3 non-empty lines below the last question
    # line, so that action, options and target below a dialog head ("Action Required") count too.
    end, extra = hits[-1][0] + 1, 0
    while end < len(window) and extra < CONTEXT_BELOW:
        if window[end].strip() and offset + end not in masked:
            extra += 1
        end += 1
    span = [normalize(window[i], status=i not in hit_rows and bool(STATUS_LINE.search(window[i])))
            for i in range(max(0, hits[0][0] - 3), end) if offset + i not in masked]
    digest = hashlib.sha1("\n".join(span).encode()).hexdigest()[:16]
    return digest, sorted({label for _, label in hits}) + [window[hits[0][0]].strip()[:160]]


# A worker that runs into the usage or rate limit of its client stops with a message of that client.
# Only such a message counts, never the words in ordinary text: the line has to begin with it (after
# frame and marker characters of the TUI, never after a Markdown bullet) or begin with an error prefix
# of the client that names the limit. The sentences are the ones Claude Code, Codex and Antigravity
# print: "You've hit your limit", "You've hit your usage limit", "5-hour limit reached", "Rate limit
# reached", "Quota exceeded", "429 Too Many Requests", "API Error: 429 ...".
#
# Two kinds of sentences. The first only a client says about itself, so it counts wherever it begins a
# line. The second (a status code, "rate limit reached", "too many requests", an error line that names
# a limit) is also what an agent writes when it reports on its work ("HTTP 429: the test passed after
# the retry"). It has to be the whole message or go on the way a client goes on (a separator, "for
# ...", a hint to wait or to try again), never with a free sentence behind a colon or a comma, and it
# never counts inside an answer of the agent (see find_rate_limit).
_LIMIT_LEAD = r"^[\s│┃|║╎]*(?:[■▲⚠✗✘✕×⎿●⏺!]\s*)*"
_LIMIT_END = r"(?=\s*(?:$|[.:·∙•|,;!(-]))"
_LIMIT_CUE = r"(?:please\b|try again\b|retry (?:after|in)\b|wait\b|resets?\b|upgrade\b)"
_LIMIT_TAIL = r"(?:(?=[\s.!)\]]*$)|(?=\s*[.·∙•|(])|(?=\s*[:,;-]\s*" + _LIMIT_CUE + r"))"
_LIMIT_NAMED = (r"(?:\brate[ _-]?limit|\busage limit\b|\bquota (?:exceeded|exhausted)\b"
                r"|\bexceeded your (?:current )?quota\b|\bRESOURCE_EXHAUSTED\b"
                r"|\bexhausted your (?:capacity|quota)\b|\btoo many requests\b"
                r"|\b(?:HTTP|status)(?: code)?:?\s*429\b)")
# What follows the status code of an API error of the client: nothing, the JSON of the error, a
# separator, or the reason ("Too Many Requests", "rate_limit_error") and then one of those. A sentence
# that goes on behind it ("API Error: 429 Too Many Requests is now covered by the retry test") is prose.
_LIMIT_API_TAIL = (r"(?=\s*(?:[.!)\]]*\s*$|[{·∙•|]"
                   r"|(?:too many requests|rate[ _-]?limit\w*)[\s.!)\]]*(?:$|[{·∙•|])))")
CLIENT_LIMIT_PATTERNS = tuple(re.compile(_LIMIT_LEAD + body, re.I) for body in (
    r"you(?:'|’)ve (?:hit|reached) your (?:[\w-]+ ){0,2}limit\b" + _LIMIT_END,
    r"(?:claude )?(?:usage|session|weekly|5-hour) limit reached\b" + _LIMIT_END,
    r"you have exhausted your (?:capacity|quota)\b",
    r"\[?API Error\b[^a-z]*?\b429\b" + _LIMIT_API_TAIL,
    r"\[?API Error\b[^a-z{]*\{[^a-z]*?\b429\b",  # the code inside the JSON of the error ({"code":429,...})
))
RATE_LIMIT_PATTERNS = CLIENT_LIMIT_PATTERNS + tuple(re.compile(_LIMIT_LEAD + body, re.I) for body in (
    r"rate limit (?:exceeded|reached)\b(?:" + _LIMIT_TAIL + r"|(?=\s+(?:for|on)\b))",
    r"quota (?:exceeded|exhausted)\b(?:" + _LIMIT_TAIL + r"|(?=\s+for\b))",
    r"(?:(?:HTTP|status)(?: code)?:?\s*)?429\b[\s:,-]*too many requests\b" + _LIMIT_TAIL,
    r"too many requests\b" + _LIMIT_TAIL,
    r"(?:HTTP|status)(?: code)?:?\s*429\b(?=[\s.!)\]]*$)",
    r"(?:\[?API Error\b|(?:stream )?error:|unexpected status\b|request failed\b).*?" + _LIMIT_NAMED,
))
# A turn that is still running, or a request the client is about to repeat by itself, is no wall.
LIMIT_NOT_FINAL = re.compile(r"\besc to interrupt\b|\bWorking\s*\(|^\s*esc to cancel\b(?!.*\benter\b)", re.I)
LIMIT_RETRY = re.compile(r"\bretrying\b|\battempt \d+\s*/\s*\d+", re.I)
# The first character of a transcript line says who speaks: the agent (its answer, its tool call) or
# the client (an error, a tool result, a notice). Lines without one continue the line above them.
LINE_MARK = re.compile(r"^[\s│┃|║╎]*([⏺●•✦■▲⚠✗✘✕×⎿!])")
AGENT_MARKS = "⏺●•✦"


def find_rate_limit(tail):
    """(fingerprint, line) of a usage or rate limit message of the client at the end of the visible
    lines of a block, or (None, "").

    The same hygiene as find_question: only the lower part of the screen, nothing inside a code block
    (fenced with backticks or tildes) and nothing that is quoted. What is left is read as a whole,
    from the newest line upwards:

    - A screen that still shows a running turn is no wall. Quoted or fenced text that merely names the
      spinner ("esc to interrupt") does not count as one.
    - A retry the client announces ("Retrying in 5 seconds (attempt 3/10)") belongs to the error above
      it: as long as that announcement is the newest word on the request, the client is still at it.
      Only a message below the last retry line is final.
    - Inside an answer of the agent (a line with its marker, and the lines that continue it) only the
      sentences count that a client alone says about itself. A status code or "rate limit reached" in
      an answer is a report on the work, and so is everything above a line the agent wrote later: the
      turn went on after it."""
    window_start = max(0, len(tail) - PROMPT_LINES)
    masked = code_block_rows(tail)
    rows = []  # (index, text without quotes) of the lower part of the screen, code blocks left out
    for index in range(window_start, len(tail)):
        if index in masked:
            continue
        text = tail[index]
        for quoted in QUOTED:
            text = quoted.sub(" ", text)
        rows.append((index, text))
    if any(LIMIT_NOT_FINAL.search(text) for _, text in rows):
        return None, ""

    def speaker(index):
        """The marker of the line, or of the nearest line above it that has one ("" for none)."""
        for above in range(index, -1, -1):
            mark = None if above in masked else LINE_MARK.match(tail[above])
            if mark is not None:
                return mark.group(1)
        return ""

    for index, text in reversed(rows):  # the newest message counts
        if not text.strip():
            continue
        if LIMIT_RETRY.search(text):
            return None, ""
        mark = speaker(index)
        patterns = CLIENT_LIMIT_PATTERNS if mark and mark in AGENT_MARKS else RATE_LIMIT_PATTERNS
        if any(pattern.search(text) for pattern in patterns):
            digest = hashlib.sha1(normalize(tail[index], status=True).encode()).hexdigest()[:16]
            return digest, " ".join(tail[index].split())[:160]
        own = LINE_MARK.match(tail[index])
        if own is not None and own.group(1) in AGENT_MARKS:
            return None, ""  # an answer of the agent without such a message: nothing above it is final
    return None, ""


def work_proven(bus_dir, block, memo):
    """Whether a worker that stands still provably had work to do: a watch of this run saw it working
    (remembered in the watch state), or the registry of the run records a prompt that was sent to it
    (--spawn with a task, --prompt). A block that only ever sat there idle has run into no wall,
    whatever text is on its screen."""
    if memo.get("seen_working"):
        return True
    entry = registry_load(bus_dir).get(block)
    return isinstance(entry, dict) and _number(entry.get("last_prompt_at")) is not None


def result_delivered(bus_dir, name, result):
    """True if the worker handed in the report for the task it is on: result-<name>.md opens with a
    final status (done, approved, revision, split) and is not older than its task file. A report from
    an earlier task, a QUESTION and a missing report are no delivery.

    A report whose head names a task (name@rev) while a task is bound decides by that reference alone: only
    exactly the bound name and revision is a delivery. Another worker's task (api-check@1 for api@1), an older
    or a not yet assigned revision (api@3 for api@2) is none. Without such a head the modification times
    decide, as before."""
    if not result or not result.get("exists") or result.get("status_key") in (None, "question"):
        return False
    binding = cards.task_binding(bus_dir, name) if bus_dir and name else None
    stated = result.get("task") or ""
    if stated and binding and binding.get("task"):
        try:
            return protocol.parse_task_ref(stated) == protocol.parse_task_ref(binding["task"])
        except ValueError:
            return False
    task = (cards.active_task_file(bus_dir, name, bound_file=(binding or {}).get("task_file", ""))
            if bus_dir and name else "")
    try:
        return not task or result.get("mtime_ns", 0) >= os.stat(task).st_mtime_ns
    except OSError:
        return True


_REPORT_CACHE = {}   # path -> ((mtime_ns, size), parsed report): the watch reads every tick


def read_report_cached(path, stamp):
    """protocol.read_report, read again only when the file changed."""
    cached = _REPORT_CACHE.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    parsed = protocol.read_report(path)
    if len(_REPORT_CACHE) > 256:
        _REPORT_CACHE.clear()
    _REPORT_CACHE[path] = (stamp, parsed)
    return parsed


def report_head(parsed):
    """The compact head of a structured report for the watch, or None for a report without a valid head."""
    if not parsed or not parsed.get("has_header") or parsed.get("errors") or not parsed.get("status_key"):
        return None
    header = parsed["header"]
    head = {"status_key": parsed["status_key"], "first_line": parsed["first_line"][:200]}
    if header["task"]:
        head["task"] = header["task"]
    if header["summary"]:
        head["summary"] = header["summary"][:1000]
    if header["files"]:
        head["files"] = header["files"][:20]
        if len(header["files"]) > 20:
            head["files_total"] = len(header["files"])
    if header["checks"]:
        head["checks"] = [{"cmd": c["cmd"][:200], "exit": c["exit"], **({"note": c["note"][:200]} if c["note"] else {})}
                          for c in header["checks"][:10]]
    for key in ("gaps", "assumptions", "questions"):
        if header[key]:
            head[key] = [item[:300] for item in header[key][:10]]
    return head


def result_info(bus_dir, name):
    """State of result-<name>.md: file, exists, mtime, first_line, status_key (protocol.parse_status)
    and question (the first line is the protocol word QUESTION, in English or German). A report with a
    structured head (protocol.read_report) adds has_header, task (name@rev, if stated) and head (the
    compact head, see report_head); a report without one stays exactly as before."""
    if not name or not bus_dir:
        return None
    path = os.path.join(bus_dir, f"result-{name}.md")
    info = {"file": path, "exists": False}
    try:
        st = os.stat(path)
    except OSError:
        return info
    info.update(exists=True, mtime=st.st_mtime, mtime_ns=st.st_mtime_ns)
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            first = next((line.strip() for line in handle.read(4096).splitlines() if line.strip()), "")
        info["first_line"] = first[:200]
        info["status_key"] = protocol.parse_status(first)
        info["question"] = bool(protocol.RESULT_QUESTION.match(first))
    except OSError:
        pass
    parsed = read_report_cached(path, (st.st_mtime_ns, st.st_size))
    if parsed and parsed.get("has_header"):
        info["has_header"] = True
        head = report_head(parsed)
        if head:
            info["head"] = head
            if head.get("task"):
                info["task"] = head["task"]
    return info


# ---------------------------------------------------------------------------
# Watch loop
# ---------------------------------------------------------------------------

def load_state(path):
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    if not path:
        return
    try:
        write_atomic(path, json.dumps(state, ensure_ascii=False))
    except OSError:
        pass


HANDOVER_TRIGGER = "handover_ready_to_close"
HANDOVER_LATE_TRIGGER = "handover_late_messages"   # old block closed by hand, late user input still waits
HANDOVER_WATCH_S = 5.0   # --watch looks at an open previous conductor at most this often (scaled like captures)


def handover_watch_hint(prog, block, ready, trigger=None):
    """The line of the watch hint about an old conductor block that is still open (ready: True), whose
    state Rex could not tell (ready: None) or that is open and not yet ready (ready: False). Ready, it asks
    for one more --handover-check before the close (the wake-up comes from an internal check, the final
    answer may have arrived only now) and names the whole last answer of the trigger when it is cut."""
    if ready is None:
        return t("The state of the previous conductor block {block} is unclear (Rex did not answer): check "
                 "it with `{prog} --handover-check --json`.", prog=prog, block=block)
    if ready:
        line = t("The previous conductor block {block} is ready to close: first run `{prog} --handover-check "
                 "--json` once more and take over late_messages and pending_input; with answer_truncated: "
                 "true read answer_file first (without it the source named in takeover_note); then close it "
                 "with `{prog} --close {block}`.", prog=prog, block=block)
        trigger = trigger or {}
        if trigger.get("answer_file"):
            line += " " + t("The last answer is cut; it is whole in {file}.", file=trigger["answer_file"])
        elif trigger.get("answer_truncated"):
            line += " " + t("The last answer is cut; takeover_note names its source.")
        return line
    return t("The previous conductor block {block} is still open: close it with `{prog} --close {block}` as soon "
             "as `{prog} --handover-check --json` reports ready_to_close: true.", prog=prog, block=block)


def watch_hint(prog, outcome, kinds, free_slots=0, parked_count=0):
    """Hint to the conductor for what the watch returned."""
    if "question" in kinds:
        hint = t("Open question: answer a confirmation dialog with `{prog} --send-key <name> ...` (no new work "
                 "prompt into a running turn); answer a QUESTION yourself if the task or the brief settles "
                 "it, a question with an id (Q1, from --ask) with `{prog} --answer <ID> <text>`; product and "
                 "design questions go to the user visibly and at once; then restart `{prog} --watch`.", prog=prog)
    elif "rate_limit" in kinds:
        hint = t("A worker ran into the usage or rate limit of its client: spare that client (check "
                 "`{prog} --quota`), hand the open task to another free client with `{prog} --spawn` and "
                 "close the stopped worker once its task is covered; then restart `{prog} --watch`.", prog=prog)
    elif "model_mismatch" in kinds:
        hint = t("A worker runs on another model than its start asked for (actual_model, expected_model): never "
                 "accept its result silently; repeat a review or a demanding task on the requested model with a "
                 "new worker (`{prog} --spawn <name> --model <model>`) or tell the user; then restart "
                 "`{prog} --watch`.", prog=prog)
    elif "gallery_review" in kinds:
        hint = t("Gallery review completed by the user. Read `{prog} --gallery list --json` (or $BUS_DIR/gallery.json), "
                 "record preferences in decisions.md and apply them to the next step. "
                 "Keep watching running workers with `{prog} --watch`.", prog=prog)
    elif "context" in kinds:
        hint = t("Worker context is running low or was compacted: check the current step and the result "
                 "report, split or rotate the worker in time; then restart `{prog} --watch`.", prog=prog)
    elif outcome == "event":
        hint = t("Read result-<name>.md and the status, update the board, start the next step (track 2: "
                 "review or revision; track 1: read the self-check, spot-check, tell the user); keep "
                 "watching running workers with `{prog} --watch`.", prog=prog)
    elif outcome == "no_workers":
        hint = t("No workers in the Rex window: nothing to watch.")
    else:
        hint = t("No event: glance at visible_tail for a wrong track, do not disturb meaningful work, start "
                 "`{prog} --watch` again.", prog=prog)
    if outcome in ("event", "timeout", "no_workers") and parked_count > 0 and free_slots > 0 and "rate_limit" not in kinds:
        hint += t(" {parked} open board item(s) are parked without ⟳ while {slots} worker slot(s) are free: "
                  "start independent tasks on separate files in parallel now. Never queue them behind a running worker. "
                  "In one repo use git worktrees (`{prog} --spawn <name> --worktree`) under $WORK_DIR or disjoint "
                  "file scopes.", parked=parked_count, slots=free_slots, prog=prog)
    return hint


def compaction_count(entry, cache):
    """Compactions from the bound session file, incrementally and only from completely written lines.
    A Pi session counts its "compaction" entries (and only a Pi session: the word means nothing elsewhere)."""
    path = entry.get("rollout_path") or entry.get("transcript_path")
    if not path:
        return None
    pi = entry.get("agent") == "pi"
    markers = (b'"compaction"',) if pi else (b'"CHECKPOINT"', b'"compacted"', b'"compact_boundary"',
                                             b'"context_compacted"')
    try:
        with open(path, "rb") as handle:
            st = os.fstat(handle.fileno())
            inode, offset, count = cache.get(path, (None, 0, 0))
            if inode != (st.st_dev, st.st_ino) or offset > st.st_size:
                offset, count = 0, 0
            handle.seek(offset)
            while True:
                line = handle.readline()
                if not line or not line.endswith(b"\n"):
                    break
                offset = handle.tell()
                if not any(m in line for m in markers):
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    continue
                if pi:
                    count += obj.get("type") == "compaction"
                elif (obj.get("type") in ("CHECKPOINT", "compacted")
                        or (obj.get("type") == "system" and obj.get("subtype") == "compact_boundary")
                        or (obj.get("type") == "event_msg" and
                            (obj.get("payload") or {}).get("type") == "context_compacted")):
                    count += 1
            cache[path] = ((st.st_dev, st.st_ino), offset, count)
            return count
    except (OSError, ValueError, AttributeError):
        return None


def worker_context_event(bus_dir, agent, memo, cache, threshold):
    """Context trigger of a working worker: once per session when its measured context reaches the
    rotation threshold from the configuration, and every time its compaction counter rises."""
    entry = context_state(bus_dir, "worker", agent.get("name"), agent.get("block_id"), cache.setdefault("ctx", {}))
    entry = entry or {}
    session = entry.get("session_id")
    if session and memo.get("context_session") != session:
        for key in ("context_high_reported", "context_compactions"):
            memo.pop(key, None)
        memo["context_session"] = session
    pct = _number(entry.get("percent_used")) if entry.get("status") == "ok" else None
    if pct is None and agent.get("context_status") == "ok":
        pct = _number(agent.get("context_percent"))
    count = compaction_count(entry, cache.setdefault("compactions", {}))
    previous = memo.get("context_compactions")
    increased = count is not None and previous is not None and count > previous
    if count is not None:
        memo["context_compactions"] = count
    high = pct is not None and pct >= threshold and not memo.get("context_high_reported")
    if high:
        memo["context_high_reported"] = True
    if high or increased:
        return {"context_percent": pct, "threshold_percent": threshold, "compactions": count,
                "compactions_increased": increased}
    return None


def screen_activity(memo, tail, now):
    """Remembers since when the screen of a worker shows the same content. Status and spinner lines and
    ticking counters do not count as a change."""
    text = "\n".join(normalize(line, True) for line in tail if not STATUS_LINE.search(line))
    digest = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:16]
    if digest != memo.get("screen_digest"):
        memo["screen_digest"], memo["screen_since"] = digest, now


def quiet_worker(bus_dir, entry, stalled=False):
    """True for a worker whose visible lines a quiet timeout leaves out: it works normally (no error, no
    limit, no open question, no long silence) or has stopped after delivering the report for its task."""
    if entry.get("query_error") or entry.get("rate_limit") or entry.get("open_question") or stalled:
        return False
    status = entry.get("status")
    if status == "working":
        return True
    if status in ("done", "idle") and entry.get("name"):
        return result_delivered(bus_dir, entry["name"], result_info(bus_dir, entry["name"]))
    return False


def _clip_text(value, limit=300):
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def compact_event(event):
    """One journal event in a few fields for the watch and --events."""
    out = {key: event[key] for key in ("seq", "ts", "type", "actor", "target", "task", "id")
           if event.get(key) not in ("", None)}
    data = event.get("data") or {}
    for key in ("question", "options", "to", "answer", "status", "summary", "text", "note", "task_file",
                "findings", "file", "rev"):
        value = data.get(key)
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            out[key] = [_clip_text(item) for item in value[:10]]
        elif isinstance(value, str):
            out[key] = _clip_text(value)
        elif isinstance(value, (bool, int, float)):
            out[key] = value
    return out


def watch_journal(bus_dir, state, triggers, journal_open, workers, names=None):
    """Reads the run journal once per tick. An open question (--ask) not reported yet is a "question" trigger
    with its id, text and options, a new report or verdict a "result" trigger. The first watch of a run takes
    the journal as it stands as the baseline for reports and verdicts. Fills journal_open with the open
    questions and pending acks and returns the names whose report the journal reported in this tick.

    `names` limits the triggers to watched workers. Such a watch only consumes what it reported or what
    concerns its workers: a question or report of another worker stays new for a later watch of that worker
    and for a watch of the whole run (questions by id in reported_questions, reports and verdicts by the
    read position of each worker in journal_seen on top of the common position last_event_seq)."""
    if not bus_dir:
        return set()
    if not os.path.isfile(events.events_path(bus_dir)):
        state.setdefault("last_event_seq", 0)   # an empty journal is the baseline: what comes later is new
        return set()
    try:
        records = events.read_events(bus_dir)
    except (OSError, ValueError):
        return set()
    last = records[-1]["seq"] if records else 0
    base = state.get("last_event_seq")
    if type(base) is not int:
        base = last   # first watch of the run: earlier reports and verdicts are old, open questions are not
    seen = {name: seq for name, seq in (state.get("journal_seen") or {}).items()
            if isinstance(name, str) and type(seq) is int and seq > base}
    questions = events._open_questions(records)
    open_ids = {q["id"] for q in questions}
    reported_questions = [qid for qid in state.get("reported_questions") or [] if qid in open_ids]
    blocks = {w.get("name"): w.get("block_id") for w in workers or () if w.get("name")}
    reported = set()

    def involved(event):
        return {n for n in (event["actor"], event["target"]) if n and n not in ("conductor", "user")}

    for event in records:
        actor, kind = event["actor"], event["type"]
        if not actor or actor == "conductor" or kind not in ("ask", "report", "verdict"):
            continue
        if names is not None and not (involved(event) & names):
            continue
        data = event["data"]
        if kind == "ask":
            if event["id"] not in open_ids or event["id"] in reported_questions:
                continue
            reported_questions.append(event["id"])
            question = _clip_text(data.get("question"), 1000)
            triggers.append({"block_id": blocks.get(actor, ""), "name": actor, "type": "question",
                             "detail": t("Question {id} from {name}: {question}", id=event["id"], name=actor,
                                         question=question),
                             "id": event["id"], "question": question,
                             "options": [_clip_text(o) for o in data.get("options") or [] if isinstance(o, str)][:10]})
            continue
        if event["seq"] <= base or any(event["seq"] <= seen.get(n, 0) for n in involved(event)):
            continue
        status = data.get("status") or ""
        detail = (t("Verdict {id} of {name} on {target}: {status}", id=event["id"], name=actor,
                    target=event["target"], status=status) if kind == "verdict"
                  else t("Report of {name}: {status}", name=actor, status=status))
        triggers.append({"block_id": blocks.get(actor, ""), "name": actor, "type": "result", "detail": detail,
                         "event": event["id"] or event["seq"]})
        reported.add(actor)
    if names is None:
        state["last_event_seq"], seen = last, {}
    else:
        state["last_event_seq"] = base
        seen.update({name: last for name in names if name and last > base})
    state["journal_seen"] = seen
    state["reported_questions"] = reported_questions
    journal_open["open_questions"] = [compact_event(q) for q in questions][:20]
    journal_open["pending_acks"] = [compact_event(a) for a in events._pending_acks(records)][-20:]
    return reported


def cmd_watch(adapter, prog, argv):
    usage = t("Usage: {prog} --watch [{target}|NAME ...] [--timeout SECONDS]", prog=prog, target=adapter.TARGET_ID)

    def fail(message, code=2):
        print(json.dumps({"outcome": "error", "error": message}, ensure_ascii=False, indent=2))
        print(f"{prog} --watch: {message}", file=sys.stderr)
        sys.exit(code)

    targets, timeout, i = [], DEFAULT_TIMEOUT_S, 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            print(usage)
            sys.exit(0)
        if arg == "--timeout" or arg.startswith("--timeout="):
            if arg == "--timeout":
                if i + 1 >= len(argv):
                    fail(t("--timeout expects seconds."))
                raw, i = argv[i + 1], i + 2
            else:
                raw, i = arg.split("=", 1)[1], i + 1
            try:
                timeout = float(raw)
            except ValueError:
                fail(t("Invalid --timeout {value!r} (seconds expected).", value=raw))
            if not 0 < timeout <= 3600:
                fail(t("--timeout {value} must be greater than 0 and at most 3600 seconds (seconds, not ms).",
                       value=raw))
            continue
        if arg.startswith("-"):
            fail(t("Unknown option {option!r}. {usage}", option=arg, usage=usage))
        targets.append(arg)
        i += 1

    try:
        interval = max(0.05, float(os.environ.get("AH01_WATCH_INTERVAL") or 1.5))
    except ValueError:
        interval = 1.5
    confirm_delay = min(0.5, interval)
    # Fewer `rex capture` calls: a worker the collector reports as freshly working is read only every few
    # seconds, scaled down for the short test intervals, always on its first poll and on a state change.
    capture_every = WATCH_CAPTURE_INTERVAL_S * min(1.0, interval / 1.5)
    try:
        capture_every = max(0.0, float(os.environ.get("AH01_WATCH_CAPTURE_INTERVAL") or capture_every))
    except ValueError:
        pass
    cfg = config.load()

    try:
        ctx = worker_context(adapter)
    except HostError as exc:
        fail(str(exc))
    problem = adapter.watch_precondition(ctx, targets)
    if problem:
        fail(problem)
    try:
        workers = adapter.observe(ctx)
    except HostError as exc:
        fail(t("rex session inspect is not readable: {error}", error=exc))

    watched = []
    if targets:
        for target in targets:
            match = find_worker(target, workers)
            if match is None:
                fail(t("No worker with name or {target_id} {target!r} found.", target_id=adapter.TARGET_ID,
                       target=target))
            if match["block_id"] not in watched:
                watched.append(match["block_id"])
    else:
        watched = [w["block_id"] for w in workers if w.get("block_id")]
    bus_dir = ctx.get("bus_dir")
    state_path = runtime(bus_dir, ".watch-state.json") if run_open(bus_dir) else None
    start = time.time()
    deadline = start + timeout
    state = load_state(state_path)
    pending = {}   # block -> question fingerprint that has to be confirmed in the next tick
    pending_limit = {}  # block -> fingerprint of a rate limit message, confirmed the same way
    held = []      # triggers of the tick before that wait for the confirmation of a rate limit message
    snapshot = {}  # block -> last seen state for the output
    last_workers = workers
    context_cache = {}
    captured = {}  # block -> (time of the last screen read, state key then, tail)
    journal_open = {"open_questions": [], "pending_acks": []}   # filled by watch_journal every tick

    gallery_path = protocol.bus_file(bus_dir, protocol.GALLERY_FILE) if bus_dir else None
    gallery_summary = None
    # The previous conductor of a handover (previous-conductor.json), only for the successor that may
    # settle it (runs.previous_conductor_denial), never for a worker:
    #   - a block already gone without late user messages is cleared silently,
    #   - a block already gone with late user messages (answered or not) is marked closed and wakes the
    #     conductor once (handover_late_messages): --handover-check delivers them, the record stays,
    #   - a block provably open (Rex answered) that turns ready to close wakes the conductor once per block
    #     (reported_handover_close in .watch-state.json), with or without running workers,
    #   - a block whose state Rex cannot tell is looked at again later: no trigger, no cleanup, no
    #     old_conductor_open.
    handover_every = max(interval, HANDOVER_WATCH_S * min(1.0, interval / 1.5))
    predecessor = {"open": None, "unclear": None,
                   "next": 0.0 if bus_dir and not (os.environ.get("AH01_WORKER") or "").strip() else float("inf")}

    def check_predecessor(now, triggers):
        if now < predecessor["next"]:
            return
        previous = runs.open_previous_conductor(bus_dir, ctx.get("block_id"), ctx.get("session_id"))
        if previous and runs.previous_conductor_denial(previous, runs.read_manifest(bus_dir),
                                                       handover_caller(ctx)):
            previous = None   # not this caller's predecessor (yet): it neither reminds nor cleans up
        block = previous.get("conductor_block_id") if previous else None
        predecessor["open"] = predecessor["unclear"] = None
        if not block:
            predecessor["next"] = float("inf")   # only the conductor itself writes a new record
            state.pop("reported_handover_close", None)
            return
        predecessor["next"] = now + handover_every
        check = handover_check(adapter, ctx, previous)
        if check.get("already_closed"):
            settled = settle_closed_predecessor(ctx, previous, check)
            if settled is None:
                return   # the run lock was busy or the record changed meanwhile: look again later
            predecessor["next"] = float("inf")
            state.pop("reported_handover_close", None)
            # A transcript read error alone (transcript_unread, no late message read) wakes nobody: the
            # record stays marked closed for the next --handover-check.
            if (settled == "marked" and check.get("needs_takeover")
                    and state.get("reported_handover_late") != block):
                state["reported_handover_late"] = block
                triggers.append({"block_id": block, "name": "previous-conductor", "type": HANDOVER_LATE_TRIGGER,
                                 "detail": t("Previous conductor {block} was closed by hand, but user messages "
                                             "arrived after the handover: take them over with "
                                             "`{prog} --handover-check --json`.", block=block, prog=prog)})
            return
        if not check.get("old_block_open"):
            predecessor["unclear"] = block   # Rex did not answer: neither open nor closed is proven
            return
        predecessor["open"] = block
        if check.get("ready_to_close") and state.get("reported_handover_close") != block:
            state["reported_handover_close"] = block
            trigger = {"block_id": block, "name": "previous-conductor", "type": HANDOVER_TRIGGER,
                       "detail": t("Previous conductor {block} has stopped without open input: run "
                                   "`{prog} --handover-check --json` once more, then close it with "
                                   "`{prog} --close {block}`.", block=block, prog=prog)}
            # The final answer may have arrived only with this check: the trigger names where it is whole.
            exchange = check.get("last_exchange") or {}
            if exchange.get("answer_truncated"):
                trigger["answer_truncated"] = True
                if exchange.get("answer_file"):
                    trigger["answer_file"] = exchange["answer_file"]
            if check.get("takeover_note"):
                trigger["takeover_note"] = check["takeover_note"]
                trigger["detail"] += " " + check["takeover_note"]
            triggers.append(trigger)

    def finish(outcome, triggers, code):
        if watched or triggers:
            save_state(state_path, state)
        triggered = {trig["block_id"] for trig in triggers}
        report = []
        for block in watched:
            entry = dict(snapshot.get(block) or {"block_id": block, "status": "unknown"})
            tail = entry.pop("tail", [])
            head = entry.pop("head", None)
            stalled = entry.pop("stalled", False)
            # Output budget: on "event" only the triggering worker, all others as a one-line status. A
            # result with a valid report head is shown as that head instead of 25 terminal lines; a
            # dialog, a limit, an error and a report without head keep the visible lines. On "timeout"
            # a worker that works normally or has delivered shows none, any other the last 8.
            if outcome == "event":
                if block in triggered:
                    kinds = {trig["type"] for trig in triggers if trig["block_id"] == block}
                    fresh = "result" in kinds or (entry.get("result") or {}).get("state") == "new"
                    if (head and fresh and kinds <= {"result", "status"} and not entry.get("rate_limit")
                            and entry.get("status") not in ("error", "blocked")):
                        entry["report_header"] = head
                    else:
                        entry["visible_tail"] = tail[-TAIL_LINES:]
            elif not quiet_worker(bus_dir, entry, stalled):
                entry["visible_tail"] = tail[-TIMEOUT_TAIL_LINES:]
            report.append(entry)
        window_id = ctx.get("window_id")
        occupants = workers
        if occupants is None:
            # The report covers watched targets. Other panes from the last poll still occupy slots.
            occupants = report + [w for w in last_workers if w.get("block_id") not in snapshot]
        active_in_window = sum(1 for w in occupants
                               if (not window_id or w.get("window_id") == window_id)
                               and "closed" not in (w.get("status"), w.get("agent_status")))
        free_slots = max(0, cfg.max_workers_in_window - active_in_window)
        parked_total, parked_items = (protocol.parked_board_summary(protocol.bus_file(bus_dir, protocol.BOARD_FILE))
                                      if bus_dir else (0, []))
        kinds = {trig["type"] for trig in triggers}
        out = {
            "outcome": outcome, "elapsed_s": round(time.time() - start, 1), "interval_s": interval,
            "timeout_s": timeout, "bus_dir": bus_dir, "triggers": triggers, "workers": report,
            "free_slots": free_slots, "parked_board_count": parked_total, "parked_board_items": parked_items,
            "hint": watch_hint(prog, outcome, kinds - {HANDOVER_TRIGGER, HANDOVER_LATE_TRIGGER},
                               free_slots=free_slots, parked_count=parked_total),
        }
        if HANDOVER_LATE_TRIGGER in kinds:
            # First, like the close hint: late user instructions of a window closed by hand.
            block = next(trig["block_id"] for trig in triggers if trig["type"] == HANDOVER_LATE_TRIGGER)
            line = t("The previous conductor block {block} is already closed, but user messages arrived after "
                     "the handover: run `{prog} --handover-check --json` and take them over.", block=block, prog=prog)
            if kinds == {HANDOVER_LATE_TRIGGER}:
                out["hint"] = line + (t(" Then restart `{prog} --watch` for the running workers.", prog=prog)
                                      if watched else "")
            else:
                out["hint"] = line + " " + out["hint"]
        if HANDOVER_TRIGGER in kinds:
            # First, so it stays visible when a worker finishes in the same poll.
            trigger = next(trig for trig in triggers if trig["type"] == HANDOVER_TRIGGER)
            line = handover_watch_hint(prog, trigger["block_id"], True, trigger)
            if kinds == {HANDOVER_TRIGGER}:
                out["hint"] = line + (t(" Then restart `{prog} --watch` for the running workers.", prog=prog)
                                      if watched else "")
            else:
                out["hint"] = line + " " + out["hint"]
        elif predecessor["open"]:
            out["hint"] += " " + handover_watch_hint(prog, predecessor["open"], False)
        elif predecessor["unclear"]:
            out["hint"] += " " + handover_watch_hint(prog, predecessor["unclear"], None)
        if predecessor["open"]:
            out["old_conductor_open"] = predecessor["open"]
        if gallery_summary and gallery_summary["completed"]:
            out["gallery_review"] = gallery_summary
        if journal_open["open_questions"]:
            out["open_questions"] = journal_open["open_questions"]
        if journal_open["pending_acks"]:
            out["pending_acks"] = journal_open["pending_acks"]
        if outcome == "no_workers":
            out["window_id"] = window_id
        if outcome == "event" and triggers and bus_dir:
            runs.record_activity(bus_dir)   # a worker finished, asks or is stuck: the run is being worked on
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(code)

    def on_signal(signum, frame):
        finish("aborted", list(held), 128 + signum)

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    names_watched = None
    if targets:
        names_watched = {(snapshot.get(b) or {}).get("name") or next(
            (w.get("name") for w in workers if w.get("block_id") == b), "") for b in watched}

    first_poll = True
    while True:
        now = time.time()
        triggers, new_pending, carried = list(held), False, bool(held)
        held.clear()
        journal_named = watch_journal(bus_dir, state, triggers, journal_open, last_workers, names_watched)
        if gallery_path:
            gallery_summary = protocol.gallery_review_summary(gallery_path)
            if gallery_summary and gallery_summary["completed"]:
                marker = {key: gallery_summary[key] for key in ("review_revision", "completed_at")}
                if marker != state.get("gallery_review"):
                    state["gallery_review"] = marker
                    detail = t("Gallery review complete: {up} ▲, {down} ▼, {neutral} neutral, {notes} note(s)",
                               **gallery_summary)
                    triggers.append({"block_id": "", "name": "gallery", "type": "gallery_review", "detail": detail})
        check_predecessor(now, triggers)
        if not watched:
            if triggers:
                finish("event", triggers, 0)
            if not (predecessor["open"] or predecessor["unclear"]):
                finish("no_workers", [], 2)
            # No worker, but the old conductor block is still open (or Rex could not tell): wait for it to
            # turn ready to close or to be proven closed.
            if time.time() >= deadline:
                finish("timeout", [], 124)
            time.sleep(max(0.0, min(interval, deadline - time.time())))
            continue
        unconfirmed = set()  # blocks whose rate limit message was seen for the first time in this tick
        if not first_poll:
            try:
                workers = adapter.observe(ctx)
            except HostError:
                workers = None  # short host hiccup: next tick. A query error is not "worker gone".
        first_poll = False
        if workers is not None:
            last_workers = workers
            by_block = {w.get("block_id"): w for w in workers}
            for block in watched:
                agent = by_block.get(block)
                memo = state.setdefault(block, {})
                name = (agent or {}).get("name") or memo.get("name") or ""

                def trigger(kind, detail):
                    triggers.append({"block_id": block, "name": name, "type": kind, "detail": detail})

                if agent is None:
                    snapshot[block] = {"block_id": block, "name": name, "status": "closed"}
                    trigger("block_gone", t("block or worker no longer exists"))
                    continue
                status = agent.get("agent_status") or "unknown"
                query_failed = bool(agent.get("query_error"))
                if query_failed:
                    status = "error"  # a failed partial query is never a status event
                tail, digest, found = [], None, []
                if query_failed:
                    # Query error: neither idle nor done. No status event, the last status stays. The
                    # screen is still read, a rate limit message on it is evidence of its own.
                    memo["name"] = name
                    try:
                        tail = adapter.read(ctx, block, READ_LINES)
                    except HostError:
                        tail = []
                else:
                    blocked_kind = agent.get("blocked_kind") or ""
                    seq = agent.get("state_change_seq", agent.get("revision"))
                    key = f"{status}:{blocked_kind}:{seq}"
                    previous = memo.get("last_status")
                    if (status == "blocked" and blocked_kind in ("permission", "question", "auth")
                            and key != memo.get("reported_status")):
                        trigger("question", f"agent_status blocked ({blocked_kind})")
                        memo["reported_status"] = key
                    elif status in ("done", "blocked") and key != memo.get("reported_status"):
                        trigger("status", f"agent_status {status}")
                        memo["reported_status"] = key
                    elif status == "error" and key != memo.get("reported_status"):
                        # The client itself reports an error it gave up on (Pi: its model backend is not
                        # reachable): the worker stands still, the conductor has to know. Once per record.
                        message = agent.get("program_msg")
                        trigger("status", "agent_status error" + (f": {message}" if message else ""))
                        memo["reported_status"] = key
                    elif status == "idle" and previous == "working" and key != memo.get("reported_status"):
                        trigger("status", "agent_status working -> idle")
                        memo["reported_status"] = key
                    memo.update(last_status=status, name=name)
                    if status == "working":
                        memo["seen_working"] = True  # proof of a working phase, kept across watch runs
                        context = worker_context_event(bus_dir, agent, memo, context_cache, cfg.worker_rotation_percent)
                        if context:
                            trigger("context", context)
                    # Question episode: a proven lifecycle step (state_change_seq, completion_seq, status)
                    # between two watch runs arms the same question again. "revision" deliberately does
                    # not count: it ticks with the spinner while the same dialog stays open.
                    episode = f"{status}/{agent.get('state_change_seq')}/{agent.get('completion_seq')}"

                    last = captured.get(block)
                    skip = (last is not None and status == "working" and not blocked_kind
                            and block not in pending and block not in pending_limit and last[1] == key
                            and now - last[0] < capture_every)
                    if skip:
                        # Freshly working and unchanged: the screen of the last read still stands. No
                        # question is armed or confirmed from it, the next real read does that.
                        tail = last[2]
                        digest, found = None, []
                    else:
                        try:
                            tail = adapter.read(ctx, block, READ_LINES)
                        except HostError:
                            tail = []
                        captured[block] = (now, key, tail)
                        digest, found = find_question(tail)
                        if digest is None:
                            memo.pop("reported_question", None)  # question answered: arm again
                            pending.pop(block, None)
                        elif f"{digest}@{episode}" == memo.get("reported_question"):
                            pending.pop(block, None)  # already reported in this episode and still open
                        elif pending.get(block) == digest:
                            trigger("question", " | ".join(found))
                            memo["reported_question"] = f"{digest}@{episode}"
                            pending.pop(block, None)
                        else:
                            pending[block] = digest
                            new_pending = True
                        screen_activity(memo, tail, now)

                result = result_info(bus_dir, name)
                compact = None
                open_question = found[-1] if digest is not None and found else None
                if result is not None:
                    mtime = result.get("mtime") or 0.0
                    rname = os.path.basename(result["file"])
                    first_line = result.get("first_line", "")
                    stable = mtime <= start or now - mtime >= RESULT_STABLE_S
                    # QUESTION as the first line of the report is an open question, even if the report was
                    # written before this watch run (otherwise it would stay invisible behind the baseline).
                    if result.get("question"):
                        open_question = open_question or f"{rname}: {first_line}"
                        fingerprint = f"result_q:{result.get('mtime_ns')}:{first_line}"
                        if stable and fingerprint != memo.get("reported_result_question"):
                            trigger("question", t("QUESTION in {file}: {line}", file=rname, line=first_line))
                            memo["reported_result_question"] = fingerprint
                            memo["result_mtime"] = mtime  # not the same change again as a result
                    if "result_mtime" not in memo:
                        memo["result_mtime"] = mtime  # baseline: a report from before the watch is old
                    elif name in journal_named:
                        memo["result_mtime"] = mtime  # the journal already reported this report
                    elif mtime > memo["result_mtime"] and now - mtime >= RESULT_STABLE_S:
                        trigger("result", t("{file} is new: {line}", file=rname, line=first_line))
                        memo["result_mtime"] = mtime
                    compact = {"state": ("missing" if not result["exists"] else
                                         "new" if mtime > start else "old")}
                    if first_line:
                        compact["first_line"] = first_line
                    if result.get("status_key"):
                        compact["status_key"] = result["status_key"]
                # Rate limit wall: the worker is not in a running turn, has not handed in the report for
                # its task, and the end of its screen shows a usage or rate limit message of the client
                # (confirmed in the next tick, reported once per message). "done" and "blocked" are a
                # turn that ended or stands. "idle" and a failed query ("error") say nothing about work:
                # they only count for a worker that provably had some (work_proven). A block without a
                # status ("unknown") and one that only ever sat idle never trigger.
                limit_digest, limit_line = None, ""
                if status in ("done", "blocked") or (status in ("idle", "error")
                                                     and work_proven(bus_dir, block, memo)):
                    limit_digest, limit_line = find_rate_limit(tail)
                if limit_digest is not None and result_delivered(bus_dir, name, result):
                    limit_digest = None  # the work is in: what the client printed afterwards holds nothing up
                if limit_digest is None:
                    memo.pop("reported_rate_limit", None)
                    pending_limit.pop(block, None)
                elif limit_digest == memo.get("reported_rate_limit"):
                    pending_limit.pop(block, None)
                elif pending_limit.get(block) == limit_digest:
                    trigger("rate_limit", limit_line)
                    memo["reported_rate_limit"] = limit_digest
                    pending_limit.pop(block, None)
                else:
                    pending_limit[block] = limit_digest
                    new_pending = True
                    unconfirmed.add(block)
                snapshot[block] = {"block_id": block, "name": name, "agent": agent.get("agent"),
                                   "window_id": agent.get("window_id"), "status": status, "result": compact, "tail": tail}
                if result and result.get("head"):
                    snapshot[block]["head"] = result["head"]
                if status == "working" and now - (_number(memo.get("screen_since")) or now) >= WATCH_STALL_S:
                    snapshot[block]["stalled"] = True
                if limit_digest is not None:
                    snapshot[block]["rate_limit"] = limit_line
                if agent.get("query_error"):
                    snapshot[block]["query_error"] = agent["query_error"]
                if open_question:
                    snapshot[block]["open_question"] = open_question
                # A worker on another model than its start asked for: in its entry on every watch, as a
                # trigger once per pair of running and expected model (the mark stays in .watch-state.json
                # until the worker runs on the expected model again).
                models = model_fields(bus_dir, agent, context_cache)
                snapshot[block].update(models)
                if models.get("model_mismatch"):
                    pair = f"{models['actual_model']}|{models['expected_model']}"
                    if pair != memo.get("reported_model_mismatch"):
                        trigger("model_mismatch", t("Model mismatch: {actual} instead of {expected}",
                                                    actual=models["actual_model"], expected=models["expected_model"]))
                        memo["reported_model_mismatch"] = pair
                elif models:
                    memo.pop("reported_model_mismatch", None)
        if triggers:
            # A worker that has just stopped (status event) and shows a rate limit message that is not
            # confirmed yet: the event waits for the one confirmation tick, so the watch returns the
            # reason together with the status and not the bare status alone. Never a second time.
            wait = not carried and time.time() < deadline and any(
                trig["block_id"] in unconfirmed for trig in triggers)
            if not wait:
                finish("event", triggers, 0)
            held.extend(triggers)
        elif time.time() >= deadline:
            finish("timeout", [], 124)
        delay = confirm_delay if new_pending else interval
        time.sleep(max(0.0, min(delay, deadline - time.time())))


# ---------------------------------------------------------------------------
# Worker verbs
# ---------------------------------------------------------------------------

def find_worker(target, workers):
    return next((w for w in workers if target in (w.get("block_id"), w.get("name"), w.get("label"))), None)


def resolve_target(adapter, target, workers):
    """Target for read, keys and prompt: a listed worker or a raw block id."""
    worker = find_worker(target, workers)
    if worker:
        return worker["block_id"]
    return target if adapter.is_raw_id(target) else None


def no_worker(adapter, target):
    return HostError(t("No worker with name or {target_id} {target!r} found.", target_id=adapter.TARGET_ID,
                       target=target))


def with_context(bus_dir, workers, cache=None):
    """Adds context_percent, context_status, context_used, context_limit and context_source to each worker."""
    for worker in workers:
        worker.update(context_fields(bus_dir, worker, cache))
    return workers


def with_worktree(bus_dir, workers):
    """Adds the compact worktree object (path, branch, repo, base_commit) of a worktree worker from
    workers.json. One read of the registry, no git call."""
    reg = registry_load(bus_dir) if bus_dir else {}
    for worker in workers:
        tree = (reg.get(worker.get("block_id")) or {}).get("worktree") if isinstance(
            reg.get(worker.get("block_id")), dict) else None
        if isinstance(tree, dict):
            worker["worktree"] = {key: tree.get(key) for key in ("path", "branch", "repo", "base_commit")}
    return workers


def cmd_list(adapter):
    ctx = worker_context(adapter)
    try:
        workers = adapter.list_workers(ctx)
    except HostError as exc:
        # Query error: registered workers stay visible, but as "error" and never as "idle".
        bus_dir = ctx.get("bus_dir")
        out = {"window_id": ctx.get("window_id"), "bus_dir": bus_dir, "host": adapter.NAME}
        reg = registry_load(bus_dir) if bus_dir else {}
        workers = [{"block_id": block, "window_id": ctx.get("window_id"), "name": entry.get("name"),
                    "agent": entry.get("agent") or "unknown", "agent_status": "error", "query_error": str(exc),
                    "model": entry.get("model"), "effort": entry.get("effort"),
                    "effective_effort": entry.get("effective_effort")}
                   for block, entry in reg.items() if isinstance(entry, dict)]
        with_context(bus_dir, workers)
        with_model(bus_dir, workers)
        with_worktree(bus_dir, workers)
        print(json.dumps({"result": dict(out, agents=workers), "query_error": str(exc)}, ensure_ascii=False, indent=2))
        print(t("Error: rex session inspect failed: {error}", error=exc), file=sys.stderr)
        return 1
    # Read after the query: it may have corrected window and run of the context after the tab moved
    # (see RexHost.relocate), and the list names the place the workers were really read from.
    bus_dir = ctx.get("bus_dir")
    require_team(bus_dir)
    out = {"window_id": ctx.get("window_id"), "bus_dir": bus_dir, "host": adapter.NAME}
    with_context(bus_dir, workers)
    with_model(bus_dir, workers)
    with_worktree(bus_dir, workers)
    print(json.dumps({"result": dict(out, agents=workers)}, ensure_ascii=False, indent=2))
    return 0


def option_value(argv, i, name):
    """Reads `--name VALUE` or `--name=VALUE` at position i. Returns (value, next position)."""
    arg = argv[i]
    if arg.startswith(name + "="):
        return arg.split("=", 1)[1], i + 1
    if i + 1 >= len(argv):
        raise UsageError(t("Option {name} expects a value.", name=name), 2)
    return argv[i + 1], i + 2


def is_option(arg, *names):
    return arg in names or any(arg.startswith(n + "=") for n in names if n.startswith("--"))


def implicit_worker_cwd(cwd, bus_dir, env=None):
    """Folder of a worker started without --cwd. A spawn called from the home directory hands the worker
    the run's $WORK_DIR instead, so it does not work in (and load the context of) the whole home
    directory. Any other folder stays as it is, and so does home whenever $WORK_DIR cannot be used."""
    env = os.environ if env is None else env
    try:
        here, home = (os.path.normcase(os.path.realpath(path)) for path in (cwd, _platform.user_home()))
        if here != home:
            return cwd
        work = runs.work_dir(bus_dir, env)
        if dry_run(env):
            # Nothing is created in a dry run. It still shows what the real start would decide: an
            # existing folder must be enterable, a missing one creatable below its nearest ancestor, and
            # no symlink may lie on the way (the same check as runs.ensure_work_dir).
            if runs.symlink_on_path(work):
                return cwd
            if os.path.lexists(work):
                # The real start makes an existing folder of this user private (0700) and then enters it.
                info = os.lstat(work)
                own = not hasattr(os, "getuid") or info.st_uid == os.getuid()
                return work if stat.S_ISDIR(info.st_mode) and own else cwd
            parent = os.path.dirname(work)
            while not os.path.lexists(parent) and os.path.dirname(parent) != parent:
                parent = os.path.dirname(parent)
            return work if os.path.isdir(parent) and os.access(parent, os.W_OK | os.X_OK) else cwd
        runs.ensure_work_dir(work)
        if os.access(work, os.R_OK | os.X_OK):
            return work
    except (OSError, ValueError):
        pass
    return cwd


def cmd_spawn(adapter, prog, argv):
    ctx = worker_context(adapter)
    name, kind, direction, anchor, cwd, prompt, model, effort = "", None, "", "", os.getcwd(), "", None, None
    explicit_cwd, use_worktree, base, branch = False, False, None, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if is_option(a, "--kind", "--agent"):
            value, i = option_value(argv, i, a.split("=", 1)[0])
            kind = value.lower()
        elif a in ("--agy", "--claude", "--codex", "--pi"):
            kind, i = a[2:], i + 1
        elif is_option(a, "--direction", "--split"):
            value, i = option_value(argv, i, a.split("=", 1)[0])
            direction = value.lower()
        elif a in ("--block", "-b"):
            anchor, i = option_value(argv, i, a)
        elif a in ("--cwd", "-c"):
            cwd, i = option_value(argv, i, a)
            cwd, explicit_cwd = os.path.abspath(cwd), True   # workers.json keeps it: never relative
        elif is_option(a, "--prompt"):
            prompt, i = option_value(argv, i, "--prompt")
        elif is_option(a, "--model"):
            model, i = option_value(argv, i, "--model")
        elif is_option(a, "--effort"):
            effort, i = option_value(argv, i, "--effort")
        elif a == "--worktree":
            use_worktree, i = True, i + 1
        elif is_option(a, "--base"):
            base, i = option_value(argv, i, "--base")
        elif is_option(a, "--branch"):
            branch, i = option_value(argv, i, "--branch")
        elif not a.startswith("-") and not name:
            name, i = a, i + 1
        else:
            raise UsageError(t("Unknown option for --spawn: {option}", option=a), 2)
    if not name:
        raise UsageError(t("Usage: {prog} --spawn <name> [--kind agy|claude|codex|pi] [--model <m>] "
                           "[--effort <e>] [--prompt '▶ ...']", prog=prog), 2)
    if (base is not None or branch is not None) and not use_worktree:
        raise UsageError(t("--base and --branch only work together with --worktree."), 2)
    kind = kind or default_kind()
    if kind not in VALID_AGENTS:
        raise UsageError(t("Invalid agent {agent!r} (allowed: agy, claude, codex, pi).", agent=kind), 2)
    require_enabled(kind, 2)
    if is_reserved(name):
        raise UsageError(t("The name {name!r} is reserved by ah01 and is not available "
                           "for workers.", name=name), 2)
    if is_just_a_number(name):
        raise UsageError(t("The worker name {name!r} is just a number. Choose a short descriptive name such as "
                           "audit-web or review-api: it labels the pane and names the task and result files.",
                           name=name), 2)
    if kind == "pi":
        # Resolved before anything is split: a Pi worker always starts with an explicit provider, and a
        # model that names none unambiguously stops here, not in the new block.
        cfg = config.load()
        provider, model_id, _ = pi_model(model, cfg)
        model = f"{provider}/{model_id}"
        effort = effort or cfg.pi_default_effort or None
        if pi_prompt_problem(prompt):
            raise UsageError(pi_prompt_problem(prompt), 2)
    effort = normalize_effort(effort)
    require_model_allowed(kind, model, effort, bus_dir=ctx.get("bus_dir"))
    effective = effective_effort(kind, effort, model)
    # Asked fresh: the run has to be known before the first look at the window (lock, registry), so a
    # place that is out of date after a tab move cannot be corrected on the way.
    if not ctx.get("window_id"):
        raise HostError(adapter.no_context())
    bus_dir = ctx["bus_dir"]
    if not bus_dir:
        raise HostError(t("There is no run for this window (no BUS_DIR, no binding in bindings/). Start "
                          "`{prog}` as conductor first or pass the bus through the environment.", prog=prog))
    if not dry_run():
        require_installed(kind)
    if not explicit_cwd and not use_worktree:
        cwd = implicit_worker_cwd(cwd, bus_dir)
    with spawn_lock(bus_dir, strict=use_worktree):
        if kind == "pi":
            check_pi_parallel(adapter, ctx, name, cfg)   # before any split or worktree
        tree = None
        if use_worktree:
            tree = spawn_worktree(adapter, ctx, name, cwd, base, branch)
            cwd = tree["cwd"]
        try:
            res = adapter.spawn(ctx, name=name, kind=kind, direction=direction, anchor=anchor, cwd=cwd,
                                prompt=prompt, model=model, effort=effort, launcher=launcher_path(), dry=dry_run())
        except BaseException as exc:
            if tree and not tree.get("dry_run"):
                if isinstance(exc, HostError) and not isinstance(exc, SpawnUncertain):
                    worktree_rollback(bus_dir, tree)   # failed before Rex started anything: take it back
                else:
                    worktree_kept(prog, bus_dir, name, tree, exc)
            raise
        window = res.get("window_id") or ctx["window_id"]
        worker = {"block_id": res.get("block_id"), "window_id": window, "name": name, "agent": kind,
                  "model": model, "effort": effort, "effective_effort": effective}
        for key in ("adopted", "prompt_sent", "note", "dry_run", "host_argv", "worker_tab", "layout"):
            if key in res:
                worker[key] = res[key]
        if tree and res.get("reused") and not tree.get("dry_run"):
            # The host took over a worker that was already running elsewhere: the new worktree is not
            # its folder. Take it back, keep no note of it, but only if no other live worker uses it.
            active, _ = worktree_activity(adapter, ctx, bus_dir, exclude={res.get("block_id")})
            undone = worktree_rollback(bus_dir, tree, None if active is None else name in active)
            worker["note"] = " ".join(filter(None, (worker.get("note"), t(
                "The worktree was not used because an already running worker was adopted: {state}",
                state=t("removed again") if undone["removed"] else t("kept at {path} ({reason})",
                                                                      path=tree["path"], reason=undone["reason"])))))
            tree = None
        if tree:
            from . import worktree as wt
            worker["worktree"] = dict(wt.compact(tree), cwd=tree["cwd"],
                                      **({"dry_run": True} if tree.get("dry_run") else {}))
        if not res.get("dry_run"):
            now = time.time()

            def add(reg):
                if res.get("adopted") and not isinstance(reg.get(res["block_id"]), dict):
                    # A block that was not created by this call counts only with the record its own
                    # launcher left in this run's registry. Without it the id never becomes a worker.
                    raise HostError(t("Block {block} was offered as the already running worker {name!r}, "
                                      "but it has no record in this run's registry. It was not registered "
                                      "and stays untouched.", block=res["block_id"], name=name))
                entry = reg.get(res["block_id"]) if isinstance(reg.get(res["block_id"]), dict) else {}
                entry.update(name=name, agent=kind, block_id=res["block_id"], window_id=window,
                             model=model, effort=effort, effective_effort=effective)
                entry.setdefault("created_at", now)
                if res.get("worker_tab"):
                    entry["worker_tab"] = True  # own tab "<topic> workers": the block is not in the conductor's window
                if prompt and res.get("prompt_sent", True):
                    entry["last_prompt_at"] = now
                if not res.get("adopted") or not entry.get("cwd"):
                    entry["cwd"] = cwd  # the folder the worker works in: --worktree list sees who uses a worktree
                if tree:
                    entry["worktree"] = worker["worktree"]
                reg[res["block_id"]] = entry

            try:
                registry_update(bus_dir, add)
            except BaseException as exc:
                if tree:
                    worktree_kept(prog, bus_dir, name, tree, exc)   # Rex has started the worker in it already
                raise
            if tree and not tree.get("dry_run"):
                worktree_confirmed(prog, bus_dir, name, tree)
            if res.get("worker_tab") and runs.read_manifest(bus_dir) is not None and run_open(bus_dir):
                runs.update_manifest(bus_dir, worker_window_id=window)
            # The journal: the spawn, and the task it starts with as <name>@<rev> (the file the prompt
            # names, else the worker's current task file in the bus).
            record_event(bus_dir, "spawn", actor="conductor", target=name, data={
                "agent": kind, "block_id": res.get("block_id") or "", "model": model or "",
                "effort": effort or "", "worktree": bool(tree), "adopted": bool(res.get("adopted"))})
            task_file = (task_file_in_text(bus_dir, prompt, name)
                         or os.path.basename(cards.active_task_file(bus_dir, name)))
            bound = bind_task(bus_dir, name, task_file, "spawn")
            if bound:
                worker["task"] = bound["task"]
    runs.record_activity(bus_dir)
    print(json.dumps({"result": {"worker": worker}}, ensure_ascii=False, indent=2))
    return 0


PI_FRESH_S = 15.0   # a Pi started or prompted this recently still counts as active, even before its first status


def pi_active_workers(workers, exclude_name="", now=None):
    """Names of the Pi workers that are active: working, blocked or unclear, and an idle one only while it
    is fresh (its status record needs a moment). done, idle and an error Pi itself reported do not hold a
    place; an error with query_error is a failed query of the host, so that worker stays unclear and counts."""
    now = time.time() if now is None else now
    names = []
    for w in workers or ():
        if w.get("agent") != "pi" or w.get("name") == exclude_name:
            continue
        status = w.get("agent_status") or "unknown"
        if status in ("done", "closed") or w.get("status") == "closed":
            continue
        if status == "error" and not w.get("query_error"):
            continue
        if status == "idle":
            stamps = [w.get(k) for k in ("created_at", "last_prompt_at")
                      if isinstance(w.get(k), (int, float)) and not isinstance(w.get(k), bool)]
            if not stamps or now - max(stamps) >= PI_FRESH_S:
                continue
        names.append(str(w.get("name") or w.get("block_id") or "?"))
    return names


def check_pi_parallel(adapter, ctx, name, cfg):
    """One local model shares one GPU: more than [pi] max_parallel active Pi workers in the run stop the
    spawn before anything is split. Workers of other agents are never counted. A worker of the same name
    is left to the host, which reports it as already running."""
    active = pi_active_workers(adapter.list_workers(ctx), exclude_name=name)
    if len(active) >= cfg.pi_max_parallel:
        raise UsageError(t("Pi already has {count} active worker(s) (limit [pi] max_parallel = {limit}): "
                           "{names}. Wait until it is done, use a cloud worker (agy, claude, codex) in "
                           "parallel, or raise [pi] max_parallel.",
                           count=len(active), limit=cfg.pi_max_parallel, names=", ".join(sorted(active))), 2)


def spawn_worktree(adapter, ctx, name, base_dir, base, branch):
    """Creates (or in a dry run plans) the worktree of a new worker. A worker of that name that is still
    alive in this run gets no new worktree: the spawn would only adopt it."""
    from . import worktree as wt
    bus_dir = ctx["bus_dir"]
    reg = registry_load(bus_dir)
    if any(isinstance(e, dict) and e.get("name") == name for e in reg.values()):
        live = adapter.live_ids(ctx)
        block = next((b for b, e in reg.items() if isinstance(e, dict) and e.get("name") == name and b in live), None)
        if block:
            raise HostError(t("Worker {name!r} is already running as {block}. Run `--close {name}` "
                              "first or choose another name.", name=name, block=block))
    try:
        # pending: the note says "start unclear" on disk before Rex is asked; only a confirmed start lifts it.
        return wt.create(bus_dir, name, base_dir, base=base, branch=branch, pending=True)
    except wt.WorktreeError as exc:
        raise HostError(t("--worktree: {error}", error=exc))


def worktree_rollback(bus_dir, tree, active=False):
    """Takes back the worktree a spawn created, after a start that provably failed before Rex started
    anything, or after adopting a worker that already ran elsewhere. `active` (True, False or None for
    unknown) says whether a live worker uses it. Reports a worktree that has to stay."""
    from . import worktree as wt
    undone = wt.rollback(bus_dir, tree, active=active)
    if not undone["removed"]:
        print(t("Warning: the worktree {path} (branch {branch}) of this spawn was kept: {reason}",
                path=tree["path"], branch=tree["branch"], reason=undone["reason"]), file=sys.stderr)
    return undone


def worktree_confirmed(prog, bus_dir, name, tree):
    """The worker started in its new worktree and is registered in workers.json: the note loses the
    spawn_uncertain it carries since creation (spawn_worktree, pending). If that cannot be written, the
    worktree simply stays protected until --force; the worker runs already, so only a warning follows."""
    from . import worktree as wt
    try:
        wt.confirm_spawn(bus_dir, name, tree["path"])
    except (wt.WorktreeError, OSError) as exc:
        print(t("Warning: the start of the worker in the worktree {path} could not be confirmed in its note "
                "({error}). It stays protected as an unclear start: once its worker is done, remove it with "
                "`{prog} --worktree remove {name} --force`.", path=tree["path"], error=exc, prog=prog, name=name),
              file=sys.stderr)


def worktree_kept(prog, bus_dir, name, tree, exc):
    """The start was handed to Rex and its outcome is unclear, or the worker started and only its entry
    in workers.json failed: a worker may already work in the new worktree, possibly without an entry in
    workers.json. It is never deleted blindly: its note in worktrees.json carries spawn_uncertain since
    before the start (spawn_worktree, pending), so --worktree list reports it as not safe to remove and
    remove, prune and --close --remove-worktree keep it until --force, even if writing fails now. Here
    the error of the start is added to the note."""
    from . import worktree as wt
    error = str(exc) or type(exc).__name__

    def mark(data):
        rec = data.get(name)
        if isinstance(rec, dict) and rec.get("path") == tree["path"]:
            rec.update(spawn_uncertain=True, spawn_error=error)

    print(t("Warning: the worktree {path} (branch {branch}) was kept, because the worker may already work in "
            "it ({error}). It stays noted: check it with `{prog} --worktree list` and remove it with "
            "`{prog} --worktree remove {name} --force` once nobody works in it.", path=tree["path"],
            branch=tree["branch"], error=error, prog=prog, name=name), file=sys.stderr)
    try:
        wt.update(bus_dir, mark)
    except (wt.WorktreeError, OSError) as failure:
        print(t("Warning: the error of the unclear start could not be added to the note of the worktree {path} "
                "({error}). The note was marked as an unclear start before Rex was asked, so the worktree stays "
                "protected until --force. Do not remove it before you have checked that no worker works in it.",
                path=tree["path"], error=failure), file=sys.stderr)


def worktree_activity(adapter, ctx, bus_dir, exclude=()):
    """(active, error): the worktrees of the run that live workers use right now (see
    worktree.active_names), or (None, reason) when that is unknown: the Rex query failed, workers.json or
    worktrees.json cannot be read, or a live worker cannot be assigned. Callers that delete hold the run
    lock while they ask, so the answer stays true until they are done."""
    from . import worktree as wt
    try:
        live = adapter.live_ids(ctx)
    except HostError as exc:
        return None, str(exc)
    try:
        reg = runs.read_registry(bus_dir, strict=True)
        noted = wt.load(bus_dir, strict=True)
    except (ValueError, wt.WorktreeError) as exc:
        return None, str(exc)
    active = wt.active_names(reg, live, noted, exclude)
    if active is None:
        return None, t("a live block of the run cannot be assigned to a folder")
    return active, None


SPAWN_LOCK = ".spawn.lock"   # only on Windows, see _platform.open_dir_lock


@contextlib.contextmanager
def spawn_lock(bus_dir, strict=False):
    """Exclusive lock around looking at the window, the split and the registry entry of a spawn.

    Parallel spawns see the workers of their predecessors that way. Without the lock simultaneous
    starts could all claim the last slot in the conductor's window. The
    runtime directory itself is locked, no new file is created (on Windows, where a folder cannot be
    locked, the file .spawn.lock in it). In a dry run nothing is locked or created.

    A lock that cannot be taken is skipped for a plain spawn. With strict=True (everything that creates
    or removes a worktree) it is a RunLockError instead: nothing is deleted without the lock."""
    fd = None
    if bus_dir and not dry_run():
        folder = os.path.dirname(runtime(bus_dir, "workers.json"))
        try:
            os.makedirs(folder, exist_ok=True)
            fd = _platform.open_dir_lock(folder, SPAWN_LOCK)
            _platform.lock_fd(fd)
        except OSError as exc:
            if fd is not None:
                os.close(fd)
                fd = None
            if strict:
                raise RunLockError(t("The run lock on {path} cannot be taken: {error}. Nothing is created or "
                                     "removed without it.", path=folder, error=exc))
            # go on without the lock: the spawn itself must not fail because of it
    try:
        yield
    finally:
        if fd is not None:
            os.close(fd)


PROMPT_WAIT_S = 10.0   # default deadline of --prompt --wait
PROMPT_POLL_S = 0.25


def parse_prompt(argv, prog, target_id, with_force=False):
    """`--prompt [--wait] [--timeout SEC] [--force] <target> [--wait] [--timeout SEC] [--force] [--] <text...>`.

    Options only count before the target or between target and text. From the first word of the text or
    after `--` everything else is text and stays unchanged. --timeout implies --wait. --force sends even
    when the target's input field holds unsent text.
    Returns (target, text, wait, timeout), with with_force=True (target, text, wait, timeout, force)."""
    usage = t("Usage: {prog} --prompt <name|{target_id}> [--wait] [--timeout SECONDS] [--force] [--] <text>",
              prog=prog, target_id=target_id)
    target, text, wait, timeout, force, i = None, [], False, PROMPT_WAIT_S, False, 0
    while i < len(argv):
        a = argv[i]
        if a == "--wait":
            wait, i = True, i + 1
        elif a == "--force":
            force, i = True, i + 1
        elif is_option(a, "--timeout"):
            raw, i = option_value(argv, i, "--timeout")
            try:
                timeout = float(raw)
            except ValueError:
                raise UsageError(t("Invalid --timeout {value!r} (seconds expected).", value=raw), 2)
            if not 0 < timeout <= 600:
                raise UsageError(t("--timeout {value} must be greater than 0 and at most 600 seconds.",
                                   value=raw), 2)
            wait = True
        elif target is None:
            if a.startswith("-"):
                raise UsageError(t("Unknown option for --prompt: {option}. {usage}", option=a, usage=usage), 2)
            target, i = a, i + 1
        else:
            text = argv[i + 1:] if a == "--" else argv[i:]
            break
    if target is None or not text:
        raise UsageError(usage, 2)
    if with_force:
        return target, " ".join(text), wait, timeout, force
    return target, " ".join(text), wait, timeout


def wait_for_acceptance(adapter, ctx, block, text, before, timeout, sleep=time.sleep, now=time.monotonic):
    """Waits after exactly one send for a fresh transition that can be attributed to this send.

    The reference point is a proven idle state. If the block was already working or blocked before the
    send, that state never counts: the block first has to come to rest verifiably, and only a transition
    after that is valid. Nothing is ever sent here. Returns (accepted, reason, last state, waited)."""
    reference = before if before.get("idle") else None
    idle_afterwards = False
    start = now()
    after = before
    while True:
        try:
            after = adapter.prompt_state(ctx, block, text)
        except HostError as exc:
            after = {"status": "error", "idle": False, "error": str(exc)}
        if not after.get("error"):
            if reference is not None:
                evidence = adapter.prompt_transition(reference, after)
                if evidence:
                    return True, evidence, after, now() - start
            elif after.get("idle"):
                reference, idle_afterwards = after, True
        rest = timeout - (now() - start)
        if rest <= 0:
            break
        sleep(min(PROMPT_POLL_S, rest))
    if before.get("error"):
        reason = t("State before the send not readable ({error}): acceptance cannot be proven",
                   error=before["error"])
    elif after.get("error"):
        reason = t("State after the send not readable ({error})", error=after["error"])
    elif reference is None:
        reason = t("The worker was already {status} before the send and shows no new transition until the "
                   "deadline", status=before.get("status"))
    elif idle_afterwards:
        reason = t("The worker was {status} before the send, came to rest and has not started a new turn "
                   "since", status=before.get("status"))
    else:
        reason = t("no fresh transition within the deadline (status {status})", status=after.get("status"))
    return False, t("{reason}. The prompt was sent exactly once and nothing was repeated.", reason=reason), \
        after, now() - start


def cmd_prompt(adapter, prog, argv):
    """Sends a follow-up prompt. With --wait only a proven, fresh transition counts as success."""
    target, text, wait, timeout, force = parse_prompt(argv, prog, adapter.TARGET_ID, with_force=True)
    ctx = worker_context(adapter)
    workers = adapter.list_workers(ctx)
    block = resolve_target(adapter, target, workers)
    require_team(ctx.get("bus_dir"))
    if not block:
        raise no_worker(adapter, target)
    before = None
    if wait:
        # Real state on the host, before the send and before last_prompt_at changes.
        try:
            before = adapter.prompt_state(ctx, block, text)
        except HostError as exc:
            before = {"status": "error", "idle": False, "error": str(exc)}
    try:
        adapter.prompt(ctx, block, text, force=force)
    except HostError as exc:
        pending = composer_busy(exc)
        if pending is None:
            raise
        # Someone is typing in that pane: nothing was pasted or sent, last_prompt_at stays.
        print(json.dumps({"ok": False, "sent": 0, "reason": "composer_busy", "block_id": block,
                          "pending_input": pending}, ensure_ascii=False))
        print(t("{prog} --prompt: not sent, the input field of {target} already holds unsent text. Read it with "
                "`{prog} --read {target}` and wait until it is sent or empty; send anyway only with --force.",
                prog=prog, target=target), file=sys.stderr)
        return 3

    def mark(reg):
        if isinstance(reg.get(block), dict):
            reg[block]["last_prompt_at"] = time.time()

    reg = registry_load(ctx["bus_dir"])
    if block in reg:
        registry_update(ctx["bus_dir"], mark)
    # A prompt that names a task file of the bus binds that file as the worker's next task version.
    name = (find_worker(target, workers) or {}).get("name") or (reg.get(block) or {}).get("name") or ""
    if name and ctx.get("bus_dir"):
        bind_task(ctx["bus_dir"], name, task_file_in_text(ctx["bus_dir"], text, name), "prompt")
    runs.record_activity(ctx["bus_dir"])
    out = {"ok": True, "block_id": block, "prompt": text}
    if wait:
        accepted, reason, after, waited = wait_for_acceptance(adapter, ctx, block, text, before, timeout)
        short = ("status", "state", "kind", "updated_at", "owner_pid", "foreground_pid", "foreground_name",
                 "state_change_seq", "completion_seq", "error")
        out.update(ok=accepted, accepted=accepted, sent=1, reason=reason, waited_s=round(waited, 2),
                   timeout_s=timeout, before={k: before[k] for k in short if before.get(k) is not None},
                   after={k: after[k] for k in short if after.get(k) is not None})
        if not accepted:
            print(t("{prog} --prompt --wait: acceptance not confirmed: {reason} Check with "
                    "`{prog} --read {target}` first. A timeout is not a success and not a reason to close "
                    "the worker.", prog=prog, reason=reason, target=target), file=sys.stderr)
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


def cmd_send_key(adapter, prog, argv):
    if len(argv) < 2:
        raise UsageError(t("Usage: {prog} --send-key <name|{target_id}> <key...>", prog=prog,
                           target_id=adapter.TARGET_ID), 2)
    target, keys = argv[0], argv[1:]
    ctx = worker_context(adapter)
    block = resolve_target(adapter, target, adapter.list_workers(ctx))
    require_team(ctx.get("bus_dir"))
    if not block:
        raise no_worker(adapter, target)
    adapter.send_keys(ctx, block, keys)
    print(json.dumps({"ok": True, "block_id": block, "keys": keys}, ensure_ascii=False))
    return 0


def cmd_read(adapter, prog, argv):
    if not argv:
        raise UsageError(t("Usage: {prog} --read <name|{target_id}> [--lines N]", prog=prog,
                           target_id=adapter.TARGET_ID), 2)
    target, lines_n, i = argv[0], 40, 1
    while i < len(argv):
        if is_option(argv[i], "--lines") or argv[i] == "-n":
            raw, i = option_value(argv, i, "--lines" if argv[i].startswith("--lines") else "-n")
            try:
                lines_n = int(raw)
            except ValueError:
                raise UsageError(t("--lines expects a number, not {value!r}.", value=raw), 2)
        else:
            i += 1
    ctx = worker_context(adapter)
    block = resolve_target(adapter, target, adapter.list_workers(ctx))
    require_team(ctx.get("bus_dir"))
    if not block:
        raise no_worker(adapter, target)
    print("\n".join(adapter.read(ctx, block, lines_n)))
    return 0


# ---------------------------------------------------------------------------
# Run journal: role guard, task binding and the communication verbs
# ---------------------------------------------------------------------------

CONDUCTOR_ONLY = ("spawn", "close", "successor", "archive", "correction", "answer", "prompt")
REPORT_STATUSES = ("done", "approved", "revision", "split", "question")
ASK_TIMEOUT_S = 120.0
ASK_POLL_S = 0.5
EVENTS_SHOWN = 20
REPORT_MAX_BYTES = protocol.BOARD_SCAN_BYTES
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
TASK_PATH = re.compile(r"[^\s`'\"<>()\[\]{}]*task-[A-Za-z0-9._-]+\.md")
CORRECTION_ID = re.compile(r"^C\d{1,18}$")
QUESTION_ID = re.compile(r"^Q\d{1,18}$")


def require_conductor_role(action, env=None):
    """Hard lock for what only the conductor may do. Raises UsageError (exit 2) inside a worker."""
    env = os.environ if env is None else env
    worker = (env.get("AH01_WORKER") or "").strip()
    if worker:
        raise UsageError(t("Refused: {action} is locked for an ah01 worker ({worker}). Only the conductor may do "
                           "this. Report with --report, ask with --ask.", action=action, worker=worker), 2)


def journal_open(bus_dir):
    """Whether journal events are written: a real bus of an open run, outside a dry run."""
    return bool(bus_dir) and not dry_run() and os.path.isdir(bus_dir) and run_open(bus_dir)


def record_event(bus_dir, kind, **fields):
    """Appends one journal event next to a main action that must not fail because of it. Returns the event or
    None; a failure only warns."""
    if not journal_open(bus_dir):
        return None
    try:
        return events.append_event(bus_dir, kind, **fields)
    except (OSError, ValueError) as exc:
        print(t("Warning: journal event {kind} not written: {error}", kind=kind, error=exc), file=sys.stderr)
        return None


def task_file_in_text(bus_dir, text, name):
    """Name of the first task file of worker <name> the text names (task-<name>.md or a variant
    task-<name>-*.md that belongs to no reviewer and no other worker) that is a regular file directly in the
    bus, or "". A prompt that names another worker's task (a reviewer told to check task-api.md) binds nothing."""
    others = cards.longer_names((e.get("name") for e in registry_load(bus_dir).values() if isinstance(e, dict)),
                                name)
    for match in TASK_PATH.findall(text or ""):
        base = os.path.basename(match)
        stem = base[len("task-"):-len(".md")]
        if stem != name and not (stem.startswith(name + "-") and not cards._foreign_variant(stem, name, others)):
            continue
        if os.path.isabs(os.path.expanduser(match)):
            try:
                if os.path.realpath(os.path.dirname(os.path.expanduser(match))) != os.path.realpath(bus_dir):
                    continue
            except (OSError, ValueError):
                continue
        path = os.path.join(bus_dir, base)
        if os.path.isfile(path) and not os.path.islink(path):
            return base
    return ""


def task_revisions(bus_dir, name):
    """Highest task revision the journal ever bound to <name> (0 if none)."""
    highest = 0
    for event in events.read_events(bus_dir, types="task"):
        if event["target"] == name and event["task"]:
            rev = protocol.parse_task_ref(event["task"])[1]
            highest = max(highest, rev or 0)
    return highest


def bind_task(bus_dir, name, task_file, source, actor="conductor", **extra):
    """Binds a task file to worker <name> as the next revision <name>@<rev>: a task event in the journal and
    task_file, task_id, task_rev in its entry in workers.json. Nothing happens when the same file is already
    bound, outside an open run, or for a name that is no valid task id. Returns the event or None."""
    if not journal_open(bus_dir) or not task_file or not SAFE_NAME.match(name or ""):
        return None
    base = os.path.basename(task_file)
    try:
        current = cards.task_binding(bus_dir, name)
        if current and current.get("task_file") == base:
            return None
        rev = task_revisions(bus_dir, name) + 1
        profile = cards.task_review_profile(os.path.join(bus_dir, base))
        event = events.append_event(bus_dir, "task", actor=actor, target=name, task=f"{name}@{rev}",
                                    data=dict({"task_file": base, "rev": rev, "attempt": extra.pop("attempt", 1),
                                               "profile": profile, "source": source}, **extra))
    except (OSError, ValueError) as exc:
        print(t("Warning: journal event {kind} not written: {error}", kind="task", error=exc), file=sys.stderr)
        return None
    note_binding(bus_dir, name, base, rev)
    return event


def note_binding(bus_dir, name, base, rev):
    """task_file, task_id and task_rev of a binding in the entry of worker <name> in workers.json."""
    def note(reg):
        for entry in reg.values():
            if isinstance(entry, dict) and entry.get("name") == name:
                entry.update(task_file=base, task_id=name, task_rev=rev)

    try:
        registry_update(bus_dir, note)
    except OSError as exc:
        print(t("Warning: the task binding of {name} could not be noted in workers.json: {error}", name=name,
                error=exc), file=sys.stderr)


def composer_busy(exc):
    """The pending input of a host.ComposerBusyError, None for any other error."""
    return getattr(exc, "pending_input", None) if isinstance(exc, HostError) else None


def parse_options(argv, usage, flags=(), valued=(), repeated=()):
    """Options of a journal verb. Words that are no option are returned in order; after `--` everything is a word."""
    opts, words, i = {name: [] for name in repeated}, [], 0
    while i < len(argv):
        arg = argv[i]
        name = arg.split("=", 1)[0]
        if arg == "--":
            words.extend(argv[i + 1:])
            break
        if arg in flags:
            opts[arg], i = True, i + 1
        elif name in valued or name in repeated:
            value, i = option_value(argv, i, name)
            if name in repeated:
                opts[name].append(value)
            else:
                opts[name] = value
        elif arg.startswith("--") and len(arg) > 2:
            raise UsageError(t("Unknown option {option}. {usage}", option=arg, usage=usage), 2)
        else:
            words.append(arg)
            i += 1
    return opts, words


def journal_bus(opts, writing=True):
    """The run of a journal verb (--bus, $BUS_DIR or the binding of the window). Refuses Solo and, for
    writing, an archived run."""
    explicit = opts.get("--bus")
    worker = (os.environ.get("AH01_WORKER") or "").strip()
    if worker and explicit:
        # A worker stays in its own run ($BUS_DIR, else the binding of its window): a --bus to another run
        # is refused before any role check, so it can neither report, ask, confirm nor judge there.
        own = resolve_bus_dir(window_id=os.environ.get("REX_WINDOW_ID"))
        if not own or os.path.realpath(own) != os.path.realpath(explicit):
            raise UsageError(t("Refused: an ah01 worker ({worker}) works only in its own run ({own}), not in "
                               "{bus}. Nothing was written.", worker=worker, own=own or "-", bus=explicit), 2)
    bus_dir = resolve_bus_dir(window_id=os.environ.get("REX_WINDOW_ID"), explicit=explicit)
    if not bus_dir or not os.path.isdir(bus_dir):
        raise UsageError(t("There is no run here (no --bus, no BUS_DIR, no binding of this window)."), 2)
    require_team(bus_dir)
    if writing and not run_open(bus_dir):
        raise UsageError(t("The run {bus} is archived: nothing is written there any more.", bus=bus_dir), 2)
    return bus_dir


def journal_name(opts, default=""):
    """The actor of a journal verb. Inside a worker it is always AH01_WORKER: a different --name is refused
    (exit 2), so a worker can neither report, confirm, ask nor judge in someone else's name."""
    worker = (os.environ.get("AH01_WORKER") or "").strip()
    given = (opts.get("--name") or "").strip()
    if worker and given and given != worker:
        raise UsageError(t("Refused: an ah01 worker ({worker}) acts only in its own name, not as {name}.",
                           worker=worker, name=given), 2)
    name = (worker or given or default or "").strip()
    if not SAFE_NAME.match(name):
        raise UsageError(t("Name a worker with --name NAME (letters, digits, . _ -); outside a worker "
                           "AH01_WORKER is not set."), 2)
    return name


def report_lang():
    return "de" if i18n.language() == "de" else "en"


def parse_check(value):
    """`CMD::EXIT::NOTE`, `CMD::EXIT` or `CMD` -> {"cmd", "exit", "note"}. The command itself may contain ::."""
    parts = value.split("::")

    def code(raw):
        raw = raw.strip()
        if raw in ("", "-", "?"):
            return None, True
        return (int(raw), True) if re.fullmatch(r"-?\d{1,18}", raw) else (None, False)

    if len(parts) >= 3:
        exit_code, ok = code(parts[-2])
        if ok:
            return {"cmd": "::".join(parts[:-2]).strip(), "exit": exit_code, "note": parts[-1].strip()}
    if len(parts) >= 2:
        exit_code, ok = code(parts[-1])
        if ok:
            return {"cmd": "::".join(parts[:-1]).strip(), "exit": exit_code, "note": ""}
    return {"cmd": value.strip(), "exit": None, "note": ""}


def report_body(opts):
    """Body text from --body, --body-file or --stdin (at most one of them)."""
    given = [key for key in ("--body", "--body-file", "--stdin") if opts.get(key)]
    if len(given) > 1:
        raise UsageError(t("Use only one of --body, --body-file and --stdin."), 2)
    if opts.get("--body-file"):
        try:
            with open(opts["--body-file"], "rb") as source:
                raw = source.read(REPORT_MAX_BYTES + 1)
        except OSError as exc:
            raise UsageError(t("--body-file cannot be read: {error}", error=exc), 2)
        if len(raw) > REPORT_MAX_BYTES:
            raise UsageError(t("--body-file is larger than {limit} bytes.", limit=REPORT_MAX_BYTES), 2)
        return raw.decode("utf-8", errors="replace")
    if opts.get("--stdin"):
        return sys.stdin.read(REPORT_MAX_BYTES + 1)
    return opts.get("--body") or ""


REPORT_BODY_OPTIONS = ("--body", "--body-file", "--stdin")


def kept_report_body(path):
    """The text below the status line and the head of an existing result-<name>.md, kept when --report is
    called without --body, --body-file and --stdin: a report written by hand first never loses its text to
    a later status update. A file without a status marker on line one is body as a whole. None without
    such a file, for a symlink (never followed), another file type or an empty body. UsageError (exit 2)
    when the file cannot be read, is too large or has a head without its closing ---: nothing is written."""
    try:
        fd = _platform.open_file(path, os.O_RDONLY)
    except (FileNotFoundError, IsADirectoryError):   # Windows cannot open a folder at all
        return None
    except OSError as exc:
        if _platform.is_link(path):
            return None
        raise UsageError(t("Report not written, {file} stays as it is: it cannot be read ({error}). Pass the "
                           "text with --body-file.", file=path, error=exc), 2)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = source.read(REPORT_MAX_BYTES + 1)
    if len(raw) > REPORT_MAX_BYTES:
        raise UsageError(t("Report not written, {file} stays as it is: it is larger than {limit} bytes. Pass "
                           "the text with --body-file.", file=path, limit=REPORT_MAX_BYTES), 2)
    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
    first, _, rest = text.partition("\n")
    if protocol.parse_status(first) is None:
        return text if text.strip() else None
    parsed = protocol.parse_report(text)
    body = parsed["body"]
    if parsed["has_header"] and parsed["errors"]:
        if body == rest:
            raise UsageError(t("Report not written, {file} stays as it is: its head has no closing ---. Pass "
                               "the text with --body-file.", file=path), 2)
        block = rest.partition("\n")[2]
        if _report_head_keys(block[:len(block) - len(body)]):
            raise UsageError(t("Report not written, {file} stays as it is: its head between the --- lines is "
                               "not valid ({error}). Pass the text with --body-file.",
                               file=path, error=" ".join(parsed["errors"])), 2)
        # Between the --- lines stands Markdown without a single head field (a hand-written report with
        # horizontal rules): no head at all, so all of it below the status line is body, unchanged.
        body = rest
    inline = _inline_question(first)
    if inline:
        body = inline + "\n" + body
    return body if body.strip() else None


def _report_head_keys(block):
    """The head fields named at the start of an unindented line of `block` (report head syntax)."""
    keys = []
    for line in block.split("\n"):
        name, sep, _ = line.partition(":")
        if sep and line[:1].strip() and protocol.report_field(name) is not None:
            keys.append(protocol.report_field(name))
    return keys


def _inline_question(first_line):
    """The text a question line carries after its marker ("RÜCKFRAGE: Welche Variante?" -> "Welche
    Variante?"), so a status update keeps it as body. The whole line when the marker is no "WORD:" form;
    "" for a bare marker and for any other status line."""
    text = (first_line or "").strip()
    match = protocol.RESULT_QUESTION.match(text)
    if not match:
        return ""
    # Only the closing emphasis that belongs to the marker's own opening delimiter ("**" of "**RÜCKFRAGE:**")
    # goes; whatever follows is the question and keeps its own leading "*" or "_" ("*.log", "__init__.py").
    prefix = text[:match.end() - len(match.group().lstrip(" \t#>*_"))]
    opener = re.sub(r"[^*_]", "", prefix)
    after = text[match.end():]
    closed = bool(opener) and after.startswith(opener)
    if closed:
        after = after[len(opener):]
    if after.startswith(":"):
        after = after[1:]
        if opener and not closed and after.startswith(opener):
            after = after[len(opener):]
        return after.strip()
    if after.strip():
        return text
    return ""


def report_text(opts, path, body):
    """(body, preserved): the body of the given option, or without any body option the kept body of the
    existing report (kept_report_body). An explicit --body "" still empties the report."""
    if any(key in opts for key in REPORT_BODY_OPTIONS):
        return body, False
    kept = kept_report_body(path)
    return (kept, True) if kept is not None else (body, False)


def build_report(bus_dir, name, status, opts, body, task, profile, extra_checks=()):
    """The text of result-<name>.md in the canonical format, checked like an acceptance: status on line one,
    the head, a summary, checks for a code profile, no secret, at most 1 MiB. UsageError (exit 2) otherwise;
    nothing is written here."""
    from .memory_model import find_secret
    try:
        checks = [parse_check(value) for value in opts.get("--check") or []]
        checks += [check for check in extra_checks if not any(
            given["cmd"] == check["cmd"] and given["exit"] == check["exit"] for given in checks)]
        text = protocol.format_report(status, lang=report_lang(), task=task, summary=opts.get("--summary") or "",
                                      files=opts.get("--file") or [], checks=checks, gaps=opts.get("--gap") or [],
                                      assumptions=opts.get("--assumption") or [],
                                      questions=opts.get("--question") or [],
                                      body=body if not body or body.endswith("\n") else body + "\n")
    except ValueError as exc:
        raise UsageError(t("Report not written: {error}", error=exc), 2)
    parsed = protocol.parse_report(text)
    errors = protocol.validate_report_header(parsed, profile=profile, strict=True)
    if len(text.encode()) > REPORT_MAX_BYTES:
        errors.append(t("The report is larger than {limit} bytes.", limit=REPORT_MAX_BYTES))
    secret = find_secret(text)
    if secret:
        errors.append(t("Possible secret ({kind}) in the report. Remove it and refer to where it is kept.",
                        kind=secret))
    if errors:
        raise UsageError(t("Report not written, result-{name}.md stays as it is: {errors}", name=name,
                           errors="; ".join(errors)), 2)
    return text, parsed


def own_binding(bus_dir, name):
    return cards.task_binding(bus_dir, name) or {}


def own_profile(bus_dir, name, binding):
    task_file = cards.active_task_file(bus_dir, name, bound_file=binding.get("task_file", ""))
    return cards.task_review_profile(task_file) if task_file else ""


# Optional check gate of --report --status done: the CHECK_CMD / PRÜFBEFEHL line of the bound task file.
CHECK_GATE_MAX_TRIES = 3
CHECK_GATE_TIMEOUT_S = 120
CHECK_GATE_OUTPUT_LIMIT = 1500
CHECK_GATE_FILE = "check-gate.json"


def own_check_cmd(bus_dir, name, binding):
    """The check command of the worker's bound task file (directly in the bus), or "". Without a binding the
    file task-<name>.md counts. Never a value of the worker's command line."""
    bound_file = (binding or {}).get("task_file") or f"task-{name}.md"
    return cards.task_check_cmd(cards._bound_task_file(bus_dir, bound_file))


def gate_check(cmd):
    """The entry under checks that a passed check gate adds to the report."""
    return {"cmd": cmd, "exit": 0, "note": t("check gate passed")}


def check_gate_key(task, cmd):
    """The counter key: the canonical task reference (demo@01 and demo@1 share one counter) and the
    command's hash."""
    try:
        task_name, rev = protocol.parse_task_ref(task)
        task = task_name if rev is None else f"{task_name}@{rev}"
    except ValueError:
        pass
    return {"task": task, "cmd_sha256": hashlib.sha256(cmd.encode("utf-8")).hexdigest()}


PEM_BEGIN = re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY")
PEM_END = re.compile(r"END [A-Z0-9 ]*PRIVATE KEY")


def redact_pem_blocks(lines):
    """lines with every private key block (from its BEGIN line to its END line, or to the end of the lines
    when the END is missing or cut off) replaced by one HANDOVER_REDACTED line. The body lines of a key are
    plain Base64 that no line check would catch."""
    out, inside = [], False
    for line in lines:
        begin = None if inside else PEM_BEGIN.search(line)
        if begin:
            out.append(HANDOVER_REDACTED)
            # BEGIN and END on one line: the block ends here.
            inside = not PEM_END.search(line, begin.end())
        elif inside:
            inside = not PEM_END.search(line)
        else:
            out.append(line)
    return out


def check_gate_output(stdout, stderr):
    """The end of the command's output, at most CHECK_GATE_OUTPUT_LIMIT characters. Whole private key blocks
    and then every whole line that looks like a secret are replaced first (redact_pem_blocks,
    redact_secrets), so the cut never leaves part of a secret behind."""
    text = "\n".join(part.rstrip("\n") for part in (stdout or "", stderr or "") if part and part.strip())
    lines, _ = redact_secrets(redact_pem_blocks(text.split("\n")))
    text = "\n".join(lines).strip()
    return "…" + text[-CHECK_GATE_OUTPUT_LIMIT:] if len(text) > CHECK_GATE_OUTPUT_LIMIT else text


def check_gate_command(cmd):
    """Popen arguments that run `cmd` in the shell of the system: /bin/sh, on Windows cmd.exe. There the
    command line is one string: /s takes off exactly the outer quotes and leaves the command as it was
    written, while a list would turn each quote in it into \\", which cmd.exe does not understand."""
    if not _platform.IS_WINDOWS:
        return {"args": ["/bin/sh", "-c", cmd]}
    # Never a plain "cmd.exe": Windows would look for it in the current directory as well.
    shell = os.environ.get("COMSPEC") or os.path.join(os.environ.get("SystemRoot") or "C:\\Windows",
                                                      "System32", "cmd.exe")
    return {"args": f'"{shell}" /d /s /c "{cmd}"', "executable": shell}


def kill_check_gate(proc):
    """Ends the check command and everything it started, at once."""
    if _platform.IS_WINDOWS:
        _platform.terminate_tree(proc)
        return
    with contextlib.suppress(OSError):
        os.killpg(proc.pid, signal.SIGKILL)


def run_check_gate(cmd):
    """Runs the check command with the system's shell (check_gate_command) in the current directory, without
    the run lock, at most CHECK_GATE_TIMEOUT_S seconds. {"exit_code", "timed_out", "output"}; a timeout kills
    the whole process group and counts as a failure (exit_code None)."""
    try:
        proc = subprocess.Popen(**check_gate_command(cmd), cwd=os.getcwd(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **_platform.UTF8_SUBPROCESS,
                                **_platform.detached_popen_kwargs())
    except OSError as exc:
        return {"exit_code": None, "timed_out": False, "output": check_gate_output("", str(exc))}
    timed_out = False
    try:
        try:
            stdout, stderr = proc.communicate(timeout=CHECK_GATE_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            timed_out = True
            kill_check_gate(proc)
            try:
                stdout, stderr = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
    finally:
        if proc.poll() is None:
            kill_check_gate(proc)
            with contextlib.suppress(Exception):
                proc.wait(timeout=5)
    return {"exit_code": None if timed_out else proc.returncode, "timed_out": timed_out,
            "output": check_gate_output(stdout, stderr)}


def check_gate_attempt(bus_dir, name, task, cmd, passed):
    """Under the run lock: the attempt counter of <name> in .runtime/check-gate.json. A pass removes the
    entry and yields 0; a failure counts up (from 1 again when task or command changed) and yields the count."""
    path = runtime(bus_dir, CHECK_GATE_FILE)
    state = load_state(path)
    entry = state.get(name) if isinstance(state.get(name), dict) else {}
    key = check_gate_key(task, cmd)
    same = all(entry.get(field) == value for field, value in key.items())
    attempts = entry.get("attempts") if same and type(entry.get("attempts")) is int else 0
    if passed:
        if name in state:
            state.pop(name)
            with contextlib.suppress(OSError):
                write_atomic(path, json.dumps(state, ensure_ascii=False, indent=2))
        return 0
    attempts = max(0, attempts) + 1
    state[name] = dict(key, attempts=attempts, updated_at=time.time())
    try:
        write_atomic(path, json.dumps(state, ensure_ascii=False, indent=2))
    except OSError as exc:
        print(t("Warning: {file} not written: {error}", file=path, error=exc), file=sys.stderr)
    return attempts


def check_gate_failed(prog, opts, cmd, result, attempt):
    """Exit 2 of a failed check gate: no report, no event; the redacted output and, from the last attempt
    on, the way out (--ask or --status question)."""
    exhausted = attempt >= CHECK_GATE_MAX_TRIES
    shown_cmd, _ = redact_secrets(cmd)
    code = t("timeout after {seconds} s", seconds=CHECK_GATE_TIMEOUT_S) if result["timed_out"] else \
        str(result["exit_code"])
    out = {"ok": False, "gate_failed": True, "gate_exhausted": exhausted, "attempt": attempt,
           "max_attempts": CHECK_GATE_MAX_TRIES, "cmd": shown_cmd, "exit_code": result["exit_code"],
           "timed_out": result["timed_out"], "output": result["output"], "written": False}
    lines = [t("Check gate failed (attempt {attempt}/{max_attempts}, exit {code}): {cmd}. Nothing was written.",
               attempt=attempt, max_attempts=CHECK_GATE_MAX_TRIES, code=code, cmd=shown_cmd)]
    if result["output"]:
        lines.append(result["output"])
    if exhausted:
        out["hint"] = t("Stop the loop: the check failed {max_attempts} times. Report the blocker with {prog} --ask "
                        "or {prog} --report --status question.", max_attempts=CHECK_GATE_MAX_TRIES, prog=prog)
    else:
        out["hint"] = t("Fix the error and call {prog} --report again.", prog=prog)
    lines.append(out["hint"])
    if opts.get("--json"):
        emit(True, out, "")
    else:
        print("\n".join(lines), file=sys.stderr)
    return 2


def checked_profile(value):
    """--profile of --report and --verdict: one of the review profiles or empty. UsageError (exit 2) before
    anything is written."""
    profile = (value or "").strip().lower()
    if profile and profile not in protocol.REVIEW_PROFILES:
        raise UsageError(t("Unknown --profile {profile!r} ({profiles} or empty). Nothing was written.",
                           profile=value, profiles=", ".join(protocol.REVIEW_PROFILES)), 2)
    return profile


def checked_task_ref(value, binding):
    """A stated --task NAME@REV: valid, and when a task is bound, exactly the bound version (an older one,
    an unassigned one or another worker's task is refused; a bare NAME stands for the bound version).
    UsageError (exit 2) before anything is written; "" when nothing is stated."""
    ref = (value or "").strip()
    if not ref:
        return ""
    try:
        name, rev = protocol.parse_task_ref(ref)
    except ValueError:
        raise UsageError(t("Invalid --task {value!r} (expected NAME@REV). Nothing was written.", value=value), 2)
    bound = (binding or {}).get("task") or ""
    try:
        bound_name, bound_rev = protocol.parse_task_ref(bound) if bound else ("", None)
    except ValueError:
        bound_name, bound_rev = "", None
    if bound_name and (name != bound_name or (rev is not None and bound_rev is not None and rev != bound_rev)):
        raise UsageError(t("--task {value} does not match the bound task {bound}. Nothing was written.",
                           value=ref, bound=bound), 2)
    return bound if bound_name and rev is None and bound_rev is not None else ref


def same_task_ref(first, second):
    """Whether two task references name the same task version (False for an invalid one)."""
    try:
        return protocol.parse_task_ref(first) == protocol.parse_task_ref(second)
    except ValueError:
        return False


def emit(as_json, data, text):
    print(json.dumps(data, ensure_ascii=False, indent=2) if as_json else text)




def check_report_corrections(records, name):
    pending = events.pending_corrections(records, name)
    if pending:
        launcher = cards.worker_launcher()
        details = "\n".join(f"{e['id']}: {e['data'].get('text', '')}\n  {launcher} --ack {e['id']}" for e in pending)
        raise UsageError(t("Pending corrections for {name}. Review and apply each one, confirm it with the "
                           "command shown, then retry --report.\n{details}", name=name, details=details), 2)


def cmd_report(prog, argv):
    """Writes result-<name>.md with the status line, the structured head and the body, atomically, and a
    report event in the journal. A report that fails the check or holds a secret is not written (exit 2)."""
    usage = t("Usage: {prog} --report [--status done|approved|revision|split|question] [--name NAME] [--task ID@REV] "
                "[--summary TEXT] [--file PATH ...] [--check CMD::EXIT::NOTE ...] [--gap TEXT ...] "
                "[--assumption TEXT ...] [--question TEXT ...] [--body TEXT | --body-file PATH | --stdin] "
                "[--profile P] [--dry-run] [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        print(t("Confirm pending corrections with --ack before done, approved or revision. "
                "You can still report question or split."))
        print(t("Check gate: when the head of the bound task file has a line CHECK_CMD: <command> (German "
                "PRÜFBEFEHL:), --status done first runs that command in the current directory (at most {seconds} "
                "s). Only exit 0 writes the report, with the command under checks; after {max_attempts} failed "
                "attempts report the blocker with --ask or --status question.", seconds=CHECK_GATE_TIMEOUT_S,
                max_attempts=CHECK_GATE_MAX_TRIES))
        return 0
    opts, words = parse_options(argv, usage, flags=("--json", "--stdin", "--dry-run"),
                                valued=("--status", "--name", "--task", "--summary", "--body", "--body-file",
                                        "--profile", "--bus"),
                                repeated=("--file", "--check", "--gap", "--assumption", "--question"))
    if words:
        raise UsageError(usage, 2)
    status = (opts.get("--status") or "done").strip().lower()
    if status not in REPORT_STATUSES:
        raise UsageError(t("Unknown --status {status!r} (done, approved, revision, split or question).",
                           status=status), 2)
    bus_dir = journal_bus(opts)
    name = journal_name(opts)
    preview = dry_run() or "--dry-run" in opts
    final = status in ("done", "approved", "revision")
    profile = checked_profile(opts.get("--profile"))
    given_body = report_body(opts)
    path = os.path.join(bus_dir, f"result-{name}.md")
    body, preserved = report_text(opts, path, given_body)
    # Check gate (only --status done): checked and run before the run lock, so --watch, --spawn and
    # --verdict never wait for a slow check. An invalid report fails before the check starts.
    gate_cmd, gate_task, gate = "", "", None
    if status == "done":
        early = own_binding(bus_dir, name)
        gate_task = checked_task_ref(opts.get("--task"), early) or early.get("task") or ""
        gate_cmd = own_check_cmd(bus_dir, name, early)
    # Preview must not create a journal. Skip even the check command for a known pending correction.
    if final and (preview or gate_cmd):
        try:
            check_report_corrections(events.read_events(bus_dir), name)
        except (OSError, ValueError) as exc:
            raise HostError(t("Report not written: {error}", error=exc))
    if gate_cmd:
        build_report(bus_dir, name, status, opts, body, gate_task, profile or own_profile(bus_dir, name, early),
                     extra_checks=(gate_check(gate_cmd),))
        if not preview:
            gate = run_check_gate(gate_cmd)
    # The run lock that --verdict holds while it reads this report and decides on a fix: a report (above
    # all a question) lands either completely before that decision or after it, never in between. The
    # bound version is read again under the lock, so an older --task never replaces the current report.
    with runs.locked_run(bus_dir):
        binding = own_binding(bus_dir, name)
        task = checked_task_ref(opts.get("--task"), binding) or binding.get("task") or ""
        profile = profile or own_profile(bus_dir, name, binding)
        extra = ()
        if status == "done":
            moved = bool(gate_cmd) and not (task == gate_task or same_task_ref(task, gate_task))
            if moved or own_check_cmd(bus_dir, name, binding) != gate_cmd:
                raise UsageError(t("The task or its check command changed while the check gate ran ({task}). "
                                   "Nothing was written: read the task again and report anew.",
                                   task=task or "-"), 2)
            if gate is not None and gate["exit_code"] != 0:
                attempt = check_gate_attempt(bus_dir, name, task, gate_cmd, passed=False)
                return check_gate_failed(prog, opts, gate_cmd, gate, attempt)
            if gate_cmd:
                # Passed, or in a dry run the check a real run must pass first.
                extra = (gate_check(gate_cmd),)
        # Read again under the lock: the kept text is the one on disk right now.
        body, preserved = report_text(opts, path, given_body)
        text, parsed = build_report(bus_dir, name, status, opts, body, task, profile, extra_checks=extra)
        out = {"ok": True, "file": path, "status": status, "task": task, "first_line": parsed["first_line"]}
        if preserved:
            out["preserved_body"] = True
        if gate_cmd:
            out.update(check_gate=redact_secrets(gate_cmd)[0], check_gate_ran=gate is not None)
        if preview:
            out.update(ok=True, dry_run=True)
            emit(opts.get("--json"), out, t("Dry run: {file} would be written ({line}).", file=path,
                                             line=parsed["first_line"]) + ("\n" + t(
                "Dry run: the check gate would first run {cmd}.", cmd=out["check_gate"]) if gate_cmd else ""))
            return 0
        header = parsed["header"]
        written = False
        try:
            with events.transaction(bus_dir) as journal:
                bound = events.active_task(journal.records, name)
                if opts.get("--task") and bound and bound["task"] and not same_task_ref(task, bound["task"]):
                    raise UsageError(t("--task {value} does not match the bound task {bound}. Nothing was "
                                       "written.", value=task, bound=bound["task"]), 2)
                if final:
                    check_report_corrections(journal.records, name)
                written = write_atomic(path, text) is not False
                event = journal.append("report", actor=name, target="conductor", task=task, data={
                    "status": status, "file": os.path.basename(path), "summary": header["summary"],
                    "files": len(header["files"]), "checks": len(header["checks"]),
                    "gaps": header["gaps"][:10], "questions": header["questions"][:10]})
        except (OSError, ValueError) as exc:
            out.update(ok=False, written=written, event_error=str(exc))
            emit(opts.get("--json"), out, t("{file} written, but the journal event failed: {error}", file=path,
                                             error=exc) if written else
                 t("Report not written, result-{name}.md stays as it is: {errors}", name=name, errors=exc))
            print(t("Warning: journal event {kind} not written: {error}", kind="report", error=exc),
                  file=sys.stderr)
            return 1
        if gate is not None:
            check_gate_attempt(bus_dir, name, task, gate_cmd, passed=True)
    out["seq"] = event["seq"]
    emit(opts.get("--json"), out, t("Report written: {file} ({line}).", file=path, line=parsed["first_line"])
         + ("\n" + t("The existing report text was kept; only the status and the head are new.")
            if preserved else ""))
    return 0




def cmd_ask(prog, argv):
    """Records a question in the journal first (Q1, Q2, ...), then waits for its answer. Exit 0 with the
    answer, exit 3 while it is still open (timeout or --no-wait)."""
    usage = t("Usage: {prog} --ask \"QUESTION\" [--option TEXT ...] [--to conductor|user] [--name NAME] "
             "[--timeout SECONDS] [--no-wait] [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        return 0
    opts, words = parse_options(argv, usage, flags=("--json", "--no-wait"),
                                valued=("--to", "--name", "--timeout", "--bus"), repeated=("--option",))
    question = " ".join(words).strip()
    if not question:
        raise UsageError(usage, 2)
    to = (opts.get("--to") or "conductor").strip().lower()
    if to not in ("conductor", "user"):
        raise UsageError(t("--to expects conductor or user."), 2)
    try:
        timeout = float(opts.get("--timeout") or ASK_TIMEOUT_S)
    except ValueError:
        raise UsageError(t("Invalid --timeout {value!r} (seconds expected).", value=opts.get("--timeout")), 2)
    if not 0 <= timeout <= 3600:
        raise UsageError(t("--timeout {value} must be between 0 and 3600 seconds.", value=opts.get("--timeout")), 2)
    bus_dir = journal_bus(opts)
    name = journal_name(opts, default="conductor" if not os.environ.get("AH01_WORKER") else "")
    if dry_run():
        emit(opts.get("--json"), {"state": "dry_run", "question": question},
             t("Dry run: the question would be recorded."))
        return 0
    try:
        asked = events.append_event(bus_dir, "ask", actor=name, target=to, task=own_binding(bus_dir, name).get("task", ""),
                                    data={"question": question, "options": opts.get("--option") or [], "to": to})
    except ValueError as exc:
        raise UsageError(t("Question not recorded: {error}", error=exc), 2)
    except OSError as exc:
        raise HostError(t("Question not recorded: {error}", error=exc))
    qid = asked["id"]
    try:
        interval = min(5.0, max(0.01, float(os.environ.get("AH01_ASK_INTERVAL") or ASK_POLL_S)))
    except ValueError:
        interval = ASK_POLL_S
    deadline = time.monotonic() + timeout
    answer = None
    try:
        while not opts.get("--no-wait") and timeout > 0:
            try:
                answer = events.find_answer(bus_dir, qid)
            except (OSError, ValueError):
                answer = None
            rest = deadline - time.monotonic()
            if answer or rest <= 0:
                break
            time.sleep(min(interval, rest))
    except KeyboardInterrupt:
        answer = None
    if answer:
        text = str(answer["data"].get("answer") or "")
        emit(opts.get("--json"), {"state": "answered", "id": qid, "question": question, "answer": text,
                                  "by": answer["actor"], "seq": answer["seq"]}, text)
        return 0
    emit(opts.get("--json"), {"state": "pending", "id": qid, "question": question, "to": to,
                              "options": opts.get("--option") or []},
         t("Question {id} is recorded and still open.", id=qid))
    print(t("{prog} --ask: question {id} is open. The conductor answers with `{prog} --answer {id} <text>`; "
            "look again with `{prog} --events --open`. Do not guess meanwhile.", prog=prog, id=qid), file=sys.stderr)
    return 3


def cmd_answer(prog, argv):
    """Answers an open question of the journal; a waiting --ask wakes up at once."""
    usage = t("Usage: {prog} --answer <QID> <TEXT...> [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        return 0
    opts, words = parse_options(argv, usage, flags=("--json",), valued=("--bus",))
    if len(words) < 2 or not QUESTION_ID.match(words[0]):
        raise UsageError(usage, 2)
    qid, text = words[0], " ".join(words[1:]).strip()
    if not text:
        raise UsageError(usage, 2)
    bus_dir = journal_bus(opts)
    try:
        question = next((q for q in events.open_questions(bus_dir) if q["id"] == qid), None)
        if question is None:
            if events.find_answer(bus_dir, qid):
                raise UsageError(t("Question {id} is already answered.", id=qid), 2)
            raise UsageError(t("There is no open question {id} in this run (see {prog} --events --open).",
                               id=qid, prog=prog), 2)
        if dry_run():
            emit(opts.get("--json"), {"ok": True, "dry_run": True, "id": qid}, t("Dry run: nothing recorded."))
            return 0
        # Checked again under the append lock: of two concurrent answers only the first is written.
        event = events.append_answer(bus_dir, qid, text)
    except ValueError as exc:
        raise UsageError(t("Answer not recorded: {error}", error=exc), 2)
    except OSError as exc:
        raise HostError(t("Answer not recorded: {error}", error=exc))
    emit(opts.get("--json"), {"ok": True, "id": qid, "to": question["actor"], "seq": event["seq"]},
         t("Answer to {id} recorded for {name}.", id=qid, name=question["actor"]))
    return 0


def cmd_ack(prog, argv):
    """Confirms that a worker took over a correction (C<n>) or a task version (name@rev). Without a reference
    the latest one still open for the worker."""
    usage = t("Usage: {prog} --ack [<TASK@REV|C-ID>] [--name NAME] [--note TEXT] [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        return 0
    opts, words = parse_options(argv, usage, flags=("--json",), valued=("--name", "--note", "--bus"))
    if len(words) > 1:
        raise UsageError(usage, 2)
    bus_dir = journal_bus(opts)
    name = journal_name(opts)
    ref = words[0] if words else ""
    try:
        pending = [e for e in events.pending_acks(bus_dir) if e["target"] == name]
        if not ref:
            chosen = pending[-1] if pending else None
            if chosen is None:
                emit(opts.get("--json"), {"ok": True, "acked": None},
                     t("Nothing to confirm: no open task version or correction for {name}.", name=name))
                return 0
        elif CORRECTION_ID.match(ref):
            chosen = next((e for e in pending if e["type"] == "correction" and e["id"] == ref), None)
        else:
            ref_name, ref_rev = protocol.parse_task_ref(ref)
            chosen = next((e for e in reversed(pending) if e["type"] == "task" and (
                e["task"] == ref or (ref_rev is None and e["task"].partition("@")[0] == ref_name))), None)
        if chosen is None:
            raise UsageError(t("{ref} is not open for {name} (see {prog} --events --open).", ref=ref, name=name,
                               prog=prog), 2)
        kind = chosen["type"]
        acked = chosen["id"] if kind == "correction" else chosen["task"]
        if dry_run():
            emit(opts.get("--json"), {"ok": True, "dry_run": True, "acked": acked}, t("Dry run: nothing recorded."))
            return 0
        event = events.append_event(bus_dir, "ack", actor=name, target="conductor",
                                    task="" if kind == "correction" else chosen["task"],
                                    event_id=chosen["id"] if kind == "correction" else "",
                                    data={"note": opts.get("--note") or "", "kind": kind})
    except ValueError as exc:
        raise UsageError(t("Confirmation not recorded: {error}", error=exc), 2)
    except OSError as exc:
        raise HostError(t("Confirmation not recorded: {error}", error=exc))
    emit(opts.get("--json"), {"ok": True, "acked": acked, "kind": kind, "seq": event["seq"]},
         t("Confirmed: {ref}.", ref=acked))
    return 0


def worker_block(adapter, ctx, bus_dir, name):
    """Block of worker <name>: its newest entry in workers.json, else the live list of the window."""
    entries = [(e.get("created_at") or 0, block) for block, e in registry_load(bus_dir).items()
               if isinstance(e, dict) and e.get("name") == name]
    if entries:
        return max(entries)[1]
    worker = find_worker(name, adapter.list_workers(ctx))
    return worker["block_id"] if worker else None


def deliver(adapter, ctx, bus_dir, name, text):
    """Sends a short prompt to a worker with the input-field guard (never forced). Returns a dict with
    delivered and, if not, reason and pending_input."""
    try:
        block = worker_block(adapter, ctx, bus_dir, name)
        if not block:
            return {"delivered": False, "reason": "no_block"}
        adapter.prompt(ctx, block, text, force=False)
    except HostError as exc:
        pending = composer_busy(exc)
        if pending is not None:
            return {"delivered": False, "reason": "composer_busy", "pending_input": pending}
        return {"delivered": False, "reason": "error", "error": str(exc)}

    def mark(reg):
        if isinstance(reg.get(block), dict):
            reg[block]["last_prompt_at"] = time.time()

    if block in registry_load(bus_dir):
        registry_update(bus_dir, mark)
    return {"delivered": True, "block_id": block}


def running_workers(bus_dir):
    entries = sorted((e.get("created_at") or 0, e.get("name")) for e in registry_load(bus_dir).values()
                     if isinstance(e, dict) and e.get("name"))
    return list(dict.fromkeys(name for _, name in entries))


def cmd_correction(adapter, prog, argv):
    """Record each correction before attempting guarded delivery. --no-deliver skips only delivery."""
    usage = t('Usage: {prog} --correction [NAME] "TEXT" [--targets NAME,...] [--no-deliver] [--dry-run] [--json]',
              prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        print(t("Delivers directly to the running worker named first, to --targets or, with the text as one quoted "
                "argument, to all running workers. Use --no-deliver to record only."))
        return 0
    opts, words = parse_options(argv, usage, flags=("--json", "--deliver", "--no-deliver", "--dry-run"),
                                valued=("--targets", "--bus"))
    if opts.get("--deliver") and opts.get("--no-deliver"):
        raise UsageError(t("Use either --deliver or --no-deliver, not both."), 2)
    send = not opts.get("--no-deliver")
    bus_dir = journal_bus(opts)
    if "--targets" in opts:
        targets = [n.strip() for n in opts["--targets"].split(",") if n.strip()]
    else:
        targets = running_workers(bus_dir)
        if len(words) == 1 and words[0].strip() in targets:
            raise UsageError(t('The text for {name} is missing, nothing was recorded or sent. Usage: '
                               '{prog} --correction {name} "TEXT"', name=words[0].strip(), prog=prog), 2)
        if targets and len(words) >= 2:   # a mistyped or closed worker must not turn into text for all others
            if words[0] not in targets:
                raise UsageError(t("{name} is not a running worker, nothing was recorded or sent. Running workers: "
                                   "{names}. To reach all of them, put the whole text in quotes as one argument.",
                                   name=words[0], names=", ".join(targets)), 2)
            targets = [words.pop(0)]
    text = " ".join(words).strip()
    if not text:
        raise UsageError(usage, 2)
    if not targets:
        raise UsageError(t("No worker to correct: name them with --targets."), 2)
    bad = [n for n in targets if not SAFE_NAME.match(n)]
    if bad:
        raise UsageError(t("Invalid worker name(s): {names}", names=", ".join(bad)), 2)
    if dry_run() or opts.get("--dry-run"):
        names = ", ".join(targets)
        emit(opts.get("--json"), {"ok": True, "dry_run": True, "targets": targets, "would_deliver": send},
             t("Dry run: would record and try to deliver to {names}.", names=names) if send else
             t("Dry run: would record only for {names}, without delivery.", names=names))
        return 0
    results = []
    for name in targets:
        try:
            event = events.append_event(bus_dir, "correction", actor="conductor", target=name,
                                        task=own_binding(bus_dir, name).get("task", ""), data={"text": text})
        except ValueError as exc:
            raise UsageError(t("Correction not recorded: {error}", error=exc), 2)
        except OSError as exc:
            raise HostError(t("Correction not recorded: {error}", error=exc))
        results.append({"target": name, "id": event["id"], "seq": event["seq"], "delivered": False})
    code = 0
    if send:
        try:
            ctx = worker_context(adapter)
        except (HostError, UsageError) as exc:
            for item in results:
                item.update(reason="error", error=str(exc))
        else:
            launcher = cards.worker_launcher()
            for item in results:
                prompt = t("▶ Correction {id}: {text}\nConfirm with `{launcher} --ack {id}`.",
                           id=item["id"], text=text, launcher=launcher)
                item.update(deliver(adapter, ctx, bus_dir, item["target"], prompt))
        for item in results:
            if not item["delivered"]:
                code = 3
                print(t("{prog} --correction: {id} recorded in the journal but not delivered to {name} ({reason}). "
                        "Deliver it once the pane is free.", prog=prog, id=item["id"], name=item["target"],
                        reason=item.get("error") or item["reason"]), file=sys.stderr)
    runs.record_activity(bus_dir)
    emit(opts.get("--json"), {"ok": code == 0, "corrections": results},
         "\n".join(t("Correction {id} delivered to {name}.", id=i["id"], name=i["target"]) if i["delivered"] else
                   t("Correction {id} for {name} recorded only, not delivered.", id=i["id"], name=i["target"])
                   for i in results))
    return code


def fix_task_text(builder, rev, reviewer, verdict_id, findings, profile, bus_dir, review_file):
    """The text of task-<builder>-fix-r1.md: numbered findings and the pointer to the verbatim goal."""
    brief = protocol.bus_file(bus_dir, protocol.BRIEF_FILE)
    result = os.path.join(bus_dir, f"result-{builder}.md")
    cli = cards.worker_launcher()
    numbered = "\n".join(f"B{i}. {' '.join(f.split())}" for i, f in enumerate(findings, 1)) or "B1. -"
    if report_lang() == "de":
        return "\n".join(filter(None, [
            f"# Fix-Auftrag {builder} (Runde 1)", "", "ROLLE: builder",
            f"PRÜFPROFIL: {profile}" if profile else "", f"task: {builder}@{rev}",
            f"WOZU: Die Befunde aus dem Review {verdict_id} von {reviewer} beheben.",
            "UMFANG: Nur die nummerierten Befunde unten, nichts anderes umbauen.", "",
            "## Ziel",
            f"Das wörtliche Ziel steht unverändert in {brief} (Aktuelle Nutzeraufgabe). Daran wird gemessen.", "",
            "## Befunde", numbered, "", "## Belege des Reviews", review_file, "",
            "## Abschluss",
            f"Bericht nach {result} mit `{cli} --report --task {builder}@{rev}`, jeden Befund als B1, B2 ... "
            f"einzeln belegen. Unklares sofort per `{cli} --ask`.",
        ])) + "\n"
    return "\n".join(filter(None, [
        f"# Fix task {builder} (round 1)", "", "ROLE: builder",
        f"REVIEW PROFILE: {profile}" if profile else "", f"task: {builder}@{rev}",
        f"PURPOSE: fix the findings of review {verdict_id} by {reviewer}.",
        "SCOPE: only the numbered findings below, change nothing else.", "",
        "## Goal",
        f"The verbatim goal is unchanged in {brief} (current user task). The result is measured against it.", "",
        "## Findings", numbered, "", "## Evidence of the review", review_file, "",
        "## Finish",
        f"Report to {result} with `{cli} --report --task {builder}@{rev}`, give evidence per finding as B1, B2 "
        f"... Ask at once with `{cli} --ask` when something is unclear.",
    ])) + "\n"




def cmd_verdict(adapter, prog, argv):
    """A reviewer's verdict: its report result-<reviewer>.md and a verdict event for the builder. With
    --status revision --deliver, only in review round 1 and without open questions, a fix task
    task-<builder>-fix-r1.md is written, bound as the builder's next task version and delivered behind the
    input-field guard. From round 2 on, or with open questions, nothing is delivered: the conductor decides."""
    usage = t("Usage: {prog} --verdict <BUILDER> --status approved|revision [--finding TEXT ...] [--name NAME] "
                 "[--summary TEXT] [--file PATH ...] [--check CMD::EXIT::NOTE ...] [--gap TEXT ...] "
                 "[--body TEXT | --body-file PATH | --stdin] [--deliver] [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        return 0
    opts, words = parse_options(argv, usage, flags=("--json", "--deliver", "--stdin"),
                                valued=("--status", "--name", "--summary", "--body", "--body-file", "--profile",
                                        "--task", "--bus"),
                                repeated=("--finding", "--file", "--check", "--gap", "--assumption", "--question"))
    if len(words) != 1 or not SAFE_NAME.match(words[0]):
        raise UsageError(usage, 2)
    builder = words[0]
    status = (opts.get("--status") or "").strip().lower()
    if status not in ("approved", "revision"):
        raise UsageError(t("--verdict needs --status approved or --status revision."), 2)
    findings = [" ".join(f.split()) for f in opts.get("--finding") or [] if f.strip()]
    if status == "revision" and not findings:
        raise UsageError(t("A revision verdict needs at least one --finding."), 2)
    bus_dir = journal_bus(opts)
    reviewer = journal_name(opts)
    if reviewer == builder:
        raise UsageError(t("A worker cannot judge its own work."), 2)
    profile = checked_profile(opts.get("--profile"))
    binding = own_binding(bus_dir, reviewer)
    if (os.environ.get("AH01_WORKER") or "").strip():
        # Inside a worker only a reviewer judges: the role line of its bound task, for an old task without
        # one the reviewer name (cards.is_reviewer).
        own_task = cards.active_task_file(bus_dir, reviewer, bound_file=binding.get("task_file", ""))
        if not cards.is_reviewer(reviewer, cards.task_role(own_task) if own_task else ""):
            raise UsageError(t("Refused: {name} has no reviewer role in its task. Only a reviewer gives a verdict; "
                               "report with --report.", name=reviewer), 2)
    if not opts.get("--summary"):
        opts["--summary"] = (t("Approved: {builder}.", builder=builder) if status == "approved" else
                             t("Revision needed for {builder}: {count} finding(s).", builder=builder,
                               count=len(findings)))
    body = report_body(opts)
    if findings:
        heading = "## Befunde" if report_lang() == "de" else "## Findings"
        listed = "\n".join(f"B{i}. {f}" for i, f in enumerate(findings, 1))
        body = f"{heading}\n\n{listed}\n" + (f"\n{body}" if body else "")
    path = os.path.join(bus_dir, f"result-{reviewer}.md")
    deliver_fix = status == "revision" and bool(opts.get("--deliver"))
    fix_name = f"task-{builder}-fix-r1.md"
    fix_path = os.path.join(bus_dir, fix_name)
    # The run lock that --report holds while the builder writes its report: the builder's bound version,
    # its current report (an open question) and the decision on the fix are read and made in one step, so
    # a question the builder hands in meanwhile is never passed over.
    with runs.locked_run(bus_dir):
        builder_binding = own_binding(bus_dir, builder)
        stated_task = checked_task_ref(opts.get("--task"), builder_binding)
        profile = profile or own_profile(bus_dir, reviewer, binding)
        text, parsed = build_report(bus_dir, reviewer, status, opts, body, binding.get("task", ""), profile)
        try:
            rounds = events.revision_rounds(events.read_events(bus_dir), builder)
        except (OSError, ValueError) as exc:
            raise HostError(t("The run journal cannot be read: {error}", error=exc))
        out = {"ok": True, "file": path, "builder": builder, "status": status, "findings": findings,
               "round": rounds + 1}
        if dry_run():
            out["dry_run"] = True
            emit(opts.get("--json"), out, t("Dry run: nothing recorded."))
            return 0
        builder_file = cards.active_task_file(bus_dir, builder, bound_file=builder_binding.get("task_file", ""))
        fix_profile = cards.task_review_profile(builder_file) if builder_file else ""
        builder_asks = builder_open_questions(bus_dir, builder) if deliver_fix else False
        reasons, fix_rev, created, written = [], None, False, False
        try:
            # One exclusive step for every reviewer of the run: the builder's real bound version, the round,
            # the open questions, the reserved fix file and both events. A second concurrent verdict sees
            # round 2 here and escalates without a second fix.
            with events.transaction(bus_dir) as journal:
                records = journal.records
                rounds = events.revision_rounds(records, builder)
                bound = events.active_task(records, builder)
                if stated_task and bound and bound["task"] and not same_task_ref(stated_task, bound["task"]):
                    raise UsageError(t("--task {value} does not match the bound task {bound}. Nothing was "
                                       "written.", value=stated_task, bound=bound["task"]), 2)
                builder_task = stated_task or (bound["task"] if bound else builder_binding.get("task") or "")
                verdict_id = events._next_id(records, "V")
                written = write_atomic(path, text) is not False
                if deliver_fix:
                    if rounds:
                        reasons.append(t("review round {round}: only round 1 is delivered directly",
                                         round=rounds + 1))
                    if events._open_questions(records) or parsed["header"]["questions"] or builder_asks:
                        reasons.append(t("open questions"))
                    if not reasons:
                        fix_rev = 1 + max([protocol.parse_task_ref(e["task"])[1] or 0 for e in records
                                           if e["type"] == "task" and e["target"] == builder and e["task"]]
                                          + [builder_binding.get("rev") or 0])
                        try:
                            write_exclusive(fix_path, fix_task_text(builder, fix_rev, reviewer, verdict_id,
                                                                    findings, fix_profile, bus_dir, path))
                            created = True
                        except FileExistsError:
                            reasons.append(t("{file} already exists", file=fix_name))
                verdict = journal.append("verdict", actor=reviewer, target=builder, task=builder_task,
                                         event_id=verdict_id,
                                         data={"status": status, "findings": findings,
                                               "file": os.path.basename(path),
                                               "summary": parsed["header"]["summary"]})
                bound_fix = None
                if created:
                    bound_fix = journal.append("task", actor=reviewer, target=builder,
                                               task=f"{builder}@{fix_rev}",
                                               data={"task_file": fix_name, "rev": fix_rev, "attempt": 2,
                                                     "profile": fix_profile, "source": "verdict",
                                                     "verdict": verdict_id})
        except (OSError, ValueError) as exc:
            if created and not bound_fix_written(bus_dir, builder, fix_name):
                try:
                    os.unlink(fix_path)   # nothing bound: the reservation is given back
                except OSError:
                    pass
            out.update(ok=False, written=written, event_error=str(exc))
            emit(opts.get("--json"), out, t("{file} written, but the journal event failed: {error}", file=path,
                                             error=exc) if written else
                 t("Report not written, result-{name}.md stays as it is: {errors}", name=reviewer, errors=exc))
            return 1
    out.update(id=verdict["id"], round=rounds + 1)
    code = 0
    if deliver_fix:
        if reasons:
            out.update(delivered=False, escalate_to_conductor=True, reason="; ".join(reasons))
        else:
            note_binding(bus_dir, builder, fix_name, fix_rev)
            out.update(fix_task=fix_path, task=bound_fix["task"])
            start = "▶ Bearbeite {path}" if report_lang() == "de" else "▶ Work on {path}"
            sent = deliver(adapter, worker_context(adapter), bus_dir, builder, start.format(path=fix_path))
            out.update(sent, escalate_to_conductor=not sent["delivered"])
            if not sent["delivered"]:
                code = 3
        if out["escalate_to_conductor"]:
            print(t("{prog} --verdict: not delivered to {builder} ({reason}). The conductor decides the next step.",
                    prog=prog, builder=builder, reason=out.get("reason") or ""), file=sys.stderr)
    emit(opts.get("--json"), out, t("Verdict {id} on {builder}: {status}.", id=verdict["id"], builder=builder,
                                    status=status))
    return code


def builder_open_questions(bus_dir, builder):
    """True when the builder's current report holds an open question: a QUESTION status or a non-empty
    questions field in its head."""
    parsed = protocol.read_report(os.path.join(bus_dir, f"result-{builder}.md"))
    info = result_info(bus_dir, builder) or {}
    return bool(info.get("question") or (parsed and (parsed["status_key"] == "question"
                                                       or parsed["header"]["questions"])))


def bound_fix_written(bus_dir, builder, fix_name):
    """Whether the journal already binds fix_name to the builder (then the fix file must stay)."""
    try:
        bound = events.active_task(events.read_events(bus_dir), builder)
    except (OSError, ValueError):
        return False
    return bool(bound and bound["data"].get("task_file") == fix_name)


def cmd_events(prog, argv):
    """A compact view of the run journal: open questions, open confirmations and the latest events."""
    usage = t("Usage: {prog} --events [--since SEQ] [--open] [--json]", prog=prog)
    if argv[:1] in (["--help"], ["-h"]):
        print(usage)
        return 0
    opts, words = parse_options(argv, usage, flags=("--json", "--open"), valued=("--since", "--bus"))
    if words:
        raise UsageError(usage, 2)
    try:
        since = int(opts.get("--since") or 0)
    except ValueError:
        raise UsageError(t("--since expects a sequence number."), 2)
    bus_dir = journal_bus(opts, writing=False)
    try:
        records = events.read_events(bus_dir)
    except (OSError, ValueError) as exc:
        raise HostError(t("The run journal cannot be read: {error}", error=exc))
    out = {"bus_dir": bus_dir, "last_seq": records[-1]["seq"] if records else 0,
           "open_questions": [compact_event(e) for e in events._open_questions(records)],
           "pending_acks": [compact_event(e) for e in events._pending_acks(records)]}
    if not opts.get("--open"):
        newer = [e for e in records if e["seq"] > since]
        out["events"] = [compact_event(e) for e in newer[-EVENTS_SHOWN:]]
        out["events_total"] = len(newer)
    if opts.get("--json"):
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    def line(e):
        head = f"#{e['seq']} {e.get('type')} {e.get('actor', '')}"
        if e.get("target"):
            head += f" -> {e['target']}"
        for key in ("id", "task"):
            if e.get(key):
                head += f" {e[key]}"
        detail = next((e[k] for k in ("question", "answer", "text", "summary", "status", "task_file", "note")
                       if e.get(k)), "")
        return head + (f": {detail}" if detail else "")

    lines = [t("Journal up to #{seq}.", seq=out["last_seq"])]
    lines.append(t("Open questions: {count}", count=len(out["open_questions"])))
    lines += ["  " + line(e) for e in out["open_questions"]]
    lines.append(t("Open confirmations: {count}", count=len(out["pending_acks"])))
    lines += ["  " + line(e) for e in out["pending_acks"]]
    if "events" in out:
        lines.append(t("Latest events: {count} of {total}", count=len(out["events"]), total=out["events_total"]))
        lines += ["  " + line(e) for e in out["events"]]
    print("\n".join(lines))
    return 0


# The phase of a Codex assistant message that closes a turn. Codex's own schema calls it
# "final_answer"; "final" is accepted as well.
CODEX_FINAL_PHASES = ("final_answer", "final")


# Automatic prompts the launcher sends itself; they never count as the user's last question.
AUTO_PROMPTS = {prompt.lstrip("▶ ") for prompt in (*protocol.START_PROMPTS.values(), *protocol.SOLO_START_PROMPTS.values(),
                                                   *protocol.HANDOVER_PROMPTS.values(), "▶ Take over handover")}
QUESTION_LIMIT, ANSWER_LIMIT = 1000, 4000   # characters kept in last_exchange and late_messages
# The whole last answer of a predecessor when last_exchange holds only a clipped part of it (redacted).
HANDOVER_ANSWER_FILE = "handover-last-answer.md"


def _text(content):
    """Plain text of a message: a string, or the text blocks of a block list (no thinking or tool use)."""
    if isinstance(content, list):
        content = "\n".join(c.get("text") if isinstance(c, dict) else c for c in content
                            if isinstance(c, str) or (isinstance(c, dict) and c.get("type") in ("text", "output_text")
                                                      and isinstance(c.get("text"), str)))
    return content.strip() if isinstance(content, str) else ""


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _clipped(record, field, text, limit):
    """Sets record[field] to text redacted (redact_text_lines: private key blocks and secret lines, before
    the cut, so no cut leaves part of a key behind) and clipped to limit. A clipped text is marked:
    <field>_truncated: true and <field>_chars with the length of the whole original text; a redacted one
    <field>_redacted: true. A text that fits and holds no secret removes these marks."""
    shown, redacted = redact_text_lines(text)
    record[field] = _clip(shown, limit)
    if len(text) > limit:
        record.update({field + "_truncated": True, field + "_chars": len(text)})
    else:
        record.pop(field + "_truncated", None)
        record.pop(field + "_chars", None)
    if redacted:
        record[field + "_redacted"] = True
    else:
        record.pop(field + "_redacted", None)
    return record


def _redacted_content(content):
    """A user message as it is shown in late_messages: its text, or the text blocks of a block list,
    redacted line by line (redact_text_lines); other values redacted as a whole (redact_secrets)."""
    if isinstance(content, str):
        return redact_text_lines(content)
    if isinstance(content, list):
        items, flags = [], []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                text, flag = redact_text_lines(item["text"])
                item = dict(item, text=text)
            else:
                item, flag = redact_secrets(item)
            items.append(item)
            flags.append(flag)
        return items, any(flags)
    return redact_secrets(content)


USER_REQUEST = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S)


def _question(agent, content):
    """The user's own words. agy wraps them in <USER_REQUEST> next to metadata and settings."""
    text = _text(content)
    found = USER_REQUEST.search(text) if agent == "agy" else None
    return found.group(1).strip() if found else text


def transcript_scan(path, agent, since, full=None):
    """One pass over a session file: (late messages, errors, last exchange).

    A late message is a real user input since the handover. It is "answered" once a final answer with
    visible text follows it, and carries the latest such answer of its turn (clipped). The last exchange
    is the last real user turn of the whole file, without the launcher's own start and handover prompts
    (their answers never belong to an earlier question), with the latest final answer of that turn, or
    None if there is no such turn. A clipped question or answer is marked (question_truncated,
    answer_truncated with question_chars, answer_chars), never cut silently. Every text shown is redacted
    before the cut (_clipped, _redacted_content), so no output of the check holds a secret in plain. A given
    dict full receives the unclipped "question" and "answer" of the last exchange (not yet redacted;
    save_full_answer redacts them)."""
    late, errors, exchange = [], [], None
    # late messages without an answer, and those answered in the current turn
    waiting, answered_now = [], []
    automatic, seen = False, set()
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError()
            except ValueError:
                errors.append(t("Transcript line {number} is incomplete or invalid", number=number))
                continue
            kind = obj.get("type")
            payload = obj.get("payload") or {}
            message = obj.get("message") or {}
            user, final, content, reply = False, False, None, None
            if agent == "agy":
                user = kind == "USER_INPUT"
                content = reply = obj.get("content")
                final = kind == "PLANNER_RESPONSE" and bool(content) and not obj.get("tool_calls")
            elif agent == "codex" and isinstance(payload, dict):
                # The input is an event_msg: "user_message" in older Codex versions, an "item_completed"
                # UserMessage in current ones. response_item duplicates it as model input, with Codex's own
                # context (environment, instructions) in more user messages; it is never read as input.
                item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
                if kind == "event_msg" and payload.get("type") == "user_message":
                    user, content = True, payload.get("message")
                elif (kind == "event_msg" and payload.get("type") == "item_completed"
                      and item.get("type") == "UserMessage"):
                    user, content = True, _text(item.get("content"))
                if user:
                    key = (_text(content), obj.get("timestamp"))
                    user = key not in seen   # one input, however often the event is written
                    seen.add(key)
                reply = payload.get("content")
                final = (kind == "response_item" and payload.get("type") == "message"
                         and payload.get("role") == "assistant" and payload.get("phase") in CODEX_FINAL_PHASES)
            elif agent == "claude" and isinstance(message, dict) and not obj.get("isSidechain"):
                content = reply = message.get("content")
                user = (kind == "user" and message.get("role") == "user"
                        and not obj.get("isMeta") and not obj.get("isCompactSummary")
                        and (isinstance(content, str) or (isinstance(content, list) and content
                             and all(isinstance(c, dict) and c.get("type") != "tool_result" for c in content))))
                final = (kind == "assistant" and message.get("role") == "assistant"
                         and message.get("stop_reason") == "end_turn")
            answer = _text(reply) if final else ""
            if user:
                stamp = obj.get("timestamp", obj.get("created_at", obj.get("createdAt")))
                ts = _number(stamp) if isinstance(stamp, (int, float)) else timestamp(stamp)
                if ts is not None and ts > 10 ** 11:
                    ts /= 1000  # milliseconds
                if ts is None:
                    errors.append(t("User input without a timestamp in line {number}", number=number))
                question = protocol.strip_solo_card(_question(agent, content))
                automatic = not question or question.lstrip("▶ ") in AUTO_PROMPTS
                answered_now = []
                if automatic:
                    waiting = []     # an open question stays open: no later answer reaches it
                if ts is None or ts > since:
                    shown, redacted = _redacted_content(content)
                    late.append({"line": number, "timestamp": stamp, "text": shown, "answered": False,
                                 "answer": ""})
                    if redacted:
                        late[-1]["text_redacted"] = True
                    waiting.append(late[-1])
                if not automatic:
                    exchange = _clipped({}, "question", question, QUESTION_LIMIT)
                    exchange.update(answer="", answered=False)
                    if full is not None:
                        full.clear()
                        full.update(question=question, answer="")
            elif answer:     # a final answer without visible text (only thinking, blank) answers nothing
                for item in waiting + answered_now:
                    _clipped(item, "answer", answer, ANSWER_LIMIT)["answered"] = True
                answered_now, waiting = answered_now + waiting, []
                if exchange and not automatic:
                    _clipped(exchange, "answer", answer, ANSWER_LIMIT)["answered"] = True
                    if full is not None:
                        full["answer"] = answer
    return late, errors, exchange


def transcript_messages(path, agent, since):
    """The late messages and errors of transcript_scan: real user inputs since the handover, plus proven
    final answers. Errors block the closing."""
    return transcript_scan(path, agent, since)[:2]


def journal_snapshot(bus_dir):
    """events.handover_snapshot for the workers of the run, or None without a readable journal."""
    if not bus_dir or not os.path.isfile(events.events_path(bus_dir)):
        return None
    try:
        return events.handover_snapshot(bus_dir, workers=set(running_workers(bus_dir)) or None)
    except (OSError, ValueError):
        return None


HANDOVER_REDACTED = "[redacted: possible secret; check pane/transcript manually]"


def redact_secrets(value):
    """(copy, redacted): every text in value (nested in dicts and lists) that looks like a secret replaced by
    HANDOVER_REDACTED. A file that stays in the archive never holds such a text in plain."""
    from .memory_model import find_secret
    if isinstance(value, str):
        return (HANDOVER_REDACTED, True) if find_secret(value) else (value, False)
    if isinstance(value, dict):
        pairs = [(key, redact_secrets(item)) for key, item in value.items()]
        return {key: item for key, (item, _) in pairs}, any(flag for _, (_, flag) in pairs)
    if isinstance(value, (list, tuple)):
        pairs = [redact_secrets(item) for item in value]
        return [item for item, _ in pairs], any(flag for _, flag in pairs)
    return value, False


def redact_text_lines(text):
    """(text, redacted): text with every private key block and every line that looks like a secret replaced
    by HANDOVER_REDACTED; the other lines stay as they are."""
    lines = text.split("\n")
    kept = redact_pem_blocks(lines)
    kept, redacted = redact_secrets(kept)
    return "\n".join(kept), redacted or kept != lines


def save_full_answer(bus, exchange, full):
    """Writes the whole last exchange (redacted line by line) to .runtime/handover-last-answer.md when
    last_exchange holds only a clipped answer, and records the file as exchange["answer_file"]. A dry run,
    an archived run or a failed write leave the file out (answer_file_error names a failed write); the
    check itself never fails here. The path, or None."""
    if not (bus and exchange and exchange.get("answer_truncated") and full.get("answer")) or not run_open(bus):
        return None
    question, _ = redact_text_lines(full.get("question") or "")
    answer, _ = redact_text_lines(full["answer"])
    text = "# %s\n\n## %s\n\n%s\n\n## %s\n\n%s\n" % (
        t("Last answer of the previous conductor"), t("Question"), question, t("Answer"), answer)
    path = os.path.abspath(runtime(bus, HANDOVER_ANSWER_FILE))
    try:
        if os.path.isfile(path) and not os.path.islink(path):
            with open(path, encoding="utf-8", errors="replace") as handle:
                same = handle.read(len(text) + 1) == text
        else:
            same = False
        if not same and not write_atomic(path, text):
            return None
    except OSError as exc:
        exchange["answer_file_error"] = str(exc)
        return None
    exchange["answer_file"] = path
    return path


def truncation_note(exchange, transcript):
    """The takeover note for a clipped last answer: where the whole answer is, or ""."""
    if not exchange or not exchange.get("answer_truncated"):
        return ""
    where = exchange.get("answer_file") or transcript or "-"
    return t("The last answer of the previous conductor is cut to {limit} of {chars} characters in "
             "last_exchange: read it in full in {file} before you answer.", limit=ANSWER_LIMIT,
             chars=exchange.get("answer_chars"), file=where)


def refresh_handover_state(bus, block, out):
    """Brings last_exchange and late_messages of an existing handover-state.json of this predecessor up to
    date (redacted, atomically), so no old interim answer stays in it. Only a real run that is open, only a
    regular file of the same old block, only when something changed. A read or write error is ignored: the
    check never fails here. True when the file was rewritten."""
    if dry_run() or not block or not run_open(bus):
        return False
    if out.get("last_exchange") is None and not out.get("late_messages"):
        return False
    path = os.path.join(bus, protocol.HANDOVER_STATE_FILE)
    try:
        fd = _platform.open_file(path, os.O_RDONLY)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return False
            state = json.loads(source.read(REPORT_MAX_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(state, dict) or state.get("old_block_id") != block:
        return False
    fresh = dict(state)
    if out.get("last_exchange") is not None:
        fresh["last_exchange"] = out["last_exchange"]
    if out.get("late_messages"):
        fresh["late_messages"] = out["late_messages"]
    fresh, redacted = redact_secrets(fresh)
    # transcript_scan redacts before the cut and marks it (<field>_redacted): that counts as well.
    shown = [out.get("last_exchange") or {}] + list(out.get("late_messages") or [])
    if redacted or any(key.endswith("_redacted") and value for item in shown for key, value in item.items()):
        fresh["secrets_redacted"] = True
    if fresh == state:
        return False
    fresh["refreshed_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    try:
        return write_atomic(path, json.dumps(fresh, ensure_ascii=False, indent=2)) is not False
    except OSError:
        return False


def write_handover_state(adapter, ctx, previous, handover):
    """handover-state.json for the successor: the journal snapshot with the last exchange, unsent input and
    late messages of the conductor that hands over, written atomically, plus a handover event."""
    bus_dir = ctx["bus_dir"]
    if not journal_open(bus_dir):
        return None
    check = handover_check(adapter, ctx, previous)
    state = {"version": 1, "written_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
             "old_block_id": ctx.get("block_id"), "handover_file": handover, "journal": check.get("journal"),
             "last_exchange": check.get("last_exchange"), "pending_input": check.get("pending_input") or [],
             "late_messages": check.get("late_messages") or []}
    state, redacted = redact_secrets(state)
    if redacted:
        state["secrets_redacted"] = True
    path = os.path.join(bus_dir, protocol.HANDOVER_STATE_FILE)
    try:
        write_atomic(path, json.dumps(state, ensure_ascii=False, indent=2))
    except OSError as exc:
        print(t("Warning: {file} not written: {error}", file=path, error=exc), file=sys.stderr)
        return None
    record_event(bus_dir, "handover", actor="conductor", data={
        "file": protocol.HANDOVER_STATE_FILE, "handover_file": os.path.basename(handover),
        "last_seq": (state["journal"] or {}).get("last_seq", 0)})
    return path


def predecessor_gone(adapter, ctx, block):
    """True only when Rex proves that the old conductor block no longer exists (closed by hand or by an
    earlier --close). A failed or unclear query, the own block and a host without the check give False:
    a short Rex hiccup never counts as closed."""
    own = ctx.get("block_id")
    check = getattr(adapter, "block_gone", None)
    if not check or not own or not block or block == own:
        return False
    try:
        return check(own, block) is True
    except HostError:
        return False


def handover_caller(ctx):
    """Who asks to clean up the predecessor record (runs.previous_conductor_denial decides)."""
    return {"block_id": ctx.get("block_id"), "session_id": ctx.get("session_id"),
            "worker": bool((os.environ.get("AH01_WORKER") or "").strip())}


def handover_check(adapter, ctx, previous=None):
    """Whether the previous conductor may be closed: it has stopped working, has no unsent input in its
    composer, and every user message that arrived after the handover file was written got an answer.

    old_block_open is true only when Rex answered for the old block (it provably still exists). When the
    check finds an error (the block does not answer, an old record without transcript) and Rex proves the
    block is gone, the answer says already_closed: true. The late messages and the last exchange read from
    the transcript stay in the answer (needs_takeover, takeover_note): a window closed by hand never loses
    a late user instruction. The check itself removes nothing; the callers settle the record
    (settle_closed_predecessor, cmd_handover_check after delivering the answer). A failed Rex query keeps
    everything."""
    bus = ctx.get("bus_dir")
    previous = previous or (load_state(runtime(bus, "previous-conductor.json")) if bus else {})
    block = previous.get("conductor_block_id")
    out = {"old_block_id": block, "working": None, "pending_input": [], "late_messages": [],
           "last_exchange": None, "ready_to_close": False, "already_closed": False, "old_block_open": False,
           "errors": [], "needs_takeover": False, "takeover_note": "", "transcript_unread": False,
           "journal": journal_snapshot(bus)}
    if not block:
        out["errors"].append(t("No stored predecessor for this run"))
        return out
    old_ctx = dict(ctx, session_id=previous.get("session_id") or ctx.get("session_id"))
    block_errors = []   # errors of the block query; the transcript errors follow in out["errors"]
    try:
        state = adapter.handover_state(old_ctx, block)
        out["working"] = state.get("status") == "working" or bool(state.get("working_visible"))
        out["pending_input"] = state.get("pending_input") or []
        if state.get("error") or state.get("status") not in ("idle", "done", "working"):
            block_errors.append(state.get("error") or t("Predecessor is not safely idle or done"))
        else:
            out["old_block_open"] = True
    except (HostError, AttributeError) as exc:
        block_errors.append(str(exc))
    out["errors"].extend(block_errors)
    key = runs.ctx_key("conductor", "", block)
    entry = runs.read_ctx(bus, key) or previous.get("context") or {}
    if entry.get("block_id") != block:
        entry = {}
    stored = previous.get("context") or {}
    if stored.get("session_id") and stored.get("session_id") != entry.get("session_id"):
        out["errors"].append(t("The predecessor block now belongs to a different session"))
    path = entry.get("rollout_path") or entry.get("transcript_path")
    since = _number(previous.get("handover_mtime"))
    file_gone = False   # the stored session file no longer exists: there is nothing left to deliver
    if not path or since is None:
        out["errors"].append(t("Session file or handover time is missing"))
    else:
        full = {}
        try:
            out["late_messages"], errors, out["last_exchange"] = transcript_scan(path, entry.get("agent"), since,
                                                                                 full=full)
            out["errors"].extend(errors)
            if entry.get("agent") not in VALID_AGENTS:
                out["errors"].append(t("Unknown transcript format"))
        except (OSError, UnicodeError) as exc:
            # A missing file counts like an old record without transcript, unless late messages of this
            # record were already reported (closed_at): then it may come back and stays a read error.
            file_gone = isinstance(exc, FileNotFoundError) and not previous.get("closed_at")
            out["errors"].append(t("Session file not readable: {error}", error=exc))
        # A clipped last answer stays whole for the successor, also after the old window is closed.
        save_full_answer(bus, out["last_exchange"], full)
        refresh_handover_state(bus, block, out)
    clipped = truncation_note(out["last_exchange"], path)
    if out["errors"] and predecessor_gone(adapter, ctx, block):
        # Only a check that found something wrong asks Rex: an old record (no transcript, no handover time)
        # of a block closed long ago counts just like a block that stopped answering. Closed is only the
        # window: late_messages and last_exchange from the transcript stay for the successor.
        transcript_errors = out["errors"][len(block_errors):]
        out.update(working=None, pending_input=[], already_closed=True, old_block_open=False,
                   errors=[t("The previous conductor block no longer exists: nothing left to close")]
                   + transcript_errors)
        # A stored transcript that could not be read completely (read error, invalid lines, unknown format,
        # another session) is no proof that nothing waits: the record stays for a later check.
        out["transcript_unread"] = bool(path and since is not None
                                        and len(transcript_errors) > (1 if file_gone else 0))
        out["needs_takeover"] = bool(out["late_messages"])
        notes = []
        if out["needs_takeover"]:
            notes.append(t("The previous conductor block is already closed: take over all input "
                           "received after handover.md was written: late_messages (including "
                           "answered messages). Record new user decisions in decisions.md."))
        if out["transcript_unread"]:
            notes.append(t("The session file of the previous conductor could not be read completely: "
                           "late messages may be missing. Run --handover-check again later; the "
                           "record stays until then."))
        out["takeover_note"] = " ".join(notes + [clipped] if clipped else notes)
        return out
    out["needs_takeover"] = bool(out["late_messages"] or out["pending_input"])
    notes = []
    if out["needs_takeover"]:
        notes.append(t("Before closing, take over all input received after handover.md was written: "
                       "late_messages (including answered messages) and pending_input. "
                       "Record new user decisions in decisions.md."))
    if clipped:
        notes.append(clipped)
    out["takeover_note"] = " ".join(notes)
    out["ready_to_close"] = (out["working"] is False and not out["pending_input"] and not out["errors"]
                             and not any(not m["answered"] for m in out["late_messages"]))
    return out


def settle_closed_predecessor(ctx, previous, check):
    """After a check that found the old block closed by hand (already_closed): without late messages the
    record is removed; with late messages it is only marked closed (closed_at), so nothing reminds of the
    window any more while --handover-check still delivers them. Under the run lock and only for the
    successor (runs.previous_conductor_denial). A stored transcript that could not be read completely
    (transcript_unread) only marks the record too: it stays until a check delivers the whole answer.
    "cleared", "marked" or None when nothing changed."""
    if not check.get("already_closed"):
        return None
    bus, block, caller = ctx.get("bus_dir"), previous.get("conductor_block_id"), handover_caller(ctx)
    if check.get("needs_takeover") or check.get("transcript_unread"):
        return "marked" if runs.mark_previous_conductor_closed(bus, block, caller, expected=previous) else None
    return "cleared" if runs.clear_previous_conductor(bus, block, caller, expected=previous) else None


def cmd_handover_check(adapter, prog, argv):
    if argv not in ([], ["--json"]):
        raise UsageError(t("Usage: {prog} --handover-check [--json]", prog=prog), 2)
    ctx = adapter.context(fresh=True)
    bus = ctx.get("bus_dir")
    previous = load_state(runtime(bus, "previous-conductor.json")) if bus else {}
    out = handover_check(adapter, ctx, previous)  # the predecessor is read from the run first
    if "--json" in argv:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("ready_to_close: %s | working: %s" % (str(out["ready_to_close"]).lower(), out["working"]))
        if out["already_closed"]:
            print("already_closed: true")
        print("needs_takeover: " + str(out["needs_takeover"]).lower())
        if out["takeover_note"]:
            print("takeover_note: " + out["takeover_note"])
        for key in ("pending_input", "late_messages", "last_exchange", "errors"):
            if out[key] is not None:
                print("%s: %s" % (key, json.dumps(out[key], ensure_ascii=False)))
    if out["already_closed"]:
        sys.stdout.flush()
        if out["transcript_unread"]:
            # Not delivered: the transcript could not be read completely. The record stays (marked closed,
            # nothing reminds of the window) for the next check.
            settle_closed_predecessor(ctx, previous, out)
            return 1
        # Delivered: the late messages are in this answer, the record of the closed block can go.
        runs.clear_previous_conductor(bus, previous.get("conductor_block_id"), handover_caller(ctx),
                                      expected=previous)
    # A block that is already gone blocks nothing: there is nothing left to wait for or to close.
    return 0 if out["ready_to_close"] or out["already_closed"] else 1


def cmd_close(adapter, prog, argv):
    """Closes workers of this run or the recorded predecessor and reports only real success.

    The worktree of a closed worktree worker stays unless --remove-worktree is given; its state is
    reported under "worktrees" either way, so it is not forgotten."""
    force = "--force" in argv
    remove_tree = "--remove-worktree" in argv
    argv = [a for a in argv if a not in ("--force", "--remove-worktree")]
    if not argv:
        raise UsageError(t("Usage: {prog} --close <name|{target_id}...> [--remove-worktree] [--force]", prog=prog,
                           target_id=adapter.TARGET_ID), 2)
    ctx = adapter.context(fresh=True)
    manifest = checked_manifest(ctx.get("bus_dir")) or {}
    solo = manifest.get("mode") == "solo"
    if not solo:
        require_team(ctx.get("bus_dir"), getattr(adapter, "env", None))
        workers = adapter.list_workers(ctx)
        live = adapter.live_ids(ctx)
        require_team(ctx["bus_dir"])  # the query can correct the run after a tab move
    bus_dir = ctx["bus_dir"]
    previous = load_state(runtime(bus_dir, "previous-conductor.json")) if bus_dir else {}
    if solo and (remove_tree or argv != [previous.get("conductor_block_id")]
                 or ctx.get("block_id") != manifest.get("conductor_block_id") or argv[0] == ctx.get("block_id")):
        raise UsageError(t("Error: AH01 Solo can only close its previous block."))
    reg = {} if solo else registry_load(bus_dir)
    closed, already, failed, takeover = [], [], [], []
    for target in argv:
        if previous.get("conductor_block_id") and target == previous.get("conductor_block_id"):
            if target == ctx.get("block_id") or (previous.get("session_id") and
                                                 previous["session_id"] != ctx.get("session_id")):
                failed.append({"target": target,
                               "error": t("the own conductor block or a different session is protected")})
                continue
            try:
                reason = adapter.protection_reason(ctx, target, previous_conductor=True)
            except HostError as exc:
                reason = str(exc)
            if reason:
                failed.append({"target": target, "error": reason})
                continue
            check = handover_check(adapter, ctx, previous)
            if check.get("already_closed"):
                already.append(target)   # closed by hand: no error
                if (settle_closed_predecessor(ctx, previous, check) != "cleared"
                        and (check["needs_takeover"] or check["transcript_unread"])):
                    # Late user input waits for the successor: the record stays (marked closed) until
                    # --handover-check delivers it.
                    takeover.append({"target": target, "late_messages": check["late_messages"],
                                     "last_exchange": check["last_exchange"],
                                     "takeover_note": check["takeover_note"],
                                     "hint": t("Run `{prog} --handover-check --json` and take over the late "
                                               "messages.", prog=prog)})
                continue
            if (solo or previous.get("source_mode") == "solo" or not force) and not check["ready_to_close"]:
                failed.append({"target": target, "error": t("handover still open; run --handover-check"),
                               "handover_check": check})
                continue
            if dry_run():
                failed.append({"target": target, "error": t("dry run: nothing closed")})
                continue
            try:
                adapter.close(ctx, target)
                closed.append(target)
                # Nothing reminds of a closed block; a newer handover written meanwhile stays.
                runs.clear_previous_conductor(bus_dir, target, handover_caller(ctx), expected=previous)
            except HostError as exc:
                failed.append({"target": target, "error": str(exc)})
            continue
        worker = find_worker(target, workers)
        block = None
        if worker:
            if belongs_to_run(worker, reg, bus_dir):
                block = worker["block_id"]
            else:
                failed.append({"target": target, "error": t("not provably part of this run (not in "
                                                            "workers.json, no task-/result-<name>.md in the bus)")})
                continue
        else:
            block = next((b for b, e in reg.items()
                          if target == b or (isinstance(e, dict) and target == e.get("name"))), None)
            if block is None:
                failed.append({"target": target, "error": t("not a worker of this run")})
                continue
            if block not in live:
                already.append(block)
                continue
        # Live check of the target block, no matter whether it was found through the list or the registry:
        # a registry entry never allows closing the board or the conductor.
        try:
            reason = adapter.protection_reason(ctx, block)
        except HostError as exc:
            reason = t("protection check failed: {error}", error=exc)
        if reason:
            failed.append({"target": target, "block_id": block, "error": reason})
            continue
        if dry_run():
            failed.append({"target": target, "error": t("dry run: nothing closed")})
            continue
        try:
            adapter.close(ctx, block)
            closed.append(block)
        except HostError as exc:
            failed.append({"target": target, "block_id": block, "error": str(exc)})
    if solo:
        return close_result(bus_dir, closed, already, failed, takeover=takeover)
    gone = set(closed) | set(already)
    for block in [b for b in closed + already if b in gone]:
        name = (reg.get(block) or {}).get("name") or (find_worker(block, workers) or {}).get("name") or ""
        if name:
            record_event(bus_dir, "close", actor="conductor", target=name,
                         data={"block_id": block, "already": block in already})
    if gone & set(reg):
        registry_update(bus_dir, lambda r: [r.pop(b, None) for b in gone])
    try:
        # Strict when a worktree may be removed: never without the lock.
        with spawn_lock(bus_dir, strict=bool(remove_tree and closed_worktree_blocks(reg, gone))):
            # After closing and under the run lock: the live workers are looked at fresh, and no spawn can
            # start a worker in a worktree between that look and its removal.
            trees = close_worktrees(adapter, ctx, bus_dir, reg, gone, remove_tree, force)
    except RunLockError as exc:
        trees = [{"name": "worktrees", "status": "failed", "reason": str(exc)}]
    for item in trees:
        if item.get("status") in ("refused", "failed"):
            failed.append({"target": item["name"], "error": t("worktree kept: {reason}", reason=item["reason"])})
    return close_result(bus_dir, closed, already, failed, trees, takeover)


def close_result(bus_dir, closed, already, failed, trees=None, takeover=None):
    for item in failed:
        print(t("Error: --close {target}: {error}", target=item["target"], error=item["error"]), file=sys.stderr)
    out = {"ok": not failed, "closed": closed, "already_closed": already, "failed": failed}
    if takeover:
        out["handover_takeover"] = takeover
    if trees:
        out["worktrees"] = trees
    if closed:
        runs.record_activity(bus_dir)
    print(json.dumps(out, ensure_ascii=False))
    return 1 if failed else 0


def closed_worktree_blocks(reg, gone):
    """[(block, entry)] of the closed blocks whose own entry in workers.json names a worktree."""
    return [(block, entry) for block, entry in reg.items()
            if block in gone and isinstance(entry, dict) and isinstance(entry.get("worktree"), dict)]


def close_worktrees(adapter, ctx, bus_dir, reg, gone, remove, force):
    """The worktrees of the workers that --close just closed: removed with --remove-worktree (same hard
    checks as --worktree remove), otherwise only reported with their state. Read only without remove.

    A closed block belongs to a worktree only through its own entry in workers.json: the worktree object
    the spawn noted there must name the same path and branch as the run's note. A later worker that merely
    reuses the name of a closed worktree worker never takes that worktree with it. The caller holds the
    run lock; the live workers are asked here, fresh. With `remove` an unreadable worktrees.json is a
    failed result (the removal that was asked for did not happen), never an empty one."""
    from . import worktree as wt
    if not bus_dir:
        return []
    linked = closed_worktree_blocks(reg, gone)
    if not linked:
        return []
    try:
        noted = wt.load(bus_dir, strict=remove)
    except wt.WorktreeError as exc:
        return [{"name": wt.REGISTRY, "status": "failed", "reason": str(exc)}]
    names = []
    for block, entry in linked:
        rec = noted.get(entry.get("name"))
        tree = entry["worktree"]
        if rec and tree.get("path") == rec.get("path") and tree.get("branch") == rec.get("branch"):
            names.append(entry["name"])
    if not names:
        return []
    active, error = worktree_activity(adapter, ctx, bus_dir, exclude=gone)
    if active is None:
        print(t("Warning: live workers unknown ({error}); nothing is removed.", error=error), file=sys.stderr)
    out = []
    for name in dict.fromkeys(names):
        if remove:
            out.append(wt.remove(bus_dir, name, force=force, active=active))
            continue
        state = wt.status_of(noted[name], active=None if active is None else name in active,
                             work=wt.checked_roots(bus_dir))
        out.append({"name": name, "status": "kept", "path": state["path"], "branch": state["branch"],
                    "dirty": state["dirty"], "unmerged": state["unmerged"], "commits_ahead": state["commits_ahead"],
                    "note": t("worktree kept; remove it with `ah01 --worktree remove {name}`", name=name)})
    return out


def cmd_worktree(adapter, prog, argv):
    """`--worktree list|check|remove|prune`: the worktrees of this run, see worktree.main. remove and prune run
    under the run lock and look at the live workers only there."""
    from . import worktree as wt
    ctx = worker_context(adapter)
    try:
        first = [adapter.live_ids(ctx), None]
    except HostError as exc:
        first = [None, str(exc)]
    bus_dir = ctx.get("bus_dir")  # read after the query: it may have corrected the run after a tab move
    require_team(bus_dir)
    if not bus_dir:
        raise HostError(t("There is no run for this window (no BUS_DIR, no binding in bindings/). Start "
                          "`{prog}` as conductor first or pass the bus through the environment.", prog=prog))

    def activity():
        if first[1] is not None:
            active, error = None, first[1]
        else:
            active, error = worktree_activity(adapter, ctx, bus_dir)
        first[1] = None   # a later call (under the lock) asks again
        if active is None:
            print(t("Warning: live workers unknown ({error}); nothing is removed.", error=error), file=sys.stderr)
        return active

    return wt.main(argv, bus_dir, activity, prog, lock=lambda: wt.run_lock(bus_dir))


def _successor_kind(kind):
    # Pi first, with its own message (it only works as a worker); then only the agents that can conduct.
    require_conductor_agent(kind, 2)
    if kind not in agents.CONDUCTOR_AGENTS:
        raise UsageError(t("Invalid agent {agent!r} (allowed: agy, claude, codex).", agent=kind), 2)
    require_enabled(kind, 2)
    return kind


def team_conductor():
    cfg = config.load()
    preferred = config.default_conductor(cfg)
    for kind in dict.fromkeys((preferred, *agents.RECOMMENDED_CONDUCTORS)):
        if kind in agents.RECOMMENDED_CONDUCTORS and cfg.is_enabled(kind) and agents.find_agent_binary(kind):
            return kind
    return "codex"


def check_team_request(bus, entry):
    decisions = os.path.join(bus, protocol.DECISIONS_FILE)
    try:
        recorded = False
        if stat.S_ISREG(os.lstat(decisions).st_mode):
            with open(decisions, encoding="utf-8") as handle:
                recorded = any(line.strip() for line in handle)
    except (OSError, UnicodeError):
        recorded = False
    if not recorded:
        raise UsageError(t("Error: record the user's request to switch to a team in decisions.md first."))
    path = entry.get("rollout_path") or entry.get("transcript_path")
    if path:
        try:
            _, _, exchange = transcript_scan(path, entry.get("agent"), time.time())
        except (OSError, UnicodeError):
            return  # some clients have no readable transcript
        if exchange is None:
            raise UsageError(t("Error: switching to a team requires a user message after the start prompt."))


def split_solo_successor(adapter, ctx, manifest, options):
    """Keep the run lock across Rex's split. A fast child waits for its exact block id before claiming."""
    bus, block = ctx["bus_dir"], ctx.get("block_id")
    path = runtime(bus, "previous-conductor.json")
    with runs.locked_run(bus) as locked:
        current = checked_manifest(bus) if locked else None
        if (not current or current.get("mode") != "solo" or not block
                or current.get("conductor_block_id") != block
                or current.get("conductor_pid") != manifest.get("conductor_pid")
                or not runs.pid_alive(current.get("conductor_pid"))):
            raise UsageError(t("Error: only the active AH01 Solo block may start its successor."))
        entry = runs.read_ctx(bus, runs.ctx_key("solo", "", block)) or {}
        if ctx["mode"] == "team":
            check_team_request(bus, entry)
        if options["dry"]:
            return adapter.successor(ctx, **options)
        require_installed(options["kind"])
        previous = predecessor(ctx, options["handover_file"], entry)
        previous.update(source_mode="solo", target_mode=ctx["mode"], target_agent=options["kind"],
                        conductor_pid=current["conductor_pid"])
        saved = load_state(path)
        write_atomic(path, json.dumps(previous, ensure_ascii=False))
        try:
            result = adapter.successor(ctx, **options)
            target = result.get("block_id") if isinstance(result, dict) else None
            if not isinstance(target, str) or not target or target == block:
                raise HostError(t("rex split for the successor returned no block id."))
            previous["target_block_id"] = target
            write_atomic(path, json.dumps(previous, ensure_ascii=False))
            return result
        except BaseException:
            if saved:
                write_atomic(path, json.dumps(saved, ensure_ascii=False))
            else:
                os.unlink(path)
            raise


def predecessor(ctx, handover, entry):
    try:
        st = os.stat(handover)
    except OSError as exc:
        raise HostError(t("Handover file not readable: {error}", error=exc))
    return {"conductor_block_id": ctx.get("block_id"), "session_id": ctx.get("session_id"),
            "handover_file": os.path.abspath(handover), "handover_mtime": st.st_mtime,
            "handover_mtime_ns": st.st_mtime_ns, "context": entry}


def successor_settings(kind, current_kind, model, effort, explicit_effort, env_agent, manifest_agent, manifest,
                       entry, cfg=None, bus_dir=None):
    """(model, effort, model source, effort source) of a successor. Explicit --model and --effort win.
    Otherwise, for the same client as the current conductor, in this order:
      1. "transcript": what the predecessor really ran last (session_model_state), a model switched by
         hand during the session included,
      2. "environment": AH01_MODEL and AH01_EFFORT, when AH01_AGENT names this client,
      3. "manifest": model and effort of the run, when its agent is this client,
    and for every client last
      4. "config": [conductor_models] and [conductor_efforts].
    An effort of 2. or 3. is skipped when that source names another model than the one the predecessor
    ran: it belonged to that model. An agy model that already ends in its level (gemini-4-neon-xhigh)
    takes no effort that was not given explicitly. A source is None when nothing was found."""
    cfg = config.load() if cfg is None else cfg
    model = model.strip() if isinstance(model, str) and model.strip() else None
    model_source = "option" if model else None
    effort_source = "option" if explicit_effort else None
    live = (None, None)
    sources = []
    if kind == current_kind:
        live = session_model_state(entry, kind, bus_dir)
        sources.append(("transcript", live[0], live[1]))
        if env_agent == kind:
            sources.append(("environment", os.environ.get("AH01_MODEL"), os.environ.get("AH01_EFFORT")))
        if manifest_agent == kind:
            sources.append(("manifest", manifest.get("model"), manifest.get("effort")))
    sources.append(("config", cfg.conductor_model(kind), cfg.conductor_effort(kind)))
    for name, source_model, _ in sources:
        if model is None and isinstance(source_model, str) and source_model.strip():
            model, model_source = source_model.strip(), name
    if explicit_effort or (kind == "agy" and agy_full_slug(model)):
        return model, effort, model_source, effort_source
    for name, source_model, source_effort in sources:
        if effort is not None:
            break
        if name in ("environment", "manifest") and live[0] and isinstance(source_model, str) and \
                source_model.strip() and not agents.model_matches(kind, source_model, live[0]):
            continue
        value = source_effort.strip().lower() if isinstance(source_effort, str) else ""
        if value in EFFORTS:
            effort, effort_source = value, name
    return model, effort, model_source, effort_source


def cmd_successor(adapter, prog, argv):
    """Opens the successor block with focus and starts the launcher there with --handover."""
    kind, handover, model, effort, i = None, "", None, None, 0
    team = False
    while i < len(argv):
        a = argv[i]
        if a == "--team":
            team, i = True, i + 1
        elif is_option(a, "--kind", "--agent"):
            value, i = option_value(argv, i, a.split("=", 1)[0])
            kind = value.lower()
        elif a in ("--agy", "--claude", "--codex", "--pi"):
            kind, i = a[2:], i + 1
        elif is_option(a, "--handover", "--handoff"):
            handover, i = option_value(argv, i, a.split("=", 1)[0])
        elif is_option(a, "--model"):
            model, i = option_value(argv, i, "--model")
        elif is_option(a, "--effort"):
            effort, i = option_value(argv, i, "--effort")
        else:
            raise UsageError(t("Unknown option for --successor: {option}", option=a), 2)
    if kind is not None:
        _successor_kind(kind)
    explicit_effort = effort is not None
    effort = normalize_effort(effort)
    # Asked fresh, like at the start of an agent: after the tab moved to another session the inherited
    # REX_SESSION and REX_WINDOW_ID are out of date, and the split of the successor and the run of
    # the window (its binding) have to be the ones of the place the conductor is in today.
    ctx = adapter.context(fresh=True)
    if team and not ctx.get("bus_dir"):
        raise UsageError(t("Error: --team is only available with --successor in AH01 Solo."))
    if not ctx.get("window_id"):
        raise HostError(adapter.no_context())
    if not ctx.get("bus_dir"):
        raise HostError(t("There is no run for this window that a successor could take over."))
    manifest = checked_manifest(ctx["bus_dir"]) or {}
    solo = manifest.get("mode") == "solo"
    if not solo and (team or os.environ.get("AH01_SOLO") == "1"):
        raise UsageError(t("Error: --team is only available with --successor in AH01 Solo."))
    env_agent = (os.environ.get("AH01_AGENT") or "").strip().lower()
    manifest_agent = str(manifest.get("agent") or "").strip().lower()
    current_kind = env_agent if env_agent in agents.CONDUCTOR_AGENTS else None
    if (solo or current_kind is None) and manifest_agent in agents.CONDUCTOR_AGENTS:
        current_kind = manifest_agent
    if team and kind is None and current_kind == "codex":
        kind = _successor_kind(team_conductor())
    if kind is None:
        kind = _successor_kind(current_kind or config.default_conductor())

    # The context entry of the current conductor names its transcript: read before model and effort are
    # fixed, also in a dry run (it only reads).
    block = manifest.get("conductor_block_id") or ctx.get("block_id")
    entry = runs.read_ctx(ctx["bus_dir"], runs.ctx_key("conductor", "", block)) if block else None
    model, effort, model_source, effort_source = successor_settings(
        kind, current_kind, model, effort, explicit_effort, env_agent, manifest_agent, manifest, entry,
        bus_dir=ctx["bus_dir"])
    require_model_allowed(kind, model, effort, bus_dir=ctx["bus_dir"])

    handover = handover or os.path.join(ctx["bus_dir"], protocol.HANDOVER_FILE)
    options = dict(kind=kind, handover_file=handover, launcher=launcher_path(), model=model,
                   effort=effort, cwd=os.getcwd(), dry=dry_run())
    if solo:
        res = split_solo_successor(adapter, dict(ctx, mode="team" if team else "solo"), manifest, options)
    else:
        if not dry_run():
            require_installed(kind)
            if block != ctx.get("block_id"):
                raise HostError(t("Only the current conductor may start a successor."))
            previous = predecessor(ctx, handover, entry)
            if not runs.write_previous_conductor(ctx["bus_dir"], previous):   # under the run lock, see runs.py
                # Without the run lock no record is swapped and no successor starts.
                raise HostError(t("The run lock could not be taken: the handover was not recorded and no "
                                  "successor was started."))
            write_handover_state(adapter, ctx, previous, handover)
        res = adapter.successor(ctx, **options)
    out = dict(res, old_block_id=ctx.get("block_id"), agent=kind, handover_file=handover, model=model,
               effort=effort, model_source=model_source, effort_source=effort_source)
    if not dry_run():
        runs.record_activity(ctx["bus_dir"])
    print(json.dumps({"result": out}, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# PTY start
# ---------------------------------------------------------------------------

ESC = b"\x1b"
CSI = ESC + b"["
# After the agent: full scroll region, no origin mode, plain text, line wrap, visible cursor, no mouse
# reports and no bracketed paste.
TERMINAL_RESET = (
    ESC + b"7" + CSI + b"r" + ESC + b"8" + CSI + b"?6l"
    + CSI + b"0m" + CSI + b"?7h" + CSI + b"?25h"
    + CSI + b"?1000l" + CSI + b"?1002l" + CSI + b"?1003l"
    + CSI + b"?1006l" + CSI + b"?2004l"
)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        try:
            count = os.write(fd, view)
            view = view[count:]
        except InterruptedError:
            continue


def open_tty():
    for fd in (0, 1, 2):
        try:
            if os.isatty(fd):
                return os.open(os.ttyname(fd), os.O_RDWR)
        except OSError:
            pass
    return os.open("/dev/tty", os.O_RDWR)


def run_pty(initial_prompt, child_argv=None, status=None, kind=None, prog="ah01", model=None, effort=None):
    """Runs the agent directly on the native TTY, without a scroll region and without a second PTY. Windows
    has no fork and no termios: see run_agent_windows.

    status is the status collector of the conductor (host_rex.RexStatus) or None: its poll() runs in a
    thread while the agent lives and is stopped and closed before the launcher ends."""
    kind = (kind or default_kind()).strip().lower()
    if child_argv is None:
        child_argv = build_agent_argv(kind, initial_prompt, model=model, effort=effort)
    if _platform.IS_WINDOWS:
        return run_agent_windows(child_argv, status=status, kind=kind, prog=prog)
    tty_fd = open_tty()
    saved_termios = termios.tcgetattr(tty_fd)
    child = None
    previous_handlers = {}
    terminating = None
    child_result = None

    def child_signal(signum):
        nonlocal child_result
        if not child or child_result is not None:
            return
        try:
            os.kill(child, signum)
        except ProcessLookupError:
            try:
                ended, result = os.waitpid(child, os.WNOHANG)
                if ended:
                    child_result = result
            except ChildProcessError:
                pass

    def on_resize(signum, frame):
        child_signal(signal.SIGWINCH)

    def on_signal(signum, frame):
        nonlocal terminating
        terminating = signum
        child_signal(signum)

    try:
        # Reset full-viewport scroll region (DECSTBM) and disable DECOM after ESC 8 restore.
        write_all(tty_fd, ESC + b"7" + CSI + b"r" + ESC + b"8" + CSI + b"?6l")
        for sig, handler in (
            (signal.SIGWINCH, on_resize),
            (signal.SIGINT, on_signal),
            (signal.SIGTERM, on_signal),
            (signal.SIGHUP, on_signal),
        ):
            previous_handlers[sig] = signal.signal(sig, handler)
        child = os.fork()
        if child == 0:
            try:
                for sig, handler in previous_handlers.items():
                    signal.signal(sig, handler)
                os.dup2(tty_fd, 0)
                os.dup2(tty_fd, 1)
                os.dup2(tty_fd, 2)
                if tty_fd > 2:
                    os.close(tty_fd)
                os.execvp(child_argv[0], child_argv)
            except BaseException as exc:
                message = t("{prog}: {agent} could not start: {error}", prog=prog, agent=kind, error=exc)
                os.write(2, (message + "\r\n").encode())
                os._exit(127)
        if status is not None:
            threading.Thread(target=status.poll, daemon=True).start()
        while child_result is None:
            if terminating:
                child_signal(terminating)
                break
            try:
                ended, result = os.waitpid(child, os.WNOHANG)
                if ended == child:
                    child_result = result
                    break
            except ChildProcessError:
                break
            time.sleep(0.02)
    finally:
        if status is not None:
            status.stop.set()
            # The collector ends its event child and its thread here, before the launcher ends.
            close = getattr(status, "close", None)
            if close is not None:
                close()
        cleanup_error = None
        if child and child_result is None:
            try:
                ended, result = os.waitpid(child, os.WNOHANG)
                if ended:
                    child_result = result
                else:
                    child_signal(signal.SIGHUP)
                    deadline = time.monotonic() + 1
                    while child_result is None and time.monotonic() < deadline:
                        ended, result = os.waitpid(child, os.WNOHANG)
                        if ended:
                            child_result = result
                        else:
                            time.sleep(0.02)
                    if child_result is None:
                        child_signal(signal.SIGKILL)
                        _, child_result = os.waitpid(child, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
            except BaseException as exc:
                cleanup_error = exc
        try:
            try:
                rows, _, _, _ = struct.unpack("HHHH", fcntl.ioctl(tty_fd, termios.TIOCGWINSZ, b"\0" * 8))
                rows = max(1, rows)
            except OSError:
                rows = 24
            write_all(tty_fd, TERMINAL_RESET + CSI + f"{rows};1H".encode() + b"\r\n")
        finally:
            termios.tcsetattr(tty_fd, termios.TCSANOW, saved_termios)
            os.close(tty_fd)
            for sig, handler in previous_handlers.items():
                signal.signal(sig, handler)
        if cleanup_error is not None:
            raise cleanup_error
    if terminating:
        return 128 + terminating
    code = os.waitstatus_to_exitcode(child_result) if child_result is not None else 1
    return code if code >= 0 else 128 - code


# Characters cmd.exe acts on. It runs every .cmd and .bat file and reads their arguments as its own text.
CMD_SPECIAL = re.compile(r'["%&|<>^\r\n]')


def windows_agent_error(child_argv):
    """Why these arguments cannot go to an agent that is a .cmd or .bat file (an npm install), or None.
    cmd.exe would run a part of the prompt as a command or cut it off, and no quoting is safe for all of
    it. An .exe gets every argument as it is."""
    if os.path.splitext(child_argv[0])[1].lower() not in (".cmd", ".bat"):
        return None
    if not any(CMD_SPECIAL.search(arg) for arg in child_argv[1:]):
        return None
    return (f"{child_argv[0]} is a batch file, and cmd.exe would misread the prompt. "
            "Install the native .exe of this client.")


@contextlib.contextmanager
def windows_console():
    """Yields a function that writes escape sequences to the console, and puts the console modes back
    afterwards, as an agent that crashed leaves them changed (what termios does on POSIX). The function
    does nothing when the output is no console or cannot show escape sequences."""
    modes, vt = [], False
    try:
        import ctypes
        from ctypes import wintypes
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.GetStdHandle.restype, api.GetStdHandle.argtypes = wintypes.HANDLE, (wintypes.DWORD,)
        api.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        api.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        for number in (-10, -11):   # STD_INPUT_HANDLE, STD_OUTPUT_HANDLE
            handle, mode = api.GetStdHandle(number & 0xFFFFFFFF), wintypes.DWORD()
            if api.GetConsoleMode(handle, ctypes.byref(mode)):
                modes.append((handle, mode.value))
                if number == -11:   # ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
                    vt = bool(api.SetConsoleMode(handle, mode.value | 0x1 | 0x4))
    except (ImportError, AttributeError, OSError):
        pass   # no console API: the agent runs all the same

    def write(data):
        if vt:
            with contextlib.suppress(OSError):
                write_all(1, data)

    try:
        yield write
    finally:
        for handle, mode in modes:
            api.SetConsoleMode(handle, mode)


def run_agent_windows(child_argv, status=None, kind="", prog="ah01"):
    """run_pty for Windows: the agent is a child process on the console this launcher already has in its Rex
    block. The launcher stays its parent, so the process id in the manifest and in workers.json holds.

    Ctrl-C and Ctrl-Break reach every process of the console: the agent decides what they mean, the launcher
    ignores them while it runs. Returns the exit code of the agent, 127 if it could not start."""
    def ignore(signum, frame):
        pass   # a function and not SIG_IGN, which a child process may inherit

    terminating = None

    def on_signal(signum, frame):
        nonlocal terminating
        terminating = signum

    proc, previous_handlers = None, {}
    with windows_console() as write:
        try:
            write(ESC + b"7" + CSI + b"r" + ESC + b"8" + CSI + b"?6l")
            for name, handler in (("SIGINT", ignore), ("SIGBREAK", ignore), ("SIGTERM", on_signal)):
                sig = getattr(signal, name, None)
                if sig is not None:
                    previous_handlers[sig] = signal.signal(sig, handler)
            try:
                problem = windows_agent_error(child_argv)
                if problem:
                    raise OSError(problem)
                proc = subprocess.Popen(child_argv)
            except (OSError, ValueError) as exc:
                print(t("{prog}: {agent} could not start: {error}", prog=prog, agent=kind, error=exc),
                      file=sys.stderr)
                return 127
            if status is not None:
                threading.Thread(target=status.poll, daemon=True).start()
            while terminating is None:
                try:
                    proc.wait(timeout=0.2)   # in steps: Windows runs no signal handler during a wait
                    break
                except subprocess.TimeoutExpired:
                    pass
        finally:
            try:
                if status is not None:
                    status.stop.set()
                    close = getattr(status, "close", None)
                    if close is not None:
                        close()
            finally:
                if proc is not None and proc.poll() is None:
                    _platform.terminate_tree(proc)
                try:
                    rows = max(1, os.get_terminal_size().lines)
                except (OSError, ValueError):
                    rows = 24
                write(TERMINAL_RESET + CSI + f"{rows};1H".encode() + b"\r\n")
                for sig, handler in previous_handlers.items():
                    signal.signal(sig, handler)
    if terminating is not None:
        return 128 + terminating
    code = proc.returncode
    # A crash has a code like 0xC0000005. sys.exit takes it only as the signed number with the same bits.
    return code - (1 << 32) if code > 0x7FFFFFFF else code


def real_python():
    """Path of the real interpreter, so that the process can run under the name of the agent."""
    try:
        import ctypes
        buf = ctypes.create_string_buffer(4096)
        size = ctypes.c_uint32(4096)
        ctypes.cdll.LoadLibrary(None)._NSGetExecutablePath(buf, ctypes.byref(size))
        return buf.value.decode() or sys.executable
    except Exception:
        return sys.executable


# ---------------------------------------------------------------------------
# Start of a conductor or worker
# ---------------------------------------------------------------------------

def launcher_path():
    """The command workers and successors are started with.

    The own argv[0] if this process was called as `ah01` (so a second installation earlier on PATH never
    takes over), otherwise $AH01_EXECUTABLE (set by the start, valid in the re-executed PTY process),
    otherwise the `ah01` script next to the running interpreter (`python -m ah01` in a venv), and only
    then the first `ah01` on PATH. On Windows it is ah01.exe, which itself starts Python with an argv[0]
    without the .exe."""
    own = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    script = "ah01"
    if _platform.IS_WINDOWS:
        script = "ah01.exe"
        if os.path.basename(own).lower() == "ah01":
            own += ".exe"
        if os.path.basename(own).lower() == script and os.path.isfile(own):
            return own
    elif os.path.basename(own) == script and os.path.isfile(own):
        return own
    explicit = os.environ.get("AH01_EXECUTABLE")
    if explicit:
        return explicit
    sibling = os.path.join(os.path.dirname(os.path.abspath(sys.executable or "")), script)
    if os.path.isfile(sibling):
        return sibling
    return shutil.which("ah01") or "ah01"


def check_solo_options(argv):
    flags = argv[:argv.index("--")] if "--" in argv else argv
    if "--team" in flags and VERBS.get(flags[0]) != "successor":
        raise UsageError(t("Error: --team is only available with --successor in AH01 Solo."))
    if "--solo" not in flags:
        return False
    if any(a == "--solo" and flags[i - 1] in (
            "--model", "--effort", "--agent", "--kind", "--bus", "--name", "--resume-session")
            for i, a in enumerate(flags) if i):
        raise UsageError(t("Error: --solo cannot be used as an option value."))
    if any(a in VERBS or a in ("--worker", "--team", "--board") or a.startswith("--worker=") for a in flags):
        raise UsageError(t("Error: --solo is a start option and cannot be combined with worker or other commands."))
    return True


def parse_start(argv, prog, *, check_role=True):
    """Options of a start. Returns ('start', opts), ('help', None), ('quota', None) or ('watch', rest)."""
    # Inspecting another process must not apply our role or our default agent.
    solo = check_solo_options(argv)
    first_word = None
    selected = set()
    opts = {"solo": solo, "kind": None, "handover": False, "handover_arg": "", "worker": "", "prompt": [], "model": None,
            "effort": None, "bus": None, "continue": False, "resume": None, "fresh": False, "name": None}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-h", "--help"):
            return "help", None
        if a in ("--quota", "--status"):
            return "quota", None
        if a == "--watch":
            return "watch", argv[i + 1:]
        if a == "--solo":
            i += 1
        elif a == "--dry-run":
            opts["dry_run"], i = True, i + 1
        elif a == "--worker" or a.startswith("--worker="):
            if check_role and os.environ.get("AH01_SOLO") == "1":
                require_team(None)
            if a == "--worker=" or (a == "--worker" and (i + 1 >= len(argv) or not argv[i + 1])):
                raise UsageError(t("Error: --worker expects a worker name."), 1)
            opts["worker"], i = (a.split("=", 1)[1], i + 1) if "=" in a else (argv[i + 1], i + 2)
        elif a in ("--agy", "--claude", "--codex", "--pi"):
            opts["kind"], i = a[2:], i + 1
        elif a in ("--agent", "--kind"):
            if i + 1 >= len(argv) or not argv[i + 1]:
                raise UsageError(t("Error: option '{option}' expects an agent name (agy, claude, codex, pi).",
                                   option=a), 1)
            opts["kind"], i = validate_agent(argv[i + 1]), i + 2
        elif a.startswith(("--agent=", "--kind=")):
            opts["kind"], i = validate_agent(a.split("=", 1)[1]), i + 1
        elif a in ("--handover", "--handoff"):
            opts["handover"], i = True, i + 1
            if i < len(argv) and not argv[i].startswith("--") and argv[i] != "-h":
                opts["handover_arg"], i = argv[i], i + 1
        elif a.startswith(("--handover=", "--handoff=")):
            opts["handover"], opts["handover_arg"], i = True, a.split("=", 1)[1], i + 1
        elif a in ("--continue", "--weiter"):
            opts["continue"], i = True, i + 1
        elif a == "--no-memory":
            opts["memory_disabled"], i = True, i + 1
        elif a == "--fresh":
            opts["fresh"], i = True, i + 1
        elif is_option(a, "--resume-session"):
            if "=" not in a and i + 1 >= len(argv):
                raise UsageError(t("Error: option '--resume-session' expects a conversation id."), 1)
            value, i = option_value(argv, i, "--resume-session")
            opts["resume"] = valid_conversation_id(value)
            if not opts["resume"]:
                raise UsageError(t("Error: invalid conversation id {value!r} for --resume-session.",
                                   value=value), 1)
        elif is_option(a, "--model"):
            opts["model"], i = option_value(argv, i, "--model")
        elif is_option(a, "--effort"):
            opts["effort"], i = option_value(argv, i, "--effort")
        elif is_option(a, "--bus"):
            opts["bus"], i = option_value(argv, i, "--bus")
        elif is_option(a, "--name"):
            value, i = option_value(argv, i, "--name")
            opts["name"] = runs.usable_name(value, allow=("ah01",))
            if not opts["name"] or runs.slug(opts["name"]) == runs.PROJECT_FALLBACK:   # no letter a run id can carry
                opts["name"] = None
                raise UsageError(t("Error: --name needs a real name, not {value!r}.", value=value), 1)
        elif a == "--":
            opts["prompt"] += argv[i + 1:]
            break
        elif a.startswith("--"):
            raise UsageError(t("Error: unknown option '{option}'. Use '{prog} --help' for help.", option=a,
                               prog=prog), 2 if solo else 1)
        else:
            if not opts["prompt"]:
                first_word = a.lower()
            opts["prompt"].append(a)
            i += 1
        if opts["kind"]:
            selected.add(opts["kind"])
    opts["explicit_kind"] = bool(selected)
    if solo and len(selected) > 1:
        raise UsageError(t("Error: choose only one client for AH01 Solo."))
    if not selected and not opts["worker"] and first_word in agents.VALID_AGENTS:
        start = prog + (" --solo" if solo else "")
        if first_word == "pi":
            raise UsageError(t("Error: Pi is a worker only. For literal text use {start} -- pi ...", start=start))
        raise UsageError(t("Error: use {start} --{name} to select the client. For literal text use {start} -- {name} ...",
                           start=start, name=first_word))
    opts["effort"] = normalize_effort(opts["effort"])
    if opts["name"] and opts["worker"]:
        raise UsageError(t("Error: --name names a run, so it belongs to a conductor start, not to --worker."), 1)
    if len(selected) > 1:
        opts["conflicting_clients"] = True
    if check_role and opts["kind"] is None:
        opts["kind"] = default_kind()
    if not opts["worker"]:
        require_conductor_agent(opts["kind"], 2 if solo else 1)   # `ah01 --pi`: Pi never conducts
    return "start", opts


def find_run(ctx, opts, env, state):
    """Bus path for a start. Returns (bus_dir, new). With new=True start() creates a run.

    --bus and an inherited bus always count. Without both: worker, --handover and --continue read the
    binding of the window, a fresh conductor start always gets a new run."""
    window = ctx["window_id"] or "default"
    inherited = opts.get("bus") or env.get("BUS_DIR")
    if inherited:
        return inherited, False
    if not (opts["worker"] or opts["handover"] or opts.get("continue")):
        return None, True
    binding = runs.read_binding(state, window)
    if binding:
        return binding["bus_dir"], False
    if opts.get("continue"):
        raise UsageError(t("Error: --continue finds no run for this window (no binding in {folder}). For a "
                           "new piece of work start without --continue.",
                           folder=os.path.join(state, "bindings")), 1)
    if opts["handover_arg"]:
        folder = os.path.dirname(os.path.abspath(os.path.expanduser(opts["handover_arg"])))
        if runs.read_manifest(folder) is not None:
            return folder, False
    if opts["worker"]:
        raise UsageError(t("Error: --worker needs a run. --bus <path> is missing and there is no binding "
                           "for this window."), 1)
    return None, True  # --handover without a known run: new run, the handover file names the rest


def block_ids(adapter):
    """Query `ids(session_id)` for all living blocks of a Rex session, only once per session.

    An error of the host query stays an error (HostError) and never turns into an empty set."""
    cache = {}

    def ids(session_id):
        if session_id not in cache:
            try:
                cache[session_id] = set(adapter.all_ids(session_id))
            except HostError as exc:
                cache[session_id] = exc
            except Exception as exc:  # unknown error: unclear, so never "dead"
                cache[session_id] = HostError(f"{type(exc).__name__}: {exc}")
        if isinstance(cache[session_id], Exception):
            raise cache[session_id]
        return cache[session_id]

    return ids


def run_state(run_dir, manifest, ids, own_block=None):
    """('alive' | 'dead' | 'unknown', reason). `dead` only if beyond doubt nothing lives any more.

    Checked are the PIDs from manifest and registry, then on Rex the conductor block and all blocks from
    workers.json, also in a separate worker tab. If the host query fails, the result stays `unknown`."""
    reg = runs.read_registry(run_dir)
    pids = [manifest.get("conductor_pid")] + [e.get("pid") for e in reg.values() if isinstance(e, dict)]
    for pid in pids:
        if pid and pid != os.getpid() and runs.pid_alive(pid):
            return "alive", t("process {pid} is alive", pid=pid)
    try:
        living = ids(manifest.get("session_id") or "")
    except HostError as exc:
        return "unknown", t("Rex query failed: {error}", error=exc)
    blocks = {b for b in reg if isinstance(b, str) and b} | {manifest.get("conductor_block_id") or ""}
    blocks -= {"", own_block}
    hits = sorted(blocks & living)
    if hits:
        return "alive", t("{block} still exists in Rex", block=hits[0])
    return "dead", t("no process and no block of the run is alive")


def close_if_dead(run_dir, state, ids, own_block=None, env=None):
    """Archives an active run under runs/ if provably nothing lives any more. Otherwise None."""
    try:
        run_dir = runs.check_run_dir(run_dir, state)  # before the first read: never follow a symlink
    except RunError:
        return None
    manifest = runs.read_manifest(run_dir)
    if not manifest or manifest.get("status") != "active":
        return None
    if run_state(run_dir, manifest, ids, own_block)[0] != "dead":
        return None
    if runs.noted_worktrees(run_dir) != []:
        return None   # worktrees still noted: archiving would hide them from --worktree list
    return runs.archive(run_dir, state, env)


def sweep(ctx, state, ids, env=None, skip=None):
    """Start sweep: archives runs that are unchanged for more than 24 hours and provably no longer alive."""
    archived = []
    for run_dir, _ in runs.stale_runs(state):
        if skip and os.path.realpath(run_dir) == os.path.realpath(skip):
            continue
        try:
            result = close_if_dead(run_dir, state, ids, ctx.get("block_id"), env)
        except (OSError, RunError, ValueError):
            continue  # a broken run directory never holds up the start
        if result:
            archived.append(result["run_id"])
    return archived


def conductor_conversation(bus_dir, kind, manifest=None):
    """Stored conversation id of the conductor of this client from .ctx/ of the run, otherwise None.

    If there are several conductor states (handover chain), the one of the conductor block from the
    manifest counts, otherwise the one written last. States of another client never count."""
    if not bus_dir:
        return None
    manifest = manifest if manifest is not None else (runs.read_manifest(bus_dir) or {})
    folder = os.path.dirname(runs.ctx_path(bus_dir, "x"))
    try:
        names = [n[:-5] for n in os.listdir(folder) if n.startswith("_conductor-") and n.endswith(".json")]
    except OSError:
        return None
    preferred = runs.ctx_key("conductor", "", manifest.get("conductor_block_id"))
    candidates = []
    for key in names:
        entry = runs.read_ctx(bus_dir, key) or {}
        conversation = valid_conversation_id(entry.get("session_id"))
        if not conversation or entry.get("agent") != kind:
            continue
        if manifest.get("mode") == "solo" and key != preferred:
            continue
        if entry.get("role") == "solo" and manifest.get("mode") != "solo":
            continue
        try:
            written = os.stat(os.path.join(folder, key + ".json")).st_mtime
        except OSError:
            written = 0.0
        candidates.append((key == preferred, written, conversation))
    return max(candidates)[2] if candidates else None


def _invalidate_parked(adapter, state, ctx, reason):
    """Marks a parked block as settled. The park state must never prevent a start."""
    try:
        from . import park
        park.invalidate_parked_block(adapter, state, ctx, reason)
    except Exception:
        pass


def conversation_for_start(adapter, prog, opts, ctx, kind, worker, bus_dir, state, dry, previous=None):
    """(conversation id, source) for a start without --resume-session and without --fresh, otherwise
    (None, None).

    'continue': `--continue` resumes the stored conversation of the conductor of the same client. If the
    previous conductor process is still alive in another block, nothing is resumed: a conversation never
    runs twice. 'park': the block is unsettled in the park manifest and the Rex server has been
    restarted since."""
    if opts.get("resume") or opts.get("fresh"):
        if not dry:
            _invalidate_parked(adapter, state, ctx, "explicit_resume" if opts.get("resume") else "fresh")
        return (opts.get("resume"), "option") if opts.get("resume") else (None, None)
    if opts.get("continue") and not worker and not opts.get("handover"):
        manifest = previous or runs.read_manifest(bus_dir) or {}
        conversation = conductor_conversation(bus_dir, kind, manifest)
        if conversation:
            old_pid, old_block = manifest.get("conductor_pid"), manifest.get("conductor_block_id")
            if old_block != ctx.get("block_id") and old_pid and old_pid != os.getpid() and runs.pid_alive(old_pid):
                print(t("{prog}: the previous conductor process {pid} is still alive, the conversation "
                        "{conversation} is not opened a second time. To force it: --resume-session "
                        "{conversation}", prog=prog, pid=old_pid, conversation=conversation), file=sys.stderr)
            else:
                if not dry:
                    _invalidate_parked(adapter, state, ctx, "continue")
                print(t("{prog}: --continue resumes the conversation {conversation} (start empty: --fresh).",
                        prog=prog, conversation=conversation), file=sys.stderr)
                return conversation, "continue"
    try:
        from . import park
        conversation = park.parked_conversation(adapter, state, ctx, kind, worker, bus_dir, consume=not dry)
    except Exception:  # the park state must never prevent a start
        conversation = None
    if conversation:
        print(t("{prog}: this block was parked, the conversation {conversation} is resumed (start empty: "
                "--fresh).", prog=prog, conversation=conversation), file=sys.stderr)
        return conversation, "park"
    return None, None


def show_board(board, cfg, ctx=None, launcher=None, dry=False, host=None, reopen=True):
    """Shows the board of the run when a conductor starts. Returns True if nothing failed.

    With viewer_command set in the configuration, that command runs and nothing else happens.
    Otherwise, with auto_open on and inside a Rex window, the built-in board block is opened at the
    top right, or the one that is already there is pointed at this file (never a second block).
    reopen=False only looks after a board block that exists and opens none.
    A dry run does nothing. Best effort throughout: no failure here may stop the start."""
    if dry:
        return False
    viewer = [part.replace("{file}", board) for part in cfg.board_viewer]
    if viewer:
        if not shutil.which(viewer[0]):
            return False
        try:
            subprocess.run(viewer, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return False
        return True
    if not cfg.board_auto_open or not ctx or not ctx.get("session_id") or not ctx.get("window_id"):
        return False
    try:
        from . import board as board_pane
        with open(os.devnull, "w", encoding="utf-8") as quiet:
            return board_pane.open_or_toggle_pane_rex(toggle=False, explicit_file=board, launcher=launcher,
                                                      host=host, ctx=ctx, err=quiet, create=reopen) == 0
    except Exception:  # showing the board must never prevent the start
        return False


def hook_active(kind):
    """Whether the hook of this client will really deliver the role card: registered and, for Codex,
    switched on as well (see installer.hook_active). If that cannot be found out, the answer is no:
    a card that arrives twice does no harm, a missing one leaves the agent without its role. Without
    a working hook the launcher delivers the card itself (see card_delivery in start)."""
    try:
        from . import installer
        return bool(installer.hook_active(kind))
    except Exception:
        return False


PI_SESSIONS_DIR = "pi-sessions"


def pi_refuse_archived(bus_dir):
    """HostError if the run of a Pi worker is missing, cannot be read or is archived. Writes nothing."""
    if not bus_dir or not os.path.isdir(bus_dir) or os.path.islink(bus_dir):
        raise HostError(t("A Pi worker needs the folder of its run ({path}).", path=bus_dir or "-"))
    if runs.is_archived(bus_dir):
        raise HostError(t("The run {path} is archived: no Pi worker starts in it. Continue the run first "
                          "(--continue) or start a new one.", path=bus_dir))


def pi_bind(bus_dir, worker, block_id, session_file, model, window):
    """Everything a Pi worker needs before it starts, in this order and with nothing written before a check
    passed: the run is not archived; .runtime/, .runtime/pi-sessions/ and .runtime/.ctx/ are real folders
    (O_NOFOLLOW, 0700); the context entry of the block names the session file, the start model and its
    context window. HostError on any failure: Pi never starts without its context binding."""
    pi_refuse_archived(bus_dir)
    try:
        for folder in (PI_SESSIONS_DIR, runs.CTX_DIR):
            runs.private_runtime_dir(bus_dir, folder)
    except OSError as exc:
        raise HostError(t("The folder for the Pi session could not be made safely ({error}).", error=exc)) from None
    # Context and progress of this block are read from exactly this file, measured against this model.
    entry = runs.ctx_entry("pi", "worker", worker, block_id, "", limit=window, transcript_path=session_file,
                           model=model)
    if not runs.write_ctx(bus_dir, runs.ctx_key("worker", worker, block_id), entry):
        raise HostError(t("The context entry of the Pi worker could not be written in {path}: it does not start "
                          "without it.", path=runs.runtime_path(bus_dir, runs.CTX_DIR)))


def pi_session_file(bus_dir, worker, block_id):
    """The session file of a Pi worker: <bus>/.runtime/pi-sessions/<name>-<block>.jsonl, one per block."""
    def safe(value):
        return re.sub(r"[^A-Za-z0-9._-]", "_", str(value or "-"))[:120]

    return runtime(bus_dir, os.path.join(PI_SESSIONS_DIR, f"{safe(worker)}-{safe(block_id)}.jsonl"))


def run_name(adapter, ctx, opts, name, project_slug, root):
    """(name, slug) of a new run. --name wins. Started at home or in a folder that holds several
    projects, the folder says nothing: then the name of the Rex tab counts, if it is a real one (not a
    shell, not "projects", not the board's own label). Otherwise the folder name stays, as before."""
    if opts.get("name"):
        return opts["name"], runs.slug(opts["name"])
    if runs.is_container_root(root):
        hint = getattr(adapter, "tab_name", None)
        try:
            tab = runs.usable_name(hint(ctx) if hint else "", allow=("ah01",))
        except Exception:  # a host that cannot tell its tab name never prevents the start
            tab = ""
        if tab and runs.slug(tab) != runs.PROJECT_FALLBACK:
            return tab, runs.slug(tab)
    return name, project_slug


def choose_solo_client(cfg, default):
    choices = [agent for agent in agents.CONDUCTOR_AGENTS
               if cfg.is_enabled(agent) and agents.find_agent_binary(agent)]
    if not choices:
        raise UsageError(t("Error: no enabled Solo client is installed. Check ah01 --doctor."))
    if len(choices) == 1:
        return choices[0]
    default = default if default in choices else choices[0]
    menu = " · ".join(f"{n} {agent}" for n, agent in enumerate(choices, 1))
    try:
        answer = input(t("AH01 Solo · {menu} [Enter: {default}] ", menu=menu, default=default)).strip().lower()
    except (EOFError, KeyboardInterrupt):
        raise UsageError(t("Solo start cancelled.")) from None
    if not answer:
        return default
    for n, agent in enumerate(choices, 1):
        if answer in (str(n), agent):
            return agent
    raise UsageError(t("Error: select a listed client by number or name."))


def check_start_client(kind, dry):
    require_enabled(kind, 1)
    if not dry:
        require_installed(kind)


def solo_inherited_effort(opts, previous):
    """The effort a Solo run that goes on takes over from its manifest, or None. The stored effort belongs
    to the stored model: it is inherited only when no --model was given, or the same model without a
    handover. A successor (--handover) with --model has already chosen: it passes --effort itself when
    one belongs to that model, and an agy name that ends in its level (gemini-4-neon-xhigh) needs none,
    so an old effort would shrink it (gemini-4-neon-medium)."""
    model = opts.get("model")
    if model and (opts.get("handover") or agents.model_key(model) != agents.model_key(previous.get("model"))):
        return None
    return normalize_effort(previous.get("effort"))


def claim_solo(adapter, bus, ctx, kind, opts, dry=False):
    """Serialize competing starts before consuming park state or changing any bindings."""
    with runs.locked_run(bus) as locked:
        current = checked_manifest(bus) if locked else None
        if not current or current.get("mode") != "solo":
            raise UsageError(t("Error: --solo requires a new run or an existing Solo run."))
        mode = "solo"
        block = ctx.get("block_id")
        previous = load_state(runtime(bus, "previous-conductor.json")) if opts.get("handover") else {}
        # The owner change itself consumes the permission: the old block and PID must still own the run.
        if (block and previous.get("target_block_id") == block
                and previous.get("source_mode") == "solo" and previous.get("target_mode") in ("solo", "team")
                and previous.get("conductor_block_id") == current.get("conductor_block_id") != block
                and previous.get("conductor_pid") == current.get("conductor_pid")
                and previous.get("session_id") == ctx.get("session_id") and previous.get("target_agent") == kind
                and previous["target_mode"] == ("solo" if opts.get("solo") else "team")
                and previous.get("handover_file") == os.path.abspath(opts.get("handover_arg") or "")):
            mode = previous["target_mode"]
        elif runs.pid_alive(current.get("conductor_pid")):
            # A recycled PID can outlive its Rex block. An inconclusive lookup preserves the lockout.
            block_gone = getattr(adapter, "block_gone", None)
            try:
                gone = block_gone(block, current.get("conductor_block_id")) if block_gone else False
            except HostError:
                gone = False
            if not gone:
                raise UsageError(t("Error: this AH01 Solo run already has a live owner."))
        check_start_client(kind, dry)
        if not dry:
            current.update(conductor_pid=os.getpid(), conductor_block_id=block or "", mode=mode,
                           agent=kind, model=opts["model"], effort=opts["effort"])
            runs.write_manifest(bus, current)
        return mode


def start(adapter, prog, opts):
    """Fixes the run, sets up environment and bus and starts the agent on the TTY."""
    env = os.environ
    ctx = adapter.start_context()
    kind, worker = opts["kind"], opts["worker"]
    state = runs.state_dir(env)
    window = ctx["window_id"] or "default"
    if worker:
        require_team(ctx.get("bus_dir"))
    if kind == "pi" and worker and opts.get("resume"):
        raise UsageError(t("Error: a Pi worker resumes no conversation (--resume-session): spawn it fresh."), 1)
    bus_dir, new = find_run(ctx, opts, env, state)
    if new and opts.get("solo") and not (opts["handover"] or opts.get("resume") or opts.get("fresh")):
        # A Rex restart may replay the original bare command, without --bus.
        from . import park
        parked_bus = park.parked_solo_bus(adapter, state, ctx)
        if parked_bus:
            bus_dir, new = parked_bus, False
    previous = checked_manifest(bus_dir) or {}
    solo = bool(opts.get("solo")) if new else previous.get("mode") == "solo"
    mode = "solo" if solo else "team"
    if worker:
        require_team(bus_dir)
    if opts["handover_arg"]:
        folder = os.path.dirname(os.path.abspath(os.path.expanduser(opts["handover_arg"])))
        source = checked_manifest(folder)
        if source is not None and (solo or source.get("mode") == "solo") and (
                not bus_dir or os.path.realpath(folder) != os.path.realpath(bus_dir)):
            raise UsageError(t("Error: the handover belongs to a different run."))
    if ((opts.get("solo") and (not solo or (new and opts["handover"])))
            or (env.get("AH01_SOLO") == "1" and not solo)):
        raise UsageError(t("Error: --solo requires a new run or an existing Solo run."))
    if opts.get("resume") and opts["handover"]:
        raise UsageError(t("Error: --resume-session resumes a conversation, --handover begins a new one. "
                           "Pass only one of them."), 1)
    dry = dry_run() or opts.get("dry_run", False)
    cfg = config.load()
    if solo:
        if opts.get("conflicting_clients"):
            raise UsageError(t("Error: choose only one client for AH01 Solo."))
        if not new:
            if not opts.get("explicit_kind") and previous.get("agent"):
                kind = validate_agent(previous["agent"])
            if kind == previous.get("agent"):
                opts = dict(opts, model=opts["model"] or previous.get("model"),
                            effort=opts["effort"] or solo_inherited_effort(opts, previous))
        elif (not opts.get("explicit_kind") and not opts["prompt"] and not dry and not opts.get("resume")
              and sys.stdin.isatty() and sys.stdout.isatty()):
            kind = choose_solo_client(cfg, kind)
    if not worker:
        require_conductor_agent(kind, 2 if solo else 1)
        # A conductor without --model or --effort (and without one inherited from its Solo run) gets the
        # [conductor_models] and [conductor_efforts] of its client: never the client's changing default.
        model, effort = conductor_settings(kind, opts["model"], opts["effort"], cfg)
        opts = dict(opts, model=model, effort=effort)
    # Before the run is claimed or written: given, inherited or configured, a blocked model never starts.
    if kind != "pi":   # Pi: below, once its provider is known
        require_model_allowed(kind, opts["model"], opts["effort"], cfg, bus_dir)
    if solo and not new:
        mode = claim_solo(adapter, bus_dir, ctx, kind, opts, dry)
        solo = mode == "solo"
    else:
        check_start_client(kind, dry)
    pi_window = None
    if kind == "pi":
        # A Pi worker is spawned fresh and never resumes a conversation (no --resume-session, no park).
        if pi_prompt_problem(" ".join(opts["prompt"])):
            raise UsageError(pi_prompt_problem(" ".join(opts["prompt"])), 1)
        provider, model_id, pi_window = pi_model(opts["model"], cfg)
        require_model_allowed(kind, f"{provider}/{model_id}", cfg=cfg)
        opts = dict(opts, model=f"{provider}/{model_id}",
                    effort=opts["effort"] or normalize_effort(cfg.pi_default_effort or None), fresh=True)
    lang = i18n.language()
    ctx["mode"] = mode

    disabled = opts.get("memory_disabled") or memory_disabled(bus_dir, env)
    if disabled:
        env["AH01_NO_MEMORY"] = "1"

    if kind == "pi" and not dry:
        # Before anything else is written for it (park state, registry, activity): the run is not archived,
        # its folders are safe and the context entry is bound, or Pi does not start (see pi_bind).
        pi_bind(bus_dir, worker, ctx.get("block_id"), pi_session_file(bus_dir, worker, ctx.get("block_id")),
                opts["model"], pi_window)

    template, name, project_slug, root, old, run_id = None, None, None, None, None, None
    ids = block_ids(adapter)
    if new:
        old = runs.read_binding(state, window)
        if old and not dry:
            # New piece of work in the same window: the old run is archived if nothing lives any more.
            # If a worker is still alive, the run stays active and keeps its bus, only the binding moves.
            # This happens before the template lookup: the run just ended already supplies the brief.
            try:
                close_if_dead(old["bus_dir"], state, ids, ctx.get("block_id"), env)
            except (OSError, RunError, ValueError) as exc:
                print(t("{prog}: old run not archived ({error})", prog=prog, error=exc), file=sys.stderr)
        name, project_slug, root = runs.project(os.getcwd(), _platform.user_home(env))
        name, project_slug = run_name(adapter, ctx, opts, name, project_slug, root)
        template = runs.template_for(state, project_slug, root)

    # Resume a conversation: explicitly (--resume-session), through --continue or for a parked block.
    # Read before the manifest is updated, it still names the previous conductor block.
    resume_id, resume_source = opts.get("resume"), "option" if opts.get("resume") else None
    if (resume_id or opts.get("fresh") or new) and not dry:
        _invalidate_parked(adapter, state, ctx,
                           "explicit_resume" if resume_id else ("fresh" if opts.get("fresh") else "new_run"))
    elif not resume_id and not new and not opts.get("fresh"):
        resume_id, resume_source = conversation_for_start(adapter, prog, opts, ctx, kind, worker, bus_dir, state,
                                                          dry, previous)
        if resume_source == "park":
            # Rex restarted the block with its old command after the server restart: the parked
            # conversation goes on, start prompt and handover are not triggered a second time.
            opts = dict(opts, prompt=[], handover=False, handover_arg="")

    if new:
        if dry:
            run_id, bus_dir = runs.plan_run(state, project_slug)
        else:
            run_id, bus_dir = runs.create_run(state, project_slug)
            if template:
                runs.write_template(bus_dir, template)
            previous_run = (template or {}).get("previous_run") or (old or {}).get("bus_dir")
            initial = runs.new_manifest(
                run_id, name, project_slug, root, ctx, os.getcwd(), kind, time.time(), previous_run=previous_run,
                model=opts["model"], effort=opts["effort"], mode=mode)
            if disabled:
                initial["memory_disabled"] = True
            runs.write_manifest(bus_dir, initial)
            runs.write_binding(state, window, run_id, bus_dir, ctx.get("session_id"))
    if opts.get("name") and not new:
        print(t("{prog}: --name only names a new run, the existing run keeps its name.", prog=prog),
              file=sys.stderr)
    current = None if dry else runs.read_manifest(bus_dir)
    if current is not None and disabled and not current.get("memory_disabled"):
        runs.update_manifest(bus_dir, memory_disabled=True)
    if current is not None and not worker:
        fields = {"agent": kind, "model": opts["model"], "effort": opts["effort"],
                  "conductor_pid": os.getpid(), "conductor_block_id": ctx.get("block_id") or "",
                  "session_id": ctx.get("session_id") or "", "window_id": ctx.get("window_id") or "",
                  "host": "rex", "ah01_version": __version__}   # which ah01 runs this conductor, for forensics
        if current.get("status") == "archived":
            # --continue or --handover on an archived run: active again, out of the index.
            fields.update(status="active", archived_at=None, archived_ts=None)
            runs.index_remove(state, os.path.basename(bus_dir))
        manifest = runs.update_manifest(bus_dir, **fields)
        if not new:
            runs.write_binding(state, window, manifest.get("run_id") or os.path.basename(bus_dir), bus_dir,
                               ctx.get("session_id"))
        runs.refresh_project_links(state, bus_dir)   # best effort: <state>/projects/<name> -> runs/<run-id>

    launcher = launcher_path()
    board = protocol.bus_file(bus_dir, protocol.BOARD_FILE)
    env["AH01_EXECUTABLE"] = launcher
    env["AH01_AGENT"] = kind
    for option, key in (("model", "AH01_MODEL"), ("effort", "AH01_EFFORT")):
        if opts[option]:
            env[key] = opts[option]
        else:
            env.pop(key, None)
    env["AH01_LANG"] = lang
    env["BUS_DIR"] = bus_dir
    env["AH01_BOARD_FILE"] = board
    env["WORK_DIR"] = runs.work_dir(bus_dir, env)
    adapter.start_environment(ctx, launcher, worker)
    # Claude Code's auto memory would load the notes of whatever folder the worker runs in. A worker
    # works from its task file. The caller's own setting wins; a conductor is never touched. Set only on
    # the real start below, so a dry run leaves the environment of its process as it was.
    auto_memory_off = "1" if worker and kind == "claude" else None
    auto_memory = env.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY", auto_memory_off)
    handover_file = ""
    if worker:
        initial_prompt = " ".join(opts["prompt"])
    elif opts["handover"]:
        handover_file = opts["handover_arg"] or os.path.join(bus_dir, protocol.HANDOVER_FILE)
        env["AH01_HANDOVER_FILE"] = handover_file
        initial_prompt = protocol.HANDOVER_PROMPTS[lang]
    else:
        env.pop("AH01_HANDOVER_FILE", None)
        # A pure resume sends nothing: no start prompt, no additional turn.
        ready = "" if resume_id else (protocol.SOLO_START_PROMPTS if solo else protocol.START_PROMPTS)[lang]
        initial_prompt = " ".join(opts["prompt"]) if opts["prompt"] else ready

    # Who tells the agent its role (card_delivery): the hook where it works. Without a working hook the
    # launcher does it: Claude Code takes the card out of sight through --append-system-prompt and the
    # first prompt stays as short as it was written; agy and codex have no such flag, there the card
    # goes in front of the first prompt. A resumed conversation already has its card, and without a
    # prompt nothing is sent at all: "none".
    card_delivery, system_prompt = "none", ""
    # Pi gets its card out of sight even without a first prompt: it has no hook that could bring it later,
    # and a task typed in afterwards arrives as it was written.
    if (initial_prompt or kind == "pi") and (not resume_id or solo):
        if hook_active(kind):
            card_delivery = "hook"
        else:
            command = os.path.basename(launcher) or "ah01"
            if _platform.IS_WINDOWS:
                command = _platform.strip_exe(command)
            if solo and resume_id:
                card = cards.solo_turn_card(bus_dir, board, launcher=command, cfg=cfg, lang=lang)
            else:
                role = "worker" if worker else ("solo" if solo else "conductor")
                card = cards.initial_card(role, worker, bus_dir, launcher=command, handover_file=handover_file,
                                          get_ready=protocol.is_start_prompt(initial_prompt) and not handover_file,
                                          cfg=cfg, lang=lang)
            if kind in ("claude", "pi"):   # both take the card out of sight: --append-system-prompt
                card_delivery, system_prompt = "system_prompt", card
            else:
                card_delivery, initial_prompt = "inlined", card + "\n\n" + initial_prompt
    card_inlined = card_delivery == "inlined"  # the card is part of initial_prompt itself
    # A Pi worker writes its session to a file of its own in the run: ah01 reads context and progress
    # from there (see context_state and progress.py).
    session_file = pi_session_file(bus_dir, worker, ctx.get("block_id")) if kind == "pi" else ""
    session_name = worker if kind == "pi" else ""

    if dry:
        agent_argv = build_agent_argv(kind, initial_prompt, opts["model"], opts["effort"], resume_id=resume_id,
                                      system_prompt=system_prompt, session_file=session_file, name=session_name)
        print(json.dumps({
            "resume_session": resume_id, "resume_source": resume_source,
            "agent": kind, "handover": opts["handover"], "handover_file": handover_file,
            "initial_prompt": initial_prompt, "card_inlined": card_inlined, "card_delivery": card_delivery,
            "worker_mode": bool(worker), "mode": mode,
            "worker_name": worker, "host": adapter.NAME, "rex_session": env.get("REX_SESSION"),
            "rex_window_id": env.get("REX_WINDOW_ID"), "rex_block": env.get("REX_BLOCK"),
            "bus_dir": env.get("BUS_DIR"),
            "role_env": {key: env.get(key) for key in
                         ("AH01_ENV", "AH01_CONDUCTOR", "AH01_SOLO", "AH01_WORKER", "AH01_AGENT", "AH01_EXECUTABLE",
                          "AH01_HANDOVER_FILE", "AH01_LANG", "AH01_NO_MEMORY")},
            "board_file": env.get("AH01_BOARD_FILE"), "work_dir": env.get("WORK_DIR"), "run_id": run_id,
            "claude_auto_memory_off": auto_memory,
            "new_run": new, "continue": bool(opts.get("continue")), "template": bool(template),
            "previous_run": (template or {}).get("previous_run"),
            "model": opts["model"], "effort": opts["effort"],
            "effective_effort": effective_effort(kind, opts["effort"], opts["model"]),
            "agent_argv": agent_argv,
            **({"session_file": session_file, "session_name": session_name} if kind == "pi" else {}),
        }, ensure_ascii=False))
        return 0

    if auto_memory_off:
        env.setdefault("CLAUDE_CODE_DISABLE_AUTO_MEMORY", auto_memory_off)  # inherited by execv and the PTY child
    if kind == "pi":
        # Pi reports its state to Rex on its own (program status) once it knows the terminal can take it:
        # set here, it does so from the first moment, without waiting for its terminal query. An explicit
        # PI_PROGRAM_STATUS of the user stays.
        env.setdefault("PI_PROGRAM_STATUS", "1")
    os.makedirs(bus_dir, exist_ok=True)
    runs.record_activity(bus_dir)   # a start, a handover or a worker of the run: real work begins
    try:
        runs.ensure_work_dir(env["WORK_DIR"])
    except OSError:
        pass
    active = runtime(bus_dir, "active-handover.txt")
    if not worker:
        if opts["handover"]:
            write_atomic(active, handover_file + "\n")
        else:
            try:
                os.unlink(active)
            except OSError:
                pass
    elif ctx.get("block_id"):
        # The worker reports its PID in the registry: the start sweep recognises it without a host query.
        def report_pid(reg):
            entry = reg.get(ctx["block_id"])
            reg[ctx["block_id"]] = dict(entry if isinstance(entry, dict) else {}, pid=os.getpid())

        registry_update(bus_dir, report_pid)
    adapter.start_mark(dict(ctx, bus_dir=bus_dir, handover=opts["handover"]), worker, os.path.basename(os.getcwd()))
    if not worker:
        if not opts["handover"]:
            # First start, new piece of work or --continue: make sure the board exists and show it.
            if not os.path.isfile(board):
                write_atomic(board, "# Board\n")
            show_board(board, cfg, ctx=ctx, launcher=launcher, host=adapter)
        elif not cfg.board_viewer:
            # A successor takes over the same run: the board block that is open stays as it is (no
            # second one), and a board the user closed stays closed. An own viewer is not run again.
            show_board(board, cfg, ctx=ctx, launcher=launcher, host=adapter, reopen=False)
        write_atomic(runtime(bus_dir, "quota.json"),
                     json.dumps(quota_report(cfg), ensure_ascii=False, indent=2) + "\n")
        try:
            sweep(ctx, state, ids, env, skip=bus_dir)
        except Exception as exc:  # cleaning up must never prevent the start
            print(t("{prog}: archiving old runs skipped ({error})", prog=prog,
                    error=f"{type(exc).__name__}: {exc}"), file=sys.stderr)

    # [updates] auto_update: update the agent CLI now, before it replaces this process. Never stops the start.
    updater.maybe_auto_update(kind, cfg=cfg, env=env)
    payload = json.dumps({"kind": kind, "mode": mode, "prompt": initial_prompt, "worker": worker, "model": opts["model"],
                          "effort": opts["effort"], "prog": prog, "resume": resume_id,
                          "system_prompt": system_prompt, "session_file": session_file, "name": session_name})
    sys.stdout.flush()
    sys.stderr.flush()
    if _platform.IS_WINDOWS:
        # No execv: on Windows it starts a second process and ends this one, whose id is in the manifest and
        # in workers.json and which Rex watches. Rex recognises the agent by the child process instead.
        return pty_main(payload, adapter=adapter)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__main__.py")
    # The process carries the name of the agent, so that Rex and its sidebar recognise it as
    # agy, claude or codex.
    os.execv(real_python(), [kind, script, "--pty-run", payload])
    return 1


def pty_main(payload, adapter=None):
    """Second stage of a start: this process is already called like the agent (not on Windows) and now runs
    it on the TTY."""
    data = json.loads(payload)
    prog = data.get("prog") or "ah01"
    kind = validate_agent(data.get("kind"))
    if adapter is None:
        from . import host_rex
        adapter = host_rex.RexHost()
    bus = os.environ.get("BUS_DIR")
    if data.get("worker"):
        require_team(bus)
    manifest = checked_manifest(bus) or {}
    if "solo" in (manifest.get("mode"), data.get("mode")) or os.environ.get("AH01_SOLO") == "1":
        if (manifest.get("mode") != "solo" or data.get("mode") != "solo" or manifest.get("agent") != kind
                or os.environ.get("AH01_SOLO") != "1" or manifest.get("conductor_pid") != os.getpid()
                or manifest.get("conductor_block_id") != os.environ.get("REX_BLOCK")):
            raise UsageError(t("Error: --solo requires a new run or an existing Solo run."))
    status = adapter.status_sync(bool(data.get("worker")))
    try:
        child_argv = build_agent_argv(kind, data.get("prompt") or "", data.get("model"), data.get("effort"),
                                      resume_id=valid_conversation_id(data.get("resume")),
                                      system_prompt=data.get("system_prompt") or "",
                                      session_file=data.get("session_file") or "", name=data.get("name") or "")
        return run_pty(data.get("prompt") or "", child_argv=child_argv, status=status, kind=kind, prog=prog,
                       model=data.get("model"), effort=data.get("effort"))
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Archiving
# ---------------------------------------------------------------------------

def cmd_archive(adapter, prog, argv):
    """`--archive [<run-id-or-directory>] [--force]`: archives a run and prints the result as JSON."""
    target, force = None, False
    for arg in argv:
        if arg == "--force":
            force = True
        elif arg.startswith("-") or target is not None:
            raise UsageError(t("Usage: {prog} --archive [<run-id-or-directory>] [--force]", prog=prog), 2)
        else:
            target = arg
    state = runs.state_dir()
    try:
        ctx = adapter.context(fresh=True)  # no query follows that could correct the run of the window
    except HostError:
        ctx = {}
    if target:
        is_path = os.path.basename(target) != target or os.path.isdir(target)
        run_dir = target if is_path else os.path.join(runs.runs_dir(state), target)
        run_dir = os.path.abspath(os.path.expanduser(run_dir))
    else:
        run_dir = ctx.get("bus_dir")

    def finish(ok, **fields):
        out = dict({"ok": ok, "bus_dir": run_dir}, **fields)
        if not ok:
            print(t("Error: --archive: {error}", error=out.get("error")), file=sys.stderr)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if not run_dir:
        return finish(False, error=t("There is no run for this window. Pass a run id or a directory."))
    # Before the first file access: the run directory itself must be a real directory directly under
    # runs/. A symlink there is rejected, its target is never read.
    try:
        run_dir = runs.check_run_dir(run_dir, state)
    except RunError as exc:
        return finish(False, error=str(exc))
    manifest = runs.read_manifest(run_dir)
    if manifest is None:
        return finish(False, error=t("{run_dir} has no readable manifest.", run_dir=run_dir))
    state_now, reason = run_state(run_dir, manifest, block_ids(adapter), ctx.get("block_id"))
    if state_now != "dead" and not force:
        return finish(False, run_id=manifest.get("run_id"), status=manifest.get("status"), state=state_now,
                      error=t("The run is not archived: {reason}. Only when no process and no block of the "
                              "run is alive any more (or with --force).", reason=reason))
    trees = runs.noted_worktrees(run_dir)
    if trees != [] and not force:
        # Archiving moves .runtime with worktrees.json away: the worktrees would stay on disk, but
        # --worktree list, remove and prune could no longer see them.
        return finish(False, run_id=manifest.get("run_id"), status=manifest.get("status"), state=state_now,
                      worktrees=trees, error=t(
                          "The run is not archived: it still notes worktrees ({names}). Remove them first with "
                          "`{prog} --worktree remove <NAME>` or `{prog} --worktree prune` (see `{prog} --worktree "
                          "list`), or archive with --force and clean them up by hand.",
                          names=", ".join(trees) if trees else t("worktrees.json unreadable"), prog=prog))
    if dry_run():
        return finish(True, run_id=manifest.get("run_id"), status=manifest.get("status"), state=state_now,
                      dry_run=True)
    try:
        result = runs.archive(run_dir, state)
    except (RunError, OSError) as exc:
        return finish(False, run_id=manifest.get("run_id"), error=str(exc))
    if trees:
        result["worktrees_left"] = trees
    return finish(True, state=state_now, **{k: v for k, v in result.items() if k != "bus_dir"})


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

VERBS = {
    "--list": "list", "--workers": "list", "--spawn": "spawn", "--start": "spawn", "--prompt": "prompt",
    "--send-key": "send-key", "--send-keys": "send-key", "--read": "read", "--close": "close",
    "--watch": "watch", "--models": "models", "--quota": "quota", "--status": "quota",
    "--successor": "successor", "--nachfolger": "successor",
    "--handover-check": "handover-check", "--handoff-check": "handover-check",
    "--archive": "archive", "--park": "park", "--resume-all": "resume-all", "--worktree": "worktree",
    "--report": "report", "--ask": "ask", "--answer": "answer", "--ack": "ack", "--correction": "correction",
    "--verdict": "verdict", "--events": "events",
}
JOURNAL_VERBS = ("report", "ask", "answer", "ack", "correction", "verdict", "events")


def usage_text(prog):
    return t("""Usage: {prog} [--solo] [--agy|--claude|--codex|--agent NAME] [--model M] [--effort E] [--handover [PATH] | --continue] [--fresh] [--no-memory]
            [--resume-session ID] [--name TEXT] [PROMPT...]
       {prog} --spawn <NAME> [--kind agy|claude|codex|pi] [--model M] [--effort E]
            [--direction right|below|left|above] [--block BLOCK_ID] [--cwd DIR] [--prompt TEXT]
            [--worktree [--base REF] [--branch NAME]]
       {prog} --list | --workers
       {prog} --watch [NAME|BLOCK_ID ...] [--timeout SECONDS]
       {prog} --read <NAME|BLOCK_ID> [--lines N]
       {prog} --prompt <NAME|BLOCK_ID> [--wait] [--timeout SECONDS] [--force] [--] <TEXT>
       {prog} --send-key <NAME|BLOCK_ID> <KEY...>
       {prog} --close <NAME|BLOCK_ID...> [--remove-worktree] [--force]
       {prog} --worktree list|check <NAME> [--base REF]|remove <NAME...>|prune [--force] [--json] | --worktree --help
       {prog} --report [--status done|approved|revision|split|question] [--summary TEXT] [--check CMD::EXIT::NOTE ...]
       {prog} --ask "QUESTION" [--option TEXT ...] [--no-wait] | --answer <QID> <TEXT> | --ack [TASK@REV|C-ID]
       {prog} --correction [NAME] "TEXT" [--targets NAME,...] [--no-deliver] | --verdict <BUILDER> --status approved|revision
       {prog} --events [--since SEQ] [--open] [--json]
       {prog} --successor [--team] [--agent agy|claude|codex] [--model M] [--effort E] [--handover PATH]
       {prog} --handover-check [--json]
       {prog} --quota | --models [--check [--json] [--save] [--exit-on-changes]]
       {prog} --archive [RUN_ID|DIR] [--force]
       {prog} --park [--no-stop] [--force] [--dry-run] [--file PATH] [--json]
       {prog} --resume-all [--file PATH] [--session LABEL|ID] [--dry-run] [--json]
       {prog} --board [FILE] | --board --open-pane|--toggle-pane|--path [FILE]
       {prog} --board list [FILE] | add [-s SECTION] TEXT | check QUERY | uncheck QUERY | edit | --help
       {prog} --memory init|index|search|read|links|recent|save|move|schema|lint|reindex|status|migrate ... | --memory --help
       {prog} --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
       {prog} --doctor | --init | --config | --install-skill | --uninstall-skill | --install-hooks
       {prog} --uninstall-hooks | --version | --help

Without a command, {prog} starts the conductor in the current Rex block. Every fresh start creates a new
run in the state directory (default ~/.local/state/ah01/runs/<run-id>/). That directory is the bus: it is
exported as $BUS_DIR and holds brief.md, decisions.md, board.md, task-<name>.md, result-<name>.md and handover.md.
$WORK_DIR (~/.local/state/ah01/work/<run-id>, next to runs/, survives a restart) is for builds, clones and
other scratch material.
--handover, --successor and --continue go on with the same run.

Solo: one client does the work. Codex is fully supported in Solo. Use -- before literal client names.
  {prog} --solo
  {prog} --solo --codex "Fix bug"
  {prog} --solo --agy --model MODEL --effort high

Agent (default: default_conductor from config.toml, or the first installed of agy, claude, codex):
  --agy | --claude | --codex   Antigravity, Claude Code or Codex
  --agent <NAME>, --kind <NAME>  the same, as an option with a value
  --model <NAME>               model for conductor, --spawn and --successor (list: {prog} --models)
                               a conductor without it: [conductor_models] of config.toml
  --effort <LEVEL>             low, medium, high, xhigh, max or ultra. ultra means xhigh plus ultracode for
                               claude, max for agy and pi, and ultra for codex where the model offers it.
  Recommended conductors are agy and claude. Codex is a strong worker and reviewer (backend, shell,
  security and code review) but is not recommended as a native conductor.
  Only agents listed in enabled_agents of config.toml can be started.
  Pi (--pi, --kind pi) is optional and only works as a worker for local or own models: enable it in
  enabled_agents, then --spawn NAME --kind pi --model provider/model (or default_model in [pi]).
  It never conducts and is no successor.

Workers:
  --spawn <NAME>             Opens a visible worker block without taking focus, starts the agent there and
                             enters it in the registry of the run. The conductor keeps at least 60 % width.
                             By default six workers form a 2x3 grid below the board. Beyond the configured
                             limit, workers go to a tab "<topic> workers".
                             NAME is short and descriptive (audit-web, review-api); a bare number is refused.
                             --worktree starts it in its own Git worktree $WORK_DIR/wt-<NAME> on the new
                             branch ah01/<NAME> (or --branch) from HEAD (or --base) of the repository
                             around --cwd. Existing branches and folders are never overwritten.
  --list, --workers          All workers with status, model, effort and context as JSON. Read only.
                             Status: working, idle, done, blocked, unknown or error (query failed or client error).
                             context_percent is measured, never estimated; context_status is ok or unknown.
  --watch [TARGET ...]       Watches workers (without TARGET: all workers of the run) and returns at once with
                             exit 0 and a JSON overview on: a question or confirmation dialog in the visible
                             text, QUESTION (in the block or as first line of result-<name>.md), done or
                             blocked, working -> idle, a new result-<name>.md (stable for 2 s), worker
                             context at the rotation threshold from config.toml, a new compaction, an
                             error the client itself reports (not a failed query), or a
                             usage or rate limit message of the client on the screen of a stopped worker
                             (rate_limit: hand its task to another free client).
                             Reports free worker slots in this window and parked board items, including on timeout.
                             --timeout SECONDS (default 300, at most 3600); on expiry: exit 124.
  --read <TARGET> [--lines N]  The last N visible lines of a worker (default 40).
  --prompt <TARGET> <TEXT>   Sends text and Enter to a worker. Multi-line text goes as one paste.
                             --wait confirms acceptance: success (exit 0, accepted true) is only a fresh
                             transition after the send, for example idle -> working. If it does not come
                             (--timeout SECONDS, default 10): exit 1. The text is never sent a second time.
                             Put text that starts with -- behind a separate --.
                             If the target's input field holds unsent text, nothing is sent (exit 3,
                             reason composer_busy); --force sends anyway.
  --send-key <TARGET> <KEY...>  Sends keys (for example esc, enter, y, ctrl+c) to a worker.
  --close <TARGET...>        Closes workers of this run. Board and conductor blocks are never closed.
                             A worker's worktree stays and is reported under "worktrees";
                             --remove-worktree removes it with the checks of --worktree remove.
  --worktree list|check|remove|prune
                             The worktrees of this run: state, a read-only trial merge of a worker's branch
                             (check <NAME>), safe removal (refused while a live worker
                             uses it, and without --force with uncommitted changes or unmerged commits).
                             Help: {prog} --worktree --help

Run journal (events.jsonl in the bus, append only):
  --report                   A worker's report: result-<NAME>.md with the status line, a checked head
                             (summary, files, checks, gaps, assumptions, questions) and the body, plus a
                             journal event. A missing summary, missing checks for a code profile or a
                             secret refuse it (exit 2) and leave the file as it was.
  --ask "QUESTION"           Records a question (Q1, Q2, ...) and waits for the answer (--timeout SECONDS,
                             default 120): exit 0 with the answer, exit 3 while it is open (--no-wait).
  --answer <QID> <TEXT>      Conductor only: answers an open question; a waiting --ask wakes up at once.
  --ack [TASK@REV|C-ID]      A worker confirms that it took over its task version or a correction.
  --correction [NAME] "TEXT" Conductor only. Delivers directly to the running worker named first, to --targets
                             or, with "TEXT" as the only argument, to all running workers, never over unsent
                             input. A NAME that is not running is refused (exit 2). --no-deliver records only.
                             Confirm corrections with --ack before --report --status done, approved or revision.
  --verdict <BUILDER> --status approved|revision [--finding TEXT ...]
                             A reviewer's report and verdict. --deliver hands a revision of review round 1
                             to the builder as task-<BUILDER>-fix-r1.md; later rounds or open questions
                             go to the conductor.
  --events [--open]          Open questions, open confirmations and the latest journal events.
  A worker cannot run --spawn, --close, --prompt, --successor, --archive, --correction or --answer.

Conductor chat:
  --web                      Open the conductor chat server. See {prog} --web --help

Gallery:
  --show [--replace] [--caption TEXT] [--no-open] PATH...
                             Append media and jump to the first named item in the gallery.
  --gallery [FILE]           Browse media here. Use list --json, remove or prune. See {prog} --gallery --help

Board:
  --board [FILE]             The live board in this terminal: the Markdown checklist of the run (board.md)
                             in up to three columns. It reloads when the file changes, follows the item
                             marked with ⟳ and ticks items off with Space or a click. `- [ ]` is open,
                             `- [x]` done (hidden until you press x), `- [?]` a question for the user.
  --board --open-pane [FILE] Opens the board block at the top right of this Rex window, or points the one
                             that is there at FILE. A conductor does this itself when it starts (auto_open
                             under [board] in config.toml). --toggle-pane shows or hides the block.
  --board list | add [-s SECTION] TEXT | check QUERY | uncheck QUERY | edit | --path
                             Read and change the board from the command line. All keys and the file
                             lookup: {prog} --board --help

Memory (optional, memory_vault in config.toml):
  --memory COMMAND           Shared Markdown wiki for projects, knowledge, concepts and ideas. Use index,
                             search and read before save or move. Check with lint. For a v0.2 vault,
                             start with {prog} --memory migrate --plan. Works without Rex.
  --no-memory                Disable wiki access for the entire run, including workers and handovers.
                             Help: {prog} --memory --help

Context handover:
  --successor                Opens the successor block with focus and starts {prog} --handover there in the
                             same run. By default it reads $BUS_DIR/handover.md and keeps the same conductor
                             client, model and effort. Use --agent, --model or --effort only for an explicit change.
                             The model is the one the conductor really ran last (its transcript), a switch by
                             hand included; otherwise $AH01_MODEL, the run, then [conductor_models].
                             Aliases: --nachfolger; for the file option --handoff.
                             A Solo handover stays Solo.
  --successor --team         Only from Solo, on explicit user request recorded in decisions.md.
                             Codex Solo switches to the default available team conductor (agy or claude).
                             Use --codex to keep Codex. It also stays if neither is enabled and installed.
  --handover [PATH]          Takes over as conductor from PATH (default $BUS_DIR/handover.md). Alias: --handoff.
                             The previous pane becomes "old · <topic>" (German: "alt · <topic>").
  --handover-check [--json]  Checks the predecessor: still working, unsent input, late user messages.
                             needs_takeover flags input to carry forward, even if already answered.
                             --close <old conductor block> stays locked until ready_to_close; --force skips
                             that lock only for a team predecessor. Alias: --handoff-check.
  --continue                 After a crash or a closed block: attaches to the last run of this window and
                             resumes the stored conversation of the conductor. --fresh starts an empty
                             conversation in the same run instead. Alias: --weiter.
  --resume-session <ID>      Resumes exactly this conversation (agy --conversation, claude --resume,
                             codex resume). Without PROMPT nothing is sent.
  --name <TEXT>              Names a new run (conductor start only). The name goes into the run id (up to 28
                             characters). Without it a start at home or in a folder of several projects uses
                             the name of the Rex tab, unless that is a shell or window default, and then the
                             folder name. <state>/projects/ holds readable links to the runs for the file
                             manager, named after the heading of brief.md (which wins), else the project name,
                             the heading of board.md or the topic; a run with none of these gets no link.

Sessions and runs:
  --park                     Before shutting down: saves all Rex sessions, windows, blocks, directories and
                             the conversation ids of all agents to park/rex-park.json in the state directory
                             and then stops the Rex server. If an agent is still working, Rex is not stopped
                             (exit 1) unless --force is given. --no-stop only saves, --dry-run changes nothing.
  --resume-all               After a Rex restart or update, resume agents in their blocks. A current park
                             manifest also restores missing layout. Without a prior --park, or with a stale
                             manifest, use the blocks Rex restored and the saved run and hook records.
                             --file selects one manifest explicitly. --dry-run previews without starting Rex.
                             A parked direct agent may report already_running with a command to resume that
                             conversation by hand. Only provably empty agy restarts can be replaced.
  --archive [TARGET]         Archives a run: only the protocol files stay, everything else moves to $WORK_DIR,
                             and the run is listed in index.md. Refused while anything of the run is alive.
  --bus <PATH>               Sets the bus directory explicitly (--spawn and --successor always pass it).
  --quota, --status          Weekly and 5 hour usage, the configured limits and a recommendation per agent
                             (JSON). An agent at one of its limits is spared until that window resets.
  --models                   Models and effort levels of the agents (JSON; Pi only once enabled or configured).
                             Models of [blocked_models] in config.toml are left out and cannot be started.
  --models --check           What changed: new and removed models since the last --save, successors of blocked
                             models, older generations, conflicts in config.toml. Help: {prog} --models --help

Setup:
  --doctor [--json]          Checks Rex, Python, the agent CLIs, config, skill and hooks.
  --init [--lang en|de] [--agents a,b] [--conductor auto|agy|claude|codex]
         [--quota-limit AGENT=PERCENT|none ...] [--session-limit AGENT=PERCENT|none ...]
         [--handover-threshold PERCENT] [--worker-rotation PERCENT] [--agy-window-tokens TOKENS]
         [--max-workers-in-window N] [--conductor-prefix TEXT] [--memory-vault PATH|none]
         [--auto-update on|off] [--asd-ste100 on|off] [--install-skill] [--install-hooks]
                             Writes config.toml without asking anything. --quota-limit is the weekly
                             limit, --session-limit the limit of the rolling 5 hour window.
                             --asd-ste100 switches the style rule after ASD-STE100 (short, active,
                             clear answers) for conductor, Solo and workers from the next turn.
  --config [--json]          Shows the active configuration, including the editable [roles] list
                             (which agent is preferred for which kind of task).
  --update-agents [--agent agy|claude|codex|pi|all] [--check] [--dry-run] [--force] [--json]
                             Updates the agent CLIs with their own update command, one at a time, with a
                             timeout and a retry cooldown. Codex waits while another Codex session runs
                             (--force overrides). --check only shows versions. Works without Rex. With
                             auto_update = true in [updates] of config.toml it also runs before each start.
  --install-skill [--target claude|codex|agy|all] [--dir PATH] [--lang en|de]
                             Installs the handbook (SKILL.md, DESIGN_AND_CONTENT.md, REVIEW_PROFILES.md,
                             SYSTEM_AND_OPS.md) as a skill.
  --uninstall-skill [--target claude|codex|agy|all]
                             Removes the installed handbook again: only where --install-skill put it,
                             and only files that still are the packaged handbook. Files of your own
                             and edited ones stay. --target names an agent yourself.
  --install-hooks [--target claude|codex|agy|all]
                             Registers the role and context hook with the agent CLIs.
  --uninstall-hooks [--target claude|codex|agy|all]
                             Removes only ah01's own hook command, other hooks stay.
  --lang en|de               Language of this call (otherwise config.toml, default English).
  --version, --help

Examples:
  Conductor (team):
    {prog}
    {prog} --claude --model opus --effort high
    {prog} --agy --model MODEL --effort high "Coordinate the release"

  Solo (one agent, no workers):
    {prog} --solo
    {prog} --solo --codex
    {prog} --solo --codex --model MODEL --effort high
    {prog} --solo --claude --model opus --effort high "Fix bug"
    {prog} --solo --agy --effort high

  Models, resume and parking:
    {prog} --models
    {prog} --continue
    {prog} --park
    {prog} --resume-all
""", prog=prog)


def main(argv=None, prog="ah01", adapter=None):
    _platform.utf8_streams()
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return _main(argv, prog, adapter)
    except UsageError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except HostError as exc:
        print(t("Error: {message}", message=exc), file=sys.stderr)
        return 1


def _main(argv, prog, adapter=None):
    if argv[:1] == ["--pty-run"] and len(argv) == 2:
        return pty_main(argv[1], adapter)
    if argv and (argv[0] in VERBS or argv[0] == "--board"):
        check_solo_options(argv)
    if argv[:1] == ["--board"]:
        from . import board
        return board.main(argv[1:])
    verb, rest, opts = None, argv[1:], None
    if argv:
        verb = VERBS.get(argv[0])
    if verb is None:
        kind, opts = parse_start(argv, prog)
        if kind == "help":
            print(usage_text(prog), end="")
            return 0
        if kind == "quota":
            verb = "quota"
        elif kind == "watch":
            verb, rest = "watch", opts
    if verb == "quota":
        return cmd_quota()
    if verb == "models":
        return cmd_models(prog, rest, resolve_bus_dir())
    if verb == "resume-all" and os.environ.get("AH01_SOLO") == "1" and rest not in (["--help"], ["-h"]):
        raise UsageError(t("Error: --resume-all cannot run from an AH01 Solo agent."))
    if verb in ("list", "spawn", "prompt", "send-key", "read", "close") and rest in (["--help"], ["-h"]):
        print(usage_text(prog), end="")
        return 0
    # Only a help call that stands alone passes the lock. `--close --help NAME` is a closing call.
    if verb in CONDUCTOR_ONLY and rest not in (["--help"], ["-h"]):
        require_conductor_role(f"{prog} --{verb}")
    if verb in ("report", "ask", "answer", "ack", "events"):
        return {"report": cmd_report, "ask": cmd_ask, "answer": cmd_answer, "ack": cmd_ack,
                "events": cmd_events}[verb](prog, rest)
    if verb in ("park", "resume-all"):
        from . import park
        return park.main(verb, prog, rest)
    if verb == "worktree" and (not rest or "--help" in rest or "-h" in rest):
        from . import worktree
        print(worktree.help_text(prog), end="", file=sys.stdout if rest else sys.stderr)
        return 0 if rest else 2
    if adapter is None:
        from . import host_rex
        adapter = host_rex.RexHost()
    if verb is None:
        return start(adapter, prog, opts)
    if verb == "archive":
        return cmd_archive(adapter, prog, rest)
    if verb == "watch":
        return cmd_watch(adapter, prog, rest)
    if verb == "list":
        return cmd_list(adapter)
    if verb == "spawn":
        return cmd_spawn(adapter, prog, rest)
    if verb == "prompt":
        return cmd_prompt(adapter, prog, rest)
    if verb == "send-key":
        return cmd_send_key(adapter, prog, rest)
    if verb == "read":
        return cmd_read(adapter, prog, rest)
    if verb == "close":
        return cmd_close(adapter, prog, rest)
    if verb == "worktree":
        return cmd_worktree(adapter, prog, rest)
    if verb == "handover-check":
        return cmd_handover_check(adapter, prog, rest)
    if verb == "correction":
        return cmd_correction(adapter, prog, rest)
    if verb == "verdict":
        return cmd_verdict(adapter, prog, rest)
    return cmd_successor(adapter, prog, rest)
