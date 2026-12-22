"""Run storage and the bus protocol: places, run ids, manifest, binding, context state, archive."""
import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from tests.helpers import SRC, IsolatedCase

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
        self.assertEqual(runs.work_dir(bus), os.path.join(self.state, "work", "20260101-0900-demo-abcd"))

    def test_default_work_root_lies_next_to_runs_and_never_in_tmp(self):
        bus = os.path.join(runs.runs_dir(self.state), "20260101-0900-demo-abcd")
        del os.environ["AH01_WORK_ROOT"]
        self.assertEqual(runs.default_work_root(), os.path.join(self.state, "work"))
        del os.environ["AH01_STATE_DIR"]
        self.assertEqual(runs.default_work_root(), os.path.join(self.tmp, "state", "ah01", "work"))
        self.assertEqual(runs.work_dir(bus), os.path.join(self.tmp, "state", "ah01", "work", "20260101-0900-demo-abcd"))
        del os.environ["XDG_STATE_HOME"]
        self.assertEqual(runs.default_work_root(),
                         os.path.join(self.home, ".local", "state", "ah01", "work"))
        self.assertEqual(runs.work_dir(bus),
                         os.path.join(self.home, ".local", "state", "ah01", "work", "20260101-0900-demo-abcd"))
        env = {"HOME": self.home, "AH01_STATE_DIR": os.path.join(self.tmp, "s"),
               "AH01_WORK_ROOT": os.path.join(self.tmp, "explicit")}
        self.assertEqual(runs.default_work_root(env), os.path.join(self.tmp, "s", "work"))
        self.assertEqual(runs.work_dir(bus, env), os.path.join(self.tmp, "explicit", "20260101-0900-demo-abcd"))
        self.assertFalse(hasattr(runs, "WORK_ROOT"), "nothing may point at /tmp as the default any more")
        if sys.platform == "win32":
            self.assertIsNone(runs.legacy_work_dir(bus))
            self.assertIsNone(runs.LEGACY_WORK_ROOT)
            return
        self.assertFalse(runs.work_dir(bus).startswith(runs.LEGACY_WORK_ROOT + os.sep))
        self.assertEqual(runs.legacy_work_dir(bus), os.path.join("/tmp/ah01-work", "20260101-0900-demo-abcd"))

    def test_ensure_work_dir_creates_a_private_folder_and_refuses_symlinks(self):
        work = os.path.join(self.tmp, "fresh-state", "work", "20260101-0900-demo-abcd")
        self.assertEqual(runs.ensure_work_dir(work), work)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(work).st_mode), 0o700)
        self.assertEqual(runs.ensure_work_dir(work), work)   # an existing folder is fine
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        link = os.path.join(self.tmp, "fresh-state", "work", "20260101-0900-link-abcd")
        os.symlink(target, link)
        with self.assertRaises(OSError):
            runs.ensure_work_dir(link)
        plain = os.path.join(self.tmp, "fresh-state", "work", "a-file")
        self.write(plain, "x")
        with self.assertRaises(OSError):
            runs.ensure_work_dir(plain)

    def test_ensure_work_dir_refuses_a_symlink_on_the_way_and_makes_folders_private(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        parent = os.path.join(self.tmp, "linked-state", "work")
        os.makedirs(os.path.dirname(parent))
        os.symlink(elsewhere, parent)
        with self.assertRaises(OSError):
            runs.ensure_work_dir(os.path.join(parent, "20260101-0900-demo-abcd"))
        self.assertEqual(os.listdir(elsewhere), [], "nothing is created behind the symlink")
        found = runs.symlink_on_path(os.path.join(parent, "x", "y"))   # /tmp may come back as /private/tmp
        self.assertEqual(os.path.realpath(os.path.dirname(found)), os.path.realpath(os.path.dirname(parent)))
        self.assertEqual(os.path.basename(found), "work")
        self.assertIsNone(runs.symlink_on_path(os.path.join(self.tmp, "missing", "x")))
        # New parents and the folder itself get 0700 whatever the umask; an existing folder of this user
        # with another mode is made private as well.
        old = os.umask(0o022)
        try:
            work = os.path.join(self.tmp, "new-state", "work", "20260101-0900-demo-abcd")
            runs.ensure_work_dir(work)
        finally:
            os.umask(old)
        for folder in (work, os.path.dirname(work), os.path.dirname(os.path.dirname(work))):
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700, folder)
        os.chmod(work, 0o755)
        runs.ensure_work_dir(work)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(work).st_mode), 0o700)
        if sys.platform == "darwin":
            # The macOS system alias /tmp -> /private/tmp is the only symlink allowed, as the first component.
            self.assertIsNone(runs.symlink_on_path("/tmp/ah01-test-never-created/x"))

    def test_dry_run_flag(self):
        self.assertFalse(runs.dry_run())
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertTrue(runs.dry_run())


class ProjectTest(IsolatedCase):
    def test_slug(self):
        self.assertEqual(runs.slug("Größe & Maß Website"), "grosse-mass-website")
        self.assertEqual(runs.slug(""), "project")

    def test_slug_keeps_28_readable_characters_and_an_explicit_length_still_cuts(self):
        self.assertEqual(runs.SLUG_LENGTH, 28)
        long_name = "Umzug Mailserver und Domain-Transfer für die Kundenseite"
        short = runs.slug(long_name)
        self.assertEqual(short, "umzug-mailserver-und-domain")
        self.assertLessEqual(len(short), 28)
        self.assertEqual(runs.slug("review-tools-for-everyone", length=12), "review-tools")
        self.assertEqual(runs.slug("a" * 40), "a" * 28)
        run_id, _ = runs.plan_run(self.state, short)
        self.assertRegex(run_id, r"^\d{8}-\d{4}-[a-z0-9-]{1,28}-[0-9a-f]{4}$")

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
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(first[1]).st_mode), 0o700)

    def test_plan_run_creates_nothing(self):
        run_id, run_dir = runs.plan_run(self.state, "demo")
        self.assertIn("-demo-", run_id)
        self.assertFalse(os.path.exists(run_dir))
        self.assertFalse(os.path.exists(self.state))

    def test_solo_shares_the_main_slot(self):
        self.assertEqual(runs.ctx_key("solo", "", "block:7"), "_conductor-block_7")
        args = ("id", "name", "slug", None, {}, self.tmp, "codex", 1)
        self.assertEqual(runs.new_manifest(*args)["mode"], "team")
        self.assertEqual(runs.new_manifest(*args, mode="solo")["mode"], "solo")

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


def board_note(bus):
    """A board change in the run, as the board and --show report it."""
    from ah01 import board
    return board.note_activity(os.path.join(bus, protocol.BOARD_FILE))


