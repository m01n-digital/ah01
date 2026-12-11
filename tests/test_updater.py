"""Agent CLI updates (updater.py): the update before a start and `ah01 --update-agents`.

Every agent here is a fake shell script in self.bin. find_agent_binary is limited to self.bin and the
process table is injected, so no test can reach a real agent CLI, a real update or a real session."""
import io
import json
import os
import stat
import threading
import time
from unittest import mock

from tests.helpers import IsolatedCase

from ah01 import agents, config, updater

FAKE = """#!/bin/sh
D="{data}"
echo "$*" >> "$D/{kind}.calls"
V=$(cat "$D/{kind}.version")
case "$1" in
  --version) echo "{prefix}$V{suffix}"; exit 0 ;;
  update) ( {update} ) >> "$D/{kind}.out" 2>&1; exit $? ;;
esac
exit 0
"""
PREFIX = {"codex": "codex-cli ", "claude": "", "agy": "", "pi": ""}
SUFFIX = {"codex": "", "claude": " (Claude Code)", "agy": "", "pi": ""}


class UpdaterCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.tmp, "fake")
        os.makedirs(self.data)
        own = self.bin

        def only_fakes(kind, env=None):
            path = os.path.join(own, kind)
            return path if os.path.isfile(path) else None

        # Never the real CLIs: binaries only from self.bin, and no real process table.
        for patch in (mock.patch.object(agents, "find_agent_binary", only_fakes),
                      mock.patch.object(updater, "_process_table", lambda: [])):
            patch.start()
            self.addCleanup(patch.stop)

    def agent(self, kind, version, update="exit 0"):
        self.write(os.path.join(self.data, f"{kind}.version"), version + "\n")
        self.fake_bin(kind, FAKE.format(data=self.data, kind=kind, prefix=PREFIX[kind], suffix=SUFFIX[kind],
                                        update=update))

    def bump(self, version):
        """An update command that installs `version`."""
        return f'echo "{version}" > "$D/$(basename "$0").version"; echo "Updated to {version}"; exit 0'

    def calls(self, kind):
        try:
            with open(os.path.join(self.data, f"{kind}.calls"), encoding="utf-8") as handle:
                return handle.read().split("\n")[:-1]
        except FileNotFoundError:
            return []

    def updates(self, kind):
        return [call for call in self.calls(kind) if call.startswith("update")]

    def cfg(self, **values):
        return config.Config(path=self.config_file, **dict({"auto_update": True}, **values))

    def codex_cache(self, latest, dismissed=None):
        self.write(os.path.join(self.home, ".codex", "version.json"),
                   json.dumps({"latest_version": latest, "last_checked_at": "2026-12-11T10:39:17Z",
                               "dismissed_version": dismissed}))

    def auto(self, kind, cfg=None, table=None, **env):
        err = io.StringIO()
        environ = dict(os.environ, **env)
        outcome = updater.maybe_auto_update(kind, cfg=cfg or self.cfg(), env=environ, err=err, table=table)
        return outcome, err.getvalue()

    def entries(self):
        with open(os.path.join(self.state_dir(), "state.json"), encoding="utf-8") as handle:
            return json.load(handle)["agents"]

    def state_dir(self):
        return os.path.join(self.state, "updates")


class VersionTest(IsolatedCase):
    def test_versions_from_real_answers(self):
        for text, expected in (("codex-cli 0.172.0", "0.172.0"), ("2.1.345 (Claude Code)", "2.1.345"),
                               ("1.5.29\n", "1.5.29"), ("rust-v0.177.1", "0.177.1"),
                               ("codex-cli 0.178.0-alpha.2", "0.178.0-alpha.2"), ("no version", None),
                               ("", None), (None, None)):
            self.assertEqual(updater.version_text(text), expected, text)

    def test_order(self):
        for older, newer in (("0.172.0", "0.177.1"), ("0.9.9", "0.10.0"), ("1.0.0-rc.1", "1.0.0"),
                             ("1.0.0-alpha", "1.0.0-alpha.1"), ("1.0.0-alpha.2", "1.0.0-alpha.10"),
                             ("1.0.0-alpha.9", "1.0.0-beta"), ("1.4", "1.4.1"), ("2.1.341", "2.1.345")):
            self.assertEqual(updater.compare(older, newer), -1, (older, newer))
            self.assertEqual(updater.compare(newer, older), 1, (older, newer))
        self.assertEqual(updater.compare("1.5", "1.5.0"), 0)
        self.assertEqual(updater.compare("v1.5.29", "1.5.29+build.7"), 0)
        self.assertIsNone(updater.compare("1.0.0", "garbage"))
        self.assertIsNone(updater.compare(None, "1.0.0"))


