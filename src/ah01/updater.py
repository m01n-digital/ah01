"""Updates of the agent CLIs: `<agent> update` for agy, claude and codex (pi only when asked for by name).

Two ways in:
- maybe_auto_update(kind) runs in core.start() right before the agent replaces the launcher (os.execv).
  It only does something with auto_update = true in [updates] of config.toml, and it never stops a
  start: every problem is one line on stderr, then the agent starts as it is.
- cmd_update_agents(argv) is `ah01 --update-agents`: by hand, also without Rex.

What keeps a normal start fast (no network, no lock, no file written):
- auto_update = false, AH01_DRY_RUN=1 or AH01_ISOLATED=1: nothing at all.
- An active retry cooldown in <state>/updates/state.json.
- codex: its own cache $CODEX_HOME/version.json names no newer version (or the newer one was dismissed).
- agy: its own background updater checked recently and found nothing (last_check.timestamp and
  updater/update_status.json).
- claude: ah01 checked within check_interval_hours, or Claude Code's own last update result is recent and
  matches the installed version.

What keeps an update safe:
- One lock per agent (<state>/updates/<agent>.lock, flock). Parallel starts wait a little for the one that
  updates and then start the new version; a lock that does not come in time is skipped (fail open).
- A start that does not update itself (auto_update = false, a fast path reason) still waits a bounded
  time while another ah01 holds the update lock of that agent, so it never starts in the middle of an
  install. That check only reads: it creates neither the folder nor the lock.
- --update-agents looks at state, cooldown, binary and version again once it holds the lock, so a second
  parallel call never repeats an update that just failed or just happened.
- A hard timeout; the whole process group of the update is ended after it (SIGTERM, a short wait for the
  whole group, then SIGKILL to the group). No input (stdin is /dev/null, NONINTERACTIVE=1 for Homebrew).
- The installed version is read again after the update: only a real change counts as updated, a missing
  binary or a failing --version afterwards counts as failed. A failed, timed out or ineffective update
  blocks the next try for RETRY_COOLDOWN_S (no loop on every start).
- codex is not updated while another codex process runs, or while that is unknown (ps failed): a Homebrew
  cask update removes the folder of the old version, and with it files a running Codex still needs.
  --update-agents --force overrides this and says so on stderr before the update starts.
- Everything ah01 reads here (state.json, the caches of the agents) is read as a regular file in a folder
  of this user without a symlink on the whole way (besides the macOS aliases /tmp, /var, /etc).
"""
import errno
import functools
import json
import ntpath
import os
import re
import signal
import stat
import subprocess
import sys
import time

from . import _platform, _win_procs, agents, runs
from .i18n import t

AUTO_AGENTS = ("agy", "claude", "codex")         # updated before a start and by --update-agents
ALL_AGENTS = AUTO_AGENTS + ("pi",)               # pi only with --agent pi
RETRY_COOLDOWN_S = 3600
VERSION_TIMEOUT_S = 10
LOCK_POLL_S = 0.2
LOCK_EXTRA_WAIT_S = 5
KILL_GRACE_S = 3
CACHE_MAX_BYTES = 64 * 1024
STATE_MAX_BYTES = 256 * 1024
OUTPUT_TAIL = 2000
AGY_LATEST = "Already on the latest version."
INTERPRETERS = ("node", "bun", "deno")
FAILURES = ("failed", "timeout", "lock_timeout", "unchanged")   # exit 1 of --update-agents
USAGE = "ah01 --update-agents [--agent agy|claude|codex|pi|all] [--check|--status] [--dry-run] [--force] [--json]"

# At least two parts (1.5, 0.172.0): a single number is no version ("Error 127: launcher failed").
_VERSION = re.compile(r"(?<![\w.])v?(\d+(?:\.\d+){1,3})(?:-([0-9A-Za-z][0-9A-Za-z.-]*))?(?:\+[0-9A-Za-z.-]+)?(?![\w])")


class UsageError(Exception):
    """A usage problem of --update-agents: message to stderr, exit code 2."""


# ---------------------------------------------------------------------------
# Versions
# ---------------------------------------------------------------------------

def parse_version(text):
    """The first version number in `text` as a comparable key, or None.

    "codex-cli 0.172.0", "2.1.345 (Claude Code)", "v1.5.29", "0.178.0-alpha.2". Missing parts count as 0
    (1.5 == 1.5.0). A pre-release is older than its release (1.0.0-rc.1 < 1.0.0), its parts compare as in
    SemVer: numbers by value and below words. Build metadata (+abc) is ignored."""
    if not isinstance(text, str):
        return None
    match = _VERSION.search(text)
    if not match:
        return None
    numbers = tuple(int(part) for part in match.group(1).split("."))
    numbers += (0,) * (4 - len(numbers))
    pre = match.group(2)
    if not pre:
        return numbers + (1, ())
    parts = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split(".") if part)
    return numbers + (0, parts)


