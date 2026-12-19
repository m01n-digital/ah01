"""Persistent run storage: run id, manifest, window binding, archive with an allow list, index and the
per-project brief memory.

A run is one piece of work of one conductor. It lives in <state>/runs/<run-id>/ (the bus directory,
exported as $BUS_DIR) and holds the protocol files: brief.md, decisions.md, board.md, task-<name>.md,
result-<name>.md, handover.md. Everything volatile sits in <bus>/.runtime/.

This module knows nothing about Rex. Paths are resolved in core.resolve_bus_dir.
"""
import contextlib
import datetime
import errno
import fcntl
import fnmatch
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import tempfile
import time
import unicodedata

from . import __version__, config, protocol
from .i18n import t

SCHEMA_VERSION = 1
WORK = "work"                       # <state>/work/<run-id>: $WORK_DIR, next to runs/, survives a restart
LEGACY_WORK_ROOT = "/tmp/ah01-work"  # $WORK_DIR up to 0.2.17: emptied by every restart, never used for new data
MANIFEST = ".session.json"
RUNTIME = ".runtime"
CTX_DIR = ".ctx"  # context state per session, inside the runtime directory
MAX_ATTACHMENT_FILE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_DEPTH = 32
MAX_MANIFEST_BYTES = 1024 * 1024
STALE_AFTER_S = 24 * 3600
ALLOWED_EXACT = frozenset({protocol.BRIEF_FILE, protocol.BOARD_FILE, protocol.DECISIONS_FILE, MANIFEST,
                           protocol.EVENTS_FILE, protocol.HANDOVER_STATE_FILE,
                           *protocol.BRIEF_ALIASES, *protocol.BOARD_ALIASES})
ALLOWED_PATTERNS = ("task-*.md", "result-*.md", "handover*.md")
ATTACHMENTS = "attachments"
PROJECT_FALLBACK = "project"
TEMPLATE_HEADER = re.compile(r"^<!--\s*Template from .*-->\s*$")
GENERIC_TOPICS = {"ah01", "board", "brief", "tasks", "open items", "todo", "todos", "offen", "steckbrief",
                  "aufgaben", "offene punkte", "heute", "today", "dringend", "urgent", "später",
                  "spaeter", "later", "erledigt", "done", "backlog", "notizen", "notes", "allgemein",
                  "general", "next", "nächste schritte", "naechste schritte", "open", "in progress",
                  "in arbeit", "wichtig", "important"}
# Names that say nothing about the work: a shell, a terminal default, the catch-all folders. They never
# become a run name or a name in projects/.
GENERIC_NAMES = {"zsh", "bash", "fish", "sh", "dash", "ksh", "terminal", "default", "project", "projects",
                 "projekt", "projekte", "conductor", "dirigent", "home", "main", "window", "shell"}
GENERIC_NAME_PATTERN = re.compile(
    r"(?:(?:window|block):.*|(?:window|fenster|tab|session|block|shell|terminal)"
    r"(?:[\s:_-]*(?:\d+|[0-9a-f][0-9a-f-]{7,}))?)", re.I)
SLUG_LENGTH = 28
LEGACY_SLUG_LENGTH = 12         # slug length of ah01 up to 0.2.6; its brief templates are filed under it
PROJECTS = "projects"           # <state>/projects/: human readable symlinks to runs/<run-id>
SYNC_MARK = ".projects.synced"   # <state>/: the first full sync of projects/ went through
LOCK_TRIES = 4                 # a busy projects/ lock is tried this often, LOCK_PAUSE_S apart, then skipped
LOCK_PAUSE_S = 0.02
LEFTOVER = re.compile(r"\.removing-[0-9a-f]{16}")   # exactly the temporary names _remove_own_link makes
LINK_TARGET = re.compile(r"\.\./runs/([^/\\\x00]+)")
INDEX_HEADER = "# ah01 runs\n\n| Date | Project | Topic | Path |\n|---|---|---|---|\n"


class RunError(RuntimeError):
    """A run cannot be created, continued or archived."""


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------

def dry_run(env=None):
    env = os.environ if env is None else env
    return env.get("AH01_DRY_RUN") == "1"


def state_dir(env=None):
    """Base directory of the storage: $AH01_STATE_DIR, otherwise $XDG_STATE_HOME/ah01, otherwise
    ~/.local/state/ah01."""
    env = os.environ if env is None else env
    explicit = env.get("AH01_STATE_DIR")
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    base = env.get("XDG_STATE_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"),
                                                     ".local", "state")
    return os.path.join(base, "ah01")


def runs_dir(state):
    return os.path.join(state, "runs")


def projects_dir(state):
    """<state>/projects/: symlinks with human readable names to the runs. runs/ itself never changes."""
    return os.path.join(state, PROJECTS)


def default_work_root(env=None):
    """<state>/work: the work root without $AH01_WORK_ROOT. It lies next to runs/ and, unlike /tmp,
    survives a restart of the machine (--park, --resume-all)."""
    return os.path.join(state_dir(env), WORK)


def work_dir(bus_dir, env=None):
    """$WORK_DIR of a run: <work root>/<run-id>, for builds, clones and other heavy scratch material.
    The work root is $AH01_WORK_ROOT, otherwise <state>/work (default_work_root).

    Always absolute. A relative $AH01_WORK_ROOT (or one starting with ~) counts from the home
    directory, never from the current folder: the conductor that spawns a worker and the worker that
    already runs inside its work folder have to arrive at the same path."""
    env = os.environ if env is None else env
    root = env.get("AH01_WORK_ROOT") or default_work_root(env)
    home = env.get("HOME") or os.path.expanduser("~")
    if root == "~" or root.startswith("~/"):
        root = home + root[1:]
    root = os.path.normpath(os.path.join(home, root))   # an absolute root stays as it is
    return os.path.join(root, os.path.basename(os.path.normpath(bus_dir)) or "default")


def legacy_work_dir(bus_dir):
    """Where $WORK_DIR of this run lay up to 0.2.17: /tmp/ah01-work/<run-id>. Only read, never created."""
    return os.path.join(LEGACY_WORK_ROOT, os.path.basename(os.path.normpath(bus_dir)) or "default")


# macOS system aliases: /tmp, /var and /etc are symlinks to /private/..., allowed as first path component only
SYSTEM_ALIASES = {"/tmp": "/private/tmp", "/var": "/private/var", "/etc": "/private/etc"}


def symlink_on_path(path):
    """The first symlink among the existing components of the absolute `path` (the folder itself
    included), or None. The macOS system aliases /tmp, /var and /etc count as real folders when they are
    the first component and point exactly at /private/... (as in worktree.canonical)."""
    parts = [part for part in os.path.normpath(os.path.abspath(path)).split(os.sep) if part]
    current = os.sep
    for index, part in enumerate(parts):
        current = os.path.join(current, part)
        if os.path.islink(current):
            target = SYSTEM_ALIASES.get(current) if index == 0 else None
            if not target or os.path.realpath(current) != target:
                return current
            current = target
        elif not os.path.lexists(current):
            return None
    return None


def _private_mkdir(path):
    """Creates the folder `path` with mode 0700, independent of the umask. Its parent must exist."""
    os.mkdir(path, 0o700)
    os.chmod(path, 0o700)


def ensure_work_dir(path):
    """Creates $WORK_DIR `path` (and missing parents) and checks it: no symlink on the whole way (besides
    the macOS system aliases, see symlink_on_path), a real folder of this user. Folders created here and an
    existing $WORK_DIR of this user get mode 0700, whatever the umask. Returns the path; raises OSError
    otherwise and then creates nothing through a symlink."""
    path = os.path.normpath(os.path.abspath(path))
    link = symlink_on_path(path)
    if link:
        raise OSError(errno.ELOOP, t("$WORK_DIR {path} leads through the symlink {link}.", path=path, link=link))
    missing, parent = [], path
    while not os.path.lexists(parent) and os.path.dirname(parent) != parent:
        missing.append(parent)
        parent = os.path.dirname(parent)
    for folder in reversed(missing):
        try:
            _private_mkdir(folder)
        except FileExistsError:
            pass   # created at the same time by another process: the checks below decide
        link = symlink_on_path(folder)
        if link:
            raise OSError(errno.ELOOP, t("$WORK_DIR {path} leads through the symlink {link}.", path=path, link=link))
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(errno.ENOTDIR, t("$WORK_DIR {path} is not a real folder.", path=path))
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise OSError(errno.EPERM, t("$WORK_DIR {path} belongs to another user.", path=path))
    if stat.S_IMODE(info.st_mode) != 0o700:
        os.chmod(path, 0o700)
    return path


def runtime_path(bus_dir, name):
    """Path of a runtime file of the run (workers.json, quota.json, active-handover.txt, ...)."""
    return os.path.join(bus_dir, RUNTIME, name)


