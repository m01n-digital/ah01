"""The Windows side of the agent finder, the Rex adapter, the agent runner and the worktrees.

Most tests run on every system: they switch _platform.IS_WINDOWS on and give the code Windows paths. The
simulated ones run a whole command in a process of its own without the POSIX calls (see test_platform)."""
import contextlib
import io
import json
import ntpath
import os
import signal
import stat
import subprocess
import sys
import textwrap
import threading
import time
import types
import unittest
from unittest import mock

from ah01 import _platform, agents, core, doctor, host_rex, memory_store, park, runs, worktree
from tests import test_core, test_platform
from tests.helpers import Completed, FakeRex, IsolatedCase

POSIX = os.name == "posix"
HOME = "C:\\Users\\demo"
WORK = HOME + "\\work"


def as_windows():
    return mock.patch.object(_platform, "IS_WINDOWS", True)


def process_answer(pid, name, path, invoked=None):
    """The answer of `rex block call process` as Rex 1.0.2-preview.3 gave it on Windows."""
    entry = {"pid": pid, "user_id": 0, "user": "host\\demo", "name": name, "path": path,
             "invoked_path": invoked or path, "argv0": invoked or path, "cwd": WORK}
    return {"last_exit": None, "child": entry, "foreground": dict(entry), "home": HOME}


CLAUDE = process_answer(9060, "claude.exe", HOME + "\\.local\\bin\\claude.exe")
CODEX = process_answer(
    17132, "codex.exe",
    HOME + "\\.codex\\packages\\standalone\\releases\\0.179.0-x86_64-pc-windows-msvc\\bin\\codex.exe",
    HOME + "\\AppData\\Local\\Programs\\OpenAI\\Codex\\bin\\codex.exe")
AGY = process_answer(680, "agy.exe", HOME + "\\AppData\\Local\\agy\\bin\\agy.exe")
SHELL = process_answer(17116, "powershell.exe",
                       "C:\\WINDOWS\\System32\\WindowsPowerShell\\v1.0\\powershell.exe")


def status_answer(state, app, pid, name, **extra):
    return {"records": [{"state": state, "app": app, "effective_app": app,
                         "updated_at": "2026-12-22T15:24:19.8238674+01:00", "owner": {"pid": pid, "name": name},
                         **extra}]}


class AgentFinderTest(IsolatedCase):
    def program(self, *parts):
        return self.write(os.path.join(self.tmp, *parts), "x")

    def find(self, kind, **env):
        with as_windows():
            return agents.find_agent_binary(kind, {"USERPROFILE": self.home, **env})

    def test_path_with_pathext(self):
        exe, script = self.program("one", "claude.exe"), self.program("two", "codex.cmd")
        self.program("one", "agy")          # no extension: Windows cannot start it
        self.program("one", "pi.js")        # in PATHEXT, but no program
        path = os.pathsep.join(["", '"' + os.path.dirname(exe) + '"', os.path.dirname(script), ""])
        for extensions in ({}, {"PATHEXT": ".COM;.EXE;.BAT;.CMD;.JS"}):
            with self.subTest(extensions=extensions):
                self.assertEqual(self.find("claude", PATH=path, **extensions), exe)
                self.assertEqual(self.find("codex", PATH=path, **extensions), script)
                self.assertIsNone(self.find("agy", PATH=path, **extensions))
                self.assertIsNone(self.find("pi", PATH=path, **extensions))

    def test_never_from_the_current_directory(self):
        self.program("project", "claude.exe")
        os.chdir(os.path.join(self.tmp, "project"))
        for path in ("", ".", os.pathsep, "." + os.pathsep):
            with self.subTest(path=path):
                self.assertIsNone(self.find("claude", PATH=path))

    def test_install_locations(self):
        local, roaming = os.path.join(self.tmp, "Local"), os.path.join(self.tmp, "Roaming")
        env = {"LOCALAPPDATA": local, "APPDATA": roaming}
        expected = {
            "claude": self.program("home", ".local", "bin", "claude.exe"),
            "codex": self.program("Local", "Programs", "OpenAI", "Codex", "bin", "codex.exe"),
            "agy": self.program("Local", "agy", "bin", "agy.exe"),
            "pi": self.program("Roaming", "npm", "pi.cmd")}
        for kind, path in expected.items():
            self.assertEqual(self.find(kind, **env), path)
        self.assertIsNone(self.find("agy"), "without LOCALAPPDATA it is below the home directory")
        below_home = self.program("home", "AppData", "Local", "agy", "bin", "agy.exe")
        self.assertEqual(self.find("agy"), below_home)

    def test_names_of_processes(self):
        with as_windows():
            for name, agent in (("claude.exe", "claude"), ("CLAUDE.EXE", "claude"), ("codex.cmd", "codex"),
                                ("agy", "agy"), (HOME + "\\.local\\bin\\claude.exe", "claude"),
                                ("C:/tools/codex.exe", "codex"), ("node.exe", None), ("", None), (None, None),
                                ("C:\\claude\\python.exe", None)):
                with self.subTest(name=name):
                    self.assertEqual(agents.agent_of_program(name), agent)
        with mock.patch.object(_platform, "IS_WINDOWS", False):
            self.assertEqual(agents.agent_of_program("/usr/local/bin/codex"), "codex")
            self.assertIsNone(agents.agent_of_program("codex.exe"))


