"""Isolated Git worktrees for the workers of a run: `--spawn <name> --worktree`, `--worktree list|check|remove|prune`
and `--close <name> --remove-worktree`.

Standard library plus the `git` command line, nothing else. Every worktree of a run lives directly in
$WORK_DIR as wt-<name> on its own branch (default ah01/<name>) and is noted in
$BUS_DIR/.runtime/worktrees.json, locked and written atomically like workers.json. The note outlives the
worker: after `--close` the worktree stays visible until it is removed on purpose.

Removing is guarded by checks that hold in every case, even with --force: the worktree must be noted in
this run, its path must lie directly in the run's $WORK_DIR, and neither that path, $WORK_DIR nor the
repository may lead through a symlink (only the macOS system aliases /tmp, /var and /etc are accepted at the
very start of a path). No live worker of the run may still work in it, and an unreadable worker registry
or a live worker that cannot be assigned counts as such. Without --force, uncommitted, untracked or ignored
files and commits that the repository's current HEAD does not contain also stop the removal: the
commit of the worktree's real HEAD (detached or on another branch) counts as well as the noted branch.

Creating, removing and pruning run under the spawn lock of the run (core.spawn_lock): a removal never
takes the folder away from a spawn that is still starting a worker in it. If that lock cannot be taken,
nothing is created or removed. A worktree whose worker start was unclear, or whose creation failed half
way, is marked in the note and only goes with --force. Git's own administration is only touched for the
one worktree in question, never through a repository wide `git worktree prune`.
Worktrees are only ever created in the run's $WORK_DIR (<state>/work/<run-id>, or $AH01_WORK_ROOT).
Without $AH01_WORK_ROOT, worktrees that ah01 0.2.17 or older created in /tmp/ah01-work/<run-id> can still be
listed and removed, with the same checks.
AH01_DRY_RUN=1 creates, deletes and writes nothing.
"""
import contextlib
import fnmatch
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time

from . import _platform, runs
from .i18n import t

REGISTRY = "worktrees.json"
LOCK = "worktrees.lock"
PREFIX = "wt-"
BRANCH_PREFIX = "ah01/"
SLUG_MAX = 64
GIT_TIMEOUT_S = 20.0
GIT_ADD_TIMEOUT_S = 120.0    # checking out a large repository takes a while
COMPACT_KEYS = ("path", "branch", "repo", "base_commit")
# Variables that would point every git call at another repository or index than the one named by -C.
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
                "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_PREFIX")
# The only symlinks a checked path may pass: the system aliases of macOS, and only as the first component.
SYSTEM_ALIASES = runs.SYSTEM_ALIASES


class WorktreeError(Exception):
    """A worktree could not be created, checked or removed. The message is meant for people."""


class GitTimeout(WorktreeError):
    """git did not answer in time. What it already did is unknown."""


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------

def git_env(env=None):
    env = dict(os.environ if env is None else env)
    for name in GIT_ENV_DROP:
        env.pop(name, None)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"   # a status check never takes the index lock away from a working agent
    return env


def git(args, cwd, timeout=GIT_TIMEOUT_S, *, object_dirs=None):
    """Runs `git -C <cwd> <args>`. Returns the CompletedProcess; git missing or a timeout is a WorktreeError."""
    env = git_env()
    if object_dirs:
        env["GIT_OBJECT_DIRECTORY"], env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = object_dirs
    try:
        return subprocess.run(_platform.program_argv(["git", "-C", cwd, *args]), capture_output=True, timeout=timeout,
                              env=env, stdin=subprocess.DEVNULL, **_platform.UTF8_SUBPROCESS)
    except FileNotFoundError:
        raise WorktreeError(t("git was not found on this machine. Install Git to use --worktree."))
    except subprocess.TimeoutExpired:
        raise GitTimeout(t("git {command} did not answer within {seconds} seconds.",
                           command=args[0] if args else "", seconds=int(timeout)))
    except OSError as exc:
        raise WorktreeError(t("git could not be started: {error}", error=exc))


def _detail(res):
    return " ".join((res.stderr or res.stdout or "").split())[:400] or f"exit {res.returncode}"


def _commit(repo, ref):
    """Full id of the commit `ref` names, or None."""
    res = git(["rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"], repo)
    value = res.stdout.strip()
    return value if res.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value) else None


def _branch_head(repo, branch):
    return _commit(repo, f"refs/heads/{branch}")


def _is_ancestor(repo, older, newer):
    res = git(["merge-base", "--is-ancestor", "--end-of-options", older, newer], repo)
    if res.returncode not in (0, 1):
        raise WorktreeError(t("git merge-base failed: {error}", error=_detail(res)))
    return res.returncode == 0


def _git_worktrees(repo):
    """{real path: {"head", "branch", "detached", "locked", "prunable"}} of every worktree git knows for
    `repo`. NUL separated output, so a path with a line break is read correctly; a git older than 2.36
    without -z falls back to lines."""
    res = git(["worktree", "list", "--porcelain", "-z"], repo)
    if res.returncode == 129:   # usage error: this git has no -z yet
        res = git(["worktree", "list", "--porcelain"], repo)
        records = [block.split("\n") for block in res.stdout.split("\n\n")]
    else:
        records = [block.split("\0") for block in res.stdout.split("\0\0")]
    if res.returncode != 0:
        raise WorktreeError(t("git worktree list failed: {error}", error=_detail(res)))
    out = {}
    for fields in records:
        rec = {}
        for field in fields:
            if field:
                key, _, value = field.partition(" ")
                rec[key] = value
        if rec.get("worktree"):
            out[os.path.realpath(rec["worktree"])] = {
                "head": rec.get("HEAD") or None, "branch": rec.get("branch") or None,
                "detached": "detached" in rec, "locked": "locked" in rec, "prunable": "prunable" in rec}
    return out


# ---------------------------------------------------------------------------
# Names and places
# ---------------------------------------------------------------------------

def slug(name):
    """Folder and branch part of a worker name: [a-z0-9_-], at most 64 characters. No dots and no
    slashes, so the name can never climb out of $WORK_DIR."""
    text = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").lower()).strip("-_")[:SLUG_MAX].strip("-_")
    if not text or "\0" in str(name or ""):
        raise WorktreeError(t("The worker name {name!r} gives no usable worktree folder name.", name=name))
    return text


def canonical(path):
    """The absolute, normalised `path` after checking every component: none may be a symlink (on Windows
    also no junction), except the macOS system aliases /tmp, /var and /etc as the first component when they
    point exactly at /private/... (they are replaced by their target). Components that do not exist yet are
    fine. On Windows the result carries the real spelling of the folders (upper and lower case, no short
    names such as RUNNER~1), so that it can be compared with what git reports. Raises WorktreeError."""
    if not isinstance(path, str) or not path or "\0" in path or not os.path.isabs(path):
        raise WorktreeError(t("{path!r} is not an absolute path.", path=path))
    current, parts = _platform.split_path_components(path)
    for index, part in enumerate(parts):
        current = os.path.join(current, part)
        if _platform.is_link(current):
            target = SYSTEM_ALIASES.get(current) if index == 0 else None
            if not target or os.path.realpath(current) != target:
                raise WorktreeError(t("{path} leads through the symlink {link}. Worktrees are only created, "
                                      "checked and removed in real folders.", path=path, link=current))
            current = target
        elif not os.path.lexists(current):
            current = os.path.join(current, *parts[index + 1:])
            break
    return os.path.realpath(current) if _platform.IS_WINDOWS else current


