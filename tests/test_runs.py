"""Run storage and the bus protocol: places, run ids, manifest, binding, context state, archive."""
import json
import os
import stat
import time
import unittest

from tests.helpers import IsolatedCase

from ah01 import protocol, runs

CTX = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:1"}


class PlacesTest(IsolatedCase):
    def test_state_dir_resolution(self):
        self.assertEqual(runs.state_dir(), self.state)
        del os.environ["AH01_STATE_DIR"]
        self.assertEqual(runs.state_dir(), os.path.join(self.tmp, "state", "ah01"))
        del os.environ["XDG_STATE_HOME"]
        self.assertEqual(runs.state_dir(), os.path.join(self.home, ".local", "state", "ah01"))

    def test_work_dir_and_runtime_path(self):
        bus = os.path.join(runs.runs_dir(self.state), "20260101-0900-demo-abcd")
        self.assertEqual(runs.work_dir(bus), os.path.join(self.tmp, "work", "20260101-0900-demo-abcd"))
        self.assertEqual(runs.runtime_path(bus, "workers.json"), os.path.join(bus, ".runtime", "workers.json"))

    def test_relative_work_root_counts_from_home_not_from_the_current_folder(self):
        bus = os.path.join(runs.runs_dir(self.state), "20260101-0900-demo-abcd")
        expected = os.path.join(self.home, "work", "20260101-0900-demo-abcd")
        for root in ("work", "./work", "~/work", "work/"):
            os.environ["AH01_WORK_ROOT"] = root
            for folder in (self.home, self.tmp, os.path.join(self.tmp, "bin")):
                os.chdir(folder)
                with self.subTest(root=root, folder=folder):
                    self.assertEqual(runs.work_dir(bus), expected)
        os.environ["AH01_WORK_ROOT"] = "~"
        self.assertEqual(runs.work_dir(bus), os.path.join(self.home, "20260101-0900-demo-abcd"))
        del os.environ["AH01_WORK_ROOT"]
        self.assertEqual(runs.work_dir(bus), os.path.join(runs.WORK_ROOT, "20260101-0900-demo-abcd"))

    def test_dry_run_flag(self):
        self.assertFalse(runs.dry_run())
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertTrue(runs.dry_run())


class ProjectTest(IsolatedCase):
    def test_slug(self):
        self.assertEqual(runs.slug("Größe & Maß Website"), "grosse-mass")
        self.assertEqual(runs.slug(""), "project")

    def test_project_from_git_root(self):
        root = os.path.join(self.home, "code", "My Shop")
        os.makedirs(os.path.join(root, ".git"))
        os.makedirs(os.path.join(root, "src", "deep"))
        name, short, found = runs.project(os.path.join(root, "src", "deep"), self.home)
        self.assertEqual((name, short), ("My Shop", "my-shop"))
        self.assertEqual(os.path.realpath(found), os.path.realpath(root))

    def test_home_is_never_a_project(self):
        self.assertEqual(runs.project(self.home, self.home), ("project", "project", None))

    def test_template_scan_excludes_unavailable_or_unverified_roots(self):
        root = os.path.join(self.home, "writing")
        self.assertTrue(runs._is_workspace_container(root))
        os.mkdir(root)
        file = self.write(os.path.join(root, "chapter"), "Draft")
        self.assertTrue(runs._is_workspace_container(file))
        repo = os.path.join(self.home, "repo")
        os.makedirs(os.path.join(repo, ".git"))
        os.symlink(repo, os.path.join(root, "reference"))
        self.assertFalse(runs._is_workspace_container(root))
        for i in range(200):
            os.mkdir(os.path.join(root, f"folder-{i}"))
        self.assertTrue(runs._is_workspace_container(root))