class GuardTest(UpdaterCase):
    def test_off_dry_run_and_isolated_do_nothing_at_all(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        cases = ((self.cfg(auto_update=False), {}), (None, {"AH01_DRY_RUN": "1"}), (None, {"AH01_ISOLATED": "1"}))
        for cfg, env in cases:
            with self.subTest(env=env), mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
                self.assertEqual(self.auto("codex", cfg=cfg, **env)[0], "off")
                run.assert_not_called()
                popen.assert_not_called()
        self.assertEqual(self.calls("codex"), [])
        self.assertFalse(os.path.exists(self.state_dir()), "no folder, no lock, no state")

    def test_default_config_is_off(self):
        self.assertFalse(config.load().auto_update)
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        self.assertEqual(updater.maybe_auto_update("codex", err=io.StringIO()), "off")
        self.assertEqual(self.calls("codex"), [])

    def test_pi_is_never_updated_before_a_start(self):
        self.agent("pi", "1.5.2", self.bump("1.6.0"))
        self.assertEqual(self.auto("pi")[0], "off")
        self.assertEqual(self.calls("pi"), [])

    def test_never_raises(self):
        with mock.patch.object(updater, "_auto_update", side_effect=RuntimeError("boom")):
            outcome, err = self.auto("claude")
        self.assertEqual(outcome, "error")
        self.assertIn("update of claude skipped (RuntimeError: boom)", err)


class CodexTest(UpdaterCase):
    def test_newer_version_is_installed_and_then_quiet(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        outcome, err = self.auto("codex")
        self.assertEqual(outcome, "updated")
        self.assertIn("ah01: updating codex (0.172.0 -> 0.177.1)...", err)
        self.assertIn("codex updated (0.172.0 -> 0.177.1)", err)
        entry = self.entries()["codex"]
        self.assertEqual((entry["last_outcome"], entry["from_version"], entry["to_version"], entry["cooldown_until"]),
                         ("updated", "0.172.0", "0.177.1", None))
        self.assertEqual(stat.S_IMODE(os.stat(self.state_dir()).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state_dir(), "state.json")).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state_dir(), "codex.lock")).st_mode), 0o600)
        # The next start: the cache names no newer version, nothing runs but --version.
        self.assertEqual(self.auto("codex"), ("up_to_date", ""))
        self.assertEqual(len(self.updates("codex")), 1)

    def test_no_cache_dismissed_or_older_means_no_update(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.assertEqual(self.auto("codex")[0], "no_hint")
        self.assertEqual(self.calls("codex"), [], "without a cache not even --version runs")
        for latest, dismissed in (("0.177.1", "0.177.1"), ("0.172.0", None), ("0.100.0", None), ("junk", None)):
            self.codex_cache(latest, dismissed)
            self.assertEqual(self.auto("codex")[0], "up_to_date" if latest != "junk" else "no_hint", latest)
        self.assertEqual(self.updates("codex"), [])
        self.assertFalse(os.path.exists(self.state_dir()))

    def test_unchanged_version_sets_a_cooldown_instead_of_a_loop(self):
        self.agent("codex", "0.172.0", "exit 0")       # Homebrew cask still behind the release
        self.codex_cache("0.177.1")
        self.assertEqual(self.auto("codex")[0], "unchanged")
        entry = self.entries()["codex"]
        self.assertEqual(entry["failed_target_version"], "0.177.1")
        self.assertGreater(entry["cooldown_until"], time.time() + 3500)
        for _ in range(3):
            self.assertEqual(self.auto("codex")[0], "cooldown")
        self.assertEqual(len(self.updates("codex")), 1)

    def test_same_target_failing_again_waits_the_check_interval(self):
        self.agent("codex", "0.172.0", "exit 0")
        self.codex_cache("0.177.1")
        self.write(os.path.join(self.state_dir(), "state.json"), json.dumps({"agents": {"codex": {
            "cooldown_until": time.time() - 1, "failed_target_version": "0.177.1"}}}))
        self.assertEqual(self.auto("codex")[0], "unchanged")
        self.assertGreater(self.entries()["codex"]["cooldown_until"], time.time() + 6 * 3600 - 60)

    def test_failure_is_fail_open_with_cooldown(self):
        self.agent("codex", "0.172.0", "echo broken >&2; exit 3")
        self.codex_cache("0.177.1")
        outcome, err = self.auto("codex")
        self.assertEqual(outcome, "failed")
        self.assertIn("did not work (failed), starting the installed version", err)
        self.assertIsNotNone(self.entries()["codex"]["cooldown_until"])
        self.assertEqual(self.auto("codex")[0], "cooldown")

    def test_running_codex_session_postpones_the_update(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        table = lambda: [(4242, "/opt/homebrew/Caskroom/codex/0.172.0/bin/codex resume x"), (os.getpid(), "codex")]
        outcome, err = self.auto("codex", table=table)
        self.assertEqual(outcome, "skipped_active")
        self.assertIn("another Codex session is running", err)
        self.assertEqual(self.updates("codex"), [])
        entry = self.entries()["codex"]
        self.assertEqual((entry["last_outcome"], entry.get("cooldown_until")), ("skipped_active", None))
        # Once the other session is gone, the next start updates.
        self.assertEqual(self.auto("codex", table=lambda: [])[0], "updated")

    def test_unknown_process_table_counts_as_running(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")

        def broken():
            raise OSError("no ps")
        self.assertEqual(self.auto("codex", table=broken)[0], "skipped_active")
        self.assertEqual(self.updates("codex"), [])

    def test_timeout_ends_the_whole_process_group(self):
        pidfile = os.path.join(self.data, "grandchild.pid")
        self.agent("codex", "0.172.0", f'sleep 60 & echo $! > "{pidfile}"; sleep 60')
        self.codex_cache("0.177.1")
        started = time.monotonic()
        with mock.patch.object(updater, "KILL_GRACE_S", 1):
            outcome, err = self.auto("codex", cfg=self.cfg(update_timeout_seconds=1))
        self.assertEqual(outcome, "timeout")
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("stopped after 1 s", err)
        with open(pidfile, encoding="utf-8") as handle:
            grandchild = int(handle.read())
        for _ in range(50):
            try:
                os.kill(grandchild, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the background child of the update survived")
        self.assertEqual(self.entries()["codex"]["last_outcome"], "timeout")

    def test_update_runs_without_input(self):
        self.agent("codex", "0.172.0", 'read answer && echo "$answer" > "$D/answer"; '
                                       'echo "$NONINTERACTIVE" > "$D/noninteractive"; exit 1')
        self.codex_cache("0.177.1")
        self.assertEqual(self.auto("codex")[0], "failed")
        self.assertFalse(os.path.exists(os.path.join(self.data, "answer")), "stdin is /dev/null")
        with open(os.path.join(self.data, "noninteractive"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().strip(), "1")


class ProcessTest(IsolatedCase):
    def test_what_counts_as_a_running_agent(self):
        table = lambda: [
            (10, "/opt/homebrew/Caskroom/codex/0.172.0/bin/codex resume abc"),
            (11, "codex /path/__main__.py --pty-run {}"),       # a launcher of ah01 that runs as codex
            (12, "node /usr/local/lib/node_modules/.bin/codex"),
            (13, "/bin/zsh -c cd /work/codex && make"),
            (14, "codex-exec-server --port 1"),
            (15, "vim notes-about-codex.md"),
            (16, "codex <defunct>"),
            (99, "codex"),
        ]
        self.assertEqual(updater.active_processes("codex", table, own_pid=99), [10, 11, 12])
        self.assertEqual(updater.active_processes("claude", table, own_pid=99), [])


class ClaudeAndAgyTest(UpdaterCase):
    def test_claude_checks_once_per_interval(self):
        self.agent("claude", "2.1.345", "echo 'Claude Code is up to date (2.1.345)'; exit 0")
        self.assertEqual(self.auto("claude")[0], "up_to_date")
        self.assertEqual(len(self.updates("claude")), 1)
        before = len(self.calls("claude"))
        self.assertEqual(self.auto("claude"), ("recently_checked", ""))
        self.assertEqual(len(self.calls("claude")), before, "no subprocess at all within the interval")

    def test_claude_own_recent_update_result_is_enough(self):
        self.agent("claude", "2.1.345", self.bump("2.1.400"))
        result = os.path.join(self.home, ".claude", ".last-update-result.json")
        self.write(result, json.dumps({"path": "native", "outcome": "success", "version_from": "2.1.341",
                                       "version_to": "2.1.345"}))
        self.assertEqual(self.auto("claude")[0], "recently_checked")
        self.assertEqual(self.updates("claude"), [])
        # An old result, a failed one or one of another version does not count.
        for data, age in (({"outcome": "success", "version_to": "2.1.345"}, 7 * 3600),
                          ({"outcome": "failure", "version_to": "2.1.345"}, 0),
                          ({"outcome": "success", "version_to": "2.1.341"}, 0)):
            self.write(result, json.dumps(data))
            moment = time.time() - age
            os.utime(result, (moment, moment))
            with mock.patch.object(updater, "run_update", return_value=(0, "")) as run:
                self.assertNotEqual(self.auto("claude")[0], "recently_checked", data)
                run.assert_called_once()
            os.unlink(os.path.join(self.state_dir(), "state.json"))

    def test_claude_update_installs_the_new_version(self):
        self.agent("claude", "2.1.345", self.bump("2.1.400"))
        outcome, err = self.auto("claude")
        self.assertEqual(outcome, "updated")
        self.assertIn("checking for an update of claude (2.1.345)", err)

    def agy_cache(self, message="Already on the latest version.", success=True, age=0):
        folder = os.path.join(self.home, ".gemini", "antigravity-cli")
        stamp = self.write(os.path.join(folder, "last_check.timestamp"), "")
        moment = time.time() - age
        os.utime(stamp, (moment, moment))
        self.write(os.path.join(folder, "updater", "update_status.json"),
                   json.dumps({"success": success, "message": message}))

    def test_agy_fresh_background_check_costs_no_subprocess(self):
        self.agent("agy", "1.5.29", self.bump("1.5.30"))
        self.agy_cache()
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            self.assertEqual(self.auto("agy")[0], "recently_checked")
            run.assert_not_called()
            popen.assert_not_called()
        self.assertEqual(self.calls("agy"), [])

    def test_agy_stale_or_failed_status_updates(self):
        for kwargs in ({"age": 7 * 3600}, {"success": False}, {"message": "Found new version 1.5.30."}):
            with self.subTest(**kwargs):
                self.agent("agy", "1.5.29", self.bump("1.5.30"))
                self.agy_cache(**kwargs)
                self.assertEqual(self.auto("agy")[0], "updated")
                os.unlink(os.path.join(self.state_dir(), "state.json"))


class SafetyTest(UpdaterCase):
    def test_symlinked_or_broken_caches_are_ignored(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        real = self.write(os.path.join(self.tmp, "elsewhere.json"), json.dumps({"latest_version": "9.9.9"}))
        os.makedirs(os.path.join(self.home, ".codex"))
        os.symlink(real, os.path.join(self.home, ".codex", "version.json"))
        self.assertEqual(self.auto("codex")[0], "no_hint")
        os.unlink(os.path.join(self.home, ".codex", "version.json"))
        for text in ("{broken", "[1, 2]", '"text"', "x" * (updater.CACHE_MAX_BYTES + 10)):
            self.write(os.path.join(self.home, ".codex", "version.json"), text)
            self.assertEqual(self.auto("codex")[0], "no_hint")
        os.unlink(os.path.join(self.home, ".codex", "version.json"))
        os.mkfifo(os.path.join(self.home, ".codex", "version.json"))
        self.assertEqual(self.auto("codex")[0], "no_hint", "a FIFO never blocks the start")
        self.assertEqual(self.updates("codex"), [])

    def test_symlinked_update_folder_is_refused_fail_open(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(self.state)
        os.symlink(elsewhere, self.state_dir())
        outcome, err = self.auto("codex")
        self.assertEqual(outcome, "error")
        self.assertIn("symlink", err)
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertEqual(self.updates("codex"), [])

    def test_broken_state_file_counts_as_empty(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        self.write(os.path.join(self.state_dir(), "state.json"), "{not json")
        self.assertEqual(self.auto("codex")[0], "updated")
        self.assertEqual(self.entries()["codex"]["last_outcome"], "updated")

    def test_entries_of_other_agents_stay(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.agent("claude", "2.1.345", "exit 0")
        self.codex_cache("0.177.1")
        self.assertEqual(self.auto("claude")[0], "up_to_date")
        self.assertEqual(self.auto("codex")[0], "updated")
        self.assertEqual(sorted(self.entries()), ["claude", "codex"])


class LockTest(UpdaterCase):
    def test_a_held_lock_is_waited_for_and_then_skipped(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        fd = updater.acquire(os.path.join(updater.ensure_updates_dir(), "codex.lock"), 0)
        try:
            with mock.patch.object(updater, "LOCK_EXTRA_WAIT_S", 0):
                started = time.monotonic()
                outcome, err = self.auto("codex", cfg=self.cfg(update_timeout_seconds=1))
            self.assertGreaterEqual(time.monotonic() - started, 0.9)
        finally:
            updater.release(fd)
        self.assertEqual(outcome, "lock_timeout")
        self.assertIn("takes too long, starting without it", err)
        self.assertEqual(self.updates("codex"), [])

    def test_a_parallel_start_uses_the_update_of_the_first(self):
        self.agent("codex", "0.172.0", self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        fd = updater.acquire(os.path.join(updater.ensure_updates_dir(), "codex.lock"), 0)
        results = []
        waiter = threading.Thread(target=lambda: results.append(self.auto("codex")))
        waiter.start()
        time.sleep(0.5)
        # Meanwhile "the first start" updates and records it, then lets go of the lock.
        self.write(os.path.join(self.data, "codex.version"), "0.177.1\n")
        updater.write_entry("codex", {"last_attempt_ts": time.time(), "last_outcome": "updated"})
        updater.release(fd)
        waiter.join(10)
        self.assertEqual(results[0][0], "done_by_other")
        self.assertEqual(self.updates("codex"), [])

    def test_two_parallel_starts_update_once(self):
        self.agent("codex", "0.172.0", 'sleep 1; ' + self.bump("0.177.1"))
        self.codex_cache("0.177.1")
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.auto("codex")[0])) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sorted(results).count("updated"), 1, results)
        self.assertEqual(len(self.updates("codex")), 1)


class CommandTest(UpdaterCase):
    def run_cmd(self, *argv, table=None):
        out, err = io.StringIO(), io.StringIO()
        code = updater.cmd_update_agents(list(argv), out=out, err=err, table=table)
        return code, out.getvalue(), err.getvalue()

    def three(self, codex_update=None):
        self.agent("agy", "1.5.29", "exit 0")
        self.agent("claude", "2.1.345", "exit 0")
        self.agent("codex", "0.172.0", codex_update or self.bump("0.177.1"))
        self.codex_cache("0.177.1")

    def test_check_only_reads(self):
        self.three()
        code, out, _ = self.run_cmd("--check", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["ok"], data["check_only"]), (True, True))
        self.assertEqual(sorted(data["agents"]), ["agy", "claude", "codex"])
        codex = data["agents"]["codex"]
        self.assertEqual((codex["status"], codex["installed_version"], codex["latest_version"],
                          codex["update_available"]), ("checked", "0.172.0", "0.177.1", True))
        self.assertEqual(data["agents"]["claude"]["update_available"], None)
        self.assertEqual(sum(len(self.updates(kind)) for kind in ("agy", "claude", "codex")), 0)
        self.assertFalse(os.path.exists(self.state_dir()))
        code, out, _ = self.run_cmd("--check")
        self.assertIn("codex: 0.172.0, update available: 0.177.1", out)

    def test_dry_run_plans_without_running(self):
        self.three()
        code, out, _ = self.run_cmd("--dry-run", "--agent", "codex")
        self.assertEqual(code, 0)
        self.assertIn(f"codex: would run: {os.path.join(self.bin, 'codex')} update", out)
        self.assertEqual(self.updates("codex"), [])
        self.assertFalse(os.path.exists(self.state_dir()))

    def test_isolated_or_dry_environment_only_shows(self):
        self.three()
        for name in ("AH01_ISOLATED", "AH01_DRY_RUN"):
            with self.subTest(name=name), mock.patch.dict(os.environ, {name: "1"}):
                code, out, _ = self.run_cmd("--json")
                data = json.loads(out)
                self.assertEqual((code, data["dry_run"], data["guarded"]), (0, True, True))
                self.assertEqual({info["status"] for info in data["agents"].values()}, {"planned"})
        self.assertEqual(sum(len(self.updates(kind)) for kind in ("agy", "claude", "codex")), 0)

    def test_updates_all_enabled_agents(self):
        self.three()
        code, out, _ = self.run_cmd("--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual({kind: info["status"] for kind, info in data["agents"].items()},
                         {"agy": "up_to_date", "claude": "up_to_date", "codex": "updated"})
        self.assertIn("output", data["agents"]["codex"])
        with open(os.path.join(self.data, "codex.out"), encoding="utf-8") as handle:
            self.assertIn("Updated to 0.177.1", handle.read())
        self.assertEqual(self.entries()["codex"]["to_version"], "0.177.1")

    def test_text_output(self):
        self.three()
        code, out, _ = self.run_cmd("--agent", "codex")
        self.assertEqual(code, 0)
        self.assertIn("codex: updated 0.172.0 -> 0.177.1", out)

    def test_active_codex_needs_force(self):
        self.three()
        table = lambda: [(4242, "codex")]
        code, out, _ = self.run_cmd("--agent", "codex", table=table)
        self.assertEqual(code, 0)
        self.assertIn("skipped, another Codex session is running", out)
        self.assertNotIn("running /", out, "no announcement of an update that does not run")
        self.assertEqual(self.updates("codex"), [])
        code, out, _ = self.run_cmd("--agent", "codex", "--force", table=table)
        self.assertEqual(code, 0)
        self.assertIn("forced while Codex was running", out)
        self.assertEqual(len(self.updates("codex")), 1)

    def test_cooldown_needs_force(self):
        self.three(codex_update="exit 4")
        self.assertEqual(self.run_cmd("--agent", "codex")[0], 1)
        code, out, _ = self.run_cmd("--agent", "codex")
        self.assertEqual(code, 0)
        self.assertIn("skipped, retry cooldown until", out)
        self.assertEqual(len(self.updates("codex")), 1)
        self.assertEqual(self.run_cmd("--agent", "codex", "--force")[0], 1)
        self.assertEqual(len(self.updates("codex")), 2)

    def test_failure_and_timeout_exit_1(self):
        self.three(codex_update="exit 4")
        code, out, _ = self.run_cmd("--json")
        data = json.loads(out)
        self.assertEqual((code, data["ok"], data["agents"]["codex"]["status"]), (1, False, "failed"))

    def test_pi_only_by_name(self):
        self.three()
        self.agent("pi", "1.5.2", self.bump("1.6.0"))
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "codex", "pi"]\n')
        data = json.loads(self.run_cmd("--check", "--json")[1])
        self.assertNotIn("pi", data["agents"])
        data = json.loads(self.run_cmd("--check", "--json", "--agent", "all")[1])
        self.assertNotIn("pi", data["agents"])
        code, out, _ = self.run_cmd("--json", "--agent", "pi")
        self.assertEqual((code, json.loads(out)["agents"]["pi"]["status"]), (0, "updated"))

    def test_not_enabled_and_not_installed(self):
        self.agent("claude", "2.1.345", "exit 0")
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n')
        data = json.loads(self.run_cmd("--check", "--json")[1])
        self.assertEqual(sorted(data["agents"]), ["claude", "codex"])
        self.assertEqual(data["agents"]["codex"]["status"], "not_installed")
        data = json.loads(self.run_cmd("--check", "--json", "--agent", "agy")[1])
        self.assertEqual(data["agents"]["agy"]["status"], "not_enabled")

    def test_usage_errors_exit_2(self):
        for argv in (("--agent",), ("--agent", "vim"), ("--bogus",)):
            code, _, err = self.run_cmd(*argv)
            self.assertEqual(code, 2, argv)
            self.assertTrue(err.strip(), argv)
        code, out, _ = self.run_cmd("--help")
        self.assertEqual(code, 0)
        self.assertIn("--update-agents", out)

    def test_dispatch_through_the_cli_without_rex(self):
        from ah01 import cli
        self.three()
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(cli.main(["--update-agents", "--check", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["check_only"], True)

    def test_german_text(self):
        from ah01 import i18n
        self.three()
        i18n.set_language("de")
        code, out, _ = self.run_cmd("--check")
        self.assertIn("codex: 0.172.0, Update verfügbar: 0.177.1", out)
