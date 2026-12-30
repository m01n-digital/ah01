"""Tests of worktree.py and its wiring into --spawn, --list, --close and --worktree.

Every test works on real throwaway Git repositories below the private test directory. Rex is never
called: the core tests pass the FakeAdapter of test_core.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from tests.helpers import IsolatedCase
from tests.test_core import CoreCase, FakeAdapter, worker

from ah01 import core, i18n, runs, worktree as wt


class GitCase(IsolatedCase):
    """A run directory and a Git repository with two commits and a subfolder src/."""

    def setUp(self):
        super().setUp()
        os.environ.update(GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                          GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid",
                          GIT_CONFIG_NOSYSTEM="1")
        self.bus = os.path.join(self.state, "runs", "20260101-0000-demo-abcd")
        os.makedirs(os.path.join(self.bus, ".runtime"))
        self.repo = self.make_repo("repo")
        self.work = runs.work_dir(self.bus)

    def sh(self, *args, cwd=None, check=True):
        res = subprocess.run(["git", *args], cwd=cwd or self.repo, capture_output=True, text=True, timeout=30,
                             env=wt.git_env())
        if check and res.returncode != 0:
            raise AssertionError(f"git {args}: {res.stderr}")
        return res.stdout.strip()

    def make_repo(self, name, commits=True):
        repo = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(repo, "src"))
        self.sh("init", "-q", "-b", "main", cwd=repo)
        if commits:
            self.write(os.path.join(repo, "README.txt"), "one\n")
            self.sh("add", ".", cwd=repo)
            self.sh("commit", "-q", "-m", "first", cwd=repo)
            self.write(os.path.join(repo, "src", "main.txt"), "two\n")
            self.sh("add", ".", cwd=repo)
            self.sh("commit", "-q", "-m", "second", cwd=repo)
        return os.path.realpath(repo)

    def head(self, repo=None, ref="HEAD"):
        return self.sh("rev-parse", ref, cwd=repo or self.repo)

    def branches(self, repo=None):
        return set(self.sh("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=repo or self.repo).split())

    def git_worktrees(self, repo=None):
        out = self.sh("worktree", "list", "--porcelain", cwd=repo or self.repo)
        return {os.path.realpath(line[9:]) for line in out.splitlines() if line.startswith("worktree ")}

    def commit_in(self, folder, name="change.txt", text="x\n"):
        self.write(os.path.join(folder, name), text)
        self.sh("add", ".", cwd=folder)
        self.sh("commit", "-q", "-m", f"add {name}", cwd=folder)


class Create(GitCase):
    def test_creates_branch_and_folder_in_work_dir_and_notes_it(self):
        rec = wt.create(self.bus, "builder", os.path.join(self.repo, "src"))
        path = os.path.join(os.path.realpath(self.work), "wt-builder")
        self.assertEqual((rec["path"], rec["branch"], rec["repo"]), (path, "ah01/builder", self.repo))
        self.assertEqual(rec["base_commit"], self.head())
        self.assertEqual(rec["cwd"], os.path.join(path, "src"), "the worker starts in the same subfolder")
        self.assertTrue(os.path.isfile(os.path.join(path, "src", "main.txt")))
        self.assertIn(path, self.git_worktrees())
        self.assertIn("ah01/builder", self.branches())
        self.assertEqual(wt.load(self.bus)["builder"]["path"], path)
        if sys.platform != "win32":
            self.assertEqual(os.stat(self.work).st_mode & 0o777, 0o700)
        self.assertEqual(wt.compact(rec), {"path": path, "branch": "ah01/builder", "repo": self.repo,
                                           "base_commit": self.head()})

    def test_subfolder_missing_in_the_base_commit_starts_in_the_root(self):
        os.makedirs(os.path.join(self.repo, "untracked"))
        rec = wt.create(self.bus, "scout", os.path.join(self.repo, "untracked"))
        self.assertEqual(rec["cwd"], rec["path"])

    def test_explicit_base_and_branch(self):
        first = self.head(ref="HEAD~1")
        rec = wt.create(self.bus, "Old Version", self.repo, base="HEAD~1", branch="feature/old")
        self.assertEqual((rec["branch"], rec["base_commit"]), ("feature/old", first))
        self.assertTrue(rec["path"].endswith(os.sep + "wt-old-version"))
        self.assertFalse(os.path.exists(os.path.join(rec["path"], "src", "main.txt")))

    def test_collisions_are_never_overwritten(self):
        self.sh("branch", "ah01/builder")
        with self.assertRaisesRegex(wt.WorktreeError, "already exists"):
            wt.create(self.bus, "builder", self.repo)
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-builder")))
        os.makedirs(os.path.join(self.work, "wt-other"))
        self.write(os.path.join(self.work, "wt-other", "keep.txt"), "mine\n")
        with self.assertRaisesRegex(wt.WorktreeError, "already exists"):
            wt.create(self.bus, "other", self.repo)
        self.assertNotIn("ah01/other", self.branches())
        self.assertTrue(os.path.isfile(os.path.join(self.work, "wt-other", "keep.txt")))
        wt.create(self.bus, "third", self.repo)
        with self.assertRaisesRegex(wt.WorktreeError, "still noted"):
            wt.create(self.bus, "third", self.repo, branch="ah01/third-2")

    def test_refuses_empty_repo_non_git_folder_and_missing_folder(self):
        empty = self.make_repo("empty", commits=False)
        with self.assertRaisesRegex(wt.WorktreeError, "no commit yet"):
            wt.create(self.bus, "builder", empty)
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        with self.assertRaisesRegex(wt.WorktreeError, "not inside a Git repository"):
            wt.create(self.bus, "builder", plain)
        with self.assertRaisesRegex(wt.WorktreeError, "does not exist"):
            wt.create(self.bus, "builder", os.path.join(self.tmp, "nowhere"))
        self.assertEqual(wt.load(self.bus), {})
        self.assertFalse(os.path.exists(self.work))

    def test_missing_git_is_a_clear_error(self):
        os.environ["PATH"] = self.bin
        with self.assertRaisesRegex(wt.WorktreeError, "git was not found"):
            wt.create(self.bus, "builder", self.repo)

    def test_option_injection_and_invalid_names_are_refused(self):
        for base in ("-foo", "--upload-pack=touch x", "--output=/tmp/x", "HEAD bad", "nosuchref"):
            with self.subTest(base=base), self.assertRaises(wt.WorktreeError):
                wt.create(self.bus, "builder", self.repo, base=base)
        for branch in ("-bar", "--force", "@{-1}", "a b", "bad..name", "ends.lock", "", "x\0y"):
            with self.subTest(branch=branch), self.assertRaises(wt.WorktreeError):
                wt.create(self.bus, "builder", self.repo, branch=branch)
        for name in ("..", "../..", "///", "\0"):
            with self.subTest(name=name), self.assertRaises(wt.WorktreeError):
                wt.create(self.bus, name, self.repo)
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_names_cannot_climb_out_of_the_work_dir(self):
        rec = wt.create(self.bus, "../../evil/name", self.repo)
        self.assertEqual(os.path.dirname(rec["path"]), os.path.realpath(self.work))
        self.assertEqual(os.path.basename(rec["path"]), "wt-evil-name")

    def test_symlinked_work_dir_and_target_are_refused(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(os.path.dirname(self.work), exist_ok=True)
        os.symlink(elsewhere, self.work)
        with self.assertRaisesRegex(wt.WorktreeError, "symlink"):
            wt.create(self.bus, "builder", self.repo)
        self.assertEqual(os.listdir(elsewhere), [])
        os.unlink(self.work)
        os.makedirs(self.work, mode=0o700)
        os.symlink(elsewhere, os.path.join(self.work, "wt-builder"))
        with self.assertRaisesRegex(wt.WorktreeError, "already exists"):
            wt.create(self.bus, "builder", self.repo)
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertEqual(self.branches(), {"main"})

    def test_dry_run_creates_and_writes_nothing(self):
        os.environ["AH01_DRY_RUN"] = "1"
        rec = wt.create(self.bus, "builder", os.path.join(self.repo, "src"))
        self.assertTrue(rec["dry_run"])
        self.assertEqual(rec["cwd"], os.path.join(rec["path"], "src"))
        self.assertEqual(rec["base_commit"], self.head())
        self.assertFalse(os.path.exists(self.work))
        self.assertEqual(self.branches(), {"main"})
        self.assertFalse(os.path.exists(wt.registry_path(self.bus)))

    def test_git_environment_cannot_redirect_the_repository(self):
        other = self.make_repo("other")
        os.environ["GIT_DIR"] = os.path.join(other, ".git")
        rec = wt.create(self.bus, "builder", self.repo)
        self.assertEqual(rec["repo"], self.repo)
        self.assertIn("ah01/builder", self.branches())
        self.assertNotIn("ah01/builder", self.branches(other))


class StatusAndRemove(GitCase):
    def setUp(self):
        super().setUp()
        self.rec = wt.create(self.bus, "builder", self.repo)
        self.path = self.rec["path"]

    def tree_state(self, active=frozenset()):
        return {item["name"]: item for item in wt.status(self.bus, set(active))}["builder"]

    def test_clean_worktree_is_safe_to_remove(self):
        state = self.tree_state()
        self.assertEqual((state["exists"], state["registered_in_git"], state["active_worker"], state["dirty"],
                          state["unmerged"], state["commits_ahead"], state["safe_to_remove"]),
                         (True, True, False, False, False, 0, True))
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual((res["status"], res["branch_deleted"]), ("removed", True))
        self.assertFalse(os.path.exists(self.path))
        self.assertNotIn(self.path, self.git_worktrees())
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_dirty_and_untracked_changes_block_removal_without_force(self):
        self.write(os.path.join(self.path, "new.txt"), "untracked\n")
        state = self.tree_state()
        self.assertEqual((state["dirty"], state["safe_to_remove"]), (True, False))
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual((res["status"], res["dirty"]), ("refused", True))
        self.assertTrue(os.path.isfile(os.path.join(self.path, "new.txt")))
        self.assertIn("builder", wt.load(self.bus))
        res = wt.remove(self.bus, "builder", force=True, active=set())
        self.assertEqual(res["status"], "removed")
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.branches(), {"main"})

    def test_unmerged_commits_block_removal_until_merged(self):
        self.commit_in(self.path)
        state = self.tree_state()
        self.assertEqual((state["dirty"], state["unmerged"], state["commits_ahead"]), (False, True, 1))
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual((res["status"], res["unmerged"], res["commits_ahead"]), ("refused", True, 1))
        self.assertIn("ah01/builder", self.branches())
        # The branch moved away from base_commit: the check is against the repository's HEAD.
        self.sh("merge", "-q", "--ff-only", "ah01/builder")
        state = self.tree_state()
        self.assertEqual((state["unmerged"], state["safe_to_remove"]), (False, True))
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")
        self.assertEqual(self.branches(), {"main"})
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "change.txt")), "the merged work stays in the repo")

    def test_force_removes_unmerged_branch(self):
        self.commit_in(self.path)
        res = wt.remove(self.bus, "builder", force=True, active=set())
        self.assertEqual((res["status"], res["forced"], res["unmerged"]), ("removed", True, True))
        self.assertEqual(self.branches(), {"main"})

    def test_live_worker_blocks_removal_even_with_force(self):
        for active in ({"builder"}, None):
            with self.subTest(active=active):
                res = wt.remove(self.bus, "builder", force=True, active=active)
                self.assertEqual(res["status"], "refused")
                self.assertTrue(os.path.isdir(self.path))
        self.assertEqual(self.tree_state({"builder"})["active_worker"], True)
        self.assertIsNone(wt.status(self.bus, None)[0]["active_worker"])
        self.assertFalse(wt.status(self.bus, None)[0]["safe_to_remove"])

    def test_tampered_paths_are_never_removed_even_with_force(self):
        outside = os.path.join(self.tmp, "outside", "wt-builder")
        os.makedirs(outside)
        self.write(os.path.join(outside, "keep.txt"), "mine\n")
        link = os.path.join(os.path.realpath(self.work), "wt-link")
        os.symlink(self.path, link)
        nested = os.path.join(self.path, "src")
        for path in (self.repo, outside, link, nested, os.path.realpath(self.work), "/"):
            with self.subTest(path=path):
                wt.update(self.bus, lambda data: data.__setitem__("builder", dict(self.rec, path=path)))
                res = wt.remove(self.bus, "builder", force=True, active=set())
                self.assertEqual(res["status"], "refused", res)
        self.assertTrue(os.path.isfile(os.path.join(outside, "keep.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "README.txt")))
        self.assertTrue(os.path.isdir(self.path))
        self.assertIn("ah01/builder", self.branches())
        # The repository itself as the worktree path is refused as well.
        wt.update(self.bus, lambda data: data.__setitem__("builder", dict(self.rec, repo=self.path)))
        self.assertEqual(wt.remove(self.bus, "builder", force=True, active=set())["status"], "refused")
        self.assertTrue(os.path.isdir(self.path))

    def test_unknown_name_is_refused(self):
        self.assertEqual(wt.remove(self.bus, "nobody", force=True, active=set())["status"], "refused")

    def test_folder_deleted_by_hand_is_cleaned(self):
        import shutil
        shutil.rmtree(self.path)
        state = self.tree_state()
        self.assertEqual((state["exists"], state["dirty"], state["safe_to_remove"]), (False, False, True))
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual(res["status"], "removed")
        self.assertNotIn(self.path, self.git_worktrees())
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_dry_run_removes_nothing(self):
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "dry_run")
        out = wt.prune(self.bus, force=True, active=set())
        self.assertEqual([r["status"] for r in out["removed"]], ["dry_run"])
        self.assertTrue(os.path.isdir(self.path))
        self.assertIn("ah01/builder", self.branches())
        self.assertIn("builder", wt.load(self.bus))

    def test_prune_removes_only_safe_worktrees(self):
        dirty = wt.create(self.bus, "dirty", self.repo)
        self.write(os.path.join(dirty["path"], "x.txt"), "x\n")
        ahead = wt.create(self.bus, "ahead", self.repo)
        self.commit_in(ahead["path"])
        busy = wt.create(self.bus, "busy", self.repo)
        out = wt.prune(self.bus, active={"busy"})
        self.assertEqual([r["name"] for r in out["removed"]], ["builder"])
        self.assertEqual({r["name"]: r["status"] for r in out["skipped"]},
                         {"ahead": "refused", "busy": "refused", "dirty": "refused"})
        self.assertTrue(all(r["reason"] for r in out["skipped"]))
        self.assertEqual(out["failed"], [])
        out = wt.prune(self.bus, force=True, active={"busy"})
        self.assertEqual(sorted(r["name"] for r in out["removed"]), ["ahead", "dirty"])
        self.assertEqual([r["name"] for r in out["skipped"]], ["busy"])
        self.assertTrue(os.path.isdir(busy["path"]))
        self.assertEqual(sorted(wt.load(self.bus)), ["busy"])

    def test_rollback_takes_back_only_untouched_worktrees(self):
        self.assertEqual(wt.rollback(self.bus, self.rec), {"removed": True, "reason": None})
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.branches(), {"main"})
        other = wt.create(self.bus, "other", self.repo)
        self.write(os.path.join(other["path"], "work.txt"), "x\n")
        self.assertFalse(wt.rollback(self.bus, other)["removed"])
        self.assertTrue(os.path.isfile(os.path.join(other["path"], "work.txt")))

    def test_active_names_by_name_and_by_folder(self):
        noted = wt.load(self.bus)
        reg = {"block:a": {"name": "builder"}, "block:b": {"name": "reviewer", "cwd": os.path.join(self.path, "src")},
               "block:c": {"name": "elsewhere", "cwd": self.repo}}
        self.assertEqual(wt.active_names(reg, {"block:a"}, noted), {"builder": ["builder"]})
        self.assertEqual(wt.active_names(reg, {"block:b"}, noted), {"builder": ["reviewer"]})
        self.assertEqual(wt.active_names(reg, {"block:a", "block:b"}, noted), {"builder": ["builder", "reviewer"]})
        self.assertEqual(wt.active_names(reg, {"block:c"}, noted), {})
        self.assertEqual(wt.active_names(reg, set(), noted), {})
        self.assertEqual(wt.active_names(reg, {"block:a"}, noted, exclude={"block:a"}), {})
        self.assertIsNone(wt.active_names(reg, None, noted))
        self.assertIsNone(wt.active_names(None, {"block:a"}, noted))


class CoreWorktreeBase(CoreCase, GitCase):
    """A run with a FakeAdapter and helpers for --spawn --worktree through core. No tests of its own."""

    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.work = runs.work_dir(self.bus)
        self.adapter = FakeAdapter(self.bus)
        self.fake_bin("claude")

    def spawn(self, *argv, adapter=None):
        return self.run_json(core.cmd_spawn, adapter or self.adapter, "ah01",
                             ["builder", "--claude", "--cwd", os.path.join(self.repo, "src"), *argv])

    def spawn_raising(self, exc_type, *argv):
        """A spawn that is expected to raise exc_type. Returns what it wrote to stderr."""
        err = io.StringIO()
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", err), self.assertRaises(exc_type):
            core.cmd_spawn(self.adapter, "ah01", ["builder", "--claude", "--cwd", os.path.join(self.repo, "src"),
                                                  *argv])
        return err.getvalue()

    def started(self):
        self.assertEqual(self.spawn("--worktree")[0], 0)
        self.adapter.workers = [worker("builder", "block:new")]
        return os.path.join(os.path.realpath(self.work), "wt-builder")


class CoreWorktree(CoreWorktreeBase):
    """--spawn --worktree, --list, --close and --worktree through core with a FakeAdapter."""

    def test_a_number_as_name_leaves_no_worktree_and_no_branch(self):
        for dry in ("", "1"):
            os.environ["AH01_DRY_RUN"] = dry
            with self.subTest(dry=dry), self.assertRaises(core.UsageError) as caught:
                core.cmd_spawn(self.adapter, "ah01", ["1", "--claude", "--cwd", self.repo, "--worktree"])
            self.assertEqual(caught.exception.code, 2)
        self.assertEqual((self.adapter.spawned, wt.load(self.bus)), ([], {}))
        self.assertFalse(os.path.lexists(os.path.join(self.work, "wt-1")))
        self.assertIsNone(wt._branch_head(self.repo, "ah01/1"))

    def test_the_worktree_of_an_earlier_numbered_worker_can_be_removed(self):
        rec = wt.create(self.bus, "1", self.repo)
        self.assertTrue(os.path.isdir(rec["path"]))
        code, out, err = self.run_json(core.main, ["--worktree", "remove", "1", "--json"], adapter=self.adapter)
        self.assertEqual(code, 0, err)
        self.assertFalse(os.path.exists(rec["path"]))

    def test_spawn_starts_the_worker_in_its_worktree_and_lists_it(self):
        code, out, _ = self.spawn("--worktree")
        self.assertEqual(code, 0)
        path = os.path.join(os.path.realpath(self.work), "wt-builder")
        tree = out["result"]["worker"]["worktree"]
        self.assertEqual(tree, {"path": path, "branch": "ah01/builder", "repo": self.repo,
                                "base_commit": self.head(), "cwd": os.path.join(path, "src")})
        self.assertEqual(self.adapter.spawned[0]["cwd"], os.path.join(path, "src"))
        entry = core.registry_load(self.bus)["block:new"]
        self.assertEqual(entry["worktree"]["path"], path)
        self.assertEqual(entry["cwd"], os.path.join(path, "src"))
        self.adapter.workers = [worker("builder", "block:new")]
        code, out, _ = self.run_json(core.cmd_list, self.adapter)
        self.assertEqual(out["result"]["agents"][0]["worktree"],
                         {"path": path, "branch": "ah01/builder", "repo": self.repo, "base_commit": self.head()})

    def test_spawn_without_worktree_has_no_worktree_and_base_branch_need_it(self):
        code, out, _ = self.spawn()
        self.assertEqual(code, 0)
        self.assertNotIn("worktree", out["result"]["worker"])
        for extra in (["--base", "HEAD"], ["--branch=x"]):
            with self.assertRaisesRegex(core.UsageError, "--worktree"):
                self.spawn(*extra)
        self.assertEqual(wt.load(self.bus), {})

    def test_spawn_with_base_and_branch(self):
        code, out, _ = self.spawn("--worktree", "--base=HEAD~1", "--branch", "feature/x")
        self.assertEqual(code, 0)
        self.assertEqual(out["result"]["worker"]["worktree"]["base_commit"], self.head(ref="HEAD~1"))
        self.assertIn("feature/x", self.branches())

    def test_spawn_refuses_invalid_refs_before_anything_starts(self):
        for extra in (["--base=-foo"], ["--branch=-bar"], ["--base", "--upload-pack=x"]):
            with self.subTest(extra=extra), self.assertRaises(core.HostError):
                self.spawn("--worktree", *extra)
        self.assertEqual(self.adapter.spawned, [])
        self.assertEqual(self.branches(), {"main"})

    def test_failed_spawn_rolls_the_worktree_back(self):
        def boom(ctx, **kwargs):
            raise core.HostError("rex split failed")
        self.adapter.spawn = boom
        with self.assertRaises(core.HostError):
            self.spawn("--worktree")
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-builder")))
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_failed_registry_write_after_the_start_keeps_the_worktree(self):
        # Review finding 10: Rex has started the worker already, only workers.json failed. The worktree
        # may be in use: it stays, noted, and the warning names list and remove.
        with mock.patch.object(core, "registry_update", side_effect=OSError("disk full")):
            err = self.spawn_raising(OSError, "--worktree")
        self.assertTrue(os.path.isdir(os.path.join(self.work, "wt-builder")))
        self.assertIn("ah01/builder", self.branches())
        self.assertIn("builder", wt.load(self.bus))
        self.assertIn("--worktree remove builder", err)

    def test_adopting_an_already_running_worker_takes_the_new_worktree_back(self):
        # A block of an earlier attempt whose launcher reported itself (an entry with only a PID).
        core.registry_update(self.bus, lambda reg: reg.update({"block:old": {"pid": 4711}}))
        self.adapter.spawn = lambda ctx, **kw: {"block_id": "block:old", "adopted": True, "reused": True,
                                                "prompt_sent": False, "note": "Adopted."}
        code, out, _ = self.spawn("--worktree")
        self.assertEqual(code, 0)
        self.assertNotIn("worktree", out["result"]["worker"])
        self.assertIn("removed again", out["result"]["worker"]["note"])
        self.assertNotIn("worktree", core.registry_load(self.bus)["block:old"])
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_block_found_after_an_unclear_split_keeps_its_worktree(self):
        # adopted without reused: the block was created by this call, in the new worktree, and its
        # launcher has already reported itself in the registry.
        core.registry_update(self.bus, lambda reg: reg.update({"block:found": {"pid": 4711}}))
        self.adapter.spawn = lambda ctx, **kw: {"block_id": "block:found", "adopted": True, "prompt_sent": False}
        code, out, _ = self.spawn("--worktree")
        self.assertEqual(code, 0)
        self.assertIn("worktree", out["result"]["worker"])
        self.assertIn("builder", wt.load(self.bus))

    def test_live_worker_of_the_same_name_gets_no_worktree(self):
        core.registry_update(self.bus, lambda reg: reg.update({"block:old": {"name": "builder"}}))
        self.adapter.live = {"block:old"}
        with self.assertRaisesRegex(core.HostError, "already running"):
            self.spawn("--worktree")
        self.assertEqual((self.adapter.spawned, self.branches()), ([], {"main"}))
        self.assertFalse(os.path.exists(self.work))
        # A stale entry of a block that is gone does not count.
        self.adapter.live = set()
        self.assertEqual(self.spawn("--worktree")[0], 0)

    def test_dry_run_spawn_plans_the_worktree_only(self):
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, _ = self.spawn("--worktree")
        self.assertEqual(code, 0)
        tree = out["result"]["worker"]["worktree"]
        self.assertTrue(tree["dry_run"])
        self.assertEqual(self.adapter.spawned[0]["cwd"], tree["cwd"])
        self.assertFalse(os.path.exists(self.work))
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

    def test_close_keeps_the_worktree_and_reports_it(self):
        path = self.started()
        self.write(os.path.join(path, "wip.txt"), "x\n")
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder"])
        self.assertEqual(code, 0)
        self.assertEqual(out["closed"], ["block:new"])
        report = out["worktrees"][0]
        self.assertEqual((report["name"], report["status"], report["path"], report["branch"], report["dirty"],
                          report["unmerged"]), ("builder", "kept", path, "ah01/builder", True, False))
        self.assertTrue(os.path.isfile(os.path.join(path, "wip.txt")))
        self.assertIn("builder", wt.load(self.bus))

    def test_close_remove_worktree_removes_a_clean_one(self):
        path = self.started()
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])
        self.assertEqual(code, 0)
        self.assertEqual(out["worktrees"][0]["status"], "removed")
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.branches(), {"main"})

    def test_close_remove_worktree_keeps_unmerged_work_and_fails(self):
        path = self.started()
        self.commit_in(path)
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])
        self.assertEqual(code, 1)
        self.assertEqual(out["closed"], ["block:new"], "the pane is closed all the same")
        self.assertEqual(out["worktrees"][0]["status"], "refused")
        self.assertIn("worktree kept", err)
        self.assertTrue(os.path.isfile(os.path.join(path, "change.txt")))
        self.assertIn("ah01/builder", self.branches())
        self.assertIn("builder", wt.load(self.bus), "still noted, so --worktree list keeps showing it")

    def test_close_remove_worktree_force_removes_unmerged_work(self):
        path = self.started()
        self.commit_in(path)
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01",
                                     ["builder", "--remove-worktree", "--force"])
        self.assertEqual((code, out["worktrees"][0]["status"]), (0, "removed"))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.branches(), {"main"})

    def test_close_remove_worktree_refuses_while_another_live_worker_works_in_it(self):
        path = self.started()
        core.registry_update(self.bus, lambda reg: reg.update({"block:rev": {"name": "reviewer", "cwd": path}}))
        self.adapter.workers.append(worker("reviewer", "block:rev"))
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01",
                                     ["builder", "--remove-worktree", "--force"])
        self.assertEqual((code, out["closed"], out["worktrees"][0]["status"]), (1, ["block:new"], "refused"))
        self.assertTrue(os.path.isdir(path))

    def test_worktree_verb_list_remove_and_prune(self):
        path = self.started()
        self.adapter.live = {"block:new"}
        code, out, _ = self.run_json(core.main, ["--worktree", "list", "--json"], adapter=self.adapter)
        self.assertEqual(code, 0)
        item = out["worktrees"][0]
        self.assertEqual((item["name"], item["path"], item["active_worker"], item["safe_to_remove"]),
                         ("builder", path, True, False))
        code, out, _ = self.run_json(core.main, ["--worktree", "remove", "builder", "--force", "--json"],
                                     adapter=self.adapter)
        self.assertEqual((code, out["results"][0]["status"]), (1, "refused"))
        self.assertTrue(os.path.isdir(path))
        code, out, _ = self.run_json(core.main, ["--worktree", "prune", "--json"], adapter=self.adapter)
        self.assertEqual((code, out["removed"], [r["name"] for r in out["skipped"]]), (0, [], ["builder"]))
        self.adapter.live = set()
        code, out, _ = self.run_json(core.main, ["--worktree", "prune", "--json"], adapter=self.adapter)
        self.assertEqual((code, [r["name"] for r in out["removed"]]), (0, ["builder"]))
        self.assertFalse(os.path.exists(path))

    def test_worktree_verb_human_output_and_usage_errors(self):
        self.started()
        self.adapter.live = set()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            self.assertEqual(core.main(["--worktree", "list"], adapter=self.adapter), 0)
            self.assertEqual(core.main(["--worktree", "remove"], adapter=self.adapter), 2)
            self.assertEqual(core.main(["--worktree", "list", "--force"], adapter=self.adapter), 2)
            self.assertEqual(core.main(["--worktree", "bogus"], adapter=self.adapter), 2)
            self.assertEqual(core.main(["--worktree"], adapter=self.adapter), 2)
        self.assertIn("builder: ah01/builder", out.getvalue())
        self.assertIn("safe to remove yes", out.getvalue())
        self.assertIn("--worktree remove", err.getvalue())

    def test_unknown_live_state_removes_nothing(self):
        path = self.started()

        def fail(ctx):
            raise core.HostError("rex is gone")
        self.adapter.live_ids = fail
        code, out, err = self.run_json(core.main, ["--worktree", "prune", "--force", "--json"], adapter=self.adapter)
        self.assertEqual((code, out["removed"]), (0, []))
        self.assertIn("live workers unknown", err)
        self.assertTrue(os.path.isdir(path))

    def test_help_in_english_and_german(self):
        for lang, words in (("en", ("Usage: ah01 --worktree list", "--remove-worktree", "$WORK_DIR")),
                            ("de", ("Aufruf: ah01 --worktree list", "Isolierte Git-Worktrees", "$WORK_DIR"))):
            for argv in (["--worktree", "--help"], ["--worktree", "-h"], ["--worktree", "list", "--help"],
                         ["--worktree", "remove", "x", "--help"]):
                with self.subTest(lang=lang, argv=argv):
                    i18n.set_language(lang)
                    out = io.StringIO()
                    with mock.patch("sys.stdout", out):
                        self.assertEqual(core.main(argv, adapter=self.adapter), 0)
                    for word in words:
                        self.assertIn(word, out.getvalue())
        i18n.set_language(None)


class Cli(GitCase):
    def test_worktree_help_through_the_command_line(self):
        res = self.cli("--worktree", "--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("ah01 --worktree prune", res.stdout)
        res = self.cli("--lang", "de", "--worktree", "list", "--help")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Aufruf: ah01 --worktree list", res.stdout)
        self.assertIn("Isolierte Git-Worktrees", res.stdout)
        res = self.cli("--help")
        self.assertIn("--remove-worktree", res.stdout)
        self.assertIn("--worktree [--base REF] [--branch NAME]", res.stdout)
        res = self.cli("--lang", "de", "--help")
        self.assertIn("eigenen Git-Worktree", res.stdout)

    def test_list_through_the_command_line_with_bus_from_the_environment(self):
        runs.write_manifest(self.bus, {"mode": "team"})
        wt.create(self.bus, "builder", self.repo)
        fake = self.fake_bin("rex", "#!/bin/sh\necho 'rex unavailable' >&2\nexit 1\n")
        self.assertTrue(os.path.exists(fake))
        res = self.cli("--worktree", "list", "--json", env={"BUS_DIR": self.bus, "AH01_WORK_ROOT":
                                                           os.environ["AH01_WORK_ROOT"]})
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["worktrees"][0]["name"], "builder")
        self.assertIsNone(data["worktrees"][0]["active_worker"])
        self.assertFalse(data["worktrees"][0]["safe_to_remove"])


class TestChanges(GitCase):
    """`--worktree check` lists test files whose existing lines the worker changed or deleted."""

    def setUp(self):
        super().setUp()
        runs.write_manifest(self.bus, {"mode": "team"})
        self.write(os.path.join(self.repo, "tests", "test_cart.py"), "def test_a():\n    assert 1\n")
        self.write(os.path.join(self.repo, "web", "cart.spec.ts"), "it('a')\n")
        self.write(os.path.join(self.repo, "src", "app.py"), "x = 1\n")
        self.sh("add", ".")
        self.sh("commit", "-q", "-m", "tests")
        self.path = wt.create(self.bus, "builder", self.repo)["path"]

    def check(self, lang=None, base=None):
        args = ["builder"] + (["--base", base] if base else [])
        out = io.StringIO()
        i18n.set_language(lang)
        try:
            with mock.patch("sys.stdout", out):
                code = wt._check_command(args, self.bus, "ah01", None)
        finally:
            i18n.set_language(None)
        return code, out.getvalue().splitlines()

    def test_detects_test_files_in_any_language(self):
        for path in ("tests/x.py", "a/__tests__/b.js", "Spec/x.rb", "pkg/foo_test.go", "test_x.py",
                     "web/a.test.tsx", "web/a.spec.ts", "lib/a_spec.rb", "TESTS/README.md"):
            self.assertTrue(wt.is_test_path(path), path)
        for path in ("src/app.py", "contest.py", "latest/x.py", "testing.py", "src/test", "attest_x.py"):
            self.assertFalse(wt.is_test_path(path), path)

    def test_new_test_files_and_appended_lines_are_no_warning(self):
        self.write(os.path.join(self.path, "tests", "test_new.py"), "def test_b():\n    pass\n")
        self.write(os.path.join(self.path, "tests", "test_cart.py"),
                   "def test_a():\n    assert 1\n\ndef test_c():\n    assert 2\n")
        self.sh("add", ".", cwd=self.path)
        self.sh("commit", "-q", "-m", "more tests", cwd=self.path)
        self.write(os.path.join(self.path, "web", "cart.spec.ts"), "it('a')\nit('b')\n")
        self.write(os.path.join(self.path, "src", "app.py"), "x = 2\n")
        result = wt.check_merge(self.bus, "builder")
        self.assertEqual(result["test_changes"], [])

    def test_committed_and_uncommitted_weakening_is_reported_without_blocking(self):
        self.write(os.path.join(self.path, "tests", "test_cart.py"), "def test_a():\n    pass\n")
        self.sh("commit", "-q", "-am", "weaken", cwd=self.path)
        result = wt.check_merge(self.bus, "builder")
        self.assertTrue(result["clean"])
        self.assertEqual(result["test_changes"],
                         [dict(path="tests/test_cart.py", status="modified", added=1, deleted=1)])
        code, lines = self.check()
        self.assertEqual(code, 0)
        self.assertEqual(lines[1], "Test lines modified/deleted: tests/test_cart.py (-1/+1)")
        # The same file again, uncommitted: counted once against the fork point, plus the other file.
        self.write(os.path.join(self.path, "tests", "test_cart.py"), "")
        self.write(os.path.join(self.path, "web", "cart.spec.ts"), "it.skip('a')\n")
        result = wt.check_merge(self.bus, "builder")
        self.assertFalse(result["clean"])
        self.assertEqual(result["test_changes"],
                         [dict(path="tests/test_cart.py", status="modified", added=0, deleted=2),
                          dict(path="web/cart.spec.ts", status="modified", added=1, deleted=1)])
        code, lines = self.check(lang="de")
        self.assertEqual(code, 1)
        self.assertEqual(lines[1:3], ["Testzeilen geändert/gelöscht: tests/test_cart.py (-2/+0)",
                                      "Testzeilen geändert/gelöscht: web/cart.spec.ts (-1/+1)"])
        self.assertTrue(lines[3].startswith("Nicht eingecheckt: "))

    def test_deleted_and_binary_test_files(self):
        self.write(os.path.join(self.repo, "tests", "data.bin"), "")
        with open(os.path.join(self.repo, "tests", "data.bin"), "wb") as fh:
            fh.write(b"\0\1\2")
        self.sh("add", ".")
        self.sh("commit", "-q", "-m", "binary")
        self.sh("merge", "-q", "--ff-only", "main", cwd=self.path)
        self.sh("rm", "-q", "tests/test_cart.py", cwd=self.path)
        with open(os.path.join(self.path, "tests", "data.bin"), "wb") as fh:
            fh.write(b"\0\3")
        self.sh("commit", "-q", "-am", "drop", cwd=self.path)
        result = wt.check_merge(self.bus, "builder")
        self.assertEqual(result["test_changes"],
                         [dict(path="tests/data.bin", status="modified", added=None, deleted=None),
                          dict(path="tests/test_cart.py", status="deleted", added=0, deleted=2)])
        _, lines = self.check()
        self.assertEqual(lines[1:3], ["Test lines modified/deleted: tests/data.bin (binary)",
                                      "Test lines modified/deleted: tests/test_cart.py (deleted)"])
        os.remove(os.path.join(self.path, "web", "cart.spec.ts"))
        self.assertIn(dict(path="web/cart.spec.ts", status="deleted", added=0, deleted=1),
                      wt.check_merge(self.bus, "builder")["test_changes"])

    def test_test_commits_on_the_base_after_the_fork_are_not_the_workers(self):
        self.commit_in(self.path, "src/app.py", "x = 3\n")
        self.write(os.path.join(self.repo, "tests", "test_cart.py"), "def test_a():\n    assert 0 == 0\n")
        os.remove(os.path.join(self.repo, "web", "cart.spec.ts"))
        self.sh("add", "-A")
        self.sh("commit", "-q", "-m", "main moved on")
        result = wt.check_merge(self.bus, "builder", base="main")
        self.assertEqual((result["clean"], result["test_changes"]), (True, []))
        self.assertEqual(self.check(base="main")[1][1:], [])

# ---------------------------------------------------------------------------
# Regression tests of the cross-model review of v0.2.12 (one per counter-check of the review)
# ---------------------------------------------------------------------------

class ReviewStatus(GitCase):
    """Findings 1, 2, 5, 6, 8 (moved worktree, branch kept), 9 and 11 on the worktree module."""

    def setUp(self):
        super().setUp()
        self.rec = wt.create(self.bus, "builder", self.repo)
        self.path = self.rec["path"]

    def current(self):
        return {item["name"]: item for item in wt.status(self.bus, set())}["builder"]

    def reachable(self, commit):
        """True if some ref of the repository still contains the commit."""
        return bool(self.sh("for-each-ref", "--contains", commit, "--format=%(refname)"))

    # Finding 1 ------------------------------------------------------------------------------------
    def test_finding1_detached_head_commit_blocks_list_remove_and_rollback(self):
        self.sh("checkout", "-q", "--detach", cwd=self.path)
        self.commit_in(self.path)
        commit = self.head(self.path)
        state = self.current()
        self.assertEqual((state["detached"], state["worktree_head"], state["unmerged"], state["commits_ahead"],
                          state["safe_to_remove"]), (True, commit, True, 1, False))
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "refused")
        self.assertFalse(wt.rollback(self.bus, self.rec)["removed"])
        self.assertTrue(os.path.isdir(self.path))
        self.assertEqual(self.head(self.path), commit)
        self.assertIn("builder", wt.load(self.bus))

    def test_finding1_other_branch_commit_blocks_removal(self):
        self.sh("checkout", "-q", "-b", "elsewhere", cwd=self.path)
        self.commit_in(self.path)
        state = self.current()
        self.assertEqual((state["worktree_branch"], state["detached"], state["unmerged"], state["safe_to_remove"]),
                         ("elsewhere", False, True, False))
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "refused")
        self.assertFalse(wt.rollback(self.bus, self.rec)["removed"])
        self.assertTrue(os.path.isdir(self.path))

    def test_finding1_detached_commit_of_a_deleted_folder_still_counts(self):
        self.sh("checkout", "-q", "--detach", cwd=self.path)
        self.commit_in(self.path)
        commit = self.head(self.path)
        shutil.rmtree(self.path)
        state = self.current()
        self.assertEqual((state["exists"], state["worktree_head"], state["unmerged"], state["safe_to_remove"]),
                         (False, commit, True, False))
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "refused")
        self.assertIn(self.path, self.git_worktrees(), "git's entry keeps the commit reachable")

    def test_finding1_merged_detached_head_is_safe(self):
        self.sh("checkout", "-q", "--detach", cwd=self.path)
        self.commit_in(self.path)
        self.sh("merge", "-q", "--ff-only", self.head(self.path))
        self.assertTrue(self.current()["safe_to_remove"])
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")

    # Finding 2 ------------------------------------------------------------------------------------
    def test_finding2_ignored_file_blocks_remove_and_rollback(self):
        self.write(os.path.join(self.repo, ".git", "info", "exclude"), "secret.env\n")
        self.write(os.path.join(self.path, "secret.env"), "TOKEN=local\n")
        state = self.current()
        self.assertEqual((state["dirty"], state["ignored"], state["safe_to_remove"]), (True, True, False))
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual((res["status"], res["dirty"]), ("refused", True))
        self.assertIn("ignored", res["reason"])
        self.assertFalse(wt.rollback(self.bus, self.rec)["removed"])
        self.assertTrue(os.path.isfile(os.path.join(self.path, "secret.env")))
        self.assertEqual(wt.remove(self.bus, "builder", force=True, active=set())["status"], "removed")
        self.assertFalse(os.path.exists(self.path))

    # Finding 5 ------------------------------------------------------------------------------------
    def test_finding5_missing_folder_drops_only_its_own_git_entry(self):
        foreign = os.path.join(self.tmp, "elsewhere", "foreign")
        self.sh("worktree", "add", "-q", "-b", "foreign", foreign)
        shutil.rmtree(foreign)        # missing for a while, for example on an unmounted disk
        shutil.rmtree(self.path)
        res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual(res["status"], "removed", res)
        self.assertNotIn(self.path, self.git_worktrees())
        self.assertIn(os.path.realpath(foreign), self.git_worktrees(), "the foreign entry stays")
        self.assertIn("foreign", self.branches())

    def test_finding5_rollback_of_a_missing_folder_keeps_foreign_entries(self):
        foreign = os.path.join(self.tmp, "elsewhere", "foreign")
        self.sh("worktree", "add", "-q", "-b", "foreign", foreign)
        shutil.rmtree(foreign)
        shutil.rmtree(self.path)
        self.assertEqual(wt.rollback(self.bus, self.rec), {"removed": True, "reason": None})
        self.assertNotIn(self.path, self.git_worktrees())
        self.assertIn(os.path.realpath(foreign), self.git_worktrees())

    def test_finding5_no_repository_wide_prune_is_ever_called(self):
        calls = []
        real = wt.git

        def spy(args, cwd, timeout=wt.GIT_TIMEOUT_S):
            calls.append(list(args))
            return real(args, cwd, timeout)

        shutil.rmtree(self.path)
        with mock.patch.object(wt, "git", spy):
            self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")
        self.assertFalse([c for c in calls if c[:2] == ["worktree", "prune"]])

    # Finding 6 ------------------------------------------------------------------------------------
    def test_finding6_symlink_between_work_root_and_run_is_refused(self):
        real_root = os.path.join(self.tmp, "real-root")
        os.makedirs(real_root)
        os.symlink(real_root, os.path.join(self.tmp, "link-root"))
        os.environ["AH01_WORK_ROOT"] = os.path.join(self.tmp, "link-root", "work")
        with self.assertRaisesRegex(wt.WorktreeError, "symlink"):
            wt.create(self.bus, "scout", self.repo)
        self.assertEqual(os.listdir(real_root), [])
        self.assertNotIn("ah01/scout", self.branches())

    def test_finding6_work_root_turned_into_a_symlink_later_is_refused_even_with_force(self):
        work_root = os.path.dirname(self.work)
        os.rename(work_root, work_root + "-moved")
        os.symlink(work_root + "-moved", work_root)
        res = wt.remove(self.bus, "builder", force=True, active=set())
        self.assertEqual(res["status"], "refused", res)
        self.assertTrue(os.path.isdir(os.path.join(work_root + "-moved", os.path.basename(self.work), "wt-builder")))

    def test_finding6_repository_replaced_by_a_symlink_is_refused(self):
        os.rename(self.repo, self.repo + "-moved")
        os.symlink(self.repo + "-moved", self.repo)
        state = self.current()
        self.assertFalse(state["safe_to_remove"])
        self.assertTrue(any("symlink" in reason for reason in state["reasons"]), state["reasons"])
        res = wt.remove(self.bus, "builder", force=True, active=set())
        self.assertEqual(res["status"], "refused", res)
        self.assertIn("symlink", res["reason"])
        self.assertTrue(os.path.isdir(self.path))
        self.assertIn("ah01/builder", self.branches(self.repo + "-moved"))

    def test_finding6_only_the_macos_system_aliases_pass(self):
        for alias, target in wt.SYSTEM_ALIASES.items():
            if os.path.islink(alias) and os.path.realpath(alias) == target:
                self.assertEqual(wt.canonical(alias + "/x"), target + "/x")
        link = os.path.join(self.tmp, "mylink")
        os.symlink(self.repo, link)
        with self.assertRaisesRegex(wt.WorktreeError, "symlink"):
            wt.canonical(os.path.join(link, "src"))
        with self.assertRaises(wt.WorktreeError):
            wt.canonical("relative/path")

    # Finding 8 ------------------------------------------------------------------------------------
    def test_finding8_moved_worktree_is_kept_and_stays_noted(self):
        moved = os.path.join(self.tmp, "moved")
        self.sh("worktree", "move", self.path, moved)
        state = self.current()
        self.assertEqual(state["checked_out_elsewhere"], [os.path.realpath(moved)])
        self.assertFalse(state["safe_to_remove"])
        for force in (False, True):
            res = wt.remove(self.bus, "builder", force=force, active=set())
            self.assertEqual(res["status"], "refused", res)
        self.assertIn("builder", wt.load(self.bus))
        self.assertIn("ah01/builder", self.branches())
        self.assertTrue(os.path.isdir(moved))

    def test_finding8_branch_that_cannot_be_deleted_keeps_the_note(self):
        real = wt.git

        def failing_branch_delete(args, cwd, timeout=wt.GIT_TIMEOUT_S):
            if args[:1] == ["branch"]:
                return subprocess.CompletedProcess(args, 1, "", "error: cannot delete branch")
            return real(args, cwd, timeout)

        with mock.patch.object(wt, "git", failing_branch_delete):
            res = wt.remove(self.bus, "builder", active=set())
        self.assertEqual((res["status"], res["folder_removed"], res["branch_deleted"]), ("failed", True, False))
        self.assertIn("builder", wt.load(self.bus), "still noted, so it can be managed")
        self.assertIn("ah01/builder", self.branches())
        out = io.StringIO()
        with mock.patch.object(wt, "git", failing_branch_delete), mock.patch("sys.stdout", out), \
                mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(wt.main(["remove", "builder", "--json"], self.bus, set()), 1)
        # Once the cause is gone, the same command finishes the job.
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")
        self.assertEqual((self.branches(), wt.load(self.bus)), ({"main"}, {}))

    # Finding 9 ------------------------------------------------------------------------------------
    def hook(self, script):
        path = os.path.join(self.repo, ".git", "hooks", "post-checkout")
        self.write(path, script)
        os.chmod(path, 0o755)

    def test_finding9_failing_hook_leftover_is_taken_back_when_clean(self):
        self.hook("#!/bin/sh\nexit 1\n")
        with self.assertRaisesRegex(wt.WorktreeError, "taken back"):
            wt.create(self.bus, "hooked", self.repo)
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-hooked")))
        self.assertNotIn("ah01/hooked", self.branches())
        self.assertNotIn("hooked", wt.load(self.bus))

    def test_finding9_failing_hook_that_left_files_is_noted(self):
        self.hook("#!/bin/sh\necho generated > hook-output.txt\nexit 1\n")
        with self.assertRaisesRegex(wt.WorktreeError, "noted in this run") as caught:
            wt.create(self.bus, "hooked", self.repo)
        self.assertIn("--worktree remove hooked", str(caught.exception))
        path = os.path.join(os.path.realpath(self.work), "wt-hooked")
        self.assertTrue(os.path.isfile(os.path.join(path, "hook-output.txt")))
        noted = wt.load(self.bus)["hooked"]
        self.assertEqual((noted["path"], noted["branch"], noted["incomplete"]), (path, "ah01/hooked", True))
        self.assertEqual(wt.remove(self.bus, "hooked", active=set())["status"], "refused")
        self.assertEqual(wt.remove(self.bus, "hooked", force=True, active=set())["status"], "removed")
        self.assertNotIn("ah01/hooked", self.branches())

    def test_finding9_timeout_of_worktree_add_keeps_and_notes_even_a_clean_result(self):
        real = wt.git

        def slow_add(args, cwd, timeout=wt.GIT_TIMEOUT_S):
            res = real(args, cwd, timeout)
            if args[:2] == ["worktree", "add"]:
                raise wt.GitTimeout("git worktree did not answer within 120 seconds.")
            return res

        with mock.patch.object(wt, "git", slow_add), self.assertRaisesRegex(wt.WorktreeError, "noted in this run"):
            wt.create(self.bus, "slow", self.repo)
        self.assertTrue(wt.load(self.bus)["slow"]["incomplete"])
        self.assertTrue(os.path.isdir(os.path.join(self.work, "wt-slow")))

    def test_finding9_failed_add_without_leftovers_is_a_plain_error(self):
        real = wt.git

        def refused_add(args, cwd, timeout=wt.GIT_TIMEOUT_S):
            if args[:2] == ["worktree", "add"]:
                return subprocess.CompletedProcess(args, 128, "", "fatal: simulated refusal")
            return real(args, cwd, timeout)

        with mock.patch.object(wt, "git", refused_add), \
                self.assertRaisesRegex(wt.WorktreeError, "git worktree add failed") as caught:
            wt.create(self.bus, "dup", self.repo)
        self.assertNotIn("noted", str(caught.exception))
        self.assertNotIn("dup", wt.load(self.bus))
        self.assertNotIn("ah01/dup", self.branches())

    # Finding 11 -----------------------------------------------------------------------------------
    @unittest.skipIf(sys.platform == "win32", "newline in a filename is legal on POSIX only")
    def test_finding11_newline_in_the_work_path_is_recognised(self):
        os.environ["AH01_WORK_ROOT"] = os.path.join(self.tmp, "work\nroot")
        rec = wt.create(self.bus, "newline", self.repo)
        self.assertIn("\n", rec["path"])
        state = {item["name"]: item for item in wt.status(self.bus, set())}["newline"]
        self.assertEqual((state["registered_in_git"], state["safe_to_remove"]), (True, True))
        self.assertEqual(wt.remove(self.bus, "newline", active=set())["status"], "removed")
        self.assertFalse(os.path.exists(rec["path"]))

    def test_finding11_repository_without_head_is_refused_even_with_an_explicit_base(self):
        self.sh("checkout", "-q", "--orphan", "unborn")
        with self.assertRaisesRegex(wt.WorktreeError, "no commit yet"):
            wt.create(self.bus, "scout", self.repo, base="main")
        self.assertNotIn("ah01/scout", self.branches())

    def test_unreadable_worktree_registry_is_never_overwritten(self):
        with open(wt.registry_path(self.bus), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        with self.assertRaises(wt.WorktreeError):
            wt.create(self.bus, "other", self.repo)
        self.assertEqual(wt.remove(self.bus, "builder", force=True, active=set())["status"], "failed")
        err = io.StringIO()
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", err):
            self.assertEqual(wt.main(["list"], self.bus, set()), 1)
        self.assertIn("cannot be read", err.getvalue())
        with open(wt.registry_path(self.bus), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{broken")
        self.assertTrue(os.path.isdir(self.path))


class ReviewCore(CoreWorktreeBase):
    """Findings 3, 4, 7, 8 (archive), 10 and the text hint on the worker names, through core."""

    def tree(self, name="builder"):
        return wt.create(self.bus, name, self.repo)

    def worktree_json(self, *verb):
        return self.run_json(core.main, ["--worktree", *verb, "--json"], adapter=self.adapter)

    # Finding 3 ------------------------------------------------------------------------------------
    def test_finding3_prune_waits_for_a_spawn_that_holds_the_run_lock(self):
        rec = self.tree()   # noted in worktrees.json, the worker is not in workers.json yet
        self.adapter.live = set()
        done = {}
        with core.spawn_lock(self.bus):
            thread = threading.Thread(target=lambda: done.setdefault("res", self.worktree_json("prune")))
            thread.start()
            time.sleep(0.5)
            self.assertTrue(thread.is_alive(), "prune must wait for the run lock")
            self.assertTrue(os.path.isdir(rec["path"]))
            # The spawn finishes: the worker is registered with the worktree as its folder.
            core.registry_update(self.bus, lambda reg: reg.update(
                {"block:w": {"name": "builder", "cwd": rec["cwd"], "worktree": wt.compact(rec)}}))
            self.adapter.live = {"block:w"}
        thread.join(10)
        code, out, _ = done["res"]
        self.assertEqual((code, out["removed"], [r["name"] for r in out["skipped"]]), (0, [], ["builder"]))
        self.assertTrue(os.path.isdir(rec["path"]))

    def test_finding3_close_removes_only_under_the_run_lock(self):
        path = self.started()
        done = {}
        with core.spawn_lock(self.bus):
            thread = threading.Thread(target=lambda: done.setdefault("res", self.run_json(
                core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])))
            thread.start()
            time.sleep(0.5)
            self.assertTrue(thread.is_alive(), "the worktree part of --close waits for the run lock")
            self.assertTrue(os.path.isdir(path))
        thread.join(10)
        self.assertEqual(done["res"][1]["worktrees"][0]["status"], "removed")

    def test_finding3_close_looks_at_live_workers_after_closing(self):
        path = self.started()
        calls = []
        live = self.adapter.live_ids

        def counting(ctx):
            calls.append(list(self.adapter.closed))
            return live(ctx)
        self.adapter.live_ids = counting
        self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])
        self.assertEqual(calls[-1], ["block:new"], "the last look happens after the pane was closed")
        self.assertFalse(os.path.exists(path))

    # Finding 4 ------------------------------------------------------------------------------------
    def test_finding4_relative_cwd_is_stored_absolute_and_protects_from_anywhere(self):
        rec = self.tree()
        os.chdir(rec["path"])
        code, _, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01", ["reviewer", "--claude", "--cwd", "src"])
        self.assertEqual(code, 0)
        self.assertEqual(self.adapter.spawned[-1]["cwd"], os.path.join(rec["path"], "src"))
        self.assertEqual(core.registry_load(self.bus)["block:new"]["cwd"], os.path.join(rec["path"], "src"))
        os.chdir(self.tmp)
        self.adapter.live = {"block:new"}
        code, out, _ = self.worktree_json("list")
        self.assertEqual((out["worktrees"][0]["active_worker"], out["worktrees"][0]["safe_to_remove"]), (True, False))
        code, out, _ = self.worktree_json("remove", "builder", "--force")
        self.assertEqual((code, out["results"][0]["status"]), (1, "refused"))
        # Text hint b: the refusal names the worker that really works in it, not the worktree's name.
        self.assertIn("reviewer", out["results"][0]["reason"])
        self.assertIn("--close reviewer", out["results"][0]["reason"])
        self.assertTrue(os.path.isdir(rec["path"]))

    def test_finding4_unreadable_worker_registry_blocks_removal_even_with_force(self):
        rec = self.tree()
        core.registry_update(self.bus, lambda reg: reg.update({"block:w": {"name": "builder", "cwd": rec["cwd"]}}))
        with open(runs.runtime_path(self.bus, "workers.json"), "w", encoding="utf-8") as handle:
            handle.write('{"block:w": {"name": "buil')
        self.adapter.live = {"block:w"}
        code, out, err = self.worktree_json("list")
        self.assertEqual((out["worktrees"][0]["active_worker"], out["worktrees"][0]["safe_to_remove"]), (None, False))
        code, out, err = self.worktree_json("remove", "builder", "--force")
        self.assertEqual((code, out["results"][0]["status"]), (1, "refused"))
        self.assertIn("live workers unknown", err)
        self.assertTrue(os.path.isdir(rec["path"]))

    def test_finding4_live_block_that_cannot_be_assigned_blocks_removal(self):
        rec = self.tree()
        for entry in ({"pid": 4711}, "garbage", {"name": "old", "cwd": "relative/folder"}):
            with self.subTest(entry=entry):
                core.registry_update(self.bus, lambda reg: reg.update({"block:x": entry}))
                self.adapter.live = {"block:x"}
                code, out, _ = self.worktree_json("prune", "--force")
                self.assertEqual(out["removed"], [])
                self.assertTrue(os.path.isdir(rec["path"]))
        self.adapter.live = set()
        self.assertEqual([r["name"] for r in self.worktree_json("prune")[1]["removed"]], ["builder"])

    # Finding 7 ------------------------------------------------------------------------------------
    def test_finding7_close_links_a_block_to_a_worktree_only_through_its_own_entry(self):
        rec = self.tree()   # left behind by an earlier, closed worktree worker of the same name
        core.registry_update(self.bus, lambda reg: reg.update({"block:later": {"name": "builder", "cwd": self.repo}}))
        self.adapter.workers = [worker("builder", "block:later")]
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree", "--force"])
        self.assertEqual((code, out["closed"]), (0, ["block:later"]))
        self.assertNotIn("worktrees", out)
        self.assertTrue(os.path.isdir(rec["path"]))
        self.assertIn("builder", wt.load(self.bus))
        # An entry whose worktree object names another path does not link either.
        core.registry_update(self.bus, lambda reg: reg.update({"block:other": {
            "name": "builder", "cwd": self.repo, "worktree": dict(wt.compact(rec), path=rec["path"] + "-x")}}))
        self.adapter.workers = [worker("builder", "block:other")]
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree", "--force"])
        self.assertNotIn("worktrees", out)
        self.assertTrue(os.path.isdir(rec["path"]))

    # Finding 8 (archive) --------------------------------------------------------------------------
    def test_finding8_archive_refuses_a_run_with_noted_worktrees(self):
        rec = self.tree()
        run_id = os.path.basename(self.bus)
        adapter = FakeAdapter(None)
        code, out, err = self.run_json(core.cmd_archive, adapter, "ah01", [run_id])
        self.assertEqual((code, out["ok"], out["worktrees"]), (1, False, ["builder"]))
        self.assertIn("--worktree remove", err)
        self.assertEqual(runs.read_manifest(self.bus)["status"], "active")
        self.assertIsNone(core.close_if_dead(self.bus, self.state, lambda session: set()))
        self.assertEqual(runs.read_manifest(self.bus)["status"], "active")
        self.assertIn("builder", wt.load(self.bus))
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [run_id, "--force"])
        self.assertEqual((code, out["status"], out["worktrees_left"]), (0, "archived", ["builder"]))
        self.assertTrue(os.path.isdir(rec["path"]))

    def test_finding8_archive_without_worktrees_is_unchanged(self):
        code, out, _ = self.run_json(core.cmd_archive, FakeAdapter(None), "ah01", [os.path.basename(self.bus)])
        self.assertEqual((code, out["status"]), (0, "archived"))
        self.assertNotIn("worktrees_left", out)

    # Finding 10 -----------------------------------------------------------------------------------
    def test_finding10_uncertain_rex_start_keeps_the_worktree(self):
        def unclear(ctx, **kwargs):
            raise core.SpawnUncertain("rex split timed out; a new block appeared")
        self.adapter.spawn = unclear
        err = self.spawn_raising(core.SpawnUncertain, "--worktree")
        self.assertTrue(os.path.isdir(os.path.join(self.work, "wt-builder")))
        self.assertIn("builder", wt.load(self.bus))
        self.assertIn("may already work in it", err)

    def test_finding10_interrupted_spawn_keeps_the_worktree(self):
        def interrupted(ctx, **kwargs):
            raise KeyboardInterrupt
        self.adapter.spawn = interrupted
        self.spawn_raising(KeyboardInterrupt, "--worktree")
        self.assertIn("builder", wt.load(self.bus))

    def test_finding10_adoption_with_unknown_live_workers_keeps_the_worktree(self):
        core.registry_update(self.bus, lambda reg: reg.update({"block:old": {"pid": 4711}}))
        self.adapter.spawn = lambda ctx, **kw: {"block_id": "block:old", "adopted": True, "reused": True,
                                                "prompt_sent": False, "note": "Adopted."}

        def fail(ctx):
            raise core.HostError("rex is gone")
        self.adapter.live_ids = fail
        code, out, _ = self.spawn("--worktree")
        self.assertEqual(code, 0)
        self.assertIn("kept at", out["result"]["worker"]["note"])
        self.assertIn("builder", wt.load(self.bus))


class ReviewHostRex(IsolatedCase):
    """Finding 10 on the Rex side: only a split that Rex clearly refused is a failed start."""

    def setUp(self):
        super().setUp()
        from tests import test_host_rex as th
        self.th = th
        self.bus = os.path.join(self.state, "runs", "20260101-1200-demo-abcd")
        os.makedirs(self.bus)
        runs.write_manifest(self.bus, {"mode": "team"})

    def host(self, split_answer):
        from tests.helpers import FakeRex
        from ah01.host_rex import RexHost
        th = self.th
        info = th.session(th.window(th.WINDOW, [{"block_id": th.OWN, "label": "ah01 · demo"}],
                                    th.leaf(th.OWN, 0, 0, 1, 1)))
        fake = FakeRex({("session", "inspect"): info, ("split",): split_answer})
        env = {"REX_SESSION": th.SESSION, "REX_WINDOW_ID": th.WINDOW, "REX_BLOCK": th.OWN, "BUS_DIR": self.bus}
        ctx = {"host": "rex", "session_id": th.SESSION, "window_id": th.WINDOW, "block_id": th.OWN,
               "bus_dir": self.bus, "bus_from_binding": False, "bound_bus_dir": None}
        return RexHost(env=env, run=fake, sleep=lambda s: None, now=lambda: 1000.0), ctx

    def spawn(self, split_answer):
        host, ctx = self.host(split_answer)
        return host.spawn(ctx, "builder", "claude", cwd="/work", launcher=self.th.LAUNCHER)

    def test_timeout_is_an_uncertain_start(self):
        with self.assertRaises(core.SpawnUncertain):
            self.spawn(subprocess.TimeoutExpired("rex", 5))

    def test_success_without_a_readable_block_is_an_uncertain_start(self):
        from tests.helpers import Completed
        for answer in ({"no_block_ids": True}, Completed("not json")):
            with self.subTest(answer=answer), self.assertRaises(core.SpawnUncertain):
                self.spawn(answer)

    def test_refused_split_is_a_plain_failure(self):
        from tests.helpers import Completed
        with self.assertRaises(core.HostError) as caught:
            self.spawn(Completed("", 1, "error: no such block"))
        self.assertNotIsInstance(caught.exception, core.SpawnUncertain)


# ---------------------------------------------------------------------------
# Regression tests of the second review of v0.2.12 (findings A to F of the re-review)
# ---------------------------------------------------------------------------

class RereviewStatus(GitCase):
    """Findings A, B, E and F (a) on the worktree module, with real Git repositories."""

    def setUp(self):
        super().setUp()
        self.rec = wt.create(self.bus, "builder", self.repo)
        self.path = self.rec["path"]

    def current(self):
        return {item["name"]: item for item in wt.status(self.bus, set())}["builder"]

    # Finding A ------------------------------------------------------------------------------------
    def test_findingA_failing_merge_base_blocks_remove_and_keeps_the_commits(self):
        # Two detached commits; the middle object is made unreadable, so the real `git merge-base`
        # fails (exit 128) while HEAD, status and the git listing still work.
        self.sh("checkout", "-q", "--detach", cwd=self.path)
        self.commit_in(self.path, "one.txt")
        middle = self.head(self.path)
        self.commit_in(self.path, "two.txt")
        last = self.head(self.path)
        obj = os.path.join(self.repo, ".git", "objects", middle[:2], middle[2:])
        self.assertTrue(os.path.isfile(obj), "the commit is a loose object")
        res = subprocess.run(["git", "-C", self.repo, "merge-base", "--is-ancestor", last, "HEAD"],
                             capture_output=True, text=True, env=wt.git_env())
        self.assertEqual(res.returncode, 1, "intact history: not merged")
        os.rename(obj, obj + ".hidden")
        try:
            res = subprocess.run(["git", "-C", self.repo, "merge-base", "--is-ancestor", last, "HEAD"],
                                 capture_output=True, text=True, env=wt.git_env())
            self.assertNotIn(res.returncode, (0, 1), "the counter-check needs a real merge-base failure")
            state = self.current()
            self.assertEqual((state["worktree_head"], state["unmerged"], state["unmerged_unknown"],
                              state["safe_to_remove"]), (last, None, True, False))
            self.assertIn("merge-base", " ".join(state["reasons"]))
            removed = wt.remove(self.bus, "builder", active=set())
            self.assertEqual(removed["status"], "refused")
            self.assertIn("merge state unknown", removed["reason"])
            self.assertEqual(wt.prune(self.bus, active=set())["removed"], [])
        finally:
            os.rename(obj + ".hidden", obj)
        self.assertTrue(os.path.isdir(self.path))
        self.assertEqual(self.head(self.path), last)
        self.assertIn("builder", wt.load(self.bus))

    def test_findingA_failing_merge_check_blocks_rollback_and_remove_of_an_untouched_worktree(self):
        # Without the fix the untouched worktree passed: unmerged None was read as "merged".
        with mock.patch.object(wt, "_is_ancestor", side_effect=wt.WorktreeError("git merge-base failed: exit 128")):
            state = self.current()
            self.assertEqual((state["unmerged"], state["unmerged_unknown"], state["safe_to_remove"]),
                             (None, True, False))
            undone = wt.rollback(self.bus, dict(self.rec))
            self.assertFalse(undone["removed"])
            self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "refused")
        self.assertTrue(os.path.isdir(self.path))
        self.assertIn("ah01/builder", self.branches())
        self.assertIn("builder", wt.load(self.bus))

    # Finding B ------------------------------------------------------------------------------------
    def foreign_missing_worktree(self, name):
        """A worktree made by hand with git at $WORK_DIR/wt-<name>, whose folder was deleted since."""
        target = os.path.join(os.path.realpath(self.work), "wt-" + name)
        self.sh("worktree", "add", "-q", "--detach", target)
        shutil.rmtree(target)
        self.assertIn(target, self.git_worktrees())
        return target

    def test_findingB_foreign_git_entry_at_the_target_path_is_refused_and_kept(self):
        target = self.foreign_missing_worktree("manual")
        with self.assertRaisesRegex(wt.WorktreeError, "already has a worktree registered"):
            wt.create(self.bus, "manual", self.repo)
        self.assertIn(target, self.git_worktrees())
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".git", "worktrees", "wt-manual")))
        self.assertNotIn("ah01/manual", self.branches())
        self.assertNotIn("manual", wt.load(self.bus))

    def test_findingB_entry_or_branch_that_appears_after_the_plan_is_never_taken_back(self):
        real_plan = wt.plan

        def plan_then_foreign_entry(*args, **kwargs):
            rec = real_plan(*args, **kwargs)
            self.foreign_missing_worktree("late")
            return rec

        with mock.patch.object(wt, "plan", plan_then_foreign_entry), \
                self.assertRaisesRegex(wt.WorktreeError, "already has a worktree registered"):
            wt.create(self.bus, "late", self.repo)
        self.assertIn(os.path.join(os.path.realpath(self.work), "wt-late"), self.git_worktrees())
        self.assertNotIn("late", wt.load(self.bus))
        # A foreign branch of the same name: refused before the add, and it stays where it was.
        self.sh("branch", "taken", "HEAD~1")
        before = self.head(ref="taken")
        with mock.patch.object(wt, "check_branch", lambda repo, branch: branch), \
                self.assertRaisesRegex(wt.WorktreeError, "already exists"):
            wt.create(self.bus, "dup", self.repo, branch="taken")
        self.assertEqual(self.head(ref="taken"), before)
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-dup")))
        self.assertNotIn("dup", wt.load(self.bus))

    # Finding E ------------------------------------------------------------------------------------
    def test_findingE_admin_folder_behind_a_symlink_is_never_followed(self):
        admin = os.path.join(self.repo, ".git", "worktrees")
        moved = os.path.join(self.tmp, "moved-admin")
        for locked in (False, True):
            with self.subTest(locked=locked):
                name = f"gone{int(locked)}"
                rec = wt.create(self.bus, name, self.repo)
                if locked:
                    self.sh("worktree", "lock", rec["path"])
                shutil.rmtree(rec["path"])
                os.rename(admin, moved)
                os.symlink(moved, admin)
                try:
                    with self.assertRaisesRegex(wt.WorktreeError, "symlink"):
                        wt.drop_admin_entry(self.repo, rec["path"])
                    res = wt.remove(self.bus, name, force=True, active=set())
                    self.assertEqual(res["status"], "failed")
                    self.assertIn("symlink", res["reason"])
                    self.assertTrue(os.path.isdir(os.path.join(moved, "wt-" + name)))
                    self.assertIn(name, wt.load(self.bus))
                finally:
                    os.remove(admin)
                    os.rename(moved, admin)
                if locked:
                    self.sh("worktree", "unlock", rec["path"])
                self.assertEqual(wt.remove(self.bus, name, active=set())["status"], "removed")

    # Finding F (a) --------------------------------------------------------------------------------
    def test_findingF_strict_load_refuses_entries_that_are_not_records(self):
        target = wt.registry_path(self.bus)
        with open(target, encoding="utf-8") as handle:
            data = json.load(handle)
        data["broken"] = None
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        with open(target, encoding="utf-8") as handle:
            before = handle.read()
        with self.assertRaisesRegex(wt.WorktreeError, "not records"):
            wt.load(self.bus, strict=True)
        with self.assertRaises(wt.WorktreeError):
            wt.update(self.bus, lambda reg: reg.__setitem__("other", {"path": "/x"}))
        with self.assertRaises(wt.WorktreeError):
            wt.create(self.bus, "other", self.repo)
        with self.assertRaises(wt.WorktreeError):
            wt.status(self.bus, set())
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "failed")
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before, "the registry is never rewritten")
        self.assertEqual(set(wt.load(self.bus)), {"builder"}, "a tolerant read only shows the records")
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-other")))
        self.assertTrue(os.path.isdir(self.path))


class RereviewCore(CoreWorktreeBase):
    """Findings C, D and F (b) through core with a FakeAdapter; Git and the file system are real."""

    def worktree_json(self, *verb):
        return self.run_json(core.main, ["--worktree", *verb, "--json"], adapter=self.adapter)

    # Finding C ------------------------------------------------------------------------------------
    def test_findingC_uncertain_start_is_marked_and_only_force_removes_it(self):
        def unclear(ctx, **kwargs):
            raise core.SpawnUncertain("rex split timed out after 5 s")
        self.adapter.spawn = unclear
        err = self.spawn_raising(core.SpawnUncertain, "--worktree")
        self.assertIn("--worktree remove builder --force", err)
        path = os.path.join(os.path.realpath(self.work), "wt-builder")
        noted = wt.load(self.bus)["builder"]
        self.assertEqual((noted["spawn_uncertain"], noted["spawn_error"]), (True, "rex split timed out after 5 s"))
        # The next live snapshot shows the new block, but it has no entry in workers.json.
        self.adapter.live = {"block:new"}
        code, out, _ = self.worktree_json("list")
        item = out["worktrees"][0]
        self.assertEqual((item["spawn_uncertain"], item["active_worker"], item["safe_to_remove"]), (True, False, False))
        self.assertIn("unclear", " ".join(item["reasons"]))
        code, out, _ = self.worktree_json("prune")
        self.assertEqual((code, out["removed"], [r["name"] for r in out["skipped"]]), (0, [], ["builder"]))
        code, out, _ = self.worktree_json("remove", "builder")
        self.assertEqual((code, out["results"][0]["status"]), (1, "refused"))
        self.assertIn("--force", out["results"][0]["reason"])
        self.assertTrue(os.path.isdir(path))
        self.assertIn("ah01/builder", self.branches())
        code, out, _ = self.worktree_json("remove", "builder", "--force")
        self.assertEqual((code, out["results"][0]["status"]), (0, "removed"))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(wt.load(self.bus), {})

    def test_findingC_interrupt_and_failed_registration_mark_the_worktree_too(self):
        for name, patcher, exc_type in (
                ("interrupt", mock.patch.object(self.adapter, "spawn", side_effect=KeyboardInterrupt), KeyboardInterrupt),
                ("registry", mock.patch.object(core, "registry_update", side_effect=OSError("disk full")), OSError)):
            with self.subTest(name=name):
                with patcher:
                    self.spawn_raising(exc_type, "--worktree")
                self.assertTrue(wt.load(self.bus)["builder"]["spawn_uncertain"])
                self.adapter.live = set()
                self.assertEqual(self.worktree_json("prune")[1]["removed"], [])
                self.assertEqual(self.worktree_json("prune", "--force")[1]["removed"][0]["name"], "builder")

    def test_findingC_mark_that_cannot_be_written_is_a_second_warning(self):
        def unclear(ctx, **kwargs):
            raise core.SpawnUncertain("unclear")
        self.adapter.spawn = unclear
        real, calls = wt.update, []

        def update_once(bus_dir, mutate):
            calls.append(1)
            if len(calls) > 1:
                raise wt.WorktreeError("worktrees.json cannot be written")
            return real(bus_dir, mutate)

        with mock.patch.object(wt, "update", update_once):
            err = self.spawn_raising(core.SpawnUncertain, "--worktree")
        self.assertIn("could not be added to the note", err)
        self.assertTrue(wt.load(self.bus)["builder"]["spawn_uncertain"], "marked before the start already")

    # Finding D ------------------------------------------------------------------------------------
    @unittest.skipIf(sys.platform == "win32", "requires POSIX directory permissions")
    def test_findingD_run_lock_that_cannot_be_taken_stops_every_removal(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores folder permissions")
        path = self.started()
        runtime = os.path.join(self.bus, ".runtime")
        registry = wt.registry_path(self.bus)
        os.chmod(runtime, 0o300)   # names can be looked up and written, the folder cannot be opened
        try:
            with self.assertRaises(core.RunLockError):
                with core.spawn_lock(self.bus, strict=True):
                    self.fail("entered the protected section without the lock")
            entered = []
            with core.spawn_lock(self.bus):
                entered.append(True)   # a plain spawn goes on as before
            self.assertEqual(entered, [True])
            with self.assertRaisesRegex(wt.WorktreeError, "run lock"):
                with wt.run_lock(self.bus):
                    self.fail("entered the protected section without the lock")
            err = io.StringIO()
            with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", err):
                lock = lambda: wt.run_lock(self.bus)   # noqa: E731
                self.assertEqual(wt.main(["remove", "builder"], self.bus, set(), lock=lock), 1)
                self.assertEqual(wt.main(["prune", "--force"], self.bus, set(), lock=lock), 1)
            self.assertIn("run lock", err.getvalue())
            self.adapter.live = set()
            code, out, _ = self.worktree_json("prune", "--force")
            self.assertEqual((code, out["ok"]), (1, False))
            self.adapter.live = None
            code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])
            self.assertEqual((code, out["ok"], out["closed"]), (1, False, ["block:new"]))
            self.assertEqual(out["worktrees"][0]["status"], "failed")
            self.assertIn("run lock", err)
            err = io.StringIO()
            with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", err), \
                    self.assertRaises(core.RunLockError):
                core.cmd_spawn(self.adapter, "ah01", ["second", "--claude", "--cwd", self.repo, "--worktree"])
            self.assertFalse(os.path.exists(os.path.join(self.work, "wt-second")))
        finally:
            os.chmod(runtime, 0o700)
        self.assertTrue(os.path.isdir(path))
        self.assertIn("builder", wt.load(self.bus))
        self.assertTrue(os.path.isfile(registry))

    def test_findingD_failing_flock_is_a_lock_error_and_closes_the_folder(self):
        opened = []
        real_open = os.open

        def tracking_open(*args, **kwargs):
            fd = real_open(*args, **kwargs)
            opened.append(fd)
            return fd

        with mock.patch.object(core.os, "open", tracking_open), \
                mock.patch.object(core._platform, "lock_fd", side_effect=OSError(37, "No locks available")), \
                self.assertRaises(core.RunLockError):
            with core.spawn_lock(self.bus, strict=True):
                self.fail("entered the protected section without the lock")
        self.assertTrue(opened)
        for fd in opened:
            with self.assertRaises(OSError):
                os.fstat(fd)

    # Finding F (b) --------------------------------------------------------------------------------
    def test_findingF_close_remove_worktree_with_a_broken_registry_fails(self):
        path = self.started()
        with open(wt.registry_path(self.bus), "w", encoding="utf-8") as handle:
            handle.write("{broken")
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "--remove-worktree"])
        self.assertEqual((code, out["ok"], out["closed"]), (1, False, ["block:new"]))
        self.assertEqual((out["worktrees"][0]["name"], out["worktrees"][0]["status"]), (wt.REGISTRY, "failed"))
        self.assertIn("cannot be read", err)
        self.assertTrue(os.path.isdir(path))
        with open(wt.registry_path(self.bus), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{broken")


class FinalReviewStatus(GitCase):
    """Final review finding B: another git process creates the branch or an entry at the target path
    after the last check of ah01 and right before the real `git worktree add`. git refuses the add;
    what that other process made is never taken back, deleted or noted. Real Git, real run lock."""

    def target(self, name):
        return os.path.join(os.path.realpath(self.work), "wt-" + name)

    def create_after(self, name, before_add, times_out=False):
        """wt.create under the run lock; before_add() runs right before the real `git worktree add`."""
        real = wt.git

        def racing(args, cwd, timeout=wt.GIT_TIMEOUT_S):
            if args[:2] == ["worktree", "add"]:
                before_add()
                if times_out:
                    raise wt.GitTimeout("git worktree did not answer within 120 seconds.")
            return real(args, cwd, timeout)

        with wt.run_lock(self.bus), mock.patch.object(wt, "git", racing), \
                self.assertRaises(wt.WorktreeError) as caught:
            wt.create(self.bus, name, self.repo)
        return str(caught.exception)

    def test_findingB_branch_created_right_before_the_add_is_kept(self):
        base = self.head()
        error = self.create_after("race", lambda: self.sh("branch", "ah01/race", base))
        self.assertIn("ah01/race", self.branches(), "the other process's branch stays")
        self.assertEqual(self.head(ref="ah01/race"), base)
        self.assertFalse(os.path.lexists(self.target("race")))
        self.assertNotIn(self.target("race"), self.git_worktrees())
        self.assertEqual(wt.load(self.bus), {})
        self.assertIn("git worktree add failed", error)
        self.assertIn("left as it is", error)
        self.assertNotIn("taken back", error)
        self.assertNotIn("noted", error)

    def test_findingB_git_entry_created_right_before_the_add_is_kept(self):
        target = self.target("orphan")

        def foreign_entry():
            self.sh("worktree", "add", "-q", "--detach", target)
            shutil.rmtree(target)

        error = self.create_after("orphan", foreign_entry)
        self.assertIn(target, self.git_worktrees(), "the other process's git entry stays")
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".git", "worktrees", "wt-orphan")))
        self.assertFalse(os.path.lexists(target))
        # git made the branch before it refused the path; whose it is cannot be proven: it stays, named.
        self.assertEqual(self.head(ref="ah01/orphan"), self.head())
        self.assertEqual(wt.load(self.bus), {})
        self.assertIn("git worktree add failed", error)
        self.assertIn("ah01/orphan", error)
        self.assertNotIn("taken back", error)

    def test_findingB_timeout_without_a_folder_deletes_and_notes_nothing(self):
        base = self.head()
        error = self.create_after("late", lambda: self.sh("branch", "ah01/late", base), times_out=True)
        self.assertEqual(self.head(ref="ah01/late"), base)
        self.assertFalse(os.path.lexists(self.target("late")))
        self.assertEqual(wt.load(self.bus), {})
        self.assertIn("did not finish", error)
        self.assertIn("nothing was taken back or noted", error)


class FinalReviewCore(CoreWorktreeBase):
    """Final review finding C: the unclear start is on disk before Rex is asked (write ahead). Even if
    nothing can be written once the start went wrong, list, remove and prune keep the worktree."""

    def worktree_json(self, *verb):
        return self.run_json(core.main, ["--worktree", *verb, "--json"], adapter=self.adapter)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX directory permissions")
    def test_findingC_unclear_start_with_a_read_only_runtime_stays_protected(self):
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root ignores file permissions")
        runtime = os.path.dirname(wt.registry_path(self.bus))
        seen = []

        def unclear(ctx, **kwargs):
            seen.append(wt.load(self.bus)["builder"].get("spawn_uncertain"))
            os.chmod(runtime, 0o500)   # from here on nothing can be written into .runtime
            raise core.SpawnUncertain("rex split timed out after 5 s")

        self.adapter.spawn = unclear
        try:
            err = self.spawn_raising(core.SpawnUncertain, "--worktree")
        finally:
            os.chmod(runtime, 0o700)
        path = os.path.join(os.path.realpath(self.work), "wt-builder")
        # Rights are back. The new block is live, but it has no entry in workers.json.
        self.adapter.live = {"block:new"}
        self.assertNotIn("block:new", core.registry_load(self.bus))
        code, out, _ = self.worktree_json("list")
        item = out["worktrees"][0]
        self.assertEqual((item["safe_to_remove"], item["active_worker"], item.get("spawn_uncertain")), (False, False, True))
        code, out, _ = self.worktree_json("prune")
        self.assertEqual((code, out["removed"], [r["name"] for r in out["skipped"]]), (0, [], ["builder"]))
        code, out, _ = self.worktree_json("remove", "builder")
        self.assertEqual((code, out["results"][0]["status"]), (1, "refused"))
        self.assertTrue(os.path.isdir(path))
        self.assertIn("ah01/builder", self.branches())
        self.assertEqual(seen, [True], "marked on disk before the start was handed to Rex")
        self.assertIn("could not be added to the note", err)
        code, out, _ = self.worktree_json("remove", "builder", "--force")
        self.assertEqual((code, out["results"][0]["status"]), (0, "removed"))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(wt.load(self.bus), {})

    def test_findingC_confirmed_start_lifts_the_mark_and_a_closed_clean_worktree_prunes(self):
        path = self.started()
        noted = wt.load(self.bus)["builder"]
        self.assertNotIn("spawn_uncertain", noted)
        self.assertNotIn("spawn_error", noted)
        self.adapter.live = set()   # the worker was closed
        code, out, _ = self.worktree_json("list")
        self.assertTrue(out["worktrees"][0]["safe_to_remove"])
        code, out, _ = self.worktree_json("prune")
        self.assertEqual((code, [r["name"] for r in out["removed"]]), (0, ["builder"]))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.branches(), {"main"})

    def test_findingC_confirmation_that_cannot_be_written_keeps_the_protection(self):
        with mock.patch.object(wt, "confirm_spawn", side_effect=OSError("read-only file system")):
            code, out, err = self.spawn("--worktree")
        self.assertEqual(code, 0)
        self.assertIn("worktree", out["result"]["worker"])
        self.assertIn("could not be confirmed", err)
        self.assertIn("--worktree remove builder --force", err)
        self.assertTrue(wt.load(self.bus)["builder"]["spawn_uncertain"])
        self.adapter.live = set()
        self.assertEqual(self.worktree_json("prune")[1]["removed"], [])

    def test_findingC_failed_start_before_rex_still_rolls_back(self):
        def refused(ctx, **kwargs):
            self.assertTrue(wt.load(self.bus)["builder"]["spawn_uncertain"])
            raise core.HostError("rex split failed")
        self.adapter.spawn = refused
        self.spawn_raising(core.HostError, "--worktree")
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-builder")))
        self.assertEqual((self.branches(), wt.load(self.bus)), ({"main"}, {}))


# ---------------------------------------------------------------------------
# v0.2.18: $WORK_DIR survives a restart; worktrees of 0.2.17 in /tmp/ah01-work stay manageable
# ---------------------------------------------------------------------------

class PersistentWorkDir(GitCase):
    """Without $AH01_WORK_ROOT new worktrees go to <state>/work/<run-id>. /tmp/ah01-work is replaced by a
    test folder (runs.LEGACY_WORK_ROOT), so no test touches the real /tmp."""

    def setUp(self):
        super().setUp()
        self.legacy_base = os.path.join(self.tmp, "legacy-tmp", "ah01-work")
        patcher = mock.patch.object(runs, "LEGACY_WORK_ROOT", self.legacy_base)
        patcher.start()
        self.addCleanup(patcher.stop)

    def legacy_worktree(self, name="old"):
        """A worktree as ah01 0.2.17 left it: created in /tmp/ah01-work/<run-id>/wt-<name>."""
        os.environ["AH01_WORK_ROOT"] = self.legacy_base
        rec = wt.create(self.bus, name, self.repo)
        del os.environ["AH01_WORK_ROOT"]
        return rec

    def test_new_worktree_lands_in_the_state_folder_with_mode_0700_never_in_tmp(self):
        del os.environ["AH01_WORK_ROOT"]
        rec = wt.create(self.bus, "builder", self.repo)
        work = os.path.realpath(os.path.join(self.state, "work", os.path.basename(self.bus)))
        self.assertEqual(rec["path"], os.path.join(work, "wt-builder"))
        self.assertTrue(os.path.isdir(rec["path"]))
        if sys.platform != "win32":
            self.assertEqual(os.stat(work).st_mode & 0o777, 0o700)
        self.assertFalse(os.path.exists(self.legacy_base))
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")

    def test_legacy_tmp_worktree_is_listed_and_removed_with_the_same_checks(self):
        rec = self.legacy_worktree()
        self.assertTrue(rec["path"].startswith(os.path.realpath(self.legacy_base) + os.sep))
        self.assertEqual(wt.legacy_root(self.bus), os.path.dirname(rec["path"]))
        self.write(os.path.join(rec["path"], "unsaved.txt"), "x\n")
        state = {item["name"]: item for item in wt.status(self.bus, set())}["old"]
        self.assertEqual((state["inside_work_dir"], state["dirty"], state["safe_to_remove"]), (True, True, False))
        self.assertEqual(wt.remove(self.bus, "old", active=set())["status"], "refused")
        self.assertTrue(os.path.isfile(os.path.join(rec["path"], "unsaved.txt")))
        os.unlink(os.path.join(rec["path"], "unsaved.txt"))
        state = {item["name"]: item for item in wt.status(self.bus, set())}["old"]
        self.assertEqual((state["inside_work_dir"], state["safe_to_remove"]), (True, True))
        self.assertEqual(wt.remove(self.bus, "old", active={"old"})["status"], "refused")
        res = wt.remove(self.bus, "old", active=set())
        self.assertEqual(res["status"], "removed", res)
        self.assertFalse(os.path.exists(rec["path"]))
        self.assertEqual((self.branches(), wt.load(self.bus)), ({"main"}, {}))
        self.assertFalse(os.path.exists(os.path.join(self.state, "work")), "nothing is created for a removal")

    def test_legacy_worktree_whose_folder_a_restart_deleted_is_pruned(self):
        rec = self.legacy_worktree()
        shutil.rmtree(os.path.dirname(os.path.dirname(rec["path"])))   # the restart empties /tmp
        out = wt.prune(self.bus, active=set())
        self.assertEqual([item["name"] for item in out["removed"]], ["old"], out)
        self.assertNotIn(rec["path"], self.git_worktrees())
        self.assertEqual(self.branches(), {"main"})

    def test_legacy_root_through_a_symlink_or_with_explicit_work_root_is_never_managed(self):
        rec = self.legacy_worktree()
        run_folder = os.path.dirname(rec["path"])
        os.rename(run_folder, run_folder + "-moved")
        os.symlink(run_folder + "-moved", run_folder)
        self.assertIsNone(wt.legacy_root(self.bus))
        state = {item["name"]: item for item in wt.status(self.bus, set())}["old"]
        self.assertFalse(state["safe_to_remove"])
        res = wt.remove(self.bus, "old", force=True, active=set())
        self.assertEqual(res["status"], "refused", res)
        self.assertTrue(os.path.isdir(os.path.join(run_folder + "-moved", "wt-old")))
        os.unlink(run_folder)
        os.rename(run_folder + "-moved", run_folder)
        self.assertEqual(wt.legacy_root(self.bus), run_folder)
        os.environ["AH01_WORK_ROOT"] = os.path.join(self.tmp, "work")
        self.assertIsNone(wt.legacy_root(self.bus))
        self.assertEqual(wt.remove(self.bus, "old", active=set())["status"], "refused")
        self.assertTrue(os.path.isdir(rec["path"]))

    def test_symlink_at_the_new_work_folder_does_not_block_a_valid_legacy_worktree(self):
        # The case of the review: <state>/work is a symlink, the clean legacy worktree in /tmp/ah01-work is
        # still listed as removable, and remove and prune have to agree with that.
        rec = self.legacy_worktree()
        second = self.legacy_worktree("second")
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(self.state, "work"))
        with self.assertRaises(wt.WorktreeError):
            wt.work_root(self.bus)
        state = {item["name"]: item for item in wt.status(self.bus, set())}["old"]
        self.assertEqual((state["inside_work_dir"], state["safe_to_remove"]), (True, True))
        self.assertEqual(wt.remove(self.bus, "old", active={"old"})["status"], "refused")
        res = wt.remove(self.bus, "old", active=set())
        self.assertEqual(res["status"], "removed", res)
        self.assertFalse(os.path.exists(rec["path"]))
        out = wt.prune(self.bus, active=set())
        self.assertEqual([item["name"] for item in out["removed"]], ["second"], out)
        self.assertFalse(os.path.exists(second["path"]))
        self.assertEqual((self.branches(), wt.load(self.bus)), ({"main"}, {}))
        self.assertEqual(os.listdir(elsewhere), [], "nothing is created behind the symlink")

    def test_broken_work_folder_still_refuses_a_worktree_outside_the_legacy_folder(self):
        # Neither $WORK_DIR nor the legacy folder fits: the $WORK_DIR error is the reason, nothing goes.
        del os.environ["AH01_WORK_ROOT"]
        rec = wt.create(self.bus, "builder", self.repo)
        work = os.path.join(self.state, "work")
        os.rename(work, work + "-moved")
        os.symlink(work + "-moved", work)
        res = wt.remove(self.bus, "builder", force=True, active=set())
        self.assertEqual(res["status"], "refused", res)
        self.assertIn("symlink", res["reason"])
        self.assertTrue(os.path.isdir(os.path.join(work + "-moved", os.path.basename(self.bus), "wt-builder")))
        self.assertEqual(wt.prune(self.bus, force=True, active=set())["removed"], [])
        os.unlink(work)
        os.rename(work + "-moved", work)
        self.assertEqual(wt.remove(self.bus, "builder", active=set())["status"], "removed")
        self.assertFalse(os.path.exists(rec["path"]))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX uid checks")
    def test_legacy_root_of_another_user_is_refused(self):
        rec = self.legacy_worktree()
        real_lstat = os.lstat

        def foreign(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if path == os.path.dirname(rec["path"]):
                return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, info.st_uid + 1,
                                       info.st_gid, info.st_size, int(info.st_atime), int(info.st_mtime),
                                       int(info.st_ctime)))
            return info
        with mock.patch.object(wt.os, "lstat", foreign):
            self.assertIsNone(wt.legacy_root(self.bus))
            self.assertEqual(wt.remove(self.bus, "old", active=set())["status"], "refused")
        self.assertTrue(os.path.isdir(rec["path"]))