def version_text(text):
    """The version number as written (without a leading v), or None."""
    match = _VERSION.search(text) if isinstance(text, str) else None
    if not match:
        return None
    return match.group(1) + (f"-{match.group(2)}" if match.group(2) else "")


def compare(a, b):
    """-1, 0 or 1 for two version texts, None if one of them has no version."""
    ka, kb = parse_version(a), parse_version(b)
    if ka is None or kb is None:
        return None
    return (ka > kb) - (ka < kb)


def installed_version(binary, env=None):
    """`<binary> --version` as version text, or None (not runnable, exit code other than 0, no version in
    its answer, timeout)."""
    if not binary:
        return None
    try:
        done = subprocess.run([binary, "--version"], stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=VERSION_TIMEOUT_S, env=dict(os.environ if env is None else env))
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    out = (done.stdout or b"").decode("utf-8", "replace") + "\n" + (done.stderr or b"").decode("utf-8", "replace")
    return version_text(out)


# ---------------------------------------------------------------------------
# Caches of the agent CLIs (read only, fail open)
# ---------------------------------------------------------------------------

def _home(env):
    return _platform.user_home(env)


def private_folder(folder):
    """True for an existing real folder of this user without a symlink on the whole way (besides the macOS
    aliases /tmp, /var and /etc as first component). Only reads."""
    try:
        if runs.symlink_on_path(folder):
            return False
        info = os.lstat(folder)
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    return _platform.getuid_if_supported() in (None, info.st_uid)


def read_json(path, max_bytes=CACHE_MAX_BYTES):
    """A JSON object from a regular file in a private folder (see private_folder), never through a
    symlink, a FIFO or a device; None otherwise."""
    if not private_folder(os.path.dirname(os.path.abspath(path))):
        return None
    data = runs.read_regular(path, max_bytes)
    if data is None:
        return None
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _regular_mtime(path):
    if not private_folder(os.path.dirname(os.path.abspath(path))):
        return None
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return info.st_mtime if stat.S_ISREG(info.st_mode) else None


def codex_cache(env):
    """(latest_version, dismissed_version) from $CODEX_HOME/version.json (default ~/.codex)."""
    folder = env.get("CODEX_HOME") or os.path.join(_home(env), ".codex")
    data = read_json(os.path.join(folder, "version.json")) or {}
    latest, dismissed = data.get("latest_version"), data.get("dismissed_version")
    return (version_text(latest) if isinstance(latest, str) else None,
            version_text(dismissed) if isinstance(dismissed, str) else None)


def agy_fresh(env, interval_s, now):
    """True when agy's own updater checked within the interval and found it is on the latest version."""
    folder = os.path.join(_home(env), ".gemini", "antigravity-cli")
    checked = _regular_mtime(os.path.join(folder, "last_check.timestamp"))
    if checked is None or not 0 <= now - checked < interval_s:
        return False
    status = read_json(os.path.join(folder, "updater", "update_status.json")) or {}
    return status.get("success") is True and str(status.get("message") or "").strip() == AGY_LATEST


def claude_fresh(env, installed, interval_s, now):
    """True when Claude Code's own last update result is recent, succeeded and is the installed version."""
    folder = env.get("CLAUDE_CONFIG_DIR") or os.path.join(_home(env), ".claude")
    path = os.path.join(folder, ".last-update-result.json")
    written = _regular_mtime(path)
    if written is None or not 0 <= now - written < interval_s or not installed:
        return False
    data = read_json(path) or {}
    return data.get("outcome") == "success" and compare(data.get("version_to"), installed) == 0


# ---------------------------------------------------------------------------
# Running agents
# ---------------------------------------------------------------------------

def _win_name(word):
    return _platform.strip_exe(ntpath.basename(word)).lower()


def _process_table():
    """[(pid, args)] from ps or Toolhelp. An unknown table must never read as "nothing runs"."""
    if _platform.IS_WINDOWS:
        rows = []
        for pid, row in _win_procs.process_table().items():
            name, cmd = row["name"], row.get("cmd")
            # The actual image still identifies a client with inaccessible or unusual argv[0].
            image = _win_name(name)
            if image in ALL_AGENTS and cmd:
                words = _win_procs.split_win_cmdline(cmd)
                if not words or _win_name(words[0]) != image:
                    cmd = name
            elif image in INTERPRETERS and not row.get("accessible", bool(cmd)):
                raise OSError(errno.EACCES, "Cannot identify interpreter script")
            rows.append((pid, cmd or name))
        if not rows:
            raise OSError(errno.EIO, "Empty process snapshot")
        return rows
    done = subprocess.run(["ps", "-eo", "pid=,args="], stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=VERSION_TIMEOUT_S)
    if done.returncode != 0:
        raise OSError(errno.EIO, f"ps ended with exit code {done.returncode}")
    rows = []
    for line in (done.stdout or b"").decode("utf-8", "replace").splitlines():
        pid, _, args = line.strip().partition(" ")
        if pid.isdigit():
            rows.append((int(pid), args.strip()))
    if not rows:
        raise OSError(errno.EIO, "ps listed no process")
    return rows