class RexAdapterTest(IsolatedCase):
    CTX = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:own", "bus_dir": None}

    def setUp(self):
        super().setUp()
        patch = as_windows()
        patch.start()
        self.addCleanup(patch.stop)

    def assess(self, process, status, lines=""):
        fake = FakeRex({("block", "call", "process"): process, ("block", "call", "program_status"): status,
                        ("capture",): lines})
        return host_rex.RexHost(env={}, run=fake).assess(self.CTX, "block:w", "w", None)

    def test_foreground_agent_of_the_measured_answers(self):
        for process, agent in ((CLAUDE, "claude"), (CODEX, "codex"), (AGY, "agy"), (SHELL, None), ({}, None)):
            self.assertEqual(host_rex.RexHost._foreground_agent(process), agent)
        for field in ("name", "invoked_path", "argv0"):     # each one is enough
            foreground = {"foreground": {field: CODEX["foreground"][field]}}
            self.assertEqual(host_rex.RexHost._foreground_agent(foreground), "codex", field)
            from ah01 import web
            host = mock.Mock()
            host.query.return_value = ({"process": foreground}, [])
            self.assertEqual(web.live_state(host, mock.Mock())[0], "codex", field)

    def test_status_of_the_measured_answers(self):
        info = self.assess(CLAUDE, status_answer("idle", "claude-code", 9060, "claude.exe"))
        self.assertEqual((info["agent"], info["agent_status"], info["foreground_pid"]), ("claude", "idle", 9060))
        info = self.assess(CODEX, status_answer("done", "codex", 17132, "codex.exe"))
        self.assertEqual((info["agent"], info["agent_status"]), ("codex", "done"))
        # Shortly after the start there is no record yet: the process tells who it is.
        info = self.assess(CODEX, {"records": []}, "› \n")
        self.assertEqual((info["agent"], info["agent_status"]), ("codex", "idle"))

    def test_a_missing_login_is_reported_as_blocked(self):
        info = self.assess(AGY, status_answer("blocked", "antigravity", 680, "agy.exe", kind="auth",
                                              msg="Sign in required"))
        self.assertEqual((info["agent"], info["agent_status"], info["blocked_kind"], info["program_msg"]),
                         ("agy", "blocked", "auth", "Sign in required"))
        self.assertNotIn("query_error", info)

    def test_shell_names_are_automatic_tab_names(self):
        for label in ("powershell.exe", "pwsh.exe", "cmd.exe", "WindowsTerminal.exe", "pwsh", "cmd",
                      "Windows PowerShell", "C:\\WINDOWS\\system32\\cmd.exe", "Window f4c4f105", "shell", ""):
            self.assertTrue(host_rex.automatic_tab(label, "x"), label)
        for label in ("cmd line docs", "Shop", "release.exe"):
            self.assertFalse(host_rex.automatic_tab(label, "x"), label)
        with mock.patch.object(_platform, "IS_WINDOWS", False):
            self.assertFalse(host_rex.automatic_tab("cmd", "x"))

    def test_calls_are_read_as_utf8(self):
        seen = []

        def run(argv, **kwargs):
            seen.append(kwargs)
            return Completed("{}")

        host_rex.RexHost(env={}, run=run).call(["rex", "ls"])
        self.assertEqual({key: seen[0].get(key) for key in ("encoding", "errors")}, _platform.UTF8_SUBPROCESS)
        script = "import sys; sys.stdout.buffer.write('Grüße ▶'.encode() + b'\\xff')"
        self.assertEqual(host_rex.RexHost(env={}).call([sys.executable, "-c", script], timeout=30), "Grüße ▶\ufffd")

    def test_programs_are_started_by_their_path(self):
        project, tools = os.path.join(self.tmp, "project"), os.path.join(self.tmp, "tools")
        for name in ("rex.exe", "git.exe"):
            self.write(os.path.join(project, name), "planted")
        os.chdir(project)
        rex, git = (os.path.join(tools, name) for name in ("rex.exe", "git.exe"))
        ctx, vault = dict(self.CTX), os.path.join(self.tmp, "vault")

        def calls():
            host = host_rex.RexHost(env={})
            host.autostart = False
            with contextlib.suppress(core.HostError):
                host.rex_json(["whoami"])
            with contextlib.suppress(core.HostError):
                host.send_keys(ctx, "block:w", ["enter"])
            host_rex.RexCollector(host, ctx)._maintain_stream(100.0)
            with contextlib.suppress(worktree.WorktreeError):
                worktree.git(["status"], project)
            with contextlib.suppress(OSError):
                memory_store.init_vault(vault, git=True)
            return doctor.collect(dict(os.environ, REX_BLOCK="block:own"))["rex"]["path"]

        proc = mock.Mock(pid=5, stdout=io.BytesIO(b""))
        proc.poll.return_value = 0
        with mock.patch.dict(os.environ, PATH=tools, PROGRAMFILES=""), \
                mock.patch.object(_platform, "_win_lock"), \
                mock.patch.object(subprocess, "run", return_value=Completed("{}")) as run, \
                mock.patch.object(subprocess, "Popen", return_value=proc) as popen:
            self.assertIsNone(calls())
            run.assert_not_called()         # nothing on PATH: the planted ones stay untouched
            popen.assert_not_called()
            self.write(rex, "real"), self.write(git, "real")
            self.assertEqual(calls(), rex)
            started = [call.args[0] for call in run.call_args_list]
            self.assertEqual([argv[0] for argv in started], [rex, rex, git, git, rex])
            self.assertEqual(popen.call_args.args[0][:3], [rex, "--autostart=false", "events"])
        for argv in started:
            if argv[0] == rex:
                self.assertEqual(argv[1], "--autostart=false", "the path does not switch the guard off")
        self.assertEqual(host_rex.rex_argv(["ls"]), ["rex", "ls"])

    def test_process_ids(self):
        with mock.patch.object(_platform, "pid_alive", return_value=False) as alive:
            self.assertFalse(host_rex.pid_alive(4))
            alive.assert_called_once_with(4)
            self.assertTrue(host_rex.pid_alive("?"), "no process id proves nothing")

    def test_event_stream_is_started_and_ended_without_process_groups(self):
        proc = mock.Mock(pid=5, stdout=io.BytesIO(b""))
        proc.poll.return_value = None
        popen = mock.Mock(return_value=proc)
        collector = host_rex.RexCollector(host_rex.RexHost(env={}, popen=popen), dict(self.CTX))
        collector._maintain_stream(100.0)
        self.assertNotIn("start_new_session", popen.call_args.kwargs)
        self.assertTrue(popen.call_args.kwargs["creationflags"])
        with mock.patch.object(_platform, "terminate_tree") as end, \
                mock.patch.object(os, "killpg", side_effect=AssertionError, create=True), \
                mock.patch.object(os, "getpgid", side_effect=AssertionError, create=True):
            collector.close()
        end.assert_called_once_with(proc)
        self.assertTrue(proc.stdout.closed)


