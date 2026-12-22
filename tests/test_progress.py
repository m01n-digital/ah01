"""Live progress of the workers for the board: transcripts of agy, claude and codex, the workers of a run,
the assignment to the items of the board and the one-line display.

Every transcript here is built in the private test directory; nothing reads a real session.
"""
import builtins
import datetime
import json
import os
import signal
import subprocess
import sys
import unittest
from unittest import mock

from tests.helpers import IsolatedCase

from ah01 import board, core, host_rex, i18n, progress

NOW = 1_800_000_000.0


def iso(offset=0.0):
    return datetime.datetime.fromtimestamp(NOW + offset, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def line(obj):
    return (json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def agy_call(at, *calls):
    return line({"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
                 "created_at": iso(at), "tool_calls": [{"name": name, "args": args} for name, args in calls]})


def agy_prompt(at):
    return line({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
                 "created_at": iso(at), "content": "<USER_REQUEST>\ndo it\n</USER_REQUEST>"})


def claude_tool(at, name, **tool_input):
    return line({"parentUuid": "p", "isSidechain": False, "type": "assistant", "timestamp": iso(at),
                 "message": {"role": "assistant", "content": [
                     {"type": "tool_use", "id": "toolu_1", "name": name, "input": tool_input}]}})


def claude_prompt(at, text="work on it", **extra):
    return line(dict({"parentUuid": "p", "isSidechain": False, "type": "user", "timestamp": iso(at),
                      "message": {"role": "user", "content": text}}, **extra))


def claude_result(at, size=10):
    return line({"parentUuid": "p", "isSidechain": False, "type": "user", "timestamp": iso(at),
                 "message": {"role": "user", "content": [{"tool_use_id": "toolu_1", "type": "tool_result",
                                                          "content": "x" * size}]}})


def codex_started(at):
    return line({"timestamp": iso(at), "type": "event_msg", "payload": {"type": "task_started", "turn_id": "t"}})


def codex_say(at, text):
    return line({"timestamp": iso(at), "type": "response_item", "payload": {
        "type": "message", "role": "assistant", "phase": "commentary",
        "content": [{"type": "output_text", "text": text}]}})


def codex_exec(at, code):
    return line({"timestamp": iso(at), "type": "response_item",
                 "payload": {"type": "custom_tool_call", "name": "exec", "input": code, "call_id": "c"}})


def codex_call(at, name, arguments):
    return line({"timestamp": iso(at), "type": "response_item",
                 "payload": {"type": "function_call", "name": name, "arguments": json.dumps(arguments)}})


def codex_tokens(at, used, limit):
    return line({"timestamp": iso(at), "type": "event_msg", "payload": {"type": "token_count", "info": {
        "last_token_usage": {"total_tokens": used}, "total_token_usage": {"total_tokens": 9999},
        "model_context_window": limit}}})


def pi_line(at, role, content=(), usage=None):
    """A message line of a Pi session file (--session)."""
    message = {"role": role, "content": list(content)}
    if usage is not None:
        message["usage"] = usage
    return line({"type": "message", "id": "m1", "parentId": "m0", "timestamp": iso(at), "message": message})


def pi_call(name, **arguments):
    return {"type": "toolCall", "id": "call_1", "name": name, "arguments": arguments}


def feed_lines(agent, *lines):
    """The state of a transcript after reading the lines in a row."""
    turn = progress._new_turn()
    for raw in lines:
        progress.PARSERS[agent](raw.rstrip(b"\n"), turn)
    return turn


def plain(text):
    return board.ANSI.sub("", text)


def dead_pid():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


class ProgressCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.bus = os.path.join(self.tmp, "run")
        os.makedirs(os.path.join(self.bus, ".runtime", ".ctx"))
        self.write(os.path.join(self.bus, ".session.json"), "{}")
        self.write(os.path.join(self.bus, "board.md"), "# Board\n")
        self.workers, self.snapshot = {}, []

    def transcript(self, name, *lines):
        path = os.path.join(self.tmp, "transcripts", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"".join(lines))
        return path

    def append(self, path, *lines):
        with open(path, "ab") as handle:
            handle.write(b"".join(lines))

    def add_worker(self, name, agent, transcript=None, block=None, ctx_block=None, status="working", pid=None,
                   created=None, prompt=None, ctx_percent=None, listed=True, **extra):
        """A worker in workers.json, its .ctx entry and its line in the collector's snapshot."""
        block = block or f"block:{name}"
        created = created or prompt or NOW - 100
        self.workers[block] = {"name": name, "agent": agent, "block_id": block, "created_at": created,
                               "last_prompt_at": prompt or created, "pid": os.getpid() if pid is None else pid}
        if transcript:
            key = "rollout_path" if agent == "codex" else "transcript_path"
            self.write(os.path.join(self.bus, ".runtime", ".ctx", f"{name}.json"), json.dumps(
                {"agent": agent, "role": "worker", "name": name, "block_id": ctx_block or block, key: transcript}))
        if listed:
            self.snapshot.append(dict({"block_id": block, "name": name, "agent": agent, "agent_status": status,
                                       "blocked_kind": "", "updated_at": iso(-1), "context_percent": ctx_percent,
                                       "context_status": "ok" if ctx_percent is not None else "unknown"}, **extra))
        self.flush()
        return block

    def flush(self, age=0.0, **state):
        self.write(os.path.join(self.bus, ".runtime", "workers.json"), json.dumps(self.workers))
        self.write(os.path.join(self.bus, ".runtime", host_rex.SNAPSHOT_NAME), json.dumps(
            dict({"written_at": NOW - age, "workers": self.snapshot}, **state)))

    def poll(self, tracker=None, now=NOW):
        return (tracker or progress.WorkerTracker()).poll(self.bus, now)


class RunFolderTest(ProgressCase):
    def test_a_board_inside_a_run_folder_finds_its_bus(self):
        self.assertEqual(progress.bus_dir_for_board(os.path.join(self.bus, "board.md")), os.path.realpath(self.bus))

    def test_a_checklist_of_its_own_has_no_bus(self):
        for name in ("TODO.md", "default.md"):
            path = self.write(os.path.join(self.tmp, "project", name), "- [ ] one\n")
            self.assertIsNone(progress.bus_dir_for_board(path))
        self.assertIsNone(progress.bus_dir_for_board(os.path.join(self.tmp, "missing", "board.md")))

    def test_a_folder_needs_both_markers(self):
        only_manifest = os.path.join(self.tmp, "a")
        self.write(os.path.join(only_manifest, ".session.json"), "{}")
        only_runtime = os.path.join(self.tmp, "b")
        os.makedirs(os.path.join(only_runtime, ".runtime"))
        for folder in (only_manifest, only_runtime):
            self.assertIsNone(progress.bus_dir_for_board(self.write(os.path.join(folder, "board.md"), "x\n")))

    def test_a_link_to_the_board_of_a_run_counts_as_that_run(self):
        link = os.path.join(self.tmp, "link.md")
        os.symlink(os.path.join(self.bus, "board.md"), link)
        self.assertEqual(progress.bus_dir_for_board(link), os.path.realpath(self.bus))


class CleanTest(unittest.TestCase):
    def test_escape_sequences_and_control_characters_are_gone(self):
        dirty = "\x1b[31mred\x1b[0m \x1b]0;title\x07 tab\there\r\nnext\x00line \x7f \x9b31m ‮ done \x1b"
        self.assertEqual(progress.clean(dirty), "red tab here next line done")
        self.assertEqual(progress.clean(None), "")
        self.assertEqual(progress.clean(12), "")
        self.assertEqual(progress.clean("a   b\n\n c"), "a b c")
        self.assertEqual(len(progress.clean("x" * 500)), progress.TEXT_MAX)

    def test_a_sequence_goes_whole_with_its_parameters_in_every_form(self):
        cases = [("vor \x9b31mrot\x9b0m nach", "vor rot nach"),                          # C1 CSI
                 ("vor \x9b?25l\x9b1;2H nach", "vor nach"),
                 ("vor \x9d0;Titel\x9c nach", "vor nach"),                               # C1 OSC: ST, BEL, ESC \
                 ("vor \x9d0;Titel\x07 nach", "vor nach"), ("vor \x9d0;Titel\x1b\\ nach", "vor nach"),
                 ("vor \x9d0;Titel ohne Ende", "vor"),                                    # never ended: to the end
                 ("vor \x90q#data\x9c a \x98sos\x9c b \x9epm\x9c c \x9fapc\x9c nach", "vor a b c nach"),
                 ("vor \x1bPdata\x1b\\ a \x1bXsos\x1b\\ b \x1b^pm\x1b\\ c \x1b_apc\x1b\\ nach", "vor a b c nach"),
                 ("vor \x1b(0Text\x1b(B nach", "vor Text nach"),                         # character sets
                 ("a \x1b)0b\x1b*Bc\x1b+Ad\x1b-Be\x1b.Af\x1b/Bg", "a bcdefg"),
                 ("vor \x1b7x\x1b8 \x1bc nach", "vor x nach"),                          # ESC 7, ESC 8, ESC c
                 ("vor \x1b[38;2;1;2;3mfarbig\x1b[0m \x1b[2J nach", "vor farbig nach")]  # 7 bit CSI as before
        for dirty, expected in cases:
            self.assertEqual(progress.clean(dirty), expected, repr(dirty))
            for part in ("31m", "0;Titel", "(0", "(B", "[0m"):
                self.assertNotIn(part, progress.clean(dirty), repr(dirty))

    def test_what_a_transcript_says_never_reaches_the_screen_with_a_control_code(self):
        turn = feed_lines("agy", agy_call(0, ("run_command", {"toolSummary": "\x1b[2J\x1b[Hevil \x07text"})))
        self.assertEqual(turn["activity"], ("text", "evil text"))


class AgyTest(unittest.TestCase):
    def test_tool_calls_become_the_last_activity_and_are_counted(self):
        turn = feed_lines("agy",
                          agy_prompt(0),
                          agy_call(1, ("read_file", {"Path": "/a/b/notes.md"})),
                          agy_call(2, ("run_command", {"CommandLine": "ls -la", "toolSummary": "List the folder"})),
                          agy_call(3, ("search_web", {"query": "terminal progress bars"})))
        self.assertEqual((turn["tools"], turn["activity"]), (3, ("search", "terminal progress bars")))
        self.assertEqual(turn["start"], NOW)
        self.assertEqual(turn["act_ts"], NOW + 3)

    def test_each_tool_has_its_own_wording(self):
        cases = [(("read_file", {"Path": "/x/in.py"}), ("read", "in.py")),
                 (("edit_file", {"Path": "/x/out.py", "Edits": []}), ("edit", "out.py")),
                 (("write_file", {"Path": "/x/new.md", "Content": "c"}), ("write", "new.md")),
                 (("run_command", {"CommandLine": "cd /x && make test\nmore"}), ("text", "make test")),
                 (("manage_task", {"Action": "status"}), ("text", "manage task"))]
        for call, expected in cases:
            self.assertEqual(feed_lines("agy", agy_call(1, call))["activity"], expected, call)

    def test_update_steps_gives_a_real_step_list(self):
        steps = [{"title": "Look", "status": "done"}, {"title": "Build", "status": "in_progress"},
                 {"title": "Check", "status": "pending"}, {"title": "Skip me", "status": "skipped"}]
        turn = feed_lines("agy", agy_call(1, ("update_steps", {"steps": steps})))
        self.assertEqual(turn["steps"], [("Look", "done"), ("Build", "active"), ("Check", "pending"),
                                         ("Skip me", "done")])
        self.assertEqual(turn["tools"], 0)   # the plan itself is no step of work

    def test_a_cut_off_step_list_is_ignored(self):
        cut = '[{"title": "Look", "status": "done"}, {"title": "Bui'
        turn = feed_lines("agy", agy_call(1, ("update_steps", {"steps": cut})),
                          agy_call(2, ("update_steps", {"steps": [{"title": 5}, "x", None]})))
        self.assertIsNone(turn["steps"])

    def test_a_new_prompt_starts_the_count_again(self):
        turn = feed_lines("agy", agy_prompt(0), agy_call(1, ("read_file", {"Path": "a"})),
                          agy_call(2, ("update_steps", {"steps": [{"title": "A", "status": "done"}]})),
                          agy_prompt(50))
        self.assertEqual((turn["tools"], turn["activity"], turn["steps"], turn["start"]), (0, None, None, NOW + 50))

    def test_broken_lines_do_no_harm(self):
        turn = feed_lines("agy", b'{"type":"PLANNER_RESPONSE","tool_calls": [', b"not json", b"[]\n",
                          line({"type": "PLANNER_RESPONSE", "tool_calls": "x"}),
                          line({"type": "PLANNER_RESPONSE", "tool_calls": [None, 3, {"name": 4}]}))
        self.assertEqual(turn["tools"], 0)


class ClaudeTest(unittest.TestCase):
    def test_tools_get_their_own_wording(self):
        cases = [(("Bash", {"description": "Run the tests", "command": "pytest -x"}), ("text", "Run the tests")),
                 (("Bash", {"command": "cd /a && git status\nls"}), ("text", "git status")),
                 (("Read", {"file_path": "/a/b/c.py"}), ("read", "c.py")),
                 (("Edit", {"file_path": "/a/b/c.py"}), ("edit", "c.py")),
                 (("Write", {"file_path": "/a/b/d.md"}), ("write", "d.md")),
                 (("Grep", {"pattern": "def main"}), ("search", "def main")),
                 (("Glob", {"pattern": "**/*.py"}), ("files", "**/*.py")),
                 (("Agent", {"description": "Review it"}), ("text", "Review it")),
                 (("mcp__srv__chart", {}), ("text", "chart"))]
        for (name, tool_input), expected in cases:
            self.assertEqual(feed_lines("claude", claude_tool(1, name, **tool_input))["activity"], expected, name)

    def test_tool_results_and_thinking_are_not_parsed_at_all(self):
        with mock.patch.object(progress.json, "loads", wraps=json.loads) as loads:
            turn = feed_lines("claude", claude_result(1), claude_result(2, size=3000),
                              line({"type": "api-request-blob", "message": {"content": [{"type": "text"}]}}),
                              line({"type": "assistant", "message": {"content": [{"type": "thinking"}]}}))
        self.assertEqual(loads.call_count, 0)
        self.assertEqual(turn["tools"], 0)

    def test_huge_lines_are_skipped_and_a_huge_prompt_still_starts_a_turn(self):
        big = progress.MAX_PARSE_BYTES
        huge_tool = claude_tool(1, "Bash", description="never seen", command="x" * big)
        huge_result = claude_result(2, size=3 * big)
        huge_prompt = claude_prompt(9, "pasted " + "y" * big)
        with mock.patch.object(progress.json, "loads", wraps=json.loads) as loads:
            turn = feed_lines("claude", claude_tool(0, "Read", file_path="/a/first.py"), huge_tool, huge_result)
            self.assertEqual((turn["tools"], turn["activity"]), (1, ("read", "first.py")))
            turn = feed_lines("claude", claude_tool(0, "Read", file_path="/a/first.py"), huge_prompt)
        self.assertEqual(loads.call_count, 2)   # the two small tool_use lines, nothing else
        self.assertEqual((turn["tools"], turn["start"]), (0, NOW + 9))

    def test_a_person_prompt_resets_but_results_and_injected_text_do_not(self):
        turn = feed_lines("claude", claude_prompt(0), claude_tool(1, "Read", file_path="a"),
                          claude_result(2),
                          claude_prompt(3, "<system-reminder>be careful</system-reminder>"),
                          claude_prompt(4, "<task-notification>done</task-notification>"),
                          claude_prompt(5, "meta", isMeta=True),
                          claude_prompt(6, "from a helper", isSidechain=True))
        self.assertEqual((turn["tools"], turn["start"]), (1, NOW))
        turn = feed_lines("claude", claude_tool(1, "Read", file_path="a"), claude_prompt(30, "next task"))
        self.assertEqual((turn["tools"], turn["activity"], turn["start"]), (0, None, NOW + 30))
        listed = line({"type": "user", "timestamp": iso(40), "message": {"role": "user", "content": [
            {"type": "text", "text": "a prompt as a list"}]}})
        self.assertEqual(feed_lines("claude", claude_tool(1, "Read", file_path="a"), listed)["start"], NOW + 40)

    def test_work_of_a_helper_is_not_the_workers_work(self):
        side = line({"type": "assistant", "isSidechain": True, "timestamp": iso(1), "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"description": "helper"}}]}})
        self.assertEqual(feed_lines("claude", side)["tools"], 0)

    def test_todo_write_gives_a_step_list(self):
        todos = [{"content": "Plan", "status": "completed", "activeForm": "Planning"},
                 {"content": "Build", "status": "in_progress"}, {"content": "Test", "status": "pending"}]
        turn = feed_lines("claude", claude_tool(1, "TodoWrite", todos=todos))
        self.assertEqual(turn["steps"], [("Plan", "done"), ("Build", "active"), ("Test", "pending")])
        self.assertEqual(turn["tools"], 0)

    def test_tasks_are_followed_only_in_a_file_read_from_its_first_line(self):
        lines = [claude_tool(1, "TaskCreate", subject="One"), claude_tool(2, "TaskCreate", subject="Two"),
                 claude_tool(3, "TaskUpdate", taskId="1", status="completed"),
                 claude_tool(4, "TaskUpdate", taskId="2", status="in_progress"),
                 claude_tool(5, "TaskUpdate", taskId="9", status="completed")]
        turn = progress._new_turn()
        turn["full"] = True
        for raw in lines:
            progress.PARSERS["claude"](raw, turn)
        self.assertEqual(turn["steps"], [("One", "done"), ("Two", "active")])
        progress.PARSERS["claude"](claude_tool(6, "TaskUpdate", taskId="2", status="deleted"), turn)
        self.assertEqual(turn["steps"], [("One", "done")])
        tailed = feed_lines("claude", *lines)   # a file that was read from its end: the numbers are unknown
        self.assertIsNone(tailed["steps"])


class CodexTest(unittest.TestCase):
    def test_commentary_and_commands_are_the_last_activity(self):
        turn = feed_lines("codex", codex_started(0),
                          codex_say(1, "I read the task first. Then I check the repo."),
                          codex_exec(2, 'text(await tools.exec_command({cmd:"git status --short",yield_time_ms:1}))'),
                          codex_exec(3, 'await Promise.allSettled(["cat /a/b.md | head -5","ls"])'))
        self.assertEqual((turn["tools"], turn["activity"]), (2, ("text", "cat /a/b.md | head -5")))
        self.assertEqual(feed_lines("codex", codex_say(1, "I read the task first. Then more."))["activity"],
                         ("text", "I read the task first."))

    def test_a_script_on_stdin_or_plain_javascript_does_not_replace_a_good_line(self):
        turn = feed_lines("codex", codex_say(1, "Checking the tests."),
                          codex_exec(2, 'tools.exec_command({cmd:"python3 -B - <<\'PY\'\\nprint(1)\\nPY"})'),
                          codex_exec(3, "const r = await run(a, b);\nawait r.done()"))
        self.assertEqual((turn["tools"], turn["activity"]), (2, ("text", "Checking the tests.")))
        self.assertEqual(feed_lines("codex", codex_exec(1, "const x = 1"))["activity"], None)

    def test_function_calls_and_waiting(self):
        turn = feed_lines("codex", codex_call(1, "shell", {"command": ["bash", "-lc", "make lint"]}),
                          codex_call(2, "wait", {"cell_id": "4"}), codex_call(3, "write_stdin", {"chars": ""}))
        self.assertEqual((turn["tools"], turn["activity"]), (1, ("text", "make lint")))

    def test_update_plan_gives_a_step_list(self):
        plan = [{"step": "Read", "status": "completed"}, {"step": "Fix", "status": "in_progress"},
                {"step": "Test", "status": "pending"}]
        turn = feed_lines("codex", codex_call(1, "update_plan", {"explanation": "why", "plan": plan}))
        self.assertEqual(turn["steps"], [("Read", "done"), ("Fix", "active"), ("Test", "pending")])
        self.assertEqual(turn["tools"], 0)
        broken = feed_lines("codex", line({"timestamp": iso(1), "type": "response_item", "payload": {
            "type": "function_call", "name": "update_plan", "arguments": '{"plan": [{"step": "cut'}}))
        self.assertIsNone(broken["steps"])

    def test_a_new_turn_starts_the_count_again(self):
        turn = feed_lines("codex", codex_exec(1, 'tools.exec_command({cmd:"ls"})'), codex_started(60))
        self.assertEqual((turn["tools"], turn["activity"], turn["start"]), (0, None, NOW + 60))

    def test_the_context_percent_comes_from_the_last_token_count_and_survives_a_new_prompt(self):
        turn = feed_lines("codex", codex_started(0), codex_tokens(1, 100, 1000), codex_tokens(2, 250, 1000))
        self.assertEqual(turn["context"], 25.0)
        self.assertEqual(turn["tools"], 0)                                 # a measurement is no step
        self.assertEqual(feed_lines("codex", codex_tokens(1, 250, 1000), codex_started(60))["context"], 25.0)
        for bad in (line({"timestamp": iso(1), "type": "event_msg", "payload": {"type": "token_count", "info": None}}),
                    codex_tokens(1, 5, 0), codex_tokens(1, None, 1000)):
            self.assertIsNone(feed_lines("codex", bad)["context"])

    def test_results_and_reasoning_are_skipped_without_parsing(self):
        output = line({"timestamp": iso(1), "type": "response_item", "payload": {
            "type": "custom_tool_call_output", "output": [{"text": "x" * 500}]}})
        reasoning = line({"timestamp": iso(1), "type": "response_item", "payload": {"type": "reasoning"}})
        with mock.patch.object(progress.json, "loads", wraps=json.loads) as loads:
            feed_lines("codex", output, reasoning)
        self.assertEqual(loads.call_count, 0)


class PiTest(unittest.TestCase):
    def test_each_tool_has_its_own_wording(self):
        cases = [(pi_call("read", path="/a/b/c.py"), ("read", "c.py")),
                 (pi_call("edit", path="/a/b/c.py", edits=[]), ("edit", "c.py")),
                 (pi_call("write", path="/a/b/d.md", content="c"), ("write", "d.md")),
                 (pi_call("ls", path="/a/src/"), ("files", "src")),
                 (pi_call("bash", command="cd /x && make test\nmore"), ("text", "make test")),
                 (pi_call("grep", pattern="def main", path="src"), ("search", "def main")),
                 (pi_call("find", pattern="**/*.py"), ("files", "**/*.py")),
                 (pi_call("read"), ("text", "read")),
                 (pi_call("web_fetch", url="https://example.org"), ("text", "web_fetch"))]
        for call, expected in cases:
            self.assertEqual(feed_lines("pi", pi_line(1, "assistant", [call]))["activity"], expected, call)

    def test_every_call_counts_and_a_user_message_starts_the_count_again(self):
        turn = feed_lines("pi", pi_line(0, "user", [{"type": "text", "text": "go"}]),
                          pi_line(1, "assistant", [{"type": "thinking", "thinking": "hm"}, pi_call("read", path="a.py"),
                                                   pi_call("bash", command="make")]))
        self.assertEqual((turn["tools"], turn["activity"], turn["start"], turn["act_ts"]),
                         (2, ("text", "make"), NOW, NOW + 1))
        turn = feed_lines("pi", pi_line(0, "user"), pi_line(1, "assistant", [pi_call("read", path="a.py")]),
                          pi_line(50, "user"))
        self.assertEqual((turn["tools"], turn["activity"], turn["start"]), (0, None, NOW + 50))

    def test_terminal_sequences_never_reach_the_board(self):
        turn = feed_lines("pi", pi_line(1, "assistant", [pi_call("bash", command="\x1b[31mmake\x1b[0m \x07test")]))
        self.assertEqual(turn["activity"][0], "text")
        self.assertNotRegex(turn["activity"][1], "[\x00-\x1f\x7f]")
        self.assertIn("make", turn["activity"][1])
        turn = feed_lines("pi", pi_line(1, "assistant", [pi_call("read", path="/a/\x1b]0;title\x07x.py")]))
        self.assertEqual(turn["activity"], ("read", "x.py"))

    def test_results_compactions_headers_and_broken_lines_say_nothing(self):
        turn = feed_lines("pi",
                          line({"type": "session", "version": 3, "id": "s", "timestamp": iso(0), "cwd": "/w"}),
                          line({"type": "model_change", "timestamp": iso(0), "provider": "ollama", "modelId": "m"}),
                          pi_line(1, "toolResult", [pi_call("read", path="hidden.py")]),
                          line({"type": "compaction", "timestamp": iso(2), "summary": "user said role assistant",
                                "tokensBefore": 9000}),
                          b'{"type":"message","timestamp":"x","message":{"role":"assistant","content":[',
                          b"not json", b"[]")
        self.assertEqual((turn["tools"], turn["activity"], turn["start"], turn["context"]), (0, None, None, None))

    def test_a_huge_user_line_still_starts_a_turn(self):
        big = pi_line(60, "user", [{"type": "text", "text": "x" * (progress.MAX_PARSE_BYTES + 10)}])
        turn = feed_lines("pi", pi_line(1, "assistant", [pi_call("read", path="a.py")]), big)
        self.assertEqual((turn["tools"], turn["start"]), (0, NOW + 60))
        huge = pi_line(61, "assistant", [pi_call("read", path="y" * (progress.MAX_PARSE_BYTES + 10))])
        self.assertEqual(feed_lines("pi", huge)["tools"], 0)

    def test_the_usage_against_the_stored_limit_is_the_context(self):
        turn = progress._new_turn({"limit": 65536})
        for raw in (pi_line(1, "assistant", usage={"totalTokens": 16384}),
                    pi_line(2, "assistant", usage={"totalTokens": 0}),            # an aborted turn measures nothing
                    pi_line(3, "user")):
            progress.PARSERS["pi"](raw.rstrip(b"\n"), turn)
        self.assertEqual((turn["context"], turn["limit"]), (25.0, 65536), "the value survives a new prompt")
        progress.PARSERS["pi"](pi_line(4, "assistant", usage={"input": 30000, "output": 2768}).rstrip(b"\n"), turn)
        self.assertEqual(turn["context"], 50.0)
        self.assertIsNone(feed_lines("pi", pi_line(1, "assistant", usage={"totalTokens": 16384}))["context"],
                          "without a context window there is no percentage")


    def test_the_model_of_a_measurement_decides_its_window(self):
        with mock.patch.object(progress.core.pi_agent, "window_for",
                               side_effect=lambda slug, env=None: {"ollama/big": 128000}.get(slug)):
            turn = progress._new_turn({"limit": 32000, "start_model": "ollama/small"})
            parse = progress.PARSERS["pi"]
            parse(pi_line(1, "assistant", usage={"totalTokens": 8000}).rstrip(b"\n"), turn)
            self.assertEqual(turn["context"], 25.0, "no model named: the start window")
            parse(line({"type": "model_change", "timestamp": iso(2), "provider": "ollama",
                        "modelId": "big"}).rstrip(b"\n"), turn)
            parse(pi_line(3, "assistant", usage={"totalTokens": 20000}).rstrip(b"\n"), turn)
            self.assertEqual(turn["context"], 15.6)
            own = json.loads(pi_line(4, "assistant", usage={"totalTokens": 16000}))
            own["message"].update(provider="ollama", model="small")    # the message's own model wins
            parse(json.dumps(own).encode(), turn)
            self.assertEqual(turn["context"], 50.0)
            parse(line({"type": "model_change", "timestamp": iso(5), "provider": "ollama",
                        "modelId": "unknown"}).rstrip(b"\n"), turn)
            parse(pi_line(6, "assistant", usage={"totalTokens": 20000}).rstrip(b"\n"), turn)
            self.assertIsNone(turn["context"], "an unknown window gives no percentage")

    def test_a_single_stray_counter_is_no_context(self):
        turn = progress._new_turn({"limit": 1000})
        progress.PARSERS["pi"](pi_line(1, "assistant", usage={"cacheWrite": 500}).rstrip(b"\n"), turn)
        self.assertIsNone(turn["context"])
        progress.PARSERS["pi"](pi_line(2, "assistant", usage={"input": 0, "output": 100}).rstrip(b"\n"), turn)
        self.assertEqual(turn["context"], 10.0)


class HostileLinesTest(ProgressCase):
    """A transcript is somebody else's file: whatever is in it, the board goes on."""

    ODD = [None, True, 7, "text", [], [None, 1, "x"], {}, {"a": {"b": [1, {"c": None}]}}, [[[[]]]]]

    def lines(self):
        out = []
        for odd in self.ODD:
            out += [line({"type": "assistant", "timestamp": odd, "message": odd, "isSidechain": odd}),
                    line({"type": "assistant", "message": {"content": odd}}),
                    line({"type": "assistant", "message": {"content": [odd, {"type": "tool_use", "name": odd,
                                                                             "input": odd}]}}),
                    line({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                                                                        "input": {"description": odd, "command": odd}}]}}),
                    line({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "TodoWrite",
                                                                        "input": {"todos": odd}}]}}),
                    line({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "TaskUpdate",
                                                                        "input": {"taskId": odd, "status": odd}}]}}),
                    line({"type": "user", "timestamp": odd, "message": odd}),
                    line({"type": "user", "message": {"content": odd}}),
                    line({"type": "PLANNER_RESPONSE", "created_at": odd, "tool_calls": odd}),
                    line({"type": "PLANNER_RESPONSE", "tool_calls": [odd, {"name": odd, "args": odd},
                                                                      {"name": "update_steps", "args": {"steps": odd}},
                                                                      {"name": "run_command", "args": {"toolSummary": odd}}]}),
                    line({"timestamp": odd, "type": "response_item", "payload": odd}),
                    line({"timestamp": odd, "type": "response_item", "payload": {
                        "type": "message", "role": "assistant", "phase": "commentary", "content": odd}}),
                    line({"timestamp": odd, "type": "response_item", "payload": {
                        "type": "custom_tool_call", "name": "exec", "input": odd}}),
                    line({"timestamp": odd, "type": "response_item", "payload": {
                        "type": "function_call", "name": "update_plan", "arguments": odd}}),
                    line({"timestamp": odd, "type": "response_item", "payload": {
                        "type": "function_call", "name": "x", "arguments": json.dumps(odd)}})]
        for odd in self.ODD:
            out += [line({"type": "message", "timestamp": odd, "message": odd}),
                    line({"type": "message", "message": {"role": "assistant", "content": odd, "usage": odd}}),
                    line({"type": "message", "message": {"role": "assistant", "usage": {"totalTokens": odd},
                                                         "content": [odd, {"type": "toolCall", "name": odd,
                                                                           "arguments": odd},
                                                                     {"type": "toolCall", "name": "bash",
                                                                      "arguments": {"command": odd}},
                                                                     {"type": "toolCall", "name": "read",
                                                                      "arguments": {"path": odd}},
                                                                     {"type": "toolCall", "name": "grep",
                                                                      "arguments": {"pattern": odd}}]}}),
                    line({"type": "message", "message": {"role": "user", "content": odd}})]
        out += [b"[" * 400000 + b'"tool_use"' + b"]" * 400000 + b"\n", b"\xff\xfe\x00 tool_calls \x00\n", b"\n", b"\x00" * 50]
        return out

    def test_no_parser_fails_on_odd_shapes(self):
        for agent in progress.PARSERS:
            turn = progress._new_turn()
            turn["full"] = True
            for raw in self.lines():
                progress.PARSERS[agent](raw.rstrip(b"\n"), turn)

    def test_a_broken_transcript_does_not_stop_the_other_workers(self):
        bad = self.transcript("bad.jsonl", *self.lines())
        good = self.transcript("good.jsonl", claude_tool(-5, "Read", file_path="/a/ok.py"))
        self.add_worker("bad", "claude", bad)
        self.add_worker("good", "claude", good)
        views = {view["name"]: view for view in self.poll()}
        self.assertEqual(views["good"]["activity"], ("read", "ok.py"))
        self.assertEqual(views["bad"]["status"], "working")