def work_root(bus_dir, env=None, create=False):
    """$WORK_DIR of the run, checked: no symlink on the way (see canonical), a folder of this user.
    Created with 0700 if asked. Returns the canonical path."""
    work = canonical(runs.work_dir(bus_dir, env))
    if create and not os.path.lexists(work):
        try:
            runs.ensure_work_dir(work)
        except OSError as exc:
            raise WorktreeError(t("$WORK_DIR {path} cannot be created ({error}).", path=work, error=exc))
        work = canonical(work)   # checks the folders just created as well
    if os.path.lexists(work):
        if not os.path.isdir(work):
            raise WorktreeError(t("$WORK_DIR {path} is not a folder.", path=work))
        if hasattr(os, "getuid") and os.stat(work).st_uid != os.getuid():
            raise WorktreeError(t("$WORK_DIR {path} belongs to another user.", path=work))
    return work


def legacy_root(bus_dir, env=None):
    """/tmp/ah01-work/<run-id>, canonical, where ah01 0.2.17 and older created the worktrees of a run. Only
    for checking and removing those, never for creating. None with an explicit $AH01_WORK_ROOT, when the
    path leads through a symlink (besides the system alias /tmp), or when the existing folder or
    /tmp/ah01-work belongs to another user or is no folder. None on Windows, where they never ran."""
    env = os.environ if env is None else env
    if env.get("AH01_WORK_ROOT"):
        return None
    try:
        legacy = runs.legacy_work_dir(bus_dir)
        if legacy is None:
            return None
        work = canonical(legacy)
    except (WorktreeError, TypeError, ValueError):
        return None
    for folder in (os.path.dirname(work), work):
        try:
            info = os.lstat(folder)
        except FileNotFoundError:
            continue
        except OSError:
            return None
        if not stat.S_ISDIR(info.st_mode) or (hasattr(os, "getuid") and info.st_uid != os.getuid()):
            return None
    return work


def checked_roots(bus_dir, env=None):
    """The folders in which list and status recognise worktrees of the run: $WORK_DIR and legacy_root.
    None if $WORK_DIR cannot be computed."""
    try:
        return tuple(folder for folder in (runs.work_dir(bus_dir, env), legacy_root(bus_dir, env)) if folder)
    except (TypeError, ValueError):
        return None


def managed_path(path, work):
    """The canonical path if `path` is a folder wt-* directly in $WORK_DIR `work` (or a name there that
    does not exist any more), with no symlink on the way. Otherwise None."""
    try:
        real, root = canonical(path), canonical(work)
    except WorktreeError:
        return None
    name = os.path.basename(real)
    if os.path.dirname(real) != root or not name.startswith(PREFIX) or name in (".", ".."):
        return None
    if os.path.lexists(real) and not os.path.isdir(real):
        return None
    return real


def inside_work(path, work):
    """True if `path` is a folder wt-* directly in $WORK_DIR, with no symlink on the way. `work` may also be
    a tuple of such folders ($WORK_DIR and legacy_root)."""
    folders = work if isinstance(work, (list, tuple)) else (work,)
    return any(managed_path(path, folder) is not None for folder in folders if folder)


def check_repo(repo):
    """The noted repository, checked before any git call: an existing folder with no symlink on the way.
    A repository that was renamed and replaced by a symlink to it is refused. Returns the canonical path."""
    real = canonical(repo)
    if not os.path.isdir(real):
        raise WorktreeError(t("repository {repo} is missing", repo=repo))
    return real