class Status:
    """A status collector that notes what the runner does with it."""

    def __init__(self):
        self.stop, self.polling, self.closed = threading.Event(), threading.Event(), False

    def poll(self):
        self.polling.set()
        self.stop.wait(30)

    def close(self):
        assert self.stop.is_set()
        self.closed = True


class RunnerTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        patch = as_windows()
        patch.start()
        self.addCleanup(patch.stop)

    def child(self, code):
        return [sys.executable, "-c", textwrap.dedent(code)]

    def test_exit_code_and_status_thread(self):
        status = Status()
        before = signal.getsignal(signal.SIGINT)
        code = core.run_pty("", child_argv=self.child("import sys, time; time.sleep(0.3); sys.exit(7)"),
                            status=status, kind="claude")
        self.assertEqual(code, 7)
        self.assertTrue(status.polling.is_set() and status.stop.is_set() and status.closed)
        self.assertIs(signal.getsignal(signal.SIGINT), before, "the handlers are put back")
        self.assertEqual(core.run_agent_windows(self.child("pass")), 0)

    def test_codes_of_a_crash_keep_their_bits(self):
        for raw, expected in ((0xC0000005, -1073741819), (0xC000013A, -1073741510), (0x7FFFFFFF, 0x7FFFFFFF)):
            proc = mock.Mock(returncode=raw)
            proc.poll.return_value = raw
            with mock.patch.object(core.subprocess, "Popen", return_value=proc):
                self.assertEqual(core.run_agent_windows(["claude.exe"]), expected)
            self.assertEqual(expected & 0xFFFFFFFF, raw)

    def test_a_missing_agent(self):
        status, err = Status(), io.StringIO()
        with contextlib.redirect_stderr(err):
            code = core.run_agent_windows([os.path.join(self.tmp, "gone.exe")], status=status, kind="codex")
        self.assertEqual(code, 127)
        self.assertIn("ah01: codex could not start", err.getvalue())
        self.assertTrue(status.closed)

    @unittest.skipUnless(POSIX, "sends the signal with os.kill")
    def test_ctrl_c_belongs_to_the_agent(self):
        ready = os.path.join(self.tmp, "ready")
        argv = self.child(f"""
            import signal, sys, time
            signal.signal(signal.SIGINT, lambda *_: sys.exit(42))
            open({ready!r}, "w").close()
            time.sleep(30)
        """)
        children, real = [], subprocess.Popen

        def popen(*args, **kwargs):
            children.append(real(*args, **kwargs))
            return children[-1]

        def ctrl_c():
            deadline = time.monotonic() + 20
            while not os.path.exists(ready) and time.monotonic() < deadline:
                time.sleep(0.01)
            os.kill(os.getpid(), signal.SIGINT)      # both get it, as on a console
            children[0].send_signal(signal.SIGINT)

        thread = threading.Thread(target=ctrl_c)
        with mock.patch.object(core.subprocess, "Popen", popen):
            thread.start()
            self.assertEqual(core.run_agent_windows(argv), 42)
        thread.join()

    @unittest.skipUnless(POSIX, "sends the signal with os.kill")
    def test_a_terminated_launcher_ends_the_agent(self):
        timer = threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM))

        def end(proc):
            proc.kill()
            proc.wait()

        with mock.patch.object(_platform, "terminate_tree", side_effect=end) as ended:
            timer.start()
            self.assertEqual(core.run_agent_windows(self.child("import time; time.sleep(30)")),
                             128 + signal.SIGTERM)
        ended.assert_called_once()

    def test_a_batch_file_gets_no_text_that_cmd_would_run(self):
        shim = os.path.join(self.tmp, "claude.cmd")
        with mock.patch.object(core.subprocess, "Popen", side_effect=AssertionError("started")):
            for prompt in ("fix a & del b", "100%", 'say "x"', "line 1\nline 2", "a | b", "a > b", "^"):
                err = io.StringIO()
                with self.subTest(prompt=prompt), contextlib.redirect_stderr(err):
                    self.assertEqual(core.run_agent_windows([shim, "--", prompt], kind="claude"), 127)
                self.assertIn("batch file", err.getvalue())
        self.assertIsNone(core.windows_agent_error([shim, "--model", "opus", "--", "▶ Get ready"]))
        self.assertIsNone(core.windows_agent_error(["C:\\x\\claude.exe", "--", "a & b\n%PATH%"]))

    def test_console_modes_are_put_back(self):
        modes, written = {-10: 0x1F7, -11: 0x3}, []

        class Api:
            def __init__(self):
                self.GetStdHandle = mock.Mock(side_effect=lambda n: n - (1 << 32))
                self.GetConsoleMode = mock.Mock(side_effect=self.get)
                self.SetConsoleMode = mock.Mock(side_effect=self.set)

            def get(self, handle, target):
                target._obj.value = modes[handle]
                return 1

            def set(self, handle, mode):
                modes[handle] = mode
                return 1

        import ctypes
        with mock.patch.object(ctypes, "WinDLL", return_value=Api(), create=True), \
                mock.patch.object(core, "write_all", lambda fd, data: written.append((fd, data))):
            with core.windows_console() as write:
                self.assertEqual(modes[-11], 0x7, "escape sequences are switched on")
                write(b"x")
                modes.update({-10: 0, -11: 0})       # an agent that crashed
        self.assertEqual((modes, written), ({-10: 0x1F7, -11: 0x3}, [(1, b"x")]))


