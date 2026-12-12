"""The worker limit through the setup CLI, in both supported languages."""
import json

from tests.helpers import IsolatedCase


class SoloCliTest(IsolatedCase):
    def test_team_is_exclusive_to_successor(self):
        for args in ([], ["--continue"], ["--worker", "build"], ["--solo"], ["--version"]):
            self.assertEqual(self.cli(*args, "--team").returncode, 2)
        self.assertEqual(self.cli("--successor", "--solo").returncode, 2)

    def test_solo_dispatch_and_literal_text(self):
        for command in ("--version", "--doctor", "--config", "--board", "--memory", "--web", "--show", "--init"):
            for args in (["--solo", command], [command, "--solo"]):
                self.assertEqual(self.cli(*args).returncode, 2, args)
        result = self.cli("--solo", "--codex", "--dry-run", "--", "--list", "--solo",
                          env={"REX_SESSION": "s", "REX_BLOCK": "b", "REX_WINDOW_ID": "w"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["initial_prompt"].endswith("--list --solo"))
        self.assertEqual(self.cli("--list", "--help", env={"AH01_SOLO": "1"}).returncode, 0)


class WorkerLimitCliTest(IsolatedCase):
    def test_init_config_and_help(self):
        result = self.cli("--init", "--max-workers-in-window", "4")
        self.assertEqual(result.returncode, 0, result.stderr)
        for lang, label, grid in (("en", "workers in window", "2x3 grid"),
                                  ("de", "Worker im Fenster", "2×3-Raster")):
            result = self.cli("--config", "--lang", lang)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(result.stdout, rf"{label}: +4\n")
            result = self.cli("--help", "--lang", lang)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("--max-workers-in-window N", result.stdout)
            self.assertIn(grid, result.stdout)
        result = self.cli("--config", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["max_workers_in_window"], 4)

    def test_invalid_worker_count_is_a_usage_error(self):
        for value in ("4%", "false", "4.0", "-1", "13"):
            result = self.cli("--init", "--lang", "de", "--max-workers-in-window", value)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("ganze Zahl von 1 bis 12", result.stderr)

class GalleryCliTest(IsolatedCase):
    def test_show_and_gallery_dispatch_outside_rex(self):
        import os
        path = os.path.realpath(os.path.join(self.tmp, "draft.png"))
        self.write(path, "example")
        shown = self.cli("--show", "--caption", "Round 1", path)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(self.cli("--gallery", "--path").stdout, shown.stdout)
        self.assertEqual(self.cli("--gallery", "list").stdout.strip(), path + " · Round 1")
        self.assertEqual(self.cli("--gallery", "clear").returncode, 0)
        self.assertEqual(self.cli("--gallery", "list").stdout, "")


class WorktreeCliTest(IsolatedCase):
    def test_worktree_help_and_usage_errors_outside_rex(self):
        for lang, title in (("en", "Isolated Git worktrees"), ("de", "Isolierte Git-Worktrees")):
            for argv in (("--worktree", "--help"), ("--worktree", "-h"), ("--worktree", "prune", "--help")):
                with self.subTest(lang=lang, argv=argv):
                    result = self.cli("--lang", lang, *argv)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(title, result.stdout)
                    self.assertIn("--remove-worktree", result.stdout)
        result = self.cli("--worktree")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("--worktree list", result.stderr)

    def test_spawn_base_and_branch_need_worktree(self):
        for extra in (("--base", "HEAD"), ("--branch", "topic")):
            result = self.cli("--lang", "de", "--spawn", "builder", *extra)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("nur zusammen mit --worktree", result.stderr)