def check_branch(repo, branch):
    """A valid, new branch name that cannot be read as an option. Returns it."""
    if (not branch or branch.startswith("-") or "\0" in branch or "@{" in branch
            or any(ch.isspace() for ch in branch)):
        raise WorktreeError(t("Invalid branch name {branch!r}.", branch=branch))
    res = git(["check-ref-format", "--branch", branch], repo)
    if res.returncode != 0 or res.stdout.strip() != branch:
        raise WorktreeError(t("Invalid branch name {branch!r}.", branch=branch))
    if git(["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], repo).returncode == 0:
        raise WorktreeError(t("The branch {branch!r} already exists. It is never overwritten: choose another "
                              "name with --branch, or merge and delete it first.", branch=branch))
    return branch


def check_base(repo, base):
    """Full commit id of the base ref (default HEAD). Refs that look like options are refused. The
    repository's own HEAD must name a commit as well, even with an explicit base: it is what a removal
    later checks the work against."""
    ref = base or "HEAD"
    if ref.startswith("-") or "\0" in ref or any(ch.isspace() for ch in ref):
        raise WorktreeError(t("Invalid base ref {ref!r}.", ref=ref))
    if not _commit(repo, "HEAD"):
        raise WorktreeError(t("The repository {repo} has no commit yet. Make a first commit before starting a "
                              "worker with --worktree.", repo=repo))
    commit = _commit(repo, ref)
    if not commit:
        raise WorktreeError(t("The base ref {ref!r} names no commit in {repo}.", ref=ref, repo=repo))
    return commit


def find_repo(base_dir):
    """(top level of the Git repository, relative subfolder) for base_dir."""
    if not base_dir or not os.path.isdir(base_dir):
        raise WorktreeError(t("The folder {path} does not exist.", path=base_dir))
    res = git(["rev-parse", "--show-toplevel"], base_dir)
    top = res.stdout.strip()
    if res.returncode != 0 or not top:
        raise WorktreeError(t("{path} is not inside a Git repository. --worktree needs one: pass the "
                              "repository with --cwd.", path=base_dir))
    top = os.path.realpath(top)
    sub = os.path.relpath(os.path.realpath(base_dir), top)
    if sub == "." or sub == ".." or sub.startswith(".." + os.sep):
        sub = ""
    return top, sub


# ---------------------------------------------------------------------------
# Registry of the run
# ---------------------------------------------------------------------------

def registry_path(bus_dir):
    return runs.runtime_path(bus_dir, REGISTRY)


def load(bus_dir, strict=False):
    """{worker name: record} from worktrees.json. Read only, no lock (os.replace is atomic).

    A missing file is an empty registry. An unreadable one is empty too, or with strict=True a
    WorktreeError: whoever writes or decides about removal must not take it for "nothing noted". With
    strict=True every entry must be a record (a JSON object) as well; otherwise the next write would drop
    the entries that cannot be read without a word."""
    if not bus_dir:
        return {}
    try:
        with open(registry_path(bus_dir), encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
        bad = [name for name, rec in data.items() if not isinstance(name, str) or not isinstance(rec, dict)]
        if bad and strict:
            raise ValueError(t("the entries {names} are not records", names=", ".join(map(repr, bad))))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as exc:
        if strict:
            raise WorktreeError(t("{path} cannot be read: {error}", path=registry_path(bus_dir), error=exc))
        return {}
    return {name: rec for name, rec in data.items() if isinstance(rec, dict)}


def update(bus_dir, mutate):
    """Read-modify-write of worktrees.json under an exclusive lock, written atomically. Not in a dry run.
    An unreadable registry is never overwritten (WorktreeError)."""
    if runs.dry_run() or not bus_dir:
        return False
    from . import core
    target = registry_path(bus_dir)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    lock_fd = os.open(runs.runtime_path(bus_dir, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _platform.lock_fd(lock_fd)
        data = load(bus_dir, strict=True)
        mutate(data)
        core.write_atomic(target, json.dumps(data, ensure_ascii=False, indent=2))
    finally:
        os.close(lock_fd)
    return True


def compact(record):
    return {key: record.get(key) for key in COMPACT_KEYS}


@contextlib.contextmanager
def run_lock(bus_dir):
    """The spawn lock of the run (core.spawn_lock): creating, removing and pruning never overlap. Strict:
    a lock that cannot be taken is a WorktreeError, never a removal without it."""
    from . import core
    lock = core.spawn_lock(bus_dir, strict=True)
    try:
        lock.__enter__()
    except core.RunLockError as exc:
        raise WorktreeError(str(exc)) from None
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def plan(bus_dir, name, base_dir, base=None, branch=None, env=None):
    """Checks everything and computes the worktree of worker `name` without creating anything."""
    noted = load(bus_dir, strict=True)
    if name in noted:
        raise WorktreeError(t("A worktree for worker {name!r} is still noted in this run ({path}). Remove it "
                              "first with `ah01 --worktree remove {name}` or choose another name.",
                              name=name, path=noted[name].get("path")))
    folder = slug(name)
    repo, sub = find_repo(base_dir)
    repo = check_repo(repo)
    base_commit = check_base(repo, base)
    branch = check_branch(repo, branch if branch is not None else BRANCH_PREFIX + folder)
    work = work_root(bus_dir, env)
    path = os.path.join(work, PREFIX + folder)
    if os.path.lexists(path):
        raise WorktreeError(t("The folder {path} already exists. It is never overwritten: choose another worker "
                              "name or clean up that folder first.", path=path))
    _refuse_known(repo, path)
    if path == repo or repo.startswith(path + os.sep):
        raise WorktreeError(t("The worktree {path} would contain the repository itself.", path=path))
    return {"name": name, "path": path, "branch": branch, "repo": repo, "base_commit": base_commit,
            "subpath": sub, "base_ref": base or "HEAD"}


def _refuse_known(repo, path):
    """Git must not know a worktree at `path` yet, not even one whose folder is gone: such an entry
    belongs to someone else, and a failed add must never take it for its own leftover."""
    if path in _git_worktrees(repo):
        raise WorktreeError(t("git already has a worktree registered at {path} (its folder may be missing). "
                              "It is never taken over or removed: check it with `git worktree list` and clean "
                              "it up by hand, or choose another worker name.", path=path))


def _start_folder(rec, created):
    """The folder the worker starts in: the same subfolder as the base folder if the worktree has it."""
    path, sub = rec["path"], rec.get("subpath") or ""
    if not sub:
        return path
    candidate = os.path.join(path, sub)
    if created:
        real = os.path.realpath(candidate)
        ok = os.path.isdir(candidate) and real.startswith(os.path.realpath(path) + os.sep)
    else:
        res = git(["cat-file", "-t", f"{rec['base_commit']}:{sub}"], rec["repo"])
        ok = res.returncode == 0 and res.stdout.strip() == "tree"
    return candidate if ok else path


def create(bus_dir, name, base_dir, base=None, branch=None, env=None, pending=False):
    """Creates the worktree for worker `name` and notes it. In a dry run only the plan comes back.
    The caller holds the run lock (run_lock).

    pending=True (a worker is about to be started in it): the note is written with spawn_uncertain from
    the start, before the start is handed to Rex. Until confirm_spawn() lifts it, list, remove and prune
    keep the worktree until --force, even if nothing can be written once the start went wrong.

    Returns the record: name, path, branch, repo, base_commit, subpath, cwd (start folder of the worker),
    created_at, and dry_run: true in a dry run."""
    rec = plan(bus_dir, name, base_dir, base, branch, env)
    if runs.dry_run(env):
        return dict(rec, cwd=_start_folder(rec, created=False), dry_run=True)
    work = work_root(bus_dir, env, create=True)
    rec["path"] = os.path.join(work, os.path.basename(rec["path"]))
    if os.path.lexists(rec["path"]):
        raise WorktreeError(t("The folder {path} already exists. It is never overwritten: choose another worker "
                              "name or clean up that folder first.", path=rec["path"]))
    # Right before the add: neither the folder, git's entry nor the branch may exist yet. Another git
    # process can still create a branch or an entry before the add runs: see _failed_add.
    _refuse_known(rec["repo"], rec["path"])
    if _branch_head(rec["repo"], rec["branch"]) is not None:
        raise WorktreeError(t("The branch {branch!r} already exists. It is never overwritten: choose another "
                              "name with --branch, or merge and delete it first.", branch=rec["branch"]))
    try:
        res = git(["worktree", "add", "-b", rec["branch"], "--", rec["path"], rec["base_commit"]], rec["repo"],
                  timeout=GIT_ADD_TIMEOUT_S)
    except GitTimeout as exc:
        _failed_add(bus_dir, rec, str(exc), timed_out=True, env=env)
        raise
    if res.returncode != 0:
        _failed_add(bus_dir, rec, _detail(res), timed_out=False, env=env)
        raise WorktreeError(t("git worktree add failed: {error}", error=_detail(res)))
    if not inside_work(rec["path"], work):
        # Never expected: then the folder is not ours to keep or to delete. Leave it, report it.
        raise WorktreeError(t("The new worktree {path} is not a folder directly in $WORK_DIR. It was left as "
                              "it is; check it by hand.", path=rec["path"]))
    rec["cwd"] = _start_folder(rec, created=True)
    rec["created_at"] = time.time()
    if pending:
        rec.update(spawn_uncertain=True, spawn_error=t("the start of its worker is not confirmed yet"))
    try:
        update(bus_dir, lambda data: data.__setitem__(name, rec))
    except BaseException:
        rollback(bus_dir, rec, env=env)
        raise
    return rec


def _failed_add(bus_dir, rec, error, timed_out, env=None):
    """`git worktree add` failed or timed out, possibly after it had created folder and branch (a failing
    post-checkout hook does exactly that). Only the folder proves that this add got that far: create()
    made sure right before the add that it did not exist, and git creates it only after the branch.

    No folder (or something else than a real folder at the path): a branch or git entry found now may
    belong to another git process that created it right before the add (then git refuses the add with
    exactly that collision, or git made the branch itself and then refused the path). Its owner is
    unclear, so nothing is taken back, deleted or noted: the error names a branch that exists now, after
    a timeout it says so.

    A folder: a clean leftover that git knows as the worktree of its branch on the base commit is taken
    back. Anything else (and anything after a timeout, when git may still have been at work) is noted in
    this run as incomplete, which only --force removes, and named in the error."""
    path = rec["path"]
    if not (os.path.isdir(path) and not os.path.islink(path)):
        if timed_out:
            raise WorktreeError(t("git worktree add did not finish: {error}. The folder {path} does not exist, so "
                                  "nothing was taken back or noted in this run. git may have created the branch "
                                  "{branch} or an entry before it stopped: check `git worktree list` and "
                                  "`git branch` by hand.", error=error, path=path, branch=rec["branch"]))
        try:
            branch = _branch_head(rec["repo"], rec["branch"]) is not None
        except WorktreeError:
            branch = False
        if branch:
            raise WorktreeError(t("git worktree add failed: {error}. The branch {branch} exists now; whether this "
                                  "add or another git process created it is unclear, so it was left as it is. "
                                  "Check it with `git branch` and delete it by hand if nobody needs it.",
                                  error=error, branch=rec["branch"]))
        return
    if not timed_out:
        undone = rollback(bus_dir, dict(rec, cwd=rec["path"]), env=env, own_folder=True)
        if undone["removed"]:
            raise WorktreeError(t("git worktree add failed: {error}. What it had already created (folder or "
                                  "branch) was taken back.", error=error))
    note = dict(rec, cwd=rec["path"], created_at=time.time(), incomplete=True, error=error)
    try:
        update(bus_dir, lambda data: data.__setitem__(rec["name"], note))
    except (WorktreeError, OSError) as exc:
        raise WorktreeError(t("git worktree add failed: {error}. Left behind: {path} (branch {branch}); it "
                              "could not be noted in this run ({reason}). Check it by hand.", error=error,
                              path=rec["path"], branch=rec["branch"], reason=exc))
    raise WorktreeError(t("git worktree add failed: {error}. Left behind and noted in this run: {path} (branch "
                          "{branch}). Check it with `ah01 --worktree list` and remove it with `ah01 --worktree "
                          "remove {name} --force`.", error=error, path=rec["path"], branch=rec["branch"],
                          name=rec["name"]))


def rollback(bus_dir, rec, active=False, env=None, own_folder=False):
    """Takes back a worktree that THIS call created: worktree, branch and note. Only if it is provably
    untouched: no live worker in it (`active` False), clean including ignored files, its HEAD still on the
    base commit and on its own branch, and that branch still on the base commit. With own_folder=True
    (after a failed add) its folder must also exist and be the worktree git knows at that path. Otherwise
    it stays noted and the result says why. Never a repository wide `git worktree prune`.
    Returns {"removed": bool, "reason": str|None}."""
    try:
        if active is None or active:
            return {"removed": False, "reason": t("a live worker may already work in it") if active
                    else t("live workers unknown")}
        work = work_root(bus_dir, env)
        path, repo = managed_path(rec.get("path") or "", work), check_repo(rec.get("repo") or "")
        if path is None:
            return {"removed": False, "reason": t("not a folder directly in $WORK_DIR")}
        state = status_of(rec, active=False, work=work)
        base = rec.get("base_commit")
        if state["registered_in_git"] is None:
            return {"removed": False, "reason": "; ".join(state["reasons"]) or t("state unknown")}
        if own_folder and not (state["exists"] and state["registered_in_git"]):
            return {"removed": False, "reason": t("the folder is not a worktree that git knows")}
        if (state["dirty"] or state["dirty"] is None or state["unmerged_unknown"] or state["unmerged"] is None
                or (state["branch_head"] and state["branch_head"] != base)
                or (state["worktree_head"] and state["worktree_head"] != base)
                or (state["exists"] and state["worktree_branch"] != rec.get("branch"))
                or state["checked_out_elsewhere"]
                or (state["exists"] and not state["registered_in_git"])):
            return {"removed": False, "reason": t("it already has changes or commits")}
        if state["exists"]:
            res = git(["worktree", "remove", "--", path], repo)
            if res.returncode != 0:
                return {"removed": False, "reason": _detail(res)}
        elif state["registered_in_git"]:
            drop_admin_entry(repo, path)
        if state["branch_head"]:
            res = git(["branch", "-D", "--end-of-options", rec["branch"]], repo)
            if res.returncode != 0:
                return {"removed": False, "reason": t("branch kept: {error}", error=_detail(res))}
        update(bus_dir, lambda data: data.pop(rec["name"], None))
        return {"removed": True, "reason": None}
    except (WorktreeError, OSError) as exc:
        return {"removed": False, "reason": str(exc)}


def confirm_spawn(bus_dir, name, path):
    """The worker of a worktree created with pending=True has started and is registered: lifts
    spawn_uncertain from its note, but only if the note still belongs to `path`. Returns True if it did.
    Raises WorktreeError or OSError when the note cannot be written; then the worktree stays protected."""
    done = []

    def clear(data):
        rec = data.get(name)
        if isinstance(rec, dict) and rec.get("path") == path:
            rec.pop("spawn_uncertain", None)
            rec.pop("spawn_error", None)
            done.append(True)

    update(bus_dir, clear)
    return bool(done)


def drop_admin_entry(repo, path):
    """Removes git's administration entry <git-common-dir>/worktrees/<entry> of the one missing worktree
    `path`, and only that: its gitdir file must name exactly `path` (no symlink followed), exactly one
    entry may match, and it must not be locked. The repository wide `git worktree prune` would also drop
    the entries of other worktrees that are only missing for a while (an unmounted disk)."""
    if os.path.lexists(path):
        raise WorktreeError(t("{path} exists again; git's entry was left as it is.", path=path))
    res = git(["rev-parse", "--git-common-dir"], repo)
    common = res.stdout.strip()
    if res.returncode != 0 or not common:
        raise WorktreeError(t("git rev-parse --git-common-dir failed: {error}", error=_detail(res)))
    # The whole chain up to and including worktrees/: a linked admin folder is never read or deleted.
    folder = canonical(os.path.join(os.path.normpath(os.path.join(repo, common)), "worktrees"))
    matches = []
    try:
        entries = sorted(os.listdir(folder))
    except OSError as exc:
        raise WorktreeError(t("git's entry for {path} cannot be found: {error}", path=path, error=exc))
    for entry in entries:
        admin = os.path.join(folder, entry)
        gitdir = os.path.join(admin, "gitdir")
        try:
            if not stat.S_ISDIR(os.lstat(admin).st_mode) or not stat.S_ISREG(os.lstat(gitdir).st_mode):
                continue
            with open(gitdir, encoding="utf-8") as handle:
                named = handle.read().rstrip("\n")
        except (OSError, ValueError):
            continue
        named = os.path.normpath(os.path.join(admin, named))   # relative with worktree.useRelativePaths
        try:
            if os.path.basename(named) == ".git" and canonical(os.path.dirname(named)) == path:
                matches.append(admin)
        except WorktreeError:
            continue
    if len(matches) != 1:
        raise WorktreeError(t("git's entry for {path} could not be identified exactly ({count} found); it was "
                              "left as it is.", path=path, count=len(matches)))
    if os.path.lexists(os.path.join(matches[0], "locked")):
        raise WorktreeError(t("git's entry for {path} is locked (git worktree lock); it was left as it is.",
                              path=path))
    _platform.rmtree_readonly(matches[0])


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def active_names(reg, live, worktrees, exclude=()):
    """{worktree name: [live workers that still work in it]}, or None if that is unknown: no live list
    (live is None), an unreadable worker registry (reg is None), or a live block of the run whose entry
    cannot be assigned (not readable, neither name nor start folder, or a relative start folder).

    A worker counts by its name and by the folder it was started in (cwd in workers.json): a reviewer
    started with --cwd inside another worker's worktree protects it as well. Blocks in `exclude` (just
    closed, or adopted by this spawn) do not count."""
    if live is None or reg is None:
        return None
    out = {}
    roots = {}
    for name, rec in worktrees.items():
        try:
            roots[name] = canonical(rec.get("path") or "")
        except WorktreeError:
            roots[name] = os.path.realpath(rec.get("path") or "") if rec.get("path") else ""
    for block, entry in reg.items():
        if block not in live or block in exclude:
            continue
        if not isinstance(entry, dict):
            return None
        tree = entry.get("worktree") if isinstance(entry.get("worktree"), dict) else {}
        name, folders = entry.get("name"), [f for f in (entry.get("cwd"), tree.get("path")) if f]
        if not name and not folders:
            return None
        label = name or block
        if name in worktrees:
            out.setdefault(name, []).append(label)
        for folder in folders:
            if not isinstance(folder, str) or not os.path.isabs(folder):
                return None
            real = os.path.realpath(folder)
            for wname, root in roots.items():
                if root and (real == root or real.startswith(root + os.sep)) and label not in out.get(wname, []):
                    out.setdefault(wname, []).append(label)
    return out


def _workers_in(active, name):
    """Names of the live workers in worktree `name`, as far as `active` knows them."""
    found = active.get(name) if isinstance(active, dict) else None
    return list(found) if found else [name]


def status_of(rec, active, work=None):
    """Live state of one worktree. `active` is True, False or None (unknown).

    unmerged is True when a commit of the noted branch or of the worktree's real HEAD (detached or on
    another branch, also read from git's entry when the folder is gone) is not in the repository's HEAD,
    and also when that cannot be checked (unmerged_unknown, also set when a git call of the check fails).
    A worktree whose worker start was unclear (spawn_uncertain) or whose creation failed half way
    (incomplete) is never safe to remove: only --force takes it."""
    path, repo, branch = rec.get("path") or "", rec.get("repo") or "", rec.get("branch") or ""
    out = dict(name=rec.get("name"), path=path, branch=branch, repo=repo, base_commit=rec.get("base_commit"),
               exists=False, registered_in_git=None, active_worker=active, dirty=None, ignored=None,
               unmerged=None, unmerged_unknown=False, commits_ahead=None, branch_head=None, worktree_head=None,
               worktree_branch=None, detached=None, checked_out_elsewhere=[], repo_head=None,
               inside_work_dir=None if work is None else inside_work(path, work), safe_to_remove=False,
               reasons=[])
    if rec.get("incomplete"):
        out["incomplete"] = True
    if rec.get("spawn_uncertain"):
        out["spawn_uncertain"] = True
    reasons = out["reasons"]
    try:
        repo = check_repo(repo)
        real = canonical(path)
        out["exists"] = os.path.isdir(real) and not os.path.islink(real)
        listing = _git_worktrees(repo)
        entry = listing.get(real)
        out["registered_in_git"] = entry is not None
        out["branch_head"] = _branch_head(repo, branch) if branch else None
        out["repo_head"] = _commit(repo, "HEAD")
        unclear = []
        if out["exists"]:
            head = git(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], real)
            out["worktree_head"] = head.stdout.strip() if head.returncode == 0 and head.stdout.strip() else None
            if not out["worktree_head"]:
                unclear.append(t("the worktree's HEAD cannot be read"))
            sym = git(["symbolic-ref", "--short", "-q", "HEAD"], real)
            if sym.returncode == 0:
                out["worktree_branch"], out["detached"] = sym.stdout.strip(), False
            elif sym.returncode == 1:
                out["detached"] = True
            else:
                unclear.append(t("the worktree's branch cannot be read"))
            res = git(["status", "--porcelain", "-z", "--untracked-files=all", "--ignored=matching"], real)
            if res.returncode != 0:
                raise WorktreeError(t("git status failed: {error}", error=_detail(res)))
            changes = [item for item in res.stdout.split("\0") if item]
            out["ignored"] = any(item.startswith("!! ") for item in changes)
            out["dirty"] = bool(changes)
        else:
            out["dirty"] = out["ignored"] = False
            if entry is not None:
                # The folder is gone, git's entry is still there: its HEAD is still a commit of this worktree.
                out["worktree_head"], out["detached"] = entry["head"], entry["detached"]
                if entry["branch"] and entry["branch"].startswith("refs/heads/"):
                    out["worktree_branch"] = entry["branch"][len("refs/heads/"):]
        out["checked_out_elsewhere"] = sorted(p for p, e in listing.items()
                                              if p != real and branch and e["branch"] == "refs/heads/" + branch)
        heads = list(dict.fromkeys(h for h in (out["branch_head"], out["worktree_head"]) if h))
        if not out["repo_head"] and heads:
            unclear.append(t("the repository has no HEAD"))
        missing = [h for h in heads if out["repo_head"] and not _is_ancestor(repo, h, out["repo_head"])]
        if missing:
            res = git(["rev-list", "--count", *missing, "--not", out["repo_head"]], repo)
            count = res.stdout.strip()
            out["commits_ahead"] = int(count) if res.returncode == 0 and count.isdigit() else None
        elif not unclear:
            out["commits_ahead"] = 0
        out["unmerged"] = bool(missing or unclear)
        out["unmerged_unknown"] = bool(unclear)
    except WorktreeError as exc:
        reasons.append(str(exc))
        if out["unmerged"] is None:
            out["unmerged_unknown"] = True   # the merge state was never confirmed
        return out
    if out["inside_work_dir"] is False:
        reasons.append(t("not a folder directly in $WORK_DIR"))
    if active is None:
        reasons.append(t("live workers unknown (Rex query failed or workers.json unreadable)"))
    elif active:
        reasons.append(t("a live worker still works in it"))
    if out["dirty"]:
        reasons.append(t("uncommitted, untracked or ignored files"))
    for item in unclear:
        reasons.append(t("merge state unknown: {reason}", reason=item))
    if missing:
        reasons.append(t("{count} commit(s) not in the repository's HEAD", count=out["commits_ahead"]
                         if out["commits_ahead"] is not None else "?"))
    if out["exists"] and out["registered_in_git"] is False:
        reasons.append(t("the folder is not a worktree that git knows"))
    for other in out["checked_out_elsewhere"]:
        reasons.append(t("the branch is checked out in another worktree: {path}", path=other))
    if not out["exists"] and entry is not None and entry["locked"]:
        reasons.append(t("git's entry of the missing folder is locked (git worktree lock)"))
    reasons.extend(_held_back(rec))
    out["safe_to_remove"] = not reasons
    return out


def _held_back(rec):
    """Why the note itself holds the worktree back until --force: an unclear worker start, or a creation
    that failed half way."""
    out = []
    if rec.get("spawn_uncertain"):
        out.append(t("the start of its worker was unclear ({error}): a worker may still work in it; check "
                     "that, then remove it with --force", error=rec.get("spawn_error") or "?"))
    if rec.get("incomplete"):
        out.append(t("its creation failed half way ({error}); check it, then remove it with --force",
                     error=rec.get("error") or "?"))
    return out


def status(bus_dir, active=None, env=None):
    """State of all worktrees of the run, sorted by name. `active` is a set or dict of names in use, or
    None (unknown). An unreadable worktrees.json is a WorktreeError, never an empty list."""
    work = checked_roots(bus_dir, env)
    return [status_of(rec, None if active is None else name in active, work)
            for name, rec in sorted(load(bus_dir, strict=True).items())]


# ---------------------------------------------------------------------------
# Remove
# ---------------------------------------------------------------------------

def remove(bus_dir, name, force=False, active=None, env=None):
    """Removes the worktree of worker `name` after the hard checks. Never raises for a refusal. The
    caller holds the run lock and took `active` under it.

    Returns {"name", "status": removed|refused|failed|dry_run, "reason", "path", "branch", ...}. The note
    stays unless worktree folder, git's entry and branch are really gone: a partial result is "failed"."""
    try:
        rec = load(bus_dir, strict=True).get(name)
    except WorktreeError as exc:
        return {"name": name, "status": "failed", "reason": str(exc)}
    if rec is None:
        return {"name": name, "status": "refused", "reason": t("no worktree of this run is noted under this name")}
    base = {"name": name, "path": rec.get("path"), "branch": rec.get("branch")}

    def refused(reason, state=None):
        out = dict(base, status="refused", reason=reason)
        if state:
            out.update(dirty=state["dirty"], unmerged=state["unmerged"], commits_ahead=state["commits_ahead"])
        return out

    try:
        repo = check_repo(rec.get("repo") or "")
    except WorktreeError as exc:
        return refused(str(exc))
    # Hard checks, --force never lifts them. The responsible folder is $WORK_DIR or, for a worktree that
    # ah01 0.2.17 or older created in /tmp/ah01-work, legacy_root. A broken $WORK_DIR (a symlink on its way,
    # a foreign folder) does not block a valid legacy worktree; it only refuses when neither folder fits.
    work_error, path = None, None
    try:
        work = work_root(bus_dir, env)
        path = managed_path(rec.get("path") or "", work)
    except WorktreeError as exc:
        work, work_error = None, str(exc)
    if path is None:
        legacy = legacy_root(bus_dir, env)
        old = managed_path(rec.get("path") or "", legacy) if legacy else None
        if old is not None:
            path, work = old, legacy
    if path is None:
        if work_error:
            return refused(work_error)
        return refused(t("{path} is not a folder directly in $WORK_DIR {work} (or it leads through a symlink)",
                         path=rec.get("path"), work=work))
    if path == repo or repo.startswith(path + os.sep):
        return refused(t("the path is the repository itself"))
    if active is None:
        return refused(t("live workers unknown (Rex query failed or workers.json unreadable); nothing removed"))
    if name in active:
        workers = _workers_in(active, name)
        return refused(t("a live worker still works in it ({workers}); close it first with `ah01 --close "
                         "{targets}`", workers=", ".join(workers), targets=" ".join(workers)))
    state = status_of(rec, active=False, work=work)
    if state["registered_in_git"] is None or state["dirty"] is None:
        return dict(base, status="failed", reason="; ".join(state["reasons"]) or t("state unknown"))
    if state["exists"] and not state["registered_in_git"]:
        return refused(t("the folder is not a worktree that git knows; check it by hand"), state)
    if state["checked_out_elsewhere"]:
        return refused(t("the branch {branch} is checked out in another worktree ({path}); remove or switch "
                         "that one first", branch=rec.get("branch"), path=", ".join(state["checked_out_elsewhere"])),
                       state)
    if not force and state["dirty"]:
        return refused(t("uncommitted, untracked or ignored files (use --force to discard them)"), state)
    if not force and (state["unmerged_unknown"] or state["unmerged"] is None):
        return refused(t("merge state unknown ({reason}); check it by hand, or --force",
                         reason="; ".join(state["reasons"]) or t("state unknown")), state)
    if not force and state["unmerged"]:
        return refused(t("{count} commit(s) not in the repository's HEAD (merge first, or --force)",
                         count=state["commits_ahead"] if state["commits_ahead"] is not None else "?"), state)
    held = _held_back(rec)
    if not force and held:
        return refused("; ".join(held), state)
    if runs.dry_run(env):
        return dict(base, status="dry_run", reason=t("dry run: nothing removed"), dirty=state["dirty"],
                    unmerged=state["unmerged"])
    try:
        if state["exists"]:
            res = git(["worktree", "remove", *(["--force"] if force else []), "--", path], repo)
            if res.returncode != 0:
                return dict(base, status="failed", reason=t("git worktree remove failed: {error}",
                                                            error=_detail(res)))
        elif state["registered_in_git"]:
            drop_admin_entry(repo, path)
        if state["branch_head"]:
            res = git(["branch", "-D" if force else "-d", "--end-of-options", rec["branch"]], repo)
            if res.returncode != 0 and not force and not state["unmerged"] \
                    and state["branch_head"] == rec.get("base_commit"):
                res = git(["branch", "-D", "--end-of-options", rec["branch"]], repo)
            if res.returncode != 0:
                return dict(base, status="failed", folder_removed=True, branch_deleted=False,
                            reason=t("the folder is gone, but the branch {branch} was kept: {error}. The worktree "
                                     "stays noted; run `ah01 --worktree remove {name}` again once that is solved.",
                                     branch=rec["branch"], error=_detail(res), name=name))
        update(bus_dir, lambda data: data.pop(name, None))
    except (WorktreeError, OSError) as exc:
        return dict(base, status="failed", reason=str(exc))
    return dict(base, status="removed", reason=None, forced=bool(force), dirty=state["dirty"],
                unmerged=state["unmerged"], branch_deleted=bool(state["branch_head"]))


def prune(bus_dir, force=False, active=None, env=None):
    """Removes every worktree of the run that no live worker uses and that (without --force) is clean and
    merged. Returns {"removed": [...], "skipped": [...], "failed": [...]}; skipped entries carry the reason."""
    out = {"removed": [], "skipped": [], "failed": []}
    try:
        names = sorted(load(bus_dir, strict=True))
    except WorktreeError as exc:
        out["failed"].append({"name": REGISTRY, "status": "failed", "reason": str(exc)})
        return out
    for name in names:
        res = remove(bus_dir, name, force=force, active=active, env=env)
        if res["status"] in ("removed", "dry_run"):
            out["removed"].append(res)
        elif res["status"] == "failed":
            out["failed"].append(res)
        else:
            out["skipped"].append(res)
    return out


# ---------------------------------------------------------------------------
# Command line: ah01 --worktree list|check|remove|prune
# ---------------------------------------------------------------------------

TEST_DIRS = frozenset(("test", "tests", "__tests__", "spec", "specs"))
TEST_NAMES = ("test_*.*", "*_test.*", "*.test.*", "*.spec.*", "*_spec.*")


def is_test_path(path):
    """True for test files in any language: a folder test(s), __tests__ or spec(s), or a test-like file name."""
    parts = path.lower().split("/")
    return bool(TEST_DIRS.intersection(parts[:-1])) or any(fnmatch.fnmatchcase(parts[-1], p) for p in TEST_NAMES)


def test_changes(path, onto, tip):
    """Test files whose existing lines the worker changed or deleted, or that it deleted, read-only.

    Compares the worktree as it is now (commits and uncommitted changes of tracked files) with the merge
    base of `onto` and `tip`, so commits that reached `onto` after the fork never count as worker changes.
    New test files and lines that were only added are no weakening and stay out."""
    fork = git(["merge-base", onto, tip], path)
    since = fork.stdout.strip() if fork.returncode == 0 and fork.stdout.strip() else onto
    common = ["diff", "--no-ext-diff", "--no-textconv", "--no-renames", "-z", "--diff-filter=MD"]
    names = git([*common, "--name-status", since, "--"], path)
    stats = git([*common, "--numstat", since, "--"], path)
    for res in (names, stats):
        if res.returncode:
            raise WorktreeError(t("git diff failed: {error}", error=_detail(res)))
    fields = names.stdout.split("\0")
    status = {fields[i + 1]: fields[i] for i in range(0, len(fields) - 1, 2) if fields[i] in ("M", "D")}
    found = []
    for record in stats.stdout.split("\0"):
        added, _, rest = record.partition("\t")
        deleted, _, rel = rest.partition("\t")
        if not rel or rel not in status or not is_test_path(rel):
            continue
        added = int(added) if added.isdigit() else None
        deleted = int(deleted) if deleted.isdigit() else None
        kind = "deleted" if status[rel] == "D" else "modified"
        if kind == "deleted" or deleted is None or deleted > 0:
            found.append(dict(path=rel, status=kind, added=added, deleted=deleted))
    return sorted(found, key=lambda item: item["path"])


def check_merge(bus_dir, name, *, base=None, env=None):
    """Check committed tips and report pending worker changes separately, without refreshing the index."""
    rec = load(bus_dir, strict=True).get(name)
    if not rec:
        raise WorktreeError(t("no worktree of this run is noted under this name"))
    repo = check_repo(rec.get("repo"))
    path = canonical(rec.get("path"))
    branch = rec.get("branch")
    if not inside_work(path, checked_roots(bus_dir, env)) or not os.path.isdir(path):
        raise WorktreeError(t("Missing or invalid worktree: {path}", path=path))
    version = re.search(r"\b(\d+)\.(\d+)", git(["--version"], repo).stdout)
    if version and tuple(map(int, version.groups())) < (2, 38):
        raise WorktreeError(t("Worktree check requires Git 2.38 or newer (merge-tree --write-tree)."))
    entry = _git_worktrees(repo).get(path)
    if not entry or os.path.realpath(find_repo(path)[0]) != path:
        raise WorktreeError(t("the folder is not a worktree that git knows"))
    if not isinstance(branch, str) or not branch or entry["branch"] != f"refs/heads/{branch}" or not entry["head"]:
        raise WorktreeError(t("Branch {branch!r} is missing or not checked out in this worktree.", branch=branch))
    tip = _branch_head(repo, branch)
    if tip != entry["head"] or tip != _commit(path, "HEAD"):
        raise WorktreeError(t("the worktree's HEAD cannot be read"))
    onto = check_base(repo, base)
    count = git(["rev-list", "--count", f"{onto}..{tip}"], repo)
    if count.returncode or not count.stdout.strip().isdigit():
        raise WorktreeError(t("git rev-list failed: {error}", error=_detail(count)))
    changes = git(["status", "--porcelain", "-z", "--no-renames", "--untracked-files=all"], path)
    if changes.returncode:
        raise WorktreeError(t("git status failed: {error}", error=_detail(changes)))
    dirty = [item[3:] for item in changes.stdout.split("\0") if item]

    # merge-tree creates tree and blob objects even on conflicts. Keep them out of the repository.
    objects = git(["rev-parse", "--path-format=absolute", "--git-path", "objects"], repo)
    if objects.returncode:
        raise WorktreeError(t("git rev-parse failed: {error}", error=_detail(objects)))
    alternate = json.dumps(objects.stdout.rstrip("\n"), ensure_ascii=False)
    with tempfile.TemporaryDirectory(prefix="ah01-merge-") as scratch:
        result = git(["merge-tree", "--write-tree", "--name-only", "-z", onto, tip], repo,
                     object_dirs=(scratch, alternate))
    if result.returncode == 129:
        raise WorktreeError(t("Worktree check requires Git 2.38 or newer (merge-tree --write-tree)."))
    if result.returncode not in (0, 1):
        raise WorktreeError(t("git merge-tree failed: {error}", error=_detail(result)))
    # NUL-delimited tree id and paths, then a blank field followed by diagnostic messages.
    conflicts = result.stdout.partition("\0\0")[0].rstrip("\0").split("\0")[1:]
    return dict(clean=result.returncode == 0 and not dirty, base=base or "HEAD", branch=branch,
                commits_ahead=int(count.stdout), dirty_files=dirty, conflicts=conflicts,
                test_changes=test_changes(path, onto, tip))


def _check_command(args, bus_dir, prog, env):
    from .core import UsageError
    usage = help_text(prog).split("\n\n")[0]
    name = base = None
    as_json = False
    tokens = iter(args)
    for token in tokens:
        if token == "--json" and not as_json:
            as_json = True
        elif token == "--base" and base is None:
            base = next(tokens, "")
            if not base or base.startswith("-"):
                raise UsageError(usage, 2)
        elif token and not token.startswith("-") and name is None:
            name = token
        else:
            raise UsageError(usage, 2)
    if not name:
        raise UsageError(usage, 2)
    try:
        result = check_merge(bus_dir, name, base=base, env=env)
    except (WorktreeError, OSError, ValueError) as exc:
        print(t("Error: --worktree {verb}: {error}", verb="check", error=exc), file=sys.stderr)
        if as_json:
            print(json.dumps({"clean": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(t("{branch} -> {base}: clean {ok}, commits ahead {count}", branch=result["branch"],
                base=result["base"], ok=t("yes") if result["clean"] else t("no"), count=result["commits_ahead"]))
        for item in result["test_changes"]:
            if item["status"] == "deleted":
                detail = t("deleted")
            elif item["deleted"] is None:
                detail = t("binary")
            else:
                detail = f"-{item['deleted']}/+{item['added']}"
            print(t("Test lines modified/deleted: {path} ({detail})", path=item["path"], detail=detail))
        for path in result["dirty_files"]:
            print(t("Uncommitted: {path}", path=path))
        for path in result["conflicts"]:
            print(t("Conflict: {path}", path=path))
    return 0 if result["clean"] else 1


def help_text(prog="ah01"):
    return t("""Usage: {prog} --worktree list [--json]
       {prog} --worktree check <NAME> [--base REF] [--json]
       {prog} --worktree remove <NAME...> [--force] [--json]
       {prog} --worktree prune [--force] [--json]
       {prog} --spawn <NAME> --worktree [--base REF] [--branch NAME] [--cwd DIR] ...
       {prog} --close <NAME...> [--remove-worktree] [--force]

Isolated Git worktrees for workers of this run. `--spawn <NAME> --worktree` creates
$WORK_DIR/wt-<NAME> on a new branch ah01/<NAME> (or --branch) from HEAD (or --base) of the repository
around --cwd or the current folder, and starts the worker there, in the same subfolder. Existing
branches and folders are never overwritten. The worktrees are noted in $BUS_DIR/.runtime/worktrees.json
and stay after --close until they are removed.

  list                 All worktrees of the run: branch, path, exists, dirty, unmerged (commits that
                       the repository's HEAD does not contain), active_worker and safe_to_remove.
  check <NAME>         Test merging the worker branch into HEAD (or --base REF) with Git 2.38+.
                       Exit 1 for conflicts, uncommitted changes or errors. No checkout or index changes.
                       Also lists test files whose existing lines the worker changed or deleted.
  remove <NAME...>     Removes worktree and branch. Refused while a live worker works in it, and
                       without --force also with uncommitted, untracked or ignored files or with
                       commits the repository's HEAD does not contain (also on a detached HEAD).
  prune                Removes all worktrees of the run that are safe to remove (with --force: all
                       without a live worker) and lists what was skipped and why.
  --force              Also removes dirty or unmerged worktrees and deletes their branch. Never lifts
                       the other checks: only folders directly in $WORK_DIR, never through a symlink,
                       never while a live worker of the run uses it.
  --json               Output as JSON.

AH01_DRY_RUN=1 shows what would happen and changes nothing.
""", prog=prog)


def _print_status(items):
    if not items:
        print(t("No worktrees noted in this run."))
        return
    yes, no = t("yes"), t("no")

    def flag(value):
        return "?" if value is None else (yes if value else no)

    for item in items:
        print(f"{item['name']}: {item['branch']}  {item['path']}")
        print("  " + t("exists {exists}, dirty {dirty}, unmerged {unmerged}, active worker {active}, "
                       "safe to remove {safe}", exists=flag(item["exists"]), dirty=flag(item["dirty"]),
                       unmerged=flag(item["unmerged"]), active=flag(item["active_worker"]),
                       safe=flag(item["safe_to_remove"])))
        for reason in item["reasons"]:
            print("  - " + reason)


def _print_result(item):
    if item["status"] == "removed":
        line = t("removed: {name} ({path})", name=item["name"], path=item.get("path"))
    elif item["status"] == "dry_run":
        line = t("would remove: {name} ({path})", name=item["name"], path=item.get("path"))
    elif item["status"] == "refused":
        line = t("kept: {name}: {reason}", name=item["name"], reason=item.get("reason"))
    else:
        line = t("failed: {name}: {reason}", name=item["name"], reason=item.get("reason"))
    print(line, file=sys.stdout if item["status"] in ("removed", "dry_run") else sys.stderr)
    if item.get("note"):
        print("  " + item["note"])


def main(argv, bus_dir, active, prog="ah01", env=None, lock=None):
    """`--worktree list|check|remove|prune`. `active` is a set or dict of worktree names in use, None (unknown),
    or a callable that returns one: then remove and prune ask it only under `lock` (the run lock), so the
    picture of the live workers is fresh and no spawn starts in between."""
    from .core import UsageError
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    if verb == "check":
        return _check_command(rest, bus_dir, prog, env)
    flags = {a for a in rest if a.startswith("-")}
    names = [a for a in rest if not a.startswith("-")]
    allowed = {"list": {"--json"}, "remove": {"--json", "--force"}, "prune": {"--json", "--force"}}.get(verb)
    if allowed is None or flags - allowed or (names and verb != "remove") or (verb == "remove" and not names):
        raise UsageError(help_text(prog).split("\n\n")[0], 2)
    as_json = "--json" in flags

    def snapshot():
        return active() if callable(active) else active

    if verb == "list":
        try:
            items = status(bus_dir, snapshot(), env)
        except WorktreeError as exc:
            print(t("Error: --worktree list: {error}", error=exc), file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps({"bus_dir": bus_dir, "worktrees": items}, ensure_ascii=False, indent=2))
        else:
            _print_status(items)
        return 0
    force = "--force" in flags
    try:
        with (lock() if lock else contextlib.nullcontext()):
            current = snapshot()
            if verb == "remove":
                results = [remove(bus_dir, name, force=force, active=current, env=env)
                           for name in dict.fromkeys(names)]
            else:
                out = prune(bus_dir, force=force, active=current, env=env)
    except WorktreeError as exc:   # the run lock could not be taken: nothing was removed
        print(t("Error: --worktree {verb}: {error}", verb=verb, error=exc), file=sys.stderr)
        if as_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    if verb == "remove":
        if as_json:
            print(json.dumps({"ok": all(r["status"] in ("removed", "dry_run") for r in results),
                              "results": results}, ensure_ascii=False, indent=2))
        else:
            for item in results:
                _print_result(item)
        return 0 if all(r["status"] in ("removed", "dry_run") for r in results) else 1
    if as_json:
        print(json.dumps(dict(out, ok=not out["failed"]), ensure_ascii=False, indent=2))
    else:
        for item in out["removed"] + out["skipped"] + out["failed"]:
            _print_result(item)
        if not any(out.values()):
            print(t("No worktrees noted in this run."))
    return 1 if out["failed"] else 0