class StartTest(IsolatedCase):
    @unittest.skipUnless(POSIX, "the fake agent is a shell script")
    def test_start_runs_the_agent_in_this_process(self):
        seen = os.path.join(self.tmp, "seen")
        self.fake_bin("claude.exe", f'#!/bin/sh\necho "$PPID $*" > "{seen}"\nexit 5\n')
        self.write(self.config_file, "[quota]\nfetch_claude_usage = false\n")
        project = os.path.join(self.tmp, "project")
        os.makedirs(project)
        os.chdir(project)
        adapter = test_core.FakeAdapter()
        with as_windows(), mock.patch.object(_platform, "_win_pid_alive", return_value=True), \
                mock.patch.object(_platform, "_win_lock"), mock.patch.object(_platform, "ntpath", os.path), \
                mock.patch.object(os, "execv", side_effect=AssertionError("execv")), \
                mock.patch.object(os, "fork", side_effect=AssertionError("fork"), create=True), \
                mock.patch.object(core, "hook_active", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()):
            code = core.main(["--claude", "Look", "around"], adapter=adapter)
        self.assertEqual(code, 5)
        with open(seen, encoding="utf-8") as handle:
            parent, _, arguments = handle.read().strip().partition(" ")
        self.assertEqual(int(parent), os.getpid(), "no process in between")
        self.assertTrue(arguments.endswith("-- Look around"), arguments)
        bus = os.environ["BUS_DIR"]
        self.assertEqual(runs.read_manifest(bus)["conductor_pid"], os.getpid())