def active_processes(kind, table=None, own_pid=None):
    """PIDs of running processes of the agent `kind`, this process excluded: a command whose program is
    called like the agent (also a launcher of ah01 that already runs as it), or an interpreter (node, bun,
    deno) that runs a script called like it. A parent of this process counts too: updating Codex from inside
    a Codex session would pull its files away just as well."""
    own_pid = os.getpid() if own_pid is None else own_pid
    found = []
    basename = _win_name if _platform.IS_WINDOWS else os.path.basename
    for pid, args in (_process_table() if table is None else table()):
        words = _win_procs.split_win_cmdline(args) if _platform.IS_WINDOWS else args.split()
        # Only ps adds this marker. On Windows it can be literal prompt text.
        if pid == own_pid or not words or (not _platform.IS_WINDOWS and "<defunct>" in args):
            continue
        program = basename(words[0])
        script = basename(words[1]) if program in INTERPRETERS and len(words) > 1 else ""
        if _platform.IS_WINDOWS and script.endswith((".js", ".cjs", ".mjs")):
            script = ntpath.splitext(script)[0]
        if program == kind or script == kind:
            found.append(pid)
    return found


# ---------------------------------------------------------------------------
# State: <state>/updates/ (0700), state.json (0600), one lock per agent
# ---------------------------------------------------------------------------

def updates_dir(env=None):
    return os.path.join(runs.state_dir(env), "updates")


def ensure_updates_dir(env=None):
    """Creates <state>/updates (and missing parents) with mode 0700 and checks it: no symlink on the way
    (besides the macOS aliases /tmp, /var, /etc), a real folder of this user. Raises OSError otherwise."""
    path = os.path.normpath(os.path.abspath(updates_dir(env)))
    missing, parent = [], path
    while not os.path.lexists(parent) and os.path.dirname(parent) != parent:
        missing.append(parent)
        parent = os.path.dirname(parent)
    link = runs.symlink_on_path(parent)
    if link:
        raise OSError(errno.ELOOP, t("The update folder {path} leads through the symlink {link}.", path=path, link=link))
    for folder in reversed(missing):
        try:
            os.mkdir(folder, 0o700)
            _platform.chmod_if_posix(folder, 0o700)
        except FileExistsError:
            pass
        link = runs.symlink_on_path(folder)
        if link:
            raise OSError(errno.ELOOP, t("The update folder {path} leads through the symlink {link}.",
                                         path=path, link=link))
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(errno.ENOTDIR, t("The update folder {path} is not a real folder.", path=path))
    if _platform.getuid_if_supported() not in (None, info.st_uid):
        raise OSError(errno.EPERM, t("The update folder {path} belongs to another user.", path=path))
    if _platform.is_posix_mode_enforced() and stat.S_IMODE(info.st_mode) != 0o700:
        _platform.chmod_if_posix(path, 0o700)
    return path


def read_state(env=None):
    """{agent: {...}} from state.json, {} when it is missing or unreadable, or when the update folder is
    no private folder of this user (a symlink on the way, another owner). Only reads."""
    data = read_json(os.path.join(updates_dir(env), "state.json"), STATE_MAX_BYTES) or {}
    entries = data.get("agents")
    if not isinstance(entries, dict):
        return {}
    return {kind: dict(entry) for kind, entry in entries.items() if kind in ALL_AGENTS and isinstance(entry, dict)}


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def cooldown_until(entry, now):
    """The end of an active retry cooldown of an agent's state entry, or None."""
    until = _number((entry or {}).get("cooldown_until"))
    return until if until is not None and until > now else None


def _open_lock(path):
    return _platform.open_file(path, os.O_RDWR | os.O_CREAT)


def acquire(path, wait_s):
    """An open descriptor holding an exclusive lock on `path`, or None if it did not come within wait_s."""
    fd = _open_lock(path)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise OSError(errno.EINVAL, t("{path} is not a regular file.", path=path))
    deadline = time.monotonic() + max(0.0, wait_s)
    while True:
        try:
            _platform.lock_fd(fd, blocking=False)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(LOCK_POLL_S)


def release(fd):
    if fd is None:
        return
    try:
        _platform.unlock_fd(fd)
    finally:
        os.close(fd)