class ActivityTest(IsolatedCase):
    """The time of a run: since its start, and the time that was really worked (without breaks and nights)."""

    START = 1_800_000_000.0

    def setUp(self):
        super().setUp()
        self.run_id, self.bus = runs.create_run(self.state, "demo")
        runs.write_manifest(self.bus, runs.new_manifest(self.run_id, "demo", "demo", None, CTX, self.tmp, "claude",
                                                        self.START))
        self.file = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)

    def stored(self):
        with open(self.file, encoding="utf-8") as handle:
            return json.load(handle)

    def active(self):
        return runs.read_run_timing(self.bus, self.START + 10 ** 6)["active_s"]

    def test_the_first_sign_starts_at_zero_and_a_following_one_within_five_minutes_counts(self):
        self.assertFalse(os.path.exists(self.file))
        self.assertTrue(runs.record_activity(self.bus, self.START + 100))
        data = self.stored()
        self.assertEqual((data["schema_version"], data["active_seconds"], data["last_ts"]), (1, 0.0, self.START + 100))
        self.assertIsInstance(data["updated_at"], str)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        self.assertTrue(runs.record_activity(self.bus, self.START + 160))
        self.assertTrue(runs.record_activity(self.bus, self.START + 460))      # exactly 300 seconds: still work
        self.assertEqual(self.stored()["active_seconds"], 360.0)
        self.assertEqual(self.active(), 360.0)

    def test_every_sign_is_written_at_once_also_close_together(self):
        for step in (0, 1, 5, 14.9):
            self.assertTrue(runs.record_activity(self.bus, self.START + step))
        self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (14.9, self.START + 14.9))
        self.assertFalse(runs.record_activity(self.bus, self.START + 14.9))     # the same moment: nothing twice
        self.assertFalse(hasattr(runs, "ActivityPoller"))                       # no source keeps a moment back

    def test_every_single_sign_is_written_so_none_is_lost_at_the_five_minute_border(self):
        # Codex' counter-check: signs at 0, 14 and 305 seconds are 305 active seconds, not 0.
        for step in (0, 14, 305):
            self.assertTrue(runs.record_activity(self.bus, self.START + step))
        self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (305.0, self.START + 305))

    def test_a_briefly_busy_lock_is_waited_for(self):
        # Codex' counter-check: a lock held for about 0.3 s at 299 s must not cost the sign.
        runs.record_activity(self.bus, self.START)
        holder = os.open(runs.runtime_path(self.bus, runs.ACTIVITY_LOCK), os.O_RDWR)
        runs._platform.lock_fd(holder)
        timer = threading.Timer(0.3, os.close, (holder,))
        timer.start()
        try:
            self.assertTrue(runs.record_activity(self.bus, self.START + 299))
        finally:
            timer.join()
        self.assertTrue(runs.record_activity(self.bus, self.START + 301))
        self.assertEqual(self.stored()["active_seconds"], 301.0)
        self.assertGreaterEqual(sum(runs.ACTIVITY_LOCK_PAUSES_S), 0.8)

    def test_an_isolated_session_never_counts(self):
        os.environ["AH01_ISOLATED"] = "1"
        self.assertFalse(runs.record_activity(self.bus, self.START))
        self.assertFalse(os.path.exists(self.file))
        self.assertFalse(runs.record_activity(self.bus, self.START, env={"AH01_ISOLATED": " 1 "}))
        del os.environ["AH01_ISOLATED"]
        self.assertFalse(runs.record_activity(self.bus, self.START, env={"AH01_ISOLATED": "1"}))
        self.assertFalse(os.path.exists(self.file))
        self.assertTrue(runs.record_activity(self.bus, self.START, env={"AH01_ISOLATED": "0"}))

    def test_a_number_too_large_for_a_float_counts_as_nothing_and_is_repaired(self):
        # Codex' counter-check: a 350 byte file with 10**310 seconds must neither crash nor stop the count.
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        huge = "1" + "0" * 310
        with open(self.file, "w", encoding="utf-8") as handle:
            handle.write('{"active_seconds": %s, "last_ts": %s}' % (huge, huge))
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 100), {"total_s": 100.0, "active_s": 0.0})
        self.assertTrue(runs.record_activity(self.bus, self.START + 100))
        self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (0.0, self.START + 100))
        self.assertTrue(runs.record_activity(self.bus, self.START + 160))
        self.assertEqual(self.stored()["active_seconds"], 60.0)
        for value in (10 ** 310, -10 ** 310):
            self.assertIsNone(runs._seconds(value))
            self.assertIsNone(runs.epoch(value))
            self.assertFalse(runs.record_activity(self.bus, value))
        runs.update_manifest(self.bus, created_ts=10 ** 310, active_seconds=10 ** 310)
        self.assertAlmostEqual(runs.read_run_timing(self.bus, self.START + 100)["active_s"], 60.0)
        self.assertTrue(runs.record_activity(self.bus, self.START + 200))

    def test_a_break_or_a_night_adds_nothing_and_starts_a_new_stretch(self):
        runs.record_activity(self.bus, self.START)
        runs.record_activity(self.bus, self.START + 120)
        self.assertTrue(runs.record_activity(self.bus, self.START + 120 + 301))
        self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (120.0, self.START + 421))
        night = self.START + 421 + 9 * 3600
        self.assertTrue(runs.record_activity(self.bus, night))
        self.assertTrue(runs.record_activity(self.bus, night + 60))
        self.assertEqual(self.stored()["active_seconds"], 180.0)

    def test_the_count_never_goes_back_when_the_clock_does(self):
        runs.record_activity(self.bus, self.START)
        runs.record_activity(self.bus, self.START + 200)
        for back in (self.START + 200, self.START + 50, self.START - 3600):
            self.assertFalse(runs.record_activity(self.bus, back))
            self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (200.0, self.START + 200))
        self.assertTrue(runs.record_activity(self.bus, self.START + 260))
        self.assertEqual(self.stored()["active_seconds"], 260.0)

    def test_broken_values_count_as_nothing(self):
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        for raw in ("{", "[]", '"text"', '{"active_seconds": NaN, "last_ts": Infinity}',
                    '{"active_seconds": -5, "last_ts": -1}', '{"active_seconds": true, "last_ts": false}',
                    '{"active_seconds": "7", "last_ts": "now"}', "\xff"):
            with self.subTest(raw=raw):
                with open(self.file, "w", encoding="utf-8") as handle:
                    handle.write(raw)
                self.assertEqual(self.active(), 0.0)
                self.assertTrue(runs.record_activity(self.bus, self.START + 100))   # a fresh start, no crash
                self.assertEqual((self.stored()["active_seconds"], self.stored()["last_ts"]), (0.0, self.START + 100))
        with open(self.file, "w", encoding="utf-8") as handle:
            json.dump({"active_seconds": 90.5, "last_ts": "broken"}, handle)
        self.assertEqual(self.active(), 90.5)                                   # a valid sum is kept
        self.assertTrue(runs.record_activity(self.bus, self.START + 200))
        self.assertEqual(self.stored()["active_seconds"], 90.5)
        with open(self.file, encoding="utf-8") as handle:
            self.assertNotIn("NaN", handle.read())

    def test_symlinks_are_never_followed(self):
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        outside = os.path.join(self.tmp, "outside.json")
        self.write(outside, json.dumps({"active_seconds": 5000, "last_ts": self.START}))
        os.symlink(outside, self.file)
        self.assertEqual(self.active(), 0.0)                                    # not read through the link
        self.assertTrue(runs.record_activity(self.bus, self.START + 100))
        self.assertFalse(os.path.islink(self.file))                             # replaced, not written through
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["active_seconds"], 5000)
        os.unlink(self.file)
        lock = runs.runtime_path(self.bus, runs.ACTIVITY_LOCK)
        target = os.path.join(self.tmp, "target.lock")
        os.unlink(lock)
        os.symlink(target, lock)
        self.assertFalse(runs.record_activity(self.bus, self.START + 200))
        self.assertFalse(os.path.exists(target))
        self.assertFalse(os.path.exists(self.file))

    def test_a_linked_runtime_folder_is_never_read_or_written(self):
        # Codex' counter-check: O_NOFOLLOW on the file name alone does not protect a linked .runtime/.
        outside = os.path.join(self.tmp, "elsewhere")
        os.makedirs(outside)
        self.write(os.path.join(outside, runs.ACTIVITY_FILE),
                   json.dumps({"active_seconds": 5000, "last_ts": self.START}))
        os.symlink(outside, os.path.join(self.bus, runs.RUNTIME))
        before = sorted(os.listdir(outside))
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 600)["active_s"], 0.0)   # not read
        for step in (100, 160, 400):
            self.assertFalse(runs.record_activity(self.bus, self.START + step))                # not written
        self.assertEqual(sorted(os.listdir(outside)), before)
        with open(os.path.join(outside, runs.ACTIVITY_FILE), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["active_seconds"], 5000)
        self.assertTrue(os.path.islink(os.path.join(self.bus, runs.RUNTIME)))
        bare_link = os.path.join(self.tmp, "linked-run")
        os.symlink(self.bus, bare_link)                                         # the run folder itself as a link
        self.assertFalse(runs.record_activity(bare_link, self.START + 700))

    @unittest.skipIf(sys.platform == "win32", "requires dir_fd on a pinned POSIX directory")
    def test_every_access_is_bound_to_the_opened_runtime_folder(self):
        opened = []
        real_open = os.open

        def spy(path, flags, *args, **kwargs):
            opened.append((path, kwargs.get("dir_fd")))
            return real_open(path, flags, *args, **kwargs)

        with mock.patch.object(runs.os, "open", side_effect=spy):
            self.assertTrue(runs.record_activity(self.bus, self.START + 100))
        runtime_names = [path for path, dir_fd in opened if os.path.basename(str(path)).startswith("activity")]
        self.assertTrue(runtime_names)
        self.assertTrue(all("/" not in str(path) for path in runtime_names), runtime_names)
        self.assertTrue(all(dir_fd is not None for path, dir_fd in opened
                            if os.path.basename(str(path)).startswith("activity")))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.bus, runs.RUNTIME)).st_mode), 0o700)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX mode bits and a FIFO")
    def test_an_existing_lock_file_with_wider_rights_is_narrowed_to_0600(self):
        lock = runs.runtime_path(self.bus, runs.ACTIVITY_LOCK)
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        self.write(lock, "")
        os.chmod(lock, 0o644)
        self.assertTrue(runs.record_activity(self.bus, self.START))
        self.assertEqual(stat.S_IMODE(os.stat(lock).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        os.unlink(lock)
        os.mkfifo(lock)                                                          # no regular file: refused at once
        self.assertFalse(runs.record_activity(self.bus, self.START + 60))
        self.assertEqual(self.stored()["last_ts"], self.START)

    def test_archiving_keeps_the_active_time_and_a_continued_run_goes_on_from_it(self):
        # Codex' counter-check: ten minutes since the start, four of them active, then the real archive.
        runs.record_activity(self.bus, self.START + 100)
        runs.record_activity(self.bus, self.START + 340)
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 600),
                         {"total_s": 600.0, "active_s": 240.0})
        os.environ["AH01_WORK_ROOT"] = os.path.join(self.tmp, "work")
        result = runs.archive(self.bus, self.state, now=self.START + 600)
        self.assertEqual(result["status"], "archived")
        self.assertFalse(os.path.exists(os.path.join(self.bus, runs.RUNTIME)))   # moved to the work directory
        manifest = runs.read_manifest(self.bus)
        self.assertEqual((manifest["status"], manifest["active_seconds"]), ("archived", 240.0))
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 9000), {"total_s": 600.0, "active_s": 240.0})
        self.assertFalse(runs.record_activity(self.bus, self.START + 700))      # an archived run takes nothing
        self.assertFalse(os.path.lexists(os.path.join(self.bus, runs.RUNTIME)))  # and gets no new .runtime/
        self.assertFalse(board_note(self.bus))
        self.assertFalse(os.path.lexists(os.path.join(self.bus, runs.RUNTIME)))
        # --continue: the same fields as core.start sets them.
        runs.update_manifest(self.bus, status="active", archived_at=None, archived_ts=None)
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 1000)["active_s"], 240.0)
        self.assertTrue(runs.record_activity(self.bus, self.START + 1000))      # the first sign: no reset to 0
        self.assertEqual(self.stored()["active_seconds"], 240.0)
        self.assertTrue(runs.record_activity(self.bus, self.START + 1060))
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 1100), {"total_s": 1100.0, "active_s": 300.0})
        runs.archive(self.bus, self.state, now=self.START + 1200)
        self.assertEqual(runs.read_manifest(self.bus)["active_seconds"], 300.0)
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 5000), {"total_s": 1200.0, "active_s": 300.0})

    def test_nothing_is_written_in_a_dry_run_without_a_run_or_for_an_archived_run(self):
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertFalse(runs.record_activity(self.bus, self.START))
        del os.environ["AH01_DRY_RUN"]
        for missing in (None, "", os.path.join(self.tmp, "nowhere")):
            self.assertFalse(runs.record_activity(missing, self.START))
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        self.assertFalse(runs.record_activity(bare, self.START))                # no manifest: no run
        self.assertFalse(os.path.exists(os.path.join(bare, ".runtime")))
        for bad in (float("nan"), float("inf"), -1, True):
            self.assertFalse(runs.record_activity(self.bus, bad))
        runs.update_manifest(self.bus, status="archived")
        self.assertFalse(runs.record_activity(self.bus, self.START))
        self.assertFalse(os.path.exists(self.file))

    def test_errors_never_reach_the_caller(self):
        with mock.patch.object(runs.os, "replace", side_effect=OSError("disk full")):
            self.assertFalse(runs.record_activity(self.bus, self.START))
        self.assertEqual([name for name in os.listdir(os.path.dirname(self.file)) if name.endswith(".tmp")], [])
        with mock.patch.object(runs, "read_manifest", side_effect=RuntimeError("boom")):
            self.assertFalse(runs.record_activity(self.bus, self.START))
        with mock.patch.object(runs._platform, "lock_fd", side_effect=BlockingIOError()), \
                mock.patch.object(runs.time, "sleep"):
            self.assertFalse(runs.record_activity(self.bus, self.START))          # a busy lock is skipped

    def test_parallel_signs_count_every_second_exactly_once(self):
        runs.record_activity(self.bus, self.START)
        script = ("import sys\nfrom ah01 import runs\n"
                  "for i in range(1, 41):\n    runs.record_activity(sys.argv[1], float(sys.argv[2]) + 20 * i)\n")
        env = dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1")
        procs = [subprocess.Popen([sys.executable, "-B", "-c", script, self.bus, str(self.START)], env=env)
                 for _ in range(4)]
        self.assertEqual([proc.wait(timeout=60) for proc in procs], [0, 0, 0, 0])
        data = self.stored()
        self.assertEqual((data["active_seconds"], data["last_ts"]), (800.0, self.START + 800))

    def test_timing_from_the_manifest(self):
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 3600), {"total_s": 3600.0, "active_s": 0.0})
        runs.record_activity(self.bus, self.START + 10)
        runs.record_activity(self.bus, self.START + 250)
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 7200), {"total_s": 7200.0, "active_s": 240.0})
        # Nothing is added for the time since the last sign: the count stands still in a break.
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 99999)["active_s"], 240.0)
        # A clock that went back: the active time never exceeds the time since the start.
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 100), {"total_s": 100.0, "active_s": 100.0})
        self.assertEqual(runs.read_run_timing(self.bus, self.START - 50), {"total_s": 0.0, "active_s": 0.0})

    def test_timing_falls_back_to_created_at_and_needs_a_start(self):
        manifest = runs.read_manifest(self.bus)
        manifest.pop("created_ts")
        runs.write_manifest(self.bus, manifest)
        self.assertAlmostEqual(runs.read_run_timing(self.bus, self.START + 60)["total_s"], 60.0, delta=1.0)
        for bad in ({}, {"created_at": "yesterday"}, {"created_ts": float("nan")}, {"created_ts": True},
                    {"created_at": "2026-01-01T10:00:00"}):                     # no time zone: no moment
            runs.write_manifest(self.bus, bad)
            self.assertIsNone(runs.read_run_timing(self.bus, self.START))
        self.assertIsNone(runs.read_run_timing(None))
        self.assertIsNone(runs.read_run_timing(os.path.join(self.tmp, "nowhere")))
        os.unlink(os.path.join(self.bus, runs.MANIFEST))
        self.assertIsNone(runs.read_run_timing(self.bus))

    def test_an_archived_run_counts_up_to_its_archiving(self):
        runs.update_manifest(self.bus, status="archived", archived_ts=self.START + 500)
        self.assertEqual(runs.read_run_timing(self.bus, self.START + 9000)["total_s"], 500.0)

    def test_write_ctx_is_a_sign_of_work(self):
        entry = runs.ctx_entry("agy", "worker", "w", "block:1", "s", used=1000, limit=10000)
        with mock.patch.object(runs.time, "time", return_value=self.START + 30):
            self.assertTrue(runs.write_ctx(self.bus, "w", entry))
        self.assertEqual(self.stored()["last_ts"], self.START + 30)
        with mock.patch.object(runs, "record_activity", return_value=False):
            self.assertTrue(runs.write_ctx(self.bus, "w", entry))             # its own result does not matter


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
        self.assertEqual(result["kept"], [".session.json", os.path.join("attachments", "shot.txt"), "board.md", "brief.md",
                                          "decisions.md", "handover.md", "result-builder.md", "task-builder.md"])
        moved = sorted(item["from"] for item in result["moved"])
        self.assertEqual(moved, [".runtime", os.path.join("attachments", ".hidden"), "scratch.bin"])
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

    def test_archive_checks_the_work_dir_before_the_first_move(self):
        target = runs.work_dir(self.run_dir)
        root = os.path.dirname(target)
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(root)
        for link in (target, root):   # the run's $WORK_DIR itself, then its parent
            with self.subTest(link=link):
                if link == root:
                    os.rmdir(root)
                os.symlink(elsewhere, link)
                try:
                    with self.assertRaises(OSError):
                        runs.archive(self.run_dir, self.state)
                finally:
                    os.unlink(link)
                self.assertEqual(os.listdir(elsewhere), [], "nothing moved through the symlink")
                self.assertTrue(os.path.isfile(os.path.join(self.run_dir, "scratch.bin")))
                self.assertNotEqual(runs.read_manifest(self.run_dir).get("status"), "archived")

    def test_archive_creates_private_folders_and_none_when_nothing_moves(self):
        # The case of the review: only a hidden file in attachments/ moves, so $WORK_DIR is created as a
        # parent of attachments/ and must still be 0700 under the standard umask.
        os.unlink(os.path.join(self.run_dir, "scratch.bin"))
        shutil.rmtree(os.path.join(self.run_dir, runs.RUNTIME))
        old = os.umask(0o022)
        try:
            result = runs.archive(self.run_dir, self.state)
        finally:
            os.umask(old)
        target = result["work_dir"]
        for folder in (target, os.path.join(target, "attachments")):
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700, folder)
        self.assertTrue(os.path.isfile(os.path.join(target, "attachments", ".hidden")))
        # A run with only protocol files moves nothing and leaves no empty $WORK_DIR behind.
        run_id, run_dir = runs.create_run(self.state, "clean")
        runs.write_manifest(run_dir, runs.new_manifest(run_id, "Clean", "clean", self.root, CTX, self.tmp,
                                                      "claude", time.time()))
        self.write(os.path.join(run_dir, "brief.md"), "# Clean\n")
        result = runs.archive(run_dir, self.state)
        self.assertEqual(result["moved"], [])
        self.assertFalse(os.path.lexists(runs.work_dir(run_dir)))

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