# The previous conductor of a handover (written by --successor). It stays until its block is closed and
# its late user input is delivered: a successful --close removes it; once Rex proves the block is gone,
# --close and --watch remove it when no late message is left, else they only mark it closed (closed_at:
# nothing reminds of the window any more) and --handover-check delivers the late messages and removes it.
# Every write and every removal runs under the run lock (locked_run), so a cleanup never removes a newer
# handover that was written meanwhile. Without the file nothing reminds the successor of an old window.
PREVIOUS_CONDUCTOR_FILE = "previous-conductor.json"
PREVIOUS_LOCK_TIMEOUT_S = 2.0   # a cleanup that does not get the run lock in time changes nothing
# What makes a record the same handover: a newer handover always has a newer handover time.
_HANDOVER_IDENTITY = ("conductor_block_id", "session_id", "handover_file", "handover_mtime", "handover_mtime_ns")


def read_previous_conductor(bus_dir):
    """The stored predecessor record of the run, {} when there is none. A plain file read."""
    if not bus_dir:
        return {}
    return _read_json(runtime_path(bus_dir, PREVIOUS_CONDUCTOR_FILE)) or {}


def write_previous_conductor(bus_dir, record):
    """Writes the predecessor record under the run lock (waits for it like every writer of the run): a
    cleanup that is still running finishes first and never removes this record afterwards. A caller that
    already holds the run lock (the Solo split) writes the file itself. False when the run lock could not
    be opened: then nothing is written (never an unlocked swap), and the caller stops the handover."""
    with locked_run(bus_dir) as locked:
        if not locked:
            return False
        write_atomic(runtime_path(bus_dir, PREVIOUS_CONDUCTOR_FILE), json.dumps(record, ensure_ascii=False))
        return True


def open_previous_conductor(bus_dir, own_block=None, session_id=None):
    """The predecessor record when it names an old conductor block this session still has to close, else
    None. Not open: no block id, a record marked closed, the own block (the old conductor itself), another
    split target (Solo: target_block_id) or another Rex session. A plain file read, no Rex call."""
    previous = read_previous_conductor(bus_dir)
    block = previous.get("conductor_block_id")
    if not isinstance(block, str) or not block.strip() or previous.get("closed") or previous.get("closed_at"):
        return None
    if own_block and block == own_block:
        return None
    target = previous.get("target_block_id")
    if own_block and isinstance(target, str) and target and target != own_block:
        return None
    stored_session = previous.get("session_id")
    if session_id and isinstance(stored_session, str) and stored_session and stored_session != session_id:
        return None
    return previous


def previous_conductor_denial(previous, manifest, caller):
    """Why `caller` ({"block_id", "session_id", "worker"}) may not clean up the predecessor record, or None.

    Allowed only for the successor: never a worker, never the old block itself or a caller without a
    block, never another Rex session. A Solo record (source_mode solo or a split target) is kept until its
    target has taken over the run (the manifest names it as conductor) and the caller is that target: the
    Solo start (claim_solo) needs the record to take over."""
    caller = caller or {}
    block = previous.get("conductor_block_id")
    own = caller.get("block_id")
    if caller.get("worker"):
        return "worker"
    if not own or own == block:
        return "own block"
    stored_session = previous.get("session_id")
    if stored_session and stored_session != caller.get("session_id"):
        return "other session"
    target = previous.get("target_block_id")
    if previous.get("source_mode") == "solo" or target:
        if not target or (manifest or {}).get("conductor_block_id") != target or own != target:
            return "solo target has not taken over"
    return None


def _settle_previous_conductor(bus_dir, block, caller, expected, change):
    """Runs `change(path, record)` under the run lock when the record still names `block` (and is the same
    handover as `expected`) and `caller` may clean it up. True when it ran. Without the lock, in a dry run,
    for a newer handover or a caller without the right nothing happens."""
    if not bus_dir or not block or dry_run():
        return False
    with locked_run(bus_dir, timeout=PREVIOUS_LOCK_TIMEOUT_S) as locked:
        if not locked:
            return False
        previous = read_previous_conductor(bus_dir)
        if previous.get("conductor_block_id") != block:
            return False
        if expected is not None and any(previous.get(key) != expected.get(key) for key in _HANDOVER_IDENTITY):
            return False
        if previous_conductor_denial(previous, read_manifest(bus_dir), caller):
            return False
        try:
            change(runtime_path(bus_dir, PREVIOUS_CONDUCTOR_FILE), previous)
            return True
        except OSError:
            return False


def clear_previous_conductor(bus_dir, block, caller, expected=None):
    """Removes the predecessor record once its block is closed, see _settle_previous_conductor. True when
    a record was removed."""
    return _settle_previous_conductor(bus_dir, block, caller, expected, lambda path, _: os.unlink(path))


def mark_previous_conductor_closed(bus_dir, block, caller, expected=None):
    """Marks the record of a block closed by hand (closed_at) while late user messages still wait for the
    successor: the hook and --watch no longer remind of the window, --handover-check still delivers them."""
    def mark(path, previous):
        previous.setdefault("closed_at", iso(time.time()))
        write_atomic(path, json.dumps(previous, ensure_ascii=False))
    return _settle_previous_conductor(bus_dir, block, caller, expected, mark)


def iso(ts):
    return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def epoch(value):
    """Unix seconds of a moment that a client reports: a number of seconds, or an ISO timestamp that
    names its time zone ("Z" and shortened fractions included). Anything else is None."""
    if isinstance(value, str):
        try:
            raw = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6],
                         value.strip().replace("Z", "+00:00"), count=1)
            moment = datetime.datetime.fromisoformat(raw)
            return moment.timestamp() if moment.tzinfo is not None else None
        except (ValueError, OverflowError):
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):   # an integer too large for a float
        return None
    return value if math.isfinite(value) and value > 0 else None


def clock(ts, now=None):
    """A moment as compact local time for a one-line hint: HH:MM within the next 24 hours, otherwise
    with its date."""
    now = time.time() if now is None else now
    return time.strftime("%H:%M" if 0 <= ts - now < 86400 else "%Y-%m-%d %H:%M", time.localtime(ts))


def write_atomic(path, text, mode=0o600):
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_regular(path, max_bytes, dir_fd=None):
    """Content of a regular file without following a symlink, or None (missing, symlink, too large,
    unreadable, or a FIFO or device: opened without blocking and checked before anything is read). With
    `dir_fd` the path is relative to that open directory."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0),
                     dir_fd=dir_fd)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        parts, rest = [], max_bytes + 1
        while rest > 0:
            block = os.read(fd, min(65536, rest))
            if not block:
                break
            parts.append(block)
            rest -= len(block)
        data = b"".join(parts)
        return None if len(data) > max_bytes else data
    except OSError:
        return None
    finally:
        os.close(fd)


def _read_json(path, dir_fd=None):
    data = read_regular(path, MAX_MANIFEST_BYTES, dir_fd)
    if data is None:
        return None
    try:
        parsed = json.loads(data.decode("utf-8"))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


# ---------------------------------------------------------------------------
# Context state per session (.runtime/.ctx/)
# ---------------------------------------------------------------------------

def ctx_key(role, name, block_id):
    """File key of a context state: worker `<name>`, conductor `_conductor-<block>`. Otherwise None."""
    def safe(value):
        return re.sub(r"[^A-Za-z0-9._-]", "_", str(value))[:120]

    if role == "worker" and name:
        return safe(name)
    if role in ("conductor", "solo") and block_id:
        return "_conductor-" + safe(block_id)
    return None


def ctx_path(bus_dir, key):
    return runtime_path(bus_dir, os.path.join(CTX_DIR, f"{key}.json"))


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:   # an integer too large for a float
        return None


def ctx_entry(agent, role, name, block_id, session_id, used=None, limit=None, percent=None, source="none",
              measured_at=None, **paths):
    """A context state in the common format. Never an estimate: without a measured percentage and
    without a counter with a real denominator, status is "unknown" and percent_used is None.

    A Claude measurement is bound to its session only through the session id. Without the id it cannot
    be attributed to a session, so the entry stays without numbers and "unknown"."""
    session_id = str(session_id or "").strip()
    if agent == "claude" and not session_id:
        used = limit = percent = None
    used, limit, percent = _number(used), _number(limit), _number(percent)
    used = int(used) if used is not None and used >= 0 else None
    limit = int(limit) if limit is not None and limit > 0 else None
    if percent is None and used is not None and limit:
        percent = used / limit * 100
    percent = round(float(percent), 1) if percent is not None and percent >= 0 else None
    entry = {"agent": agent, "role": role, "name": name or "", "block_id": block_id or "",
             "session_id": session_id, "used": used, "limit": limit, "percent_used": percent,
             "status": "ok" if percent is not None else "unknown",
             "source": source if percent is not None or used is not None else "none",
             "measured_at": measured_at or datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    entry.update({k: v for k, v in paths.items() if k in ("transcript_path", "rollout_path") and v})
    if isinstance(paths.get("model"), str) and paths["model"]:
        entry["model"] = paths["model"]   # the model the session started with (Pi: "provider/id")
    return entry


def read_ctx(bus_dir, key):
    """Stored context state or None. Read only."""
    if not bus_dir or not key:
        return None
    try:
        with open(ctx_path(bus_dir, key), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def model_stamp(entry):
    """The transcript stamp (mtime_ns, size) the stored model of a context entry was read at, or None: the
    one the hook stored with the model (model_mtime_ns, model_size), otherwise the one of the status line
    measurement (transcript_mtime_ns, transcript_size). None means: no proof the model is still current."""
    if not isinstance(entry, dict):
        return None
    for names in (("model_mtime_ns", "model_size"), ("transcript_mtime_ns", "transcript_size")):
        mtime, size = entry.get(names[0]), entry.get(names[1])
        if (isinstance(mtime, int) and not isinstance(mtime, bool) and isinstance(size, int)
                and not isinstance(size, bool)):
            return (mtime, size)
    return None


def write_ctx(bus_dir, key, entry, record_activity=True):
    """Writes the context state atomically. False in a dry run, without a bus directory and for
    archived runs. record_activity=False keeps the write from counting as work in the run: a status line
    that only repeats itself in an idle session."""
    if not bus_dir or not key or dry_run() or not os.path.isdir(bus_dir):
        return False
    if (read_manifest(bus_dir) or {}).get("status") == "archived":
        return False
    try:
        write_atomic(ctx_path(bus_dir, key), json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        return False
    if record_activity:
        _record_ctx_activity(bus_dir)   # a hook or a status line with progress in the run: real work
    return True


def _record_ctx_activity(bus_dir):
    return record_activity(bus_dir)   # write_ctx's parameter of the same name hides the function there


# ---------------------------------------------------------------------------
# Time of a run: since its start and the time it was actively worked on (.runtime/activity.json)
# ---------------------------------------------------------------------------

ACTIVITY_FILE = "activity.json"
ACTIVITY_LOCK = "activity.lock"
ACTIVITY_IDLE_GAP_S = 300          # a longer gap between two signals is a break or a night: it never counts
ACTIVITY_MAX_BYTES = 4096
ACTIVITY_LOCK_PAUSES_S = (0.01, 0.02, 0.04, 0.08, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1)   # about one second
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)


def _seconds(value):
    """A finite, non-negative number of seconds, otherwise None (bool, NaN, inf, numbers too large for a
    float and text included)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _open_runtime(bus_dir, create=False):
    """(fd of the run folder, fd of its .runtime/) or None. Neither is ever a symlink: both are opened with
    O_NOFOLLOW | O_DIRECTORY, and everything in .runtime/ is then reached through its descriptor only, so a
    link cannot lead a read or a write out of the run. create=True makes .runtime/ (0700) if it is missing.
    The caller closes both descriptors."""
    try:
        bus_fd = os.open(bus_dir, _DIR_FLAGS)
    except (OSError, TypeError, ValueError):
        return None
    try:
        try:
            rt_fd = os.open(RUNTIME, _DIR_FLAGS, dir_fd=bus_fd)
        except FileNotFoundError:
            if not create:
                raise
            try:
                os.mkdir(RUNTIME, 0o700, dir_fd=bus_fd)
            except FileExistsError:
                pass   # made just now by another process, or a symlink: the open below decides
            rt_fd = os.open(RUNTIME, _DIR_FLAGS, dir_fd=bus_fd)
    except OSError:
        os.close(bus_fd)
        return None
    return bus_fd, rt_fd