class RunTest(IsolatedCase):
    def make_run(self, slug="demo", **manifest):
        run_id, run_dir = runs.create_run(self.state, slug)
        data = runs.new_manifest(run_id, slug, slug, None, CTX, self.tmp, "claude", time.time())
        data.update(manifest)
        runs.write_manifest(run_dir, data)
        return run_id, run_dir

    def test_create_run_draws_again_on_collision(self):
        draws = iter(["aaaa", "aaaa", "bbbb"])
        first = runs.create_run(self.state, "demo", now=0, rand=lambda: next(draws))
        second = runs.create_run(self.state, "demo", now=0, rand=lambda: next(draws))
        self.assertTrue(first[0].endswith("-demo-aaaa"))
        self.assertTrue(second[0].endswith("-demo-bbbb"))
        self.assertEqual(stat.S_IMODE(os.stat(first[1]).st_mode), 0o700)

    def test_plan_run_creates_nothing(self):
        run_id, run_dir = runs.plan_run(self.state, "demo")
        self.assertIn("-demo-", run_id)
        self.assertFalse(os.path.exists(run_dir))
        self.assertFalse(os.path.exists(self.state))

    def test_new_manifest_stores_optional_conductor_settings(self):
        args = ("demo-id", "demo", "demo", None, CTX, self.tmp, "claude", 1.0)
        for options, expected in (({}, (None, None)), ({"model": "fable", "effort": "high"}, ("fable", "high"))):
            with self.subTest(options=options):
                manifest = runs.new_manifest(*args, **options)
                self.assertEqual((manifest["model"], manifest["effort"]), expected)

    def test_new_manifest_names_the_ah01_version(self):
        from ah01 import __version__
        manifest = runs.new_manifest("demo-id", "demo", "demo", None, CTX, self.tmp, "claude", 1.0)
        self.assertEqual(manifest["ah01_version"], __version__)
        self.assertRegex(manifest["ah01_version"], r"^\d+\.\d+\.\d+")
        run_id, run_dir = self.make_run()
        self.assertEqual(runs.read_manifest(run_dir)["ah01_version"], __version__)

    def test_manifest_roundtrip_and_update(self):
        run_id, run_dir = self.make_run()
        manifest = runs.read_manifest(run_dir)
        self.assertEqual((manifest["run_id"], manifest["status"], manifest["conductor_block_id"]),
                         (run_id, "active", "block:1"))
        runs.update_manifest(run_dir, worker_window_id="window:2")
        self.assertEqual(runs.read_manifest(run_dir)["worker_window_id"], "window:2")
        self.assertIsNone(runs.update_manifest(os.path.join(self.tmp, "nowhere"), x=1))

    def test_manifest_behind_a_symlink_is_not_read(self):
        _, run_dir = self.make_run()
        other = self.write(os.path.join(self.tmp, "other.json"), "{}")
        os.unlink(os.path.join(run_dir, runs.MANIFEST))
        os.symlink(other, os.path.join(run_dir, runs.MANIFEST))
        self.assertIsNone(runs.read_manifest(run_dir))

    def test_binding(self):
        self.assertIsNone(runs.read_binding(self.state, "window:1"))
        runs.write_binding(self.state, "window:1", "run-1", "/bus/run-1", "session:1")
        binding = runs.read_binding(self.state, "window:1")
        self.assertEqual((binding["run_id"], binding["bus_dir"]), ("run-1", "/bus/run-1"))
        self.assertTrue(runs.binding_path(self.state, "window:1").endswith("window_1.json"))

    def test_registry(self):
        _, run_dir = self.make_run()
        self.assertEqual(runs.read_registry(run_dir), {})
        self.write(runs.runtime_path(run_dir, "workers.json"), json.dumps({"block:2": {"name": "builder"}}))
        self.assertEqual(runs.read_registry(run_dir)["block:2"]["name"], "builder")

    def test_last_change_includes_decision_edits(self):
        _, run_dir = self.make_run()
        path = self.write(os.path.join(run_dir, protocol.DECISIONS_FILE), "existing decision")
        edited = int(time.time()) + 120
        os.utime(path, (edited, edited))
        self.assertEqual(runs.last_change(run_dir), edited)

    def test_stale_runs(self):
        _, run_dir = self.make_run()
        self.assertEqual(runs.stale_runs(self.state), [])
        later = time.time() + runs.STALE_AFTER_S + 60
        self.assertEqual([path for path, _ in runs.stale_runs(self.state, now=later)], [run_dir])
        runs.update_manifest(run_dir, status="archived")
        self.assertEqual(runs.stale_runs(self.state, now=later + 120), [])