class UsableNameTest(IsolatedCase):
    def test_real_names_survive_cleaned(self):
        self.assertEqual(runs.usable_name("  Server /   Backup Plan "), "Server / Backup Plan")
        self.assertEqual(runs.usable_name("ah01 · Umzug Mailserver"), "Umzug Mailserver")
        self.assertEqual(runs.usable_name("Steckbrief: Shop"), "Shop")
        self.assertEqual(len(runs.usable_name("x" * 200)), 80)

    def test_shells_defaults_and_catch_all_names_are_no_names(self):
        for raw in ("", "   ", None, "zsh", "bash", "fish", "sh", "Terminal", "default", "project", "Projects",
                    "conductor", "window", "Window 1", "window 7", "window 0a1b2c3d", "tab 2", "Shell", "window:", "block:",
                    "block:0a1b2c3d", "Window: x",
                    "Board", "todo", "ah01", "ah01 ·"):
            with self.subTest(raw=raw):
                self.assertEqual(runs.usable_name(raw), "")

    def test_the_conductor_prefix_is_removed_before_the_check(self):
        self.write(self.config_file, '[layout]\nconductor_prefix = "Dirigent"\n')
        os.environ["AH01_CONFIG"] = self.config_file
        self.assertEqual(runs.usable_name("Dirigent · Projects"), "")
        self.assertEqual(runs.usable_name("Dirigent · Website"), "Website")

    def test_a_folder_may_be_called_ah01(self):
        self.assertEqual(runs.usable_name("ah01", allow=("ah01",)), "ah01")
        self.assertEqual(runs.usable_name("projects", allow=("ah01",)), "")

    def test_container_roots(self):
        self.assertTrue(runs.is_container_root(None))
        projects = os.path.join(self.home, "Projects")
        os.makedirs(os.path.join(projects, "one", ".git"))
        self.assertTrue(runs.is_container_root(projects))
        self.assertFalse(runs.is_container_root(os.path.join(projects, "one")))


class LinkCase(IsolatedCase):
    """Runs with chosen moments and names, and the folder projects/ next to runs/."""

    def at(self, day=5, hour=9, minute=30, month=12):
        return time.mktime((2026, month, day, hour, minute, 0, 0, 0, -1))

    def make(self, name="demo", when=None, hex4="abcd", project=None, brief=None, board=None, **manifest):
        when = self.at() if when is None else when
        run_id, run_dir = runs.create_run(self.state, runs.slug(name), now=when, rand=lambda: hex4)
        data = runs.new_manifest(run_id, project if project is not None else name, runs.slug(name), None, CTX,
                                 self.tmp, "claude", when)
        data.update(manifest)
        runs.write_manifest(run_dir, data)
        if brief is not None:
            self.write(os.path.join(run_dir, "brief.md"), brief)
        if board is not None:
            self.write(os.path.join(run_dir, "board.md"), board)
        return run_id, run_dir

    def links(self):
        folder = runs.projects_dir(self.state)
        if not os.path.isdir(folder):
            return {}
        return {name: os.readlink(os.path.join(folder, name)) for name in sorted(os.listdir(folder))
                if os.path.islink(os.path.join(folder, name))}