class ReadingTest(ProgressCase):
    def test_only_what_was_added_is_read_and_a_half_line_waits(self):
        path = self.transcript("t.jsonl", agy_prompt(0), agy_call(1, ("read_file", {"Path": "a"})))
        feed = progress._advance(None, path, "agy")
        self.assertEqual((feed["turn"]["tools"], feed["offset"]), (1, os.path.getsize(path)))
        before = os.path.getsize(path)
        half = agy_call(2, ("read_file", {"Path": "b"}))
        self.append(path, half[:40])
        with mock.patch.object(progress, "_read_range", wraps=progress._read_range) as reader:
            feed = progress._advance(feed, path, "agy")
            self.assertEqual(reader.call_args[0][2], before)         # read from where it stopped
        self.assertEqual((feed["turn"]["tools"], feed["offset"]), (1, before))   # the half line is not consumed
        self.append(path, half[40:])
        feed = progress._advance(feed, path, "agy")
        self.assertEqual((feed["turn"]["tools"], feed["offset"]), (2, os.path.getsize(path)))
        self.assertEqual(feed["turn"]["activity"], ("read", "b"))

    def test_an_unchanged_file_costs_no_read(self):
        path = self.transcript("t.jsonl", agy_call(1, ("read_file", {"Path": "a"})))
        feed = progress._advance(None, path, "agy")
        with mock.patch.object(progress, "_read_range") as reader:
            self.assertIs(progress._advance(feed, path, "agy"), feed)
            self.assertIs(progress._advance(feed, path, "agy"), feed)
        self.assertEqual(reader.call_count, 0)

    def test_a_replaced_or_cut_file_starts_again(self):
        path = self.transcript("t.jsonl", agy_call(1, ("read_file", {"Path": "a"})), agy_call(2, ("read_file", {"Path": "b"})))
        feed = progress._advance(None, path, "agy")
        self.assertEqual(feed["turn"]["tools"], 2)
        os.unlink(path)
        self.transcript("t.jsonl", agy_call(3, ("edit_file", {"Path": "c"})))   # a new file under the same name
        feed = progress._advance(feed, path, "agy")
        self.assertEqual((feed["turn"]["tools"], feed["turn"]["activity"]), (1, ("edit", "c")))
        with open(path, "r+b") as handle:   # the same file, cut shorter
            handle.truncate(10)
        feed = progress._advance(feed, path, "agy")
        self.assertEqual((feed["turn"]["tools"], feed["offset"]), (0, 0))

    def test_a_big_file_is_read_from_its_end_only(self):
        filler = (b"x" * 999 + b"\n") * 3000             # 3 MB: over the limit for a first look
        path = self.transcript("t.jsonl", claude_tool(0, "Read", file_path="/a/early.py"), filler,
                               claude_tool(5, "Read", file_path="/a/late.py"))
        self.assertGreater(os.path.getsize(path), progress.FIRST_TAIL_BYTES)
        feed = progress._advance(None, path, "claude")
        self.assertEqual((feed["turn"]["tools"], feed["offset"]), (2, os.path.getsize(path)))   # 8 MB reach it all
        big = self.transcript("big.jsonl", claude_tool(0, "Read", file_path="/a/early.py"), filler * 4,
                              claude_tool(5, "Read", file_path="/a/late.py"))
        size = os.path.getsize(big)
        self.assertGreater(size, progress.TAIL_BYTES)
        with mock.patch.object(progress, "_read_range", wraps=progress._read_range) as reader:
            feed = progress._advance(None, big, "claude")
        self.assertEqual(reader.call_args[0][2], size - progress.TAIL_BYTES)
        self.assertEqual((feed["turn"]["tools"], feed["turn"]["activity"]), (1, ("read", "late.py")))
        self.assertEqual(feed["offset"], size)
        self.assertFalse(feed["turn"]["full"])

    def test_a_tail_without_a_line_break_is_skipped(self):
        path = self.transcript("t.jsonl", b"y" * (progress.TAIL_BYTES + 100))
        feed = progress._advance(None, path, "claude")
        self.assertEqual(feed["offset"], os.path.getsize(path))
        self.append(path, claude_tool(1, "Read", file_path="/a/x.py"))
        self.assertEqual(progress._advance(feed, path, "claude")["turn"]["tools"], 1)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX FIFO and SIGALRM")
    def test_nothing_but_a_regular_file_is_opened(self):
        fifo = os.path.join(self.tmp, "pipe")
        os.mkfifo(fifo)
        link = os.path.join(self.tmp, "pipe-link")
        os.symlink(fifo, link)
        signal.alarm(10)                     # a reader that waits for a writer would hang here
        try:
            for path in (fifo, link, self.tmp, "/dev/null"):
                self.assertIsNone(progress._advance(None, path, "claude"), path)
            self.assertIsNone(progress._read_range(fifo, (0, 0), 0))   # also if it was swapped in after the stat
        finally:
            signal.alarm(0)

    def test_a_link_to_a_real_transcript_is_followed(self):
        real = self.transcript("real.jsonl", agy_call(1, ("read_file", {"Path": "a"})))
        link = os.path.join(self.tmp, "link.jsonl")
        os.symlink(real, link)
        self.assertEqual(progress._advance(None, link, "agy")["turn"]["tools"], 1)

    def test_a_file_swapped_after_the_check_is_not_read(self):
        path = self.transcript("t.jsonl", agy_call(1, ("read_file", {"Path": "a"})))
        stat = os.stat(path)
        self.assertIsNone(progress._read_range(path, (stat.st_dev, stat.st_ino + 1), 0))
        data, info = progress._read_range(path, (stat.st_dev, stat.st_ino), 0)
        self.assertEqual((len(data), info.st_size), (stat.st_size, stat.st_size))