def is_archived(bus_dir):
    """True if the manifest of the run says it is archived. Read only."""
    return (read_manifest(bus_dir) or {}).get("status") == "archived"


def private_runtime_dir(bus_dir, name):
    """Path of a folder of its own in .runtime/ (mode 0700), made if it is missing. Neither .runtime/ nor
    the folder may be a symlink: both are opened with O_NOFOLLOW, and anything else raises OSError. An
    archived run is refused before anything is made: it never gets a new .runtime/."""
    if not name or os.sep in name or name in (".", ".."):
        raise OSError(errno.EINVAL, "not a plain folder name", name)
    if is_archived(bus_dir):
        raise OSError(errno.EPERM, "the run is archived", bus_dir)
    opened = _open_runtime(bus_dir, create=True)
    if opened is None:
        raise OSError(errno.ENOENT, "the run folder or its .runtime/ cannot be opened safely", bus_dir)
    bus_fd, rt_fd = opened
    try:
        try:
            os.mkdir(name, 0o700, dir_fd=rt_fd)
        except FileExistsError:
            pass   # there already, or a symlink: the open below decides
        fd = os.open(name, _DIR_FLAGS, dir_fd=rt_fd)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)
    finally:
        os.close(rt_fd)
        os.close(bus_fd)
    return runtime_path(bus_dir, name)


def _manifest_active(manifest):
    """The active seconds an archived run keeps in its manifest (see archive), otherwise 0.0."""
    return _seconds((manifest or {}).get("active_seconds")) or 0.0


def _read_activity_in(rt_fd):
    """(active seconds, moment of the last signal or None) from activity.json in the open .runtime/.
    Missing, unreadable or broken values count as nothing: 0.0 seconds and no last signal."""
    data = read_regular(ACTIVITY_FILE, ACTIVITY_MAX_BYTES, dir_fd=rt_fd)
    try:
        parsed = json.loads(data.decode("utf-8")) if data is not None else None
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return 0.0, None
    last = _seconds(parsed.get("last_ts"))
    return _seconds(parsed.get("active_seconds")) or 0.0, last if last else None


def _read_activity(bus_dir):
    """(active seconds, moment of the last signal or None) of .runtime/activity.json. Read only, never
    through a symlink; without the file or its folder 0.0 and None."""
    fds = _open_runtime(bus_dir) if bus_dir else None
    if fds is None:
        return 0.0, None
    try:
        return _read_activity_in(fds[1])
    finally:
        for fd in fds:
            os.close(fd)


def _activity_lock(rt_fd):
    """An open, locked descriptor of activity.lock in the open .runtime/, or None when it stays busy for
    about a second. Never a symlink or anything but a regular file, and always mode 0600."""
    fd = os.open(ACTIVITY_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0),
                 0o600, dir_fd=rt_fd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "not a regular file", ACTIVITY_LOCK)
        if st.st_mode & 0o077:
            os.fchmod(fd, 0o600)   # an older or foreign lock file with wider rights is narrowed first
        for pause in ACTIVITY_LOCK_PAUSES_S + (None,):
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if pause is not None:
                    time.sleep(pause)
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    return None


def _write_activity_in(rt_fd, text):
    """Replaces activity.json in the open .runtime/ atomically: a new temporary file (0600, never through a
    link) and a rename, both bound to the descriptor."""
    tmp = f"{ACTIVITY_FILE}.{secrets.token_hex(8)}.tmp"
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600,
                 dir_fd=rt_fd)
    try:
        try:
            os.fchmod(fd, 0o600)
            data = text.encode("utf-8")
            while data:
                data = data[os.write(fd, data):]
        finally:
            os.close(fd)
        os.replace(tmp, ACTIVITY_FILE, src_dir_fd=rt_fd, dst_dir_fd=rt_fd)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=rt_fd)
        except OSError:
            pass
        raise


def record_activity(bus_dir, now=None, env=None):
    """A sign of real work in the run (a hook, a status line with progress, a command, a working worker):
    adds the time since the last sign, if it is at most ACTIVITY_IDLE_GAP_S. A longer gap starts a new
    stretch and adds nothing, so breaks and nights never count. The sum only grows, also when the clock
    goes back. A run that was archived and continued goes on from the active time its manifest kept.

    Every sign is written at once, from every source alike (the board and the collector too, while a
    registered worker works): no source keeps a moment to itself that another one could not see, so none is
    lost at the five-minute border.

    Returns True if the file was written. Never raises: False in a session with AH01_ISOLATED=1, in a dry
    run, without a run folder, for an archived run (which never gets a new .runtime/), and on any error."""
    try:
        return _record_activity(bus_dir, now, os.environ if env is None else env)
    except Exception:
        return False


def _record_activity(bus_dir, now, env):
    if (env.get("AH01_ISOLATED") or "").strip() == "1":
        return False   # an isolated session never counts for the run it happens to sit in
    now = time.time() if now is None else _seconds(now)
    if not bus_dir or not now or dry_run(env):
        return False
    fds = _open_runtime(bus_dir)
    if fds is None:
        # .runtime/ is only made next to the readable manifest of a run that is not archived: without a run,
        # and for a refused sign in an archived run, not one bit is written.
        try:
            bus_fd = os.open(bus_dir, _DIR_FLAGS)
        except OSError:
            return False
        try:
            manifest = read_manifest(bus_dir, dir_fd=bus_fd)
        finally:
            os.close(bus_fd)
        if manifest is None or manifest.get("status") == "archived":
            return False
        fds = _open_runtime(bus_dir, create=True)
        if fds is None:
            return False
    bus_fd, rt_fd = fds
    try:
        manifest = read_manifest(bus_dir, dir_fd=bus_fd)
        if manifest is None or manifest.get("status") == "archived":
            return False
        lock = _activity_lock(rt_fd)
        if lock is None:
            return False
        try:
            active, last = _read_activity_in(rt_fd)   # under the lock: another process may have written
            active = max(active, _manifest_active(manifest))   # continued after an archive: go on from there
            if last is not None:
                delta = now - last
                if delta <= 0:
                    return False   # the same moment again, or the clock went back: never count backwards
                if delta <= ACTIVITY_IDLE_GAP_S:
                    active += delta
            state = {"schema_version": 1, "active_seconds": round(active, 3), "last_ts": now,
                     "updated_at": iso(now)}
            _write_activity_in(rt_fd, json.dumps(state) + "\n")
            return True
        finally:
            os.close(lock)
    finally:
        os.close(rt_fd)
        os.close(bus_fd)