class DisplayNameTest(LinkCase):
    def test_brief_heading_wins_over_everything(self):
        _, run_dir = self.make(project="Shop", brief="# Steckbrief: Mein Projekt\n", board="# Heute\n# Umzug\n",
                               topic="Altes Thema")
        self.assertEqual(runs.display_name_of(run_dir), "Mein Projekt")

    def test_then_the_project_of_the_manifest(self):
        _, run_dir = self.make(project="Shop", board="# Umzug\n")
        self.assertEqual(runs.display_name_of(run_dir), "Shop")
        self.assertEqual(runs.display_name_of(run_dir, {"project": "Other"}), "Other")

    def test_a_catch_all_project_gives_way_to_the_board_and_then_to_the_manifest_topic(self):
        _, run_dir = self.make(project="projects", board="# Board\n## Umzug Mailserver\n")
        self.assertEqual(runs.display_name_of(run_dir), "Umzug Mailserver")
        _, other = self.make(project="project", hex4="beef", topic="Archivthema")
        self.assertEqual(runs.display_name_of(other), "Archivthema")

    def test_a_template_header_is_not_a_name(self):
        header = "<!-- Template from 2026-12-01, previous run: x. Check before use. -->\n"
        _, run_dir = self.make(project="Shop", brief=header)
        self.assertEqual(runs.display_name_of(run_dir), "Shop")
        _, copied = self.make(project="Shop", hex4="beef", brief=header + "\n# Alter Titel\n")
        self.assertEqual(runs.display_name_of(copied), "Alter Titel")

    def test_generic_headings_are_skipped(self):
        _, run_dir = self.make(project="projects", brief="# Brief\n# TODO\n# Echter Titel\n")
        self.assertEqual(runs.display_name_of(run_dir), "Echter Titel")

    def test_a_folder_called_ah01_is_a_name_but_a_heading_called_ah01_is_not(self):
        _, run_dir = self.make(project="ah01", board="# ah01\n")
        self.assertEqual(runs.display_name_of(run_dir), "ah01")

    def test_a_run_without_any_name_has_none(self):
        _, run_dir = self.make(project="project", board="# Board\n")
        self.assertEqual(runs.display_name_of(run_dir), "")
        self.assertEqual(runs.display_name_of(os.path.join(self.tmp, "nowhere")), "")


class SafeLinkNameTest(IsolatedCase):
    def test_path_separators_become_dashes(self):
        self.assertEqual(runs.safe_link_name("Foo/Bar: Baz"), "Foo - Bar - Baz")
        self.assertEqual(runs.safe_link_name("a\\b"), "a - b")
        self.assertEqual(runs.safe_link_name("a / : / b"), "a - b")
        self.assertEqual(runs.safe_link_name("Server / Backup Plan"), "Server - Backup Plan")

    def test_control_characters_dots_and_edges(self):
        self.assertEqual(runs.safe_link_name("a\x00b\x07c\td\ne"), "abc d e")
        self.assertEqual(runs.safe_link_name("...hidden"), "hidden")
        self.assertEqual(runs.safe_link_name(" .-. Name - "), "Name")
        self.assertEqual(runs.safe_link_name("a   b \u00a0 c"), "a b c")
        for nothing in ("", "...", " - ", "/", "\x00\x01", None):
            self.assertEqual(runs.safe_link_name(nothing), "")

    def test_overlong_names_are_cut_at_a_word_where_that_is_easy(self):
        text = "Umzug Mailserver und Domain Transfer für die Kundenseite mit allen Postfächern"
        short = runs.safe_link_name(text)
        self.assertLessEqual(len(short), 64)
        self.assertTrue(text.startswith(short))
        self.assertTrue(text[len(short)] == " ", "cut at a word boundary: " + short)
        self.assertEqual(len(runs.safe_link_name("x" * 100)), 64)
        self.assertEqual(runs.safe_link_name("word " * 40, max_len=12), "word word")

    def test_a_cut_name_does_not_end_in_a_half_bracket_or_punctuation(self):
        self.assertEqual(runs.safe_link_name("Nordsee Hero (WebGL2 Echtzeit, Ghibli-Blumenkohl-Wolken + Sonne und Mond)"),
                         "Nordsee Hero")
        self.assertEqual(runs.safe_link_name("Kurz (ganz)"), "Kurz (ganz)")
        cut = runs.safe_link_name("Museums-Quiz Ins Licht gerückt, Ostfriesische Landschaft und mehr dazu, +", 40)
        self.assertEqual(cut, "Museums-Quiz Ins Licht gerückt")

    def test_never_more_than_160_bytes(self):
        self.assertLessEqual(len(runs.safe_link_name("😀" * 64).encode("utf-8")), 160)
        self.assertLessEqual(len(runs.safe_link_name("日本語" * 30).encode("utf-8")), 160)

    def test_composed_and_decomposed_letters_are_the_same_name(self):
        self.assertEqual(runs.safe_link_name("Mu\u0308nchen"), runs.safe_link_name("M\u00fcnchen"))


