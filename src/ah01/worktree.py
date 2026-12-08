"""Isolated Git worktrees for the workers of a run: `--spawn <name> --worktree`, `--worktree list|remove|prune`
and `--close <name> --remove-worktree`.

Standard library plus the `git` command line, nothing else. Every worktree of a run lives directly in
$WORK_DIR as wt-<name> on its own branch (default ah01/<name>) and is noted in
$BUS_DIR/.runtime/worktrees.json, locked and written atomically like workers.json. The note outlives the
worker: after `--close` the worktree stays visible until it is removed on purpose.

Removing is guarded by checks that hold in every case, even with --force: the worktree must be noted in
this run, its real path must lie directly in the run's $WORK_DIR (never the repository itself, never
through a symlink), and no live worker of the run may still work in it. Without --force, uncommitted or
untracked changes and commits that the repository's current HEAD does not contain also stop the removal.
AH01_DRY_RUN=1 creates, deletes and writes nothing.
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import time

from . import runs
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


class WorktreeError(Exception):
    """A worktree could not be created, checked or removed. The message is meant for people."""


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


def git(args, cwd, timeout=GIT_TIMEOUT_S):
    """Runs `git -C <cwd> <args>`. Returns the CompletedProcess; git missing or a timeout is a WorktreeError."""
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout,
                              env=git_env(), stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise WorktreeError(t("git was not found on this machine. Install Git to use --worktree."))
    except subprocess.TimeoutExpired:
        raise WorktreeError(t("git {command} did not answer within {seconds} seconds.",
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
    """Real paths of all worktrees git knows for `repo`."""
    res = git(["worktree", "list", "--porcelain"], repo)
    if res.returncode != 0:
        raise WorktreeError(t("git worktree list failed: {error}", error=_detail(res)))
    return {os.path.realpath(line[len("worktree "):]) for line in res.stdout.splitlines()
            if line.startswith("worktree ")}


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


def work_root(bus_dir, env=None, create=False):
    """$WORK_DIR of the run, checked: not a symlink itself, a folder of this user. Created with 0700 if asked."""
    work = runs.work_dir(bus_dir, env)
    if create and not os.path.lexists(work):
        os.makedirs(work, mode=0o700, exist_ok=True)
    if os.path.islink(work):
        raise WorktreeError(t("$WORK_DIR {path} is a symlink. Worktrees are only created in and removed from a "
                              "real folder.", path=work))
    if os.path.lexists(work):
        if not os.path.isdir(work):
            raise WorktreeError(t("$WORK_DIR {path} is not a folder.", path=work))
        if hasattr(os, "getuid") and os.stat(work).st_uid != os.getuid():
            raise WorktreeError(t("$WORK_DIR {path} belongs to another user.", path=work))
    return work


def inside_work(path, work):
    """True if `path` is, resolved, a direct child folder wt-* of the resolved $WORK_DIR and not a symlink."""
    if not path or "\0" in path or os.path.islink(path):
        return False
    real, root = os.path.realpath(path), os.path.realpath(work)
    return (os.path.dirname(real) == root and os.path.basename(real).startswith(PREFIX)
            and os.path.normpath(path) == os.path.join(root, os.path.basename(real)))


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
    """Full commit id of the base ref (default HEAD). Refs that look like options are refused."""
    ref = base or "HEAD"
    if ref.startswith("-") or "\0" in ref or any(ch.isspace() for ch in ref):
        raise WorktreeError(t("Invalid base ref {ref!r}.", ref=ref))
    commit = _commit(repo, ref)
    if not commit:
        if base:
            raise WorktreeError(t("The base ref {ref!r} names no commit in {repo}.", ref=ref, repo=repo))
        raise WorktreeError(t("The repository {repo} has no commit yet. Make a first commit before starting a "
                              "worker with --worktree.", repo=repo))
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


def load(bus_dir):
    """{worker name: record} from worktrees.json. Read only, no lock (os.replace is atomic)."""
    if not bus_dir:
        return {}
    try:
        with open(registry_path(bus_dir), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError, TypeError):
        return {}
    return {name: rec for name, rec in data.items() if isinstance(rec, dict)} if isinstance(data, dict) else {}


def update(bus_dir, mutate):
    """Read-modify-write of worktrees.json under an exclusive lock, written atomically. Not in a dry run."""
    if runs.dry_run() or not bus_dir:
        return False
    from . import core
    target = registry_path(bus_dir)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    lock_fd = os.open(runs.runtime_path(bus_dir, LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        data = load(bus_dir)
        mutate(data)
        core.write_atomic(target, json.dumps(data, ensure_ascii=False, indent=2))
    finally:
        os.close(lock_fd)
    return True


def compact(record):
    return {key: record.get(key) for key in COMPACT_KEYS}


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def plan(bus_dir, name, base_dir, base=None, branch=None, env=None):
    """Checks everything and computes the worktree of worker `name` without creating anything."""
    if name in load(bus_dir):
        rec = load(bus_dir)[name]
        raise WorktreeError(t("A worktree for worker {name!r} is still noted in this run ({path}). Remove it "
                              "first with `ah01 --worktree remove {name}` or choose another name.",
                              name=name, path=rec.get("path")))
    folder = slug(name)
    repo, sub = find_repo(base_dir)
    base_commit = check_base(repo, base)
    branch = check_branch(repo, branch if branch is not None else BRANCH_PREFIX + folder)
    work = work_root(bus_dir, env)
    path = os.path.join(os.path.realpath(work) if os.path.lexists(work) else work, PREFIX + folder)
    if os.path.lexists(path):
        raise WorktreeError(t("The folder {path} already exists. It is never overwritten: choose another worker "
                              "name or clean up that folder first.", path=path))
    root = os.path.realpath(repo)
    if os.path.realpath(path) == root or root.startswith(os.path.realpath(path) + os.sep):
        raise WorktreeError(t("The worktree {path} would contain the repository itself.", path=path))
    return {"name": name, "path": path, "branch": branch, "repo": repo, "base_commit": base_commit,
            "subpath": sub, "base_ref": base or "HEAD"}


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


def create(bus_dir, name, base_dir, base=None, branch=None, env=None):
    """Creates the worktree for worker `name` and notes it. In a dry run only the plan comes back.

    Returns the record: name, path, branch, repo, base_commit, subpath, cwd (start folder of the worker),
    created_at, and dry_run: true in a dry run."""
    rec = plan(bus_dir, name, base_dir, base, branch, env)
    if runs.dry_run(env):
        return dict(rec, cwd=_start_folder(rec, created=False), dry_run=True)
    work = work_root(bus_dir, env, create=True)
    rec["path"] = os.path.join(os.path.realpath(work), os.path.basename(rec["path"]))
    if os.path.lexists(rec["path"]):
        raise WorktreeError(t("The folder {path} already exists. It is never overwritten: choose another worker "
                              "name or clean up that folder first.", path=rec["path"]))
    res = git(["worktree", "add", "-b", rec["branch"], "--", rec["path"], rec["base_commit"]], rec["repo"],
              timeout=GIT_ADD_TIMEOUT_S)
    if res.returncode != 0:
        raise WorktreeError(t("git worktree add failed: {error}", error=_detail(res)))
    if not inside_work(rec["path"], work):
        # Never expected: then the folder is not ours to keep or to delete. Leave it, report it.
        raise WorktreeError(t("The new worktree {path} is not a folder directly in $WORK_DIR. It was left as "
                              "it is; check it by hand.", path=rec["path"]))
    rec["cwd"] = _start_folder(rec, created=True)
    rec["created_at"] = time.time()
    try:
        update(bus_dir, lambda data: data.__setitem__(name, rec))
    except BaseException:
        rollback(bus_dir, rec)
        raise
    return rec


def rollback(bus_dir, rec):
    """Takes back a worktree that THIS call created: worktree, branch and note. Only if it is still
    untouched (clean, branch still on its base commit); otherwise it stays and the result says why.
    Returns {"removed": bool, "reason": str|None}."""
    try:
        state = status_of(rec, active=False)
        if state["dirty"] or (state["branch_head"] and state["branch_head"] != rec.get("base_commit")):
            return {"removed": False, "reason": t("it already has changes or commits")}
        if state["exists"]:
            res = git(["worktree", "remove", "--", rec["path"]], rec["repo"])
            if res.returncode != 0:
                return {"removed": False, "reason": _detail(res)}
        else:
            git(["worktree", "prune"], rec["repo"])
        if state["branch_head"]:
            git(["branch", "-D", "--end-of-options", rec["branch"]], rec["repo"])
        update(bus_dir, lambda data: data.pop(rec["name"], None))
        return {"removed": True, "reason": None}
    except (WorktreeError, OSError) as exc:
        return {"removed": False, "reason": str(exc)}


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def active_names(reg, live, worktrees):
    """Worktree names a live worker of the run still works in, or None if that is unknown (live is None).

    A worker counts by its name and by the folder it was started in (cwd in workers.json): a reviewer
    started with --cwd inside another worker's worktree protects it as well."""
    if live is None:
        return None
    names = set()
    roots = {name: os.path.realpath(rec.get("path") or "") for name, rec in worktrees.items()}
    for block, entry in (reg or {}).items():
        if block not in live or not isinstance(entry, dict):
            continue
        if entry.get("name") in worktrees:
            names.add(entry["name"])
        tree = entry.get("worktree") if isinstance(entry.get("worktree"), dict) else {}
        for folder in (entry.get("cwd"), tree.get("path")):
            if not folder:
                continue
            real = os.path.realpath(folder)
            names.update(name for name, root in roots.items() if root and (real == root
                                                                          or real.startswith(root + os.sep)))
    return names