def read_run_timing(bus_dir, now=None):
    """{"total_s": seconds since the start of the run, "active_s": seconds actively worked} or None without a
    run folder whose .session.json names its start. Read only. Without activity.json active_s is what the
    manifest kept at an archiving, otherwise 0.0: an older run starts honestly at zero. Nothing is added for
    the time since the last sign, so the count stands still in a break. An archived run counts its time up
    to the archiving."""
    manifest = read_manifest(bus_dir) if bus_dir else None
    if not manifest:
        return None
    start = epoch(manifest.get("created_ts")) or epoch(manifest.get("created_at"))
    if start is None:
        return None
    now = time.time() if now is None else (_seconds(now) or 0.0)
    end = now
    if manifest.get("status") == "archived":
        end = min(now, epoch(manifest.get("archived_ts")) or epoch(manifest.get("archived_at")) or now)
    total = max(0.0, end - start)
    active = max(_read_activity(bus_dir)[0], _manifest_active(manifest))
    return {"total_s": total, "active_s": min(active, total)}


# ---------------------------------------------------------------------------
# Project and run id
# ---------------------------------------------------------------------------

def slug(name, length=SLUG_LENGTH):
    """Readable name from [a-z0-9-], at most `length` characters (28), no dashes at the ends.
    Empty -> 'project'."""
    text = unicodedata.normalize("NFKD", (name or "").replace("ß", "ss"))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:length].strip("-")
    return text or PROJECT_FALLBACK


def project(cwd, home=None):
    """(project name, slug, root directory) from the git root of cwd, otherwise from cwd itself."""
    home = os.path.realpath(home or os.path.expanduser("~"))
    cwd = os.path.realpath(cwd) if cwd else ""
    if not cwd or cwd == home or cwd == os.sep:
        return PROJECT_FALLBACK, PROJECT_FALLBACK, None
    root, folder = cwd, cwd
    while True:
        if os.path.lexists(os.path.join(folder, ".git")):
            if folder != home:
                root = folder
            break
        parent = os.path.dirname(folder)
        if parent == folder or folder == home:
            break
        folder = parent
    name = os.path.basename(root) or PROJECT_FALLBACK
    return name, slug(name), root


def usable_name(raw, allow=()):
    """A name a person gave something (a tab, --name, a heading), cleaned for use as a run name, or "".
    Empty text, a shell or terminal default ("zsh", "Terminal", "window 3"), the catch-all names
    ("project", "projects") and the generic headings of a board count as no name at all. `allow` lists
    generic headings that are fine here (the name of a folder may be "ah01", a heading may not)."""
    text = " ".join(clean_topic(str(raw or "")).replace("|", "/").split())
    low = text.casefold()
    if not text or (low in GENERIC_TOPICS and low not in allow) or low in GENERIC_NAMES \
            or GENERIC_NAME_PATTERN.fullmatch(text) or not re.search(r"[^\W_]", text):
        return ""
    return text[:80].rstrip() if safe_link_name(text[:80]) else ""


def is_container_root(root):
    """True for a folder that holds several projects (or none that can be told): ~/Projects, the home
    folder (root None) and anything the scan cannot judge. Such a folder says nothing about the work."""
    return _is_workspace_container(root)


def _stamp(ts):
    return time.strftime("%Y%m%d-%H%M", time.localtime(ts))


def plan_run(state, project_slug, now=None):
    """Run id for a dry run: computed from minute and slug, free of collisions, without a directory."""
    stamp = _stamp(time.time() if now is None else now)
    n = 0
    while True:
        hex4 = hashlib.sha1(f"{stamp}-{project_slug}-{n}".encode()).hexdigest()[:4]
        run_dir = os.path.join(runs_dir(state), f"{stamp}-{project_slug}-{hex4}")
        if not os.path.lexists(run_dir):
            return os.path.basename(run_dir), run_dir
        n += 1


def create_run(state, project_slug, now=None, rand=None):
    """Creates runs/<YYYYMMDD-HHMM>-<slug>-<4hex> atomically. If the directory exists, it draws again."""
    rand = rand or (lambda: secrets.token_hex(2))
    stamp = _stamp(time.time() if now is None else now)
    os.makedirs(runs_dir(state), mode=0o700, exist_ok=True)
    for _ in range(100000):
        run_id = f"{stamp}-{project_slug}-{rand()}"
        run_dir = os.path.join(runs_dir(state), run_id)
        try:
            os.mkdir(run_dir, 0o700)
        except FileExistsError:
            continue
        return run_id, run_dir
    raise RunError(t("No free run directory found for {name}.", name=f"{stamp}-{project_slug}"))


# ---------------------------------------------------------------------------
# Manifest and window binding
# ---------------------------------------------------------------------------

def read_manifest(run_dir, dir_fd=None):
    """The manifest of a run. With `dir_fd` (the run directory, open) it is read relative to that."""
    if dir_fd is not None:
        return _read_json(MANIFEST, dir_fd)
    return _read_json(os.path.join(run_dir, MANIFEST)) if run_dir else None