class ProjectLinkTest(LinkCase):
    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_link_is_relative_and_named_with_the_day(self):
        run_id, run_dir = self.make("Shop", brief="# Mein Shop\n")
        path = runs.sync_project_link(self.state, run_dir)
        self.assertEqual(path, os.path.join(runs.projects_dir(self.state), "Mein Shop (2026-12-05)"))
        self.assertEqual(os.readlink(path), f"../runs/{run_id}")
        self.assertEqual(os.path.realpath(path), os.path.realpath(run_dir))
        self.assertEqual(stat.S_IMODE(os.stat(runs.projects_dir(self.state)).st_mode), 0o700)
        self.assertTrue(os.path.isfile(os.path.join(self.state, ".projects.lock")))
        self.assertEqual(runs.sync_project_link(self.state, run_dir), path, "a second call changes nothing")
        self.assertEqual(list(self.links()), ["Mein Shop (2026-12-05)"])
        self.assertTrue(os.path.isdir(run_dir), "runs/ is never renamed")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_the_day_comes_from_the_manifest_or_else_from_the_run_id(self):
        run_id, run_dir = self.make("Shop", created_at="2031-01-02T03:04:05+01:00")
        self.assertEqual(list(self.links()), [])
        runs.sync_project_link(self.state, run_dir)
        self.assertEqual(list(self.links()), ["Shop (2031-01-02)"])
        _, other = self.make("Other", hex4="beef", created_at="broken")
        runs.sync_project_link(self.state, other)
        self.assertIn("Other (2026-12-05)", self.links())

    def test_a_run_without_a_name_gets_no_link_but_the_folder_may_exist(self):
        _, run_dir = self.make(project="project")
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(self.links(), {})
        self.assertTrue(os.path.isdir(run_dir))

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_unsafe_characters_never_reach_the_file_system(self):
        _, run_dir = self.make("Foo", project="Foo/Bar: ..Baz")
        runs.sync_project_link(self.state, run_dir)
        self.assertEqual(list(self.links()), ["Foo - Bar - ..Baz (2026-12-05)"])

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_same_name_same_day_takes_the_time_and_then_the_four_hex(self):
        first = self.make("Shop", self.at(hour=9, minute=30), hex4="aaaa", brief="# Shop\n")
        second = self.make("Shop", self.at(hour=10, minute=15), hex4="1111", brief="# Shop\n")
        third = self.make("Shop", self.at(hour=10, minute=15), hex4="2222", brief="# Shop\n")
        other_day = self.make("Shop", self.at(day=6), hex4="3333", brief="# Shop\n")
        done = runs.sync_all_project_links(self.state)
        self.assertEqual(done, {first[0]: "Shop (2026-12-05)", second[0]: "Shop (2026-12-05 10-15)",
                                third[0]: "Shop (2026-12-05 10-15 2222)", other_day[0]: "Shop (2026-12-06)"})
        self.assertEqual(self.links(), {name: f"../runs/{rid}" for rid, name in done.items()})

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_links_do_not_jump_between_runs(self):
        a = self.make("Shop", self.at(hour=9, minute=0), hex4="aaaa", brief="# Shop\n")
        b = self.make("Shop", self.at(hour=10, minute=0), hex4="bbbb", brief="# Shop\n")
        before = runs.sync_all_project_links(self.state)
        self.assertEqual(runs.sync_all_project_links(self.state), before)
        # The first run goes away: the second keeps the name it has, it does not move up.
        shutil.rmtree(a[1])
        after = runs.sync_all_project_links(self.state)
        self.assertEqual(after, {b[0]: "Shop (2026-12-05 10-00)"})
        self.assertEqual(list(self.links()), ["Shop (2026-12-05 10-00)"], "the orphan of the first run is gone")
        self.assertEqual(runs.sync_project_link(self.state, b[1]),
                         os.path.join(runs.projects_dir(self.state), "Shop (2026-12-05 10-00)"))

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_single_sync_does_not_take_the_name_of_another_run(self):
        a = self.make("Shop", self.at(hour=9, minute=0), hex4="aaaa", brief="# Shop\n")
        b = self.make("Shop", self.at(hour=10, minute=0), hex4="bbbb", brief="# Shop\n")
        runs.sync_project_link(self.state, a[1])
        runs.sync_project_link(self.state, b[1])
        self.assertEqual(self.links(), {"Shop (2026-12-05)": f"../runs/{a[0]}",
                                        "Shop (2026-12-05 10-00)": f"../runs/{b[0]}"})

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_names_that_differ_only_in_case_collide_like_on_macos(self):
        a = self.make("Shop", self.at(hour=9, minute=0), hex4="aaaa", brief="# Shop\n")
        b = self.make("shop", self.at(hour=10, minute=0), hex4="bbbb", brief="# shop\n")
        done = runs.sync_all_project_links(self.state)
        self.assertEqual(done, {a[0]: "Shop (2026-12-05)", b[0]: "shop (2026-12-05 10-00)"})

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_the_link_follows_a_better_name_live(self):
        run_id, run_dir = self.make("Shop", project="Shop")
        runs.sync_project_link(self.state, run_dir)
        self.assertEqual(self.links(), {"Shop (2026-12-05)": f"../runs/{run_id}"})
        self.write(os.path.join(run_dir, "brief.md"), "# Relaunch des Webshops\n")
        path = runs.sync_project_link(self.state, run_dir)
        self.assertEqual(self.links(), {"Relaunch des Webshops (2026-12-05)": f"../runs/{run_id}"})
        self.assertEqual(os.path.basename(path), "Relaunch des Webshops (2026-12-05)")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_run_that_loses_its_name_keeps_its_link(self):
        run_id, run_dir = self.make("Shop", brief="# Echter Titel\n")
        runs.sync_project_link(self.state, run_dir)
        os.unlink(os.path.join(run_dir, "brief.md"))
        runs.update_manifest(run_dir, project="project")
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(self.links(), {"Echter Titel (2026-12-05)": f"../runs/{run_id}"})

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_foreign_entries_are_never_touched(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        outside = self.write(os.path.join(self.tmp, "outside.txt"), "mine\n")
        os.symlink(outside, os.path.join(folder, "Elsewhere"))
        os.symlink("../runs/../escape", os.path.join(folder, "Escape"))
        os.symlink("../runs/a/b", os.path.join(folder, "Deep"))
        os.symlink("../other/20260101-0900-x-abcd", os.path.join(folder, "Other target"))
        os.symlink("/absolute/runs/x", os.path.join(folder, "Absolute"))
        os.mkdir(os.path.join(folder, "Real folder"))
        self.write(os.path.join(folder, "Real folder", "keep.txt"), "keep\n")
        self.write(os.path.join(folder, "Notes.txt"), "notes\n")
        # Foreign files stand exactly where the run wants to go.
        self.write(os.path.join(folder, "Shop (2026-12-05)"), "a file of the user\n")
        os.symlink(outside, os.path.join(folder, "Shop (2026-12-05 09-30)"))
        run_id, run_dir = self.make("Shop", brief="# Shop\n")
        before = {n: (os.path.islink(os.path.join(folder, n)) and os.readlink(os.path.join(folder, n)))
                  for n in os.listdir(folder)}
        done = runs.sync_all_project_links(self.state)
        self.assertEqual(done, {run_id: "Shop (2026-12-05 09-30 abcd)"})
        for name, target in before.items():
            path = os.path.join(folder, name)
            self.assertTrue(os.path.lexists(path), name)
            if target:
                self.assertEqual(os.readlink(path), target, name)
        with open(os.path.join(folder, "Shop (2026-12-05)"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "a file of the user\n")
        self.assertTrue(os.path.isfile(os.path.join(folder, "Real folder", "keep.txt")))
        self.assertTrue(os.path.isfile(outside))
        # And on a rename of the run, only its own link goes.
        runs.update_manifest(run_dir, project="Neu")
        os.unlink(os.path.join(run_dir, "brief.md"))
        runs.sync_project_link(self.state, run_dir)
        self.assertNotIn("Shop (2026-12-05 09-30 abcd)", os.listdir(folder))
        self.assertIn("Neu (2026-12-05)", os.listdir(folder))
        self.assertEqual(os.readlink(os.path.join(folder, "Elsewhere")), outside)

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_orphaned_own_links_go_foreign_dangling_links_stay(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        os.symlink("../runs/20250101-0900-gone-abcd", os.path.join(folder, "Gone (2025-01-01)"))
        os.symlink("../elsewhere/gone", os.path.join(folder, "Foreign dangling"))
        run_id, _ = self.make("Shop", brief="# Shop\n")
        runs.sync_all_project_links(self.state)
        self.assertEqual(sorted(os.listdir(folder)), ["Foreign dangling", "Shop (2026-12-05)"])
        self.assertEqual(self.links()["Shop (2026-12-05)"], f"../runs/{run_id}")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_only_real_runs_directly_under_runs_are_linked(self):
        _, run_dir = self.make("Shop", brief="# Shop\n")
        elsewhere = os.path.join(self.tmp, "copy")
        shutil.copytree(run_dir, elsewhere)
        self.assertIsNone(runs.sync_project_link(self.state, elsewhere))
        alias = os.path.join(runs.runs_dir(self.state), "20260101-0900-alias-abcd")
        os.symlink(run_dir, alias)
        self.assertIsNone(runs.sync_project_link(self.state, alias))
        self.assertEqual(self.links(), {})
        runs.sync_all_project_links(self.state)
        self.assertEqual(list(self.links()), ["Shop (2026-12-05)"], "a symlink under runs/ is no run")

    def test_a_dry_run_writes_nothing(self):
        _, run_dir = self.make("Shop", brief="# Shop\n")
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(runs.sync_all_project_links(self.state), {})
        self.assertTrue(runs.refresh_project_links(self.state, run_dir), "nothing to do is not a failure")
        self.assertFalse(os.path.exists(runs.projects_dir(self.state)))

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_file_system_trouble_is_swallowed(self):
        _, run_dir = self.make("Shop", brief="# Shop\n")
        self.write(runs.projects_dir(self.state), "a file where the folder should be\n")
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(runs.sync_all_project_links(self.state), {})
        self.assertFalse(runs.refresh_project_links(self.state, run_dir), "the caller must try again later")
        os.unlink(runs.projects_dir(self.state))
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            runs.sync_project_link(self.state, run_dir)
            folder = runs.projects_dir(self.state)
            os.chmod(folder, 0o500)
            try:
                _, other = self.make("Other", hex4="beef", brief="# Other\n")
                self.assertIsNone(runs.sync_project_link(self.state, other))
                self.assertEqual(list(self.links()), ["Shop (2026-12-05)"])
            finally:
                os.chmod(folder, 0o700)

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_refresh_creates_everything_once_and_then_only_the_given_run(self):
        old = self.make("Alt", self.at(day=1), hex4="aaaa", brief="# Altes Projekt\n")
        self.assertFalse(os.path.exists(runs.projects_dir(self.state)))
        runs.refresh_project_links(self.state, None)
        self.assertEqual(self.links(), {"Altes Projekt (2026-12-01)": f"../runs/{old[0]}"})
        newer = self.make("Neu", self.at(day=2), hex4="bbbb", brief="# Neues Projekt\n")
        runs.refresh_project_links(self.state, newer[1])
        self.assertEqual(set(self.links()), {"Altes Projekt (2026-12-01)", "Neues Projekt (2026-12-02)"})
        third = self.make("Drei", self.at(day=3), hex4="cccc", brief="# Drittes Projekt\n")
        runs.refresh_project_links(self.state, None)
        self.assertNotIn("Drittes Projekt (2026-12-03)", self.links(), "the folder exists: no scan, no run, no link")
        self.assertTrue(os.path.isdir(third[1]))

    def test_the_state_of_a_run_directory(self):
        _, run_dir = self.make("Shop")
        self.assertEqual(runs.state_of(run_dir), self.state)
        self.assertEqual(runs.state_of(run_dir + "/"), self.state)
        for other in (None, "", "/tmp/elsewhere/bus", self.state):
            self.assertIsNone(runs.state_of(other))

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_archiving_sets_the_link_with_the_stored_topic(self):
        run_id, run_dir = self.make("Shop", project="projects", board="# Board\n## Umzug Mailserver\n")
        runs.archive(run_dir, self.state)
        self.assertEqual(self.links(), {"Umzug Mailserver (2026-12-05)": f"../runs/{run_id}"})
        self.assertEqual(runs.read_manifest(run_dir)["status"], "archived")


@unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and directory descriptors")
class ProjectLinkSafetyTest(LinkCase):
    """The review's findings: no symlink is followed, nothing waits, a file of the user is never deleted, no run
    becomes invisible."""

    def hold(self, path):
        import fcntl
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        return fd

    def test_a_symlinked_projects_folder_is_never_written_through_or_followed(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        foreign = "../runs/20250101-0900-x-abcd"
        os.symlink(foreign, os.path.join(outside, "Foreign (2025-01-01)"))
        os.makedirs(self.state, exist_ok=True)
        os.symlink(outside, runs.projects_dir(self.state))
        run_id, run_dir = self.make("Shop", brief="# Shop\n")
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(runs.sync_all_project_links(self.state), {})
        self.assertFalse(runs.refresh_project_links(self.state, run_dir))
        self.assertEqual(os.listdir(outside), ["Foreign (2025-01-01)"])
        self.assertEqual(os.readlink(os.path.join(outside, "Foreign (2025-01-01)")), foreign)

    def test_a_symlinked_lock_file_is_not_opened_and_does_not_block(self):
        outside = self.write(os.path.join(self.tmp, "outside.lock"), "mine\n")
        os.makedirs(self.state, exist_ok=True)
        os.symlink(outside, os.path.join(self.state, ".projects.lock"))
        self.hold(outside)
        _, run_dir = self.make("Shop", brief="# Shop\n")
        started = time.monotonic()
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertFalse(os.path.exists(runs.projects_dir(self.state)))
        with open(outside, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")

    def test_a_busy_lock_is_skipped_not_waited_for(self):
        _, run_dir = self.make("Shop", brief="# Shop\n")
        os.makedirs(self.state, exist_ok=True)
        self.hold(os.path.join(self.state, ".projects.lock"))
        started = time.monotonic()
        self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(runs.sync_all_project_links(self.state), {})
        self.assertFalse(runs.refresh_project_links(self.state, run_dir), "the caller has to try again")
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertEqual(self.links(), {})

    def test_a_run_folder_replaced_by_a_symlink_is_no_run_and_its_link_goes(self):
        run_id, run_dir = self.make("Shop", brief="# Shop\n")
        runs.sync_all_project_links(self.state)
        self.assertEqual(list(self.links()), ["Shop (2026-12-05)"])
        moved = os.path.join(self.tmp, "moved")
        os.rename(run_dir, moved)
        os.symlink(moved, run_dir)
        runs.sync_all_project_links(self.state)
        self.assertEqual(self.links(), {})
        self.assertTrue(os.path.isdir(moved))

    def test_an_entry_swapped_for_a_file_is_put_back_not_deleted(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        path = self.write(os.path.join(folder, "Old (2026-12-05)"), "a file of the user\n")
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        self.assertFalse(runs._remove_own_link(fd, "Old (2026-12-05)", "20261205-0930-x-abcd"))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "a file of the user\n")
        os.symlink("../runs/20261205-0930-other-abcd", os.path.join(folder, "Other (2026-12-05)"))
        self.assertFalse(runs._remove_own_link(fd, "Other (2026-12-05)", "20261205-0930-x-abcd"))
        self.assertEqual(os.listdir(folder).count("Other (2026-12-05)"), 1)
        os.symlink("../runs/20261205-0930-x-abcd", os.path.join(folder, "Mine (2026-12-05)"))
        self.assertTrue(runs._remove_own_link(fd, "Mine (2026-12-05)", "20261205-0930-x-abcd"))
        self.assertEqual(sorted(os.listdir(folder)), ["Old (2026-12-05)", "Other (2026-12-05)"])

    def test_a_swap_between_scan_and_removal_never_deletes_the_file(self):
        from unittest import mock
        run_id, run_dir = self.make("Shop", project="Shop")
        runs.sync_project_link(self.state, run_dir)
        old = os.path.join(runs.projects_dir(self.state), "Shop (2026-12-05)")
        self.write(os.path.join(run_dir, "brief.md"), "# Neuer Titel\n")
        real_symlink = os.symlink

        def swap_after(target, name, *args, **kwargs):
            real_symlink(target, name, *args, **kwargs)
            os.unlink(old)                    # the user replaces the old link while we work
            self.write(old, "precious\n")

        with mock.patch("os.symlink", side_effect=swap_after):
            runs.sync_project_link(self.state, run_dir)
        with open(old, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "precious\n")
        self.assertIn("Neuer Titel (2026-12-05)", self.links())

    def test_an_old_link_stays_when_no_new_place_is_found(self):
        from unittest import mock
        run_id, run_dir = self.make("Shop", project="Shop")
        runs.sync_project_link(self.state, run_dir)
        self.write(os.path.join(run_dir, "brief.md"), "# Neuer Titel\n")
        with mock.patch("os.symlink", side_effect=FileExistsError):
            self.assertIsNone(runs.sync_project_link(self.state, run_dir))
        self.assertEqual(self.links(), {"Shop (2026-12-05)": f"../runs/{run_id}"})

    def test_a_foreign_entry_on_every_planned_name_gets_the_run_id_name(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        run_id, run_dir = self.make("Shop", brief="# Shop\n")
        for name in runs.link_names(run_id, runs.read_manifest(run_dir), "Shop"):
            os.mkdir(os.path.join(folder, name))
        path = runs.sync_project_link(self.state, run_dir)
        self.assertEqual(os.path.basename(path), f"Shop (2026-12-05 09-30 abcd) {run_id}")
        self.assertEqual(os.readlink(path), f"../runs/{run_id}")

    def test_runs_of_the_same_minute_with_the_same_name_and_hex_all_stay_visible(self):
        ids = []
        for slug, hex4 in (("a", "1111"), ("b", "2222"), ("c", "2222"), ("d", "2222")):
            ids.append(self.make(slug, hex4=hex4, project="Shop", brief="# Shop\n")[0])
        done = runs.sync_all_project_links(self.state)
        self.assertEqual(set(done), set(ids))
        self.assertEqual(len(set(done.values())), 4)
        self.assertEqual(sorted(self.links().values()), sorted(f"../runs/{i}" for i in ids))
        self.assertEqual(runs.sync_all_project_links(self.state), done, "and none of them jumps")


class Fix2Test(LinkCase):
    """Re-review 2: a linked runs/, a put-back that never overwrites, an unreadable runs/ is no success."""

    def folder(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder, exist_ok=True)
        return folder

    def text(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_a_symlinked_runs_folder_is_never_read_linked_or_trusted(self):
        outside = os.path.join(self.tmp, "outside-state")
        foreign_id = "20250101-0900-foreign-abcd"
        foreign = os.path.join(outside, foreign_id)
        os.makedirs(foreign)
        runs.write_manifest(foreign, runs.new_manifest(foreign_id, "Fremd", "fremd", None, CTX, self.tmp,
                                                       "claude", self.at()))
        self.write(os.path.join(foreign, "brief.md"), "# Fremd\n")
        os.makedirs(self.state, exist_ok=True)
        os.symlink(outside, runs.runs_dir(self.state))
        self.assertEqual(runs.all_runs(self.state), [])
        self.assertEqual(runs.sync_all_project_links(self.state), {})
        self.assertEqual(runs.refresh_project_links(self.state, None), sys.platform == "win32")
        self.assertEqual(runs.refresh_project_links(self.state, foreign), sys.platform == "win32")
        self.assertIsNone(runs.sync_project_link(self.state, foreign))
        with self.assertRaises(runs.RunError):
            runs.check_run_dir(foreign, self.state)
        self.assertEqual(self.links(), {})
        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))
        self.assertEqual(os.listdir(outside), [foreign_id])

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_an_own_link_is_not_removed_as_orphan_when_runs_is_a_symlink(self):
        run_id, run_dir = self.make("Shop", brief="# Shop\n")
        runs.sync_all_project_links(self.state)
        moved = os.path.join(self.tmp, "moved-runs")
        os.rename(runs.runs_dir(self.state), moved)
        os.symlink(moved, runs.runs_dir(self.state))
        self.assertFalse(runs._sync_all(self.state)[0])
        self.assertEqual(list(self.links()), ["Shop (2026-12-05)"], "a failed read removes nothing")

    def test_the_run_descriptors_are_closed_on_every_path(self):
        if not os.path.isdir("/dev/fd"):
            self.skipTest("no /dev/fd")
        _, run_dir = self.make("Shop", brief="# Shop\n")
        runs.sync_all_project_links(self.state)
        before = len(os.listdir("/dev/fd"))
        for _ in range(10):
            runs.sync_all_project_links(self.state)
            runs.sync_project_link(self.state, run_dir)
            runs.all_runs(self.state)
            runs.check_run_dir(run_dir, self.state)
            with self.assertRaises(runs.RunError):
                runs.check_run_dir(os.path.join(self.tmp, "nowhere"), self.state)
        moved = os.path.join(self.tmp, "moved-runs")
        os.rename(runs.runs_dir(self.state), moved)
        os.symlink(moved, runs.runs_dir(self.state))
        for _ in range(10):
            runs.sync_all_project_links(self.state)
            runs.all_runs(self.state)
            with self.assertRaises(runs.RunError):
                runs.check_run_dir(run_dir, self.state)
        self.assertEqual(len(os.listdir("/dev/fd")), before)

    def _swap_then_second_entry(self, second_is_dir):
        """An old own link is replaced by a file of the user right before it is moved aside; while it is aside
        a second entry appears under the old name."""
        from unittest import mock
        run_id, run_dir = self.make("Shop", project="Shop")
        runs.sync_project_link(self.state, run_dir)
        folder = runs.projects_dir(self.state)
        old = os.path.join(folder, "Shop (2026-12-05)")
        self.write(os.path.join(run_dir, "brief.md"), "# Neuer Titel\n")
        real_rename = os.rename
        state = {"done": False}

        def rename(src, dst, *args, **kwargs):
            if not state["done"] and src == "Shop (2026-12-05)" and dst.startswith(".removing-"):
                state["done"] = True
                os.unlink(old)
                self.write(old, "first file\n")        # swapped for a file of the user
                real_rename(src, dst, *args, **kwargs)  # ... which is moved aside
                if second_is_dir:
                    os.mkdir(old)
                    self.write(os.path.join(old, "inside.txt"), "second\n")
                else:
                    self.write(old, "second file\n")    # ... and a second one appears in its place
                return None
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch("os.rename", side_effect=rename):
            result = runs.refresh_project_links(self.state, run_dir)
        self.assertTrue(state["done"])
        self.assertFalse(result, "a link that could not be removed is no success")
        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))
        return folder, old

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_put_back_never_overwrites_a_second_file(self):
        folder, old = self._swap_then_second_entry(second_is_dir=False)
        self.assertEqual(self.text(old), "second file\n")
        self.assertEqual(self.text(old + " (restored)"), "first file\n")
        self.assertFalse([n for n in os.listdir(folder) if n.startswith(".removing-")], "nothing stays hidden")
        self.assertIn("Neuer Titel (2026-12-05)", self.links())

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_put_back_never_replaces_a_new_folder(self):
        folder, old = self._swap_then_second_entry(second_is_dir=True)
        self.assertEqual(self.text(os.path.join(old, "inside.txt")), "second\n")
        self.assertEqual(self.text(old + " (restored)"), "first file\n")
        self.assertFalse([n for n in os.listdir(folder) if n.startswith(".removing-")], "nothing stays hidden")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_put_back_takes_the_next_free_visible_name_and_keeps_symlinks_and_folders(self):
        folder = self.folder()
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        self.write(os.path.join(folder, "X"), "taken\n")
        self.write(os.path.join(folder, "X (restored)"), "taken too\n")
        os.symlink("../elsewhere", os.path.join(folder, ".removing-a"))
        self.assertEqual(runs._put_back(fd, ".removing-a", "X"), "X (restored 2)")
        self.assertEqual(os.readlink(os.path.join(folder, "X (restored 2)")), "../elsewhere")
        os.mkdir(os.path.join(folder, ".removing-b"))
        self.assertEqual(runs._put_back(fd, ".removing-b", "Y"), "Y")
        os.mkdir(os.path.join(folder, ".removing-c"))
        self.assertEqual(runs._put_back(fd, ".removing-c", "Y"), "Y (restored)")
        self.assertEqual(self.text(os.path.join(folder, "X")), "taken\n")
        self.assertFalse([n for n in os.listdir(folder) if n.startswith(".removing-")])

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_foreign_entry_is_not_even_moved_aside(self):
        from unittest import mock
        folder = self.folder()
        self.write(os.path.join(folder, "Old (2026-12-05)"), "a file of the user\n")
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        with mock.patch("os.rename", side_effect=AssertionError("must not be touched")):
            self.assertFalse(runs._remove_own_link(fd, "Old (2026-12-05)", "20261205-0930-x-abcd"))
        self.assertTrue(runs._remove_own_link(fd, "Gone (2026-12-05)", "20261205-0930-x-abcd"),
                        "nothing there, nothing to remove")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_failed_removal_of_an_orphan_is_no_success(self):
        from unittest import mock
        folder = self.folder()
        os.symlink("../runs/20250101-0900-gone-abcd", os.path.join(folder, "Gone (2025-01-01)"))
        run_id, _ = self.make("Shop", brief="# Shop\n")
        with mock.patch("os.rename", side_effect=PermissionError):
            done, links = runs._sync_all(self.state)
        self.assertFalse(done)
        self.assertEqual(list(links), [run_id])
        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))
        self.assertTrue(runs.refresh_project_links(self.state, None), "the next try cleans up")
        self.assertEqual(list(self.links()), ["Shop (2026-12-05)"])

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads everything")
    def test_an_unreadable_runs_folder_is_no_success_and_is_caught_up_later(self):
        old = self.make("Alt", self.at(day=1), hex4="aaaa", brief="# Altes Projekt\n")
        runs_folder = runs.runs_dir(self.state)
        os.chmod(runs_folder, 0)
        try:
            self.assertFalse(runs.refresh_project_links(self.state, None))
            self.assertEqual(runs.sync_all_project_links(self.state), {})
        finally:
            os.chmod(runs_folder, 0o700)
        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))
        new = self.make("Neu", self.at(day=2), hex4="bbbb", brief="# Neues Projekt\n")
        self.assertTrue(runs.refresh_project_links(self.state, new[1]))
        self.assertEqual(set(self.links()), {"Altes Projekt (2026-12-01)", "Neues Projekt (2026-12-02)"})
        self.assertEqual(self.links()["Altes Projekt (2026-12-01)"], f"../runs/{old[0]}")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_missing_runs_folder_is_an_empty_list_and_a_success(self):
        os.makedirs(self.state, exist_ok=True)
        self.assertTrue(runs.refresh_project_links(self.state, None))
        self.assertTrue(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))

    def test_window_and_block_are_generic_with_and_without_an_id(self):
        for raw in ("window:", "block:", "Window:", "block:", "window: 3", "block:01a24612-cbcc", "window:abc"):
            with self.subTest(raw=raw):
                self.assertEqual(runs.usable_name(raw), "")
        self.assertEqual(runs.usable_name("Windows Server Umzug"), "Windows Server Umzug")
        self.assertEqual(runs.usable_name("Blockchain Audit"), "Blockchain Audit")