def status_of(rec, active, work=None):
    """Live state of one worktree. `active` is True, False or None (unknown)."""
    path, repo, branch = rec.get("path") or "", rec.get("repo") or "", rec.get("branch") or ""
    out = dict(name=rec.get("name"), path=path, branch=branch, repo=repo, base_commit=rec.get("base_commit"),
               exists=bool(path) and os.path.isdir(path) and not os.path.islink(path), registered_in_git=None,
               active_worker=active, dirty=None, unmerged=None, commits_ahead=None, branch_head=None,
               repo_head=None, inside_work_dir=None if work is None else inside_work(path, work),
               safe_to_remove=False, reasons=[])
    reasons = out["reasons"]
    if not os.path.isdir(repo):
        reasons.append(t("repository {repo} is missing", repo=repo))
        return out
    try:
        out["registered_in_git"] = os.path.realpath(path) in _git_worktrees(repo)
        out["branch_head"] = _branch_head(repo, branch) if branch else None
        out["repo_head"] = _commit(repo, "HEAD")
        if out["exists"]:
            res = git(["status", "--porcelain", "--untracked-files=all"], path)
            if res.returncode != 0:
                raise WorktreeError(t("git status failed: {error}", error=_detail(res)))
            out["dirty"] = bool(res.stdout.strip())
        else:
            out["dirty"] = False
        if out["branch_head"]:
            if not out["repo_head"]:
                out["unmerged"] = True
            else:
                out["unmerged"] = not _is_ancestor(repo, out["branch_head"], out["repo_head"])
                if out["unmerged"]:
                    res = git(["rev-list", "--count", f"{out['repo_head']}..{out['branch_head']}"], repo)
                    out["commits_ahead"] = int(res.stdout.strip()) if res.returncode == 0 and \
                        res.stdout.strip().isdigit() else None
                else:
                    out["commits_ahead"] = 0
        else:
            out["unmerged"] = False
    except WorktreeError as exc:
        reasons.append(str(exc))
        return out
    if out["inside_work_dir"] is False:
        reasons.append(t("not a folder directly in $WORK_DIR"))
    if active is None:
        reasons.append(t("live workers unknown (Rex query failed)"))
    elif active:
        reasons.append(t("a live worker still works in it"))
    if out["dirty"]:
        reasons.append(t("uncommitted or untracked changes"))
    if out["unmerged"]:
        reasons.append(t("{count} commit(s) not in the repository's HEAD", count=out["commits_ahead"]
                         if out["commits_ahead"] is not None else "?"))
    if out["exists"] and out["registered_in_git"] is False:
        reasons.append(t("the folder is not a worktree that git knows"))
    out["safe_to_remove"] = not reasons
    return out