class ContextStateTest(IsolatedCase):
    def test_keys(self):
        self.assertEqual(runs.ctx_key("worker", "builder", "block:9"), "builder")
        self.assertEqual(runs.ctx_key("conductor", "", "block:9"), "_conductor-block_9")
        self.assertIsNone(runs.ctx_key("worker", "", "block:9"))
        self.assertIsNone(runs.ctx_key("", "x", "y"))

    def test_entry_is_never_an_estimate(self):
        measured = runs.ctx_entry("codex", "worker", "w", "block:1", "s", used=50000, limit=200000)
        self.assertEqual((measured["status"], measured["percent_used"]), ("ok", 25.0))
        no_limit = runs.ctx_entry("codex", "worker", "w", "block:1", "s", used=50000)
        self.assertEqual((no_limit["status"], no_limit["percent_used"]), ("unknown", None))
        nothing = runs.ctx_entry("agy", "worker", "w", "block:1", "s")
        self.assertEqual((nothing["status"], nothing["source"]), ("unknown", "none"))

    def test_claude_measurement_needs_a_session_id(self):
        entry = runs.ctx_entry("claude", "conductor", "", "block:1", "", used=10, limit=100, percent=10)
        self.assertEqual((entry["status"], entry["used"], entry["limit"]), ("unknown", None, None))

    def test_write_and_read(self):
        run_id, run_dir = runs.create_run(self.state, "demo")
        runs.write_manifest(run_dir, runs.new_manifest(run_id, "demo", "demo", None, CTX, self.tmp, "agy", 1.0))
        entry = runs.ctx_entry("agy", "worker", "w", "block:1", "s", used=1000, limit=10000, source="agy_transcript")
        self.assertTrue(runs.write_ctx(run_dir, "w", entry))
        self.assertEqual(runs.read_ctx(run_dir, "w")["percent_used"], 10.0)
        runs.update_manifest(run_dir, status="archived")
        self.assertFalse(runs.write_ctx(run_dir, "w", entry))  # an archived run takes no runtime state


class ArchiveTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.run_id, self.run_dir = runs.create_run(self.state, "shop")
        self.root = os.path.join(self.home, "shop")
        os.mkdir(self.root)
        manifest = runs.new_manifest(self.run_id, "Shop", "shop", self.root, CTX,
                                     self.tmp, "claude", time.time())
        runs.write_manifest(self.run_dir, manifest)
        self.write(os.path.join(self.run_dir, "brief.md"), "# Brief: Shop relaunch\n- build: make\n")
        self.write(os.path.join(self.run_dir, "board.md"), "# Checkout rewrite\n- [ ] cart\n")
        self.write(os.path.join(self.run_dir, "task-builder.md"), "# task\n")
        self.write(os.path.join(self.run_dir, "result-builder.md"), "STATUS: DONE\n")
        self.write(os.path.join(self.run_dir, "handover.md"), "# handover\n")
        self.write(os.path.join(self.run_dir, "scratch.bin"), "x")
        self.write(os.path.join(self.run_dir, "attachments", "shot.txt"), "evidence")
        self.write(os.path.join(self.run_dir, "attachments", ".hidden"), "x")
        self.write(runs.runtime_path(self.run_dir, "workers.json"), "{}")

    def test_archive_keeps_protocol_files_and_moves_the_rest(self):
        self.assertEqual(protocol.DECISIONS_FILE, "decisions.md")
        self.assertIn(protocol.DECISIONS_FILE, runs.ALLOWED_EXACT)
        decision = "- [2026-01-01 12:00] Keep the current layout.\n"
        path = self.write(os.path.join(self.run_dir, protocol.DECISIONS_FILE), decision)
        result = runs.archive(self.run_dir, self.state)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), decision)
        self.assertEqual(result["status"], "archived")
        self.assertEqual(result["kept"], [".session.json", "attachments/shot.txt", "board.md", "brief.md",
                                          "decisions.md", "handover.md", "result-builder.md", "task-builder.md"])
        moved = sorted(item["from"] for item in result["moved"])
        self.assertEqual(moved, [".runtime", "attachments/.hidden", "scratch.bin"])
        self.assertTrue(os.path.isfile(os.path.join(result["work_dir"], "scratch.bin")))
        manifest = runs.read_manifest(self.run_dir)
        self.assertEqual((manifest["status"], manifest["topic"]), ("archived", "Checkout rewrite"))

    def test_archive_writes_index_and_brief_template(self):
        runs.archive(self.run_dir, self.state)
        with open(os.path.join(self.state, "index.md"), encoding="utf-8") as handle:
            index = handle.read()
        self.assertIn(self.run_id, index)
        self.assertIn("Checkout rewrite", index)
        template = runs.template_for(self.state, "shop", self.root)
        self.assertIn("build: make", template["text"])
        other = os.path.join(self.tmp, "shop")
        os.mkdir(other)
        self.assertIsNone(runs.template_for(self.state, "shop", other))
        self.assertIsNone(runs.template_for(self.state, "shop"))
        _, new_run = runs.create_run(self.state, "shop")
        self.assertTrue(runs.write_template(new_run, template))
        with open(os.path.join(new_run, "brief.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("<!-- Template from "))
        self.assertFalse(runs.write_template(new_run, template))  # never over an existing brief
        runs.index_remove(self.state, self.run_id)
        with open(os.path.join(self.state, "index.md"), encoding="utf-8") as handle:
            self.assertNotIn(self.run_id, handle.read())

    def test_container_cannot_save_or_load_even_with_matching_origin(self):
        path = runs.remember_brief(self.state, self.run_dir, "shop")
        self.assertIsNotNone(path)
        os.makedirs(os.path.join(self.root, "nested", ".git"))
        self.write(os.path.join(self.run_dir, "brief.md"), "# Other assignment\n")
        self.assertIsNone(runs.archive(self.run_dir, self.state)["brief_template"])
        self.assertIsNone(runs.template_for(self.state, "shop", self.root))
        self.assertIn(b"Shop relaunch", runs.read_regular(path, 1024))

    def test_git_worktree_with_nested_repository_keeps_its_brief(self):
        self.write(os.path.join(self.root, ".git"), "gitdir: ../repo/worktrees/shop")
        os.makedirs(os.path.join(self.root, "nested", ".git"))
        self.assertIsNotNone(runs.archive(self.run_dir, self.state)["brief_template"])
        self.assertEqual(runs.template_for(self.state, "shop", self.root)["previous_run"], self.run_dir)

    def test_legacy_brief_requires_a_known_matching_root(self):
        path = self.write(runs.template_path(self.state, "project"), "# Previous project\n")
        meta = os.path.splitext(path)[0] + ".json"
        self.assertIsNone(runs.template_for(self.state, "project", self.root))
        for origin in ({}, {"project_root": None}, {"project_root": ""}):
            with self.subTest(origin=origin):
                self.write(meta, json.dumps(origin))
                self.assertIsNone(runs.template_for(self.state, "project", self.root))
        self.write(meta, json.dumps({"project_root": self.root}))
        self.assertEqual(runs.template_for(self.state, "project", self.root)["text"], "# Previous project\n")

    def test_partial_template_update_cannot_mix_projects(self):
        path = runs.remember_brief(self.state, self.run_dir, "shop")
        self.write(path, "# Different project with the same slug\n")
        self.assertIsNone(runs.template_for(self.state, "shop", self.root))
        runs.remember_brief(self.state, self.run_dir, "shop")
        self.assertIn("Shop relaunch", runs.template_for(self.state, "shop", self.root)["text"])

    def test_topic_ignores_an_unconfirmed_brief(self):
        board = self.write(os.path.join(self.run_dir, "board.md"), "")
        brief = os.path.join(self.run_dir, "brief.md")
        for prefix in ("", "\n \t\n"):
            self.write(brief, prefix + "<!-- Template from the previous run -->\n# Old topic\n")
            self.assertEqual(runs.topic_of(self.run_dir), "")
        self.write(board, "# Current board topic\n")
        self.assertEqual(runs.topic_of(self.run_dir), "Current board topic")
        self.write(board, "# Board\n")
        self.write(brief, "# Confirmed topic\n")
        self.assertEqual(runs.topic_of(self.run_dir), "Confirmed topic")

    def test_only_real_run_directories_are_archived(self):
        outside = os.path.join(self.tmp, "elsewhere")
        os.makedirs(outside)
        with self.assertRaises(runs.RunError):
            runs.archive(outside, self.state)
        link = os.path.join(runs.runs_dir(self.state), "link")
        os.symlink(self.run_dir, link)
        with self.assertRaises(runs.RunError):
            runs.archive(link, self.state)
        self.assertTrue(os.path.isfile(os.path.join(self.run_dir, "scratch.bin")))  # nothing was touched

    def test_german_file_names_are_kept_and_used(self):
        os.rename(os.path.join(self.run_dir, "brief.md"), os.path.join(self.run_dir, "steckbrief.md"))
        os.rename(os.path.join(self.run_dir, "board.md"), os.path.join(self.run_dir, "offen.md"))
        result = runs.archive(self.run_dir, self.state)
        self.assertIn("steckbrief.md", result["kept"])
        self.assertIn("offen.md", result["kept"])
        self.assertEqual(runs.read_manifest(self.run_dir)["topic"], "Checkout rewrite")
        self.assertIsNotNone(result["brief_template"])


class ProtocolTest(IsolatedCase):
    def test_status_markers_in_both_languages(self):
        cases = {"STATUS: DONE": "done", "STATUS: FERTIG": "done", "**STATUS: APPROVED**": "approved",
                 "STATUS: ABGENOMMEN": "approved", "status: revision needed": "revision",
                 "STATUS: NACHBESSERUNG NÖTIG": "revision", "# STATUS: SPLIT RECOMMENDED": "split",
                 "STATUS: AUFTEILUNG EMPFOHLEN": "split", "QUESTION": "question", "RÜCKFRAGE: which port?": "question",
                 "> **QUESTION** which port?": "question", "STATUS: SOMETHING ELSE": None, "All done.": None, "": None}
        for line, expected in cases.items():
            self.assertEqual(protocol.parse_status(line), expected, line)

    def test_marker_by_language(self):
        self.assertEqual(protocol.marker("approved"), "STATUS: APPROVED")
        self.assertEqual(protocol.marker("approved", "de"), "STATUS: ABGENOMMEN")

    def test_pane_question(self):
        for line in ("QUESTION: which port?", "  RÜCKFRAGE: welcher Port?", "## QUESTION", "> RÜCKFRAGE"):
            self.assertTrue(protocol.PANE_QUESTION.search(line), line)
        for line in ("No questions asked", "the question is open", "FREQUENTLY ASKED QUESTIONS"):
            self.assertFalse(protocol.PANE_QUESTION.search(line), line)

    def test_prompts_and_roles(self):
        self.assertTrue(protocol.is_start_prompt(protocol.START_PROMPTS["en"]))
        self.assertTrue(protocol.is_start_prompt("▶ Dirigent bereitmachen"))
        self.assertFalse(protocol.is_start_prompt("▶ Build the cart"))
        self.assertTrue(protocol.is_handover_prompt(protocol.HANDOVER_PROMPTS["de"]))
        self.assertEqual(protocol.ROLE_LINE.match("ROLE: reviewer").group(1), "reviewer")
        self.assertEqual(protocol.ROLE_LINE.match("**ROLLE:** builder").group(1), "builder")

    def test_bus_file_aliases(self):
        bus = os.path.join(self.tmp, "bus")
        os.makedirs(bus)
        self.assertEqual(protocol.bus_file(bus, "board.md"), os.path.join(bus, "board.md"))
        self.write(os.path.join(bus, "offen.md"), "# x\n")
        self.assertEqual(protocol.bus_file(bus, "board.md"), os.path.join(bus, "offen.md"))
        self.write(os.path.join(bus, "board.md"), "# y\n")
        self.assertEqual(protocol.bus_file(bus, "board.md"), os.path.join(bus, "board.md"))
        self.assertEqual(protocol.bus_file(bus, "handover.md"), os.path.join(bus, "handover.md"))


if __name__ == "__main__":
    unittest.main()