class Fix3Test(LinkCase):
    """Final re-review: a runs/ that cannot be judged keeps every link, nothing is read by path a second time,
    a long name is put back visibly and a hidden leftover is not forgotten."""

    def text(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads everything")
    def test_a_runs_folder_without_search_permission_keeps_every_link(self):
        first = self.make("Alt", self.at(day=1), hex4="aaaa", brief="# Altes Projekt\n")
        second = self.make("Neu", self.at(day=2), hex4="bbbb", brief="# Neues Projekt\n")
        runs.sync_all_project_links(self.state)
        before = self.links()
        self.assertEqual(len(before), 2)
        marker = os.path.join(self.state, runs.SYNC_MARK)
        os.unlink(marker)
        runs_folder = runs.runs_dir(self.state)
        os.chmod(runs_folder, 0o400)   # listable, but no lstat of the entries: EACCES
        try:
            self.assertEqual(runs.all_runs(self.state), [])
            self.assertFalse(runs._sync_all(self.state)[0])
            self.assertFalse(runs.refresh_project_links(self.state, None))
            self.assertEqual(self.links(), before, "an unknown state is no orphan")
            self.assertFalse(os.path.exists(marker))
        finally:
            os.chmod(runs_folder, 0o700)
        self.assertTrue(runs.refresh_project_links(self.state, None))
        self.assertEqual(self.links(), before)
        self.assertTrue(os.path.exists(marker))
        self.assertEqual(sorted(self.links().values()), sorted(f"../runs/{r[0]}" for r in (first, second)))

    def _foreign_state(self, run_id, title):
        outside = os.path.join(self.tmp, "outside-runs")
        foreign = os.path.join(outside, run_id)
        os.makedirs(foreign)
        runs.write_manifest(foreign, runs.new_manifest(run_id, "Fremd", "fremd", None, CTX, self.tmp, "claude",
                                                       self.at()))
        self.write(os.path.join(foreign, "brief.md"), f"# {title}\n")
        return outside

    def _swap_before_reading(self, what, run_id, run_dir, outside):
        """Wraps _open_run: right before the run is opened and read, runs/ (or the run) becomes a symlink."""
        real = runs._open_run
        state = {"done": False}

        def swap(runs_fd, name):
            if not state["done"]:
                state["done"] = True
                if what == "runs":
                    os.rename(runs.runs_dir(self.state), os.path.join(self.tmp, "moved-runs"))
                    os.symlink(outside, runs.runs_dir(self.state))
                else:
                    os.rename(run_dir, os.path.join(self.tmp, "moved-run"))
                    os.symlink(os.path.join(outside, run_id), run_dir)
            return real(runs_fd, name)

        return state, swap

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_runs_folder_swapped_right_before_the_read_shows_no_foreign_title(self):
        from unittest import mock
        for mode, full in (("runs", True), ("runs", False), ("run", True), ("run", False)):
            with self.subTest(swapped=mode, full_sync=full):
                self.tmp_state_reset()
                run_id, run_dir = self.make("Shop", brief="# Echter Titel\n")
                outside = self._foreign_state(run_id, "Fremder Titel")
                state, swap = self._swap_before_reading(mode, run_id, run_dir, outside)
                before = len(os.listdir("/dev/fd")) if os.path.isdir("/dev/fd") else None
                with mock.patch.object(runs, "_open_run", side_effect=swap):
                    if full:
                        runs._sync_all(self.state)
                    else:
                        runs.sync_project_link(self.state, run_dir)
                self.assertTrue(state["done"])
                self.assertFalse([n for n in self.links() if "Fremd" in n], "no foreign title, no foreign link")
                self.assertEqual(self.links(), {}, "a swapped folder gets no link at all")
                if before is not None:
                    self.assertEqual(len(os.listdir("/dev/fd")), before, "no descriptor is left open")

    def tmp_state_reset(self):
        """A clean state directory and clean helper folders for the next sub-test."""
        for path in (self.state, os.path.join(self.tmp, "outside-runs"), os.path.join(self.tmp, "moved-runs"),
                     os.path.join(self.tmp, "moved-run")):
            if os.path.islink(path):
                os.unlink(path)
            elif os.path.isdir(path):
                shutil.rmtree(path)

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_250_character_name_is_put_back_visibly_and_a_leftover_is_not_forgotten(self):
        from unittest import mock
        run_id, run_dir = self.make("Shop", project="Shop")
        runs.sync_project_link(self.state, run_dir)
        folder = runs.projects_dir(self.state)
        long_name = "L" * 250
        os.rename(os.path.join(folder, "Shop (2026-12-05)"), os.path.join(folder, long_name))
        self.write(os.path.join(run_dir, "brief.md"), "# Neuer Titel\n")
        real_rename = os.rename
        state = {"done": False}

        def rename(src, dst, *args, **kwargs):
            if not state["done"] and src == long_name and dst.startswith(".removing-"):
                state["done"] = True
                os.unlink(os.path.join(folder, long_name))
                self.write(os.path.join(folder, long_name), "first file\n")
                real_rename(src, dst, *args, **kwargs)
                os.mkdir(os.path.join(folder, long_name))    # a folder takes the name meanwhile
                return None
            return real_rename(src, dst, *args, **kwargs)

        with mock.patch("os.rename", side_effect=rename):
            self.assertFalse(runs.refresh_project_links(self.state, run_dir))
        self.assertTrue(state["done"])
        self.assertEqual([n for n in os.listdir(folder) if n.startswith(".removing-")], [])
        self.assertTrue(os.path.isdir(os.path.join(folder, long_name)))
        restored = [n for n in os.listdir(folder) if n.endswith("(restored)")]
        self.assertEqual(len(restored), 1)
        self.assertLessEqual(len(restored[0].encode("utf-8")), 255)
        self.assertEqual(self.text(os.path.join(folder, restored[0])), "first file\n")
        # A name that cannot be extended at all still has a short visible place.
        names = runs._restore_names("é" * 127)
        self.assertTrue(all(len(n.encode("utf-8")) <= 255 for n in names))
        self.assertEqual(names[0], "é" * 127)

        # What a crash left behind: a hidden file of the user and a hidden own link.
        self.write(os.path.join(folder, ".removing-0123456789abcdef"), "precious\n")
        os.symlink("../runs/20250101-0900-gone-abcd", os.path.join(folder, ".removing-fedcba9876543210"))
        marker = os.path.join(self.state, runs.SYNC_MARK)
        if os.path.exists(marker):
            os.unlink(marker)
        os.rmdir(os.path.join(folder, long_name))
        with mock.patch("os.link", side_effect=PermissionError):
            self.assertFalse(runs._sync_all(self.state)[0], "it stays hidden: no silent success")
        self.assertFalse(os.path.exists(marker))
        self.assertTrue(os.path.exists(os.path.join(folder, ".removing-0123456789abcdef")))
        self.assertTrue(runs.refresh_project_links(self.state, None))
        self.assertEqual([n for n in os.listdir(folder) if n.startswith(".removing-")], [])
        self.assertEqual(self.text(os.path.join(folder, "restored")), "precious\n")
        self.assertTrue(os.path.exists(marker))


class Fix4Test(LinkCase):
    """Acceptance: only our own temporary names are touched, no new link after runs/ or a run was swapped, no
    manifest read by path in all_runs."""

    text = Fix3Test.text
    _foreign_state = Fix3Test._foreign_state
    tmp_state_reset = Fix3Test.tmp_state_reset

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_foreign_hidden_file_that_only_looks_similar_is_left_alone(self):
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        for name in (".removing-notes", ".removing-0123456789abcde", ".removing-0123456789abcdeff",
                     ".removing-"):
            self.write(os.path.join(folder, name), f"mine: {name}\n")
        run_id, _ = self.make("Shop", brief="# Shop\n")
        done, links = runs._sync_all(self.state)
        self.assertTrue(done, "somebody's file is no leftover of ours")
        self.assertEqual(links, {run_id: "Shop (2026-12-05)"})
        self.assertNotIn("restored", os.listdir(folder))
        for name in (".removing-notes", ".removing-0123456789abcde", ".removing-0123456789abcdeff",
                     ".removing-"):
            self.assertEqual(self.text(os.path.join(folder, name)), f"mine: {name}\n")
        # ... while exactly our own format still is picked up.
        self.write(os.path.join(folder, ".removing-0123456789abcdef"), "precious\n")
        self.assertTrue(runs._sync_all(self.state)[0])
        self.assertEqual(self.text(os.path.join(folder, "restored")), "precious\n")
        self.assertNotIn(".removing-0123456789abcdef", os.listdir(folder))

    def _swapper(self, when, what, run_id, run_dir, outside):
        """Swaps runs/ or the run for a symlink to `outside` at one moment: "read" (after both are open, before
        the names are read), "named" (after they are read, before the link is made) or "made" (right after the
        link was made). Returns (state, patches)."""
        from unittest import mock
        state = {"done": False}

        def swap():
            if state["done"]:
                return
            state["done"] = True
            if what == "runs":
                os.rename(runs.runs_dir(self.state), os.path.join(self.tmp, "moved-runs"))
                os.symlink(outside, runs.runs_dir(self.state))
            else:
                os.rename(run_dir, os.path.join(self.tmp, "moved-run"))
                os.symlink(os.path.join(outside, run_id), run_dir)

        real_names, real_symlink = runs._names_in, os.symlink

        def names(*args, **kwargs):
            if when == "read":
                swap()
            found = real_names(*args, **kwargs)
            if when == "named":
                swap()
            return found

        def symlink(*args, **kwargs):
            result = real_symlink(*args, **kwargs)
            if when == "made" and kwargs.get("dir_fd") is not None and args[1].startswith("Echter"):
                swap()
            return result

        return state, [mock.patch.object(runs, "_names_in", side_effect=names),
                       mock.patch("os.symlink", side_effect=symlink)]

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_no_link_is_made_once_runs_or_the_run_was_swapped(self):
        for when in ("read", "named", "made"):
            for what in ("runs", "run"):
                for full in (True, False):
                    with self.subTest(when=when, swapped=what, full_sync=full):
                        self.tmp_state_reset()
                        run_id, run_dir = self.make("Shop", brief="# Echter Titel\n")
                        outside = self._foreign_state(run_id, "Fremder Titel")
                        state, patches = self._swapper(when, what, run_id, run_dir, outside)
                        before = len(os.listdir("/dev/fd")) if os.path.isdir("/dev/fd") else None
                        with patches[0], patches[1]:
                            result = runs._sync_all(self.state)[0] if full else runs._sync_one(self.state, run_dir)[0]
                        self.assertTrue(state["done"])
                        self.assertFalse(result, "a swapped folder is a failure")
                        folder = runs.projects_dir(self.state)
                        self.assertEqual(os.listdir(folder) if os.path.isdir(folder) else [], [],
                                         "no link, neither to the swapped folder nor anywhere")
                        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))
                        if before is not None:
                            self.assertEqual(len(os.listdir("/dev/fd")), before, "no descriptor is left open")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_the_marker_is_not_written_when_runs_was_swapped_after_the_last_link(self):
        run_id, run_dir = self.make("Shop", brief="# Echter Titel\n")
        outside = self._foreign_state(run_id, "Fremder Titel")
        real = runs._remove_own_link
        done = {}

        def late(*args, **kwargs):
            if not done:
                done["x"] = True
                os.rename(runs.runs_dir(self.state), os.path.join(self.tmp, "moved-runs"))
                os.symlink(outside, runs.runs_dir(self.state))
            return real(*args, **kwargs)

        from unittest import mock
        folder = runs.projects_dir(self.state)
        os.makedirs(folder)
        os.symlink("../runs/20250101-0900-gone-abcd", os.path.join(folder, "Gone (2025-01-01)"))
        with mock.patch.object(runs, "_remove_own_link", side_effect=late):
            self.assertFalse(runs._sync_all(self.state)[0])
        self.assertFalse(os.path.exists(os.path.join(self.state, runs.SYNC_MARK)))

    def test_all_runs_reads_no_manifest_of_a_runs_folder_swapped_after_listing(self):
        from unittest import mock
        run_id, run_dir = self.make("Shop", project="Echt", brief="# Echt\n")
        outside = self._foreign_state(run_id, "Fremder Titel")
        real, state = runs._open_run, {"done": False}

        def swap(runs_fd, name):
            if not state["done"]:
                state["done"] = True
                os.rename(runs.runs_dir(self.state), os.path.join(self.tmp, "moved-runs"))
                os.symlink(outside, runs.runs_dir(self.state))
            return real(runs_fd, name)

        before = len(os.listdir("/dev/fd")) if os.path.isdir("/dev/fd") else None
        with mock.patch.object(runs, "_open_run", side_effect=swap):
            found = runs.all_runs(self.state)
        self.assertTrue(state["done"])
        expected = [] if sys.platform == "win32" else ["Echt"]  # refuse the swap or read the pinned folder
        self.assertEqual([m.get("project") for _, m in found], expected, "the manifest of what was listed")
        if before is not None:
            self.assertEqual(len(os.listdir("/dev/fd")), before)
        self.assertEqual(runs.all_runs(self.state), [], "and a runs/ that is a symlink has no runs")


