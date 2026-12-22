"""--park and --resume-all. Every Rex call is answered by FakeRex, ps and lsof by its `other` hook."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
import re
import shlex
import stat
import sys
import time
import unittest
from unittest import mock

from tests.helpers import REPO, Completed, FakeRex, IsolatedCase

from ah01 import board, config, core, host_rex, park, runs

UUID = "0199aaaa-bbbb-7ccc-8ddd-eeeeffff0001"
NOW = time.time()


class Rex(FakeRex):
    """FakeRex that also answers `ps` and `lsof`."""

    def __init__(self, answers=None, ps="", lsof=""):
        super().__init__(answers)
        self.ps, self.lsof = ps, lsof

    def other(self, argv, **kwargs):
        if argv[0] == "ps":
            return Completed(self.ps)
        if argv[0] == "lsof":
            return Completed(self.lsof)
        return Completed("")


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def window(window_id, blocks, label="main"):
    """A window as `rex session inspect` reports it. blocks: [(block_id, label, [x, y, w, h])]."""
    def leaf(item):
        return {"block_id": item[0], "rect": item[2]}

    layout = leaf(blocks[0])
    for item in blocks[1:]:
        layout = {"split": {"before": layout, "after": leaf(item)}}
    return {"window_id": window_id, "label": label, "focused_block_id": blocks[0][0],
            "layers": [{"blocks": [{"block_id": b[0], "label": b[1], "flavor": park.TERMINAL} for b in blocks],
                        "layout": layout}]}


class ParkCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        # This Rex fixture supplies flattened ps/lsof output and zsh prompts on every OS.
        # Keep the real filesystem and locks. Windows Rex fixtures live in test_win_ops.
        if sys.platform == "win32":
            patch = mock.patch.object(park, "_platform", mock.Mock(wraps=park._platform, IS_WINDOWS=False))
            patch.start()
            self.addCleanup(patch.stop)

    def situation(self, fake, now=NOW):
        host = host_rex.RexHost(env=os.environ, run=fake, sleep=lambda seconds: None, now=lambda: now)
        return park.Situation(host=host, env=os.environ, now=lambda: now, home=self.home)

    def make_run(self, block_id="block:1", window_id="window:1", agent="claude", conversation="conv-123"):
        """An active run whose conductor sits in block_id, with a context state that names the conversation."""
        run_id, bus = runs.create_run(self.state, "demo", now=NOW - 100)
        ctx = {"session_id": "session:1", "window_id": window_id, "block_id": block_id}
        runs.write_manifest(bus, runs.new_manifest(run_id, "demo", "demo", None, ctx, self.tmp, agent, NOW - 100))
        runs.write_binding(self.state, window_id, run_id, bus, "session:1")
        if conversation:
            runs.write_ctx(bus, runs.ctx_key("conductor", "", block_id),
                           runs.ctx_entry(agent, "conductor", "", block_id, conversation))
        return run_id, bus

    def two_block_rex(self, state="idle", extra=None):
        """A session with a conductor (block:1, launcher process) and a waiting shell (block:2)."""
        payload = json.dumps({"host": "rex", "kind": "claude", "prompt": "", "worker": "", "model": "opus",
                              "effort": "high", "prog": "ah01", "resume": None})
        ps = "\n".join([
            "  100     1    01:00 -zsh",
            f"  200   100    00:30 claude /opt/tools/ah01/__main__.py --pty-run {payload}",
            "  300     1    05:00 -zsh",
        ])
        answers = {
            ("session", "ls"): {"sessions": [{"session_id": "session:1", "label": "work"}]},
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [window("window:1", [("block:1", "ah01 · demo", [0, 0, 0.65, 1]),
                                                ("block:2", "", [0.65, 0, 0.35, 1])])]},
            ("api", "call", "server.status"): {"instance_id": "instance-A"},
            ("block", "call", "block:1", "process"): {"child": {"pid": 100, "name": "zsh"},
                                                      "foreground": {"pid": 200, "name": "claude"}},
            ("block", "call", "block:1", "pwd"): {"pwd": self.tmp},
            ("block", "call", "block:1", "program_status"): {"records": [{"state": state}]},
            ("block", "call", "block:2", "process"): {"child": {"pid": 300, "name": "zsh"},
                                                      "foreground": {"pid": 300, "name": "zsh"}},
            ("block", "call", "block:2", "pwd"): {"pwd": self.home},
            ("capture",): "✻ Percolating… (12s · esc to interrupt)\n",
        }
        answers.update(extra or {})
        return Rex(answers, ps=ps)


class ProcessTests(ParkCase):
    def test_elapsed_seconds(self):
        self.assertEqual(park.elapsed_seconds("00:07"), 7)
        self.assertEqual(park.elapsed_seconds("01:02:03"), 3723)
        self.assertEqual(park.elapsed_seconds("2-01:00:00"), 2 * 86400 + 3600)
        self.assertIsNone(park.elapsed_seconds("yesterday"))
        self.assertIsNone(park.elapsed_seconds(""))

    def test_process_table_and_descendants(self):
        fake = Rex(ps="  10   1  00:10 -zsh\n  11  10  00:05 node /usr/lib/codex --no-daemon\n"
                      "  12  11  00:04 helper\n  20   1  10:00 other\nbroken line\n")
        table = park.process_table(fake, 1000.0)
        self.assertEqual(sorted(table), [10, 11, 12, 20])
        self.assertEqual(table[11]["ppid"], 10)
        self.assertEqual(table[11]["start"], 995.0)
        self.assertEqual(park.descendants(table, [10, None, 999]), [10, 11, 12])

    def test_process_table_is_empty_when_ps_fails(self):
        class Failing:
            def __call__(self, argv, **kwargs):
                return Completed("", returncode=1)

        self.assertEqual(park.process_table(Failing(), 1.0), {})

    def test_recognize_launcher_agent_and_shell(self):
        payload = json.dumps({"kind": "codex", "worker": "scout", "model": "m", "resume": UUID})
        launcher = park.recognize(f"codex /site/ah01/__main__.py --pty-run {payload}")
        self.assertEqual((launcher["type"], launcher["agent"]), ("launcher", "codex"))
        self.assertEqual(launcher["payload"]["worker"], "scout")
        # A broken payload still counts: the process name names the agent.
        self.assertEqual(park.recognize("agy /site/ah01/__main__.py --pty-run {broken")["type"], "launcher")
        self.assertEqual(park.recognize("node /usr/local/bin/codex --no-daemon")["agent"], "codex")
        self.assertEqual(park.recognize("/home/u/.local/share/claude/versions/2.1.0 --resume x")["agent"], "claude")
        self.assertEqual(park.recognize("env FOO=1 agy --conversation abc")["type"], "agent")
        self.assertIsNone(park.recognize("-zsh")["type"])
        self.assertIsNone(park.recognize("vim notes.md")["type"])

    def test_recognize_the_live_board(self):
        for cmd in ("/venv/bin/python3.12 /venv/bin/ah01 --board /runs/r1/board.md", "ah01 --board",
                    "python -m ah01 --board notes/TODO.md", "/usr/bin/python3 /lib/ah01/__main__.py --board /x.md",
                    "ah01 --lang de --board /x.md"):
            self.assertEqual(park.recognize(cmd), {"type": "board", "agent": None, "payload": {}}, cmd)
        # The short board commands and everything that merely mentions the option are no board.
        for cmd in ("ah01 --board list", "ah01 --board --open-pane /x.md", "ah01 --board add ship it",
                    "ah01 --watch", "vim --board /x.md", "grep -- --board notes.txt"):
            self.assertIsNone(park.recognize(cmd)["type"], cmd)
        # A conductor whose prompt talks about the board stays a conductor.
        payload = json.dumps({"kind": "claude", "prompt": "run ah01 --board /x.md", "worker": ""})
        self.assertEqual(park.recognize(f"claude /site/ah01/__main__.py --pty-run {payload}")["type"], "launcher")

    def test_recognize_rex_entry_of_a_board(self):
        script = {"name": "python3.12", "script": "/venv/bin/ah01"}
        self.assertEqual(park.recognize_rex(dict(script, argv=["/venv/bin/ah01", "--board", "/x/board.md"]))["type"],
                         "board")
        self.assertEqual(park.recognize_rex(dict(script, cmdline="python3.12 /venv/bin/ah01 --board"))["type"],
                         "board")
        self.assertEqual(park.recognize_rex({"name": "python3", "script": "/lib/ah01/__main__.py",
                                             "args": ["-m", "ah01", "--board", "/x.md"]})["type"], "board")
        self.assertIsNone(park.recognize_rex(dict(script, argv=["/venv/bin/ah01", "--board", "list"]))["type"])
        self.assertIsNone(park.recognize_rex(dict(script, argv=["/venv/bin/ah01", "--watch"]))["type"])
        self.assertIsNone(park.recognize_rex(script)["type"])   # the script alone says nothing about the board
        self.assertIsNone(park.recognize_rex({"name": "vim", "argv": ["vim", "--board", "/x.md"]})["type"])
        # An agent under the launcher stays a launcher, whatever its arguments say.
        self.assertEqual(park.recognize_rex({"name": "claude", "script": "/venv/bin/ah01",
                                             "argv": ["claude", "--board", "/x.md"]})["type"], "launcher")

    def test_board_label(self):
        for label in ("board", "Board", " BOARD "):
            self.assertTrue(park.is_board_label(label), label)
        for label in ("", None, "boards", "ah01 · board", "builder"):
            self.assertFalse(park.is_board_label(label), label)

    def test_recognize_rex_entry(self):
        entry = {"name": "claude", "script": "/site-packages/ah01/__main__.py"}
        self.assertEqual(park.recognize_rex(entry)["type"], "launcher")
        self.assertEqual(park.recognize_rex({"name": "claude", "script": "/venv/bin/ah01"})["type"], "launcher")
        self.assertEqual(park.recognize_rex({"name": "codex"})["type"], "agent")
        self.assertIsNone(park.recognize_rex({"name": "zsh", "script": "/venv/bin/ah01"})["type"])
        self.assertIsNone(park.recognize_rex(None)["type"])

    def test_block_state(self):
        shell = {"child": {"pid": 1, "name": "zsh"}, "foreground": {"pid": 1, "name": "-zsh"}}
        self.assertEqual(park.block_state(shell, {}), "shell")
        self.assertEqual(park.block_state({"foreground": {"pid": 2, "name": "vim"}}, {}), "busy")
        self.assertEqual(park.block_state({"foreground": {"pid": 3, "name": "agy"}}, {}), "agent")
        self.assertEqual(park.block_state({"child": {"pid": 4, "name": "zsh"}, "last_exit": 0}, {}), "dead")
        self.assertEqual(park.block_state({}, {}), "dead")

    def test_block_state_of_a_board(self):
        table = park.process_table(Rex(ps="  10 1 05:00 -zsh\n  11 10 01:00 /venv/bin/python3.12 /venv/bin/ah01 "
                                          "--board /runs/r1/board.md\n"), NOW)
        proc = {"child": {"pid": 10, "name": "zsh"}, "foreground": {"pid": 11, "name": "python3.12"}}
        self.assertEqual(park.block_state(proc, table), "board")
        # Without a process table Rex only names the program: python in the foreground is "busy".
        self.assertEqual(park.block_state(proc, {}), "busy")
        with_argv = {"foreground": {"pid": 11, "name": "python3.12", "script": "/venv/bin/ah01",
                                    "argv": ["/venv/bin/ah01", "--board", "/x.md"]}}
        self.assertEqual(park.block_state(with_argv, {}), "board")
        # A board command that only lists is no board, and an agent next to a board is an agent.
        listing = park.process_table(Rex(ps="  10 1 05:00 -zsh\n  11 10 00:01 ah01 --board list\n"), NOW)
        self.assertEqual(park.block_state(proc, listing), "busy")
        both = park.process_table(Rex(ps="  10 1 05:00 -zsh\n  11 10 01:00 ah01 --board /b.md\n"
                                         "  12 10 01:00 claude --resume x\n"), NOW)
        self.assertEqual(park.block_state(proc, both), "agent")

    def test_folder_of(self):
        self.assertEqual(park.folder_of({"url": "file:///tmp/a%20b"}, {}, "/h"), "/tmp/a b")
        self.assertEqual(park.folder_of({}, {"foreground": {"cwd": "/work"}}, "/h"), "/work")
        self.assertEqual(park.folder_of(None, None, "/h"), "/h")


class ConversationTests(ParkCase):
    def test_conversation_from_argv(self):
        self.assertEqual(park.conversation_from_argv("agy", "agy --model x --conversation abc-1"), "abc-1")
        self.assertEqual(park.conversation_from_argv("claude", "claude --resume=sess_9 --model opus"), "sess_9")
        self.assertEqual(park.conversation_from_argv("claude", "claude -r sess_9"), "sess_9")
        self.assertEqual(park.conversation_from_argv("codex", f"codex resume --no-daemon {UUID}"), UUID)
        self.assertIsNone(park.conversation_from_argv("codex", "codex resume --last"))
        self.assertIsNone(park.conversation_from_argv("claude", "claude --model opus"))
        self.assertEqual(park.conversation_from_argv("claude", "claude", {"resume": "from-payload"}), "from-payload")
        self.assertEqual(park.conversation_from_argv("agy", "agy -r abc-1"), "abc-1")
        self.assertEqual(park.conversation_from_argv("codex", f"node /usr/bin/codex -m gpt-x resume {UUID}"), UUID)

    def test_conversation_from_argv_never_reads_the_prompt(self):
        # ps shows the command line flat: only the options in front of the prompt may name a conversation.
        for agent, cmd in (("claude", "claude Explain the --resume sess_9 option"),
                           ("claude", "claude --model opus tell me what -r sess_9 does"),
                           ("claude", "claude -- --resume sess_9"),
                           ("claude", "claude --append-system-prompt Never use --resume sess_9"),
                           ("agy", "agy -i Explain --conversation abc-1"),
                           ("agy", "agy what does --conversation abc-1 do"),
                           ("codex", f"codex please resume {UUID}"),
                           ("codex", f"codex resume --last and then look at {UUID}"),
                           ("codex", f"claude resume {UUID}")):
            self.assertIsNone(park.conversation_from_argv(agent, cmd), cmd)
        # The payload of ah01's own starter is the only source for its process, also when it names none
        # and the prompt inside it looks like an option.
        payload = {"kind": "claude", "prompt": "--resume sess_9", "resume": None}
        launcher = f"claude /opt/tools/ah01/__main__.py --pty-run {json.dumps(payload)}"
        self.assertIsNone(park.conversation_from_argv("claude", launcher, payload))
        self.assertIsNone(park.conversation_from_argv("claude", launcher))

    def test_model_from(self):
        self.assertEqual(park.model_from("claude", "claude --model opus --effort high"), ("opus", "high"))
        self.assertEqual(park.model_from("claude", 'claude --effort max --settings {"ultracode":true}'),
                         (None, "ultra"))
        self.assertEqual(park.model_from("codex", 'codex -m gpt-x -c model_reasoning_effort="low"'), ("gpt-x", "low"))
        self.assertEqual(park.model_from("claude", 'claude --effort xhigh --settings {"ultracode":true}'),
                         (None, "ultra"))
        self.assertEqual(park.model_from("agy", "agy --effort bogus"), (None, None))
        self.assertEqual(park.model_from("claude", "claude --model=claude-opus-5-5[1m] --effort=xhigh"),
                         ("claude-opus-5-5[1m]", "xhigh"))
        self.assertEqual(park.model_from("claude", "/home/u/.local/share/claude/versions/2.1.0 --chrome "
                                                   "--permission-mode plan --model sonnet"), ("sonnet", None))
        self.assertEqual(park.model_from("claude", 'claude --effort max --settings {"ultracode": true} --model opus'),
                         ("opus", "ultra"))       # JSON that ps shows in two words
        self.assertEqual(park.model_from("agy", "env X=1 agy --model gemini-4-carbon-high --effort high"),
                         ("gemini-4-carbon-high", "high"))

    def test_model_from_never_reads_the_prompt(self):
        # The three cases of the review: the prompt talks about options, the client was started without them.
        self.assertEqual(park.model_from("claude", "claude Explain the --model option in the manual"), (None, None))
        self.assertEqual(park.model_from("claude", "claude --model opus Explain the --effort low flag"),
                         ("opus", None))
        self.assertEqual(park.model_from(
            "codex", 'codex -m gpt-6.2-astra -c model_reasoning_effort="high" "Explain --model fake"'),
            ("gpt-6.2-astra", "high"))
        # The same line as ps prints it, without the quotes of the shell.
        self.assertEqual(park.model_from(
            "codex", 'codex -m gpt-6.2-astra -c model_reasoning_effort="high" Explain --model fake'),
            ("gpt-6.2-astra", "high"))
        for agent, cmd in (("claude", "claude -- --model opus"),
                           ("claude", "claude -p Explain --model opus --effort low"),
                           ("claude", "claude --append-system-prompt Prefer --model opus --effort low"),
                           ("claude", "claude --system-prompt=Use --model opus"),
                           ("claude", "claude don't forget --model opus"),            # an open quote
                           ("claude", 'claude --settings {"a": {"b": 1 --model opus'),   # JSON that never closes
                           ("agy", "agy -i Explain --model fake --effort low"),
                           ("agy", "agy --prompt-interactive Explain --model fake"),
                           ("codex", "codex Explain -m fake -c model_reasoning_effort=low"),
                           ("codex", "codex exec -m fake"),
                           ("codex", "claude --model opus")):                         # another program
            self.assertEqual(park.model_from(agent, cmd), (None, None), cmd)
        # What stands where a model belongs is only taken if it looks like one.
        for value in ("$(id)", "a;b", "-x", "über", "x" * 200):
            self.assertEqual(park.model_from("claude", f"claude --model {value}")[0], None, value)
        self.assertEqual(park.model_from("claude", "claude --model first --model second"), ("first", None))

    def test_quoted_option_name_at_the_start_of_the_prompt_is_text(self):
        # ps shows the arguments after the shell: these quotes are characters of the prompt.
        for quote in ('"', "'"):
            for cmd in (f"claude {quote}--model{quote} bezeichnet welche Einstellung?",
                        f"claude {quote}--resume{quote} bedeutet was?",
                        f"claude {quote}-r{quote} sess_9",
                        f"claude {quote}--model opus{quote}",
                        f"claude --effort high {quote}--model{quote} opus",
                        f"agy {quote}--conversation{quote} abc-1",
                        f"codex {quote}-m{quote} fake"):
                agent = cmd.split()[0]
                self.assertEqual(park.model_from(agent, cmd)[0], None, cmd)
                self.assertIsNone(park.conversation_from_argv(agent, cmd), cmd)
            self.assertEqual(park.model_from("claude", f"claude {quote}--model{quote} bezeichnet welche Einstellung?"),
                             (None, None))
            self.assertEqual(park.model_from("claude", f"claude {quote}--resume{quote} bedeutet was?"), (None, None))

    def test_evidence_order(self):
        situation = self.situation(Rex(lsof=f"p1\nn/home/u/.codex/sessions/rollout-2026-01-01T00-00-00-{UUID}.jsonl\n"))
        codex = [{"agent": "codex", "type": "agent", "pid": 77, "cmd": "codex", "start": NOW - 50, "payload": {}}]
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", codex), (UUID, "codex-rollout"))
        # A launcher process is not the codex binary itself: no lsof, the hook's pane binding counts.
        launcher = [dict(codex[0], type="launcher")]
        pane = os.path.join(self.state, "hook-state", "pane-block_9.json")
        self.write(pane, json.dumps({"agent": "codex", "session_id": "from-hook", "seen": NOW - 10}))
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", launcher), ("from-hook", "hook-pane"))
        # A binding of another agent, or one from before the process start, does not count.
        self.assertEqual(park.conversation_evidence(situation, "claude", "block:9",
                                                    [dict(launcher[0], agent="claude")]), (None, None))
        self.write(pane, json.dumps({"agent": "codex", "session_id": "stale", "seen": NOW - 500}))
        argv = [dict(launcher[0], cmd=f"codex resume {UUID}")]
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", argv), (UUID, "argv"))
        # A context state from before the process start belongs to an earlier session: it never counts,
        # also not behind the command line. One written since the start does.
        old_ctx = ({"agent": "codex", "session_id": "old-ctx"}, NOW - 500)
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", argv, old_ctx), (UUID, "argv"))
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", launcher, old_ctx), (None, None))
        fresh_ctx = ({"agent": "codex", "session_id": "new-ctx"}, NOW - 5)
        self.assertEqual(park.conversation_evidence(situation, "codex", "block:9", launcher, fresh_ctx),
                         ("new-ctx", "ctx"))

    def test_block_id_that_is_used_again_never_inherits_the_old_context_state(self):
        # The process started just now, the .ctx entry of this block id is one hour older than that.
        situation = self.situation(Rex())
        start = NOW - 30
        for agent in ("claude", "codex", "agy"):
            process = [{"agent": agent, "type": "launcher", "pid": 77, "cmd": "", "start": start, "payload": {}}]
            stale = ({"agent": agent, "session_id": "conv-of-the-session-before"}, start - 3600)
            self.assertEqual(park.conversation_evidence(situation, agent, "block:1", process, stale), (None, None))
            unknown_age = ({"agent": agent, "session_id": "conv-of-the-session-before"}, None)
            self.assertEqual(park.conversation_evidence(situation, agent, "block:1", process, unknown_age),
                             (None, None))

    def test_nothing_recorded_for_the_block_counts_while_the_process_start_is_unknown(self):
        # Rex names the process, the process table does not hold it: there is no start to compare with.
        situation = self.situation(Rex())
        pane = os.path.join(self.state, "hook-state", "pane-block_1.json")
        for agent in ("claude", "codex", "agy"):
            process = [{"agent": agent, "type": "launcher", "pid": 77, "cmd": "", "start": None, "payload": {}}]
            self.write(pane, json.dumps({"agent": agent, "session_id": "previous-session", "seen": NOW - 10}))
            for ctx_time in (NOW - 3600, NOW - 1, None):
                ctx = ({"agent": agent, "session_id": "previous-session"}, ctx_time)
                self.assertEqual(park.conversation_evidence(situation, agent, "block:1", process, ctx), (None, None))
            self.assertEqual(park.conversation_evidence(situation, agent, "block:1", process), (None, None))

    def test_claude_session_file(self):
        situation = self.situation(Rex())
        self.write(os.path.join(self.home, ".claude", "sessions", "55.json"), json.dumps({"sessionId": "live-1"}))
        claude = [{"agent": "claude", "type": "agent", "pid": 55, "cmd": "claude --resume old", "start": NOW,
                   "payload": {}}]
        self.assertEqual(park.conversation_evidence(situation, "claude", "block:1", claude),
                         ("live-1", "claude-session"))

    def test_guess_needs_a_process_start_and_skips_taken_ids(self):
        situation = self.situation(Rex())
        folder = os.path.join(self.home, ".claude", "projects", "-work-demo")
        self.write(os.path.join(folder, "aaa.jsonl"), "{}\n")
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", None, set()), (None, None))
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", NOW - 60, set()),
                         ("aaa", "claude-history"))
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", NOW - 60, {"aaa"}), (None, None))
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", NOW + 3600, set()), (None, None))

    def test_guess_takes_no_conversation_when_two_fit(self):
        situation = self.situation(Rex())
        folder = os.path.join(self.home, ".claude", "projects", "-work-demo")
        older, newer = self.write(os.path.join(folder, "aaa.jsonl"), "{}\n"), self.write(
            os.path.join(folder, "bbb.jsonl"), "{}\n")
        os.utime(older, (NOW - 20, NOW - 20))
        os.utime(newer, (NOW - 10, NOW - 10))
        start = NOW - 60
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", start, set()), (None, None))
        # Not ambiguous: the other one belongs to another block, or is from before the process start.
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", start, {"bbb"}),
                         ("aaa", "claude-history"))
        os.utime(newer, (NOW - 3600, NOW - 3600))
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", start, set()),
                         ("aaa", "claude-history"))

    def test_guess_takes_no_conversation_when_two_fit_for_codex_and_agy(self):
        import sqlite3
        situation = self.situation(Rex())
        start = NOW - 60
        db = os.path.join(self.home, ".codex", "state_5.sqlite")
        os.makedirs(os.path.dirname(db))
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE threads (id TEXT, updated_at REAL, cwd TEXT, archived INTEGER)")
        con.execute("INSERT INTO threads VALUES ('thread-a', ?, '/work/demo', 0)", (NOW - 20,))
        con.commit()
        self.assertEqual(park.conversation_guess(situation, "codex", "/work/demo", start, set()),
                         ("thread-a", "codex-history"))
        con.execute("INSERT INTO threads VALUES ('thread-b', ?, '/work/demo', 0)", (NOW - 10,))
        con.commit()
        con.close()
        self.assertEqual(park.conversation_guess(situation, "codex", "/work/demo", start, set()), (None, None))
        db = os.path.join(self.home, ".gemini", "antigravity-cli", "conversation_summaries.db")
        os.makedirs(os.path.dirname(db))
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, last_modified_time TEXT, "
                    "workspace_uris TEXT, parent_conversation_id TEXT)")
        con.execute("INSERT INTO conversation_summaries VALUES ('conv-a', ?, ?, '')",
                    (runs.iso(NOW - 20), json.dumps(["file:///work/demo"])))
        con.commit()
        self.assertEqual(park.conversation_guess(situation, "agy", "/work/demo", start, set()),
                         ("conv-a", "agy-history"))
        con.execute("INSERT INTO conversation_summaries VALUES ('conv-b', ?, ?, '')",
                    (runs.iso(NOW - 10), json.dumps(["file:///work/demo"])))
        con.commit()
        con.close()
        self.assertEqual(park.conversation_guess(situation, "agy", "/work/demo", start, set()), (None, None))


class InventoryTests(ParkCase):
    def test_managed_solo_is_never_a_free_agent(self):
        _, bus = self.make_run()
        runs.update_manifest(bus, mode="solo", memory_disabled=True, conductor_pid=None)
        situation = self.situation(self.two_block_rex())
        manifest = park.inventory(situation)
        entry = manifest["sessions"][0]["windows"][0]["blocks"][0]
        live = park.live_run_roles(situation, park.run_index(self.state))["block:1"][0]
        for block in (entry, live):
            self.assertEqual((block["kind"], block["mode"]), ("conductor", "solo"))
            self.assertEqual(park.park_role(block), "ah01 Solo")
            self.assertIsNone(park.run_problem(block, self.state))
            cmd = park.start_command(situation, block, "ah01")
            self.assertIn("ah01 --solo --agent claude", cmd)
            self.assertIn(f"--no-memory --bus {shlex.quote(bus)} --resume-session conv-123", cmd)
            empty = dict(block, conversation_id="")
            self.assertTrue(park.start_command(situation, empty, "ah01").endswith("--fresh"))
        self.assertTrue(park.run_problem(dict(entry, kind="worker"), self.state))
        runs.update_manifest(bus, conductor_pid=os.getpid())
        self.assertTrue(park.run_problem(entry, self.state))
        runs.update_manifest(bus, mode="team", conductor_pid=None)
        self.assertTrue(park.run_problem(entry, self.state))

    def test_inventory_classifies_conductor_and_shell(self):
        run_id, bus = self.make_run()
        fake = self.two_block_rex()
        manifest = park.inventory(self.situation(fake))
        self.assertEqual(manifest["schema_version"], park.SCHEMA_VERSION)
        self.assertEqual(manifest["server_instance"], "instance-A")
        self.assertTrue(manifest["process_table"])
        session = manifest["sessions"][0]
        self.assertEqual((session["session_id"], session["label"]), ("session:1", "work"))
        conductor, shell = session["windows"][0]["blocks"]
        self.assertEqual(conductor["kind"], "conductor")
        self.assertEqual((conductor["agent"], conductor["model"], conductor["effort"]), ("claude", "opus", "high"))
        self.assertEqual((conductor["run_id"], conductor["bus_dir"]), (run_id, bus))
        self.assertEqual((conductor["conversation_id"], conductor["conversation_source"]), ("conv-123", "ctx"))
        self.assertEqual(conductor["status"], "idle")
        self.assertEqual(conductor["cwd"], self.tmp)
        self.assertEqual(conductor["rect"], {"x": 0.0, "y": 0.0, "w": 0.65, "h": 1.0})
        self.assertFalse(conductor["started_directly"])
        self.assertEqual(shell["kind"], "shell")
        self.assertNotIn("agent", shell)
        self.assertEqual(park.count(manifest)["conductor"], 1)
        self.assertEqual(park.count(manifest)["without_id"], 0)
        self.assertFalse(fake.sent("server", "stop"))

    def test_worker_from_registry_and_own_block(self):
        run_id, bus = self.make_run(block_id="block:7")
        core.registry_update(bus, lambda reg: reg.update({"block:1": {"name": "scout", "agent": "claude",
                                                                      "model": "sonnet", "effort": "low"}}))
        payload = json.dumps({"kind": "claude", "worker": "scout"})
        fake = self.two_block_rex()
        fake.ps = f"  100 1 01:00 -zsh\n  200 100 00:30 claude /x/ah01/__main__.py --pty-run {payload}\n"
        os.environ["REX_BLOCK"] = "block:1"
        worker = park.inventory(self.situation(fake))["sessions"][0]["windows"][0]["blocks"][0]
        self.assertEqual((worker["kind"], worker["worker_name"], worker["bus_dir"]), ("worker", "scout", bus))
        self.assertEqual((worker["model"], worker["effort"]), ("sonnet", "low"))
        self.assertEqual(worker["status"], "self")  # parking is started from this block

    def test_query_error_is_never_idle(self):
        fake = self.two_block_rex(extra={("block", "call", "block:1", "process"): Completed("", 1, "boom")})
        block = park.inventory(self.situation(fake))["sessions"][0]["windows"][0]["blocks"][0]
        self.assertEqual(block["status"], "error")
        self.assertIn("boom", block["query_error"])

    BOARD_PS = ("  100     1    01:00 -zsh\n  300     1    05:00 -zsh\n"
                "  301   300    02:00 /venv/bin/python3.12 /venv/bin/ah01 --board {path}\n")

    def board_rex(self, ps, label="board", process=None):
        """A window with a shell (block:1) and the board block (block:2)."""
        fake = self.two_block_rex(extra={
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [window("window:1", [("block:1", "", [0, 0, 0.65, 1]),
                                                ("block:2", label, [0.65, 0, 0.35, 0.25])])]},
            ("block", "call", "block:1", "process"): {"child": {"pid": 100, "name": "zsh"},
                                                      "foreground": {"pid": 100, "name": "zsh"}},
            ("block", "call", "block:2", "process"): process or {
                "child": {"pid": 300, "name": "zsh"}, "foreground": {"pid": 301, "name": "python3.12"}},
            ("block", "call", "block:2", "pwd"): {"pwd": self.tmp}})
        fake.ps = ps
        return fake

    def board_block(self, fake):
        manifest = park.inventory(self.situation(fake))
        return manifest, manifest["sessions"][0]["windows"][0]["blocks"][1]

    def test_gallery_inventory_records_only_the_manifest_and_current_location(self):
        from ah01 import gallery
        cmd = self.BOARD_PS.replace("--board", "--gallery").format(path="/draft/gallery one.json")
        fake = self.board_rex(cmd, label="preview")
        _, block = self.board_block(fake)
        self.assertEqual((block["kind"], block["gallery_path"]), ("gallery", os.path.realpath("/draft/gallery one.json")))
        self.write(gallery.state_file("block:2"), json.dumps({"file": "/draft/two.json"}))
        manifest, block = self.board_block(fake)
        self.assertEqual(block["gallery_path"], "/draft/two.json")
        self.assertNotIn("--gallery", json.dumps(block))
        self.assertEqual(park.count(manifest)["gallery"], 1)
        self.assertTrue(block["rect"])
        self.assertIsNone(park.recognize("ah01 --gallery list")["type"])

    def test_board_block_with_the_file_from_its_state_file(self):
        shown = os.path.join(self.tmp, "shown", "board.md")
        self.write(board.state_file("block:2"), json.dumps({"pid": 301, "file": shown, "block": "block:2"}))
        manifest, block = self.board_block(self.board_rex(self.BOARD_PS.format(path="/from/the/command/line.md")))
        self.assertEqual(block, {"block_id": "block:2", "label": "board", "flavor": park.TERMINAL,
                                 "rect": {"x": 0.65, "y": 0.0, "w": 0.35, "h": 0.25}, "kind": "board",
                                 "cwd": self.tmp, "board_path": shown})
        counts = park.count(manifest)
        self.assertEqual((counts["board"], counts["shell"], counts["without_id"]), (1, 1, 0))
        self.assertEqual(park.agent_blocks(manifest["sessions"]), [])   # a board never blocks the stop

    def test_board_block_with_the_file_from_its_command_line(self):
        _, block = self.board_block(self.board_rex(self.BOARD_PS.format(path="/runs/r1/board.md")))
        self.assertEqual((block["kind"], block["board_path"]), ("board", os.path.realpath("/runs/r1/board.md")))
        _, block = self.board_block(self.board_rex(self.BOARD_PS.format(path="notes/TODO.md"), label="notes"))
        self.assertEqual((block["kind"], block["board_path"]),          # relative to the folder of the block
                         ("board", os.path.realpath(os.path.join(self.tmp, "notes", "TODO.md"))))
        self.assertNotIn("--board", json.dumps(block))

    def test_board_label_without_a_running_board_takes_the_board_of_the_run(self):
        _, bus = self.make_run(block_id="block:9")
        shell = {"child": {"pid": 300, "name": "zsh"}, "foreground": {"pid": 300, "name": "zsh"}}
        _, block = self.board_block(self.board_rex("  100 1 01:00 -zsh\n  300 1 05:00 -zsh\n", process=shell))
        self.assertEqual((block["kind"], block["board_path"]), ("board", os.path.join(bus, "board.md")))
        os.rename(os.path.join(bus, runs.MANIFEST), os.path.join(bus, "gone"))
        os.unlink(runs.binding_path(self.state, "window:1"))
        _, block = self.board_block(self.board_rex("  100 1 01:00 -zsh\n  300 1 05:00 -zsh\n", process=shell))
        self.assertEqual((block["kind"], block["board_path"]), ("board", ""))

    def test_plain_shell_and_an_agent_in_a_board_block_are_not_boards(self):
        _, block = self.board_block(self.board_rex("  100 1 01:00 -zsh\n  300 1 05:00 -zsh\n", label="notes",
                                                   process={"child": {"pid": 300, "name": "zsh"},
                                                            "foreground": {"pid": 300, "name": "zsh"}}))
        self.assertEqual(block["kind"], "shell")
        self.assertNotIn("board_path", block)
        fake = self.board_rex("  100 1 01:00 -zsh\n  300 1 05:00 -zsh\n  301 300 02:00 claude --resume abc\n")
        fake.answers[("block", "call", "block:2", "program_status")] = {"records": [{"state": "idle"}]}
        _, block = self.board_block(fake)
        self.assertEqual((block["kind"], block["agent"]), ("solo_agent", "claude"))   # the agent wins over the label
        self.assertNotIn("board_path", block)

    SOLO_PS = "  100     1    01:00 -zsh\n  200   100    00:30 {command}\n  300     1    05:00 -zsh\n"

    def solo_block(self, command="claude"):
        fake = self.two_block_rex()
        fake.ps = self.SOLO_PS.format(command=command)
        situation = self.situation(fake)
        return situation, park.inventory(situation)["sessions"][0]["windows"][0]["blocks"][0]

    def history(self, *names):
        folder = os.path.join(self.home, ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", self.tmp))
        return [self.write(os.path.join(folder, f"{name}.jsonl"), "{}\n") for name in names]

    def test_solo_agent_with_two_fresh_conversations_in_its_folder_gets_no_id(self):
        self.history("conv-first", "conv-second")       # both changed since the process started
        situation, block = self.solo_block()
        self.assertEqual((block["kind"], block["agent"], block["cwd"]), ("solo_agent", "claude", self.tmp))
        self.assertEqual((block["conversation_id"], block["conversation_source"]), ("", ""))
        # Resume therefore starts the client fresh and types neither of the two ids.
        command = park.start_command(situation, block, "/venv/bin/ah01")
        self.assertEqual(command, f"cd {shlex.quote(self.tmp)} && claude")
        self.assertNotIn("conv-", command)
        self.assertEqual(park.count({"sessions": [{"windows": [{"blocks": [block]}]}]})["without_id"], 1)

    def test_solo_pi_is_never_started_automatically(self):
        """Review of e264244: a Pi opened by hand is never restarted, with or without the Pi opt-in, and
        never as a `pi` command without --provider and --model."""
        for opt_in in (False, True):
            self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n' if opt_in else "")
            config._cache.clear()
            for command in ("pi", "pi --provider ollama --model qwen3:32b", "pi --tui-mode regular --offline"):
                with self.subTest(opt_in=opt_in, command=command):
                    situation, block = self.solo_block(command)
                    self.assertEqual((block["kind"], block["agent"]), ("solo_agent", "pi"))
                    self.assertIsNone(park.start_command(situation, block, "/venv/bin/ah01"))
                    self.assertIn("--kind pi", block["note"])
        with self.assertRaises(ValueError):
            core.build_agent_argv("pi", "", None)
        with self.assertRaises(ValueError):
            core.build_agent_argv("pi", "", "qwen3:32b")

    def test_solo_agent_with_one_fresh_conversation_in_its_folder_gets_it(self):
        fresh, old = self.history("conv-fresh", "conv-old")
        os.utime(old, (NOW - 7200, NOW - 7200))
        situation, block = self.solo_block()
        self.assertEqual((block["conversation_id"], block["conversation_source"]), ("conv-fresh", "claude-history"))
        self.assertTrue(park.start_command(situation, block, "/venv/bin/ah01").endswith("claude --resume conv-fresh"))

    def test_conductor_in_a_block_id_that_is_used_again_gets_no_old_conversation(self):
        _, bus = self.make_run()                         # .ctx names conv-123 for block:1
        ctx_file = runs.ctx_path(bus, runs.ctx_key("conductor", "", "block:1"))
        os.utime(ctx_file, (NOW - 30 - 3600, NOW - 30 - 3600))   # one hour before the process in the block started
        block = park.inventory(self.situation(self.two_block_rex()))["sessions"][0]["windows"][0]["blocks"][0]
        self.assertEqual(block["kind"], "conductor")
        self.assertEqual((block["conversation_id"], block["conversation_source"]), ("", ""))

    def test_solo_agent_model_comes_from_its_options_never_from_its_prompt(self):
        for command, expected in (("claude Explain the --model option in the manual", (None, None)),
                                  ("claude --model opus Explain the --effort low flag", ("opus", None)),
                                  ("claude --model opus --effort high", ("opus", "high"))):
            _, block = self.solo_block(command)
            self.assertEqual((block["model"], block["effort"]), expected, command)
            self.assertNotIn("option", json.dumps(block))

    def test_solo_agent_whose_prompt_begins_with_a_quoted_option_name_keeps_it_out_of_the_manifest(self):
        for quote in ('"', "'"):
            for command, word in ((f"claude {quote}--model{quote} bezeichnet welche Einstellung?", "bezeichnet"),
                                  (f"claude {quote}--resume{quote} bedeutet was?", "bedeutet")):
                situation, block = self.solo_block(command)
                self.assertEqual((block["kind"], block["agent"]), ("solo_agent", "claude"), command)
                self.assertEqual((block["model"], block["effort"]), (None, None), command)
                self.assertEqual((block["conversation_id"], block["conversation_source"]), ("", ""), command)
                self.assertNotIn(word, json.dumps(block, ensure_ascii=False), command)
                self.assertEqual(park.start_command(situation, block, "/venv/bin/ah01"), f"cd {shlex.quote(self.tmp)} && claude")

    def test_ah01_block_that_only_rex_knows_never_gets_the_conversation_recorded_before(self):
        # The pid Rex names is not in the process table: the start of the process is unknown, so what
        # .ctx and the hook hold for this block may be from the session before.
        for recorded_by_ctx in (True, False):
            self.make_run(conversation="previous-session" if recorded_by_ctx else None)
            self.write(os.path.join(self.state, "hook-state", "pane-block_1.json"),
                       json.dumps({"agent": "claude", "session_id": "previous-session", "seen": NOW - 10}))
            fake = self.two_block_rex(extra={("block", "call", "block:1", "process"): {
                "child": {"pid": 100, "name": "zsh"},
                "foreground": {"pid": 200, "name": "claude", "script": "/site-packages/ah01/__main__.py"}}})
            fake.ps = "  300     1    05:00 -zsh\n"
            situation = self.situation(fake)
            block = park.inventory(situation)["sessions"][0]["windows"][0]["blocks"][0]
            self.assertEqual((block["kind"], block["agent"], block["start"]), ("conductor", "claude", None))
            self.assertEqual((block["conversation_id"], block["conversation_source"]), ("", ""))
            command = park.start_command(situation, block, "/venv/bin/ah01")
            self.assertEqual(command, f"cd {shlex.quote(self.tmp)} && /venv/bin/ah01 --agent claude --bus {shlex.quote(block['bus_dir'])}")
            self.assertNotIn("--resume-session", command)

    def test_block_of_the_starter_takes_model_and_effort_from_its_payload_only(self):
        payload = json.dumps({"host": "rex", "kind": "claude", "prompt": "", "worker": "", "model": None,
                              "effort": None, "prog": "ah01", "resume": None})
        fake = self.two_block_rex()
        fake.ps = ("  100     1    01:00 -zsh\n"
                   f"  200   100    00:30 claude /opt/tools/ah01/__main__.py --pty-run {payload}\n"
                   "  201   200    00:29 claude --model fake --effort low\n  300     1    05:00 -zsh\n")
        block = park.inventory(self.situation(fake))["sessions"][0]["windows"][0]["blocks"][0]
        self.assertEqual((block["model"], block["effort"]), (None, None))

    def test_inventory_never_lets_rex_start_its_server(self):
        self.make_run()
        fake = self.two_block_rex(state="working")
        situation = self.situation(fake)
        park.inventory(situation)
        calls = [argv for argv in fake.calls if argv[0] == "rex"]
        for words in (("session", "ls"), ("session", "inspect"), ("api", "call", "server.status"),
                      ("block", "call", "block:1", "process"), ("block", "call", "block:1", "pwd"),
                      ("block", "call", "block:1", "program_status"), ("block", "call", "block:2", "process"),
                      ("capture",)):
            self.assertTrue(fake.sent(*words), words)
        for argv in calls:
            self.assertEqual(argv[:2], ["rex", "--autostart=false"], f"this call may start the Rex server: {argv}")
            self.assertEqual(argv.count("--autostart=false"), 1, argv)
        self.assertTrue(situation.host.autostart)   # only the inventory is bound, the host is as it was
        situation.host.autostart = False
        park.inventory(situation)
        self.assertFalse(situation.host.autostart)

    def test_launcher_without_run_is_a_solo_agent(self):
        fake = self.two_block_rex()
        block = park.inventory(self.situation(fake))["sessions"][0]["windows"][0]["blocks"][0]
        self.assertEqual(block["kind"], "solo_agent")
        self.assertIn("solo session", block["note"])


class ManifestPrivacyTests(ParkCase):
    """What a park manifest holds: no command line, and exactly the fields the README names."""

    SECRET = "--token EXAMPLE-SECRET-ARGUMENT fix the billing bug for customer Miller"

    def readme_fields(self):
        """{level: set of field names} from the list under "What ah01 reads" in README.md."""
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        fields = {}
        for level, title in (("manifest", "Top level"), ("session", "Per session"), ("window", "Per window"),
                             ("block", "Per block")):
            line = re.search(rf"^\s*- \*\*{title}:\*\* (.+)$", text, re.MULTILINE)
            self.assertIsNotNone(line, title)
            fields[level] = set(re.findall(r"`([a-z_]+)`", line.group(1)))
        return fields

    def manifests(self):
        """Inventories that together show every kind of block: conductor, shell, worker, solo agent
        with a note, a failed query, and a block that is no terminal."""
        payload = json.dumps({"host": "rex", "kind": "claude", "prompt": self.SECRET, "worker": "",
                              "model": "opus", "effort": "high", "prog": "ah01", "resume": None})
        ps = "\n".join(["  100     1    01:00 -zsh",
                        f"  200   100    00:30 claude /opt/tools/ah01/__main__.py --pty-run {payload}",
                        f"  300     1    05:00 deploy.sh {self.SECRET}"])
        busy = {("block", "call", "block:2", "process"): {"child": {"pid": 300, "name": "deploy.sh"},
                                                          "foreground": {"pid": 300, "name": "deploy.sh"}}}
        solo = self.two_block_rex(extra=busy)
        solo.ps = ps
        found = [park.inventory(self.situation(solo))]  # a launcher without a run: solo agent with a note
        _, bus = self.make_run()
        conductor = self.two_block_rex(extra=busy)
        conductor.ps = ps
        found.append(park.inventory(self.situation(conductor)))
        self.assertNotIn("memory_disabled", found[-1]["sessions"][0]["windows"][0]["blocks"][0])
        runs.update_manifest(bus, memory_disabled=True)
        core.registry_update(bus, lambda reg: reg.update({"block:1": {"name": "scout", "agent": "claude"}}))
        worker = self.two_block_rex(extra={
            ("block", "call", "block:2", "process"): Completed("", 1, "boom"),
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [dict(window("window:1", [("block:1", "scout", [0, 0, 0.5, 1]),
                                                     ("block:2", "", [0.5, 0, 0.25, 1]),
                                                     ("block:3", "", [0.75, 0, 0.25, 1])]))]}})
        worker.answers[("session", "inspect", "session:1")]["windows"][0]["layers"][0]["blocks"][2]["flavor"] = \
            "com.example.browser"
        worker.ps = ps.replace('"worker": ""', '"worker": "scout"')
        found.append(park.inventory(self.situation(worker)))
        self.assertIs(found[-1]["sessions"][0]["windows"][0]["blocks"][0]["memory_disabled"], True)
        with_board = self.two_block_rex(extra={
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [window("window:1", [("block:1", "ah01 · demo", [0, 0, 0.65, 1]),
                                                ("block:2", "board", [0.65, 0, 0.35, 1])])]},
            ("block", "call", "block:2", "process"): {"child": {"pid": 300, "name": "zsh"},
                                                      "foreground": {"pid": 301, "name": "python3.12"}}})
        with_board.ps = "\n".join([ps.splitlines()[0], ps.splitlines()[1], "  300     1    05:00 -zsh",
                                    f"  301   300    02:00 /opt/tools/bin/ah01 --board {bus}/board.md"])
        found.append(park.inventory(self.situation(with_board)))
        with_board.ps = with_board.ps.replace("--board " + bus + "/board.md", "--gallery " + bus + "/gallery.json")
        found.append(park.inventory(self.situation(with_board)))
        return found

    def test_no_command_line_reaches_the_manifest(self):
        for manifest in self.manifests():
            text = json.dumps(manifest)
            for leak in ("EXAMPLE-SECRET-ARGUMENT", "customer Miller", "deploy.sh", "--pty-run", "foreground_cmd",
                         "--board", "--gallery", "/opt/tools/bin/ah01 "):
                self.assertNotIn(leak, text)

    def test_written_manifest_holds_no_command_line(self):
        self.make_run()
        fake = self.two_block_rex()
        fake.ps += f"\n  300     1    05:00 -zsh {self.SECRET}"
        park.cmd_park("ah01", ["--no-stop"], self.situation(fake), io.StringIO())
        for name in os.listdir(park.park_dir(self.state)):
            with open(os.path.join(park.park_dir(self.state), name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("EXAMPLE-SECRET-ARGUMENT", text, name)
            self.assertNotIn("foreground_cmd", text, name)

    def test_readme_lists_exactly_the_stored_fields(self):
        stored = {"manifest": set(), "session": set(), "window": set(), "block": set()}
        kinds = set()
        for manifest in self.manifests():
            stored["manifest"] |= set(manifest)
            for session in manifest["sessions"]:
                stored["session"] |= set(session)
                for win in session["windows"]:
                    stored["window"] |= set(win)
                    for block in win["blocks"]:
                        stored["block"] |= set(block)
                        kinds.add((block["kind"], block.get("status")))
        for wanted in (("conductor", "idle"), ("worker", "idle"), ("solo_agent", "idle"), ("shell", None),
                       ("shell", "error"), ("other", None), ("board", None), ("gallery", None)):
            self.assertIn(wanted, kinds, "the scenarios no longer cover this kind of block")
        self.assertEqual(self.readme_fields(), stored)


class ParkCommandTests(ParkCase):
    def run_park(self, fake, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            code = park.cmd_park("ah01", list(argv), self.situation(fake), out)
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_writes_nothing_and_never_stops(self):
        self.make_run()
        fake = self.two_block_rex()
        code, out, _ = self.run_park(fake, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Dry run", out)
        self.assertIn("conv-123 (ctx)", out)
        self.assertFalse(os.path.exists(park.park_dir(self.state)))
        self.assertFalse(fake.sent("server", "stop"))

    def test_no_rex_call_of_park_may_start_the_server(self):
        self.make_run()
        for argv in (("--dry-run",), ("--dry-run", "--json"), ("--no-stop",), ()):
            fake = self.two_block_rex(state="working" if "--no-stop" in argv else "idle",
                                      extra={("server", "stop"): ""})
            code, _, _ = self.run_park(fake, *argv)
            self.assertEqual(code, 1 if "--no-stop" in argv else 0, argv)
            calls = [call for call in fake.calls if call[0] == "rex"]
            self.assertTrue(fake.sent("block", "call", "block:1", "process"), argv)
            self.assertTrue(fake.sent("block", "call", "block:2", "pwd"), argv)
            self.assertTrue(fake.sent("session", "inspect", "session:1"), argv)
            for call in calls:
                self.assertEqual(call[:2], ["rex", "--autostart=false"], f"{argv}: this call may start Rex: {call}")
                self.assertEqual(call.count("--autostart=false"), 1, call)
            self.assertEqual(bool(fake.sent("server", "stop")), argv == ())

    def test_environment_dry_run_counts(self):
        self.make_run()
        os.environ["AH01_DRY_RUN"] = "1"
        fake = self.two_block_rex()
        code, _, _ = self.run_park(fake)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(park.park_file(self.state)))
        self.assertFalse(fake.sent("server", "stop"))

    def test_json_output(self):
        self.make_run()
        code, out, _ = self.run_park(self.two_block_rex(), "--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"] and data["dry_run"])
        self.assertFalse(data["stops"])
        self.assertEqual((data["counts"]["conductor"], data["counts"]["shell"]), (1, 1))
        self.assertEqual(data["manifest"]["sessions"][0]["windows"][0]["blocks"][0]["kind"], "conductor")

    def test_refuses_to_stop_while_an_agent_works(self):
        self.make_run()
        fake = self.two_block_rex(state="working")
        code, out, err = self.run_park(fake)
        self.assertEqual(code, 1)
        self.assertIn("Rex is NOT stopped", err)
        self.assertIn("still working", err)
        self.assertTrue(os.path.isfile(park.park_file(self.state)))  # the manifest is saved all the same
        self.assertFalse(fake.sent("server", "stop"))

    def test_force_stops_despite_working_agent(self):
        self.make_run()
        fake = self.two_block_rex(state="working", extra={("server", "stop"): ""})
        code, out, err = self.run_park(fake, "--force")
        self.assertEqual(code, 0)
        self.assertIn("still working", out)
        self.assertEqual(fake.calls[-1][-2:], ["server", "stop"])

    def test_unclear_block_blocks_the_stop(self):
        self.make_run()
        fake = self.two_block_rex(extra={("block", "call", "block:2", "process"): Completed("", 1, "no answer")})
        code, _, err = self.run_park(fake)
        self.assertEqual(code, 1)
        self.assertIn("state unclear", err)
        self.assertFalse(fake.sent("server", "stop"))

    def test_no_stop_writes_manifest_with_mode_0600(self):
        self.make_run()
        fake = self.two_block_rex()
        code, out, _ = self.run_park(fake, "--no-stop")
        self.assertEqual(code, 0)
        self.assertIn("--no-stop", out)
        path = park.park_file(self.state)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(park.park_dir(self.state)).st_mode), 0o700)
        copies = [n for n in os.listdir(park.park_dir(self.state)) if park.COPY.match(n)]
        self.assertEqual(len(copies), 1)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(park.park_dir(self.state), copies[0])).st_mode), 0o600)
        self.assertEqual(load(path)["sessions"][0]["session_id"], "session:1")
        self.assertFalse(fake.sent("server", "stop"))

    def test_stop_is_the_very_last_call(self):
        self.make_run()
        fake = self.two_block_rex(extra={("server", "stop"): ""})
        code, out, _ = self.run_park(fake)
        self.assertEqual(code, 0)
        self.assertIn("being stopped", out)
        self.assertEqual(len(fake.sent("server", "stop")), 1)
        self.assertEqual(fake.calls[-1], ["rex", "--autostart=false", "server", "stop"])
        self.assertTrue(os.path.isfile(park.park_file(self.state)))

    def test_file_option_and_usage_error(self):
        self.make_run()
        target = os.path.join(self.tmp, "elsewhere", "park.json")
        code, _, _ = self.run_park(self.two_block_rex(), "--no-stop", "--file", target)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(park.park_file(self.state)))
        with self.assertRaises(core.UsageError):
            park.cmd_park("ah01", ["--bogus"], self.situation(Rex()), io.StringIO())

    def test_only_the_last_copies_stay(self):
        manifest = {"parked_ts": NOW, "sessions": []}
        for n in range(park.COPIES + 3):
            park.write_manifest(self.state, dict(manifest, parked_ts=NOW + n))
        copies = [n for n in os.listdir(park.park_dir(self.state)) if park.COPY.match(n)]
        self.assertEqual(len(copies), park.COPIES)

    def test_worker_is_refused_whatever_the_flags_say(self):
        self.make_run()
        for lang, text in (("en", "Refused: ah01 --park cannot be run from an ah01 worker (video-demo). "
                                  "Only the user or conductor may park and stop the Rex server."),
                           ("de", "Verweigert: ah01 --park darf nicht aus einem ah01-Worker (video-demo) "
                                  "ausgeführt werden. Nur der Nutzer oder Dirigent darf den Rex-Server "
                                  "parken und stoppen.")):
            os.environ["AH01_LANG"] = lang
            os.environ["AH01_WORKER"] = "video-demo"
            for argv in ((), ("--force",), ("--no-stop",), ("--dry-run",), ("--force", "--no-stop"),
                         ("--file", os.path.join(self.tmp, "own-park.json"))):
                with self.subTest(lang=lang, argv=argv):
                    fake = self.two_block_rex(extra={("server", "stop"): ""})
                    code, out, err = self.run_park(fake, *argv)
                    self.assertEqual(code, 1)
                    self.assertEqual(out, "")
                    self.assertEqual(err.strip(), text)
                    self.assertEqual([call for call in fake.calls if call[0] == "rex"], [])
                    self.assertFalse(fake.sent("server", "stop"))
                    self.assertFalse(os.path.exists(park.park_dir(self.state)))
                    self.assertFalse(os.path.exists(os.path.join(self.tmp, "own-park.json")))
                with self.subTest(lang=lang, argv=argv, json=True):
                    fake = self.two_block_rex(extra={("server", "stop"): ""})
                    code, out, err = self.run_park(fake, *argv, "--json")
                    data = json.loads(out)
                    self.assertEqual(code, 1)
                    self.assertEqual(err, "")
                    self.assertEqual((data["ok"], data["stops"], data["worker"]), (False, False, "video-demo"))
                    self.assertEqual(data["error"], text)
                    self.assertEqual([call for call in fake.calls if call[0] == "rex"], [])
                    self.assertFalse(os.path.exists(park.park_dir(self.state)))

    def test_blank_worker_variable_does_not_block_park(self):
        self.make_run()
        for value in ("", "   "):
            os.environ["AH01_WORKER"] = value
            code, out, err = self.run_park(self.two_block_rex(), "--dry-run")
            self.assertEqual((code, err), (0, ""), value)
            self.assertIn("Dry run", out)

    def test_german_report(self):
        self.make_run()
        os.environ["AH01_LANG"] = "de"
        code, out, _ = self.run_park(self.two_block_rex(), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1 Dirigenten", out)
        self.assertIn("0 Boards, 1 Shells/sonstige", out)
        self.assertIn("Probelauf", out)

    def board_window(self):
        """Conductor, the board block above a waiting shell: three blocks in one window."""
        _, bus = self.make_run()
        fake = self.two_block_rex(extra={
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [window("window:1", [("block:1", "ah01 · demo", [0, 0, 0.65, 1]),
                                                ("block:3", "board", [0.65, 0, 0.35, 0.25]),
                                                ("block:2", "", [0.65, 0.25, 0.35, 0.75])])]},
            ("block", "call", "block:3", "process"): {"child": {"pid": 400, "name": "zsh"},
                                                      "foreground": {"pid": 401, "name": "python3.12"}},
            ("block", "call", "block:3", "pwd"): {"pwd": self.tmp}})
        fake.ps += f"\n  400     1    05:00 -zsh\n  401   400    04:00 /venv/bin/ah01 --board {bus}/board.md"
        return bus, fake

    def test_board_is_counted_reported_and_stored_without_its_command_line(self):
        bus, fake = self.board_window()
        code, out, _ = self.run_park(fake, "--no-stop")
        self.assertEqual(code, 0)
        self.assertIn("3 blocks (1 conductors, 0 workers, 0 solo agents, 1 boards, 1 shells/other)", out)
        manifest = load(park.park_file(self.state))
        stored = manifest["sessions"][0]["windows"][0]["blocks"][1]
        self.assertEqual((stored["kind"], stored["board_path"]),
                         ("board", os.path.realpath(os.path.join(bus, "board.md"))))
        with open(park.park_file(self.state), encoding="utf-8") as handle:
            self.assertNotIn("--board", handle.read())
        self.assertFalse(fake.sent("block", "call", "block:3", "program_status"))   # a board has no turn

    def test_board_never_keeps_rex_from_stopping(self):
        _, fake = self.board_window()
        fake.answers[("server", "stop")] = ""
        code, out, _ = self.run_park(fake)
        self.assertEqual(code, 0)
        self.assertEqual(fake.calls[-1][-2:], ["server", "stop"])
        self.assertNotIn("still working", out)


class TmpWorkWarningTests(ParkCase):
    """--park warns (never blocks) while work data of a parked run still lies in a folder a restart empties.
    /tmp/ah01-work is replaced by a test folder, so no test touches the real /tmp."""

    def setUp(self):
        super().setUp()
        self.legacy_base = os.path.join(self.tmp, "legacy-tmp", "ah01-work")
        patcher = mock.patch.object(runs, "LEGACY_WORK_ROOT", self.legacy_base)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_park(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err):
            code = park.cmd_park("ah01", list(argv), self.situation(self.two_block_rex()), out)
        return code, out.getvalue(), err.getvalue()

    def test_non_empty_legacy_tmp_work_folder_is_warned_about(self):
        run_id, bus = self.make_run()
        legacy = os.path.join(self.legacy_base, run_id)
        self.write(os.path.join(legacy, "wt-builder", "unsaved.txt"), "x\n")
        code, out, err = self.run_park("--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual(data["tmp_work_warnings"],
                         [{"path": legacy, "entries": 1, "kind": "legacy", "run_id": run_id}])
        code, out, err = self.run_park("--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("WARNING: work data in a temporary folder, a restart deletes it:", out)
        self.assertIn(f"{legacy} (entries: 1)", out)
        self.assertIn(runs.default_work_root(), out)
        os.environ["AH01_LANG"] = "de"
        _, out, _ = self.run_park("--dry-run")
        self.assertIn("WARNUNG: Arbeitsdaten in einem temporären Ordner, ein Neustart löscht sie:", out)

    def test_empty_legacy_folder_and_persistent_work_dir_give_no_warning(self):
        run_id, bus = self.make_run()
        del os.environ["AH01_WORK_ROOT"]
        os.makedirs(os.path.join(self.legacy_base, run_id))
        self.write(os.path.join(runs.work_dir(bus), "wt-builder", "kept.txt"), "x\n")
        self.assertTrue(runs.work_dir(bus).startswith(os.path.join(self.state, "work") + os.sep))
        # The test state itself lies in a temporary folder: only the legacy base counts as temporary here.
        with mock.patch.object(park, "_temp_roots", return_value=[os.path.realpath(self.legacy_base)]):
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual((code, json.loads(out)["tmp_work_warnings"]), (0, []))
            _, out, _ = self.run_park("--dry-run")
            self.assertNotIn("WARNING", out)

    def test_explicit_work_root_in_a_temp_folder_with_data_is_warned_about(self):
        run_id, bus = self.make_run()
        root = os.path.join(self.tmp, "work")
        os.environ["AH01_WORK_ROOT"] = root
        with mock.patch.object(park, "_temp_roots", return_value=[os.path.realpath(self.tmp)]):
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual(json.loads(out)["tmp_work_warnings"], [])   # still empty
            self.write(os.path.join(runs.work_dir(bus), "build.log"), "x\n")
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual((code, json.loads(out)["tmp_work_warnings"]),
                             (0, [{"path": root, "entries": 1, "kind": "work_root", "run_id": None}]))
        with mock.patch.object(park, "_temp_roots", return_value=[os.path.realpath(os.path.join(self.tmp, "x"))]):
            _, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual(json.loads(out)["tmp_work_warnings"], [])   # a root outside the temp folders

    def test_temporary_target_behind_a_symlinked_work_root_is_warned_about(self):
        run_id, bus = self.make_run()
        real_root = os.path.join(self.tmp, "temp-area", "work")
        self.write(os.path.join(real_root, run_id, "build.log"), "x\n")
        link = os.path.join(self.tmp, "stable", "work-link")
        os.makedirs(os.path.dirname(link))
        os.symlink(real_root, link)
        os.environ["AH01_WORK_ROOT"] = link
        temp = [os.path.realpath(os.path.join(self.tmp, "temp-area"))]
        with mock.patch.object(park, "_temp_roots", return_value=temp):
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual((code, json.loads(out)["tmp_work_warnings"]),
                             (0, [{"path": link, "entries": 1, "kind": "work_root", "run_id": None}]))
            # A broken link and an empty target give no warning and no exception.
            os.unlink(link)
            os.symlink(os.path.join(self.tmp, "temp-area", "gone"), link)
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual((code, json.loads(out)["tmp_work_warnings"]), (0, []))
        self.assertTrue(os.path.isfile(os.path.join(real_root, run_id, "build.log")), "the warning only reads")

    def test_temporary_state_dir_with_data_in_the_default_work_root_is_warned_about(self):
        run_id, bus = self.make_run()
        del os.environ["AH01_WORK_ROOT"]
        root = runs.default_work_root()
        temp = [os.path.realpath(self.state)]
        with mock.patch.object(park, "_temp_roots", return_value=temp):
            code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual(json.loads(out)["tmp_work_warnings"], [])   # no work data yet
            self.write(os.path.join(runs.work_dir(bus), "notes.txt"), "x\n")
            # The legacy folder of the same run lies inside it as well: reported once, not twice.
            with mock.patch.object(runs, "LEGACY_WORK_ROOT", root):
                code, out, _ = self.run_park("--dry-run", "--json")
            self.assertEqual((code, json.loads(out)["tmp_work_warnings"]),
                             (0, [{"path": root, "entries": 1, "kind": "work_root", "run_id": None}]))
        # The same for a temporary $XDG_STATE_HOME without $AH01_STATE_DIR.
        xdg = os.path.join(self.tmp, "xdg")
        env = {"HOME": self.home, "XDG_STATE_HOME": xdg}
        empty = {"sessions": []}
        with mock.patch.object(park, "_temp_roots", return_value=[os.path.realpath(xdg)]):
            self.assertEqual(park.tmp_work_warnings(empty, env), [])
            self.write(os.path.join(xdg, "ah01", "work", run_id, "a.txt"), "x\n")
            self.assertEqual(park.tmp_work_warnings(empty, env),
                             [{"path": os.path.join(xdg, "ah01", "work"), "entries": 1, "kind": "work_root",
                               "run_id": None}])

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_unreadable_temporary_work_root_gives_no_exception(self):
        run_id, bus = self.make_run()
        root = os.path.join(self.tmp, "work")
        os.environ["AH01_WORK_ROOT"] = root
        self.write(os.path.join(root, run_id, "x.txt"), "x\n")
        if os.geteuid() == 0:
            self.skipTest("root reads every folder")
        os.chmod(root, 0)
        try:
            with mock.patch.object(park, "_temp_roots", return_value=[os.path.realpath(self.tmp)]):
                code, out, _ = self.run_park("--dry-run", "--json")
        finally:
            os.chmod(root, 0o700)
        self.assertEqual((code, json.loads(out)["tmp_work_warnings"]), (0, []))

    def test_warning_never_blocks_parking(self):
        run_id, _ = self.make_run()
        self.write(os.path.join(self.legacy_base, run_id, "file.txt"), "x\n")
        fake = self.two_block_rex(extra={("server", "stop"): ""})
        out = io.StringIO()
        code = park.cmd_park("ah01", [], self.situation(fake), out)
        self.assertEqual(code, 0)
        self.assertIn("WARNING", out.getvalue())
        self.assertTrue(fake.sent("server", "stop"))


class GeometryTests(ParkCase):
    def test_split_tree_of_three_blocks(self):
        a, b, c = ({"block_id": name} for name in "abc")
        tree = park._build_split_tree([(c, (0.65, 0.25, 0.35, 0.75)), (a, (0.0, 0.0, 0.65, 1.0)),
                                       (b, (0.65, 0.0, 0.35, 0.25))])
        self.assertEqual(tree["axis"], "x")
        self.assertEqual(tree["before"]["leaf"], a)
        self.assertEqual(tree["after"]["axis"], "y")
        self.assertEqual(tree["after"]["before"]["leaf"], b)
        self.assertEqual(tree["after"]["after"]["leaf"], c)
        self.assertEqual(park._first_leaf(tree), a)
        self.assertEqual(park._all_leaves(tree), [a, b, c])
        self.assertEqual(park._present_leaves(tree, {"b": ("today-b", False)}),
                         [(b, (0.65, 0.0, 0.35, 0.25), "today-b")])

    def test_split_ratio_and_rect(self):
        self.assertEqual(park.split_ratio(0.35), 35)
        self.assertEqual(park.split_ratio(0.01), 10)
        self.assertEqual(park.split_ratio(0.99), 90)
        self.assertEqual(park.split_ratio(50), 50)
        self.assertEqual(park._norm_rect({"x": 0, "y": 0, "width": 1, "height": 0.5}), (0.0, 0.0, 1.0, 0.5))
        self.assertIsNone(park._norm_rect({"x": 0, "y": 0, "w": 0, "h": 1}))
        self.assertIsNone(park._norm_rect(None))


class StartCommandTests(ParkCase):
    def test_resume_all_honors_saved_and_live_memory_flag(self):
        situation = self.situation(Rex())
        bus = os.path.join(self.state, "runs", "r1")
        os.makedirs(bus)
        block = dict(kind="conductor", agent="claude", bus_dir=bus)
        self.assertIn("--no-memory", park.start_command(situation, dict(block, memory_disabled=True), "ah01"))
        runs.write_manifest(bus, {"memory_disabled": True})
        worker = dict(block, kind="worker", worker_name="coder")
        self.assertIn("--no-memory", park.start_command(situation, worker, "ah01"))

    def test_conductor_worker_and_solo(self):
        situation = self.situation(Rex())
        bus = os.path.join(self.state, "runs", "r1")
        conductor = {"kind": "conductor", "agent": "claude", "model": "opus", "effort": "high", "bus_dir": bus,
                     "conversation_id": "conv-1", "cwd": self.tmp}
        self.assertEqual(park.start_command(situation, conductor, "/venv/bin/ah01"),
                         f"cd {shlex.quote(self.tmp)} && /venv/bin/ah01 --agent claude --model opus --effort high "
                         f"--bus {shlex.quote(bus)} --resume-session conv-1")
        worker = {"kind": "worker", "agent": "codex", "worker_name": "scout", "bus_dir": bus, "effort": "bogus",
                  "conversation_id": "", "cwd": "/does/not/exist"}
        self.assertEqual(park.start_command(situation, worker, "/venv/bin/ah01"),
                         f"/venv/bin/ah01 --worker scout --kind codex --bus {shlex.quote(bus)}")
        solo = park.start_command(situation, {"kind": "solo_agent", "agent": "claude", "conversation_id": "s-1",
                                              "cwd": ""}, "/venv/bin/ah01")
        self.assertTrue(solo.endswith("--resume s-1"), solo)
        self.assertNotIn("ah01", os.path.basename(solo.split()[0]))
        self.assertIsNone(park.start_command(situation, {"kind": "shell"}, "/venv/bin/ah01"))
        self.assertIsNone(park.start_command(situation, {"kind": "other"}, "/venv/bin/ah01"))

    def test_board(self):
        situation = self.situation(Rex())
        block = {"kind": "board", "board_path": "/runs/my run/board.md", "cwd": self.tmp}
        self.assertEqual(park.start_command(situation, block, "/venv/bin/ah01"),
                         "/venv/bin/ah01 --board '/runs/my run/board.md'")   # no cd: the path is absolute
        self.assertIsNone(park.start_command(situation, {"kind": "board", "board_path": ""}, "/venv/bin/ah01"))
        self.assertIsNone(park.start_command(situation, {"kind": "board"}, "/venv/bin/ah01"))
        self.assertEqual(list(park.ORDER), ["board", "gallery", "conductor", "worker", "solo_agent"])

    def test_run_problem(self):
        _, bus = self.make_run()
        self.assertIsNone(park.run_problem({"kind": "conductor", "bus_dir": bus}, self.state))
        self.assertIsNone(park.run_problem({"kind": "solo_agent"}, self.state))
        missing = os.path.join(self.state, "runs", "gone")
        self.assertIn("missing", park.run_problem({"kind": "worker", "bus_dir": missing}, self.state))
        self.assertIn("missing", park.run_problem({"kind": "conductor", "bus_dir": ""}, self.state))
        os.unlink(os.path.join(bus, runs.MANIFEST))
        self.assertIn("manifest", park.run_problem({"kind": "conductor", "bus_dir": bus}, self.state))
        # A bus directory outside runs/ that was named explicitly only has to exist.
        self.assertIsNone(park.run_problem({"kind": "conductor", "bus_dir": self.tmp}, self.state))


class ResumeTests(ParkCase):
    def parked(self, bus, blocks=None, instance="instance-A"):
        """A hand-written park manifest: one session, one window."""
        blocks = blocks or [
            {"block_id": "block:1", "label": "ah01 · demo", "kind": "conductor", "agent": "claude",
             "model": "opus", "effort": "high", "bus_dir": bus, "run_id": os.path.basename(bus),
             "conversation_id": "conv-1", "cwd": self.tmp, "rect": {"x": 0, "y": 0, "w": 0.65, "h": 1}},
            {"block_id": "block:2", "label": "scout", "kind": "worker", "agent": "codex", "worker_name": "scout",
             "model": None, "effort": None, "bus_dir": bus, "run_id": os.path.basename(bus),
             "conversation_id": UUID, "cwd": self.tmp, "rect": {"x": 0.65, "y": 0, "w": 0.35, "h": 0.5}},
            {"block_id": "block:3", "label": "", "kind": "shell", "cwd": self.tmp,
             "foreground_cmd": "rm -rf build", "rect": {"x": 0.65, "y": 0.5, "w": 0.35, "h": 0.5}},
        ]
        parked_ts = time.time()
        manifest = {"schema_version": park.SCHEMA_VERSION, "host": "rex", "parked_ts": parked_ts,
                    "parked_at": runs.iso(parked_ts), "server_instance": instance, "own_block": "",
                    "launcher": "/venv/bin/ah01", "process_table": True,
                    "sessions": [{"session_id": "session:1", "label": "work", "active_window_id": "window:1",
                                  "cwd": self.tmp,
                                  "windows": [{"window_id": "window:1", "label": "main", "index": 0,
                                               "focused_block_id": "block:1", "cwd": self.tmp, "blocks": blocks}]}]}
        self.write(park.park_file(self.state), json.dumps(manifest))
        return manifest

    def rex(self, blocks, processes, extra=None):
        answers = {
            ("session", "ls"): {"sessions": [{"session_id": "session:1", "label": "work"}]},
            ("session", "inspect", "session:1"): {
                "label": "work", "active_window_id": "window:1",
                "windows": [window("window:1", [(b, "", [0, 0, 1, 1]) for b in blocks])]},
            ("api", "call", "server.status"): {"instance_id": "instance-B"},
            ("send",): "", ("send-key",): "",
        }
        for block, proc in processes.items():
            answers[("block", "call", block, "process")] = proc
            answers[("block", "call", block, "pwd")] = {"pwd": self.tmp}
        answers.update(extra or {})
        return Rex(answers)

    def run_resume(self, fake, *argv):
        out, err = io.StringIO(), io.StringIO()
        os.environ["AH01_EXECUTABLE"] = "/venv/bin/ah01"
        with contextlib.redirect_stderr(err):
            code = park.cmd_resume_all("ah01", list(argv), self.situation(fake), out)
        return code, out.getvalue()

    SHELL = {"child": {"pid": 1, "name": "zsh"}, "foreground": {"pid": 1, "name": "zsh"}}

    def test_dry_run_plans_commands_and_sends_nothing(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus)
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        code, out = self.run_resume(fake, "--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["dry_run"])
        by_block = {entry["parked_as"]: entry for entry in data["blocks"]}
        self.assertEqual(by_block["block:1"]["status"], "resumed")
        self.assertIn(f"--agent claude --model opus --effort high --bus {shlex.quote(bus)} --resume-session conv-1",
                      by_block["block:1"]["text"])
        self.assertEqual(by_block["block:2"]["status"], "resumed")
        self.assertIn(f"--worker scout --kind codex --bus {shlex.quote(bus)} --resume-session {UUID}", by_block["block:2"]["text"])
        self.assertTrue(by_block["block:2"]["block_id"].startswith("block:new"))  # a planned block, not a real one
        self.assertEqual(by_block["block:3"]["status"], "untouched")
        self.assertFalse(fake.sent("send"))
        self.assertFalse(fake.sent("send-key"))
        self.assertFalse(fake.sent("split"))
        self.assertFalse(os.path.exists(os.path.join(park.park_dir(self.state), park.STATE_FILE)))

    def test_a_parked_solo_pi_is_left_untouched_and_never_typed(self):
        """Review of e264244: neither a dry nor a real resume sends a `pi` command, with or without opt-in."""
        for opt_in in (False, True):
            self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n' if opt_in else "")
            config._cache.clear()
            self.parked("", [{"block_id": "block:1", "label": "", "kind": "solo_agent", "agent": "pi",
                              "model": "ollama/qwen3:32b", "effort": None, "conversation_id": "", "cwd": self.tmp,
                              "started_directly": False, "rect": None}])
            for argv in (("--dry-run", "--json"), ("--json",)):
                with self.subTest(opt_in=opt_in, argv=argv):
                    fake = self.rex(["block:1"], {"block:1": self.SHELL})
                    code, out = self.run_resume(fake, *argv)
                    entry = json.loads(out)["blocks"][0]
                    self.assertEqual((code, entry["status"]), (0, "untouched"))
                    self.assertFalse(fake.sent("send"))
                    self.assertNotIn("pi --", out)

    def test_dry_run_never_lets_rex_start_its_server(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus)
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        code, _ = self.run_resume(fake, "--dry-run", "--json")
        self.assertEqual(code, 0)
        calls = [argv for argv in fake.calls if argv[0] == "rex"]
        self.assertTrue(fake.sent("session", "ls"))
        for argv in fake.sent("session", "ls") + fake.sent("api", "call", "server.status"):
            self.assertIn("--autostart=false", argv)
        for argv in calls:
            self.assertNotIn("--timeout", argv, "only the autostarting query carries a start timeout")
        # The real run is the one that may start Rex.
        self.parked("", [{"block_id": "block:3", "label": "", "kind": "shell", "cwd": self.home, "rect": None}])
        fake = self.rex(["block:3"], {"block:3": self.SHELL})
        self.assertEqual(self.run_resume(fake, "--json")[0], 0)
        self.assertNotIn("--autostart=false", fake.sent("session", "ls")[0])
        self.assertIn("--timeout", fake.sent("session", "ls")[0])

    def test_dry_run_forbids_the_autostart_in_every_rex_call_also_for_existing_blocks(self):
        # All three parked blocks still exist, so the preview asks Rex about each of them (process, and
        # the folder of the shell). Rex could stop between two of these questions: none may start it.
        _, bus = self.make_run(conversation=None)
        self.parked(bus)
        fake = self.rex(["block:1", "block:2", "block:3"],
                        {"block:1": self.SHELL, "block:2": self.SHELL, "block:3": self.SHELL},
                        extra={("block", "call", "block:3", "pwd"): {"pwd": self.home}})
        code, out = self.run_resume(fake, "--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        by_block = {entry["parked_as"]: entry for entry in data["blocks"]}
        self.assertEqual({bid: entry["block_id"] for bid, entry in by_block.items()},
                         {"block:1": "block:1", "block:2": "block:2", "block:3": "block:3"},
                         "the existing blocks are used, nothing is planned as new")
        self.assertEqual((by_block["block:1"]["status"], by_block["block:2"]["status"], by_block["block:3"]["status"]),
                         ("resumed", "resumed", "cd"))
        calls = [argv for argv in fake.calls if argv[0] == "rex"]
        asked = {(argv[argv.index("-b") + 1], argv[-1]) for argv in fake.sent("block", "call")}
        self.assertEqual(asked, {("block:1", "process"), ("block:2", "process"), ("block:3", "process"),
                                 ("block:3", "pwd")})
        for words in (("session", "ls"), ("session", "inspect"), ("api", "call", "server.status")):
            self.assertTrue(fake.sent(*words), words)
        for argv in calls:
            self.assertEqual(argv[:2], ["rex", "--autostart=false"], f"this call may start the Rex server: {argv}")
            self.assertEqual(argv.count("--autostart=false"), 1, argv)
        self.assertEqual(len(calls), len(fake.sent("session", "ls")) + len(fake.sent("session", "inspect"))
                         + len(fake.sent("api", "call", "server.status")) + len(fake.sent("block", "call")),
                         "no other kind of Rex call is part of the preview")
        self.assertFalse(fake.sent("send"))
        self.assertFalse(fake.sent("send-key"))

    def focus_calls(self, whoami=None, **env):
        """A real --resume-all of two parked shells whose parked focus (block:2) differs from today's
        (block:1). Returns (focus calls, whoami calls)."""
        for name in ("REX_SESSION", "REX_BLOCK", "REX_WINDOW_ID"):
            os.environ.pop(name, None)
        os.environ.update(env)
        manifest = self.parked("", [
            {"block_id": "block:1", "label": "", "kind": "shell", "cwd": self.tmp,
             "rect": {"x": 0, "y": 0, "w": 0.5, "h": 1}},
            {"block_id": "block:2", "label": "", "kind": "shell", "cwd": self.tmp,
             "rect": {"x": 0.5, "y": 0, "w": 0.5, "h": 1}}])
        manifest["sessions"][0]["windows"][0]["focused_block_id"] = "block:2"
        self.write(park.park_file(self.state), json.dumps(manifest))
        extra = {("api", "call", "session.focus_block"): "{}", ("api", "call", "session.focus_window"): "{}"}
        if whoami is not None:
            extra[("whoami",)] = whoami
        fake = self.rex(["block:1", "block:2"], {"block:1": self.SHELL, "block:2": self.SHELL}, extra=extra)
        code, _ = self.run_resume(fake, "--json")
        self.assertEqual(code, 0)
        return fake.sent("api", "call", "session.focus_block"), fake.sent("whoami")

    def test_focus_is_restored_in_a_session_the_call_does_not_run_in(self):
        focus, asked = self.focus_calls()
        self.assertEqual(len(focus), 1)
        self.assertEqual((focus[0][focus[0].index("-s") + 1], json.loads(focus[0][-1])),
                         ("session:1", {"block_id": "block:2"}))
        self.assertEqual(asked, [], "outside of Rex nobody is asked")
        focus, _ = self.focus_calls(REX_SESSION="session:other")
        self.assertEqual(len(focus), 1)

    def test_own_session_keeps_its_focus_with_the_inherited_session_alone(self):
        focus, asked = self.focus_calls(REX_SESSION="session:1")
        self.assertEqual((focus, asked), ([], []))

    def test_own_session_is_found_through_the_block_when_the_tab_has_moved(self):
        here = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:1"}
        # Only REX_BLOCK is set: the session of the calling block comes from Rex, asked without autostart.
        focus, asked = self.focus_calls(here, REX_BLOCK="block:1")
        self.assertEqual(focus, [], "the user reads the report in this session: its focus stays")
        self.assertEqual(asked, [["rex", "--autostart=false", "whoami", "--json"]], "asked exactly once")
        # REX_SESSION is left over from the session the tab came from.
        focus, asked = self.focus_calls(here, REX_SESSION="session:before", REX_BLOCK="block:1")
        self.assertEqual((focus, len(asked)), ([], 1))
        # The other way round: the inherited value names the parked session, but the block is elsewhere today.
        elsewhere = dict(here, session_id="session:9")
        focus, _ = self.focus_calls(elsewhere, REX_SESSION="session:1", REX_BLOCK="block:1")
        self.assertEqual(len(focus), 1)

    def test_own_session_falls_back_to_the_inherited_one_without_an_answer_for_the_block(self):
        for answer in (Completed("", returncode=1, stderr="no server"), {},
                       {"session_id": "session:9", "window_id": "window:9", "block_id": "block:other"}):
            focus, asked = self.focus_calls(answer, REX_SESSION="session:1", REX_BLOCK="block:1")
            self.assertEqual((focus, len(asked)), ([], 1), answer)

    def test_real_resume_does_not_carry_the_dry_run_switch_into_its_block_calls(self):
        self.parked("", [{"block_id": "block:3", "label": "", "kind": "shell", "cwd": self.home, "rect": None}])
        fake = self.rex(["block:3"], {"block:3": self.SHELL})
        situation = self.situation(fake)
        situation.host.autostart = False  # left over from a preview with the same host
        out = io.StringIO()
        self.assertEqual(park.cmd_resume_all("ah01", ["--json"], situation, out), 0)
        self.assertTrue(situation.host.autostart)
        self.assertNotIn("--autostart=false", fake.sent("session", "ls")[0])
        self.assertTrue(fake.sent("block", "call", "block:3", "process"))
        for argv in fake.sent("block", "call"):
            self.assertNotIn("--autostart=false", argv)

    def test_dry_run_with_a_stopped_server_previews_from_the_manifest_alone(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus)
        fake = Rex({("--autostart=false", "session", "ls"): Completed("", 1, "server is not running"),
                    ("--autostart=false", "api", "call", "server.status"): Completed("", 1, "server is not running")})
        os.environ["AH01_DRY_RUN"] = "1"  # the environment switch counts like --dry-run
        code, out = self.run_resume(fake, "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["dry_run"])
        self.assertEqual([argv for argv in fake.calls if argv[0] == "rex" and "--autostart=false" not in argv], [],
                         "every Rex call of the preview forbids the autostart")
        self.assertEqual(len(data["warnings"]), 1)
        self.assertIn("Rex is not running and a dry run never starts it", data["warnings"][0])
        self.assertEqual({entry["status"] for entry in data["blocks"] if entry["kind"] != "shell"}, {"resumed"})
        self.assertTrue(all(entry["block_id"].startswith("block:new") for entry in data["blocks"]))

    def test_dry_run_report_text(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus)
        code, out = self.run_resume(self.rex(["block:1"], {"block:1": self.SHELL}), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("dry run, nothing sent", out)
        self.assertIn("1 conductors, 1 workers, 0 solo agents and 0 boards resumed", out)

    def test_resume_sends_once_and_binds_the_run(self):
        run_id, bus = self.make_run(block_id="block:old", window_id="window:old", conversation=None)
        manifest = self.parked(bus)
        manifest["sessions"][0]["windows"][0]["blocks"] = manifest["sessions"][0]["windows"][0]["blocks"][:1]
        self.write(park.park_file(self.state), json.dumps(manifest))
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        code, out = self.run_resume(fake)
        self.assertEqual(code, 0)
        sends = fake.sent("send", "block:1")
        self.assertEqual(len(sends), 1)
        self.assertIn("--resume-session conv-1", sends[0][-1])
        self.assertEqual(len(fake.sent("send-key", "block:1", "enter")), 1)
        self.assertEqual(runs.read_manifest(bus)["conductor_block_id"], "block:1")
        self.assertEqual(runs.read_binding(self.state, "window:1")["bus_dir"], bus)
        state = load(os.path.join(park.park_dir(self.state), park.STATE_FILE))
        self.assertEqual(state["blocks"]["block:1"]["status"], "resumed")
        self.assertEqual(state["restore_instance"], "instance-B")
        # A second call right after: the agent is still coming up, the line is never typed twice.
        code, out = self.run_resume(fake)
        self.assertEqual(code, 0)
        self.assertEqual(len(fake.sent("send", "block:1")), 1)
        self.assertIn("already running", out)

    def test_running_agent_is_left_alone(self):
        _, bus = self.make_run(conversation=None)
        manifest = self.parked(bus)
        manifest["sessions"][0]["windows"][0]["blocks"] = manifest["sessions"][0]["windows"][0]["blocks"][:1]
        self.write(park.park_file(self.state), json.dumps(manifest))
        agent = {"child": {"pid": 1, "name": "zsh"}, "foreground": {"pid": 2, "name": "claude"}}
        fake = self.rex(["block:1"], {"block:1": agent})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["blocks"][0]["status"], "already_running")
        self.assertFalse(fake.sent("send"))

    BOARD_PROCESS = {"child": {"pid": 1, "name": "zsh"},
                     "foreground": {"pid": 2, "name": "python3.12", "script": "/venv/bin/ah01",
                                    "argv": ["/venv/bin/ah01", "--board", "/x/board.md"]}}

    def board_and_conductor(self, bus):
        return [
            {"block_id": "block:1", "label": "ah01 · demo", "kind": "conductor", "agent": "claude", "model": None,
             "effort": None, "bus_dir": bus, "run_id": os.path.basename(bus), "conversation_id": "conv-1",
             "cwd": self.tmp, "rect": {"x": 0, "y": 0, "w": 0.65, "h": 1}},
            {"block_id": "block:2", "label": "board", "kind": "board", "cwd": "/folder/that/is/gone",
             "board_path": os.path.join(bus, "board.md"), "rect": {"x": 0.65, "y": 0, "w": 0.35, "h": 1}},
        ]

    def test_board_is_started_again_in_its_waiting_shell_before_the_conductor(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus))
        fake = self.rex(["block:1", "block:2"], {"block:1": self.SHELL, "block:2": self.SHELL})
        code, out = self.run_resume(fake)
        self.assertEqual(code, 0, out)
        sends = [(call[call.index("-b") + 1], call[-1]) for call in fake.sent("send")]
        self.assertEqual(sends[0], ("block:2", f"/venv/bin/ah01 --board {shlex.quote(os.path.join(bus, 'board.md'))}"))   # the board first
        self.assertEqual(sends[1][0], "block:1")
        self.assertIn("1 conductors, 0 workers, 0 solo agents and 1 boards resumed, 0 were already running", out)
        self.assertIn("work / main / board: Board resumed", out)
        self.assertNotIn("is missing", out)     # the folder of a board does not matter, its path is absolute
        # Right after: nothing is typed a second time.
        code, out = self.run_resume(fake)
        self.assertEqual(len(fake.sent("send", "block:2")), 1)

    def test_gallery_resumes_in_its_shell_and_skips_a_running_viewer(self):
        _, bus = self.make_run(conversation=None)
        block = self.board_and_conductor(bus)[1]
        block.update(kind="gallery", label="gallery", gallery_path="/draft/gallery one.json")
        del block["board_path"]
        self.parked(bus, [block])
        running = {"foreground": {"pid": 10, "script": "/venv/bin/ah01",
                                  "args": ["--gallery", block["gallery_path"]]}}
        fake = self.rex(["block:2"], {"block:2": running})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual((code, json.loads(out)["blocks"][0]["status"]), (0, "already_running"))
        self.assertFalse(fake.sent("send"))
        fake = self.rex(["block:2"], {"block:2": self.SHELL})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual((code, json.loads(out)["blocks"][0]["status"]), (0, "resumed"))
        self.assertEqual(fake.sent("send", "block:2")[0][-1], "/venv/bin/ah01 --gallery '/draft/gallery one.json'")

    def test_running_board_is_left_alone(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus)[1:])
        fake = self.rex(["block:2"], {"block:2": self.BOARD_PROCESS})
        code, out = self.run_resume(fake, "--json")
        entry = json.loads(out)["blocks"][0]
        self.assertEqual((code, entry["kind"], entry["status"]), (0, "board", "already_running"))
        self.assertFalse(fake.sent("send"))

    def test_board_in_the_block_of_a_parked_agent_is_never_typed_into(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus)[:1])
        fake = self.rex(["block:1"], {"block:1": self.BOARD_PROCESS})
        code, out = self.run_resume(fake, "--json")
        entry = json.loads(out)["blocks"][0]
        self.assertEqual((entry["kind"], entry["status"]), ("conductor", "busy"))
        self.assertFalse(fake.sent("send"))

    def test_agent_or_another_program_in_the_board_block_is_left_alone(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus)[1:])
        agent = {"child": {"pid": 1, "name": "zsh"}, "foreground": {"pid": 2, "name": "claude"}}
        for process, status in ((agent, "already_running"), ({"foreground": {"pid": 9, "name": "vim"}}, "busy")):
            fake = self.rex(["block:2"], {"block:2": process})
            code, out = self.run_resume(fake, "--json")
            self.assertEqual(json.loads(out)["blocks"][0]["status"], status)
            self.assertFalse(fake.sent("send"))

    def test_board_without_a_known_file_is_not_started(self):
        blocks = [{"block_id": "block:2", "label": "board", "kind": "board", "cwd": self.tmp, "board_path": "",
                   "rect": None}]
        self.parked("", blocks)
        fake = self.rex(["block:2"], {"block:2": self.SHELL})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual((code, json.loads(out)["blocks"][0]["status"]), (0, "untouched"))
        self.assertFalse(fake.sent("send"))

    def test_missing_board_block_is_created_again_with_its_label(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus))
        fake = self.rex(["block:1"], {"block:1": self.SHELL, "block:new": self.SHELL},
                        extra={("split",): {"block_ids": ["block:new"]}})
        code, out = self.run_resume(fake)
        self.assertEqual(code, 0, out)
        split = fake.sent("split")[0]
        self.assertEqual(split[split.index("--label") + 1], "board")
        self.assertIn("--focus=false", split)
        self.assertEqual([call[-1] for call in fake.sent("send", "block:new")],
                         [f"/venv/bin/ah01 --board {shlex.quote(os.path.join(bus, 'board.md'))}"])

    def test_german_resume_report_names_the_boards(self):
        _, bus = self.make_run(conversation=None)
        self.parked(bus, self.board_and_conductor(bus))
        os.environ["AH01_LANG"] = "de"
        code, out = self.run_resume(self.rex(["block:1", "block:2"], {"block:1": self.SHELL, "block:2": self.SHELL}),
                                    "--dry-run")
        self.assertIn("1 Dirigenten, 0 Worker, 0 Solo-Agenten und 1 Boards aufgenommen", out)
        self.assertIn("board: Board wieder aufgenommen", out)

    def test_shell_block_only_gets_its_folder_back(self):
        blocks = [{"block_id": "block:3", "label": "", "kind": "shell", "cwd": self.home,
                   "foreground_cmd": "rm -rf build", "rect": None}]
        self.parked("", blocks)
        fake = self.rex(["block:3"], {"block:3": self.SHELL})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["blocks"][0]["status"], "cd")
        sends = fake.sent("send", "block:3")
        self.assertEqual([call[-1] for call in sends], [f"cd {shlex.quote(self.home)}"])
        self.assertFalse(any("rm -rf" in " ".join(call) for call in fake.calls))

    def test_busy_block_and_missing_run(self):
        missing = os.path.join(self.state, "runs", "gone")
        blocks = [
            {"block_id": "block:1", "label": "", "kind": "conductor", "agent": "claude", "bus_dir": missing,
             "conversation_id": "c", "cwd": self.tmp, "rect": None},
            {"block_id": "block:2", "label": "", "kind": "solo_agent", "agent": "agy", "conversation_id": "c2",
             "cwd": self.tmp, "rect": None},
        ]
        self.parked("", blocks)
        fake = self.rex(["block:1", "block:2"],
                        {"block:1": self.SHELL, "block:2": {"foreground": {"pid": 9, "name": "vim"}}})
        code, out = self.run_resume(fake, "--json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        by_block = {entry["parked_as"]: entry["status"] for entry in data["blocks"]}
        self.assertEqual(by_block, {"block:1": "refused", "block:2": "busy"})
        self.assertFalse(fake.sent("send"))

    def test_missing_or_foreign_manifest(self):
        with self.assertRaises(core.HostError):
            park.cmd_resume_all("ah01", ["--file", park.park_file(self.state)], self.situation(Rex()), io.StringIO())
        self.write(park.park_file(self.state), json.dumps({"schema_version": 99, "sessions": []}))
        with self.assertRaises(core.HostError):
            park.cmd_resume_all("ah01", [], self.situation(Rex()), io.StringIO())

    def pane(self, bid, agent="codex", conversation=UUID, seen=NOW, cwd=None):
        path = os.path.join(self.state, "hook-state", "pane-" + park.safe(bid) + ".json")
        return self.write(path, json.dumps(dict(agent=agent, session_id=conversation, seen=seen,
                                               cwd=cwd or self.tmp)))

    def test_live_without_manifest_empty_and_offline(self):
        empty = Rex({("session", "ls"): {"sessions": []}, ("api", "call", "server.status"): {"instance_id": "B"}})
        code, out = self.run_resume(empty, "--dry-run", "--json")
        self.assertEqual((code, json.loads(out)["source"], json.loads(out)["blocks"]), (0, "live", []))
        offline = Rex({("session", "ls"): Completed("", 1, "offline")})
        with self.assertRaisesRegex(core.HostError, "dry run never starts Rex"):
            self.run_resume(offline, "--dry-run")
        self.assertEqual(len(offline.calls), 1)
        self.assertIn("--autostart=false", offline.calls[0])
        self.assertFalse(os.path.exists(park.park_dir(self.state)))

    def test_live_recovers_roles_before_solos_and_validates_hook_evidence(self):
        _, bus = self.make_run()
        runs.update_manifest(bus, model="opus", effort="high")
        core.registry_update(bus, lambda reg: reg.update({
            "w": dict(name="builder", agent="claude", model="sonnet", effort="medium")}))
        nested = os.path.join(self.tmp, "child")
        os.mkdir(nested)
        runs.write_ctx(bus, "builder", runs.ctx_entry("claude", "worker", "builder", "wrong", "old"))
        self.pane("w", "claude", "worker-id", cwd=nested)
        self.pane("dup", "claude", "worker-id")
        self.pane("solo")
        self.pane("expired", seen=NOW - park.LAUNCHER_MAX_AGE_S - 1)
        self.pane("invalid", conversation="--wrong")
        self.pane("unknown", agent="other")
        self.pane("busy")
        self.pane("dead")
        bids = ["dup", "solo", "expired", "invalid", "unknown", "busy", "dead", "plain", "block:1", "w"]
        procs = dict.fromkeys(bids, self.SHELL)
        procs.update(busy={"foreground": {"pid": 9, "name": "vim"}}, dead={})
        fake = self.rex(bids, procs, extra={("block", "call", "w", "pwd"): {"pwd": self.home}})
        code, out = self.run_resume(fake, "--json")
        data = json.loads(out)
        self.assertEqual((code, data["source"], data["file"]), (0, "live", None))
        entries = {b["block_id"]: b for b in data["blocks"]}
        self.assertEqual([e["block_id"] for e in entries.values() if e["status"] == "resumed"],
                         ["block:1", "w", "solo"])
        self.assertIn("--agent claude --model opus --effort high", entries["block:1"]["text"])
        self.assertEqual(entries["block:1"]["conversation_id"], "conv-123")
        self.assertIn("--worker builder --kind claude --model sonnet --effort medium", entries["w"]["text"])
        self.assertEqual(entries["w"]["conversation_id"], "worker-id")
        self.assertTrue(entries["w"]["text"].startswith(f"cd {shlex.quote(self.tmp)} && "))
        self.assertIn("codex resume ", entries["solo"]["text"])
        self.assertTrue(entries["solo"]["text"].endswith(UUID))
        self.assertEqual(entries["busy"]["status"], "busy")
        for bid in ("dup", "expired", "invalid", "unknown", "dead", "plain"):
            self.assertEqual(entries[bid]["status"], "untouched")
        self.assertEqual(len(fake.sent("send")), 3)
        self.assertFalse(fake.sent("split"))

    def test_live_viewers_process_safety_and_nonterminal(self):
        _, bus = self.make_run()
        bids = ["b", "g", "labeled", "running", "other", "busy", "a"]
        win = window("window:1", [(b, "board" if b == "labeled" else "", [0, 0, 1, 1]) for b in bids])
        win["layers"][0]["blocks"][4]["flavor"] = "com.example.preview"
        self.pane("other")
        shown = os.path.join(self.tmp, "my board.md")
        self.write(board.state_file("b"), json.dumps({"file": shown}))
        self.write(park.gallery.state_file("g"), json.dumps({"file": "relative"}))
        procs = dict.fromkeys(bids, self.SHELL)
        procs.update(running=self.BOARD_PROCESS, busy={"foreground": {"pid": 10, "name": "vim"}},
                     a={"foreground": {"pid": 11, "name": "claude"}})
        fake = self.rex(bids, procs, extra={("session", "inspect", "session:1"): {"windows": [win]}})
        code, out = self.run_resume(fake, "--json")
        self.assertEqual(code, 0)
        entries = {b["block_id"]: b for b in json.loads(out)["blocks"]}
        self.assertIn(shown, entries["b"]["text"])
        self.assertIn(os.path.join(bus, "board.md"), entries["labeled"]["text"])
        self.assertIn(os.path.join(bus, park.protocol.GALLERY_FILE), entries["g"]["text"])
        self.assertEqual(entries["running"]["status"], "already_running")
        self.assertEqual(entries["a"]["status"], "already_running")
        self.assertEqual(entries["busy"]["status"], "busy")
        self.assertEqual((entries["other"]["kind"], entries["other"]["status"]), ("other", "untouched"))
        self.assertFalse(fake.sent("block", "call", "other"))
        self.assertEqual(len(fake.sent("send")), 3)

    def test_live_recognizes_running_viewers_when_only_ps_has_the_arguments(self):
        bids = ["block:b", "block:g"]
        win = window("window:1", [(bids[0], "board", [0, 0, 0.5, 1]), (bids[1], "gallery", [0.5, 0, 0.5, 1])])
        processes = {bid: {"foreground": {"pid": pid, "script": "/venv/bin/ah01", "argv0": "python"}}
                     for bid, pid in zip(bids, (101, 102))}
        fake = self.rex(bids, processes, extra={("session", "inspect", "session:1"): {"windows": [win]}})
        fake.ps = ("101 1 01:00 python -m ah01 --board /work/board.md\n"
                   "102 1 01:00 python /venv/bin/ah01 --lang de --gallery /work/gallery.json")

        code, out = self.run_resume(fake, "--json")
        report = json.loads(out)
        self.assertEqual((code, report["source"]), (0, "live"))
        self.assertEqual({b["block_id"]: (b["kind"], b["status"]) for b in report["blocks"]},
                         {"block:b": ("board", "already_running"), "block:g": ("gallery", "already_running")})
        self.assertFalse(fake.sent("send"))
        self.assertFalse(fake.sent("send-key"))

    def test_live_scope_duplicate_protection_and_instance_change(self):
        self.make_run()
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        for selector in ("work", "session:1"):
            code, out = self.run_resume(fake, "--session", selector, "--json")
            self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["blocks"][0]["status"], "already_running")
        self.assertEqual(len(fake.sent("send")), 1)
        fake.answers[("api", "call", "server.status")] = {"instance_id": "instance-C"}
        self.run_resume(fake)
        self.assertEqual(len(fake.sent("send")), 2)
        with self.assertRaisesRegex(core.HostError, "Rex has no session"):
            self.run_resume(fake, "--session", "absent")

    def test_stale_manifest_live_or_explicit_and_empty_server_uses_park(self):
        _, bus = self.make_run()
        manifest = self.parked(bus)
        manifest["sessions"][0]["session_id"] = "session:closed"
        manifest["sessions"][0]["label"] = "closed"
        self.write(park.park_file(self.state), json.dumps(manifest))
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        path = self.pane("block:1")
        cutoff = manifest["parked_ts"] + park.FRESH_TOLERANCE_S
        os.utime(path, (cutoff + 1, cutoff + 1))
        code, out = self.run_resume(fake, "--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["source"]), (0, "live"))
        self.assertIn("out of date", data["source_note"])
        self.assertEqual(list(data["block_map"]), ["block:1"])
        self.assertFalse(fake.sent("session", "new"))
        for args in (["--file", park.park_file(self.state)], []):
            if not args:
                fake.answers[("session", "ls")] = {"sessions": []}
            code, out = self.run_resume(fake, "--dry-run", "--json", *args)
            self.assertEqual((code, json.loads(out)["source"]), (0, "park"))
            self.assertEqual(len(json.loads(out)["blocks"]), 3)

    def test_new_unknown_live_run_block_beats_park_inside_mtime_tolerance(self):
        _, bus = self.make_run()
        manifest = self.parked(bus)
        core.registry_update(bus, lambda reg: reg.update({
            "added": dict(name="new", agent="agy", created_at=manifest["parked_ts"] + 1)}))
        fake = self.rex(["added"], {"added": self.SHELL})
        code, out = self.run_resume(fake, "--dry-run", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["source"], data["blocks"][0]["kind"]), (0, "live", "worker"))
        self.assertIn("--fresh", data["blocks"][0]["text"])
        self.assertFalse(os.path.exists(os.path.join(park.park_dir(self.state), "recent-sends.json")))

    def test_live_validates_client_and_uses_conductor_and_worker_contexts(self):
        _, bus = self.make_run(agent="agy")
        project = os.path.join(self.tmp, "project")
        nested = os.path.join(project, "child")
        os.makedirs(nested)
        core.registry_update(bus, lambda reg: reg.update({
            "a": dict(name="scout", agent="claude"), "b": dict(name="build", agent="codex")}))
        transcript = os.path.join(self.home, "projects", re.sub(r"[^A-Za-z0-9]", "-", project), "session.jsonl")
        runs.write_ctx(bus, "scout", runs.ctx_entry("claude", "worker", "scout", "", "ctx-id",
                                                    transcript_path=transcript))
        runs.write_ctx(bus, "build", runs.ctx_entry("agy", "worker", "build", "b", "wrong-client"))
        runs.write_ctx(bus, runs.ctx_key("conductor", "", "block:1"),
                       runs.ctx_entry("claude", "conductor", "", "block:1", ""))
        self.pane("a", "claude", "older-hook", cwd=nested)
        self.pane("b", "agy", "wrong-hook", cwd=nested)
        self.pane("block:1", "claude", "conductor-hook", cwd=nested)
        bids = ["a", "b", "block:1"]
        fake = self.rex(bids, dict.fromkeys(bids, self.SHELL),
                        extra={("block", "call", bid, "pwd"): {"pwd": self.home} for bid in bids})
        code, out = self.run_resume(fake, "--dry-run", "--json")
        entries = {b["block_id"]: b for b in json.loads(out)["blocks"]}
        self.assertEqual(code, 0)
        self.assertEqual(entries["a"]["conversation_id"], "ctx-id")
        self.assertTrue(entries["a"]["text"].startswith(f"cd {shlex.quote(project)} && "))
        self.assertEqual((entries["b"]["conversation_id"], entries["b"]["status"]), ("", "started_fresh"))
        c = entries["block:1"]
        self.assertEqual((c["agent"], c["conversation_id"]), ("claude", "conductor-hook"))
        self.assertTrue(c["text"].startswith(f"cd {shlex.quote(self.tmp)} && "))

    def test_only_the_calling_process_may_queue_in_its_own_busy_shell(self):
        self.make_run()
        os.environ["REX_BLOCK"] = "block:1"
        proc = {"child": {"name": "zsh", "pid": os.getppid()}, "foreground": {"name": "python", "pid": os.getpid()}}
        fake = self.rex(["block:1"], {"block:1": proc})
        self.assertEqual(self.run_resume(fake)[0], 0)
        self.assertEqual(len(fake.sent("send")), 1)
        proc["foreground"] = {"name": "vim", "pid": 17}
        _, out = self.run_resume(fake, "--json")
        self.assertEqual(json.loads(out)["blocks"][0]["status"], "busy")
        self.assertEqual(len(fake.sent("send")), 1)

    def test_resume_source_uses_active_run_and_binding_changes_only(self):
        _, bus = self.make_run()
        _, archived = self.make_run(block_id="old", window_id="old-window")
        runs.update_manifest(archived, status="archived")
        manifest = self.parked(bus)
        late = manifest["parked_ts"] + park.FRESH_TOLERANCE_S + 3
        fake = self.rex(["block:1"], {"block:1": self.SHELL})
        for path, expected in [(os.path.join(archived, runs.MANIFEST), "park"),
                               (runs.binding_path(self.state, "old-window"), "park"),
                               (runs.binding_path(self.state, "window:1"), "live"),
                               (runs.ctx_path(bus, runs.ctx_key("conductor", "", "block:1")), "live")]:
            before = os.stat(path).st_mtime
            os.utime(path, (late, late))
            _, out = self.run_resume(fake, "--dry-run", "--json")
            self.assertEqual(json.loads(out)["source"], expected)
            os.utime(path, (before, before))

    def test_successor_block_with_a_new_rex_id_in_an_existing_run(self):
        _, bus = self.make_run()
        manifest = self.parked(bus)
        stamp = format(int((manifest["parked_ts"] + 1) * 1000), "012x")
        bid = f"block:{stamp[:8]}-{stamp[8:]}-7000-8000-000000000001"
        runs.update_manifest(bus, conductor_block_id=bid)
        _, out = self.run_resume(self.rex([bid], {bid: self.SHELL}), "--dry-run", "--json")
        self.assertEqual(json.loads(out)["source"], "live")

    def test_parallel_live_resumes_claim_the_same_shell_once(self):
        self.make_run()
        fake = self.rex(["block:1"], {"block:1": self.SHELL})

        def resume(_):
            out = io.StringIO()
            code = park.cmd_resume_all("ah01", ["--json"], self.situation(fake), out)
            self.assertEqual(code, 0)
            return json.loads(out.getvalue())["blocks"][0]["status"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(resume, range(2)), ["resumed", "already_running"])
        self.assertEqual(len(fake.sent("send")), 1)
        self.assertEqual(len(fake.sent("send-key")), 1)

    def test_live_rechecks_before_sending_to_a_shell_that_became_busy(self):
        self.make_run()
        states = iter((self.SHELL, {"foreground": {"pid": 9, "name": "vim"}}))
        fake = self.rex(["block:1"], {"block:1": lambda _: next(states)})
        _, out = self.run_resume(fake, "--json")
        self.assertEqual(json.loads(out)["blocks"][0]["status"], "busy")
        self.assertFalse(fake.sent("send"))

    def test_unknown_session_filter(self):
        self.parked("", [])
        fake = self.rex(["block:1"], {})
        with self.assertRaises(core.HostError):
            park.cmd_resume_all("ah01", ["--session", "nope"], self.situation(fake), io.StringIO())


class ParkedConversationTests(ParkCase):
    CTX = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:1"}

    def setup_park(self, parked_ago=10.0, instance_now="instance-B"):
        _, self.bus = self.make_run(conversation=None)
        manifest = ResumeTests.parked(self, self.bus)
        manifest["parked_ts"] = NOW - parked_ago
        self.write(park.park_file(self.state), json.dumps(manifest))
        fake = Rex({
            ("whoami",): self.CTX,
            ("api", "call", "server.status"): {"instance_id": instance_now},
            ("session", "inspect", "session:1"): {"label": "work", "windows": [
                window("window:1", [("block:1", "", [0, 0, 1, 1])])]},
        })
        return host_rex.RexHost(env=os.environ, run=fake, sleep=lambda s: None, now=lambda: NOW), manifest

    def test_direct_solo_restart_requires_the_same_run_and_a_new_server(self):
        adapter, manifest = self.setup_park()
        entry = manifest["sessions"][0]["windows"][0]["blocks"][0]
        entry["mode"] = "solo"
        self.write(park.park_file(self.state), json.dumps(manifest))
        with self.assertRaises(core.UsageError):
            park.parked_solo_bus(adapter, self.state, self.CTX)
        runs.update_manifest(self.bus, mode="solo", conductor_pid=None)
        self.assertEqual(park.parked_solo_bus(adapter, self.state, self.CTX), self.bus)
        os.environ.update(REX_SESSION="session:1", REX_WINDOW_ID="window:1", REX_BLOCK="block:1")
        with mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
            self.assertEqual(core.main(["--solo", "--dry-run"], adapter=adapter), 0)
        plan = json.loads(stdout.getvalue())
        self.assertEqual((plan["new_run"], plan["resume_session"], plan["mode"]), (False, "conv-1", "solo"))

    def test_new_instance_inside_the_window_returns_the_id_once(self):
        adapter, _ = self.setup_park()
        self.assertEqual(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus,
                                                  consume=False), "conv-1")
        self.assertEqual(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus), "conv-1")
        # Consumed: a later start in the same block begins normally.
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus))
        state = load(os.path.join(park.park_dir(self.state), park.STATE_FILE))
        self.assertEqual(state["blocks"]["block:1"]["status"], "taken_by_start")

    def test_same_server_instance_never_intercepts(self):
        adapter, _ = self.setup_park(instance_now="instance-A")
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus))

    def test_role_agent_and_bus_must_match(self):
        adapter, _ = self.setup_park()
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "codex", "", self.bus, False))
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "scout", self.bus, False))
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.tmp, False))
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", "", False))
        other_window = dict(self.CTX, window_id="window:9")
        self.assertIsNone(park.parked_conversation(adapter, self.state, other_window, "claude", "", self.bus, False))

    def test_old_manifest_and_closed_restore_window(self):
        adapter, _ = self.setup_park(parked_ago=park.LAUNCHER_MAX_AGE_S + 60)
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus, False))

    def test_restore_window_closes_after_first_contact(self):
        adapter, manifest = self.setup_park()
        park.note_state(self.state, manifest, "block:other", "resumed", now=NOW - park.RESTORE_WINDOW_S - 5,
                        server_instance="instance-B")
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus, False))

    def test_invalidate_marks_the_block(self):
        adapter, manifest = self.setup_park()
        self.assertTrue(park.invalidate_parked_block(adapter, self.state, self.CTX, "fresh"))
        self.assertEqual(park.read_state(self.state, manifest)["block:1"]["status"], "fresh")
        self.assertIsNone(park.parked_conversation(adapter, self.state, self.CTX, "claude", "", self.bus, False))
        self.assertFalse(park.invalidate_parked_block(adapter, self.state, {"block_id": "block:unknown"}, "fresh"))


if __name__ == "__main__":
    import unittest
    unittest.main()


class PiConversationTests(ParkCase):
    def test_pi_never_falls_into_the_history_of_another_client(self):
        """Pi keeps no history ah01 reads: never a hit, and above all never a Codex or Claude conversation."""
        situation = self.situation(Rex())
        self.write(os.path.join(self.home, ".claude", "projects", "-work-demo", "aaa.jsonl"), "{}\n")
        with mock.patch.object(park, "sqlite_read", side_effect=AssertionError("history read")) as read, \
                mock.patch.object(os, "listdir", side_effect=AssertionError("folder listed")):
            self.assertEqual(park.conversation_guess(situation, "pi", "/work/demo", NOW - 60, set()), (None, None))
            self.assertEqual(park.conversation_guess(situation, "other", "/work/demo", NOW - 60, set()),
                             (None, None))
        self.assertEqual(read.call_count, 0)
        self.assertEqual(park.conversation_guess(situation, "claude", "/work/demo", NOW - 60, set()),
                         ("aaa", "claude-history"))