class WorkersTest(ProgressCase):
    def test_the_fresh_snapshot_gives_the_workers_and_workers_json_the_times(self):
        path = self.transcript("t.jsonl", claude_tool(-5, "Read", file_path="/a/x.py"))
        self.add_worker("builder", "claude", path, status="working", ctx_percent=41.6, created=NOW - 300,
                        prompt=NOW - 125, blocked_kind="")
        self.add_worker("review", "codex", None, status="blocked", blocked_kind="permission")
        self.add_worker("gone", "agy", None, status="error")
        views = {view["name"]: view for view in self.poll()}
        self.assertEqual({name: view["status"] for name, view in views.items()},
                         {"builder": "working", "review": "blocked", "gone": "unknown"})
        self.assertEqual((views["builder"]["started"], views["builder"]["context_percent"]), (NOW - 125, 41.6))
        self.assertEqual(views["review"]["blocked_kind"], "permission")
        self.assertEqual((views["builder"]["tools"], views["builder"]["activity"]), (1, ("read", "x.py")))

    def test_without_a_fresh_snapshot_workers_json_decides_by_the_process(self):
        path = self.transcript("t.jsonl", agy_call(-20, ("read_file", {"Path": "a"})))
        self.add_worker("alive", "agy", path, pid=os.getpid(), prompt=NOW - 60)
        self.add_worker("dead", "claude", None, pid=dead_pid())
        self.add_worker("nopid", "codex", None, pid=0)
        for age, extra in ((20.0, {}), (-100.0, {}), (1.0, {"error": "rex gone"})):
            self.flush(age=age, **extra)
            views = self.poll()
            self.assertEqual([(view["name"], view["status"]) for view in views], [("alive", "working")], (age, extra))
            self.assertEqual(views[0]["started"], NOW - 60)
        self.write(os.path.join(self.bus, ".runtime", host_rex.SNAPSHOT_NAME), "{broken")
        self.assertEqual([view["name"] for view in self.poll()], ["alive"])
        os.unlink(os.path.join(self.bus, ".runtime", host_rex.SNAPSHOT_NAME))
        self.assertEqual([view["name"] for view in self.poll()], ["alive"])

    def test_the_fallback_calls_a_long_silent_worker_waiting(self):
        path = self.transcript("t.jsonl", agy_call(-500, ("read_file", {"Path": "a"})))
        os.utime(path, (NOW - 500, NOW - 500))
        self.add_worker("slow", "agy", path, prompt=NOW - 400)
        self.flush(age=60)
        self.assertEqual(self.poll()[0]["status"], "unknown")
        os.utime(path, (NOW - 30, NOW - 30))
        self.assertEqual(self.poll()[0]["status"], "working")

    def test_the_fallback_reads_the_context_from_the_ctx_entry(self):
        self.add_worker("builder", "claude", None)
        self.write(os.path.join(self.bus, ".runtime", ".ctx", "builder.json"), json.dumps(
            {"agent": "claude", "role": "worker", "name": "builder", "block_id": "block:builder",
             "session_id": "s", "used": 300, "limit": 1000, "percent_used": 30.0, "status": "ok",
             "source": "claude_statusline"}))
        self.flush(age=60)
        self.assertEqual(self.poll()[0]["context_percent"], 30.0)

    def test_the_fallback_opens_a_codex_rollout_once_and_only_through_the_safe_reader(self):
        path = self.transcript("r.jsonl", codex_started(-60), codex_tokens(-8, 300, 1000),
                               codex_exec(-7, 'tools.exec_command({cmd:"make"})'))
        self.add_worker("x", "codex", path, prompt=NOW - 60)
        self.flush(age=60)                                          # the snapshot is too old
        opened = []
        real_open, real_os_open = builtins.open, os.open

        def spy_open(file, *args, **kwargs):
            opened.append(("open", file, 0))
            return real_open(file, *args, **kwargs)

        def spy_os_open(file, flags, *args, **kwargs):
            opened.append(("os.open", file, flags))
            return real_os_open(file, flags, *args, **kwargs)

        tracker = progress.WorkerTracker()
        with mock.patch("builtins.open", spy_open), mock.patch("os.open", spy_os_open):
            view = self.poll(tracker)[0]
            self.assertEqual((view["context_percent"], view["tools"]), (30.0, 1))
            self.poll(tracker)                                      # unchanged file: no access at all
        rollout = [entry for entry in opened if entry[1] == path]
        self.assertEqual([entry[0] for entry in rollout], ["os.open"], rollout)
        if sys.platform != "win32":
            self.assertTrue(rollout[0][2] & os.O_NONBLOCK and rollout[0][2] & getattr(os, "O_CLOEXEC", 0), rollout)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX FIFO and SIGALRM")
    def test_a_pipe_in_place_of_the_rollout_is_never_waited_for_in_the_fallback(self):
        fifo = os.path.join(self.tmp, "rollout.pipe")
        os.mkfifo(fifo)
        self.add_worker("x", "codex", fifo, prompt=NOW - 60)
        self.write(os.path.join(self.bus, ".runtime", ".ctx", "x.json"), json.dumps(
            {"agent": "codex", "role": "worker", "name": "x", "block_id": "block:x", "rollout_path": fifo,
             "status": "ok", "percent_used": 12.5}))
        self.flush(age=60)
        signal.alarm(10)                                            # a plain open() of a pipe would hang here
        try:
            view = self.poll()[0]
        finally:
            signal.alarm(0)
        self.assertEqual((view["status"], view["context_percent"], view["tools"]), ("working", 12.5, 0))

    def test_a_relative_rollout_path_is_not_opened_at_all_and_the_stored_value_stays(self):
        self.add_worker("x", "codex", "rel/rollout.jsonl", prompt=NOW - 60)
        self.write(os.path.join(self.bus, ".runtime", ".ctx", "x.json"), json.dumps(
            {"agent": "codex", "role": "worker", "name": "x", "block_id": "block:x",
             "rollout_path": "rel/rollout.jsonl", "status": "ok", "percent_used": 7.0}))
        self.flush(age=60)
        with mock.patch.object(progress, "_read_range") as reader:
            self.assertEqual(self.poll()[0]["context_percent"], 7.0)
        reader.assert_not_called()

    def test_a_stored_value_of_another_block_is_never_taken_over(self):
        self.add_worker("x", "claude", None, prompt=NOW - 60)
        self.write(os.path.join(self.bus, ".runtime", ".ctx", "x.json"), json.dumps(
            {"agent": "claude", "role": "worker", "name": "x", "block_id": "block:old", "status": "ok",
             "percent_used": 77.0}))
        self.flush(age=60)
        self.assertIsNone(self.poll()[0]["context_percent"])

    def test_a_snapshot_entry_without_a_usable_id_or_name_is_skipped(self):
        self.snapshot += [{"block_id": ["x"], "name": "a"}, {"block_id": "block:n", "name": ""}, "text", {"name": "b"}]
        self.flush()
        self.assertEqual(self.poll(), [])