def status(bus_dir, active=None, env=None):
    """State of all worktrees of the run, sorted by name. `active` is a set of names or None (unknown)."""
    try:
        work = runs.work_dir(bus_dir, env)
    except (TypeError, ValueError):
        work = None
    return [status_of(rec, None if active is None else name in active, work)
            for name, rec in sorted(load(bus_dir).items())]


# ---------------------------------------------------------------------------
# Remove
# ---------------------------------------------------------------------------

def remove(bus_dir, name, force=False, active=None, env=None):
    """Removes the worktree of worker `name` after the hard checks. Never raises for a refusal.

    Returns {"name", "status": removed|refused|failed|dry_run, "reason", "path", "branch", ...}."""
    rec = load(bus_dir).get(name)
    if rec is None:
        return {"name": name, "status": "refused", "reason": t("no worktree of this run is noted under this name")}
    base = {"name": name, "path": rec.get("path"), "branch": rec.get("branch")}

    def refused(reason, state=None):
        out = dict(base, status="refused", reason=reason)
        if state:
            out.update(dirty=state["dirty"], unmerged=state["unmerged"], commits_ahead=state["commits_ahead"])
        return out

    try:
        work = work_root(bus_dir, env)
    except WorktreeError as exc:
        return refused(str(exc))
    path, repo = rec.get("path") or "", rec.get("repo") or ""
    # Hard checks, --force never lifts them.
    if not inside_work(path, work) and not (not os.path.lexists(path) and _plain_child(path, work)):
        return refused(t("{path} is not a folder directly in $WORK_DIR {work} (or it is a symlink)",
                         path=path, work=work))
    if not repo or os.path.realpath(path) == os.path.realpath(repo):
        return refused(t("the path is the repository itself"))
    is_active = None if active is None else name in active
    if is_active is None:
        return refused(t("live workers unknown (Rex query failed); nothing removed"))
    if is_active:
        return refused(t("a live worker still works in it; close it first with `ah01 --close {name}`", name=name))
    state = status_of(rec, active=False, work=work)
    if state["registered_in_git"] is None or (state["exists"] and state["dirty"] is None):
        return dict(base, status="failed", reason="; ".join(state["reasons"]) or t("state unknown"))
    if state["exists"] and not state["registered_in_git"]:
        return refused(t("the folder is not a worktree that git knows; check it by hand"), state)
    if not force and state["dirty"]:
        return refused(t("uncommitted or untracked changes (use --force to discard them)"), state)
    if not force and state["unmerged"]:
        return refused(t("{count} commit(s) not in the repository's HEAD (merge first, or --force)",
                         count=state["commits_ahead"] if state["commits_ahead"] is not None else "?"), state)
    if runs.dry_run(env):
        return dict(base, status="dry_run", reason=t("dry run: nothing removed"), dirty=state["dirty"],
                    unmerged=state["unmerged"])
    try:
        if state["exists"]:
            res = git(["worktree", "remove", *(["--force"] if force else []), "--", path], repo)
            if res.returncode != 0:
                return dict(base, status="failed", reason=t("git worktree remove failed: {error}",
                                                            error=_detail(res)))
        else:
            git(["worktree", "prune"], repo)
        branch_note = None
        if state["branch_head"]:
            res = git(["branch", "-D" if force else "-d", "--end-of-options", rec["branch"]], repo)
            if res.returncode != 0 and not force and not state["unmerged"] \
                    and state["branch_head"] == rec.get("base_commit"):
                res = git(["branch", "-D", "--end-of-options", rec["branch"]], repo)
            if res.returncode != 0:
                branch_note = t("branch kept: {error}", error=_detail(res))
        update(bus_dir, lambda data: data.pop(name, None))
    except (WorktreeError, OSError) as exc:
        return dict(base, status="failed", reason=str(exc))
    out = dict(base, status="removed", reason=None, forced=bool(force), dirty=state["dirty"],
               unmerged=state["unmerged"], branch_deleted=branch_note is None and bool(state["branch_head"]))
    if branch_note:
        out["note"] = branch_note
    return out


