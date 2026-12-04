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
WORK_ROOT = "/tmp/ah01-work"
MANIFEST = ".session.json"
RUNTIME = ".runtime"
CTX_DIR = ".ctx"  # context state per session, inside the runtime directory
MAX_ATTACHMENT_FILE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_DEPTH = 32
MAX_MANIFEST_BYTES = 1024 * 1024
STALE_AFTER_S = 24 * 3600
ALLOWED_EXACT = frozenset({protocol.BRIEF_FILE, protocol.BOARD_FILE, protocol.DECISIONS_FILE, MANIFEST,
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


def work_dir(bus_dir, env=None):
    """$WORK_DIR of a run: <work root>/<run-id>, for builds, clones and other heavy scratch material.

    Always absolute. A relative $AH01_WORK_ROOT (or one starting with ~) counts from the home
    directory, never from the current folder: the conductor that spawns a worker and the worker that
    already runs inside its work folder have to arrive at the same path."""
    env = os.environ if env is None else env
    root = env.get("AH01_WORK_ROOT") or WORK_ROOT
    home = env.get("HOME") or os.path.expanduser("~")
    if root == "~" or root.startswith("~/"):
        root = home + root[1:]
    root = os.path.normpath(os.path.join(home, root))   # an absolute root stays as it is
    return os.path.join(root, os.path.basename(os.path.normpath(bus_dir)) or "default")


def runtime_path(bus_dir, name):
    """Path of a runtime file of the run (workers.json, quota.json, active-handover.txt, ...)."""
    return os.path.join(bus_dir, RUNTIME, name)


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
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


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


def read_regular(path, max_bytes):
    """Content of a regular file without following a symlink, or None (missing, symlink, too large,
    unreadable, or a FIFO or device: opened without blocking and checked before anything is read)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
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


def _read_json(path):
    data = read_regular(path, MAX_MANIFEST_BYTES)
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
    if role == "conductor" and block_id:
        return "_conductor-" + safe(block_id)
    return None


def ctx_path(bus_dir, key):
    return runtime_path(bus_dir, os.path.join(CTX_DIR, f"{key}.json"))


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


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


def write_ctx(bus_dir, key, entry):
    """Writes the context state atomically. False in a dry run, without a bus directory and for
    archived runs."""
    if not bus_dir or not key or dry_run() or not os.path.isdir(bus_dir):
        return False
    if (read_manifest(bus_dir) or {}).get("status") == "archived":
        return False
    try:
        write_atomic(ctx_path(bus_dir, key), json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# Project and run id
# ---------------------------------------------------------------------------

def slug(name, length=12):
    """Short name from [a-z0-9-], at most `length` characters, no dashes at the ends. Empty -> 'project'."""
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

def read_manifest(run_dir):
    return _read_json(os.path.join(run_dir, MANIFEST)) if run_dir else None


def write_manifest(run_dir, manifest):
    write_atomic(os.path.join(run_dir, MANIFEST), json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


@contextlib.contextmanager
def locked_run(run_dir):
    try:
        lock = os.open(run_dir, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        yield False
        return
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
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


def new_manifest(run_id, name, project_slug, root, ctx, cwd, agent, now, previous_run=None, model=None, effort=None):
    return {
        "schema_version": SCHEMA_VERSION, "run_id": run_id, "project": name, "project_slug": project_slug,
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


def all_runs(state):
    """(run_dir, manifest) of all runs with a readable manifest. Read only."""
    try:
        names = sorted(os.listdir(runs_dir(state)))
    except OSError:
        return []
    out = []
    for name in names:
        run_dir = os.path.join(runs_dir(state), name)
        try:
            if not stat.S_ISDIR(os.lstat(run_dir).st_mode):
                continue
        except OSError:
            continue
        manifest = read_manifest(run_dir)
        if manifest is not None:
            out.append((run_dir, manifest))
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


def template_for(state, project_slug, root=None):
    """Brief template of the project as dict(text, previous_run, date), or None. Read only.

    A template that came from a different project directory with the same slug does not count."""
    if _is_workspace_container(root):
        return None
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


def topic_of(run_dir):
    """Topic of a run: the first meaningful heading of the board, otherwise of the brief."""
    if not run_dir:
        return ""
    for name in (protocol.BOARD_FILE, protocol.BRIEF_FILE):
        data = read_regular(protocol.bus_file(run_dir, name), 512 * 1024)
        if data is None:
            continue
        lines = data.decode("utf-8", errors="replace").lstrip().splitlines()
        if name == protocol.BRIEF_FILE and lines and TEMPLATE_HEADER.fullmatch(lines[0]):
            continue
        for line in lines:
            if not line.lstrip().startswith("#"):
                continue
            raw = clean_topic(line.lstrip().lstrip("#"))
            text = " ".join(raw.replace("|", "/").split())
            if text and text.lower() not in GENERIC_TOPICS:
                return text[:80]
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


def _move(source, target):
    """Moves an entry without following a symlink. Nothing is deleted."""
    target = _free_target(target)
    os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
    try:
        os.rename(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(source, target)  # other file system: copy, symlinks stay symlinks
    return target


def enforce_allow_list(run_dir, target_dir):
    """Leaves only regular protocol files in the run directory. Everything else moves to target_dir.

    Returns (kept, moved) with paths relative to the run directory."""
    kept, moved = [], []

    def away(rel):
        target = _move(os.path.join(run_dir, rel), os.path.join(target_dir, rel))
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
    archived, adds the index line, remembers the brief as the template of the project and, with a
    memory vault configured, syncs the run into it (memory.safety_net)."""
    run_dir = check_run_dir(run_dir, state)
    manifest = read_manifest(run_dir)
    if manifest is None:
        raise RunError(t("{path} has no readable manifest ({name}).", path=run_dir, name=MANIFEST))
    now = time.time() if now is None else now
    target = work_dir(run_dir, env)
    kept, moved = enforce_allow_list(run_dir, target)
    fields = {"status": "archived", "topic": topic_of(run_dir)}
    if manifest.get("status") != "archived" or not manifest.get("archived_at"):
        fields.update(archived_at=iso(now), archived_ts=now)
    manifest = update_manifest(run_dir, **fields)
    try:
        os.chmod(run_dir, 0o700)
    except OSError:
        pass
    template = remember_brief(state, run_dir, manifest.get("project_slug") or PROJECT_FALLBACK)
    indexed = index_add(state, manifest)
    result = {"run_id": manifest.get("run_id") or os.path.basename(run_dir), "bus_dir": run_dir,
              "status": "archived", "archived_at": manifest.get("archived_at"), "kept": sorted(kept),
              "moved": moved, "work_dir": target, "index": indexed, "brief_template": template}
    # Safety net of the shared memory: new decisions and done items go into the diary. Best effort, a
    # problem there never stops the archive.
    from . import memory
    synced = memory.safety_net(run_dir, "archive", env)
    if synced is not None:
        result["memory"] = synced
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


def read_registry(bus_dir):
    """workers.json of a run: {block_id: {name, agent, model, ...}}. Read only, no lock needed
    (os.replace is atomic)."""
    try:
        with open(runtime_path(bus_dir, "workers.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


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