class FollowTest(ProgressCase):
    def test_a_transcript_of_another_block_is_never_inherited(self):
        path = self.transcript("old.jsonl", claude_tool(-5, "Bash", description="old worker's work"))
        self.add_worker("builder", "claude", path, ctx_block="block:the-old-one")
        view = self.poll()[0]
        self.assertEqual((view["activity"], view["tools"]), (None, 0))

    def test_without_a_ctx_entry_or_with_a_bad_path_only_the_status_is_shown(self):
        self.add_worker("plain", "claude", None)
        self.add_worker("relative", "claude", "relative/path.jsonl")
        self.add_worker("unknown", "other", "/x/y.jsonl")
        for view in self.poll():
            self.assertEqual((view["activity"], view["tools"], view["status"]), (None, 0, "working"))

    def test_the_tracker_forgets_workers_that_are_gone(self):
        path = self.transcript("t.jsonl", agy_call(-5, ("read_file", {"Path": "a"})))
        block = self.add_worker("one", "agy", path)
        tracker = progress.WorkerTracker()
        self.poll(tracker)
        self.assertIn(block, tracker.feeds)
        self.snapshot.clear()
        self.workers.clear()
        self.flush()
        self.poll(tracker)
        self.assertEqual(tracker.feeds, {})

    def test_what_happened_before_the_current_prompt_is_not_shown(self):
        path = self.transcript("t.jsonl", agy_prompt(-900), agy_call(-890, ("read_file", {"Path": "old.md"})),
                               agy_call(-880, ("update_steps", {"steps": [{"title": "Old", "status": "done"}]})))
        self.add_worker("builder", "agy", path, prompt=NOW - 20)
        view = self.poll()[0]
        self.assertEqual((view["activity"], view["tools"], view["steps"]), (None, 0, None))
        self.append(path, agy_prompt(-19), agy_call(-18, ("edit_file", {"Path": "/x/new.md"})))
        view = self.poll()[0]
        self.assertEqual((view["activity"], view["tools"], view["steps"]), (("edit", "new.md"), 1, None))

    def test_a_quick_follow_up_prompt_shows_nothing_of_the_task_before(self):
        path = self.transcript("t.jsonl", agy_prompt(-40), agy_call(-11, ("read_file", {"Path": "old.md"})),
                               agy_call(-11, ("update_steps", {"steps": [{"title": "Old", "status": "done"}]})))
        self.add_worker("builder", "agy", path, prompt=NOW - 10)   # one second after the last event of the old task
        view = self.poll()[0]
        self.assertEqual((view["activity"], view["tools"], view["steps"]), (None, 0, None))
        self.append(path, agy_prompt(-9.5), agy_call(-9, ("edit_file", {"Path": "/x/new.md"})))
        view = self.poll()[0]
        self.assertEqual((view["activity"], view["tools"]), (("edit", "new.md"), 1))

    def test_the_last_message_of_the_client_before_the_prompt_is_not_current_either(self):
        self.add_worker("c", "claude", None, prompt=NOW - 10, program_msg="Old task", updated_at=iso(-11))
        self.assertIsNone(self.poll()[0]["activity"])
        self.snapshot[0]["updated_at"] = iso(-9)
        self.flush()
        self.assertEqual(self.poll()[0]["activity"], ("text", "Old task"))

    def test_a_long_valid_name_keeps_its_transcript_its_context_and_its_match(self):
        for name in ("board-live-builder-" + "x" * 80, "n" * 120):
            path = self.transcript(name[:20] + ".jsonl", agy_prompt(-9), agy_call(-8, ("read_file", {"Path": "a.py"})))
            self.add_worker(name, "agy", path, ctx_percent=33.0)
            view = next(item for item in self.poll() if item["name"] == name)
            self.assertEqual((view["tools"], view["activity"], view["context_percent"]), (1, ("read", "a.py"), 33.0))
            by_item, loose = progress.match_workers([{"id": 0, "text": f"⟳ {name} is building"}], [view])
            self.assertEqual((by_item, loose), ({0: [view]}, []))
            shown = plain(progress.format_progress_line(view, 40, NOW, loose=True))
            self.assertLessEqual(board.width(shown), 40)
            self.assertTrue(shown.startswith(name[:5]) and "…: " in shown, shown)   # shortened only when shown

    def test_the_activity_line_of_claude_wins_while_it_is_newer(self):
        path = self.transcript("t.jsonl", claude_tool(-30, "Read", file_path="/a/x.py"))
        self.add_worker("builder", "claude", path, program_msg="Run the tests")
        self.assertEqual(self.poll()[0]["activity"], ("text", "Run the tests"))
        self.snapshot[0]["updated_at"] = iso(-60)    # older than the last step in the transcript
        self.flush()
        self.assertEqual(self.poll()[0]["activity"], ("read", "x.py"))
        self.snapshot[0].update(updated_at=iso(-2000), program_msg="From a task that ended long ago")
        self.workers["block:builder"]["last_prompt_at"] = NOW - 10
        self.flush()
        self.assertNotEqual(self.poll()[0]["activity"], ("text", "From a task that ended long ago"))

    def test_other_clients_keep_their_own_transcript_over_the_message(self):
        path = self.transcript("t.jsonl", agy_call(-3, ("read_file", {"Path": "/a/y.py"})))
        self.add_worker("scout", "agy", path, program_msg="something else")
        self.assertEqual(self.poll()[0]["activity"], ("read", "y.py"))
        self.add_worker("fresh", "agy", None, program_msg="Only the message")
        self.assertEqual(self.poll()[1]["activity"], ("text", "Only the message"))

    def test_quiet_counts_from_the_last_sign_of_life(self):
        path = self.transcript("t.jsonl", agy_call(-400, ("read_file", {"Path": "a"})))
        os.utime(path, (NOW - 150, NOW - 150))
        self.add_worker("builder", "agy", path, prompt=NOW - 400, updated_at=iso(-400))
        self.assertAlmostEqual(self.poll()[0]["quiet_s"], 150, delta=1)
        self.workers["block:builder"]["last_prompt_at"] = NOW - 10      # a new prompt is a sign of life
        self.flush()
        self.assertAlmostEqual(self.poll()[0]["quiet_s"], 10, delta=1)

    def test_a_pi_worker_is_followed_with_the_limit_of_its_ctx_entry(self):
        path = self.transcript("pi.jsonl", pi_line(-9, "user"),
                               pi_line(-8, "assistant", [pi_call("read", path="/a/x.py")], {"totalTokens": 250}))
        block = self.add_worker("local", "pi", path, ctx_percent=10.0)
        self.write(os.path.join(self.bus, ".runtime", ".ctx", "local.json"), json.dumps(
            {"agent": "pi", "role": "worker", "name": "local", "block_id": block, "limit": 1000,
             "transcript_path": path, "status": "unknown"}))
        view = self.poll()[0]
        self.assertEqual((view["agent"], view["activity"], view["tools"], view["context_percent"]),
                         ("pi", ("read", "x.py"), 1, 10.0), "a fresh snapshot keeps the collector's value")
        self.flush(age=60)
        self.assertEqual(self.poll()[0]["context_percent"], 25.0, "without one the session file is measured")
        # The registry knows the worker by its process alone: the agent comes from its .ctx entry.
        self.workers[block]["agent"] = "unknown"
        self.flush(age=60)
        self.assertEqual(self.poll()[0]["activity"], ("read", "x.py"))

    def test_a_pi_worker_after_a_model_change_counts_against_the_window_of_the_new_model(self):
        """Review of e264244: start model with 32,000 tokens, a change to a model with 128,000, then 20,000
        tokens: 15.6 %, never 62.5 % against the old window."""
        agent_dir = os.path.join(self.tmp, "pi-agent")
        self.write(os.path.join(agent_dir, "models.json"), json.dumps({"providers": {"ollama": {"models": [
            {"id": "small", "contextWindow": 32000}, {"id": "big", "contextWindow": 128000}, {"id": "open"}]}}}))
        os.environ["PI_CODING_AGENT_DIR"] = agent_dir
        path = self.transcript("pi.jsonl",
                               line({"type": "model_change", "timestamp": iso(-20), "provider": "ollama",
                                     "modelId": "small"}),
                               pi_line(-19, "user"), pi_line(-18, "assistant", usage={"totalTokens": 8000}),
                               line({"type": "model_change", "timestamp": iso(-10), "provider": "ollama",
                                     "modelId": "big"}),
                               pi_line(-9, "user"), pi_line(-8, "assistant", usage={"totalTokens": 20000}))
        block = self.add_worker("local", "pi", path)
        ctx = os.path.join(self.bus, ".runtime", ".ctx", "local.json")
        self.write(ctx, json.dumps({"agent": "pi", "role": "worker", "name": "local", "block_id": block,
                                    "limit": 32000, "model": "ollama/small", "transcript_path": path}))
        self.flush(age=60)
        self.assertEqual(self.poll()[0]["context_percent"], 15.6)
        # The same through the collector's way (core.context_fields): the value a fresh snapshot carries.
        fields = core.context_fields(self.bus, {"name": "local", "block_id": block})
        self.assertEqual((fields["context_percent"], fields["context_limit"]), (15.6, 128000))
        # A change to a model without a known window: no percentage, never the old window.
        self.append(path, line({"type": "model_change", "timestamp": iso(-5), "provider": "ollama", "modelId": "open"}),
                    pi_line(-4, "assistant", usage={"totalTokens": 20000}))
        self.assertIsNone(self.poll()[0]["context_percent"])
        fields = core.context_fields(self.bus, {"name": "local", "block_id": block})
        self.assertEqual((fields["context_percent"], fields["context_status"]), (None, "unknown"))

    def test_the_session_name_of_pi_is_no_activity(self):
        self.add_worker("local", "pi", None, program_msg="local")
        self.assertIsNone(self.poll()[0]["activity"])
        self.snapshot[0]["program_msg"] = "Error: ollama not reachable"
        self.flush()
        self.assertEqual(self.poll()[0]["activity"], ("text", "Error: ollama not reachable"))
        self.add_worker("scout", "claude", None, program_msg="scout")
        self.assertEqual(self.poll()[1]["activity"], ("text", "scout"), "only Pi's own name is left out")

    def test_all_three_clients_in_one_poll(self):
        steps = [{"title": "A", "status": "done"}, {"title": "B", "status": "in_progress"}]
        self.add_worker("a", "agy", self.transcript("a.jsonl", agy_prompt(-9), agy_call(-8, ("update_steps", {"steps": steps}))))
        self.add_worker("c", "claude", self.transcript("c.jsonl", claude_prompt(-9), claude_tool(-8, "Bash", description="Build")))
        self.add_worker("x", "codex", self.transcript("x.jsonl", codex_started(-9), codex_exec(-8, 'tools.exec_command({cmd:"make"})')))
        views = {view["name"]: view for view in self.poll()}
        self.assertEqual(views["a"]["steps"], [("A", "done"), ("B", "active")])
        self.assertEqual(views["c"]["activity"], ("text", "Build"))
        self.assertEqual(views["x"]["activity"], ("text", "make"))

    def test_polling_again_reads_only_new_lines(self):
        path = self.transcript("t.jsonl", claude_prompt(-9), claude_tool(-8, "Bash", description="Build"))
        self.add_worker("c", "claude", path)
        tracker = progress.WorkerTracker()
        self.assertEqual(self.poll(tracker)[0]["tools"], 1)
        with mock.patch.object(progress, "_read_range", wraps=progress._read_range) as reader:
            self.poll(tracker)
            self.assertEqual(reader.call_count, 0)
            self.append(path, claude_tool(-1, "Read", file_path="/a/z.py"))
            view = self.poll(tracker)[0]
        self.assertEqual((view["tools"], view["activity"]), (2, ("read", "z.py")))