def _plain_child(path, work):
    """A path that is gone is still checked by its name: directly in $WORK_DIR, called wt-*."""
    if not path or "\0" in path:
        return False
    root = os.path.realpath(work)
    parent = os.path.realpath(os.path.dirname(path))
    return parent == root and os.path.basename(path).startswith(PREFIX) and os.path.basename(path) not in ("", ".", "..")


def prune(bus_dir, force=False, active=None, env=None):
    """Removes every worktree of the run that no live worker uses and that (without --force) is clean and
    merged. Returns {"removed": [...], "skipped": [...], "failed": [...]}; skipped entries carry the reason."""
    out = {"removed": [], "skipped": [], "failed": []}
    for name in sorted(load(bus_dir)):
        res = remove(bus_dir, name, force=force, active=active, env=env)
        if res["status"] in ("removed", "dry_run"):
            out["removed"].append(res)
        elif res["status"] == "failed":
            out["failed"].append(res)
        else:
            out["skipped"].append(res)
    return out


# ---------------------------------------------------------------------------
# Command line: ah01 --worktree list|remove|prune
# ---------------------------------------------------------------------------

def help_text(prog="ah01"):
    return t("""Usage: {prog} --worktree list [--json]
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
  remove <NAME...>     Removes worktree and branch. Refused while a live worker works in it, and
                       without --force also with uncommitted or untracked changes or unmerged commits.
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


def main(argv, bus_dir, active, prog="ah01", env=None):
    """`--worktree list|remove|prune`. `active` is a set of worktree names in use, or None (unknown)."""
    from .core import UsageError
    verb, rest = (argv[0], argv[1:]) if argv else ("", [])
    flags = {a for a in rest if a.startswith("-")}
    names = [a for a in rest if not a.startswith("-")]
    allowed = {"list": {"--json"}, "remove": {"--json", "--force"}, "prune": {"--json", "--force"}}.get(verb)
    if allowed is None or flags - allowed or (names and verb != "remove") or (verb == "remove" and not names):
        raise UsageError(help_text(prog).split("\n\n")[0], 2)
    as_json = "--json" in flags
    if verb == "list":
        items = status(bus_dir, active, env)
        if as_json:
            print(json.dumps({"bus_dir": bus_dir, "worktrees": items}, ensure_ascii=False, indent=2))
        else:
            _print_status(items)
        return 0
    force = "--force" in flags
    if verb == "remove":
        results = [remove(bus_dir, name, force=force, active=active, env=env) for name in dict.fromkeys(names)]
        if as_json:
            print(json.dumps({"ok": all(r["status"] in ("removed", "dry_run") for r in results),
                              "results": results}, ensure_ascii=False, indent=2))
        else:
            for item in results:
                _print_result(item)
        return 0 if all(r["status"] in ("removed", "dry_run") for r in results) else 1
    out = prune(bus_dir, force=force, active=active, env=env)
    if as_json:
        print(json.dumps(dict(out, ok=not out["failed"]), ensure_ascii=False, indent=2))
    else:
        for item in out["removed"] + out["skipped"] + out["failed"]:
            _print_result(item)
        if not any(out.values()):
            print(t("No worktrees noted in this run."))
    return 1 if out["failed"] else 0