class LauncherTest(IsolatedCase):
    def launcher(self, argv0, **env):
        with as_windows(), mock.patch.object(sys, "argv", [argv0]), mock.patch.dict(os.environ, env):
            return core.launcher_path()

    def test_ah01_exe(self):
        exe = self.write(os.path.join(self.tmp, "Scripts", "ah01.exe"), "x")
        self.assertEqual(self.launcher(exe), exe)
        # The .exe of pip and uv starts Python with an argv[0] without its extension.
        self.assertEqual(self.launcher(exe[:-4]), exe)
        self.assertEqual(self.launcher(os.path.join(self.tmp, "other.py"), AH01_EXECUTABLE="C:\\x\\ah01.exe"),
                         "C:\\x\\ah01.exe")
        with mock.patch.object(sys, "executable", os.path.join(self.tmp, "Scripts", "python.exe")):
            self.assertEqual(self.launcher("-m"), exe)

    def test_posix_name_stays(self):
        script = self.write(os.path.join(self.tmp, "bin2", "ah01"), "x")
        with mock.patch.object(_platform, "IS_WINDOWS", False), mock.patch.object(sys, "argv", [script]):
            self.assertEqual(core.launcher_path(), script)


class CheckGateTest(IsolatedCase):
    def test_cmd_gets_the_command_as_it_was_written(self):
        command = 'python -c "print(1)" && echo "a b"'
        with as_windows(), mock.patch.dict(os.environ, {"COMSPEC": "C:\\WINDOWS\\system32\\cmd.exe"}):
            self.assertEqual(core.check_gate_command(command), {
                "args": f'"C:\\WINDOWS\\system32\\cmd.exe" /d /s /c "{command}"',
                "executable": "C:\\WINDOWS\\system32\\cmd.exe"})
            del os.environ["COMSPEC"]
            self.assertTrue(core.check_gate_command("x")["executable"].startswith("C:\\"), "never a bare name")

    def test_windows_branch(self):
        proc = mock.Mock(returncode=None)
        proc.communicate.side_effect = [subprocess.TimeoutExpired("x", 1), ("Grüße", "")]
        proc.poll.return_value = 1
        with as_windows(), mock.patch.object(core.subprocess, "Popen", return_value=proc) as popen, \
                mock.patch.object(_platform, "terminate_tree") as end, \
                mock.patch.object(os, "killpg", side_effect=AssertionError, create=True):
            result = core.run_check_gate("pytest")
        self.assertEqual(result, {"exit_code": None, "timed_out": True, "output": "Grüße"})
        end.assert_called_once_with(proc)
        options = popen.call_args.kwargs
        self.assertEqual((options["encoding"], options["errors"]), ("utf-8", "replace"))
        self.assertTrue(options["creationflags"])
        self.assertNotIn("start_new_session", options)

    @unittest.skipIf(POSIX, "runs cmd.exe")
    def test_real_cmd(self):
        result = core.run_check_gate(f'"{sys.executable}" -c "print(\'a b\')" && exit 3')
        self.assertEqual((result["exit_code"], result["output"]), (3, "a b"))


