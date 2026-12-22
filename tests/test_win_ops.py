"""Windows process discovery, restoring Rex blocks, agent updates and web server options."""
import ctypes as ct
import io
import json
import os
import struct
import subprocess
import sys
import time
import unittest
from unittest import mock

from ah01 import _platform, _win_procs as procs, agents, core, host_rex, park, runs, updater, web
from tests.helpers import FakeRex, IsolatedCase
from tests.test_park import Rex, window


class ProcessTest(unittest.TestCase):
    def setUp(self):
        self.kernel, self.nt = mock.Mock(), mock.Mock()
        self.error = 18
        self.cmd = r'"C:\Tools here\codex.exe" resume "ö 😀"'
        self.start = 1711111111
        self.rows = iter([(10, 4, "codex.exe"), (11, 10, "denied.exe"), (12, 11, "wow.exe")])
        self.kernel.CreateToolhelp32Snapshot.return_value = 90
        self.kernel.Process32FirstW.side_effect = self.kernel.Process32NextW.side_effect = self.next
        self.kernel.OpenProcess.side_effect = lambda access, inherit, pid: None if pid == 11 else pid
        self.kernel.GetProcessTimes.side_effect = self.times
        self.kernel.IsWow64Process.side_effect = self.wow
        self.nt.NtQueryInformationProcess.side_effect = self.query
        self.kernel.ReadProcessMemory.side_effect = self.read
        for patch in (mock.patch.object(procs, "_api", return_value=(self.kernel, self.nt)),
                      mock.patch.object(ct, "get_last_error", lambda: self.error, create=True),
                      mock.patch.object(ct, "WinError", lambda n: OSError(n, "snapshot failed"), create=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def next(self, handle, ptr):
        entry = ptr._obj
        self.assertEqual(entry.dwSize, ct.sizeof(procs._Entry))
        try:
            entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile = next(self.rows)
        except StopIteration:
            return False
        return True

    def times(self, handle, created, *unused):
        created._obj.value = (self.start + 11644473600) * 10_000_000
        return True

    def wow(self, handle, wow):
        wow._obj.value = int(handle == 12)
        return True

    def query(self, handle, kind, data, size, unused):
        self.assertEqual((handle, kind, size), (10, 0, 48))
        data[1] = 0x100000000
        return 0

    def read(self, handle, address, buf, size, count):
        raw = self.cmd.encode("utf-16-le")
        value = {0x100000020: struct.pack("<Q", 0x200000000),
                 0x200000070: struct.pack("<HH4xQ", len(raw), len(raw) + 2, 0x300000000),
                 0x300000000: raw}[address]
        self.assertEqual(size, len(value))
        buf.raw = value
        count._obj.value = size
        return True

    def test_snapshot_with_inaccessible_parent_and_wow64(self):
        table = procs.process_table()
        self.kernel.CreateToolhelp32Snapshot.assert_called_once_with(2, 0)
        self.kernel.OpenProcess.assert_any_call(0x1010, False, 11)
        self.assertEqual(table[10], dict(name="codex.exe", ppid=4, cmd=self.cmd, start=self.start, accessible=True))
        self.assertEqual(table[11], dict(name="denied.exe", ppid=10, cmd="denied.exe", start=None, accessible=False))
        self.assertEqual(table[12], dict(name="wow.exe", ppid=11, cmd="wow.exe", start=self.start, accessible=False))
        self.assertEqual(park.descendants(table, [10]), [10, 11, 12])
        self.assertEqual(self.nt.NtQueryInformationProcess.call_count, 1)
        self.assertEqual(self.kernel.CloseHandle.call_args_list, [mock.call(i) for i in (10, 12, 90)])

    def test_single_process_and_short_read(self):
        self.assertEqual(procs.process_cmdline(10), self.cmd)
        self.error = 5
        self.assertIsNone(procs.process_cmdline(11))
        self.kernel.ReadProcessMemory.side_effect = None  # count remains zero
        self.assertIsNone(procs.process_cmdline(10))
        self.assertEqual(self.kernel.CloseHandle.call_count, 2)
        self.kernel.CreateToolhelp32Snapshot.assert_not_called()

    def test_failed_or_partial_enumeration_is_never_an_empty_list(self):
        self.error = 5
        with self.assertRaises(OSError):
            procs.process_table()
        self.kernel.CloseHandle.assert_called_with(90)
        self.kernel.CreateToolhelp32Snapshot.return_value = ct.c_void_p(-1).value
        with self.assertRaises(OSError):
            procs.process_table()

    def test_roundtrip(self):
        args = [r"C:\Program Files\app.exe", "A B", "O'Brien", "a&b", "C:\\Program Files\\", "",
                'a"b', '%PATH%', '$HOME', '\t', '\\\\"x', 'ä😀', r'\\server\share']
        self.assertEqual(procs.split_win_cmdline(subprocess.list2cmdline(args)), args)
        self.assertEqual(procs.split_win_cmdline('  a\t"b""c"  ""  '), ["a", 'b"c', ""])


@unittest.skipUnless(sys.platform == "win32" and ct.sizeof(ct.c_void_p) == 8, "native Windows x64 only")
class NativeTest(unittest.TestCase):
    def test_current_process(self):
        row = procs.process_table()[os.getpid()]
        self.assertEqual(row["ppid"], os.getppid())
        self.assertTrue(row["accessible"])
        self.assertEqual(row["cmd"], procs.process_cmdline(os.getpid()))
        self.assertLessEqual(row["start"], time.time())


class WindowsCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        windows = mock.patch.object(_platform, "IS_WINDOWS", True)
        windows.start()
        self.addCleanup(windows.stop)
        if os.name != "nt":
            # Use real POSIX locks in these isolated integration tests.
            import fcntl

            def lock(fd, flags):
                fcntl.flock(fd, fcntl.LOCK_UN if flags is None else
                            (fcntl.LOCK_EX if flags & 2 else fcntl.LOCK_SH) | (fcntl.LOCK_NB if flags & 1 else 0))
            patch = mock.patch.object(_platform, "_win_lock", lock)
            patch.start()
            self.addCleanup(patch.stop)


class ParkTest(WindowsCase):
    def test_table_and_legacy_injection(self):
        with mock.patch.object(procs, "process_table", return_value={1: {}}) as get:
            self.assertEqual(park.process_table(park.Situation().run, 12), {1: {}})
            self.assertEqual(park.process_table(Rex(ps="15 1 00:01 foo"), 12)[15]["start"], 11)
            get.assert_called_once_with(12)
            get.side_effect = OSError("snapshot failed")
            with self.assertRaises(core.HostError):
                park.process_table(host_rex.run_program, 12)

    def test_paths_shells_and_clients(self):
        self.assertEqual(park.Situation(env={"USERPROFILE": r"C:\User"}).home, r"C:\User")
        self.assertEqual(park.folder_of({"url": "file:///C:/Users/O%27Brien/a%20b"}, {}, ""),
                         r"C:\Users\O'Brien\a b")
        self.assertEqual(park.folder_of({"url": "file://host/share/a%20b"}, {}, ""), r"\\host\share\a b")
        for shell in ["powershell.exe", "cmd.exe", "PwSh.EXE", "cmd", "powershell"]:
            self.assertTrue(park.is_shell({"argv0": "C:\\Program Files\\" + shell}))
        for name in ("claude", "codex", "agy", "ah01"):
            cmd = f'"D:\\Some Tools\\{name}.EXE" --model opus'
            self.assertEqual(park.program(cmd), name)
            if name != "ah01":
                self.assertEqual(park.recognize(cmd)["agent"], name)
                self.assertEqual(park.model_from(name, cmd)[0], "opus")
        self.assertEqual(park.program(r'"C:\App Data\Claude\versions\2.1.355"'), "claude")
        self.assertEqual(park.program(r'"C:\A=B\codex.exe"'), "codex")
        self.assertEqual(park.recognize_rex({"name": "AGY.exe"})["agent"], "agy")
        self.assertIsNone(park.recognize('ah01.exe --update-agents --agent codex')["type"])
        self.assertIsNone(park.recognize('codex.exe "--pty-run example"')["payload"].get("kind"))

    def test_windows_launcher_and_viewers(self):
        exe = r'"C:\App Space\ah01.exe"'
        for kind in ("board", "gallery"):
            cmd = f'python.exe {exe} --lang en --{kind} "C:\\Work Space\\view"'
            info = park.recognize(cmd)
            self.assertEqual((info["type"], info["payload"]["file"]), (kind, r"C:\Work Space\view"))
            self.assertIsNone(park.recognize(f"{exe} --{kind} list")["type"])
        info = park.recognize(exe + ' --worker scan --kind codex --model gpt-x -- "secret"')
        self.assertEqual((info["type"], info["agent"], info["payload"]["worker"]), ("launcher", "codex", "scan"))
        self.assertNotIn("secret", str(info))
        table = {11: dict(cmd=exe, ppid=1, start=10), 12: dict(cmd="claude.exe", ppid=11, start=11)}
        chain = park.block_processes({"child": {"pid": 11}}, table)
        self.assertEqual([(p["type"], p["agent"]) for p in chain], [("launcher", "claude"), ("agent", "claude")])

    def test_launcher_ignores_callers_role_and_default_agent(self):
        cmd = "ah01.exe --worker scan --kind codex"
        info = park.recognize(cmd)
        self.assertEqual((info["type"], info["payload"]["worker"]), ("launcher", "scan"))
        with mock.patch.dict(os.environ, AH01_SOLO="1", AH01_AGENT="invalid"):
            with self.assertRaises(core.UsageError):
                core.parse_start(cmd.split()[1:], "ah01")
            self.assertEqual(park.recognize(cmd), info)
            self.assertEqual(park.recognize("ah01.exe --worker scan")["type"], "launcher")

    def test_reused_parent_pid_does_not_attach_an_older_agent(self):
        proc = {"child": {"name": "powershell.exe", "pid": 10}}
        table = {10: dict(ppid=1, start=10, cmd="powershell.exe"),
                 11: dict(ppid=10, start=8, cmd="codex.exe"),
                 12: dict(ppid=11, start=12, cmd="claude.exe")}
        self.assertEqual(park.block_state(proc, table), "shell")
        for start in (9, None, 11):
            table[11]["start"] = start
            self.assertEqual(park.descendants(table, [10]), [10, 11, 12])

    def test_park_windows_worker_from_solo(self):
        with mock.patch.dict(os.environ, AH01_SOLO="1"):
            self.check_park_worker()

    def test_park_windows_worker_with_fresh_context(self):
        self.check_park_worker()

    def check_park_worker(self):
        now = time.time()
        run_id, bus = runs.create_run(self.state, "demo", now=now - 100)
        ctx = dict(session_id="s", window_id="w", block_id="main")
        runs.write_manifest(bus, runs.new_manifest(run_id, "demo", "demo", None, ctx, self.tmp, "claude", now))
        core.registry_update(bus, lambda reg: reg.update(b=dict(name="scan", agent="codex")))
        runs.write_ctx(bus, runs.ctx_key("worker", "scan", "b"),
                       runs.ctx_entry("codex", "worker", "scan", "b", "conv-123"))
        fake = FakeRex({
            ("session", "ls"): {"sessions": [{"session_id": "s"}]},
            ("session", "inspect", "s"): {"windows": [window("w", [("b", "scan", [0, 0, 1, 1])])]},
            ("api", "call", "server.status"): {"instance_id": "now"},
            ("block", "call", "b", "process"): {"child": {"name": "powershell.exe", "pid": 10},
                                               "foreground": {"name": "codex.exe", "pid": 12}},
            ("block", "call", "b", "pwd"): {"url": "file:///C:/Work%20Space"},
            ("block", "call", "b", "program_status"): {"records": [{"state": "idle"}]},
        })
        situation = park.Situation(host=host_rex.RexHost(run=fake))
        situation.run = host_rex.run_program
        table = {10: dict(ppid=1, start=now - 100, cmd="powershell.exe"),
                 11: dict(ppid=10, start=now - 60, cmd='ah01.exe --worker scan --kind codex -- "private prompt"'),
                 12: dict(ppid=11, start=now - 59, cmd='codex.exe --model gpt-x "private prompt"')}
        with mock.patch.object(procs, "process_table", return_value=table):
            for flag in ("--dry-run", "--no-stop"):
                out = io.StringIO()
                self.assertEqual(park.cmd_park("ah01", [flag, "--json"], situation, out), 0)
                data = json.loads(out.getvalue())
                self.assertFalse(data["stops"])
                self.assertNotIn("private prompt", out.getvalue())
                block = data["manifest"]["sessions"][0]["windows"][0]["blocks"][0]
                self.assertEqual((block["kind"], block.get("worker_name"), block["agent"], block["cwd"]),
                                 ("worker", "scan", "codex", r"C:\Work Space"))
                self.assertEqual((block["run_id"], block["bus_dir"]), (run_id, bus))
                self.assertEqual((block["conversation_id"], block["conversation_source"]), ("conv-123", "ctx"))
                self.assertEqual(os.path.isfile(park.park_file(self.state)), flag == "--no-stop")
        self.assertFalse(fake.sent("server", "stop"))
        fake.answers["api", "call", "server.status"] = {"instance_id": "next"}
        self.assertEqual(park.parked_conversation(situation.host, self.state, dict(ctx, block_id="b"),
                                                  "codex", "scan", bus), "conv-123")

    def test_direct_worker_start_preserves_early_pid_and_rejects_missing_run(self):
        fake = FakeRex({("split",): {"block_ids": ["new"]}})
        situation = park.Situation(host=host_rex.RexHost(run=fake))
        resume = park.Resume(situation, {"parked_ts": time.time()})
        resume.instance = "now"
        resume.launcher = r"C:\App Space\ah01.exe"
        block = dict(kind="worker", block_id="old", agent="codex", worker_name="scan", label="scan",
                     cwd=self.tmp, bus_dir=os.path.join(self.tmp, "missing"), conversation_id="conv-123")
        with self.assertRaises(core.HostError):
            resume.new_block("s", "a", block, "right")
        self.assertFalse(fake.sent("split"))
        block["bus_dir"] = self.home
        target = resume.new_block("s", "a", block, "right")
        split, = fake.sent("split")
        self.assertEqual(split[split.index("--") + 1:], [resume.launcher, "--worker", "scan", "--kind", "codex",
                                                       "--bus", self.home, "--resume-session", "conv-123"])
        core.registry_update(self.home, lambda reg: reg.update(new={"pid": 42}))
        resume.block({"session_id": "s"}, "s", {"window_id": "w"}, "w", block, target, True)
        worker = runs.read_registry(self.home)["new"]
        self.assertEqual((worker["name"], worker["pid"]), ("scan", 42))
        self.assertFalse(fake.sent("send"))
        with self.assertRaises(core.HostError):
            resume.new_block("s", "a", block, "right")
        self.assertEqual(len(fake.sent("split")), 1)

    def test_missing_run_does_not_block_adjacent_board(self):
        fake = FakeRex({("split",): {"block_ids": ["new"]}})
        resume = park.Resume(park.Situation(host=host_rex.RexHost(run=fake)), {"parked_ts": time.time()})
        resume.instance = "now"
        resume.launcher = r"C:\Tools\ah01.exe"
        blocks = [dict(block_id="a", label="", kind="other", rect=dict(x=0, y=0, w=1, h=2)),
                  dict(block_id="b", label="scan", kind="worker", worker_name="scan", agent="codex",
                       bus_dir=os.path.join(self.tmp, "missing"), rect=dict(x=1, y=0, w=1, h=1)),
                  dict(block_id="c", label="board", kind="board", board_path="board.md",
                       rect=dict(x=1, y=1, w=1, h=1))]
        resume.window({"session_id": "s"}, "s", dict(window_id="w", blocks=blocks), "w", ["a"],
                      dict(ids={"a"}, parked={"a", "b", "c"}, labels={}), False)
        self.assertCountEqual([(e["parked_as"], e["status"]) for e in resume.entries],
                              [("a", "untouched"), ("b", "refused"), ("c", "resumed")])
        split, = fake.sent("split")
        self.assertEqual(split[-3:], [resume.launcher, "--board", "board.md"])

    def test_existing_shell(self):
        launcher = r"C:\Tool's Path\ah01.exe"
        path = "C:\\Files & More\\O'Brien\\"
        block = dict(kind="board", board_path=path)
        line = park.start_command(park.Situation(), block, launcher)
        self.assertIn("-NoNewWindow -Wait -FilePath 'C:\\Tool''s Path\\ah01.exe'", line)
        self.assertIn(subprocess.list2cmdline(["--board", path]).replace("'", "''"), line)
        self.assertNotIn("&&", line)
        self.assertEqual(park._windows_line("powershell", path, []), "Set-Location -LiteralPath 'C:\\Files & More\\O''Brien\\'")
        self.assertEqual(park._windows_line("cmd", path, []), f'cd /d "{path}"')
        with self.assertRaises(core.HostError):
            park._windows_line("cmd", "%PATH%", [])
        with self.assertRaises(core.HostError):
            park._windows_line("powershell", "bad\nexit", [])

    def test_resume_missing_split_runs_argv_once_and_dry_run_writes_nothing(self):
        fake = FakeRex({
            ("session", "ls"): {"sessions": [{"session_id": "s"}]},
            ("session", "inspect", "s"): {"windows": [window("w", [("a", "", [0, 0, 1, 1])])]},
            ("api", "call", "server.status"): {"instance_id": "now"},
            ("block", "call", "a", "process"): {"child": {"name": "powershell.exe", "pid": 5}},
            ("block", "call", "a", "pwd"): {"pwd": self.tmp},
            ("split",): {"block_ids": ["new"]},
        })
        situation = park.Situation(host=host_rex.RexHost(run=fake))
        path = "C:\\A B\\O'Brien\\%PATH%\\$HOME\\"
        launcher = r"C:\App Space\ah01.exe"
        blocks = [dict(block_id="a", label="", kind="shell", cwd=self.tmp),
                  dict(block_id="b", label="board", kind="board", board_path=path, cwd=self.tmp)]
        manifest = dict(schema_version=1, parked_ts=time.time(), server_instance="now",
                        sessions=[dict(session_id="s", label="demo", windows=[dict(window_id="w", label="", blocks=blocks)])])
        file = self.write(os.path.join(self.tmp, "park.json"), json.dumps(manifest))
        with mock.patch.object(core, "launcher_path", return_value=launcher):
            for dry in (True, False):
                out = io.StringIO()
                args = ["--json", "--file", file] + (["--dry-run"] if dry else [])
                self.assertEqual(park.cmd_resume_all("ah01", args, situation, out), 0, out.getvalue())
                self.assertEqual(json.loads(out.getvalue())["blocks"][0]["status"], "resumed")
                if dry:
                    self.assertFalse(fake.sent("split"))
                    self.assertFalse(os.path.exists(park.park_dir(self.state)))
        split, = fake.sent("split")
        self.assertEqual(split[split.index("-c"):], ["-c", self.tmp, "--shell=none", "--keep-open", "--json", "--",
                                                     launcher, "--board", path])
        self.assertFalse(fake.sent("send"))
        self.assertFalse(fake.sent("send-key"))


class UpdateTest(WindowsCase):
    def test_windows_processes(self):
        rows = {10: dict(name="codex.exe", cmd=r'"C:\Codex Folder\releases\v1\codex.exe" "what is <defunct>?"'),
                11: dict(name="Codex.EXE", cmd="", accessible=False),
                12: dict(name="node.exe", cmd=r'node.exe "C:\Program Files\bin\codex.js"'),
                13: dict(name="bun.exe", cmd=r'bun.exe "C:\Program Files\claude"'),
                14: dict(name="deno.exe", cmd=r'deno.exe D:\tools\AGY.EXE'),
                15: dict(name="cmd.exe", cmd="cmd.exe /c echo codex.exe")}
        with mock.patch.object(procs, "process_table", return_value=rows):
            self.assertEqual(updater.active_processes("codex", own_pid=99), [10, 11, 12])
            self.assertEqual(updater.active_processes("claude", own_pid=99), [13])
            self.assertEqual(updater.active_processes("agy", own_pid=99), [14])
            rows[12].update(cmd="node.exe", accessible=False)
            with self.assertRaises(OSError):
                updater.active_processes("codex")
            rows.clear()
            with self.assertRaises(OSError):
                updater._process_table()

    def test_updates_keep_stable_path_and_skip_posix_mode(self):
        with mock.patch.object(os.path, "islink", side_effect=AssertionError):
            for kind in updater.AUTO_AGENTS:
                binary = f"C:\\Program Files\\{kind}\\bin\\{kind}.exe"
                self.assertEqual(updater.update_command(kind, binary), [binary, "update"])
        os.makedirs(updater.updates_dir(), mode=0o755)
        with mock.patch.object(os, "chmod", side_effect=AssertionError):
            self.assertEqual(updater.ensure_updates_dir(), updater.updates_dir())

    def test_status_and_auto_update_under_lock(self):
        path = r"C:\App Space\bin\codex.exe"
        cfg = mock.Mock(auto_update=True, update_check_interval_hours=6, update_timeout_seconds=120)
        out = io.StringIO()
        with (mock.patch.object(agents, "find_agent_binary", return_value=path),
              mock.patch.object(updater, "installed_version", return_value="1.2"),
              mock.patch.object(updater, "codex_cache", return_value=("1.3", None)),
              mock.patch.object(procs, "process_table", side_effect=OSError("snapshot failed")) as snapshot,
              mock.patch.object(updater, "run_update", return_value=(0, "")) as run):
            self.assertEqual(updater.cmd_update_agents(["--agent", "codex", "--status", "--json"], out), 0)
            report = json.loads(out.getvalue())
            self.assertTrue(report["check_only"])
            self.assertIsNone(report["agents"]["codex"]["active_processes"])
            self.assertFalse(os.path.exists(updater.updates_dir()))
            self.assertEqual(updater.maybe_auto_update("codex", cfg, err=io.StringIO()), "skipped_active")
            run.assert_not_called()
            snapshot.side_effect = None
            snapshot.return_value = {10: dict(name="shell.exe", cmd="shell.exe")}
            self.assertEqual(updater.maybe_auto_update("codex", cfg, err=io.StringIO()), "unchanged")
            self.assertEqual(run.call_args.args[0], [path, "update"])

    def test_timeout(self):
        with mock.patch.object(subprocess, "Popen") as popen, mock.patch.object(_platform, "terminate_tree") as stop:
            proc = popen.return_value
            proc.communicate.side_effect = [subprocess.TimeoutExpired("example", 1), (b"tail", None)]
            self.assertEqual(updater.run_update(["agent.exe", "update"], 1), (None, "tail"))
            stop.assert_called_once_with(proc, updater.KILL_GRACE_S)
            self.assertNotIn("start_new_session", popen.call_args.kwargs)
            self.assertEqual(popen.call_args.kwargs["creationflags"], _platform.detached_popen_kwargs()["creationflags"])


class WebTest(unittest.TestCase):
    def test_server_options(self):
        for windows in (True, False):
            with mock.patch.object(_platform, "IS_WINDOWS", windows):
                with web.create_server("127.0.0.1", 0, []) as server:
                    self.assertEqual(server.allow_reuse_address, not windows)
                    if windows:
                        with self.assertRaises(OSError):
                            web.create_server(*server.server_address, [])

    def test_only_absolute_magick(self):
        binary = r"C:\Image Tools\magick.exe"
        with (mock.patch.object(_platform, "IS_WINDOWS", True),
              mock.patch.object(web, "sips_available", return_value=False),
              mock.patch.object(_platform, "find_exe", return_value=binary) as find,
              mock.patch.object(web, "tool_output", return_value=None) as run):
            with self.assertRaises(web.Failure):
                web.prepare_image("file.heic", "heic")
            find.assert_called_once_with("magick")
            self.assertEqual(run.call_args.args[0][0], binary)