def write_entry(kind, entry, env=None):
    """Replaces the state entry of one agent in state.json (atomic, 0600). Short lock state.lock around
    reading and writing, so updates of two agents at once never lose each other's entry."""
    folder = ensure_updates_dir(env)
    fd = acquire(os.path.join(folder, "state.lock"), 5)
    if fd is None:
        raise OSError(errno.EAGAIN, t("state.json is locked by another process."))
    try:
        entries = read_state(env)
        entries[kind] = entry
        path = os.path.join(folder, "state.json")
        if _platform.is_link(path):
            raise OSError(errno.ELOOP, t("{path} is a symlink.", path=path))
        runs.write_atomic(path, json.dumps({"agents": entries}, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    finally:
        release(fd)


# ---------------------------------------------------------------------------
# Running an update
# ---------------------------------------------------------------------------

def _group_alive(pgid):
    """True while any process of the group `pgid` still exists (EPERM: it exists, but is not ours)."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _end_group(proc, pgid=None):
    """Ends the whole process group of `proc` (its own session: pgid == pid). SIGTERM to the group, then a
    short wait until no process of the group is left, not only its leader; then SIGKILL to the group while
    any member still lives. The leader is reaped on the way, so its zombie never counts as alive.
    Windows has no process groups to signal: there _platform.terminate_tree ends the tree."""
    if _platform.IS_WINDOWS:
        _platform.terminate_tree(proc, KILL_GRACE_S)
        return
    pgid = proc.pid if pgid is None else pgid
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        deadline = time.monotonic() + KILL_GRACE_S
        while True:
            proc.poll()
            if not _group_alive(pgid):
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)


def run_update(argv, timeout_s, env=None, capture=False):
    """Runs the update command without input, in its own process group, for at most timeout_s seconds.
    Returns (code or None on timeout, output tail). Without capture the output goes to this terminal."""
    run_env = dict(os.environ if env is None else env, NONINTERACTIVE="1")
    pipe = subprocess.PIPE if capture else None
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=pipe, stderr=subprocess.STDOUT if capture else None,
                            env=run_env, **_platform.detached_popen_kwargs())
    try:
        out, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _end_group(proc, proc.pid)
        try:
            out, _ = proc.communicate(timeout=KILL_GRACE_S)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            out = b""
        return None, (out or b"").decode("utf-8", "replace")[-OUTPUT_TAIL:]
    except BaseException:
        _end_group(proc, proc.pid)
        raise
    return proc.returncode, (out or b"").decode("utf-8", "replace")[-OUTPUT_TAIL:]


def outcome_of(code, before, after, target):
    """updated, up_to_date, unchanged, failed or timeout for a finished update command. Exit 0 without a
    readable version afterwards (binary gone, --version fails) is failed, never up_to_date."""
    if code is None:
        return "timeout"
    if code != 0 or not after:
        return "failed"
    if before and after and compare(after, before) == 1:
        return "updated"
    if not before and after and target and compare(after, target) >= 0:
        return "updated"
    if target and compare(target, after or before) == 1:
        return "unchanged"           # exit 0, but the known newer version did not arrive
    return "up_to_date"


def _entry_after(previous, outcome, before, after, target, now, interval_s):
    entry = dict(previous or {})
    entry.update(last_attempt_ts=now, last_outcome=outcome, from_version=before, to_version=after or before)
    if outcome != "skipped_active":
        entry["last_check_ts"] = now
    if outcome in ("failed", "timeout", "unchanged"):
        same = target and entry.get("failed_target_version") == target
        # The same version failing again (a Homebrew cask behind the release): wait the check interval.
        entry["cooldown_until"] = now + (max(RETRY_COOLDOWN_S, interval_s) if same else RETRY_COOLDOWN_S)
        entry["failed_target_version"] = target
    elif outcome in ("updated", "up_to_date"):
        entry["cooldown_until"] = None
        entry["failed_target_version"] = None
    return entry


# ---------------------------------------------------------------------------
# Status of one agent (read only)
# ---------------------------------------------------------------------------

def _settings(cfg):
    hours = getattr(cfg, "update_check_interval_hours", 6)
    timeout_s = getattr(cfg, "update_timeout_seconds", 120)
    return hours * 3600, timeout_s


def update_command(kind, binary):
    """The argv of the update command for the binary found on PATH, or None without a binary.

    Codex finds its install method (brew, npm, ...) from the path it is started by. Behind a symlink chain
    (~/.local/bin/codex -> /opt/homebrew/bin/codex -> .../Caskroom/codex/<version>/bin/codex) it reports
    "Could not detect the Codex installation method", so codex is updated through the resolved file, but
    only if that is an executable regular file; a broken link or a loop keeps `binary`. Other agents and
    plain files are never rewritten. Versions are always read through `binary` (a cask upgrade deletes the
    old version folder, the link then points to the new one), never through the resolved path."""
    if not binary:
        return None
    target = binary
    if kind == "codex" and not _platform.IS_WINDOWS:  # Windows bin is a stable junction to the release.
        try:
            if os.path.islink(binary):
                real = os.path.realpath(binary)
                if os.path.isfile(real) and os.access(real, os.X_OK):
                    target = real
        except (OSError, ValueError):
            target = binary
    return [target, "update"]


def status(kind, env, cfg, now, entries=None, table=None, own_pid=None, versions=True):
    """What is known about one agent without changing anything."""
    interval_s, _ = _settings(cfg)
    binary = agents.find_agent_binary(kind, env)
    entry = (read_state(env) if entries is None else entries).get(kind, {})
    info = {"binary": binary, "enabled": cfg.is_enabled(kind), "installed": bool(binary),
            "installed_version": None, "latest_version": None, "update_available": None,
            "active_processes": [], "cooldown_until": cooldown_until(entry, now),
            "last_outcome": entry.get("last_outcome"), "last_check_ts": _number(entry.get("last_check_ts")),
            "command": update_command(kind, binary)}
    info["cooldown_active"] = info["cooldown_until"] is not None
    if not binary:
        return info
    if versions:
        info["installed_version"] = installed_version(binary, env)
    if kind == "codex":
        latest, dismissed = codex_cache(env)
        info["latest_version"], info["dismissed_version"] = latest, dismissed
        order = compare(latest, info["installed_version"]) if latest else None
        if order is not None:
            info["update_available"] = order == 1 and compare(latest, dismissed) != 0
    elif kind == "agy" and agy_fresh(env, interval_s, now):
        info["update_available"] = False
    elif kind == "claude" and claude_fresh(env, info["installed_version"], interval_s, now):
        info["update_available"] = False
    try:
        info["active_processes"] = active_processes(kind, table, own_pid)
    except (OSError, subprocess.SubprocessError):
        info["active_processes"] = None     # unknown: treated as "maybe running" where it matters
    return info


# ---------------------------------------------------------------------------
# Before a start
# ---------------------------------------------------------------------------

def _say(err, text):
    try:
        print(text, file=err)
        err.flush()
    except (OSError, ValueError):
        pass


def _quick_skip(kind, env, cfg, now, entry):
    """A reason to skip the update without a lock and without network, or None. Runs `<agent> --version`
    at most once (about 10 ms)."""
    interval_s, _ = _settings(cfg)
    if cooldown_until(entry, now):
        return "cooldown", None, None
    binary = agents.find_agent_binary(kind, env)
    if not binary:
        return "not_installed", None, None
    if kind == "codex":
        latest, dismissed = codex_cache(env)
        if not latest:
            return "no_hint", None, None
        installed = installed_version(binary, env)
        order = compare(latest, installed)
        if order is None or order <= 0 or compare(latest, dismissed) == 0:
            return "up_to_date", installed, latest
        return None, installed, latest
    last = _number(entry.get("last_check_ts"))
    if last is not None and 0 <= now - last < interval_s:
        return "recently_checked", None, None
    if kind == "agy" and agy_fresh(env, interval_s, now):
        return "recently_checked", None, None
    if kind == "claude":
        installed = installed_version(binary, env)
        if claude_fresh(env, installed, interval_s, now):
            return "recently_checked", installed, None
        return None, installed, None
    return None, None, None


def _minutes_until(until, now):
    """Whole minutes (rounded up, at least 1) from now until the end of a cooldown."""
    if _number(until) is None:
        return RETRY_COOLDOWN_S // 60
    return max(1, int(-(-(until - now) // 60)))


def wait_for_update(kind, env, err, wait_s):
    """Waits at most wait_s seconds while another process holds the update lock of `kind`, so a start never
    lands in the middle of an install. Only reads: it never creates the update folder or the lock file, and
    an unsafe folder (symlink on the way, another owner) or a lock that is no regular file is ignored.
    Returns None (nobody updates), "waited" (the lock came free) or "wait_timeout" (started anyway)."""
    folder = updates_dir(env)
    if not private_folder(folder):
        return None
    try:
        fd = _platform.open_file(os.path.join(folder, f"{kind}.lock"), os.O_RDONLY)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        deadline = time.monotonic() + max(0.0, wait_s)
        announced = False
        while True:
            try:
                _platform.lock_fd(fd, shared=True, blocking=False)    # free: nobody holds it exclusively
                return "waited" if announced else None
            except BlockingIOError:
                pass
            if not announced:
                _say(err, t("ah01: an update of {agent} is running right now, waiting up to {seconds} s before "
                            "the start ...", agent=kind, seconds=int(wait_s)))
                announced = True
            if time.monotonic() >= deadline:
                _say(err, t("ah01: the update of {agent} still runs after {seconds} s, starting anyway.",
                            agent=kind, seconds=int(wait_s)))
                return "wait_timeout"
            time.sleep(LOCK_POLL_S)
    finally:
        os.close(fd)        # also lets go of the shared lock


def maybe_auto_update(kind, cfg=None, env=None, err=None, table=None, clock=time.time):
    """Updates the agent CLI `kind` before a start when [updates] auto_update is on and an update is due.
    Without an own update (auto_update off, a fast path reason) it still waits a bounded time for an update
    another process runs right now (wait_for_update). Returns what happened (a word for tests and logs) and
    never raises: a start is never stopped here."""
    env = os.environ if env is None else env
    err = sys.stderr if err is None else err
    if env.get("AH01_DRY_RUN") == "1" or env.get("AH01_ISOLATED") == "1" or kind not in AUTO_AGENTS:
        return "off"
    try:
        if cfg is None:
            from . import config
            cfg = config.load(env)
        if not getattr(cfg, "auto_update", False):
            _, timeout_s = _settings(cfg)
            wait_for_update(kind, env, err, timeout_s + LOCK_EXTRA_WAIT_S)
            return "off"
        return _auto_update(kind, cfg, env, err, table, clock)
    except Exception as exc:   # fail open: the agent starts in any case
        _say(err, t("ah01: update of {agent} skipped ({error}).", agent=kind, error=f"{type(exc).__name__}: {exc}"))
        return "error"


def _auto_update(kind, cfg, env, err, table, clock):
    interval_s, timeout_s = _settings(cfg)
    started = clock()
    entry = read_state(env).get(kind, {})
    reason, installed, latest = _quick_skip(kind, env, cfg, started, entry)
    if reason:
        wait_for_update(kind, env, err, timeout_s + LOCK_EXTRA_WAIT_S)
        return reason
    folder = ensure_updates_dir(env)
    fd = acquire(os.path.join(folder, f"{kind}.lock"), timeout_s + LOCK_EXTRA_WAIT_S)
    if fd is None:
        _say(err, t("ah01: another update of {agent} takes too long, starting without it.", agent=kind))
        return "lock_timeout"
    try:
        # Whoever held the lock may have updated meanwhile: look again before doing it a second time.
        now = clock()
        entry = read_state(env).get(kind, {})
        if _number(entry.get("last_attempt_ts")) is not None and entry["last_attempt_ts"] >= started:
            return "done_by_other"
        reason, installed, latest = _quick_skip(kind, env, cfg, now, entry)
        if reason:
            return reason
        binary = agents.find_agent_binary(kind, env)
        if kind == "codex":
            try:
                running = active_processes(kind, table)
            except (OSError, subprocess.SubprocessError):
                running = None
            if running is None or running:
                if _platform.IS_WINDOWS:
                    reason = t("running: unknown (process list failed)") if running is None else t("running: {count}", count=len(running))
                    _say(err, t("ah01: update of {agent} skipped ({error}).", agent=kind, error=reason))
                else:
                    _say(err, t("ah01: codex {installed} -> {latest} is due, but another Codex session is running "
                                "(update postponed: Homebrew would remove files it still uses). "
                                "Update later with: ah01 --update-agents", installed=installed or "?", latest=latest or "?"))
                write_entry(kind, _entry_after(entry, "skipped_active", installed, None, latest, now, interval_s), env)
                return "skipped_active"
        before = installed or installed_version(binary, env)
        if latest:
            _say(err, t("ah01: updating {agent} ({before} -> {latest})...", agent=kind, before=before or "?", latest=latest))
        else:
            _say(err, t("ah01: checking for an update of {agent} ({before})...", agent=kind, before=before or "?"))
        code, _ = run_update(update_command(kind, binary), timeout_s, env)
        after = installed_version(agents.find_agent_binary(kind, env) or binary, env)
        outcome = outcome_of(code, before, after, latest)
        ended = clock()
        new = _entry_after(entry, outcome, before, after, latest, ended, interval_s)
        write_entry(kind, new, env)
        minutes = _minutes_until(new.get("cooldown_until"), ended)
        if outcome == "updated":
            _say(err, t("ah01: {agent} updated ({before} -> {after}).", agent=kind, before=before or "?", after=after))
        elif outcome == "timeout":
            _say(err, t("ah01: update of {agent} stopped after {seconds} s, starting the installed version. "
                        "Next try in {minutes} minutes at the earliest.", agent=kind, seconds=timeout_s,
                        minutes=minutes))
        elif outcome in ("failed", "unchanged"):
            _say(err, t("ah01: update of {agent} did not work ({outcome}), starting the installed version. "
                        "Next try in {minutes} minutes at the earliest.", agent=kind, outcome=outcome,
                        minutes=minutes))
        return outcome
    finally:
        release(fd)


# ---------------------------------------------------------------------------
# ah01 --update-agents
# ---------------------------------------------------------------------------

def _parse(argv):
    opts = {"agent": None, "check": False, "dry_run": False, "force": False, "json": False, "help": False}
    i = 0
    while i < len(argv):
        arg = argv[i]
        name, sep, inline = arg.partition("=")
        if arg in ("-h", "--help"):
            opts["help"] = True
        elif arg == "--status":
            opts["check"] = True
        elif arg in ("--check", "--dry-run", "--force", "--json"):
            opts[arg[2:].replace("-", "_")] = True
        elif name == "--agent":
            if sep:
                value = inline
            elif i + 1 < len(argv):
                i += 1
                value = argv[i]
            else:
                raise UsageError(t("Option {name} expects a value.", name=name))
            value = value.strip().lower()
            if value not in ALL_AGENTS + ("all",):
                raise UsageError(t("Unknown agent {value!r} (agy, claude, codex, pi or all).", value=value))
            opts["agent"] = value
        else:
            raise UsageError(t("Unknown option {arg}. Usage: {usage}", arg=arg, usage=USAGE))
        i += 1
    return opts


def _targets(choice, cfg):
    if choice in (None, "all"):
        return [kind for kind in AUTO_AGENTS if cfg.is_enabled(kind)]
    return [choice]


def _clock_text(ts):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "-"


def _update_one(kind, info, opts, env, cfg, table, out, err, started):
    """Runs the update of one agent for --update-agents under its lock. Whoever held the lock before may
    have changed everything, so under the lock state.json, the cooldown, the binary, the installed version
    and (codex) a running session are looked at again. Returns the status word."""
    interval_s, timeout_s = _settings(cfg)
    folder = ensure_updates_dir(env)
    fd = acquire(os.path.join(folder, f"{kind}.lock"), timeout_s + LOCK_EXTRA_WAIT_S)
    if fd is None:
        return "lock_timeout"
    try:
        now = time.time()
        entry = read_state(env).get(kind, {})
        info["cooldown_until"] = cooldown_until(entry, now)
        info["cooldown_active"] = info["cooldown_until"] is not None
        info["last_outcome"] = entry.get("last_outcome")
        if info["cooldown_active"] and not opts["force"]:
            return "skipped_cooldown"
        binary = agents.find_agent_binary(kind, env)
        info.update(binary=binary, installed=bool(binary), command=update_command(kind, binary))
        if not binary:
            return "not_installed"
        before = installed_version(binary, env)
        info["installed_version"] = before
        last = _number(entry.get("last_attempt_ts"))
        if last is not None and last >= started and entry.get("last_outcome") in ("updated", "up_to_date"):
            info["version_after"] = before
            return "done_by_other"
        latest = None
        if kind == "codex":
            cached, dismissed = codex_cache(env)
            info["latest_version"], info["dismissed_version"] = cached, dismissed
            order = compare(cached, before) if cached else None
            info["update_available"] = None if order is None else (order == 1 and compare(cached, dismissed) != 0)
            latest = cached if info["update_available"] else None
        try:
            running = active_processes(kind, table)
        except (OSError, subprocess.SubprocessError):
            running = None
        info["active_processes"] = running
        if kind == "codex" and (running is None or running):
            if not opts["force"]:
                return "skipped_active"
            info["forced_while_active"] = True
            if running is None:
                warning = t("ah01: --force: updating codex although it is unknown whether a Codex session runs "
                            "(the process list failed). A running session can break and then needs a restart.")
            else:
                warning = t("ah01: --force: updating codex although {count} Codex process(es) run (PID {pids}). "
                            "They can break and then need a restart.", count=len(running),
                            pids=", ".join(str(pid) for pid in running))
            _say(err, warning)          # before the update starts, not only afterwards in the report
        capture = opts["json"]
        if not capture:
            print(t("{agent}: running {command} ...", agent=kind, command=" ".join(info["command"])), file=out)
            out.flush()
        code, output = run_update(info["command"], timeout_s, env, capture=capture)
        after = installed_version(agents.find_agent_binary(kind, env) or binary, env)
        outcome = outcome_of(code, before, after, latest)
        info.update(exit_code=code, version_after=after, output=output if capture else None)
        if code == 0 and not after:
            info["error"] = t("no readable version after the update ({binary} --version)", binary=binary)
        ended = time.time()
        new = _entry_after(entry, outcome, before, after, latest, ended, interval_s)
        write_entry(kind, new, env)
        info["cooldown_until"] = cooldown_until(new, ended)
        info["cooldown_active"] = info["cooldown_until"] is not None
        info["retry_minutes"] = _minutes_until(info["cooldown_until"], ended) if info["cooldown_active"] else None
        return outcome
    finally:
        release(fd)


def cmd_update_agents(argv, out=None, err=None, table=None):
    """`ah01 --update-agents`. Exit 0 when every agent is current, updated or skipped for a reason, 1 when
    an update failed, timed out, waited too long for the lock or ran without bringing the known newer
    version (unchanged), 2 for a usage error."""
    from . import config
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    try:
        opts = _parse(argv)
    except UsageError as exc:
        print(str(exc), file=err)
        return 2
    if opts["help"]:
        print(t("Usage: {usage}\n\n"
                "Updates the agent CLIs with their own update command (agy update, claude update, codex update).\n"
                "Without --agent: agy, claude and codex, as far as they are enabled and installed. Pi only with\n"
                "--agent pi.\n"
                "  --check    only shows versions, known updates, running sessions and cooldowns\n"
                "  --dry-run  only shows what would run\n"
                "  --force    ignores the retry cooldown and runs a Codex update even while Codex runs\n"
                "  --json     machine readable output\n"
                "Before a start this happens on its own with auto_update = true in [updates] of config.toml\n"
                "(ah01 --init --auto-update on).", usage=USAGE), file=out)
        return 0
    env = os.environ
    cfg = config.load(env)
    guarded = env.get("AH01_DRY_RUN") == "1" or env.get("AH01_ISOLATED") == "1"
    dry = opts["dry_run"] or guarded
    check = opts["check"]
    now = time.time()
    entries = read_state(env)
    report = {}
    failed = False
    # Share a single Windows snapshot for the report. An actual update always rechecks
    # the process list under the agent lock through the original table provider.
    report_table = table
    if _platform.IS_WINDOWS and table is None:
        report_table = functools.lru_cache(maxsize=1)(_process_table)
    for kind in _targets(opts["agent"], cfg):
        info = status(kind, env, cfg, now, entries, report_table)
        if not info["enabled"]:
            info["status"] = "not_enabled"
        elif not info["installed"]:
            info["status"] = "not_installed"
        elif check:
            info["status"] = "checked"
        elif info["cooldown_active"] and not opts["force"]:
            info["status"] = "skipped_cooldown"
        elif kind == "codex" and (info["active_processes"] is None or info["active_processes"]) and not opts["force"]:
            info["status"] = "skipped_active"
        elif dry:
            info["status"] = "planned"
        else:
            try:
                info["status"] = _update_one(kind, info, opts, env, cfg, table, out, err, now)
            except OSError as exc:
                info["status"], info["error"] = "failed", str(exc)
        failed = failed or info["status"] in FAILURES
        report[kind] = info
    if opts["json"]:
        print(json.dumps({"ok": not failed, "dry_run": dry, "check_only": check, "forced": opts["force"],
                          "guarded": guarded, "agents": report}, ensure_ascii=False, indent=2), file=out)
        return 1 if failed else 0
    if guarded and not check:
        print(t("AH01_DRY_RUN=1 or AH01_ISOLATED=1 is set: nothing is updated, only shown."), file=out)
    if not report:
        print(t("No enabled agent to update (agy, claude, codex)."), file=out)
    for kind, info in report.items():
        print(_line(kind, info, opts), file=out)
    return 1 if failed else 0


def _line(kind, info, opts):
    before = info.get("installed_version") or "?"
    if info["status"] == "checked":
        if info["update_available"] is True:
            news = t("update available: {latest}", latest=info.get("latest_version"))
        elif info["update_available"] is False:
            news = t("no update known")
        else:
            news = t("unknown until checked online")
        parts = [news]
        if info["active_processes"]:
            parts.append(t("running: {count}", count=len(info["active_processes"])))
        elif info["active_processes"] is None:
            parts.append(t("running: unknown (process list failed)"))
        if info["cooldown_active"]:
            parts.append(t("cooldown until {until}", until=_clock_text(info["cooldown_until"])))
        return t("{agent}: {version}, {details}", agent=kind, version=before, details=", ".join(parts))
    texts = {
        "not_enabled": t("not enabled in config.toml"),
        "not_installed": t("not installed"),
        "planned": t("would run: {command}", command=" ".join(info["command"] or [])),
        "skipped_cooldown": t("skipped, retry cooldown until {until} (--force ignores it)",
                              until=_clock_text(info["cooldown_until"])),
        "skipped_active": t("skipped, another Codex session is running (--force updates anyway, which can break it)"),
        "updated": t("updated {before} -> {after}", before=before, after=info.get("version_after") or "?"),
        "up_to_date": t("up to date ({after})", after=info.get("version_after") or before),
        "done_by_other": t("updated meanwhile by another run ({after})", after=info.get("version_after") or before),
        "unchanged": t("not updated: the update ran, but the version stayed {after} (newer: {latest}); "
                       "next automatic try in {minutes} minutes at the earliest",
                       after=info.get("version_after") or before, latest=info.get("latest_version") or "?",
                       minutes=info.get("retry_minutes") or RETRY_COOLDOWN_S // 60),
        "failed": t("update failed (exit code {code}){error}", code=info.get("exit_code", "-"),
                    error=f": {info['error']}" if info.get("error") else ""),
        "timeout": t("update stopped after the timeout"),
        "lock_timeout": t("another update of this agent is still running"),
    }
    if info["status"] == "skipped_active" and info["active_processes"] is None:
        return t("ah01: update of {agent} skipped ({error}).", agent=kind,
                 error=t("running: unknown (process list failed)"))
    text = texts.get(info["status"], info["status"])
    if info.get("forced_while_active"):
        text += t(" (forced while Codex was running: restart running Codex sessions)")
    return f"{kind}: {text}"
