"""Tests of worktree.py and its wiring into --spawn, --list, --close and --worktree.

Every test works on real throwaway Git repositories below the private test directory. Rex is never
called: the core tests pass the FakeAdapter of test_core.
"""
import io
import json
import os
import subprocess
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

    def test_folder_deleted_by_hand_is_pruned_and_cleaned(self):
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
        self.assertEqual(wt.active_names(reg, {"block:a"}, noted), {"builder"})
        self.assertEqual(wt.active_names(reg, {"block:b"}, noted), {"builder"})
        self.assertEqual(wt.active_names(reg, {"block:c"}, noted), set())
        self.assertEqual(wt.active_names(reg, set(), noted), set())
        self.assertIsNone(wt.active_names(reg, None, noted))


class CoreWorktree(CoreCase, GitCase):
    """--spawn --worktree, --list, --close and --worktree through core with a FakeAdapter."""

    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.work = runs.work_dir(self.bus)
        self.adapter = FakeAdapter(self.bus)
        self.fake_bin("claude")

    def spawn(self, *argv, adapter=None):
        return self.run_json(core.cmd_spawn, adapter or self.adapter, "ah01",
                             ["builder", "--claude", "--cwd", os.path.join(self.repo, "src"), *argv])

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

    def test_failed_registry_write_rolls_the_worktree_back(self):
        with mock.patch.object(core, "registry_update", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            self.spawn("--worktree")
        self.assertFalse(os.path.exists(os.path.join(self.work, "wt-builder")))
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual(wt.load(self.bus), {})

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

    def started(self):
        self.assertEqual(self.spawn("--worktree")[0], 0)
        self.adapter.workers = [worker("builder", "block:new")]
        return os.path.join(os.path.realpath(self.work), "wt-builder")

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