class ClaudeFolderTest(IsolatedCase):
    CATALOG = {"fetchedAt": 5, "catalog": {"surface": "cc", "config": {"models": [
        {"id": "claude-opus-5-6", "name": "Opus 5.6", "runtime": {"family": "opus"}}]}}}

    def write_catalog(self, folder):
        self.write(os.path.join(folder, "cache", "model-catalog", "x-cc.json"), json.dumps(self.CATALOG))

    def test_catalog(self):
        self.write_catalog(os.path.join(self.home, ".claude"))
        with as_windows():
            models, aliases = core.claude_catalog()
        self.assertEqual(([m["slug"] for m in models], aliases), (["claude-opus-5-6"], {"opus": "claude-opus-5-6"}))

    def usage(self, home, config_dir):
        """The name of the cache file claude_usage opens under Windows path rules."""
        opened = []

        def no_open(path, *_args):
            opened.append(ntpath.basename(path))
            raise OSError("not in this test")

        cfg = types.SimpleNamespace(fetch_claude_usage=False)
        env = {"USERPROFILE": home, "CLAUDE_CONFIG_DIR": config_dir, "XDG_CACHE_HOME": self.tmp}
        with as_windows(), mock.patch.dict(os.environ, env, clear=True), mock.patch("os.path", ntpath), \
                mock.patch.object(os, "open", no_open), mock.patch.object(os, "makedirs"):
            core.claude_usage(cfg, fetch=False)
        return opened[-1]

    def test_the_default_folder_is_recognised_in_any_spelling(self):
        for config_dir in (HOME + "\\.claude", "C:/Users/demo/.claude", "c:\\users\\Demo/.claude\\"):
            with self.subTest(config_dir=config_dir):
                self.assertEqual(self.usage(HOME, config_dir), "claude-usage.json")
        self.assertRegex(self.usage(HOME, "D:\\claude"), r"^claude-usage-[0-9a-f]{16}\.json$")


class OutputTest(unittest.TestCase):
    def test_setup_command_uses_utf8_before_dispatch(self):
        from ah01 import cli
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with as_windows(), mock.patch.object(sys, "stdout", stream):
            self.assertEqual(cli.main(["--version"]), 0)
            self.assertEqual(stream.encoding, "utf-8")

    def test_a_pipe_is_utf8(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        with mock.patch.object(sys, "stdout", stream):
            with mock.patch.object(_platform, "IS_WINDOWS", False):
                _platform.utf8_streams()
            self.assertEqual(stream.encoding, "cp1252", "nothing changes elsewhere")
            with as_windows():
                _platform.utf8_streams()
            print("▶ Grüße", end="")
            stream.flush()
        self.assertEqual(raw.getvalue(), "▶ Grüße".encode())


class WorktreePathTest(IsolatedCase):
    def canonical(self, path, existing=(), links=()):
        """worktree.canonical with the path rules of Windows and these folders."""
        def lstat(name, **_):
            if name in links:
                return types.SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400,
                                             st_reparse_tag=0xA0000003)       # a junction
            if name in existing:
                return types.SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x10, st_reparse_tag=0)
            raise FileNotFoundError(name)

        with as_windows(), mock.patch("os.path", ntpath), mock.patch.object(os, "lstat", lstat), \
                mock.patch.object(ntpath, "realpath", lambda name, **_: ntpath.normpath(name)):
            return worktree.canonical(path)

    def test_drive_and_share(self):
        self.assertEqual(self.canonical(WORK), WORK)
        self.assertEqual(self.canonical("C:/Users/demo/../demo/work/", ("C:\\Users", HOME)), WORK)
        self.assertEqual(self.canonical("\\\\server\\share\\a"), "\\\\server\\share\\a")
        for path in ("work", "C:work", ""):
            with self.subTest(path=path), self.assertRaises(worktree.WorktreeError):
                self.canonical(path)

    def test_a_junction_is_a_link(self):
        with self.assertRaises(worktree.WorktreeError) as caught:
            self.canonical(WORK, ("C:\\Users",), (HOME,))
        self.assertIn(HOME, str(caught.exception))

    def test_there_are_no_legacy_folders(self):
        env = {name: value for name, value in os.environ.items() if name != "AH01_WORK_ROOT"}
        with mock.patch.object(runs, "LEGACY_WORK_ROOT", None):
            self.assertIsNone(worktree.legacy_root(self.tmp, env))
            manifest = {"sessions": [{"windows": [{"blocks": [{"bus_dir": self.tmp}]}]}]}
            self.assertEqual(park.tmp_work_warnings(manifest, env), [])