class MatchTest(unittest.TestCase):
    def items(self, *texts):
        return [{"id": index, "text": text} for index, text in enumerate(texts)]

    def worker(self, name):
        return {"name": name, "block_id": "block:" + name}

    def test_a_name_counts_as_a_whole_word_in_any_case(self):
        items = self.items("⟳ `board-live-builder` builds it", "⟳ Review by Reviewer-One now", "⟳ builder-2 is ready")
        workers = [self.worker(name) for name in ("board-live-builder", "reviewer-one", "builder", "builder-2")]
        by_item, loose = progress.match_workers(items, workers)
        self.assertEqual({key: [w["name"] for w in found] for key, found in by_item.items()},
                         {0: ["board-live-builder"], 1: ["reviewer-one"], 2: ["builder-2"]})
        self.assertEqual([w["name"] for w in loose], ["builder"])    # the name of another worker is no match

    def test_the_first_item_takes_a_worker_and_one_item_may_have_several(self):
        items = self.items("⟳ alpha and beta", "⟳ beta again")
        by_item, loose = progress.match_workers(items, [self.worker("alpha"), self.worker("beta")])
        self.assertEqual({key: [w["name"] for w in found] for key, found in by_item.items()}, {0: ["alpha", "beta"]})
        self.assertEqual(loose, [])

    def test_one_worker_and_one_item_left_belong_together(self):
        items = self.items("⟳ known: alpha", "⟳ the other task")
        by_item, loose = progress.match_workers(items, [self.worker("alpha"), self.worker("zed")])
        self.assertEqual({key: [w["name"] for w in found] for key, found in by_item.items()}, {0: ["alpha"], 1: ["zed"]})
        self.assertEqual(loose, [])

    def test_no_guess_when_it_is_not_one_to_one(self):
        items = self.items("⟳ task one", "⟳ task two")
        by_item, loose = progress.match_workers(items, [self.worker("a"), self.worker("b")])
        self.assertEqual((by_item, [w["name"] for w in loose]), ({}, ["a", "b"]))
        by_item, loose = progress.match_workers(self.items("⟳ task"), [self.worker("a"), self.worker("b")])
        self.assertEqual((by_item, len(loose)), ({}, 2))
        self.assertEqual(progress.match_workers([], [self.worker("a")]), ({}, [self.worker("a")]))
        self.assertEqual(progress.match_workers(items, []), ({}, []))

    def test_regex_characters_in_a_name_are_literal(self):
        by_item, loose = progress.match_workers(self.items("⟳ a.c and (x)"), [self.worker("abc"), self.worker("(x)")])
        self.assertEqual({key: [w["name"] for w in found] for key, found in by_item.items()}, {0: ["(x)"]})
        self.assertEqual([w["name"] for w in loose], ["abc"])


