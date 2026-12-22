"""Tests of the Rex adapter. Every Rex call goes through helpers.FakeRex: no test starts the real `rex`."""
import json
import os
import subprocess
import sys
import unittest

from tests.helpers import Completed, FakeRex, IsolatedCase, worker_grid

from ah01 import core, host_rex, i18n, runs
from ah01.host_rex import RexCollector, RexHost, RexStatus

SESSION, WINDOW, OWN = "sess-1", "window:1", "block:c"
LAUNCHER = "/opt/tools/ah01"


def leaf(block_id, x, y, w, h):
    return {"block_id": block_id, "rect": [x, y, w, h]}


def window(window_id, blocks, layout=None, label="Window 1"):
    return {"window_id": window_id, "label": label, "focused_block_id": blocks[0]["block_id"] if blocks else "",
            "layers": [{"blocks": blocks, "layout": layout}]}


def session(*windows):
    return {"session_id": SESSION, "label": "work", "active_window_id": windows[0]["window_id"],
            "windows": list(windows)}


def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class HostCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.bus = os.path.join(self.state, "runs", "20260101-1200-demo-abcd")
        os.makedirs(self.bus)
        self.rex_env = {"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "REX_BLOCK": OWN, "BUS_DIR": self.bus}
        self.clock = [1000.0]
        self.slept = []

    def host(self, answers=None, env=None, popen=None):
        self.fake = FakeRex(answers)
        return RexHost(env=self.rex_env if env is None else env, run=self.fake, sleep=self.slept.append,
                       now=lambda: self.clock[0], popen=popen)

    def registry(self, entries):
        self.write(runs.runtime_path(self.bus, "workers.json"), json.dumps(entries))

    def ctx(self):
        """The context of the default environment: the run is named by BUS_DIR, not found by a binding."""
        return {"host": "rex", "session_id": SESSION, "window_id": WINDOW, "block_id": OWN, "bus_dir": self.bus,
                "bus_from_binding": False, "bound_bus_dir": None}


class ContextTest(HostCase):
    def test_context_from_environment_needs_no_rex_call(self):
        host = self.host()
        self.assertEqual(host.context(), self.ctx())
        self.assertEqual(self.fake.calls, [])

    def test_context_falls_back_to_whoami(self):
        host = self.host({("whoami",): {"session_id": SESSION, "block_id": OWN, "window_id": WINDOW}},
                         env={"BUS_DIR": self.bus})
        self.assertEqual(host.context(), self.ctx())
        self.assertEqual(self.fake.calls, [["rex", "--autostart=false", "whoami", "--json"]],
                         "the question about the own place never starts a Rex server")

    def test_context_completes_window_and_block_from_session_inspect(self):
        info = session(window(WINDOW, [{"block_id": OWN, "label": ""}]))
        host = self.host({("whoami",): Completed("", returncode=1, stderr="no client"),
                          ("session", "inspect"): info}, env={"REX_SESSION": SESSION, "BUS_DIR": self.bus})
        ctx = host.context()
        self.assertEqual((ctx["window_id"], ctx["block_id"]), (WINDOW, OWN))

    def test_context_finds_the_window_of_a_known_block(self):
        info = session(window("window:0", [{"block_id": "block:x"}]), window(WINDOW, [{"block_id": OWN}]))
        host = self.host({("whoami",): {}, ("session", "inspect"): info},
                         env={"REX_SESSION": SESSION, "REX_BLOCK": OWN, "BUS_DIR": self.bus})
        self.assertEqual(host.context()["window_id"], WINDOW)

    MOVED = {"session_id": "sess-2", "window_id": "window:7", "block_id": OWN}

    def test_whoami_for_the_own_block_beats_left_over_session_and_window(self):
        # The tab moved to another session: REX_SESSION is out of date, REX_BLOCK still names the block.
        host = self.host({("whoami",): self.MOVED}, env={"REX_SESSION": SESSION, "REX_BLOCK": OWN,
                                                         "BUS_DIR": self.bus})
        ctx = host.context()
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["block_id"]), ("sess-2", "window:7", OWN))
        # Only the block id is set: session and window come from Rex.
        host = self.host({("whoami",): self.MOVED}, env={"REX_BLOCK": OWN, "BUS_DIR": self.bus})
        self.assertEqual(host.context()["session_id"], "sess-2")
        self.assertEqual(self.fake.calls, [["rex", "--autostart=false", "whoami", "--json"]])

    def test_whoami_for_another_block_never_replaces_the_inherited_place(self):
        info = session(window(WINDOW, [{"block_id": OWN}]))
        other = {"session_id": "sess-9", "window_id": "window:9", "block_id": "block:other"}
        host = self.host({("whoami",): other, ("session", "inspect"): info},
                         env={"REX_SESSION": SESSION, "REX_BLOCK": OWN, "BUS_DIR": self.bus})
        ctx = host.context()
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["block_id"]), (SESSION, WINDOW, OWN))

    def test_start_context_asks_rex_even_when_all_three_values_are_inherited(self):
        host = self.host({("whoami",): self.MOVED})
        ctx = host.start_context()
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["block_id"]), ("sess-2", "window:7", OWN))
        host.start_environment(ctx, LAUNCHER, "")
        self.assertEqual((host.env["REX_SESSION"], host.env["REX_WINDOW_ID"], host.env["REX_BLOCK"]),
                         ("sess-2", "window:7", OWN), "everything the agent starts inherits the place of today")
        # Without an answer the inherited values count, as before.
        host = self.host({("whoami",): Completed("", returncode=1, stderr="no server")},
                         env={"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "REX_BLOCK": OWN, "BUS_DIR": self.bus})
        self.assertEqual(host.start_context(), self.ctx())

    def moved_host(self, old_answer, env=None):
        """A host whose environment still names SESSION and WINDOW while the block sits in sess-2."""
        today = {"session_id": "sess-2", "label": "work", "active_window_id": "window:7",
                 "windows": [window("window:7", [{"block_id": OWN, "label": "ah01 · demo"},
                                                 {"block_id": "block:w1", "label": "builder"}])]}
        return self.host({("whoami",): self.MOVED, ("session", "inspect", SESSION): old_answer,
                          ("session", "inspect", "sess-2"): today}, env=env)

    def test_session_follows_the_block_when_the_old_session_is_gone(self):
        host = self.moved_host(Completed("", returncode=1, stderr="session not found"))
        ctx = host.context()
        self.assertEqual(self.fake.calls, [], "with all three values set the context costs no Rex call")
        info = host.session(ctx)
        self.assertEqual(info["session_id"], "sess-2")
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["block_id"]), ("sess-2", "window:7", OWN))
        self.assertEqual((host.env["REX_SESSION"], host.env["REX_WINDOW_ID"]), ("sess-2", "window:7"))
        self.assertEqual(len(self.fake.sent("whoami")), 1)
        self.assertEqual(host.live_ids(ctx), {OWN, "block:w1"})
        self.assertEqual(len(self.fake.sent("whoami")), 1, "the context is up to date: nothing is asked again")
        self.assertEqual(self.fake.sent("session", "inspect")[-1], ["rex", "session", "inspect", "sess-2", "--json"])

    def test_session_follows_the_block_when_its_window_left_the_old_session(self):
        # The old session still exists, with other tabs: the conductor's window is no longer in it.
        host = self.moved_host(session(window("window:other", [{"block_id": "block:x"}])))
        ctx = host.context()
        self.assertEqual(host.window(ctx)["window_id"], "window:7")
        self.assertEqual((ctx["session_id"], ctx["window_id"]), ("sess-2", "window:7"))

    def bound_env(self, **extra):
        """The left-over environment of a moved tab without an inherited BUS_DIR, and two bindings:
        the old window belongs to self.bus, the window of today to another run."""
        self.other = os.path.join(self.state, "runs", "20260102-0900-today-ef01")
        os.makedirs(self.other, exist_ok=True)
        runs.write_binding(self.state, WINDOW, "20260101-1200-demo-abcd", self.bus, SESSION)
        runs.write_binding(self.state, "window:7", "20260102-0900-today-ef01", self.other, "sess-2")
        return dict({"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "REX_BLOCK": OWN,
                     "AH01_STATE_DIR": self.state}, **extra)

    def test_relocate_takes_the_run_of_the_window_of_today_with_it(self):
        # The case of the review: session() corrected session and window, the bus directory stayed the
        # one of the old window.
        gone = Completed("", returncode=1, stderr="session not found")
        host = self.moved_host(gone, env=self.bound_env())
        ctx = host.context()
        self.assertEqual((ctx["window_id"], ctx["bus_dir"]), (WINDOW, self.bus))
        host.session(ctx)
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["bus_dir"]), ("sess-2", "window:7", self.other))
        self.assertEqual(ctx, host.context(), "the same answer a fresh context gives at the new place")
        # A verb that looks at the window first (the list of workers) ends up in the run of today too.
        host = self.moved_host(gone, env=self.bound_env())
        ctx = host.context()
        self.assertEqual(host.live_ids(ctx), {OWN, "block:w1"})
        self.assertEqual(ctx["bus_dir"], self.other)
        # The window of today has no run: none is claimed, as a fresh context would say.
        host = self.moved_host(gone, env=self.bound_env())
        os.unlink(runs.binding_path(self.state, "window:7"))
        ctx = host.context()
        host.session(ctx)
        self.assertEqual((ctx["window_id"], ctx["bus_dir"]), ("window:7", None))

    def test_relocate_goes_by_where_the_run_came_from_not_by_what_the_old_binding_says_now(self):
        # The case of the recheck: after the context was resolved, the binding of the old window was
        # given to a third run. relocate() compared with that file and kept the run of the old window.
        gone = Completed("", returncode=1, stderr="session not found")
        host = self.moved_host(gone, env=self.bound_env())
        ctx = host.context()
        self.assertEqual((ctx["bus_dir"], ctx["bus_from_binding"], ctx["bound_bus_dir"]), (self.bus, True, self.bus))
        third = os.path.join(self.state, "runs", "20260104-0700-third-0c0d")
        runs.write_binding(self.state, WINDOW, "20260104-0700-third-0c0d", third, SESSION)
        self.assertTrue(host.relocate(ctx))
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["bus_dir"]), ("sess-2", "window:7", self.other))
        self.assertEqual((ctx["bus_from_binding"], ctx["bound_bus_dir"]), (True, self.other))
        self.assertEqual(ctx, host.context())
        # The same when the old binding is gone altogether, and through session() instead of relocate().
        host = self.moved_host(gone, env=self.bound_env())
        ctx = host.context()
        os.unlink(runs.binding_path(self.state, WINDOW))
        host.session(ctx)
        self.assertEqual((ctx["window_id"], ctx["bus_dir"]), ("window:7", self.other))
        # An old window without a run: the context found none through the binding, and gets the one of today.
        env = self.bound_env()
        os.unlink(runs.binding_path(self.state, WINDOW))
        host = self.moved_host(gone, env=env)
        ctx = host.context()
        self.assertEqual((ctx["bus_dir"], ctx["bus_from_binding"]), (None, True))
        runs.write_binding(self.state, WINDOW, "20260104-0700-third-0c0d", third, SESSION)
        host.session(ctx)
        self.assertEqual(ctx["bus_dir"], self.other)
        # The flag says where the run came from: with BUS_DIR it is explicit, whatever the bindings hold.
        host = self.moved_host(gone, env=self.bound_env(BUS_DIR=third))
        ctx = host.context()
        self.assertEqual((ctx["bus_dir"], ctx["bus_from_binding"], ctx["bound_bus_dir"]), (third, False, None))
        self.assertTrue(host.relocate(ctx))
        self.assertEqual((ctx["window_id"], ctx["bus_dir"]), ("window:7", third))
        # A context somebody built by hand carries no such note and keeps its run.
        host = self.moved_host(gone, env=self.bound_env())
        manual = {"session_id": SESSION, "window_id": WINDOW, "block_id": OWN, "bus_dir": self.bus}
        self.assertTrue(host.relocate(manual))
        self.assertEqual((manual["window_id"], manual["bus_dir"]), ("window:7", self.bus))

    def test_relocate_never_touches_a_run_that_was_named_explicitly(self):
        gone = Completed("", returncode=1, stderr="session not found")
        # An inherited BUS_DIR.
        host = self.moved_host(gone, env=self.bound_env(BUS_DIR=self.bus))
        ctx = host.context()
        host.session(ctx)
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["bus_dir"]), ("sess-2", "window:7", self.bus))
        # A run the caller put into the context itself (--bus): it is not the binding of the old window.
        explicit = os.path.join(self.state, "runs", "20260103-0800-named-0a0b")
        host = self.moved_host(gone, env=self.bound_env())
        ctx = dict(host.context(), bus_dir=explicit)
        self.assertTrue(host.relocate(ctx))
        self.assertEqual((ctx["window_id"], ctx["bus_dir"]), ("window:7", explicit))
        # A context that names another session on purpose is not rewritten at all, run included.
        host = self.moved_host(gone, env=self.bound_env())
        foreign = {"session_id": SESSION, "window_id": WINDOW, "block_id": "block:elsewhere", "bus_dir": self.bus}
        target = dict(foreign)
        self.assertFalse(host.relocate(target))
        self.assertEqual(target, foreign)

    def test_successor_after_a_move_is_planned_from_a_fresh_context(self):
        host = self.host({("whoami",): self.MOVED}, env=self.bound_env())
        stale = host.context()
        self.assertEqual((stale["session_id"], stale["bus_dir"]), (SESSION, self.bus), "what --successor used to use")
        ctx = host.context(fresh=True)
        self.assertEqual((ctx["session_id"], ctx["window_id"], ctx["bus_dir"]), ("sess-2", "window:7", self.other))
        handover = os.path.join(ctx["bus_dir"], "handover.md")
        argv = host.successor(ctx, "claude", handover, LAUNCHER, cwd="/work", dry=True)["host_argv"]
        self.assertEqual(argv[:6], ["rex", "split", "-s", "sess-2", "-b", OWN])
        self.assertEqual(argv[argv.index("--") + 1:],
                         [LAUNCHER, "--agent", "claude", "--bus", self.other, "--handover", handover])

    def test_failure_without_a_move_stays_the_failure_it_is(self):
        here = {"session_id": SESSION, "window_id": WINDOW, "block_id": OWN}
        for who in (here, {}, {"session_id": "sess-9", "window_id": "window:9", "block_id": "block:other"},
                    Completed("", returncode=1, stderr="no server")):
            host = self.host({("whoami",): who,
                              ("session", "inspect"): Completed("", returncode=1, stderr="server gone")})
            ctx = host.context()
            with self.assertRaises(core.HostError) as caught:
                host.session(ctx)
            self.assertIn("server gone", str(caught.exception))
            self.assertEqual(ctx, self.ctx(), who)
            self.assertEqual(len(self.fake.sent("session", "inspect")), 1, "no second attempt on the same place")
            self.assertEqual(host.env["REX_SESSION"], SESSION)

    def test_explicit_targets_in_other_sessions_are_never_rewritten(self):
        gone = Completed("", returncode=1, stderr="session not found")
        # A context that names another session on purpose (park, resume) carries no own block id.
        host = self.moved_host(gone)
        for foreign in ({"session_id": SESSION}, {"session_id": SESSION, "window_id": WINDOW},
                        {"session_id": SESSION, "window_id": WINDOW, "block_id": "block:elsewhere"}):
            target = dict(foreign)
            with self.assertRaises(core.HostError):
                host.session(target)
            self.assertEqual(target, foreign)
            self.assertFalse(host.relocate(target))
        self.assertEqual(self.fake.sent("whoami"), [], "Rex is not even asked")
        self.assertEqual(host.env["REX_SESSION"], SESSION)
        # Without REX_BLOCK there is no stable id to go by: nothing is rewritten either.
        host = self.moved_host(gone, env={"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "BUS_DIR": self.bus})
        ctx = dict(self.ctx())
        with self.assertRaises(core.HostError):
            host.session(ctx)
        self.assertEqual((ctx, self.fake.sent("whoami")), (self.ctx(), []))

    def test_start_context_outside_rex_is_a_usage_error(self):
        host = self.host({("whoami",): Completed("", returncode=1, stderr="not in rex")}, env={})
        with self.assertRaises(core.UsageError) as caught:
            host.start_context()
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("Rex terminal", str(caught.exception))

    def test_start_environment_sets_place_launcher_and_role(self):
        env = {}
        host = self.host(env=env)
        host.start_environment(self.ctx(), LAUNCHER, "builder")
        self.assertEqual(env["REX_SESSION"], SESSION)
        self.assertEqual(env["REX_WINDOW_ID"], WINDOW)
        self.assertEqual(env["REX_BLOCK"], OWN)
        self.assertEqual(env["AH01_ENV"], "1")
        self.assertEqual(env["AH01_EXECUTABLE"], LAUNCHER)
        self.assertEqual(env.get("AH01_WORKER"), "builder")
        self.assertNotIn("AH01_CONDUCTOR", env)
        host.start_environment(self.ctx(), LAUNCHER, "")
        self.assertEqual(env.get("AH01_CONDUCTOR"), "1")
        self.assertNotIn("AH01_WORKER", env)

    def test_call_turns_every_failure_into_a_host_error(self):
        host = self.host({("ls",): Completed("", returncode=3, stderr="server down"),
                          ("capture",): subprocess.TimeoutExpired("rex", 3),
                          ("send-key",): OSError("no such file")})
        for argv, text in ((["rex", "ls"], "server down"), (["rex", "capture"], "Timeout"),
                           (["rex", "send-key"], "cannot be executed")):
            with self.assertRaises(core.HostError) as caught:
                host.call(argv)
            self.assertIn(text, str(caught.exception))

    def test_rex_json_rejects_empty_and_invalid_answers(self):
        host = self.host({("whoami",): "", ("ls",): "not json"})
        with self.assertRaises(core.HostError):
            host.rex_json(["whoami"])
        with self.assertRaises(core.HostError):
            host.rex_json(["ls"])

    def test_messages_follow_the_language(self):
        host = self.host()
        self.assertEqual(host.no_context(), "No active Rex session found.")
        i18n.set_language("de")
        self.assertEqual(host.no_context(), "Keine aktive Rex-Session gefunden.")
        self.assertIn("Dirigenten-Block", host.protection_reason(self.ctx(), OWN))


class AutostartTest(HostCase):
    """host.autostart = False: no Rex call of the host may start a server, whichever method builds it."""

    def calls(self, autostart):
        host = self.host({("block", "call"): {"records": []}, ("capture",): "text\n", ("api", "call"): "{}",
                          ("send-key",): "", ("session", "inspect"): session(window(WINDOW, [])),
                          ("block", "close"): "", ("window", "rename"): "", ("split",): {"block_ids": ["block:n"]}})
        host.autostart = autostart
        ctx = self.ctx()
        host.block_call(ctx, "block:1", "process")
        host.block_call(ctx, "block:1", "pwd")
        host.query(ctx, "block:1")
        host.read(ctx, "block:1")
        host.api_call(ctx, "session.focus_block", {"block_id": "block:1"})
        host.send_keys(ctx, "block:1", ["enter"])
        host.session(ctx)
        host.close(ctx, "block:1")
        host.label(ctx, "block:1", "name")
        host.window_name(ctx, WINDOW, "name")
        host.rex_json(["split", "-s", SESSION], ["/bin/tool", "--autostart=false"])
        return [argv for argv in self.fake.calls if argv[0] == "rex"]

    def test_every_call_forbids_the_autostart_when_switched_off(self):
        calls = self.calls(False)
        self.assertEqual(len(calls), 12)
        for argv in calls:
            self.assertEqual(argv[:2], ["rex", "--autostart=false"], argv)
        self.assertEqual(calls[0], ["rex", "--autostart=false", "block", "call", "-s", SESSION, "-b", "block:1",
                                    "process"])
        split = calls[-1]
        self.assertEqual(split[split.index("--") + 1:], ["/bin/tool", "--autostart=false"],
                         "the command of the new block is passed on unchanged")

    def test_default_leaves_the_calls_as_they_are(self):
        calls = self.calls(True)
        self.assertEqual(calls[0], ["rex", "block", "call", "-s", SESSION, "-b", "block:1", "process"])
        for argv in calls:
            self.assertNotIn("--autostart=false", argv[:argv.index("--")] if "--" in argv else argv)

    def test_a_call_that_already_forbids_it_is_not_changed(self):
        host = self.host({("ls",): {"sessions": []}})
        host.autostart = False
        host.call(["rex", "--autostart=false", "ls", "--json"])
        self.assertEqual(self.fake.calls, [["rex", "--autostart=false", "ls", "--json"]])


class ListTest(HostCase):
    def answers(self, blocks, **extra):
        answers = {("session", "inspect"): session(window(WINDOW, blocks))}
        answers.update(extra)
        return answers

    def test_list_workers_reports_a_registered_worker_and_skips_board_and_conductor(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:b", "label": "board"},
                  {"block_id": "block:w1", "label": "builder"}, {"block_id": "block:s", "label": "notes"}]
        self.registry({"block:w1": {"name": "builder", "agent": "claude", "model": "opus", "effort": "high",
                                    "effective_effort": "high", "created_at": 1.0}})
        pid = os.getpid()
        host = self.host(self.answers(blocks, **{}) | {
            ("block", "call", "block:w1", "program_status"): {"records": [
                {"state": "working", "app": "claude", "owner": {"pid": pid}, "updated_at": "2026-01-01T10:00:00Z"}]},
            ("block", "call", "block:w1", "process"): {"foreground": {"pid": pid, "name": "claude"}},
            ("block", "call", "block:s", "program_status"): {"records": []},
            ("block", "call", "block:s", "process"): {"foreground": {"pid": 5, "name": "zsh"}},
        })
        workers = host.list_workers(self.ctx())
        self.assertEqual([w["name"] for w in workers], ["builder"])
        worker = workers[0]
        self.assertEqual(worker["block_id"], "block:w1")
        self.assertEqual(worker["window_id"], WINDOW)
        self.assertEqual(worker["agent"], "claude")
        self.assertEqual(worker["agent_status"], "working")
        self.assertTrue(worker["registered"])
        self.assertEqual((worker["model"], worker["effort"]), ("opus", "high"))
        self.assertNotIn("worker_tab", worker)
        self.assertNotIn("query_error", worker)
        self.assertEqual(self.fake.sent("block", "call", "block:b"), [])
        self.assertEqual(self.fake.sent("block", "call", OWN), [])

    def test_a_block_with_a_task_file_counts_as_worker(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:s", "label": "scout"}]
        self.write(os.path.join(self.bus, "task-scout.md"), "# task\n")
        host = self.host(self.answers(blocks) | {
            ("block", "call", "block:s", "program_status"): {"records": []},
            ("block", "call", "block:s", "process"): {"foreground": {"pid": 5, "name": "zsh"}},
        })
        workers = host.list_workers(self.ctx())
        self.assertEqual([(w["name"], w["agent"], w["agent_status"]) for w in workers],
                         [("scout", "unknown", "unknown")])

    def test_query_failure_is_error_and_never_idle(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:w1", "label": "builder"}]
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(blocks) | {
            ("block", "call", "block:w1", "program_status"): Completed("", returncode=1, stderr="boom"),
            ("block", "call", "block:w1", "process"): {"foreground": {"pid": 5, "name": "claude"}},
        })
        worker = host.list_workers(self.ctx())[0]
        self.assertEqual(worker["agent_status"], "error")
        self.assertIn("program_status: boom", worker["query_error"])

    def test_registered_block_in_another_window_is_listed_as_worker_tab(self):
        info = session(window(WINDOW, [{"block_id": OWN, "label": "ah01 · demo"}]),
                       window("window:2", [{"block_id": "block:w9", "label": "tester"},
                                           {"block_id": "block:other", "label": "x"}], label="demo workers"))
        self.registry({"block:w9": {"name": "tester", "agent": "codex", "worker_tab": True,
                                    "window_id": "window:2", "created_at": 999.5}})
        host = self.host({("session", "inspect"): info,
                          ("block", "call", "block:w9", "program_status"): {"records": [{"state": "idle"}]},
                          ("block", "call", "block:w9", "process"): {"foreground": {"pid": 5, "name": "codex"}}})
        workers = host.list_workers(self.ctx())
        self.assertEqual(len(workers), 1)
        self.assertEqual((workers[0]["window_id"], workers[0].get("worker_tab")), ("window:2", True))
        self.assertEqual(host.worker_window(self.ctx(), info, core.registry_load(self.bus))["window_id"], "window:2")
        self.assertEqual(host.live_ids(self.ctx()), {OWN, "block:w9"})

    def test_read_trims_trailing_blank_lines_and_keeps_the_last_lines(self):
        host = self.host({("capture", "block:w1"): "one  \ntwo\nthree\n\n   \n"})
        self.assertEqual(host.read(self.ctx(), "block:w1", 2), ["two", "three"])
        self.assertEqual(host.read(self.ctx(), "block:w1", 0), ["one", "two", "three"])

    def test_all_ids(self):
        info = session(window(WINDOW, [{"block_id": OWN}]), window("window:2", [{"block_id": "block:w9"}]))
        host = self.host({("--autostart=false", "ls"): {"sessions": [{"session_id": SESSION}]},
                          ("--autostart=false", "session", "inspect"): info})
        self.assertEqual(host.all_ids(SESSION), {OWN, "block:w9"})
        self.assertEqual(host.all_ids("sess-gone"), set())
        with self.assertRaises(core.HostError):
            host.all_ids("")
        failing = self.host({("--autostart=false", "ls"): Completed("", returncode=1, stderr="no server")})
        with self.assertRaises(core.HostError):
            failing.all_ids(SESSION)


class EvaluateTest(HostCase):
    def evaluate(self, pstat, proc, reg_entry=None, errors=(), tail=(), window_id=None, label="builder"):
        host = self.host()
        self.tail_calls = []

        def read_tail(active=False):
            self.tail_calls.append(active)
            if isinstance(tail, Exception):
                raise tail
            return list(tail)

        return host.evaluate(self.ctx(), "block:w1", label, reg_entry, pstat, proc, list(errors), read_tail,
                             window_id)

    def test_working_record_with_live_owner_is_working(self):
        info = self.evaluate({"records": [{"state": "working", "app": "claude", "owner": {"pid": os.getpid()}}]},
                             {"foreground": {"pid": 4242, "name": "claude"}}, {"name": "builder", "agent": "claude"})
        self.assertEqual(info["agent_status"], "working")
        self.assertEqual(self.tail_calls, [])

    def test_working_record_of_a_dead_owner_is_done_when_only_a_shell_is_left(self):
        info = self.evaluate({"records": [{"state": "working", "owner": {"pid": dead_pid()}}]},
                             {"foreground": {"pid": 4242, "name": "zsh"}}, {"name": "builder", "agent": "claude"})
        self.assertEqual(info["agent_status"], "done")

    def test_dead_owner_with_an_agent_in_front_follows_the_visible_text(self):
        pstat = {"records": [{"state": "working", "owner": {"pid": dead_pid()}}]}
        proc = {"foreground": {"pid": 4242, "name": "claude"}}
        busy = self.evaluate(pstat, proc, tail=["✻ Thinking… (12s · esc to interrupt)"])
        self.assertEqual(busy["agent_status"], "working")
        calm = self.evaluate(pstat, proc, tail=["> "])
        self.assertEqual(calm["agent_status"], "idle")

    def test_failed_partial_query_is_error_never_idle_or_done(self):
        info = self.evaluate({"records": [{"state": "idle"}]}, None, errors=["process: timeout"])
        self.assertEqual(info["agent_status"], "error")
        self.assertEqual(info["query_error"], "process: timeout")
        missing = self.evaluate(None, {"foreground": {"pid": 1, "name": "claude"}},
                                errors=["program_status: boom"])
        self.assertEqual(missing["agent_status"], "error")

    def test_capture_failure_makes_the_answer_an_error(self):
        info = self.evaluate({"records": []}, {"foreground": {"pid": 1, "name": "claude"}},
                             tail=core.HostError("capture broke"))
        self.assertEqual(info["agent_status"], "error")
        self.assertIn("capture: capture broke", info["query_error"])

    def test_missing_answers_are_query_errors_never_an_error_of_the_client(self):
        # A collector entry before its first query has neither a status nor a process answer.
        info = self.evaluate(None, {"foreground": {"pid": 1, "name": "pi"}})
        self.assertEqual((info["agent_status"], info["query_error"]), ("error", "program_status: no answer"))
        info = self.evaluate({"records": []}, None)
        self.assertEqual((info["agent_status"], info["query_error"]), ("error", "process: no answer"))
        info = self.evaluate(None, None)
        self.assertEqual(info["query_error"], "program_status: no answer")
        info = self.evaluate(None, None, errors=["program_status: timeout"])
        self.assertEqual(info["query_error"], "program_status: timeout", "a real error is never doubled")

    def test_an_error_the_client_reports_has_no_query_error(self):
        pstat = {"records": [{"state": "error", "app": "pi", "msg": "\x1b[31mollama down\x07"}]}
        info = self.evaluate(pstat, {"foreground": {"pid": 1, "name": "pi"}}, {"name": "local", "agent": "pi"})
        self.assertEqual((info["agent"], info["agent_status"], info["program_msg"]), ("pi", "error", "ollama down"))
        self.assertNotIn("query_error", info)

    def test_stale_codex_working_record_is_done_when_the_composer_is_visible(self):
        pstat = {"records": [{"state": "working", "app": "codex", "owner": {"pid": os.getpid()}}]}
        proc = {"foreground": {"pid": os.getpid(), "name": "codex"}}
        reg = {"name": "builder", "agent": "codex", "created_at": 10.0}
        calm = ["• Done.", "", "› Ask Codex to do anything", "  gpt-6 · 73% context left"]
        self.assertEqual(self.evaluate(pstat, proc, reg, tail=calm)["agent_status"], "done")
        self.assertEqual(self.tail_calls, [True])
        busy = ["• Working (14s • esc to interrupt)", "", "› Ask Codex to do anything"]
        self.assertEqual(self.evaluate(pstat, proc, reg, tail=busy)["agent_status"], "working")

    def test_fresh_codex_working_record_is_trusted_without_reading_the_screen(self):
        pstat = {"records": [{"state": "working", "app": "codex", "owner": {"pid": os.getpid()}}]}
        proc = {"foreground": {"pid": os.getpid(), "name": "codex"}}
        info = self.evaluate(pstat, proc, {"name": "b", "agent": "codex", "created_at": 10.0,
                                           "last_prompt_at": self.clock[0] - 1.0})
        self.assertEqual(info["agent_status"], "working")
        self.assertEqual(self.tail_calls, [])

    def codex_case(self, age, tail, prompt_age=None):
        pstat = {"records": [{"state": "working", "app": "codex", "owner": {"pid": os.getpid()}}]}
        proc = {"foreground": {"pid": os.getpid(), "name": "codex"}}
        reg = {"name": "b", "agent": "codex", "created_at": self.clock[0] - age}
        if prompt_age is not None:
            reg["last_prompt_at"] = self.clock[0] - prompt_age
        return self.evaluate(pstat, proc, reg, tail=tail)["agent_status"]

    def test_fresh_codex_spawn_is_not_done_early(self):
        done_screen = ["Done.", "› Ask Codex to do anything"]
        self.assertEqual(self.codex_case(8.0, done_screen), "working")
        self.assertEqual(self.codex_case(8.0, ["", "› Ask Codex to do anything"]), "working")
        self.assertEqual(self.codex_case(host_rex.CODEX_SPAWN_GRACE_S + 5, done_screen[:1] + [
            "› Ask Codex to do anything"]), "done")

    def test_bare_composer_is_never_idle(self):
        composer = "› Ask Codex to do anything"
        footer = "  GPT-6.2-Astra medium · ~"
        for tail in ([composer], ["", composer], ["", composer, "", footer], ["", "╭──╮", composer],
                     ["══════", composer], ["└──┴──┘", composer], ["╔══╦══╗", composer]):
            with self.subTest(tail=tail):
                self.assertFalse(host_rex.codex_idle(tail))
                self.assertEqual(self.codex_case(20.0, tail), "working")
        self.assertTrue(host_rex.codex_idle(["Result written.", composer, "", footer]))

    def test_follow_up_prompt_still_reports_done_after_its_short_grace(self):
        screen = ["Result written.", "› Ask Codex to do anything"]
        self.assertEqual(self.codex_case(600.0, screen, prompt_age=4.0), "done")
        self.assertEqual(self.codex_case(600.0, screen, prompt_age=1.0), "working")

    def test_without_record_and_without_agent(self):
        self.assertEqual(self.evaluate({"records": []}, {"foreground": {"pid": 1, "name": "zsh"}})["agent_status"],
                         "unknown")
        self.assertEqual(self.evaluate({"records": []}, {"last_exit": 0})["agent_status"], "done")

    def test_sequence_changes_with_every_follow_up_prompt(self):
        pstat = {"records": [{"state": "idle", "updated_at": "2026-01-01T10:00:00Z"}]}
        proc = {"foreground": {"pid": 7, "name": "claude"}}
        first = self.evaluate(pstat, proc, {"name": "b", "agent": "claude", "last_prompt_at": 1.0})
        second = self.evaluate(pstat, proc, {"name": "b", "agent": "claude", "last_prompt_at": 2.0})
        self.assertNotEqual(first["state_change_seq"], second["state_change_seq"])
        self.assertEqual(first["state_change_seq"], first["completion_seq"])

    def test_block_in_another_window_is_marked_as_worker_tab(self):
        info = self.evaluate({"records": [{"state": "idle"}]}, {"foreground": {"pid": 7, "name": "claude"}},
                             window_id="window:2")
        self.assertEqual((info["window_id"], info["worker_tab"]), ("window:2", True))

    def test_the_activity_line_and_the_times_of_the_task_go_to_the_board(self):
        proc = {"foreground": {"pid": 7, "name": "claude"}}
        reg = {"name": "b", "agent": "claude", "created_at": 10.5, "last_prompt_at": 20.25}
        pstat = {"records": [{"state": "working", "updated_at": "2026-01-01T10:00:00Z",
                              "msg": "  \x1b[31mRun\x1b[0m the\ttests\x07\n now " + "x" * 300, "owner": {"pid": os.getpid()}}]}
        info = self.evaluate(pstat, proc, reg)
        self.assertEqual(info["program_msg"], ("Run the tests now " + "x" * 300)[:160])
        self.assertEqual((info["created_at"], info["last_prompt_at"]), (10.5, 20.25))
        title = self.evaluate({"records": [{"state": "idle", "title": "A title"}]}, proc)
        self.assertEqual(title["program_msg"], "A title")

    def test_the_whole_control_sequences_leave_the_message_not_only_their_control_characters(self):
        proc = {"foreground": {"pid": 7, "name": "claude"}}
        for dirty, clean in (("a \x9b31mred\x9b0m b", "a red b"),                       # C1 CSI
                             ("a \x9d0;Title\x9c b", "a b"), ("a \x9d0;Title\x07 b", "a b"),  # C1 OSC
                             ("a \x1b]0;Title\x1b\\ b", "a b"),
                             ("a \x90qdata\x9c b \x98sos\x9c \x9epm\x9c \x9fapc\x9c c", "a b c"),  # DCS SOS PM APC
                             ("a \x1bPdata\x1b\\ b \x1b_apc\x1b\\ c", "a b c"),
                             ("vor \x1b(0Text\x1b(B nach", "vor Text nach"), ("x \x1b7y\x1bcz", "x yz")):
            info = self.evaluate({"records": [{"state": "working", "updated_at": "2026-01-01T10:00:00Z",
                                               "msg": dirty, "owner": {"pid": os.getpid()}}]}, proc,
                                 {"name": "b", "agent": "claude"})
            self.assertEqual(info["program_msg"], clean, repr(dirty))

    def test_without_a_message_or_times_there_are_no_such_fields(self):
        proc = {"foreground": {"pid": 7, "name": "claude"}}
        for record in ({"state": "idle"}, {"state": "idle", "msg": ""}, {"state": "idle", "msg": "\x1b[0m \x07"},
                       {"state": "idle", "msg": 5}, {"state": "idle", "msg": ["x"]}):
            info = self.evaluate({"records": [record]}, proc, {"name": "b", "agent": "claude", "created_at": True,
                                                                 "last_prompt_at": "soon"})
            for key in ("program_msg", "created_at", "last_prompt_at"):
                self.assertNotIn(key, info, (record, key))

    def test_the_new_fields_leave_the_sequence_and_the_other_fields_alone(self):
        proc = {"foreground": {"pid": 7, "name": "claude"}}
        reg = {"name": "b", "agent": "claude", "last_prompt_at": 1.0}
        quiet = self.evaluate({"records": [{"state": "idle", "updated_at": "2026-01-01T10:00:00Z"}]}, proc, reg)
        talking = self.evaluate({"records": [{"state": "idle", "updated_at": "2026-01-01T10:00:00Z", "msg": "Hello"}]},
                                proc, dict(reg, created_at=0.5))
        for key in quiet:
            self.assertEqual(talking[key], quiet[key], key)
        self.assertEqual(set(talking) - set(quiet), {"program_msg", "created_at"})


class ProtectionTest(HostCase):
    def test_is_foreign(self):
        ctx = self.ctx()
        self.assertTrue(RexHost.is_foreign(ctx, OWN, "anything"))
        self.assertTrue(RexHost.is_foreign(ctx, "block:g", "Gallery"))
        self.assertTrue(RexHost.is_foreign(ctx, "block:b", "Board"))
        self.assertTrue(RexHost.is_foreign(ctx, "block:old", "ah01 · release"))
        self.assertTrue(RexHost.is_foreign(ctx, "", "builder"))
        self.assertFalse(RexHost.is_foreign(ctx, "block:w1", "builder"))

    def test_protection_reason(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:b", "label": "board"},
                  {"block_id": "block:old", "label": "ah01 · demo"}, {"block_id": "block:w1", "label": "builder"}]
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks))})
        ctx = self.ctx()
        self.assertIn("own conductor block", host.protection_reason(ctx, OWN))
        self.assertIn("protected ah01 label", host.protection_reason(ctx, "block:b"))
        self.assertIn("protected ah01 label", host.protection_reason(ctx, "block:b", previous_conductor=True))
        self.assertIn("protected ah01 label", host.protection_reason(ctx, "block:old"))
        self.assertIsNone(host.protection_reason(ctx, "block:old", previous_conductor=True))
        self.assertIsNone(host.protection_reason(ctx, "block:w1"))
        self.assertIsNone(host.protection_reason(ctx, "block:unknown"))

    def test_raw_id_and_watch_precondition(self):
        host = self.host()
        self.assertTrue(host.is_raw_id("block:abc"))
        self.assertFalse(host.is_raw_id("builder"))
        self.assertIsNone(host.watch_precondition(self.ctx(), []))
        self.assertIsNotNone(host.watch_precondition(dict(self.ctx(), window_id=""), []))