class FindingsTest(LinkCase):
    def test_a_template_stored_under_the_old_12_character_key_is_still_found(self):
        repo = os.path.join(self.home, "code", "review-tools-and-more")
        os.makedirs(os.path.join(repo, ".git"))
        run_id, run_dir = self.make("review-tools-and-more", project_root=repo, brief="# Alter Steckbrief\n")
        self.assertIsNotNone(runs.remember_brief(self.state, run_dir, "review-tools"))
        found = runs.template_for(self.state, runs.slug("review-tools-and-more"), repo)
        self.assertIsNotNone(found)
        self.assertIn("Alter Steckbrief", found["text"])
        other = os.path.join(self.home, "code", "review-tools-elsewhere")
        os.makedirs(os.path.join(other, ".git"))
        self.assertIsNone(runs.template_for(self.state, runs.slug("review-tools-elsewhere"), other))
        self.assertIsNone(runs.template_for(self.state, runs.slug("review-tools-and-more"), self.home))
        # A template under the new key wins over the old one.
        self.write(runs.template_path(self.state, runs.slug("review-tools-and-more")), "# Neuer Schluessel\n")
        self.write(os.path.splitext(runs.template_path(self.state, runs.slug("review-tools-and-more")))[0] + ".json",
                   json.dumps({"project_root": repo, "run_id": run_id}))
        self.assertIn("Neuer Schluessel", runs.template_for(self.state, runs.slug("review-tools-and-more"), repo)["text"])

    def test_names_without_a_letter_or_with_a_rex_window_id_are_no_names(self):
        for raw in ("...", "---", "***", "_", "window:01a245ed-ebac-7ec5-b5a3-09f03cca31a6", "window:abc12345",
                    "Window 0a1b2c3d", "block:01a245ed", "session 3"):
            with self.subTest(raw=raw):
                self.assertEqual(runs.usable_name(raw), "")
        self.assertEqual(runs.usable_name("Window Cleaner Shop"), "Window Cleaner Shop")

    def test_a_generic_first_heading_of_the_brief_passes_to_the_next(self):
        header = "<!-- Template from 2026-12-01, previous run: x. Check before use. -->\n"
        _, run_dir = self.make("Shop", project="projects", brief=header + "\n# Projekt\n\n## Echtes Projekt\n",
                               board="# Release-Plan\n")
        self.assertEqual(runs.display_name_of(run_dir), "Echtes Projekt")
        _, only_generic = self.make("Shop", hex4="beef", project="projects", brief="# Projekt\n# Terminal\n",
                                    board="# Release-Plan\n")
        self.assertEqual(runs.display_name_of(only_generic), "Release-Plan")
        _, board = self.make("Shop", hex4="cafe", project="projects", board="# Projekt\n## Umzug\n")
        self.assertEqual(runs.display_name_of(board), "Umzug")


if __name__ == "__main__":
    unittest.main()