def write_manifest(run_dir, manifest):
    write_atomic(os.path.join(run_dir, MANIFEST), json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


@contextlib.contextmanager
def locked_run(run_dir, timeout=None):
    """Exclusive lock on the run directory. Without `timeout` it waits as long as it takes; with `timeout`
    (seconds) it yields False when the lock was not free in time, and the caller then changes nothing."""
    try:
        lock = os.open(run_dir, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        yield False
        return
    try:
        if timeout is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            deadline = time.monotonic() + max(0.0, timeout)
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN) or time.monotonic() >= deadline:
                        yield False
                        return
                time.sleep(0.02)
        yield True
    finally:
        os.close(lock)


def update_manifest(run_dir, **fields):
    """Read-modify-write of the manifest under a lock on the run directory. Without a manifest nothing
    happens. Returns the manifest or None."""
    with locked_run(run_dir) as locked:
        if not locked:
            return None
        manifest = read_manifest(run_dir)
        if manifest is None:
            return None
        if any(manifest.get(k) != v for k, v in fields.items()):
            manifest.update(fields)
            write_manifest(run_dir, manifest)
        return manifest


def new_manifest(run_id, name, project_slug, root, ctx, cwd, agent, now, previous_run=None, model=None,
                 effort=None, mode="team"):
    return {
        "schema_version": SCHEMA_VERSION, "mode": mode, "run_id": run_id, "project": name, "project_slug": project_slug,
        "project_root": root, "status": "active", "created_at": iso(now), "created_ts": now,
        "archived_at": None, "host": "rex", "session_id": ctx.get("session_id") or "",
        "window_id": ctx.get("window_id") or "", "conductor_block_id": ctx.get("block_id") or "",
        "conductor_pid": os.getpid(), "cwd": cwd, "agent": agent, "model": model, "effort": effort,
        "previous_run": previous_run, "ah01_version": __version__,
    }


def binding_path(state, window_id):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", window_id or "default")
    return os.path.join(state, "bindings", f"{safe}.json")


def read_binding(state, window_id):
    """Which run a Rex window belongs to: dict with bus_dir and run_id, or None."""
    binding = _read_json(binding_path(state, window_id))
    return binding if binding and binding.get("bus_dir") else None


def write_binding(state, window_id, run_id, bus_dir, session_id=""):
    """Writes bindings/<window>.json under a lock and atomically."""
    folder = os.path.join(state, "bindings")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    lock = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        binding = {"run_id": run_id, "bus_dir": bus_dir, "session_id": session_id or "",
                   "window_id": window_id or "", "updated_at": iso(time.time())}
        write_atomic(binding_path(state, window_id), json.dumps(binding, ensure_ascii=False, indent=2) + "\n")
        return binding
    finally:
        os.close(lock)


# ---------------------------------------------------------------------------
# Brief memory: the brief of the last archived run of a project seeds the next one
# ---------------------------------------------------------------------------

def template_path(state, project_slug):
    return os.path.join(state, "briefs", f"{project_slug}.md")


def _open_runs_in(state_fd):
    """runs/ below an open state directory as a directory descriptor, opened without following a symlink
    (ELOOP if runs/ is one). FileNotFoundError if runs/ does not exist yet. The caller closes it."""
    return os.open("runs", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                   dir_fd=state_fd)


def _open_runs(state):
    """runs/ of a state directory (see _open_runs_in)."""
    state_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return _open_runs_in(state_fd)
    finally:
        os.close(state_fd)


def _open_runs_or_none(state):
    """runs/ opened for real (see _open_runs), or None if it does not exist yet. Any other failure
    (a symlink, no permission) raises OSError."""
    try:
        return _open_runs(state)
    except FileNotFoundError:
        return None


def _same_dir(parent_fd, name, fd):
    """True if parent/<name> still is a real directory (lstat, never followed) and the very one that `fd` is
    open on (same device and inode). False once it was swapped for a symlink or another folder."""
    try:
        now, opened = os.lstat(name, dir_fd=parent_fd), os.fstat(fd)
    except OSError:
        return False
    return stat.S_ISDIR(now.st_mode) and (now.st_dev, now.st_ino) == (opened.st_dev, opened.st_ino)


def _run_kind(runs_fd, name):
    """True: runs/<name> is a real directory. False: it is no run (gone, a file, a symlink: lstat, never
    followed). None: unknown (permission or I/O error): the caller must neither link nor unlink on it."""
    try:
        return stat.S_ISDIR(os.lstat(name, dir_fd=runs_fd).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as exc:
        return False if exc.errno == errno.ENAMETOOLONG else None


def _open_run(runs_fd, run_id):
    """runs/<run-id> as a directory descriptor, opened relative to the open runs/ and without following a
    symlink. The caller closes it."""
    return os.open(run_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                   dir_fd=runs_fd)


def all_runs(state):
    """(run_dir, manifest) of all runs with a readable manifest. Read only. A runs/ that is a symlink or
    cannot be read has no runs here, a run that cannot be judged is left out. Every manifest is read
    through the open runs/ and the run opened relative to it: no path is resolved a second time."""
    out = []
    try:
        runs_fd = _open_runs_or_none(state)
        if runs_fd is None:
            return []
        try:
            for name in sorted(os.listdir(runs_fd)):
                if not _run_kind(runs_fd, name):
                    continue
                try:
                    run_fd = _open_run(runs_fd, name)
                except OSError:
                    continue
                try:
                    manifest = read_manifest(None, run_fd)
                finally:
                    os.close(run_fd)
                if manifest is not None:
                    out.append((os.path.join(runs_dir(state), name), manifest))
        finally:
            os.close(runs_fd)
    except OSError:
        return []
    return out


def _without_template_header(text):
    lines = text.split("\n")
    while lines and TEMPLATE_HEADER.match(lines[0]):
        lines.pop(0)
        if lines and not lines[0].strip():
            lines.pop(0)
    return "\n".join(lines)


def _template_origin(state, project_slug):
    """Where the template file itself came from (project_root, run_id, archived_ts)."""
    return _read_json(os.path.splitext(template_path(state, project_slug))[0] + ".json") or {}


def _is_workspace_container(root):
    """Exclude ambiguous roots. Limit directory probes and fail closed on an incomplete scan."""
    if not root or not os.path.isdir(root):
        return True
    if os.path.lexists(os.path.join(root, ".git")):
        return False
    try:
        with os.scandir(root) as entries:
            for count, entry in enumerate(entries):
                if count >= 200:
                    return True
                if entry.is_dir(follow_symlinks=False):
                    try:
                        os.lstat(os.path.join(entry.path, ".git"))
                    except FileNotFoundError:
                        continue
                    return True
    except OSError:
        return True
    return False


def _template_in(state, project_slug, root):
    path = template_path(state, project_slug)
    data = read_regular(path, 512 * 1024)
    if data is None:
        return None
    origin = _template_origin(state, project_slug)
    other = origin.get("project_root")
    if not isinstance(other, str) or not os.path.isabs(other) or "\x00" in other:
        return None
    if os.path.realpath(other) != os.path.realpath(root):
        return None
    if "sha256" in origin and origin["sha256"] != hashlib.sha256(data).hexdigest():
        return None
    previous = os.path.join(runs_dir(state), origin["run_id"]) if isinstance(origin.get("run_id"), str) else None
    try:
        date = time.strftime("%Y-%m-%d", time.localtime(os.lstat(path).st_mtime))
    except OSError:
        date = time.strftime("%Y-%m-%d")
    return {"text": _without_template_header(data.decode("utf-8", errors="replace")), "previous_run": previous,
            "date": date}


def template_for(state, project_slug, root=None):
    """Brief template of the project as dict(text, previous_run, date), or None. Read only.

    A template that came from a different project directory with the same slug does not count. Slugs were
    12 characters long before they became longer: a project whose name is longer than that also finds the
    template stored under the old short key, with the same check of the project directory."""
    if _is_workspace_container(root):
        return None
    keys = [project_slug]
    legacy = project_slug[:LEGACY_SLUG_LENGTH].strip("-")
    if legacy and legacy != project_slug:
        keys.append(legacy)
    return next((found for key in keys if (found := _template_in(state, key, root))), None)


def write_template(run_dir, template):
    """Puts the template into a new run as brief.md, with a header line that asks for a check."""
    target = os.path.join(run_dir, protocol.BRIEF_FILE)
    if os.path.lexists(target):
        return False
    header = "<!-- Template from {}, previous run: {}. Check before use. -->\n".format(
        template["date"], template["previous_run"] or "unknown")
    write_atomic(target, header + template["text"], mode=0o644)
    return True


def remember_brief(state, run_dir, project_slug, when=None):
    """Stores the brief of an archived run as the template of its project. Returns the path or None.

    Nothing is written if a template from a later archived run is already there."""
    manifest = read_manifest(run_dir) or {}
    root = manifest.get("project_root")
    if not isinstance(root, str) or not os.path.isabs(root) or _is_workspace_container(root):
        return None
    data = read_regular(protocol.bus_file(run_dir, protocol.BRIEF_FILE), 512 * 1024)
    if data is None:
        return None
    when = (manifest.get("archived_ts") or 0) if when is None else when
    target = template_path(state, project_slug)
    run_id = manifest.get("run_id") or os.path.basename(run_dir)
    text = _without_template_header(data.decode("utf-8", errors="replace"))
    content = text.encode("utf-8")
    origin = {"run_id": run_id, "project_root": root, "archived_ts": when,
              "sha256": hashlib.sha256(content).hexdigest()}
    folder = os.path.dirname(target)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    with locked_run(folder) as locked:
        if not locked:
            return None
        old = _template_origin(state, project_slug)
        if os.path.lexists(target) and old.get("run_id") != run_id and (old.get("archived_ts") or 0) > when:
            return None
        # Publish the origin first: even an interrupted write cannot pair new text with a legacy origin.
        if old != origin:
            write_atomic(os.path.splitext(target)[0] + ".json", json.dumps(origin, ensure_ascii=False) + "\n")
        if read_regular(target, 512 * 1024) != content:
            write_atomic(target, text, mode=0o600)
    return target


# ---------------------------------------------------------------------------
# Index of archived runs
# ---------------------------------------------------------------------------

def clean_topic(raw):
    prefix = re.escape(config.load().conductor_prefix)
    pattern = rf"^(?:(?:(?:{prefix}|ah01)\s*·|(?:board|brief|steckbrief)\s*[:—–-])\s*)+"
    return re.sub(pattern, "", raw.strip(), flags=re.I)


def _headings(run_dir, name, through_template=False, dir_fd=None):
    """The cleaned headings of one protocol file of the run, in order. A brief that still starts with the
    template header gives none, unless through_template says to read on behind the header line."""
    data = read_regular(protocol.bus_file(run_dir, name, dir_fd), 512 * 1024, dir_fd)
    if data is None:
        return
    lines = data.decode("utf-8", errors="replace").lstrip().splitlines()
    if name == protocol.BRIEF_FILE and lines and TEMPLATE_HEADER.fullmatch(lines[0]):
        if not through_template:
            return
        lines = lines[1:]
    for line in lines:
        if line.lstrip().startswith("#"):
            text = " ".join(clean_topic(line.lstrip().lstrip("#")).replace("|", "/").split())
            if text:
                yield text[:80]


def _heading_of(run_dir, name, through_template=False, accept=None, dir_fd=None):
    """First meaningful heading of one protocol file of the run, or "". `accept` turns a heading into the
    text to use, or "" to go on to the next one; the default skips the generic headings of a board."""
    accept = accept or (lambda text: "" if text.lower() in GENERIC_TOPICS else text)
    return next((found for heading in _headings(run_dir, name, through_template, dir_fd)
                 if (found := accept(heading))), "")


def topic_of(run_dir):
    """Topic of a run: the first meaningful heading of the board, otherwise of the brief."""
    if not run_dir:
        return ""
    for name in (protocol.BOARD_FILE, protocol.BRIEF_FILE):
        if heading := _heading_of(run_dir, name):
            return heading
    return ""


def _index_line(state, manifest):
    date = str(manifest.get("created_at") or "")[:16].replace("T", " ")
    cells = [date, manifest.get("project") or "", manifest.get("topic") or "",
             os.path.join(runs_dir(state), manifest.get("run_id") or "")]
    return "| " + " | ".join(" ".join(str(c).replace("|", "/").split()) for c in cells) + " |"


def _index_write(state, lines):
    path = os.path.join(state, "index.md")
    text = INDEX_HEADER + "".join(line + "\n" for line in lines)
    if read_regular(path, 64 * 1024 * 1024) != text.encode("utf-8"):
        write_atomic(path, text, mode=0o600)


def _index_lock(state):
    os.makedirs(state, mode=0o700, exist_ok=True)
    lock = os.open(os.path.join(state, ".index.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def _index_lines(state):
    data = read_regular(os.path.join(state, "index.md"), 64 * 1024 * 1024)
    lines = {}
    for line in (data or b"").decode("utf-8", errors="replace").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| ") and len(cells) == 4 and os.path.isabs(cells[3]):
            lines[os.path.basename(cells[3])] = line
    return lines


def index_add(state, manifest):
    """Sets the line of an archived run in index.md."""
    lock = _index_lock(state)
    try:
        lines = _index_lines(state)
        lines[manifest["run_id"]] = _index_line(state, manifest)
        _index_write(state, [lines[k] for k in sorted(lines)])
    finally:
        os.close(lock)
    return True


def index_remove(state, run_id):
    lock = _index_lock(state)
    try:
        lines = _index_lines(state)
        if lines.pop(run_id, None) is not None:
            _index_write(state, [lines[k] for k in sorted(lines)])
    finally:
        os.close(lock)


# ---------------------------------------------------------------------------
# projects/: human readable symlinks to the runs (runs/ itself is never renamed)
# ---------------------------------------------------------------------------

def display_name_of(run_dir, manifest=None, dir_fd=None):
    """The human name of a run, or "" if it has none (yet): the first real heading of brief.md (a generic
    one like "# Project" is passed over for the next), then the project of the manifest (unless it is a
    catch-all like "projects"), then the first real heading of board.md, then the topic of the manifest.
    With `dir_fd` (the run directory, open) every file is read relative to it."""
    manifest = manifest if manifest is not None else (read_manifest(run_dir, dir_fd) or {})
    project_name = manifest.get("project")
    topic = manifest.get("topic")
    candidates = (lambda: _heading_of(run_dir, protocol.BRIEF_FILE, True, usable_name, dir_fd),
                  lambda: usable_name(project_name, allow=("ah01",)) if isinstance(project_name, str) else "",
                  lambda: _heading_of(run_dir, protocol.BOARD_FILE, False, usable_name, dir_fd),
                  lambda: usable_name(topic) if isinstance(topic, str) else "")
    return next((name for candidate in candidates if (name := candidate())), "")


def safe_link_name(text, max_len=64):
    """A name that is safe as one directory entry on macOS and Linux: "/", ":" and "\\" become " - ",
    control characters go, no leading dots, no space or dash at the ends, one space between words, at most
    `max_len` characters (cut at a word where that is easy) and at most 160 bytes. "" if nothing is left."""
    text = unicodedata.normalize("NFC", str(text or ""))
    text = re.sub(r"(?:\s*[/\\:]+)+\s*", " - ", text)
    text = " ".join(text.split())
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf", "Cs"))
    edges = re.compile(r"^[\s.\-]+|[\s\-]+$")
    text = edges.sub("", text)
    if len(text) > max_len:
        cut = text[:max_len]
        space = cut.rfind(" ")
        text = cut[:space] if text[max_len] != " " and space >= max_len // 2 else cut
        opened = text.rfind("(")
        if opened >= 3 and text.count("(") > text.count(")"):
            text = text[:opened]   # no half bracket at the end of a cut name
        text = text.rstrip(" -+,;:&.„“\"'([{")
    while len(text.encode("utf-8")) > 160:
        text = text[:-1]
    return edges.sub("", text)


def _run_moment(run_id, manifest):
    """(YYYY-MM-DD, HH-MM) of a run: from created_at, otherwise from the run id."""
    created = str((manifest or {}).get("created_at") or "")
    date = created[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", created[:10]) else ""
    clock_time = created[11:16].replace(":", "-") if re.fullmatch(r"\d{2}:\d{2}", created[11:16]) else ""
    stamp = re.match(r"(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(?:-|$)", run_id)
    if stamp:
        date = date or "-".join(stamp.group(1, 2, 3))
        clock_time = clock_time or "-".join(stamp.group(4, 5))
    return date or "undated", clock_time or "00-00"


def link_names(run_id, manifest, name):
    """The names a run may take in projects/, best first: with the day, with the time, with the 4 hex."""
    base = safe_link_name(name)
    if not base:
        return []
    date, moment = _run_moment(run_id, manifest)
    tail = run_id.rsplit("-", 1)[-1]
    short = tail if re.fullmatch(r"[0-9a-f]{4}", tail) else hashlib.sha1(run_id.encode()).hexdigest()[:4]
    return [f"{base} ({date})", f"{base} ({date} {moment})", f"{base} ({date} {moment} {short})"]


def _fold(name):
    """File names that macOS treats as equal (case, composed or decomposed letters) fold to one key."""
    return unicodedata.normalize("NFC", name).casefold()


def _own_target(folder_fd, entry):
    """The run id an entry of projects/ points at, if it is one of our links, otherwise None. Our link is
    a symlink (checked with lstat, never followed) whose target is exactly ../runs/<one name>."""
    try:
        if not stat.S_ISLNK(os.lstat(entry, dir_fd=folder_fd).st_mode):
            return None
        match = LINK_TARGET.fullmatch(os.readlink(entry, dir_fd=folder_fd))
    except OSError:
        return None
    return match.group(1) if match and match.group(1) not in (".", "..") else None


def _own_links(folder_fd):
    """{entry name: run id} of the entries in projects/ that this module manages. Everything else (files,
    folders, other links) is not ours."""
    own = {}
    for entry in os.listdir(folder_fd):
        run_id = _own_target(folder_fd, entry)
        if run_id:
            own[entry] = run_id
    return own


def _cut_bytes(text, limit):
    """`text` cut to at most `limit` UTF-8 bytes, never in the middle of a character."""
    return text.encode("utf-8")[:limit].decode("utf-8", errors="ignore")


def _restore_names(entry):
    """The names a moved-aside entry may come back under, best first: its own, then "<entry> (restored)" and
    counted ones (the entry cut to 200 bytes first, so that the addition cannot exceed the 255 of a file
    system), then short ones that cannot be too long."""
    prefix = _cut_bytes(entry, 200).rstrip()
    return [entry, f"{prefix} (restored)"] + [f"{prefix} (restored {n})" for n in range(2, 50)] + \
        ["restored"] + [f"restored-{n}" for n in range(2, 10)] + [f"restored-{secrets.token_hex(4)}" for _ in range(3)]


def _put_back(folder_fd, aside, entry):
    """Puts a moved-aside entry back without ever replacing anything: under its old name if that is free,
    otherwise under a free visible name (see _restore_names). Non-directories are hard linked (link fails
    with FileExistsError instead of overwriting) and only then is `aside` unlinked. A name that is too long
    for the file system is skipped. Returns the name it has now, or None if it stays where it is."""
    try:
        kind = os.lstat(aside, dir_fd=folder_fd).st_mode
    except OSError:
        return None
    for cand in _restore_names(entry):
        if cand == aside:
            continue
        try:
            if stat.S_ISDIR(kind):
                # A directory cannot be linked. Look first, then rename: the one gap that is left is a
                # folder that appears in exactly this moment, and rename may only replace an empty one.
                try:
                    os.lstat(cand, dir_fd=folder_fd)
                    continue
                except FileNotFoundError:
                    pass
                os.rename(aside, cand, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
            else:
                os.link(aside, cand, src_dir_fd=folder_fd, dst_dir_fd=folder_fd, follow_symlinks=False)
                try:
                    os.unlink(aside, dir_fd=folder_fd)
                except OSError:
                    pass   # both names stay, nothing is lost
            return cand
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno == errno.ENAMETOOLONG:
                continue
            return None
    return None


def _remove_own_link(folder_fd, entry, run_id):
    """Removes projects/<entry> if, and only if, it still is our link to runs/<run_id>. Anything else is not
    touched at all. The entry is moved aside under a name nobody knows and checked there: if it was swapped
    for something else since the check (a file of the user, another link), it is put back without replacing
    anything (see _put_back) and the result is False. True if our link is gone (removed or not there any
    more); False if something else stands there now, it was swapped, or the file system said no.

    Limit: POSIX has no unlink of a checked descriptor. Between the last check of the hidden name and the
    unlink a process that guesses the 64-bit random name could still swap it; nothing else can."""
    own = _own_target(folder_fd, entry)
    if own != run_id:
        try:
            os.lstat(entry, dir_fd=folder_fd)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return False   # there, but not our link to this run any more: left alone, the caller tries again
    aside = f".removing-{secrets.token_hex(8)}"
    try:
        os.rename(entry, aside, src_dir_fd=folder_fd, dst_dir_fd=folder_fd)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if _own_target(folder_fd, aside) == run_id:
        try:
            os.unlink(aside, dir_fd=folder_fd)
            return True
        except OSError:
            pass
    _put_back(folder_fd, aside, entry)
    return False


@contextlib.contextmanager
def _state_open(state):
    """The state directory (created 0o700) as an open directory descriptor, closed afterwards."""
    os.makedirs(state, mode=0o700, exist_ok=True)
    state_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    try:
        yield state_fd
    finally:
        os.close(state_fd)


@contextlib.contextmanager
def _projects_locked(state_fd):
    """projects/ (created 0o700) under its own lock file, both below the open state directory. Yields the
    open folder (a directory descriptor; every access goes through it), or None if the lock is busy: the
    caller tries again at the next occasion, nobody ever waits. Neither the lock file nor the folder is
    followed if it is a symlink."""
    lock = folder_fd = None
    try:
        lock = os.open(".projects.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                       0o600, dir_fd=state_fd)
        if not stat.S_ISREG(os.fstat(lock).st_mode):
            raise OSError(errno.EINVAL, "lock file is not a regular file")
        for attempt in range(LOCK_TRIES):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if attempt == LOCK_TRIES - 1:
                    yield None
                    return
                time.sleep(LOCK_PAUSE_S)
        try:
            os.mkdir(PROJECTS, 0o700, dir_fd=state_fd)
        except FileExistsError:
            pass
        folder_fd = os.open(PROJECTS, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0),
                            dir_fd=state_fd)
        yield folder_fd
    finally:
        for fd in (folder_fd, lock):
            if fd is not None:
                os.close(fd)


def _set_link(folder_fd, run_id, names, entries, own, verify=None):
    """Makes exactly one own link point at runs/<run_id>, with the best name of `names` that no foreign
    entry or other run holds. A name the run already has is kept (links do not jump around). The new link
    stands before an old one goes, and an old one never goes without a new one: if no name is free, the run
    keeps what it has. After the three planned names comes the full run id, then a counter, so that no run
    stays invisible. Returns (name or None, clean): clean is False if an old link of the run could not be
    removed, so that the caller does not report the run as up to date.

    `verify()` says whether the runs/ and the run that the names were read from still are the same folders
    (see _same_dir). It is asked before the sync touches anything, before every new link and once more
    right after it: if it fails, no new link stays and the result is (None, False)."""
    if verify is not None and not verify():
        return None, False
    mine = [n for n, rid in own.items() if rid == run_id]
    spare = [f"{names[-1]} {run_id}"] + [f"{names[-1]} {run_id} {n}" for n in range(2, 10)]
    keep = next((n for cand in names + spare for n in mine if _fold(n) == _fold(cand)), None)
    chosen = keep
    target = f"../runs/{run_id}"
    for cand in () if keep else names + spare:
        if _fold(cand) in entries:
            continue
        if verify is not None and not verify():
            return None, False
        try:
            os.symlink(target, cand, dir_fd=folder_fd)
        except FileExistsError:
            continue
        if verify is not None and not verify():
            _remove_own_link(folder_fd, cand, run_id)   # swapped in this very moment: the link goes again
            return None, False
        chosen = cand
        entries[_fold(cand)] = cand
        own[cand] = run_id
        break
    clean = True
    if chosen:
        for old in mine:
            if old == chosen:
                continue
            if _remove_own_link(folder_fd, old, run_id):
                entries.pop(_fold(old), None)
                own.pop(old, None)
            else:
                clean = False
    return chosen, clean


def _folder_state(folder_fd):
    return {_fold(n): n for n in os.listdir(folder_fd)}, _own_links(folder_fd)


def _names_in(run_fd, run_id, manifest=None, need_manifest=False):
    """The names a run may take in projects/, read through descriptors only: `run_fd` is the run opened
    relative to the open runs/ (neither followed if it is a symlink), and manifest, brief and board are read
    relative to it. Nothing is resolved by path a second time. A `manifest` given is the caller's own. None
    if need_manifest and the run has no readable manifest."""
    if manifest is None:
        manifest = read_manifest(None, run_fd)
        if manifest is None:
            if need_manifest:
                return None
            manifest = {}
    return link_names(run_id, manifest, display_name_of(None, manifest, run_fd))


def _sync_one(state, run_dir, manifest=None):
    """(done, link path): done is False if the link could not be brought up to date (lock busy, file
    system trouble, runs/ or the run swapped while it was read) and True otherwise, also when the run has
    no name and so gets no link."""
    if dry_run():
        return True, None
    try:
        run_dir = check_run_dir(run_dir, state)
        run_id = os.path.basename(run_dir)
        with _state_open(state) as state_fd:
            try:
                runs_fd = _open_runs_in(state_fd)
            except FileNotFoundError:
                return False, None
            run_fd = None
            try:
                run_fd = _open_run(runs_fd, run_id)
                names = _names_in(run_fd, run_id, manifest)
                if not names:
                    return True, None

                def verify():
                    return _same_dir(state_fd, "runs", runs_fd) and _same_dir(runs_fd, run_id, run_fd)

                with _projects_locked(state_fd) as folder_fd:
                    if folder_fd is None:
                        return False, None
                    entries, own = _folder_state(folder_fd)
                    chosen, clean = _set_link(folder_fd, run_id, names, entries, own, verify)
                    return chosen is not None and clean, (
                        os.path.join(projects_dir(state), chosen) if chosen else None)
            finally:
                if run_fd is not None:
                    os.close(run_fd)
                os.close(runs_fd)
    except (OSError, RunError, UnicodeError, ValueError):
        return False, None


def sync_project_link(state, run_dir, manifest=None):
    """Brings the link of one run in <state>/projects/ up to date: <Name> (<YYYY-MM-DD>) -> ../runs/<run-id>.
    Returns the path of the link, or None (no name yet, dry run, not a run, lock busy, or any file system
    problem: the callers are background paths that must never fail because of this).

    Only symlinks of exactly the form ../runs/<run-id> are ever replaced or removed. A run without a
    name gets no link, an old link of a run stays until it has a better name."""
    return _sync_one(state, run_dir, manifest)[1]


def _clear_leftovers(folder_fd):
    """Entries ".removing-<16 hex>" (exactly the names _remove_own_link makes; ".removing-notes" and the like
    are somebody's files and stay as they are) that a crash left in projects/. Our own link there is removed (it only was the
    old name of a link, the live link is made again below). Anything else is a file of the user that was moved
    aside: it is made visible again, never deleted. Returns False if something stays hidden or cannot be
    judged."""
    clean = True
    for entry in sorted(n for n in os.listdir(folder_fd) if LEFTOVER.fullmatch(n)):
        run_id = _own_target(folder_fd, entry)
        if run_id:
            if not _remove_own_link(folder_fd, entry, run_id):
                clean = False
        elif _put_back(folder_fd, entry, "restored") is None:
            clean = False
    return clean and not [n for n in os.listdir(folder_fd) if LEFTOVER.fullmatch(n)]


def _sync_all(state):
    if dry_run():
        return True, {}
    done = {}
    try:
        with _state_open(state) as state_fd, _projects_locked(state_fd) as folder_fd:
            if folder_fd is None:
                return False, done
            complete = _clear_leftovers(folder_fd)
            entries, own = _folder_state(folder_fd)
            # runs/ stays open for the whole sync and every run is read through it. A runs/ that cannot be
            # read (no permission, a symlink) raises: a failure, not an empty list, or the marker would say
            # "done" and the old runs stay unlinked. A run that cannot be judged (permission, I/O) is
            # neither linked nor is its link removed, and the sync is not complete. Before a link is made
            # and before the marker is written, runs/ and the run must still be the folders that were
            # opened (not swapped for a symlink meanwhile).
            try:
                runs_fd = _open_runs_in(state_fd)
            except FileNotFoundError:
                runs_fd = None
            try:
                for run_id in sorted(os.listdir(runs_fd)) if runs_fd is not None else ():
                    kind = _run_kind(runs_fd, run_id)
                    if kind is None:
                        complete = False
                    if not kind:
                        continue
                    try:
                        run_fd = _open_run(runs_fd, run_id)
                    except (FileNotFoundError, NotADirectoryError):
                        continue   # gone meanwhile
                    except OSError as exc:
                        if exc.errno != errno.ELOOP:   # swapped for a symlink: no run
                            complete = False
                        continue
                    try:
                        names = _names_in(run_fd, run_id, need_manifest=True)
                        if not names:
                            continue

                        def verify(run_id=run_id, run_fd=run_fd):
                            return _same_dir(state_fd, "runs", runs_fd) and _same_dir(runs_fd, run_id, run_fd)

                        chosen, clean = _set_link(folder_fd, run_id, names, entries, own, verify)
                    finally:
                        os.close(run_fd)
                    if chosen:
                        done[run_id] = chosen
                    if not chosen or not clean:
                        complete = False
                if runs_fd is not None and not _same_dir(state_fd, "runs", runs_fd):
                    return False, done   # swapped: no orphan is judged, no marker is written
                for entry, run_id in sorted(own.items()):
                    kind = _run_kind(runs_fd, run_id) if runs_fd is not None else False
                    if kind is None:
                        complete = False   # unknown is not an orphan: the link stays
                    elif not kind and not _remove_own_link(folder_fd, entry, run_id):
                        complete = False
                if complete and runs_fd is not None and not _same_dir(state_fd, "runs", runs_fd):
                    complete = False
            finally:
                if runs_fd is not None:
                    os.close(runs_fd)
            if complete:
                _mark_synced(state)
            return complete, done
    except (OSError, UnicodeError, ValueError):
        return False, done


def sync_all_project_links(state):
    """Sets the links of all runs, oldest first (so a day's first run gets the plain name), and removes
    own links whose run is gone or is no real directory (a symlink in runs/ is no run). Returns
    {run-id: link name}; {} in a dry run or on a file system problem."""
    return _sync_all(state)[1]


def _mark_synced(state):
    """Notes that the first full sync went through, so a folder that exists but is empty after a failed first
    try does not count as done."""
    write_atomic(os.path.join(state, SYNC_MARK), "1\n")


def _synced(state):
    try:
        return stat.S_ISREG(os.lstat(os.path.join(state, SYNC_MARK)).st_mode)
    except OSError:
        return False


def refresh_project_links(state, run_dir=None):
    """The one call for every trigger: as long as no full sync has gone through (a state directory from
    before this feature, or a first try that failed), all runs get their links; afterwards just the link of
    `run_dir`. Never waits for a lock and never raises. True if everything is up to date, False if the
    caller should try again later."""
    try:
        if not _synced(state) and not dry_run():
            return _sync_all(state)[0]
        return _sync_one(state, run_dir)[0] if run_dir else True
    except Exception:
        return False


def state_of(run_dir):
    """State directory of a run directory (<state>/runs/<run-id>), or None for any other path."""
    parent = os.path.dirname(os.path.normpath(run_dir or ""))
    return os.path.dirname(parent) if os.path.basename(parent) == "runs" else None


# ---------------------------------------------------------------------------
# Archiving with an allow list
# ---------------------------------------------------------------------------

def is_allowed(name):
    return name in ALLOWED_EXACT or any(fnmatch.fnmatchcase(name, pattern) for pattern in ALLOWED_PATTERNS)


def _free_target(target):
    if not os.path.lexists(target):
        return target
    n = 1
    while os.path.lexists(f"{target}.{n}"):
        n += 1
    return f"{target}.{n}"


def _private_dirs(root, folder):
    """Creates `folder` below the checked folder `root` (ensure_work_dir) step by step with mode 0700.
    An existing component must be a real folder, never a symlink. Raises OSError."""
    rel = os.path.relpath(folder, root)
    if rel == os.curdir:
        return
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        raise OSError(errno.EINVAL, t("{path} is not inside $WORK_DIR {work}.", path=folder, work=root))
    current = root
    for part in rel.split(os.sep):
        current = os.path.join(current, part)
        try:
            _private_mkdir(current)
        except FileExistsError:
            pass
        if not stat.S_ISDIR(os.lstat(current).st_mode):
            raise OSError(errno.ENOTDIR, t("$WORK_DIR {path} is not a real folder.", path=current))


def _move(source, target, root):
    """Moves an entry into $WORK_DIR `root` without following a symlink. Nothing is deleted."""
    target = _free_target(target)
    _private_dirs(root, os.path.dirname(target))
    try:
        os.rename(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(source, target)  # other file system: copy, symlinks stay symlinks
    return target


def enforce_allow_list(run_dir, target_dir):
    """Leaves only regular protocol files in the run directory. Everything else moves to target_dir.

    target_dir is checked with ensure_work_dir before the first move (and only created if something moves):
    a symlink there or on its way, a foreign or no folder stops the archive before anything moved.
    Returns (kept, moved) with paths relative to the run directory."""
    kept, moved, checked = [], [], []

    def away(rel):
        if not checked:
            checked.append(ensure_work_dir(target_dir))
        target = _move(os.path.join(run_dir, rel), os.path.join(checked[0], rel), checked[0])
        moved.append({"from": rel, "to": target})

    def attachments(rel, depth):
        for name in sorted(os.listdir(os.path.join(run_dir, rel))):
            child = os.path.join(rel, name)
            st = os.lstat(os.path.join(run_dir, child))
            hidden = name.startswith(".") or name == "__pycache__"
            if stat.S_ISDIR(st.st_mode) and not hidden and depth < MAX_ATTACHMENT_DEPTH:
                attachments(child, depth + 1)
            elif stat.S_ISREG(st.st_mode) and not hidden and st.st_size <= MAX_ATTACHMENT_FILE_BYTES:
                kept.append(child)
            else:
                away(child)

    for name in sorted(os.listdir(run_dir)):
        st = os.lstat(os.path.join(run_dir, name))
        if stat.S_ISREG(st.st_mode) and is_allowed(name):
            kept.append(name)
        elif name == ATTACHMENTS and stat.S_ISDIR(st.st_mode):
            attachments(name, 1)
        else:
            away(name)
    return kept, moved


def check_run_dir(run_dir, state):
    """Canonical path of a real run directory directly under runs/. Otherwise RunError, without touching
    anything. The directory itself is checked with lstat: a symlink under runs/ is never followed."""
    run_dir = os.path.normpath(os.path.abspath(run_dir))
    root = os.path.realpath(runs_dir(state))
    try:
        os.close(_open_runs(state))   # runs/ itself must be a real folder, not a link to somewhere else
    except FileNotFoundError:
        pass   # the lstat below says "not a run"
    except OSError:
        raise RunError(t("{path} is not a run: {root} is a symlink or cannot be read. Symlinks under the state "
                         "directory are never followed.", path=run_dir, root=runs_dir(state)))
    try:
        st = os.lstat(run_dir)
    except OSError as exc:
        raise RunError(t("{path} is not a run ({error}).", path=run_dir, error=exc.strerror))
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise RunError(t("{path} is a symlink or not a directory. Symlinks under runs/ are never followed.",
                         path=run_dir))
    if os.path.realpath(os.path.dirname(run_dir)) != root or os.path.realpath(run_dir) != os.path.join(
            root, os.path.basename(run_dir)):
        raise RunError(t("{path} is not directly under {root}. Only runs there are archived.",
                         path=run_dir, root=runs_dir(state)))
    return run_dir


def archive(run_dir, state, env=None, now=None):
    """Archives a run. The caller has checked that no process of the run is alive.

    Enforces the allow list (everything else moves to the work directory), marks the manifest as
    archived, adds the index line and remembers the brief as the template of the project."""
    run_dir = check_run_dir(run_dir, state)
    manifest = read_manifest(run_dir)
    if manifest is None:
        raise RunError(t("{path} has no readable manifest ({name}).", path=run_dir, name=MANIFEST))
    now = time.time() if now is None else now
    target = work_dir(run_dir, env)
    # .runtime/ moves to the work directory below: the active time stays with the run in its manifest, so
    # the board still shows it and a continued run goes on from there (record_activity).
    active = round(max(_read_activity(run_dir)[0], _manifest_active(manifest)), 3)
    kept, moved = enforce_allow_list(run_dir, target)
    fields = {"status": "archived", "topic": topic_of(run_dir), "active_seconds": active}
    if manifest.get("status") != "archived" or not manifest.get("archived_at"):
        fields.update(archived_at=iso(now), archived_ts=now)
    manifest = update_manifest(run_dir, **fields)
    try:
        os.chmod(run_dir, 0o700)
    except OSError:
        pass
    template = remember_brief(state, run_dir, manifest.get("project_slug") or PROJECT_FALLBACK)
    indexed = index_add(state, manifest)
    refresh_project_links(state, run_dir)   # the topic is in the manifest now
    result = {"run_id": manifest.get("run_id") or os.path.basename(run_dir), "bus_dir": run_dir,
              "status": "archived", "archived_at": manifest.get("archived_at"), "kept": sorted(kept),
              "moved": moved, "work_dir": target, "index": indexed, "brief_template": template}
    return result


# ---------------------------------------------------------------------------
# Liveness and stale runs
# ---------------------------------------------------------------------------

def pid_alive(pid):
    """True if the process exists. ESRCH means dead, EPERM means alive."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def read_registry(bus_dir, strict=False):
    """workers.json of a run: {block_id: {name, agent, model, ...}}. Read only, no lock needed
    (os.replace is atomic).

    A missing file is an empty registry. An unreadable one (broken JSON, no object) is empty as well,
    or with strict=True a ValueError: a decision about deleting work must not take it for "no workers"."""
    try:
        with open(runtime_path(bus_dir, "workers.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("workers.json is not a JSON object")
        return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as exc:
        if strict:
            raise ValueError(f"{runtime_path(bus_dir, 'workers.json')}: {exc}")
        return {}


def noted_worktrees(bus_dir):
    """Names of the worktrees the run still notes in .runtime/worktrees.json (see worktree.py): [] without
    the file, None if it cannot be read. Archiving moves .runtime away, and with it every way to manage
    those worktrees."""
    try:
        with open(runtime_path(bus_dir, "worktrees.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, TypeError):
        return None
    return sorted(data) if isinstance(data, dict) else None


def last_change(run_dir):
    """Latest change of a run: directory, manifest, board, decisions, workers.json and result files."""
    candidates = [run_dir, os.path.join(run_dir, MANIFEST), protocol.bus_file(run_dir, protocol.BOARD_FILE),
                  os.path.join(run_dir, protocol.DECISIONS_FILE), runtime_path(run_dir, "workers.json")]
    try:
        candidates += [os.path.join(run_dir, n) for n in os.listdir(run_dir) if fnmatch.fnmatchcase(n, "result-*.md")]
    except OSError:
        pass
    times = []
    for path in candidates:
        try:
            times.append(os.lstat(path).st_mtime)
        except OSError:
            pass
    return max(times) if times else None


def stale_runs(state, now=None, limit_s=STALE_AFTER_S):
    """Active runs whose last change is more than 24 hours ago."""
    now = time.time() if now is None else now
    out = []
    for run_dir, manifest in all_runs(state):
        if manifest.get("status") != "active":
            continue
        last = last_change(run_dir)
        if last is not None and now - last > limit_s:
            out.append((run_dir, manifest))
    return out