class SpawnTest(HostCase):
    def setUp(self):
        super().setUp()
        runs.write_manifest(self.bus, {"mode": "team"})

    def test_solo_rejected_before_inspect_or_split(self):
        host = self.host()
        runs.write_manifest(self.bus, {"mode": "solo"})
        with self.assertRaises(core.UsageError):
            host.spawn(self.ctx(), "builder", "claude")
        self.assertEqual(self.fake.calls, [])

    def test_first_worker_goes_to_the_right_of_the_conductor(self):
        info = session(window(WINDOW, [{"block_id": OWN, "label": "ah01 · demo"}], leaf(OWN, 0, 0, 1, 1)))
        host = self.host({("session", "inspect"): info})
        res = host.spawn(self.ctx(), "builder", "claude", cwd="/work", prompt="▶ Build it", model="opus",
                         effort="high", launcher=LAUNCHER, dry=True)
        self.assertTrue(res["dry_run"])
        self.assertIsNone(res["block_id"])
        self.assertEqual(res["layout"], {"anchor": OWN, "direction": "right",
                                         "new_share": round(1 - core.CONDUCTOR_SHARE, 4), "kind": "standard"})
        argv = res["host_argv"]
        separator = argv.index("--")
        head, command = argv[:separator], argv[separator + 1:]
        self.assertEqual(head[:6], ["rex", "split", "-s", SESSION, "-b", OWN])
        self.assertIn("--split=right", head)
        self.assertEqual(head[head.index("--ratio") + 1], "35")
        for flag in ("--focus=false", "--keep-open", "--json"):
            self.assertIn(flag, head)
        self.assertEqual(head[head.index("--label") + 1], "builder")
        self.assertEqual(head[head.index("-c") + 1], "/work")
        self.assertEqual(command, [LAUNCHER, "--worker", "builder", "--kind", "claude", "--model", "opus",
                                   "--effort", "high", "--bus", self.bus, "--", "▶ Build it"])
        self.assertEqual(self.fake.sent("split"), [])

    def test_automatic_split_commands_until_default_and_configured_limit(self):
        targets = (("b", "below", "75"), ("w1", "below", "50"), ("w2", "below", "50"),
                   ("w1", "right", "50"), ("w2", "right", "50"), ("w3", "right", "50"),
                   ("w3", "below", "50"), ("w6", "below", "50"))
        for limit in (6, 8):
            if limit == 8:
                self.write(self.config_file, "[layout]\nmax_workers_in_window = 8\n")
            for count in range(limit + 1):
                with self.subTest(limit=limit, existing=count):
                    rects = worker_grid(count)
                    blocks, layout = [], None
                    for name, rect in rects.items():
                        bid = f"block:{name}"
                        blocks.append({"block_id": bid, "label": {"c": "ah01", "b": "board"}.get(name, name)})
                        node = leaf(bid, **rect)
                        layout = node if layout is None else {"split": {"before": layout, "after": node}}
                    self.registry({f"block:w{i}": {"name": f"w{i}"} for i in range(1, count + 1)})
                    host = self.host({("session", "inspect"): session(window(WINDOW, blocks, layout))})
                    res = host.spawn(self.ctx(), "next", "codex", launcher=LAUNCHER, dry=True)
                    argv = res["host_argv"]
                    if count == limit:
                        self.assertTrue(res["worker_tab"])
                        self.assertEqual(argv[1:3], ["window", "new"])
                        self.assertTrue(argv[5].endswith(" workers"))
                    else:
                        anchor, direction, ratio = targets[count]
                        self.assertEqual(argv[1:9], ["split", "-s", SESSION, "-b", f"block:{anchor}",
                                                     f"--split={direction}", "--ratio", ratio])

    def test_gallery_never_uses_a_worker_slot_even_with_a_stale_registration(self):
        self.write(self.config_file, "[layout]\nmax_workers_in_window = 1\n")
        blocks = [{"block_id": OWN, "label": "ah01"}, {"block_id": "g", "label": "gallery"}]
        self.registry({"g": {"name": "old-worker"}})
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks))})
        self.assertEqual(host.list_workers(self.ctx()), [])
        self.assertTrue(host.protection_reason(self.ctx(), "g", previous_conductor=True))
        result = host.spawn(self.ctx(), "next", "codex", launcher=LAUNCHER, dry=True)
        self.assertEqual(result["host_argv"][1], "split")

    def test_fourth_worker_goes_to_the_worker_tab(self):
        self.write(self.config_file, "[layout]\nmax_workers_in_window = 3\n")
        names = ("one", "two", "three")
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}] + [
            {"block_id": f"block:{n}", "label": n} for n in names]
        self.registry({f"block:{n}": {"name": n, "agent": "claude"} for n in names})
        self.write(os.path.join(self.bus, "board.md"), "# Release 2.0\n")
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks, label="Window 9f3362af"))})
        res = host.spawn(self.ctx(), "four", "codex", cwd="/work", launcher=LAUNCHER, dry=True)
        self.assertTrue(res["worker_tab"])
        argv = res["host_argv"]
        self.assertEqual(argv[:5], ["rex", "window", "new", "-s", SESSION])
        self.assertEqual(argv[5], "Release 2.0 workers")
        self.assertIn("--focus=false", argv)
        self.assertEqual(argv[argv.index("--") + 1:],
                         [LAUNCHER, "--worker", "four", "--kind", "codex", "--bus", self.bus])

    def test_existing_worker_tab_is_split_at_its_largest_block(self):
        self.write(self.config_file, "[layout]\nmax_workers_in_window = 3\n")
        names = ("one", "two", "three")
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}] + [
            {"block_id": f"block:{n}", "label": n} for n in names]
        entries = {f"block:{n}": {"name": n, "agent": "claude"} for n in names}
        entries["block:t1"] = {"name": "t1", "agent": "claude", "worker_tab": True, "window_id": "window:2"}
        self.registry(entries)
        tab = window("window:2", [{"block_id": "block:t1", "label": "t1"}], leaf("block:t1", 0, 0, 1, 1))
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks), tab)})
        res = host.spawn(self.ctx(), "four", "codex", cwd="/work", launcher=LAUNCHER, dry=True)
        argv = res["host_argv"]
        self.assertEqual(argv[:6], ["rex", "split", "-s", SESSION, "-b", "block:t1"])
        self.assertIn("--split=right", argv)

    def test_explicit_direction_is_used_as_given(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:one", "label": "one"}]
        self.registry({"block:one": {"name": "one", "agent": "claude"}})
        layout = {"split": {"before": leaf(OWN, 0, 0, 0.65, 1), "after": leaf("block:one", 0.65, 0, 0.35, 1)}}
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks, layout))})
        res = host.spawn(self.ctx(), "two", "agy", direction="down", anchor="block:one", cwd="/work",
                         launcher=LAUNCHER, dry=True)
        self.assertEqual(res["layout"], {"anchor": "block:one", "direction": "below", "new_share": None,
                                         "kind": "explicit"})
        self.assertNotIn("--ratio", res["host_argv"])
        self.assertIn("--split=below", res["host_argv"])

    def test_real_spawn_returns_the_new_block(self):
        info = session(window(WINDOW, [{"block_id": OWN, "label": "ah01 · demo"}], leaf(OWN, 0, 0, 1, 1)))
        host = self.host({("session", "inspect"): info, ("split",): {"block_ids": ["block:new"]}})
        res = host.spawn(self.ctx(), "builder", "claude", cwd="/work", prompt="go", launcher=LAUNCHER)
        self.assertEqual((res["block_id"], res["prompt_sent"]), ("block:new", True))
        self.assertEqual(len(self.fake.sent("split")), 1)

    def unclear_split(self, new_blocks=(), report=None, tabs=(), existing=()):
        """A host whose `rex split` (or `rex window new`) times out. Before the call the conductor's
        window holds the conductor block and `existing`. Afterwards `new_blocks` are in that window as
        well, and `tabs` are further windows. report(n) runs with every look at the session after the
        timeout and can let a worker launcher report itself."""
        own = [{"block_id": OWN, "label": "ah01 · demo"}] + list(existing)
        before = session(window(WINDOW, own, leaf(OWN, 0, 0, 1, 1)))
        after = session(window(WINDOW, own + list(new_blocks)), *tabs)
        looks = []

        def inspect(argv):
            if not looks and not self.fake.sent("split") and not self.fake.sent("window", "new"):
                return before
            looks.append(len(looks) + 1)
            if report:
                report(looks[-1])
            return after

        timeout = subprocess.TimeoutExpired("rex", 5)
        host = self.host({("session", "inspect"): inspect, ("split",): timeout, ("window", "new"): timeout})
        return host, looks

    def test_unclear_split_result_adopts_only_a_block_that_reported_in_this_run(self):
        # The split timed out, but the block exists and its worker launcher wrote its PID into this
        # run's registry, here at the third look: that is the proof, the label alone is not.
        def report(look):
            if look == 3:
                self.registry({"block:new": {"pid": 4711}})

        host, looks = self.unclear_split([{"block_id": "block:new", "label": "builder"}], report)
        res = host.spawn(self.ctx(), "builder", "claude", cwd="/work", prompt="go", launcher=LAUNCHER)
        self.assertEqual((res["block_id"], res["adopted"], res["prompt_sent"]), ("block:new", True, True))
        self.assertIn("has reported itself in this run", res["note"])
        self.assertEqual(looks, [1, 2, 3], "it waits for the report instead of trusting the label")

    def test_unclear_split_result_never_adopts_a_block_by_its_label_alone(self):
        # Negative: a block with the worker's label appeared after the timeout, but nothing in this
        # run's registry speaks for it. It may be anybody's pane.
        host, looks = self.unclear_split([{"block_id": "block:new", "label": "builder"}])
        with self.assertRaises(core.HostError) as caught:
            host.spawn(self.ctx(), "builder", "claude", cwd="/work", launcher=LAUNCHER)
        text = str(caught.exception)
        self.assertIn("rex split for worker 'builder' failed", text)
        self.assertIn("block:new", text, "the block that was not taken over is named")
        self.assertIn("Nothing was taken over or registered", text)
        self.assertEqual(len(looks), host_rex.FIND_NEW_BLOCK_POLLS)
        self.assertEqual(core.registry_load(self.bus), {})

    def test_unclear_split_result_ignores_records_that_prove_nothing(self):
        # Negative: a record of another run, a record that is not an entry, an entry of another worker.
        other_bus = os.path.join(self.state, "runs", "20260101-1300-other-ffff")
        self.write(runs.runtime_path(other_bus, "workers.json"), json.dumps({"block:new": {"pid": 1}}))
        for entries in ({}, {"block:new": 4711}, {"block:new": {"name": "somebody-else", "pid": 4711}},
                        {"block:elsewhere": {"pid": 4711}}):
            self.registry(entries)
            host, _ = self.unclear_split([{"block_id": "block:new", "label": "builder"}])
            with self.assertRaises(core.HostError, msg=entries) as caught:
                host.spawn(self.ctx(), "builder", "claude", cwd="/work", launcher=LAUNCHER)
            self.assertIn("block:new", str(caught.exception), entries)
            self.assertEqual(core.registry_load(self.bus), entries, "the registry is not written by the lookup")

    def test_unclear_split_result_ignores_a_reported_block_with_another_label(self):
        self.registry({"block:new": {"pid": 4711}})
        host, _ = self.unclear_split([{"block_id": "block:new", "label": "scratch"}])
        with self.assertRaises(core.HostError) as caught:
            host.spawn(self.ctx(), "builder", "claude", cwd="/work", launcher=LAUNCHER)
        self.assertNotIn("block:new", str(caught.exception))

    def fourth_worker(self):
        """Three registered workers in the conductor's window: the next one goes to the worker tab."""
        self.write(self.config_file, "[layout]\nmax_workers_in_window = 3\n")
        names = ("one", "two", "three")
        self.registry({f"block:{n}": {"name": n, "agent": "claude"} for n in names})
        return [{"block_id": f"block:{n}", "label": n} for n in names]

    def test_unclear_worker_tab_result_never_adopts_a_new_block_in_another_window(self):
        # Negative: `rex window new` timed out. Some new block in some other window is not ours: it
        # carries no label that could even hint at the worker, and it never reported in this run.
        blocks = self.fourth_worker()
        registered = core.registry_load(self.bus)
        for label in ("", "four"):
            tab = window("window:9", [{"block_id": "block:stranger", "label": label}])
            host, looks = self.unclear_split(tabs=[tab], existing=blocks)
            with self.assertRaises(core.HostError, msg=label) as caught:
                host.spawn(self.ctx(), "four", "codex", cwd="/work", launcher=LAUNCHER)
            text = str(caught.exception)
            self.assertIn("Worker tab for 'four' failed", text)
            self.assertIn("block:stranger", text)
            self.assertEqual(len(looks), host_rex.FIND_NEW_BLOCK_POLLS)
            self.assertEqual(len(self.fake.sent("window", "new")), 1)
            self.assertEqual(core.registry_load(self.bus), registered)

    def test_unclear_worker_tab_result_adopts_the_block_that_reported_in_this_run(self):
        blocks = self.fourth_worker()

        def report(look):
            if look == 2:
                core.registry_update(self.bus, lambda reg: reg.update({"block:tab": {"pid": 4711}}))

        # Two new windows after the timeout: somebody's own new tab first, then the one of this worker.
        stranger = window("window:8", [{"block_id": "block:stranger", "label": ""}])
        tab = window("window:9", [{"block_id": "block:tab", "label": ""}])
        host, looks = self.unclear_split(report=report, tabs=[stranger, tab], existing=blocks)
        res = host.spawn(self.ctx(), "four", "codex", cwd="/work", launcher=LAUNCHER)
        self.assertEqual((res["block_id"], res["window_id"], res["worker_tab"], res["adopted"]),
                         ("block:tab", "window:9", True, True))
        self.assertEqual(looks, [1, 2])

    def test_reserved_and_duplicate_names_are_refused(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:one", "label": "one"},
                  {"block_id": "block:half", "label": "half"}]
        self.registry({"block:one": {"name": "one", "agent": "claude"}, "block:half": {"pid": 123}})
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks))})
        for name in ("board", "gallery", "ah01", "conductor"):
            with self.assertRaises(core.HostError):
                host.spawn(self.ctx(), name, "claude", launcher=LAUNCHER, dry=True)
        with self.assertRaises(core.HostError) as caught:
            host.spawn(self.ctx(), "one", "claude", launcher=LAUNCHER, dry=True)
        self.assertIn("already running as block:one", str(caught.exception))
        adopted = host.spawn(self.ctx(), "half", "claude", launcher=LAUNCHER, dry=True)
        self.assertEqual((adopted["block_id"], adopted["adopted"], adopted["prompt_sent"]),
                         ("block:half", True, False))

    def test_foreign_block_with_the_worker_name_is_never_adopted(self):
        # Somebody else's pane merely carries the label: no entry for it in this run's registry.
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:foreign", "label": "builder"}]
        self.registry({"block:one": {"name": "one", "agent": "claude"}})
        for dry in (True, False):
            host = self.host({("session", "inspect"): session(window(WINDOW, blocks, leaf(OWN, 0, 0, 1, 1)))})
            with self.assertRaises(core.HostError) as caught:
                host.spawn(self.ctx(), "builder", "claude", cwd="/work", launcher=LAUNCHER, dry=dry)
            self.assertIn("block:foreign", str(caught.exception))
            self.assertIn("not part of this run", str(caught.exception))
            self.assertEqual(self.fake.sent("split"), [], "no second block is created either")
        self.assertNotIn("block:foreign", core.registry_load(self.bus))

    def test_foreign_block_in_the_worker_tab_is_never_adopted(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}]
        self.registry({"block:t1": {"name": "t1", "agent": "claude", "worker_tab": True, "window_id": "window:2"}})
        tab = window("window:2", [{"block_id": "block:t1", "label": "t1"},
                                  {"block_id": "block:foreign", "label": "builder"}])
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks), tab)})
        with self.assertRaises(core.HostError) as caught:
            host.spawn(self.ctx(), "builder", "claude", launcher=LAUNCHER, dry=True)
        self.assertIn("not part of this run", str(caught.exception))

    def test_interrupted_start_is_resumed_only_with_the_run_record(self):
        # The worker launcher of the interrupted start reported its PID in this run's registry.
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:half", "label": "builder"}]
        self.registry({"block:half": {"pid": 4711}})
        host = self.host({("session", "inspect"): session(window(WINDOW, blocks))})
        res = host.spawn(self.ctx(), "builder", "claude", launcher=LAUNCHER)
        self.assertEqual((res["block_id"], res["adopted"], res["prompt_sent"]), ("block:half", True, False))
        self.assertEqual(self.fake.sent("split"), [])

    def test_no_memory_reaches_workers_and_successors(self):
        info = session(window(WINDOW, [{"block_id": OWN, "label": "ah01 · demo"}], leaf(OWN, 0, 0, 1, 1)))
        host = self.host({("session", "inspect"): info})
        self.rex_env["AH01_NO_MEMORY"] = "1"
        argv = host.spawn(self.ctx(), "builder", "claude", prompt="Build", dry=True)["host_argv"]
        self.assertLess(argv.index("--no-memory"), argv.index("Build"))
        del self.rex_env["AH01_NO_MEMORY"]
        runs.write_manifest(self.bus, {"memory_disabled": True})
        argv = host.successor(self.ctx(), "claude", "handover.md", LAUNCHER, dry=True)["host_argv"]
        self.assertIn("--no-memory", argv)

    def test_successor_dry_run(self):
        host = self.host()
        res = host.successor(self.ctx(), "claude", os.path.join(self.bus, "handover.md"), LAUNCHER,
                             model="opus", cwd="/work", dry=True)
        argv = res["host_argv"]
        self.assertTrue(res["dry_run"])
        self.assertEqual(argv[:6], ["rex", "split", "-s", SESSION, "-b", OWN])
        self.assertIn("--split=below", argv)
        self.assertIn("--focus=true", argv)
        self.assertEqual(argv[argv.index("--") + 1:],
                         [LAUNCHER, "--agent", "claude", "--model", "opus", "--bus", self.bus, "--handover",
                          os.path.join(self.bus, "handover.md")])

    def test_successor_without_block_id_is_an_error(self):
        host = self.host({("split",): {"block_ids": []}})
        with self.assertRaises(core.HostError):
            host.successor(self.ctx(), "claude", "/h.md", LAUNCHER, cwd="/work")

    def test_solo_split_passes_the_target_mode_and_memory_setting(self):
        runs.write_manifest(self.bus, {"mode": "solo", "memory_disabled": True})
        self.rex_env["AH01_SOLO"] = "1"
        host = self.host()
        for mode in ("solo", "team"):
            res = host.successor(dict(self.ctx(), mode=mode), "codex", "handover.md", LAUNCHER,
                                 model="custom", effort="high", dry=True)
            argv = res["host_argv"]
            self.assertIn("--focus=true", argv)
            self.assertIn("--split=below", argv)
            self.assertEqual(argv[argv.index("--") + 1:], [LAUNCHER, "--agent", "codex"]
                             + (["--solo"] if mode == "solo" else [])
                             + ["--model", "custom", "--effort", "high", "--no-memory",
                                "--bus", self.bus, "--handover", "handover.md"])