@unittest.skipUnless(POSIX, "simulates Windows on POSIX")
class SimulatedCoreTest(test_platform.FolderCase):
    simulate = test_platform.SimulatedWindowsTest.simulate

    def test_registry_locks_files_and_models(self):
        done = self.simulate(r"""
import json, time
from ah01 import core, runs
state = runs.state_dir()
run_id, bus = runs.create_run(state, "demo")
runs.write_manifest(bus, runs.new_manifest(run_id, "demo", "demo", None, {}, os.getcwd(), "claude", time.time()))
assert core.registry_update(bus, lambda reg: reg.update({"block:1": {"name": "w"}}))
assert core.registry_load(bus) == {"block:1": {"name": "w"}}
with core.spawn_lock(bus, strict=True):
    path = os.path.join(bus, ".runtime", core.SPAWN_LOCK)
    fd = os.open(path, os.O_RDWR)
    try:
        real_fcntl.flock(fd, real_fcntl.LOCK_EX | real_fcntl.LOCK_NB)
        raise AssertionError("not locked")
    except BlockingIOError:
        pass
core.publish_quota(bus, {"claude": {"enabled": True}})
core.publish_quota(bus, {"codex": {"enabled": False}})
raw = open(os.path.join(bus, ".runtime", "quota.json"), "rb").read()
assert b"\r" not in raw and set(json.loads(raw)) == {"claude", "codex"}
core.write_exclusive("new.md", "a\nb\n")
assert open("new.md", "rb").read() == b"a\nb\n" and [n for n in os.listdir(".") if n.endswith(".tmp")] == []
runs.write_atomic("result-w.md", "text\n")
os.mkdir("folder")
assert core.kept_report_body("result-w.md") == "text\n"
assert core.kept_report_body("folder") is None and core.kept_report_body("gone") is None

catalog = os.path.join(os.environ["USERPROFILE"], ".claude", "cache", "model-catalog")
os.makedirs(catalog)
with open(os.path.join(catalog, "a-cc.json"), "w") as handle:
    json.dump({"fetchedAt": 5, "catalog": {"config": {"models": [{"id": "claude-opus-5-6"}]}}}, handle)
os.environ.pop("CLAUDE_CONFIG_DIR", None)
os.environ["PATH"] = os.path.abspath("bin")
assert core.main(["--models"]) == 0
""")
        claude = json.loads(done.stdout)["claude"]
        self.assertEqual((claude["source"], claude["models"][0]["slug"]), ("model-catalog", "claude-opus-5-6"))

    def test_worktree_from_creation_to_removal(self):
        self.simulate(r"""
import time
from ah01 import runs, worktree as wt
def git(*args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd="repo", check=True,
                   stdout=subprocess.DEVNULL)
os.mkdir("repo")
git("init", "-q")
open("repo/a.txt", "w").write("a\n")
git("add", "."), git("commit", "-q", "-m", "first")
state = runs.state_dir()
run_id, bus = runs.create_run(state, "demo")
with wt.run_lock(bus):
    rec = wt.create(bus, "Grüße", os.path.abspath("repo"))
assert os.path.isfile(os.path.join(rec["path"], "a.txt")) and list(wt.load(bus)) == ["Grüße"]
assert wt.legacy_root(bus) is None
shutil.rmtree(rec["path"])                                  # git's own entry goes through rmtree_readonly
result = wt.remove(bus, "Grüße", active={})
assert result["status"] == "removed", result
assert wt.load(bus) == {} and os.listdir("repo/.git").count("worktrees") in (0, 1)
""")


if __name__ == "__main__":
    unittest.main()