def view(**fields):
    base = {"block_id": "block:w", "name": "worker", "agent": "claude", "status": "working", "blocked_kind": "",
            "started": NOW - 125, "quiet_s": 3.0, "activity": None, "tools": 0, "steps": None,
            "context_percent": None}
    return dict(base, **fields)


STEPS = [("Look", "done"), ("Plan", "done"), ("Build it", "active"), ("Test", "pending")]


class LineTest(IsolatedCase):
    def line(self, colw=60, **fields):
        return plain(progress.format_progress_line(view(**fields), colw, NOW))

    def test_steps_show_a_bar_and_the_real_count(self):
        self.assertEqual(self.line(steps=STEPS, context_percent=40.4), "  ↳ ██▓░ 2/4 · Build it · 2m · 40%")
        raw = progress.format_progress_line(view(steps=STEPS), 60, NOW)
        self.assertIn(board.DONE + "█" + board.RESET + board.DONE + "█", raw)
        self.assertIn(board.ACTIVE_BULLET + "▓" + board.RESET, raw)
        self.assertIn(board.BOX + "░" + board.RESET, raw)

    def test_a_narrow_column_drops_the_bar_then_the_extras_never_the_count(self):
        self.assertEqual(self.line(30, steps=STEPS, context_percent=40.4), "  ↳ 2/4 · Build it · 2m · 40%")
        self.assertEqual(self.line(24, steps=STEPS, context_percent=40.4), "  ↳ 2/4 · Build it · 2m")
        self.assertEqual(self.line(18, steps=STEPS, context_percent=40.4), "  ↳ 2/4 · Build it")
        self.assertEqual(self.line(14, steps=STEPS), "  ↳ 2/4 · Bui…")
        self.assertEqual(self.line(7, steps=STEPS), "  ↳ 2/4")

    def test_many_steps_share_six_cells_and_a_single_step_has_no_bar(self):
        many = [("s%d" % n, "done" if n < 3 else "pending") for n in range(12)]
        self.assertTrue(self.line(60, steps=many).startswith("  ↳ █░░░░░ 3/12"))
        many[3] = ("now", "active")
        self.assertTrue(self.line(60, steps=many).startswith("  ↳ █▓░░░░ 3/12 · now"))
        self.assertEqual(self.line(60, steps=[("Only", "active")], activity=("read", "a.py"), tools=2),
                         "  ↳ read a.py · 2× · 2m")
        self.assertEqual(self.line(60, steps=[("A", "done"), ("B", "done")]), "  ↳ ██ 2/2 · B · 2m")

    def test_without_steps_the_last_activity_with_tools_and_time(self):
        self.assertEqual(self.line(activity=("text", "Build and check"), tools=14, started=NOW - 33,
                                   context_percent=27.0), "  ↳ Build and check · 14× · 30s · 27%")
        self.assertEqual(self.line(30, activity=("text", "Build and check the whole thing"), tools=14,
                                   context_percent=27.0), "  ↳ Build and check the … · 2m")
        self.assertEqual(self.line(activity=("edit", "board.py")), "  ↳ edit board.py · 2m")

    def test_start_and_unknown_start(self):
        self.assertEqual(self.line(started=NOW - 5), "  ↳ starting… · <10s")
        self.assertEqual(self.line(started=NOW - 100), "  ↳ working · 1m")
        self.assertEqual(self.line(started=None), "  ↳ working")

    def test_blocked_quiet_done_and_waiting(self):
        self.assertEqual(self.line(status="blocked", blocked_kind="permission", started=NOW - 61),
                         "  ↳ ! blocked (permission) · 1m")
        self.assertEqual(self.line(status="blocked"), "  ↳ ! blocked · 2m")
        self.assertEqual(self.line(quiet_s=200, activity=("read", "a.py"), started=NOW - 300),
                         "  ↳ ⚠ quiet 3m · read a.py · 5m")
        self.assertEqual(self.line(status="done", context_percent=41.0), "  ↳ ✓ finished · 2m · 41%")
        self.assertEqual(self.line(status="idle", context_percent=41.0), "  ↳ waiting · 2m · 41%")
        self.assertEqual(self.line(status="unknown", started=NOW - 3700), "  ↳ waiting · 1h 01m")

    def test_quiet_only_counts_for_a_working_client_and_from_two_minutes(self):
        self.assertEqual(self.line(quiet_s=119, activity=("read", "a.py")), "  ↳ read a.py · 2m")
        self.assertTrue(self.line(quiet_s=120, activity=("read", "a.py")).startswith("  ↳ ⚠ quiet 2m"))
        self.assertEqual(self.line(status="idle", quiet_s=900), "  ↳ waiting · 2m")
        self.assertTrue(self.line(quiet_s=500, steps=STEPS).startswith("  ↳ ⚠ quiet"))   # quiet beats the bar

    def test_colours_are_the_16_colour_palette_only(self):
        every = [view(steps=STEPS), view(status="blocked"), view(status="done"), view(quiet_s=999),
                 view(activity=("text", "x"), tools=3, context_percent=50.0), view(status="idle")]
        for item in every:
            for colw in (10, 30, 60):
                for loose in (False, True):
                    raw = progress.format_progress_line(item, colw, NOW, loose=loose)
                    self.assertNotIn("38;2", raw)
                    self.assertNotIn("48;2", raw)
                    self.assertNotIn("38;5", raw)
        self.assertIn(board.HIGHLIGHT, progress.format_progress_line(view(status="blocked"), 60, NOW))
        self.assertIn(board.HIGHLIGHT, progress.format_progress_line(view(quiet_s=999), 60, NOW))
        self.assertIn(board.DONE, progress.format_progress_line(view(status="done"), 60, NOW))
        self.assertIn(board.DIM, progress.format_progress_line(view(status="idle"), 60, NOW))

    def test_a_line_never_exceeds_its_column_and_has_no_stray_control_codes(self):
        every = [view(steps=STEPS, context_percent=99.5), view(status="blocked", blocked_kind="permission-prompt"),
                 view(status="done", context_percent=5.0), view(quiet_s=999, activity=("text", "x" * 200)),
                 view(activity=("text", "ü" * 100), tools=300, started=NOW - 99999, context_percent=100.0),
                 view(activity=("text", "日本語のテキスト" * 5), tools=3), view(name="n" * 60)]
        for item in every:
            for colw in range(1, 90):
                for loose in (False, True):
                    raw = progress.format_progress_line(item, colw, NOW, loose=loose)
                    self.assertLessEqual(board.width(plain(raw)), colw, (colw, plain(raw)))
                    self.assertNotIn("\x1b[K", raw)
                    self.assertEqual(board.ANSI.sub("", raw).count("\x1b"), 0)

    def test_in_the_live_section_the_line_starts_with_the_name(self):
        raw = progress.format_progress_line(view(name="board-builder", activity=("read", "a.py")), 60, NOW, loose=True)
        self.assertEqual(plain(raw), "board-builder: read a.py · 2m")
        self.assertEqual(plain(progress.format_progress_line(view(name="board-builder", status="blocked"), 20, NOW,
                                                              loose=True)), "board…: ! blocked")

    def test_german_labels(self):
        i18n.set_language("de")
        self.assertEqual(self.line(status="blocked", blocked_kind="permission"), "  ↳ ! blockiert (permission) · 2m")
        self.assertEqual(self.line(quiet_s=200, activity=("read", "a.py")), "  ↳ ⚠ ruhig 3m · liest a.py · 2m")
        self.assertEqual(self.line(status="done"), "  ↳ ✓ fertig · 2m")
        self.assertEqual(self.line(status="idle"), "  ↳ wartet · 2m")
        self.assertEqual(self.line(started=NOW - 5), "  ↳ startet… · <10s")
        self.assertEqual(self.line(activity=("search", "x"), tools=1), "  ↳ sucht: x · 1× · 2m")
        self.assertEqual(self.line(activity=("write", "x"), tools=1), "  ↳ schreibt x · 1× · 2m")
        self.assertEqual(self.line(activity=("files", "*.py"), tools=1), "  ↳ Dateien: *.py · 1× · 2m")
        self.assertEqual(self.line(started=NOW - 100), "  ↳ arbeitet · 1m")

    def test_durations_move_in_calm_steps(self):
        self.assertEqual([progress.duration(s) for s in (0, 9, 10, 19.9, 59, 60, 119, 120, 3599, 3600, 3900, 7384)],
                         ["<10s", "<10s", "10s", "10s", "50s", "1m", "1m", "2m", "59m", "1h 00m", "1h 05m", "2h 03m"])
        self.assertEqual(progress.duration(-5), "<10s")

    def test_the_signature_changes_with_the_display_not_with_the_clock(self):
        item = view(activity=("read", "a.py"), tools=2, started=NOW - 31)
        first = progress.live_sig([item], NOW)
        self.assertEqual(progress.live_sig([item], NOW + 3), first)          # same 30 second step
        self.assertNotEqual(progress.live_sig([item], NOW + 9), first)       # 40 seconds
        self.assertNotEqual(progress.live_sig([dict(item, tools=3)], NOW), first)
        self.assertNotEqual(progress.live_sig([dict(item, status="blocked")], NOW), first)
        self.assertNotEqual(progress.live_sig([dict(item, activity=("read", "b.py"))], NOW), first)
        self.assertNotEqual(progress.live_sig([dict(item, context_percent=50.0)], NOW), first)
        self.assertEqual(progress.live_sig([], NOW), ())

    def test_no_percentage_is_made_up_for_the_steps(self):
        self.assertNotIn("%", self.line(steps=STEPS))
        self.assertNotIn("%", self.line(activity=("text", "x"), tools=4))
        self.assertNotIn("%", self.line(status="done"))


if __name__ == "__main__":
    unittest.main()