class PromptTest(HostCase):
    def test_prompt_is_one_paste_event_followed_by_enter(self):
        host = self.host({("api", "call", "block.event"): "{}", ("send-key",): "", ("capture",): ""})
        host.prompt(self.ctx(), "block:w1", "line one\nline two\n")
        self.assertEqual(len(self.fake.calls), 3)
        capture, paste, enter = self.fake.calls
        self.assertEqual(capture, ["rex", "capture", "-s", SESSION, "-b", "block:w1", "--trim"],
                         "the input field of the target is read before anything is pasted")
        self.assertEqual(paste[:6], ["rex", "api", "call", "-s", SESSION, "block.event"])
        payload = json.loads(paste[6])
        self.assertEqual(payload, {"block_id": "block:w1", "event": {
            "type": "paste", "payload": {"text": "line one\nline two"}}})
        self.assertEqual(enter, ["rex", "send-key", "-s", SESSION, "-b", "block:w1", "enter"])
        self.assertEqual(self.slept, [0.15])

    def test_send_keys_and_close(self):
        host = self.host({("send-key",): "", ("block", "close"): ""})
        host.send_keys(self.ctx(), "block:w1", ["esc", "y"])
        host.close(self.ctx(), "block:w1")
        self.assertEqual(self.fake.calls, [["rex", "send-key", "-s", SESSION, "-b", "block:w1", "esc", "y"],
                                           ["rex", "block", "close", "-s", SESSION, "block:w1"]])

    def test_label_and_window_name_report_failure_as_false(self):
        host = self.host({("api", "call", "session.set_block_label"): "{}",
                          ("window", "rename"): Completed("", returncode=1, stderr="nope")})
        self.assertTrue(host.label(self.ctx(), "block:w1", "builder"))
        self.assertFalse(host.window_name(self.ctx(), WINDOW, "topic"))

    def prompt_state(self, record, foreground, screen, text=""):
        host = self.host({("block", "call", "block:w1", "program_status"): {"records": [record] if record else []},
                          ("block", "call", "block:w1", "process"): {"foreground": foreground},
                          ("capture", "block:w1"): "\n".join(screen)})
        return host.prompt_state(self.ctx(), "block:w1", text)

    def test_prompt_state_of_an_idle_and_a_working_block(self):
        idle = self.prompt_state({"state": "idle", "updated_at": "2026-01-01T10:00:00Z"},
                                 {"pid": 7, "name": "claude"}, ["> "])
        self.assertEqual((idle["status"], idle["idle"], idle["working_visible"]), ("idle", True, False))
        busy = self.prompt_state({"state": "working", "owner": {"pid": os.getpid()}},
                                 {"pid": 7, "name": "claude"}, ["✻ Percolating… (3s · esc to interrupt)"])
        self.assertEqual((busy["status"], busy["idle"], busy["working_visible"]), ("working", False, True))

    def test_echo_of_the_sent_text_is_no_working_indicator(self):
        text = "please explain what esc to interrupt means"
        state = self.prompt_state(None, {"pid": 7, "name": "claude"}, ["> " + text], text)
        self.assertEqual((state["status"], state["working_visible"]), ("idle", False))

    def test_prompt_state_with_failed_query_is_error(self):
        host = self.host({("block", "call", "block:w1", "program_status"): Completed("", 1, "boom"),
                          ("block", "call", "block:w1", "process"): {"foreground": {"pid": 7, "name": "claude"}},
                          ("capture", "block:w1"): "> "})
        state = host.prompt_state(self.ctx(), "block:w1")
        self.assertEqual((state["status"], state["idle"]), ("error", False))
        self.assertIn("program_status: boom", state["error"])

    def test_handover_state_reports_unsent_input(self):
        screen = ["some answer", "> half written question", "  ? for shortcuts"]
        host = self.host({("block", "call", "block:old", "program_status"): {"records": [{"state": "idle"}]},
                          ("block", "call", "block:old", "process"): {"foreground": {"pid": 7, "name": "claude"}},
                          ("capture", "block:old"): "\n".join(screen)})
        state = host.handover_state(self.ctx(), "block:old")
        self.assertEqual(state["pending_input"], ["half written question"])
        self.assertIsNone(state["error"])
        self.fake.answers[("capture", "block:old")] = "▸ Thought for 11s, 152 tokens\nDone.\n> "
        state = host.handover_state(self.ctx(), "block:old")
        self.assertEqual(state["pending_input"], [])
        self.assertIsNone(state["error"])

    def test_handover_state_without_composer_is_an_error(self):
        host = self.host({("block", "call", "block:old", "program_status"): {"records": [{"state": "idle"}]},
                          ("block", "call", "block:old", "process"): {"foreground": {"pid": 7, "name": "claude"}},
                          ("capture", "block:old"): "just output"})
        state = host.handover_state(self.ctx(), "block:old")
        self.assertEqual(state["pending_input"], [])
        self.assertTrue(state["error"])


class TransitionTest(HostCase):
    def snap(self, status, state=None, updated_at=None, visible=False, owner=None, record=None, error=None):
        return {"status": status, "idle": status in ("idle", "done") and not visible, "state": state,
                "updated_at": updated_at, "working_visible": visible, "owner_pid": owner, "record": record,
                "error": error}

    def test_change_to_working_is_evidence(self):
        host = self.host()
        before = self.snap("idle", "idle", "2026-01-01T10:00:00Z")
        after = self.snap("working", "working", "2026-01-01T10:00:05Z")
        self.assertIn("working", host.prompt_transition(before, after))

    def test_new_working_indicator_is_evidence_even_with_an_old_working_record(self):
        host = self.host()
        before = self.snap("done", "working", "2026-01-01T10:00:00Z")
        self.assertIsNone(host.prompt_transition(before, self.snap("done", "working", "2026-01-01T10:00:05Z")))
        self.assertIn("working indicator",
                      host.prompt_transition(before, self.snap("working", "working", "2026-01-01T10:00:05Z", True)))

    def test_idle_never_proves_a_turn(self):
        host = self.host()
        before = self.snap("idle", "idle", "2026-01-01T10:00:00Z")
        self.assertIsNone(host.prompt_transition(before, self.snap("idle", "idle", "2026-01-01T10:00:09Z")))

    def test_fresh_done_counts_only_if_it_is_a_new_completion(self):
        host = self.host()
        before = self.snap("done", "done", "2026-01-01T10:00:00Z", owner=5, record=["a", "t", "m", "", None])
        repeated = self.snap("done", "done", "2026-01-01T10:00:05Z", owner=5, record=["a", "t", "m", "", None])
        new = self.snap("done", "done", "2026-01-01T10:00:05Z", owner=5, record=["b", "t", "m2", "", None])
        stale = self.snap("done", "done", "2026-01-01T10:00:00Z", owner=5, record=["b", "t", "m2", "", None])
        other = self.snap("done", "done", "2026-01-01T10:00:05Z", owner=6, record=["b", "t", "m2", "", None])
        self.assertIsNone(host.prompt_transition(before, repeated))
        self.assertIn("completion", host.prompt_transition(before, new))
        self.assertIsNone(host.prompt_transition(before, stale))
        self.assertIsNone(host.prompt_transition(before, other))

    def test_fresh_blocked_from_idle_is_a_question(self):
        host = self.host()
        before = self.snap("idle", "idle", "2026-01-01T10:00:00Z")
        self.assertIn("blocked", host.prompt_transition(before, self.snap("blocked", "blocked", "2026-01-01T10:00:05Z")))

    def test_error_and_unknown_prove_nothing(self):
        host = self.host()
        before = self.snap("idle", "idle", "2026-01-01T10:00:00Z")
        self.assertIsNone(host.prompt_transition(before, self.snap("error", "working", "x", error="boom")))
        self.assertIsNone(host.prompt_transition(before, self.snap("unknown", "working", "x")))


class ScreenTest(unittest.TestCase):
    def test_composer_input(self):
        self.assertIsNone(host_rex.composer_input(["plain output", "more output"]))
        self.assertEqual(host_rex.composer_input(["› Ask Codex to do anything", "  gpt-6 · 80% context left"]), [])
        self.assertEqual(host_rex.composer_input(["│ > hello world │", "  ? for shortcuts"]), ["hello world"])
        self.assertEqual(host_rex.composer_input(["> first line", "  second line", "─────────", "footer"]),
                         ["first line\n  second line"])
        self.assertIsNone(host_rex.composer_input(["› 1. Yes", "  2. No"]))

    def test_numbered_draft_in_a_framed_composer_is_input(self):
        # B7: a numbered draft in an unmistakable input frame is unsent text, not a menu option.
        frame = "─" * 40
        for screen, expected in (
                ([frame, "❯ 1. Bitte prüfen", frame, "  ? for shortcuts"], "1. Bitte prüfen"),
                ([frame, "❯ 2) Erst lesen", frame], "2) Erst lesen"),
                ([frame, "❯ 1. Do you want to deploy? Esc to cancel otherwise", frame],
                 "1. Do you want to deploy? Esc to cancel otherwise"),
                ([frame, "> 1. Bitte prüfen", "  2. Dann testen", frame], "1. Bitte prüfen\n  2. Dann testen"),
                # A multi-line draft may quote a menu hint or mention arrow keys: only a hint line by
                # position and form marks a menu, so this text stays protected.
                ([frame, "❯ 1. Bitte prüfen", "  2. Bitte „Esc to cancel“ übersetzen", frame],
                 "1. Bitte prüfen\n  2. Bitte „Esc to cancel“ übersetzen"),
                ([frame, "❯ 1. Bitte prüfen", "  2. Support arrow keys in the menu", frame],
                 "1. Bitte prüfen\n  2. Support arrow keys in the menu"),
                ([frame, "❯ 1. Bitte prüfen", "  2. Enter to select ergänzen", "  3. Dann testen", frame],
                 "1. Bitte prüfen\n  2. Enter to select ergänzen\n  3. Dann testen"),
                ([frame, "❯ 1. Bitte prüfen", "  2. Dann testen", frame, "esc to cancel  Gemini 3 Pro"],
                 "1. Bitte prüfen\n  2. Dann testen"),
                (["╭" + frame + "╮", "│ ❯ 1. Bitte prüfen │", "╰" + frame + "╯"], "1. Bitte prüfen")):
            with self.subTest(screen=screen):
                self.assertEqual(host_rex.composer_text(screen), expected)
                host = host_rex.RexHost(env={}, run=lambda *args, **kwargs: None)
                host.read = lambda ctx, block, lines, screen=screen: screen
                with self.assertRaises(host_rex.ComposerBusyError):
                    host.check_composer_free({"session_id": "s"}, "block:1")

    def test_real_selection_menus_stay_menus(self):
        frame = "─" * 40
        for screen in (
                ["› 1. Yes", "  2. No"],
                [frame, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", frame],
                [frame, "   1. Yes", " ❯ 2. No", frame],
                [frame, " ❯ 1. Option A", "   2. Option B", frame, "Enter to select · ↑/↓ to navigate · Esc to cancel"],
                [frame, " ❯ 1. Option A", "   2. Option B", "Enter to select · ↑/↓ to navigate · Esc to cancel", frame],
                [frame, " ❯ 1. Option A", "   2. Option B", frame, "", "Press enter to confirm or esc to cancel"],
                [frame, " ❯ 1. Option A", "   2. Option B", frame, "Enter to select · Tab/Arrow keys to navigate · Esc to cancel"],
                [frame, " ❯ 1. Option A", "   2. Option B", frame, "↑↓ arrow keys to navigate · Tab to amend · Esc to cancel"],
                [" ❯ 1. Yes", "   2. Yes, and don't ask again", "   3. No (esc)"],
                [frame, "❯ 1. Yes"]):
            with self.subTest(screen=screen):
                self.assertIsNone(host_rex.composer_input(screen))
        # A menu above an empty composer does not hide that composer.
        self.assertEqual(host_rex.composer_input(["❯ 1. Yes", "  2. No", frame, "> ", frame]), [])

    def test_unframed_codex_empty_composer_with_footer(self):
        screen = [
            "› Ask Codex to do anything",
            "",
            "  GPT-6.3-Astra xhigh · ~/workspace · Ready",
            "  ← for agents · ? for shortcuts                                    ⚠ 1 warning · f2 to view",
        ]
        for preceding in ([], ["▸ Worked for 47s • 11:08", ""]):
            with self.subTest(preceding=preceding):
                self.assertEqual(host_rex.composer_input(preceding + screen), [])

    def test_unframed_codex_pending_input_with_footer(self):
        screen = [
            "› bitte noch prüfen",
            "",
            "  GPT-6.3-Astra xhigh · ~/workspace · Ready",
            "  ← for agents · ? for shortcuts",
        ]
        self.assertEqual(host_rex.composer_input(screen), ["bitte noch prüfen"])

    def test_unframed_codex_empty_composer_with_one_footer_line(self):
        for footer in ("← for agents · ? for shortcuts", "o3 high · ~/workspace", "codex-mini · ~/workspace"):
            with self.subTest(footer=footer):
                self.assertEqual(host_rex.composer_input(["› Ask Codex to do anything", "", "  " + footer]), [])

    def test_unframed_composer_keeps_multiline_input(self):
        for first, second in (
            ("Ask Codex to do anything", "noch mehr text"),
            ("Hinweis:", "Claude hat gestern geantwortet"),
            ("Hinweis:", "o3 high ist ein Modell"),
            ("Hinweis:", "codex-mini ist ein Modell"),
        ):
            with self.subTest(second=second):
                screen = ["› " + first, "  " + second]
                self.assertEqual(host_rex.composer_input(screen), [first + "\n  " + second])

    def test_codex_completed_snapshot(self):
        # Codex 0.177 Solo handover, from the work summary through the composer (run path omitted).
        screen = """▸ Worked for 25s • 19:12

✔ You approved codex to run cat brief.md ...
  {board,decisions}.md; git s... this time

✔ You approved codex to run python3 - <<'PY' ... this time

• Die Solo-Übergabe hält Projektstand, Testergebnis und die offene Aufgabe fest.
  ah01 --successor hat den Solo-Nachfolger erfolgreich gestartet.

────────────────────────────────────────────────────────────────────────────────
› Ask Codex to do anything
────────────────────────────────────────────────────────────────────────────────""".splitlines()
        self.assertEqual(host_rex.composer_input(screen), [])
        message = "▸ bitte noch README prüfen"
        screen.insert(-3, message)
        self.assertEqual(host_rex.composer_input(screen), ["\n".join(screen[-4:-2])])

    def test_codex_work_summary_requires_duration_and_respects_queue_markers(self):
        for summary in ("▸ Worked for 1m 12s", "▸ Worked for 1h 2m 3s • 19:12"):
            self.assertEqual(host_rex.composer_input([summary, "› "]), [])
        for message in ("▸ Worked for me", "▸ Worked for 25s yesterday", "▸ Worked for 25s • queued",
                        "▸ Worked for 25s (alt+m to send immediately)", "▸ Ran tests", "▸ Explored options"):
            self.assertEqual(host_rex.composer_input([message, "› "]), [message])

    def test_queue_footer_after_composer(self):
        hint = "Press up to edit queued messages"
        message = "▸ next prompt"
        screen = ["output"] * 13 + [hint + " (old)"] + ["output"] * 12 + [message, "> ", hint]
        self.assertEqual(host_rex.composer_input(screen), [message + "\n" + hint])

    def test_completed_output_above_an_empty_composer(self):
        for summary in ("▸ Thought for 11s, 152 tokens", "▸ Thought for 2m 3s (152 tokens)", "▸ Thought for 1.5s"):
            with self.subTest(summary=summary):
                self.assertEqual(host_rex.composer_input([summary, "", "Done.", "> "]), [])
        self.assertEqual(host_rex.composer_input(["▸ Thought for 11s, 152 tokens", "> "]), [])
        for message in ("▸ First line", "▸ Fix it (alt+m to send immediately)", "pending message",
                        "queued: later", "eingereiht", "Warteschlange"):
            with self.subTest(message=message):
                pending = host_rex.composer_input([message, "second line", "> "])
                self.assertIn(message, pending[0])
                self.assertIn("second line", pending[0])

    def test_queue_preserves_paragraphs_with_and_without_footer(self):
        message = ["▸ First paragraph", "", "Second paragraph"]
        for footer in ([], ["Press up to edit queued messages"]):
            with self.subTest(footer=footer):
                self.assertEqual(host_rex.composer_input(message + ["> "] + footer), ["\n".join(message + footer)])

    def test_composer_input_includes_a_visible_queue(self):
        pending = host_rex.composer_input(["▸ queued: do the other thing", "> ", "Press up to edit queued messages"])
        self.assertEqual(len(pending), 1)
        self.assertIn("queued: do the other thing", pending[0])

    AGY_FRAME = "─" * 80
    AGY_FOOTER = "? for shortcuts                                    auto · Gemini 4 Neon · xhigh"
    AGY_MODES = (
        "Auto mode: edits & safe commands auto-approved (shift+tab to cycle)",
        "Plan mode: research & plan only (shift+tab to cycle)",
        "Accept-edits mode: file edits auto-approved (shift+tab to cycle)",
        "Best-of-N mode: parallel arms, /model to pick models (shift+tab to cycle)",
    )

    def agy_screen(self, *input_lines):
        first, rest = (input_lines[0], list(input_lines[1:])) if input_lines else ("", [])
        return ["Done.", self.AGY_FRAME, "> " + first] + rest + [self.AGY_FRAME, self.AGY_FOOTER]

    def test_agy_mode_placeholders_are_an_empty_composer(self):
        for placeholder in self.AGY_MODES:
            with self.subTest(placeholder=placeholder):
                self.assertEqual(host_rex.composer_input(self.agy_screen(placeholder)), [])
        for old in ("Ask Codex to do anything", "Type your message", "Type your message...", "Try \"fix lint errors\""):
            with self.subTest(old=old):
                self.assertEqual(host_rex.composer_input(self.agy_screen(old)), [])
        self.assertEqual(host_rex.composer_input(self.agy_screen("Review mode: read only, no edits (shift+tab to cycle)")), [])
        self.assertEqual(host_rex.composer_input(["│ > " + self.AGY_MODES[1] + " │", "  " + self.AGY_FOOTER]), [])

    def test_agy_mode_placeholder_wrapped_in_a_narrow_terminal(self):
        wrapped = (
            ["Auto mode: edits & safe commands auto-approved", "(shift+tab to cycle)"],
            ["Auto mode: edits & safe commands auto-approved (", "shift+tab to cycle)"],
            ["Auto mode: edits & safe commands auto-approved (shift+tab", "to cycle)"],
            ["Auto mode: edits & safe commands auto-appr", "oved (shift+tab to cycle)"],
            ["Auto mode: edits & safe commands auto-approved (shift+tab to", "cycle)"],
            ["Auto mode: edits &", "safe commands auto-", "approved (shift+tab", "to cycle)"],
            ["Plan mode: research & plan only (", "shift+tab to cycle)"],
            ["Best-of-N mode: parallel arms, /model to pick", "models (", "shift+tab to cycle)"],
            ["Accept-edits mode: file edits auto-appro", "ved (shift+", "tab to cycle)"],
            ["Auto mode: edits & safe commands auto-approved (", "  shift+tab to cycle)"],
            ["Auto mode: edits & safe commands auto-approved (", "shift+tab to cycle)  "],
        )
        for lines in wrapped:
            with self.subTest(lines=lines):
                self.assertEqual(host_rex.composer_input(self.agy_screen(*lines)), [])
                self.assertEqual(host_rex.composer_input(self.agy_screen(*lines)[:-1] + ["│ " + self.AGY_FOOTER]), [])

    def test_agy_mode_placeholder_cut_off_on_the_right(self):
        for cut in ("Auto mode: edits & safe commands auto-approved (shift+tab to cy…",
                    "Auto mode: edits & safe commands auto-appr...",
                    "Auto mode: edits & safe co…", "Plan mode: research & plan only (shi...",
                    "Best-of-N mode: parallel arms, /model to p…", "Accept-edits mode: file ed…"):
            with self.subTest(cut=cut):
                self.assertEqual(host_rex.composer_input(self.agy_screen(cut)), [])
        self.assertEqual(host_rex.composer_input(self.agy_screen("Auto mode: edits & safe commands auto-approved",
                                                                 "(shift+tab to cy…")), [])

    def test_agy_generic_mode_placeholder(self):
        for placeholder in ("Review mode: read only, no edits (shift+tab to cycle)",
                            "Ask-first mode: confirm every step (shift+tab to cycle)"):
            with self.subTest(placeholder=placeholder):
                self.assertEqual(host_rex.composer_input(self.agy_screen(placeholder)), [])
                self.assertEqual(host_rex.composer_input(self.agy_screen(placeholder[:30], placeholder[30:])), [])

    def test_agy_placeholder_keeps_the_visible_queue(self):
        queue = ["▸ queued: do the other thing", "Press up to edit queued messages"]
        for lines in (self.AGY_MODES[0:1], ["Auto mode: edits & safe commands auto-approved (", "shift+tab to cycle)"]):
            with self.subTest(lines=lines):
                screen = [queue[0], self.AGY_FRAME, "> " + lines[0]] + list(lines[1:]) + [self.AGY_FRAME, queue[1],
                                                                                          self.AGY_FOOTER]
                pending = host_rex.composer_input(screen)
                self.assertEqual(len(pending), 1)
                self.assertIn("queued: do the other thing", pending[0])
                self.assertIn("Press up to edit queued messages", pending[0])
                self.assertNotIn("Auto mode", pending[0])

    def test_agy_placeholder_lookalikes_stay_unsent_input(self):
        for real in (["Auto mode: bitte prüfen"], ["Auto mode: bitte fixen"], ["Plan mode?"], ["Plan mode"], ["Auto"],
                     ["Auto mode:"], ["Auto mode: ..."], ["Auto mode: …"], ["Auto mode: edits..."],
                     ["Auto mode: edits &…"], ["Ask Codex to do anything about this bug"],
                     ["Type your message here"], ["Auto mode: edits & safe commands auto-approved"],
                     ["Auto mode: edits & safe commands auto-approved (shift+tab)"],
                     ["Auto mode: edits & safe commands auto-approved (shift+tab to cycle) please"],
                     ["please Auto mode: edits & safe commands auto-approved (shift+tab to cycle)"],
                     ["auto mode: edits & safe commands auto-approved (shift+tab to cycle)"],
                     ["Plan mode: research & plan only (shift+tab to cycle)", "noch was"],
                     ["Auto mode: edits & safe commands auto-approved (shift+tab to cycle)", "noch was"],
                     ["Auto mode: edits & safe commands auto-approved (", "shift+tab to cycle)", "noch was"],
                     ["Auto mode: edits & safe commands auto-approved (shift+tab to cycle)", "",
                      "Second paragraph"],
                     ["Auto mode: edits & safe commands auto-approved (", "shift+tab to cycle) und mehr"],
                     ["Fix the thing", "(shift+tab to cycle)"],
                     ["Fix the bug mode: edits & safe commands auto-approved (shift+tab to cycle)"]):
            with self.subTest(real=real):
                pending = host_rex.composer_input(self.agy_screen(*real))
                self.assertEqual(len(pending), 1)
                self.assertIn(real[0].strip(), pending[0])
                if len(real) > 1:
                    self.assertIn(real[-1].strip(), pending[0])
        # A real footer with shift+tab still ends the input, as before.
        self.assertEqual(host_rex.composer_input(["> hello", "  shift+tab to cycle", "x"]), ["hello"])
        # Unclear after an open "(": rather keep the lines as input than lose text.
        self.assertIn("hello (", host_rex.composer_input(["> hello (", "  shift+tab to cycle", "x"])[0])

    def test_agy_framed_draft_keeps_every_line(self):
        shift = ["> " + self.AGY_MODES[0], "  shift+tab funktioniert bei mir nicht"]
        quote = ["> Bitte prüfe diese Anzeige:", "> " + self.AGY_MODES[0]]
        for lines, expected in ((shift, [self.AGY_MODES[0] + "\n  shift+tab funktioniert bei mir nicht"]),
                                (quote, ["Bitte prüfe diese Anzeige:\n> " + self.AGY_MODES[0]])):
            screen = ["Done.", self.AGY_FRAME] + lines + [self.AGY_FRAME, self.AGY_FOOTER]
            with self.subTest(lines=lines):
                self.assertEqual(host_rex.composer_input(screen), expected)
                boxed = ["Done.", "╭" + "─" * 40 + "╮"] + ["│ " + line + " │" for line in lines] + ["╰" + "─" * 40 + "╯"]
                self.assertEqual(len(host_rex.composer_input(boxed)), 1)
        # Older prompts in the scrollback never join the current composer.
        old = ["> alte Frage", "Antwort", self.AGY_FRAME, "> neue Eingabe", self.AGY_FRAME, self.AGY_FOOTER]
        self.assertEqual(host_rex.composer_input(old), ["neue Eingabe"])
        old = ["> alte Frage", "Antwort", self.AGY_FRAME, "> " + self.AGY_MODES[1], self.AGY_FRAME, self.AGY_FOOTER]
        self.assertEqual(host_rex.composer_input(old), [])
        self.assertEqual(host_rex.composer_input(["> alte Frage", "Antwort", "> "]), [])
        self.assertEqual(host_rex.composer_input(["> alte Frage", self.AGY_FRAME, "Antwort", self.AGY_FRAME, "> ",
                                                  self.AGY_FRAME]), [])

    def test_agy_hint_wrapped_over_several_lines_or_cut_off(self):
        auto = self.AGY_MODES[0]
        head = auto[:auto.index("shift")]
        for lines in ([head, "shift+tab to", "cycle)"], [head, "shift+tab to cy…"], [head, "shift+tab to cy..."],
                      [head, "shift+tab", "to cycle)"], [head, "shift+", "tab to cycle)"], [head, "shi…"]):
            with self.subTest(lines=lines):
                self.assertEqual(host_rex.composer_input(self.agy_screen(*lines)), [])
                unframed = ["Done.", "> " + lines[0]] + ["  " + line for line in lines[1:]] + [self.AGY_FOOTER]
                self.assertEqual(host_rex.composer_input(unframed), [])
        self.assertEqual(len(host_rex.composer_input(self.agy_screen(head, "shift+tab to", "cycle) mehr"))), 1)

    def test_agy_footer_of_a_name_without_digit_is_no_input(self):
        # Gemini Helium has no digit after "Gemini": its bare footer must still end the input field.
        for footer in ("Gemini Helium · high", "auto · Gemini Helium · high", "auto · Gemini 4 Neon · xhigh",
                       "Gemini Helium (high)", "  Gemini Helium · xhigh  "):
            with self.subTest(footer=footer):
                self.assertEqual(host_rex.composer_input(["Done.", "> hallo", footer]), ["hallo"])
                self.assertEqual(host_rex.composer_input(["Done.", "> hallo", "  " + footer]), ["hallo"])
        # Normal user text that merely starts with "Gemini" stays part of the input.
        for text in ("Gemini Helium testen", "Gemini sagt etwas", "Gemini Helium · ist ein Modell",
                     "Gemini Helium high"):
            with self.subTest(text=text):
                self.assertEqual(host_rex.composer_input(["Done.", "> hallo", text]), ["hallo\n" + text])

    def test_agy_wrap_never_changes_blanks_within_a_line(self):
        for placeholder in (["Review mo", "de: read only (shift+tab to cycle)"],
                            ["Review mode: read only (shift+tab to cy", "cle)"],
                            ["Ask Codex to do", "anything"], ["Ask Codex to d", "o anything"], ["Type your", "message"],
                            ["Type your mess", "age..."], ["Ask Codex to do anythin…"], ["Ask Codex to do", "anythin…"],
                            ["Try \"fix lint", "errors\""]):
            with self.subTest(placeholder=placeholder):
                self.assertEqual(host_rex.composer_input(self.agy_screen(*placeholder)), [])
        for real in (["Review mode: bitte prüfe (shift+tabto cycle)"],
                     ["Review mode: bitte prüfe (shift+tab to  cycle)"],
                     ["Review mode: bitte prüfe (shift+tab to cycle)x"],
                     ["Review mo", "de: bitte prüfe (shift+tabto cycle)"],
                     ["Reviewmode: read only (shift+tab to cycle)"],
                     ["Review mode:read only (shift+tab to cycle)"],
                     ["Ask Codex to do", "anything else"], ["Ask Codex to do anythin…x"], ["Ask Codex to…"],
                     ["Ask  Codex to do anything"]):
            with self.subTest(real=real):
                self.assertEqual(len(host_rex.composer_input(self.agy_screen(*real))), 1)

    def test_working_indicators(self):
        self.assertTrue(host_rex.tail_working(["• Working (14s • esc to interrupt)"]))
        self.assertFalse(host_rex.tail_working(["> "]))
        # Pi's working line: a rule with a Braille spinner, without "(" after the word.
        for line in ("── ⠋ Working ────", "━━ ⠼  Working ━━", "─⠏ Working"):
            self.assertTrue(host_rex.tail_working(["", line, "> "]), line)
        for line in ("Working", "── Working ────", "── ⠋ Workingman", "⠋ Working"):
            self.assertFalse(host_rex.tail_working([line]), line)
        self.assertTrue(host_rex.working_visible(["esc to cancel  Gemini 3"]))
        self.assertFalse(host_rex.working_visible(["Enter to confirm · esc to cancel"]))
        self.assertTrue(host_rex.codex_idle(["• Done.", "› Ask Codex to do anything"]))
        self.assertFalse(host_rex.codex_idle(["Do you want to run this?", "› 1. Yes", "  2. No"]))

    def test_ratios(self):
        self.assertEqual(host_rex.ratio_cli(0.35), "35")
        self.assertEqual(host_rex.ratio_cli(0.0), "1")
        self.assertEqual(host_rex.ratio_cli(1.5), "99")
        self.assertEqual(host_rex.ratio_api("below", 0.25), 0.75)
        self.assertEqual(host_rex.ratio_api("right", 0.35), 0.65)
        self.assertEqual(host_rex.ratio_api("above", 0.25), 0.25)
        self.assertEqual(host_rex.ratio_api("left", 1.0), 0.99)

    def test_rex_argv_puts_options_before_the_separator(self):
        self.assertEqual(host_rex.rex_argv(["split", "-b", "x"], ["ah01", "--worker", "w"], json_output=True),
                         ["rex", "split", "-b", "x", "--json", "--", "ah01", "--worker", "w"])
        self.assertEqual(host_rex.rex_argv(["whoami"]), ["rex", "whoami"])

    def test_collect_layout_rects(self):
        layout = {"split": {"before": leaf("a", 0, 0, 0.65, 1),
                            "after": {"split": {"before": leaf("b", 0.65, 0, 0.35, 0.25),
                                                "after": leaf("c", 0.65, 0.25, 0.35, 0.75)}}}}
        rects = host_rex.collect_layout_rects(layout)
        self.assertEqual(set(rects), {"a", "b", "c"})
        self.assertEqual(rects["c"], {"x": 0.65, "y": 0.25, "w": 0.35, "h": 0.75})

    def test_pid_alive(self):
        self.assertTrue(host_rex.pid_alive(os.getpid()))
        self.assertFalse(host_rex.pid_alive(dead_pid()))


class StatusTest(HostCase):
    def test_team_successor_drops_solo_label_and_resumes_worker_poll(self):
        self.rex_env["AH01_SOLO"] = "1"
        runs.write_manifest(self.bus, {"mode": "team", "conductor_block_id": OWN})
        self.write(os.path.join(self.bus, "board.md"), "# Release\n")
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(), popen=self.no_stream)
        host.start_environment(dict(self.ctx(), mode="team"), LAUNCHER, "")
        status = RexStatus(host)
        self.addCleanup(status.close)
        status.sync_once()
        self.assertNotIn("Solo", status.last_label)
        self.assertIn("builder", status.last_label)
        self.assertNotIn("AH01_SOLO", self.rex_env)
        self.assertEqual(self.rex_env["AH01_CONDUCTOR"], "1")

    def test_solo_label_and_context_without_worker_poll(self):
        runs.write_manifest(self.bus, {"mode": "solo", "conductor_block_id": OWN})
        self.write(os.path.join(self.bus, "board.md"), "# Release\n")
        runs.write_ctx(self.bus, runs.ctx_key("solo", "", OWN),
                       runs.ctx_entry("claude", "solo", "", OWN, "s1", used=250, limit=1000))
        status = RexStatus(self.host(self.answers(), popen=self.no_stream))
        status.sync_once()
        self.assertEqual(status.last_label, "ah01 · Solo · Release · 25%")
        self.assertTrue(core.is_conductor_label(status.last_label))
        self.assertFalse(any("block:w1" in call for call in self.fake.calls))

    def test_topic_from_board_heading(self):
        self.write(os.path.join(self.bus, "board.md"), "# Board\n\n## ah01 · Release 2.0\n- [ ] ship it\n")
        self.assertEqual(RexStatus.topic(self.bus), "Release 2.0")

    def test_brief_alias_precedes_board_item_and_shares_heading_rules_with_index(self):
        self.write(os.path.join(self.bus, "offen.md"), "# Board:\n## ah01 · Today\n## Board: Heute\n- [ ] Ship\n")
        self.write(os.path.join(self.bus, "steckbrief.md"), "# Brief: Notes\n## STECKBRIEF : ah01 · Release\n")
        self.assertEqual(runs.topic_of(self.bus), "Release")
        self.assertEqual(RexStatus.topic(self.bus), "Release")

    def test_topic_from_first_item_when_headings_are_generic(self):
        self.write(os.path.join(self.bus, "board.md"), "# Board\n- [x] [builder] Fix the login\n")
        self.assertEqual(RexStatus.topic(self.bus), "Fix the login")

    def test_topic_reads_the_german_board_file_and_falls_back_to_the_directory(self):
        os.chdir(self.tmp)
        runs.write_template(self.bus, {"date": "2026-01-01", "previous_run": None, "text": "# Previous topic\n"})
        self.assertEqual(RexStatus.topic(self.bus), os.path.basename(os.path.realpath(self.tmp)))
        self.assertEqual(host_rex.conductor_topic(self.bus, "Shell", "current-folder"), "current-folder")
        self.write(os.path.join(self.bus, "offen.md"), "# Umzug Mailserver\n")
        self.assertEqual(RexStatus.topic(self.bus), "Umzug Mailserver")

    def answers(self):
        blocks = [{"block_id": OWN, "label": "ah01 · demo"}, {"block_id": "block:w1", "label": "builder"}]
        pid = os.getpid()
        return {
            ("session", "inspect"): session(window(WINDOW, blocks)),
            ("block", "call", "block:w1", "program_status"): {"records": [
                {"state": "working", "app": "claude", "owner": {"pid": pid}}]},
            ("block", "call", "block:w1", "process"): {"foreground": {"pid": pid, "name": "claude"}},
            ("api", "call", "session.set_block_label"): "{}",
            ("window", "rename"): "",
        }

    @staticmethod
    def no_stream(*args, **kwargs):
        raise OSError("rex events not available")

    def test_a_working_worker_in_the_snapshot_counts_as_work_and_an_idle_one_does_not(self):
        runs.write_manifest(self.bus, runs.new_manifest("20260101-1200-demo-abcd", "demo", "demo", None,
                                                        self.ctx(), self.tmp, "claude", 1.0))
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        activity = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)
        answers = self.answers()
        answers[("block", "call", "block:w1", "program_status")] = {"records": [
            {"state": "idle", "app": "claude", "owner": {"pid": os.getpid()}}]}
        host = self.host(answers, popen=self.no_stream)
        collector = RexCollector(host, host.context())
        collector.tick()
        self.assertEqual([w["agent_status"] for w in collector.workers()], ["idle"])
        self.assertFalse(os.path.exists(activity))
        host = self.host(self.answers(), popen=self.no_stream)
        collector = RexCollector(host, host.context())
        collector.tick()
        self.assertEqual([w["agent_status"] for w in collector.workers()], ["working"])
        with open(activity, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["last_ts"], self.clock[0])

    def test_an_agent_in_the_same_tab_that_is_no_worker_of_the_run_never_counts(self):
        # Codex' counter-check: an unregistered claude pane at work in the tab, two snapshots 60 s apart.
        runs.write_manifest(self.bus, runs.new_manifest("20260101-1200-demo-abcd", "demo", "demo", None,
                                                        self.ctx(), self.tmp, "claude", 1.0))
        self.registry({})
        activity = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)
        host = self.host(self.answers(), popen=self.no_stream)
        collector = RexCollector(host, host.context())
        collector.tick()
        workers = collector.workers()
        self.assertEqual([(w["agent_status"], w["registered"]) for w in workers], [("working", False)])
        for later in (60, 120):
            collector._store(self.clock[0] + later, workers, None)
        self.assertFalse(os.path.exists(activity))
        foreign = dict(workers[0], registered=True, is_foreign=True)
        collector._store(self.clock[0] + 180, [foreign], None)
        self.assertFalse(os.path.exists(activity))
        os.environ["AH01_ISOLATED"] = "1"
        collector._store(self.clock[0] + 240, [dict(workers[0], registered=True)], None)
        self.assertFalse(os.path.exists(activity))
        del os.environ["AH01_ISOLATED"]
        collector._store(self.clock[0] + 300, [dict(workers[0], registered=True)], None)
        self.assertTrue(os.path.exists(activity))

    def working_collector(self):
        """A collector over a registered worker that the real evaluator classifies as working."""
        runs.write_manifest(self.bus, runs.new_manifest("20260101-1200-demo-abcd", "demo", "demo", None,
                                                        self.ctx(), self.tmp, "claude", 1.0))
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(), popen=self.no_stream)
        collector = RexCollector(host, host.context())
        collector.tick()
        workers = collector.workers()
        self.assertEqual([(w["agent_status"], w["registered"]) for w in workers], [("working", True)])
        return collector, workers

    def active_seconds(self):
        with open(runs.runtime_path(self.bus, runs.ACTIVITY_FILE), encoding="utf-8") as handle:
            return json.load(handle)["active_seconds"]

    def test_every_working_snapshot_is_written_and_an_idle_one_is_not(self):
        collector, workers = self.working_collector()
        start = 1_900_000_000.0
        for at in (0, 1.5, 3):
            collector._store(start + at, workers, None)
        before = os.stat(runs.runtime_path(self.bus, runs.ACTIVITY_FILE)).st_mtime_ns
        collector._store(start + 4.5, [dict(workers[0], agent_status="idle")], None)
        self.assertEqual(os.stat(runs.runtime_path(self.bus, runs.ACTIVITY_FILE)).st_mtime_ns, before)
        with open(runs.runtime_path(self.bus, runs.ACTIVITY_FILE), encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertEqual((stored["active_seconds"], stored["last_ts"]), (3.0, start + 3))

    # Codex' three counter-checks at the five-minute border: work seen at 0, 14 and 305 seconds (gaps of 14 and
    # 291 seconds) are 305 active seconds, whichever source reports the last moment.
    START = 1_900_000_000.0

    def test_border_the_same_collector_at_0_14_and_305(self):
        collector, workers = self.working_collector()
        for at in (0, 14, 305):
            collector._store(self.START + at, workers, None)
        self.assertEqual(self.active_seconds(), 305.0)

    def test_border_the_collector_closes_after_14_and_a_single_sign_comes_at_305(self):
        collector, workers = self.working_collector()
        for at in (0, 14):
            collector._store(self.START + at, workers, None)
        collector.close()
        self.assertTrue(runs.record_activity(self.bus, self.START + 305))
        self.assertEqual(self.active_seconds(), 305.0)

    def test_border_a_single_sign_at_305_comes_before_the_running_collector(self):
        collector, workers = self.working_collector()
        for at in (0, 14):
            collector._store(self.START + at, workers, None)
        self.assertTrue(runs.record_activity(self.bus, self.START + 305))
        collector._store(self.START + 305, workers, None)                       # the same moment: nothing twice
        self.assertEqual(self.active_seconds(), 305.0)
        collector._store(self.START + 320, workers, None)
        self.assertEqual(self.active_seconds(), 320.0)

    def test_collector_polls_without_stream_and_writes_the_snapshot(self):
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(), popen=self.no_stream)
        ctx = host.context()
        collector = RexCollector(host, ctx)
        collector.tick()
        self.assertFalse(collector.stream_running())
        self.assertIsNone(collector.error())
        self.assertEqual([(w["name"], w["agent_status"]) for w in collector.workers()], [("builder", "working")])
        self.assertIn("context_status", collector.workers()[0])
        snapshot = core.runtime(self.bus, host_rex.SNAPSHOT_NAME)
        with open(snapshot, encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertEqual((stored["session_id"], stored["window_id"], stored["block_id"], stored["stream"]),
                         (SESSION, WINDOW, OWN, False))
        self.assertEqual([w["name"] for w in host.collector_state(ctx)], ["builder"])

        calls = len(self.fake.calls)
        self.assertEqual([w["name"] for w in host.observe(ctx)], ["builder"])
        self.assertEqual(len(self.fake.calls), calls)  # the fresh snapshot answers, no rex call
        host.env["AH01_WATCH_DIRECT"] = "1"
        host.observe(ctx)
        self.assertGreater(len(self.fake.calls), calls)
        del host.env["AH01_WATCH_DIRECT"]

        self.assertIsNone(host.collector_state(dict(ctx, window_id="window:9")))
        self.clock[0] += host_rex.SNAPSHOT_FRESH_S + 1
        self.assertIsNone(host.collector_state(ctx))
        collector.close()
        self.assertFalse(os.path.exists(snapshot))
        collector.tick()  # closed: nothing happens any more
        self.assertFalse(os.path.exists(snapshot))

    def test_status_event_updates_a_block_without_a_new_query(self):
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(), popen=self.no_stream)
        collector = RexCollector(host, host.context())
        collector.tick()
        queries = len(self.fake.sent("block", "call", "block:w1", "program_status"))
        collector._event({"type": "session_event", "payload": {"event": {"type": "block_event", "payload": {
            "block_id": "block:w1", "name": "program_status_changed",
            "payload": {"record": {"state": "done", "app": "claude"}}}}}})
        self.clock[0] += 1.0
        collector.tick()
        self.assertEqual(collector.workers()[0]["agent_status"], "done")
        self.assertEqual(len(self.fake.sent("block", "call", "block:w1", "program_status")), queries)
        collector._event({"type": "session_event", "payload": {"event": {"type": "block_event", "payload": {
            "block_id": "block:w1", "name": "process_changed", "payload": {}}}}})
        processes = len(self.fake.sent("block", "call", "block:w1", "process"))
        self.clock[0] += 1.0
        collector.tick()
        self.assertEqual(len(self.fake.sent("block", "call", "block:w1", "process")), processes + 1)
        collector.close()

    def test_event_stream_follows_the_conductor_into_another_session(self):
        class Stream:
            """A running `rex events` child that ends when it is signalled."""
            pid = 2 ** 30  # no such process: nothing real is ever signalled

            def __init__(self, argv, **kwargs):
                self.argv, self.returncode, self.stdout = argv, None, open(os.devnull, encoding="utf-8")
                started.append(self)

            def poll(self):
                return self.returncode

            def send_signal(self, sig):
                self.returncode = -sig

            kill = terminate = lambda self: self.send_signal(9)

            def wait(self, timeout=None):
                return self.returncode

        started = []
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        host = self.host(self.answers(), popen=Stream)
        ctx = host.context()
        collector = RexCollector(host, ctx)
        collector.tick()
        self.assertEqual([stream.argv[-3:] for stream in started], [["-s", SESSION, "--json"]])
        self.clock[0] += 1.0
        collector.tick()
        self.assertEqual(len(started), 1, "the running stream is kept while the session is the same")
        ctx["session_id"] = "sess-2"  # what RexHost.relocate does after the tab moved
        self.clock[0] += 1.0
        collector.tick()
        self.assertEqual([stream.argv[-3:] for stream in started], [["-s", SESSION, "--json"], ["-s", "sess-2", "--json"]])
        self.assertIsNotNone(started[0].returncode, "the subscription to the old session is ended")
        self.assertIsNone(started[1].returncode)
        collector.close()
        self.assertIsNotNone(started[1].returncode)

    def test_session_failure_is_an_error_state_never_an_empty_list(self):
        host = self.host({("session", "inspect"): Completed("", returncode=1, stderr="server gone"),
                          ("whoami",): Completed("", returncode=1, stderr="server gone")},
                         popen=self.no_stream)
        ctx = host.context()
        collector = RexCollector(host, ctx)
        collector.tick()
        self.assertIsNone(collector.workers())
        self.assertIn("server gone", collector.error())
        self.assertIsNone(host.collector_state(ctx))
        collector.close()

    def test_status_sets_label_and_window_name(self):
        self.registry({"block:w1": {"name": "builder", "agent": "claude"}})
        self.write(os.path.join(self.bus, "board.md"), "# Release 2.0\n")
        host = self.host(self.answers(), popen=self.no_stream)
        self.assertIsNone(host.status_sync(True))
        status = host.status_sync(False)
        status.sync_once()
        labels = self.fake.sent("api", "call", "session.set_block_label")
        self.assertEqual(len(labels), 1)
        self.assertEqual(json.loads(labels[0][-1]), {"block_id": OWN, "label": "ah01 · Release 2.0 · ●builder"})
        renames = self.fake.sent("window", "rename")
        self.assertEqual(renames, [["rex", "window", "rename", "-s", SESSION, WINDOW, "Release 2.0"]])
        self.clock[0] += 1.0
        status.sync_once()  # nothing changed: neither label nor name is set again
        self.assertEqual(len(self.fake.sent("api", "call", "session.set_block_label")), 1)
        self.assertEqual(len(self.fake.sent("window", "rename")), 1)
        status.close()
        self.assertTrue(status.stop.is_set())

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_status_keeps_the_project_link_up_to_date_without_scanning_every_beat(self):
        from unittest import mock
        self.write(os.path.join(self.bus, ".session.json"), json.dumps(
            {"run_id": os.path.basename(self.bus), "project": "projects", "created_at": "2026-01-01T12:00:00+01:00"}))
        old = os.path.join(self.state, "runs", "20251201-0900-alt-aaaa")
        self.write(os.path.join(old, ".session.json"), json.dumps(
            {"run_id": os.path.basename(old), "project": "Altes Projekt", "created_at": "2025-12-01T09:00:00+01:00"}))
        self.write(os.path.join(self.bus, "board.md"), "# Release 2.0\n")
        host = self.host(self.answers(), popen=self.no_stream)
        status = host.status_sync(False)
        folder = runs.projects_dir(self.state)
        self.assertFalse(os.path.exists(folder))

        def links():
            return {n: os.readlink(os.path.join(folder, n)) for n in sorted(os.listdir(folder))}

        status.sync_once()   # the first beat creates projects/ for all runs, also those of an older state
        self.assertEqual(links(), {"Altes Projekt (2025-12-01)": "../runs/20251201-0900-alt-aaaa",
                                   "Release 2.0 (2026-01-01)": "../runs/20260101-1200-demo-abcd"})
        for _ in range(3):
            self.clock[0] += 1.0
            with mock.patch.object(runs, "refresh_project_links") as refresh:
                status.sync_once()
            refresh.assert_not_called()   # nothing changed: no look at projects/
        self.write(os.path.join(self.bus, "brief.md"), "# Der echte Titel\n")
        self.clock[0] += 1.0
        status.sync_once()
        self.assertEqual(links(), {"Altes Projekt (2025-12-01)": "../runs/20251201-0900-alt-aaaa",
                                   "Der echte Titel (2026-01-01)": "../runs/20260101-1200-demo-abcd"})
        self.write(os.path.join(self.bus, "board.md"), "# Release 3.0\n")   # brief.md still wins
        self.clock[0] += 1.0
        status.sync_once()
        self.assertIn("Der echte Titel (2026-01-01)", links())
        os.unlink(os.path.join(self.bus, "brief.md"))
        self.clock[0] += 1.0
        status.sync_once()
        self.assertEqual(links()["Release 3.0 (2026-01-01)"], "../runs/20260101-1200-demo-abcd")
        status.close()

    def test_status_survives_projects_trouble_and_skips_foreign_bus_paths(self):
        self.write(os.path.join(self.bus, "board.md"), "# Release 2.0\n")
        self.write(runs.projects_dir(self.state), "a file where the folder should be\n")
        host = self.host(self.answers(), popen=self.no_stream)
        status = host.status_sync(False)
        status.sync_once()   # no exception, and the label is still set
        self.assertEqual(len(self.fake.sent("api", "call", "session.set_block_label")), 1)
        status.close()
        elsewhere = os.path.join(self.tmp, "elsewhere", "bus")
        os.makedirs(elsewhere)
        self.write(os.path.join(elsewhere, "board.md"), "# Elsewhere\n")
        env = dict(self.rex_env, BUS_DIR=elsewhere)
        host = self.host(self.answers(), env=env, popen=self.no_stream)
        host.status_sync(False).sync_once()
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "elsewhere", "projects")))

    def test_tab_name_is_the_label_of_the_conductor_window(self):
        host = self.host({("session", "inspect"): session(window(WINDOW, [{"block_id": OWN, "label": ""}],
                                                                   label="Server / Backup Plan"))})
        self.assertEqual(host.tab_name(self.ctx()), "Server / Backup Plan")
        gone = self.host({("session", "inspect"): session(window("window:9", [{"block_id": "block:x", "label": ""}])),
                          ("whoami",): {}})
        self.assertEqual(gone.tab_name(self.ctx()), "")

    def link_state(self, board="# Release 2.0\n"):
        """A run and an older one in this state, a board, and a status that has not run yet."""
        self.write(os.path.join(self.bus, ".session.json"), json.dumps(
            {"run_id": os.path.basename(self.bus), "project": "projects", "created_at": "2026-01-01T12:00:00+01:00"}))
        old = os.path.join(self.state, "runs", "20251201-0900-alt-aaaa")
        self.write(os.path.join(old, ".session.json"), json.dumps(
            {"run_id": os.path.basename(old), "project": "Altes Projekt", "created_at": "2025-12-01T09:00:00+01:00"}))
        self.write(os.path.join(self.bus, "board.md"), board)
        return self.host(self.answers(), popen=self.no_stream).status_sync(False)

    def links(self):
        folder = runs.projects_dir(self.state)
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_a_long_title_change_beyond_48_characters_still_moves_the_link(self):
        status = self.link_state("# " + "x" * 60 + "A\n")
        status.sync_once()
        first = [n for n in self.links() if n.startswith("xxxx")]
        self.assertEqual(len(first), 1)
        self.write(os.path.join(self.bus, "board.md"), "# " + "x" * 60 + "B\n")
        self.clock[0] += 1.0
        status.sync_once()
        second = [n for n in self.links() if n.startswith("xxxx")]
        self.assertEqual(len(second), 1)
        self.assertNotEqual(first, second)
        status.close()

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_a_failed_first_attempt_is_made_again_and_then_links_all_runs(self):
        status = self.link_state()
        folder = runs.projects_dir(self.state)
        self.write(folder, "a file where the folder should be\n")
        status.sync_once()
        self.assertTrue(os.path.isfile(folder))
        os.unlink(folder)
        self.clock[0] += 1.0
        status.sync_once()      # too early: the failed attempt is not repeated every beat
        self.assertEqual(self.links(), [])
        self.clock[0] += 31.0
        status.sync_once()
        self.assertEqual(self.links(), ["Altes Projekt (2025-12-01)", "Release 2.0 (2026-01-01)"])
        status.close()

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_an_empty_projects_folder_does_not_count_as_the_first_sync(self):
        status = self.link_state()
        os.makedirs(runs.projects_dir(self.state))
        status.sync_once()
        self.assertEqual(self.links(), ["Altes Projekt (2025-12-01)", "Release 2.0 (2026-01-01)"])
        status.close()

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_a_busy_projects_lock_is_not_cached_as_done(self):
        import fcntl
        status = self.link_state()
        os.makedirs(self.state, exist_ok=True)
        fd = os.open(os.path.join(self.state, ".projects.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            status.sync_once()
            self.assertEqual(self.links(), [])
        finally:
            os.close(fd)
        self.clock[0] += 31.0
        status.sync_once()
        self.assertEqual(len(self.links()), 2)
        status.close()

    @unittest.skipIf(sys.platform == "win32", "projects/ uses POSIX symlinks and flock")
    def test_the_link_sync_never_holds_the_run_lock(self):
        import fcntl
        from unittest import mock
        status = self.link_state()
        free = []

        def probe(state, bus_dir):
            fd = os.open(bus_dir, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                free.append(True)
            except BlockingIOError:
                free.append(False)
            finally:
                os.close(fd)
            return True

        with mock.patch.object(runs, "refresh_project_links", side_effect=probe):
            status.sync_once()
        self.assertEqual(free, [True])
        status.close()

    def test_successor_marks_predecessor_and_excludes_it_even_with_stale_label(self):
        prefix = "\ue0a0"
        self.write(self.config_file, f'[layout]\nconductor_prefix = "{prefix}"')
        self.rex_env.update(AH01_CONFIG=self.config_file, AH01_LANG="de")
        self.write(os.path.join(self.bus, "brief.md"), f"# {prefix} · Steckbrief — Release")
        previous = "block:w1"
        self.write(core.runtime(self.bus, "previous-conductor.json"), json.dumps({"conductor_block_id": previous}))
        runs.write_manifest(self.bus, {"conductor_block_id": OWN})
        ctx = dict(self.ctx(), handover=True)
        answers = self.answers()
        blocks = [{"block_id": previous, "label": "ah01 · Release"}, {"block_id": OWN, "label": ""}]
        answers[("session", "inspect")] = session(window(WINDOW, blocks))
        host = self.host(answers, popen=self.no_stream)
        host.start_mark(ctx, "", "folder")
        calls = self.fake.sent("api", "call", "session.set_block_label")
        self.assertEqual([json.loads(argv[-1]) for argv in calls],
                         [{"block_id": previous, "label": "alt · Release"}, {"block_id": OWN, "label": prefix + " · Release"}])
        self.assertTrue(core.is_conductor_label(prefix + " · Release"))
        self.assertTrue(host.is_foreign(ctx, previous, "stale"))
        for retired in ("old · Release", " alt · Release "):
            self.assertFalse(core.is_conductor_label(retired))
            self.assertTrue(core.is_reserved(retired))
            self.assertTrue(host.is_foreign(ctx, "block:other", retired))

    def test_retirement_stops_poll_and_preserves_snapshot_of_another_owner(self):
        host = self.host(self.answers(), popen=self.no_stream)
        status = host.status_sync(False)
        self.addCleanup(status.close)
        self.write(core.runtime(self.bus, "previous-conductor.json"), json.dumps({"conductor_block_id": OWN}))
        status.sync_once()
        self.assertFalse(status.stop.is_set())  # a failed split never took ownership
        snapshot = core.runtime(self.bus, host_rex.SNAPSHOT_NAME)
        self.assertTrue(os.path.exists(snapshot))
        runs.write_manifest(self.bus, {"conductor_block_id": "block:next"})
        successor = {"block_id": "block:next", "pid": os.getpid()}
        self.write(snapshot, json.dumps(successor))
        before = len(self.fake.calls)
        status.sync_once()
        status.sync_once()
        self.assertTrue(status.stop.is_set())
        self.assertEqual(len(self.fake.calls) - before, 1)
        self.assertEqual(json.loads(self.fake.calls[-1][-1]), {"block_id": OWN, "label": "old · " + status.last_topic})
        self.assertEqual(core.load_state(snapshot), successor)

    def test_hex_window_default_uses_topic_at_start_and_sync(self):
        answers = self.answers()
        answers[("session", "inspect")] = session(window(WINDOW, [], label="Window 9f3362af"))
        host = self.host(answers, popen=self.no_stream)
        self.write(os.path.join(self.bus, "brief.md"), "# Brief: Release")
        host.start_mark(self.ctx(), "", "folder")
        self.assertEqual(json.loads(self.fake.sent("api", "call", "session.set_block_label")[-1][-1])["label"],
                         "ah01 · Release")
        status = host.status_sync(False)
        self.addCleanup(status.close)
        status.sync_once()
        self.assertEqual(self.fake.sent("window", "rename")[-1][-1], "Release")

    def test_existing_topic_without_name_history_follows_next_topic(self):
        answers = self.answers()
        answers[("session", "inspect")] = session(window(WINDOW, [], label="Release"))
        status = self.host(answers, popen=self.no_stream).status_sync(False)
        self.addCleanup(status.close)
        brief = os.path.join(self.bus, "brief.md")
        self.write(brief, "# Release")
        status.sync_once()
        self.assertEqual(host_rex.last_tab_name(self.bus, "conductor"), "Release")
        self.assertEqual(self.fake.sent("window", "rename"), [])
        self.write(brief, "# Other")
        status.sync_once()
        self.assertEqual(self.fake.sent("window", "rename")[-1][-1], "Other")

    def test_long_manual_name_and_automatic_rename_limits(self):
        manual = "x" * 128
        main = window(WINDOW, [], label=manual)
        answers = self.answers()
        answers[("session", "inspect")] = session(main)
        status = self.host(answers, popen=self.no_stream).status_sync(False)
        self.addCleanup(status.close)
        status.sync_once()
        self.assertEqual(status.last_label, ("ah01 · " + manual)[:120])
        self.assertEqual(self.fake.sent("window", "rename"), [])
        main["label"] = "Window"
        self.clock[0] += host_rex.RECONCILE_S + 1
        status.collector.tick()
        self.assertEqual(status._rename("conductor", WINDOW, "y" * 140), "y" * 128)
        self.assertEqual(host_rex.last_tab_name(self.bus, "conductor"), "y" * 128)

    def test_manual_names_follow_handover_reset_and_recreated_windows(self):
        main = window(WINDOW, [{"block_id": OWN}], label="Heute")
        worker = window("window:2", [{"block_id": "block:w1", "label": "builder"}], label="Window 2")
        answers = self.answers()
        answers[("session", "inspect")] = session(main, worker)

        def rename(argv):
            next(w for w in (main, worker) if w["window_id"] == argv[-2])["label"] = argv[-1]
            return ""

        answers[("window", "rename")] = rename
        self.registry({"block:w1": {"name": "builder", "agent": "claude", "worker_tab": True,
                                    "window_id": worker["window_id"]}})
        host = self.host(answers, popen=self.no_stream)
        self.write(os.path.join(self.bus, "brief.md"), "# Brief: Release")
        status = host.status_sync(False)

        def tick():
            self.clock[0] += host_rex.RECONCILE_S + 1
            status.sync_once()

        tick()
        self.assertEqual((main["label"], worker["label"]), ("Release", "Release workers"))
        main["label"] = "Editorial"
        tick()
        self.assertEqual(worker["label"], "Editorial workers")
        worker["label"] = "Studio"
        main["label"] = "Review"
        status.close()
        status = host.status_sync(False)
        host.start_mark(self.ctx(), "", "folder")
        self.assertEqual(json.loads(self.fake.sent("api", "call", "session.set_block_label")[-1][-1])["label"],
                         "ah01 · Review")
        tick()
        self.assertEqual(status.last_label, "ah01 · Review · ●builder")
        self.assertEqual((main["label"], worker["label"]), ("Review", "Studio"))
        main["label"] = "zsh"
        tick()
        self.assertEqual((main["label"], worker["label"]), ("Release", "Studio"))
        status.close()
        # Park restores the observed labels, even when Rex assigns fresh window ids.
        main["window_id"] = host.env["REX_WINDOW_ID"] = "window:restored"
        worker["window_id"] = "window:restored-worker"
        self.registry({"block:w1": {"name": "builder", "agent": "claude", "worker_tab": True,
                                    "window_id": worker["window_id"]}})
        self.write(os.path.join(self.bus, "brief.md"), "# Brief: Next release")
        status = host.status_sync(False)
        tick()
        self.assertEqual((main["label"], worker["label"]), ("Next release", "Studio"))
        status.close()

    def test_tab_names_are_not_persisted_in_a_dry_run_or_archive(self):
        os.environ["AH01_DRY_RUN"] = "1"
        host_rex.remember_tab(self.bus, "worker", "Release workers")
        del os.environ["AH01_DRY_RUN"]
        self.write(os.path.join(self.bus, runs.MANIFEST), '{"status":"archived"}')
        host_rex.remember_tab(self.bus, "conductor", "Release")
        self.assertFalse(os.path.exists(os.path.join(self.bus, runs.RUNTIME)))

    def test_start_mark_labels_conductor_and_worker(self):
        host = self.host({("api", "call", "session.set_block_label"): "{}",
                          ("session", "inspect"): session(window(WINDOW, []))})
        host.start_mark(self.ctx(), "", "myproject")
        host.start_mark(self.ctx(), "builder", "myproject")
        labels = [json.loads(call[-1])["label"] for call in self.fake.sent("api", "call", "session.set_block_label")]
        self.assertEqual(labels, ["ah01 · myproject", "builder"])


if __name__ == "__main__":
    unittest.main()
