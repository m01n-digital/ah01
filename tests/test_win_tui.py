"""The live board and the gallery on Windows: _win_console.py and the Windows branches of both views.

The tests run on every system. FakeWindows stands in for kernel32 and ntdll behind the real ctypes calls: its
functions are declared here with the signatures of the Windows documentation, so a wrong declaration in _api()
shows. The real console is only used by RealWindowsTest."""
import contextlib
import ctypes
import io
import json
import os
import struct
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ah01 import _platform, _win_console, board, config, gallery, host_rex
from tests.helpers import FakeRex, IsolatedCase

WINDOWS = sys.platform == "win32"
INPUT, OUTPUT, PROCESS = 0x6C, 0x74, 0x99
FOUND_INPUT, FOUND_OUTPUT = 0x1F7, 0x3         # the modes at the start
KITTY, WINDOW, CELL, CURSOR = b"\x1b_Gi=31;OK\x1b\\", b"\x1b[4;384;640t", b"\x1b[6;16;8t", b"\x1b[3;1R"
BOARD_COMMAND = '"C:\\Users\\A B\\ah01.exe" --board '

I32, U32, SIZE, PTR = ctypes.c_int32, ctypes.c_uint32, ctypes.c_size_t, ctypes.c_void_p
SIGNATURES = {
    "GetStdHandle": (PTR, U32), "GetConsoleMode": (I32, PTR, PTR), "SetConsoleMode": (I32, PTR, U32),
    "SetConsoleCtrlHandler": (I32, PTR, I32), "WaitForSingleObject": (U32, PTR, U32),
    "ReadConsoleInputW": (I32, PTR, PTR, U32, PTR), "FlushConsoleInputBuffer": (I32, PTR),
    "OpenProcess": (PTR, U32, I32, U32), "IsWow64Process": (I32, PTR, PTR),
    "ReadProcessMemory": (I32, PTR, PTR, PTR, SIZE, PTR), "CloseHandle": (I32, PTR),
    "NtQueryInformationProcess": (I32, PTR, I32, PTR, U32, PTR)}
HANDLER = ctypes.CFUNCTYPE(I32, U32)


def as_windows():
    return mock.patch.object(_platform, "IS_WINDOWS", True)


def as_posix():
    return mock.patch.object(_platform, "IS_WINDOWS", False)


def posix_lock(fd, flags):
    """_platform._win_lock on this system: 1 fail at once, 2 exclusive, None unlock."""
    import fcntl
    kind = fcntl.LOCK_UN if flags is None else fcntl.LOCK_EX if flags & 2 else fcntl.LOCK_SH
    fcntl.flock(fd, kind | (fcntl.LOCK_NB if flags and flags & 1 else 0))


def posix_pid_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def key(char, repeat=1, down=1, code=0):
    """One KEY_EVENT as the 20 bytes of an INPUT_RECORD."""
    return struct.pack("<HxxiHHHHI", 1, down, repeat, code, 0, char if isinstance(char, int) else ord(char), 0)


def keys(data):
    """The records of a text, key down and key up of every UTF-16 unit."""
    text = data.decode("utf-8") if isinstance(data, bytes) else data
    units = struct.unpack(f"<{len(text.encode('utf-16-le')) // 2}H", text.encode("utf-16-le"))
    return [key(unit, down=down) for unit in units for down in (1, 0)]


def resize_event(cols=80, rows=24):
    return struct.pack("<HxxhhIII", 4, cols, rows, 0, 0, 0)


class FakeWindows:
    """The parts of kernel32 and ntdll that _win_console uses."""

    def __init__(self):
        self.modes = {INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT}
        self.set_modes, self.events, self.handler = [], [], None
        self.no_console = self.wait_fails = self.wow64 = self.denied = False
        self.flushed, self.opened, self.closed_handles = 0, [], []
        self.memory, self.peb = {}, 0
        self.size = os.terminal_size((80, 24))
        self.functions = {name: ctypes.CFUNCTYPE(*types)(getattr(self, name)) for name, types in SIGNATURES.items()}

    def library(self, name, use_last_error=False):
        return mock.Mock(spec_set=list(SIGNATURES), **self.functions)

    @contextlib.contextmanager
    def installed(self):
        _win_console._api.cache_clear()
        try:
            with contextlib.ExitStack() as patches:
                if WINDOWS:
                    _platform._win32()      # its locks stay real
                else:
                    for owner, name, value in (
                            (ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE), (ctypes, "get_last_error", lambda: 6),
                            (_platform, "_win_lock", posix_lock), (_platform, "_win_pid_alive", posix_pid_alive)):
                        patches.enter_context(mock.patch.object(owner, name, value, create=True))
                patches.enter_context(as_windows())
                patches.enter_context(mock.patch.object(ctypes, "WinDLL", self.library, create=True))
                patches.enter_context(mock.patch.object(os, "get_terminal_size", lambda *_: self.size))
                yield self
        finally:
            _win_console._api.cache_clear()

    # -- console

    def GetStdHandle(self, which):
        return {0xFFFFFFF6: INPUT, 0xFFFFFFF5: OUTPUT}[which]

    def GetConsoleMode(self, handle, mode):
        if not self.no_console:
            U32.from_address(mode).value = self.modes[handle]
        return not self.no_console

    def SetConsoleMode(self, handle, mode):
        self.modes[handle] = mode
        self.set_modes.append((handle, mode))
        return 1

    def SetConsoleCtrlHandler(self, handler, add):
        self.handler = HANDLER(handler) if add else None
        return 1

    def WaitForSingleObject(self, handle, milliseconds):
        if self.wait_fails:
            return 0xFFFFFFFF
        if self.events and callable(self.events[0]):
            self.events.pop(0)()
        if self.events and not callable(self.events[0]):
            return 0
        time.sleep(min(milliseconds, 5) / 1000)
        return 0x102

    def ReadConsoleInputW(self, handle, records, size, count):
        batch = self.events.pop(0)
        ctypes.memmove(records, b"".join(batch), 20 * len(batch))
        U32.from_address(count).value = len(batch)
        return 1

    def FlushConsoleInputBuffer(self, handle):
        self.flushed += 1
        return 1

    # -- another process

    def OpenProcess(self, access, inherit, pid):
        self.opened.append((access, pid))
        return None if self.denied else PROCESS

    def IsWow64Process(self, process, wow64):
        I32.from_address(wow64).value = self.wow64
        return 1

    def NtQueryInformationProcess(self, process, kind, buffer, size, returned):
        ctypes.memmove(buffer, struct.pack("<6Q", 0, self.peb, 0, 0, 0, 0), 48)
        return 0 if (kind, size) == (0, 48) else -1

    def ReadProcessMemory(self, process, address, buffer, size, count):
        data = self.memory.get(address, b"")[:size]
        ctypes.memmove(buffer, data, len(data))
        SIZE.from_address(count).value = len(data)
        return len(data) == size

    def CloseHandle(self, handle):
        self.closed_handles.append(handle)
        return 1

    def process(self, command):
        """Lays out a 64-bit process with this command line."""
        text = command.encode("utf-16-le")
        self.peb = 0x7FF6_0000_0000
        self.memory = {self.peb + 0x20: struct.pack("<Q", 0x1_5000_0000),
                       0x1_5000_0000 + 0x70: struct.pack("<HHIQ", len(text), len(text) + 2, 0, 0x1_6000_0000),
                       0x1_6000_0000: text}


class FakeWindowsCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.windows = FakeWindows()
        installed = self.windows.installed()
        installed.__enter__()
        self.addCleanup(installed.__exit__, None, None, None)


class ConsoleTest(FakeWindowsCase):
    def test_layout_of_an_input_record(self):
        self.assertEqual(ctypes.sizeof(_win_console.InputRecord), 20)
        self.assertEqual(_win_console.InputRecord.event.offset, 4)

    def test_modes_are_set_and_restored_also_after_an_error(self):
        with self.assertRaises(ZeroDivisionError), _win_console.ConsoleSession():
            self.assertEqual(self.windows.modes, {INPUT: 0x3B8, OUTPUT: 0x7})   # as measured on Windows 11
            raise ZeroDivisionError
        self.assertEqual(self.windows.modes, {INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT})
        self.assertIsNone(self.windows.handler)

    def test_suspend_and_resume_around_an_editor(self):
        with _win_console.ConsoleSession() as console:
            raw = dict(self.windows.modes)
            console.suspend()
            self.assertEqual(self.windows.modes, {INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT})
            self.windows.modes[INPUT] = 0x1     # the editor left its own mode behind
            console.resume()
            self.assertEqual(self.windows.modes, raw)
        self.assertEqual(self.windows.modes, {INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT})

    def test_no_console(self):
        self.windows.no_console = True
        with self.assertRaisesRegex(OSError, "GetConsoleMode"):
            _win_console.ConsoleSession()
        self.assertEqual(self.windows.set_modes, [])

    def test_keys(self):
        with _win_console.ConsoleSession() as console:
            for records, expected in (
                    ([key("j"), key("j", down=0)], b"j"),
                    ([key("j", repeat=3)], b"jjj"),
                    (keys(b"\x1b[B"), b"\x1b[B"),
                    (keys("ä€"), "ä€".encode()),
                    (keys("😀"), "😀".encode()),
                    ([key(0xD83D), key(0xDE00, repeat=2)], "😀😀".encode()),
                    ([key(0xDE00), key("x")], b"x"),                    # half a character
                    ([key(0, code=0x10), key("a")], b"a")):             # Shift alone is no input
                with self.subTest(expected=expected):
                    self.windows.events.append(records)
                    self.assertEqual(console.read_bytes(1), (expected, False))

    def test_a_character_split_over_two_reads(self):
        with _win_console.ConsoleSession() as console:
            self.windows.events += [[key(0xD83D)], [key(0xDE00)]]
            self.assertEqual(console.read_bytes(1), ("😀".encode(), False))

    def test_time_is_up(self):
        with _win_console.ConsoleSession() as console:
            started = time.monotonic()
            self.assertEqual(console.read_bytes(0.05), (b"", False))
            self.assertGreaterEqual(time.monotonic() - started, 0.05)
            self.windows.events.append([key("j", down=0)])    # nothing to report
            self.assertEqual(console.read_bytes(0), (b"", False))

    def test_resize_event(self):
        with _win_console.ConsoleSession() as console:
            self.windows.events.append([resize_event()])
            self.assertEqual(console.read_bytes(5), (b"", True))
            self.assertEqual(console.read_bytes(0), (b"", False))

    def test_resize_without_an_event(self):
        with _win_console.ConsoleSession() as console:
            self.windows.size = os.terminal_size((40, 24))
            self.assertEqual(console.read_bytes(5), (b"", True))
            self.assertEqual(console.read_bytes(0), (b"", False))
            self.assertEqual(console.terminal_size(), (40, 24))

    def test_resize_while_only_input_is_wanted_is_reported_later(self):
        with _win_console.ConsoleSession() as console:
            self.windows.events += [[resize_event()], [key("j")]]
            self.assertEqual(console.read_data(5), b"j")
            self.assertEqual(console.read_bytes(0), (b"", True))

    def test_size_of_a_terminal_that_does_not_answer(self):
        with _win_console.ConsoleSession() as console, \
                mock.patch.object(os, "get_terminal_size", side_effect=OSError):
            self.assertEqual(console.terminal_size(), (80, 24))
            self.assertEqual(console.read_bytes(0), (b"", False))

    def test_lost_console(self):
        with _win_console.ConsoleSession() as console:
            self.windows.wait_fails = True
            self.assertEqual(console.read_bytes(5), (b"", False))
            self.assertTrue(console.closed)

    def test_closed_terminal_ends_the_wait_and_waits_for_the_cleanup(self):
        steps = []

        def close():
            self.windows.handler(2)
            steps.append("process may end")

        with _win_console.ConsoleSession() as console:
            self.assertEqual(self.windows.handler(0), 0)     # Ctrl-C stays with Python
            self.assertFalse(console.closed)
            thread = threading.Thread(target=close)
            thread.start()
            while not console.closed:
                console.read_bytes(1)
            time.sleep(0.05)
            steps.append("cleaned up")
        thread.join(5)
        self.assertEqual(steps, ["cleaned up", "process may end"])

    def test_ctrl_break_ends_the_view_at_once(self):
        with _win_console.ConsoleSession() as console:
            self.assertEqual(self.windows.handler(1), 1)
            self.assertTrue(console.closed)

    def test_flush(self):
        with _win_console.ConsoleSession() as console:
            console.flush_input()
        self.assertEqual(self.windows.flushed, 1)

    def test_query(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with _win_console.ConsoleSession() as console, mock.patch.object(sys, "stdout", out):
            self.windows.events += [keys(CELL), keys(b"j" + CURSOR), keys(b"later")]
            self.assertEqual(console.query_terminal(b"\x1b[16t\x1b[6n", 5), CELL + b"j" + CURSOR)
            self.assertEqual(out.buffer.getvalue(), b"\x1b[16t\x1b[6n")
            self.assertEqual(console.query_terminal(b"", 0.05), b"later")


class CommandLineTest(FakeWindowsCase):
    def test_command_line_of_a_process(self):
        command = BOARD_COMMAND + '"C:\\Größe 😀\\board.md"'
        self.windows.process(command)
        self.assertEqual(_win_console.process_cmdline("4711"), command)
        self.assertEqual(self.windows.opened, [(0x1010, 4711)])
        self.assertEqual(self.windows.closed_handles, [PROCESS])

    def test_not_available(self):
        self.windows.process("x")
        self.windows.denied = True
        self.assertIsNone(_win_console.process_cmdline(4711))
        self.assertEqual(self.windows.closed_handles, [])
        self.windows.denied, self.windows.wow64 = False, True
        self.assertIsNone(_win_console.process_cmdline(4711))
        self.windows.wow64 = False
        for address in list(self.windows.memory):      # the process ended in between
            with self.subTest(address=address), mock.patch.dict(self.windows.memory):
                del self.windows.memory[address]
                self.assertIsNone(_win_console.process_cmdline(4711))
        self.windows.peb = 0
        self.assertIsNone(_win_console.process_cmdline(4711))
        self.assertEqual(len(self.windows.closed_handles), len(self.windows.opened) - 1)

    def test_no_process_id_and_other_systems(self):
        for pid in (None, "x", 0, -1, 2 ** 32):
            self.assertIsNone(_win_console.process_cmdline(pid))
        with as_posix():
            self.assertIsNone(_win_console.process_cmdline(os.getpid()))
        self.assertEqual(self.windows.opened, [])

    def test_split(self):
        for text, expected in (
                ("", []), ("  ", []), ("a", ["a"]), ("a  b\tc ", ["a", "b", "c"]),
                ('"C:\\A B\\x.exe" "C:\\A B\\\\" d', ["C:\\A B\\x.exe", "C:\\A B\\", "d"]),
                ('x "a\\"b" c\\\\d \\\\"e f"', ["x", 'a"b', "c\\\\d", "\\e f"]),
                ('x "" y', ["x", "", "y"]), ('x "a""b"', ["x", 'a"b']), ("C:\\dir\\x.exe a\\", ["C:\\dir\\x.exe", "a\\"])):
            with self.subTest(text=text):
                self.assertEqual(_win_console.split_cmdline(text), expected)

    def test_split_undoes_the_quoting_of_subprocess(self):
        arguments = ["C:\\Program Files\\ah01.exe", "A B", "O'Brien", "a&b", "C:\\Program Files\\", "", 'a"b',
                     "%PATH%", 'x\\"y z\\\\', "tab\there"]
        self.assertEqual(_win_console.split_cmdline(subprocess.list2cmdline(arguments)), arguments)


class RecognitionTest(FakeWindowsCase):
    def test_live_board_and_its_file(self):
        python = '"C:\\Users\\A B\\tools\\ah01\\Scripts\\python.exe" '
        for command, expected in (
                (BOARD_COMMAND + '"C:\\Users\\A B\\board.md"', "C:\\Users\\A B\\board.md"),
                (python + BOARD_COMMAND + '"C:\\Users\\A B\\board.md"', "C:\\Users\\A B\\board.md"),
                ("python.exe -m ah01 --board C:\\b.md", "C:\\b.md"),
                ("C:\\py\\python3.12.exe -B -m ah01 --lang de --board C:\\b.md", "C:\\b.md"),
                ("python3 C:\\site-packages\\ah01\\__main__.py --board C:\\b.md", "C:\\b.md"),
                ("AH01.EXE --lang=de --board", "")):
            with self.subTest(command=command):
                self.assertEqual(board.board_file_from_command(command), expected)

    def test_no_live_board(self):
        for command in (BOARD_COMMAND + "list", BOARD_COMMAND + "--open-pane C:\\b.md", "ah01.exe --watch",
                        "ah01.exe --gallery C:\\g.json", "vim.exe ah01.exe --board C:\\b.md", "python.exe -m http.server",
                        "python.exe -m", "python.exe other.py ah01 --board", "claude.exe --board x", "", None):
            with self.subTest(command=command):
                self.assertIsNone(board.board_file_from_command(command))

    def test_board_program(self):
        def program(**foreground):
            host = mock.Mock()
            host.block_call.return_value = {"foreground": dict(pid=4711, **foreground)}
            return board.board_program(host, {}, "b", run=mock.Mock(side_effect=AssertionError("ps")))

        self.windows.process("powershell.exe")
        self.assertEqual(program(name="ah01.exe", invoked_path="C:\\bin\\ah01.exe"), (True, 4711))
        self.assertEqual(program(name="python.exe", argv0="C:\\bin\\Ah01.exe"), (True, 4711))
        self.assertEqual(program(name="powershell.exe"), (False, 4711))
        self.windows.process("python.exe " + BOARD_COMMAND + "C:\\b.md")
        self.assertEqual(program(name="python.exe"), (True, 4711))
        self.windows.denied = True
        self.assertEqual(program(name="python.exe"), (False, 4711))

    def test_gallery_viewer(self):
        host = mock.Mock()
        host.block_call.return_value = {"foreground": {"pid": 4711, "name": "ah01.exe"}}
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("ps")):
            for command, expected in (('"C:\\A B\\ah01.exe" --lang de --gallery "C:\\A B\\gallery.json"', True),
                                      ("ah01.exe --gallery list", False), (BOARD_COMMAND + "C:\\b.md", False)):
                self.windows.process(command)
                self.assertIs(gallery.viewer_running(host, {}, "g", os.environ), expected)
            self.windows.denied = True
            self.assertFalse(gallery.viewer_running(host, {}, "g", os.environ))


class EditorTest(FakeWindowsCase):
    def setUp(self):
        super().setUp()
        self.path = self.write(os.path.join(self.tmp, "board.md"), "# Board\n")
        self.found = {"nvim": "C:\\bin\\nvim.exe", "notepad": "C:\\Windows\\notepad.exe"}
        find = mock.patch.object(_platform, "find_exe", lambda name, env=None, system=False: self.found.get(name))
        find.start()
        self.addCleanup(find.stop)

    def open(self, editor="", **kwargs):
        os.environ["EDITOR"] = editor
        config._cache.clear()
        with mock.patch.object(subprocess, "Popen") as popen, mock.patch.object(subprocess, "call") as call:
            result = board.open_in_editor(self.path, **kwargs)
        board._started.clear()
        return result, popen, call

    def test_default_program(self):
        with mock.patch.object(os, "startfile", create=True) as start:
            result, popen, _ = self.open()
        self.assertEqual(result, ("background", board.SYSTEM_DEFAULT))
        start.assert_called_once_with(self.path)
        popen.assert_not_called()

    def test_notepad_if_nothing_opens_markdown(self):
        error = OSError("no association")
        error.winerror = 1155
        with mock.patch.object(os, "startfile", side_effect=error, create=True):
            result, popen, _ = self.open()
        self.assertEqual(result[0], "background")
        self.assertEqual(popen.call_args.args[0], [self.found["notepad"], self.path])
        error.winerror = 5
        with mock.patch.object(os, "startfile", side_effect=error, create=True):
            self.assertEqual(self.open()[0][0], "error")

    def test_terminal_editor_runs_inside_the_handover(self):
        steps = []

        @contextlib.contextmanager
        def handover():
            steps.append("suspend")
            yield
            steps.append("resume")

        for editor, program in (("nvim", self.found["nvim"]), ("nvim.exe -R", self.found["nvim"]),
                                ('"C:\\A B\\nvim.exe"', "C:\\A B\\nvim.exe")):
            with self.subTest(editor=editor):
                steps.clear()
                result, popen, call = self.open(editor, handover=handover)
                self.assertEqual((result[0], steps), ("terminal", ["suspend", "resume"]))
                self.assertEqual((call.call_args.args[0][0], call.call_args.args[0][-1]), (program, self.path))
                popen.assert_not_called()

    def test_program_with_a_window_and_a_missing_one(self):
        result, popen, call = self.open("notepad.exe")
        self.assertEqual(result, ("background", "notepad.exe"))
        self.assertEqual(popen.call_args.args[0], [self.found["notepad"], self.path])
        self.assertIn("creationflags", popen.call_args.kwargs)
        call.assert_not_called()
        self.assertEqual(self.open("gone")[0][0], "error")      # and never one from the current directory

    def test_emacs_has_a_window_on_windows(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertFalse(board.is_terminal_editor(["C:\\emacs\\bin\\emacs.exe", "f"], {}))
            self.assertTrue(board.is_terminal_editor(["emacs.exe", "-nw", "f"], {}))


class Screen(io.TextIOWrapper):
    """A stdout with a buffer that says it is a terminal."""

    def __init__(self):
        super().__init__(io.BytesIO(), encoding="utf-8", newline="")

    def isatty(self):
        return True

    def fileno(self):
        return 1

    @property
    def text(self):
        self.flush()
        return self.buffer.getvalue().decode("utf-8")


class ViewCase(FakeWindowsCase):
    def setUp(self):
        super().setUp()
        os.environ["REX_BLOCK"] = "block:v"
        self.screen = Screen()
        stdin = mock.Mock(**{"isatty.return_value": True, "fileno.return_value": 0})
        for name, stream in (("stdin", stdin), ("stdout", self.screen)):
            patch = mock.patch.object(sys, name, stream)
            patch.start()
            self.addCleanup(patch.stop)

    def assert_restored(self):
        self.assertEqual(self.windows.modes, {INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT})
        self.assertTrue(self.screen.text.endswith("\x1b[?1049l"))


class BoardViewTest(ViewCase):
    def setUp(self):
        super().setUp()
        self.path = self.write(os.path.join(self.tmp, "board.md"), "## Today\n- [ ] first\n- [ ] second\n")
        self.state = board.state_file("block:v")

    def content(self):
        return Path(self.path).read_text(encoding="utf-8")

    def test_arrow_and_space_tick_an_item_and_q_quits(self):
        seen = []
        self.windows.events += [keys(b"\x1b[B"), lambda: seen.append(board.read_state(self.state)), keys(b" "),
                                keys(b"q")]
        self.assertEqual(board.main([self.path]), 0)
        self.assertIn("- [x] first\n- [ ] second", self.content())
        self.assertEqual((seen[0]["pid"], seen[0]["file"]), (os.getpid(), os.path.realpath(self.path)))
        self.assertFalse(os.path.exists(self.state))
        self.assertIn("\x1b[?1049h", self.screen.text)
        self.assert_restored()

    def test_sequence_in_pieces_and_escape(self):
        self.windows.events += [keys(b"\x1b"), keys(b"[B"), keys(b"\x1b"), lambda: time.sleep(0.05), keys(b" q")]
        self.assertEqual(board.run_tui(self.path), 0)
        self.assertNotIn("[x]", self.content())       # Escape cleared the selection before the space

    def test_ctrl_c_quits(self):
        self.windows.events.append(keys(b"\x03"))
        self.assertEqual(board.run_tui(self.path), 0)
        self.assert_restored()

    def test_a_resize_is_drawn_without_a_key(self):
        sizes = []

        def shrink():
            self.windows.size = os.terminal_size((40, 10))

        def watch(ui, original=board.repaint):
            sizes.append(self.windows.size[0])
            if sizes[-1] == 40:
                self.windows.events.append(keys(b"q"))
            return original(ui)

        self.windows.events.append(shrink)
        with mock.patch.object(board, "repaint", watch):
            self.assertEqual(board.run_tui(self.path), 0)
        self.assertEqual((sizes[0], sizes[-1]), (80, 40))

    def test_closed_block_cleans_up(self):
        closing = threading.Thread(target=lambda: self.windows.handler(2))
        self.windows.events.append(closing.start)
        self.assertEqual(board.run_tui(self.path), 0)
        closing.join(5)
        self.assertFalse(os.path.exists(self.state))
        self.assert_restored()

    def test_terminal_editor_gets_the_old_modes(self):
        os.environ["EDITOR"] = "C:\\bin\\nvim.exe"
        during = []

        def edit(argv):
            during.append((dict(self.windows.modes), board.read_state(self.state).get("editing"), argv[-1]))

        self.windows.events += [keys(b"e"), lambda: during.append(self.windows.modes[INPUT]), keys(b"q")]
        with mock.patch.object(subprocess, "call", edit):
            self.assertEqual(board.run_tui(self.path), 0)
        self.assertEqual(during, [({INPUT: FOUND_INPUT, OUTPUT: FOUND_OUTPUT}, True, self.path), 0x3B8])
        self.assert_restored()


class GalleryViewTest(ViewCase):
    def setUp(self):
        super().setUp()
        self.manifest = os.path.join(os.path.realpath(self.tmp), "gallery.json")
        self.images = [os.path.join(os.path.realpath(self.tmp), name) for name in ("one.png", "two.png")]
        for path in self.images:
            Path(path).write_bytes(gallery.PNG_HEADER + struct.pack(">II", 100, 100) + b"data")
        gallery.update_manifest(self.manifest, gallery.media_paths(self.images))
        self.host = mock.Mock()
        self.host.context.return_value = {"session_id": "s", "window_id": "w", "block_id": "block:v"}
        self.host.blocks_of.return_value = [{"block_id": "block:v", "label": "gallery"}]

    def view(self, *events):
        self.windows.events += events
        with mock.patch.object(gallery, "GRAPHICS_WAIT_S", 0.05):
            return gallery.view(self.manifest, host=self.host, env=os.environ)

    def test_image_is_sent_with_the_measured_cells(self):
        seen = []
        self.assertEqual(self.view(keys(KITTY + WINDOW + CELL + CURSOR),
                                   lambda: seen.append(board.read_state(gallery.state_file("block:v"))),
                                   keys(b"q")), 0)
        text = self.screen.text
        self.assertIn(gallery.TERMINAL_QUERY.decode(), text)
        # A square on 80 x 22 cells of 8 x 16 pixels: 44 columns wide, so it starts in column 19.
        self.assertIn("\x1b[1;19H\x1b_Ga=T,i=1,q=2,C=1,t=d,f=100,r=22,m=0;", text)
        self.assertEqual(seen[0], {"file": self.manifest, "pid": os.getpid()})
        self.assertFalse(os.path.exists(gallery.state_file("block:v")))
        self.host.close.assert_called_once()
        self.assert_restored()

    def test_terminal_without_graphics_gets_a_text(self):
        self.assertEqual(self.view(keys(CURSOR), lambda: time.sleep(0.06), keys(b"q")), 0)
        self.assertIn("This terminal shows no images. Press o to open the file.", self.screen.text)
        self.assertNotIn("a=T", self.screen.text)

    def test_answers_of_the_terminal(self):
        for replies, expected in (
                ([KITTY + WINDOW + CELL + CURSOR], (True, (8, 16), b"")),
                ([KITTY, WINDOW + b"q" + CURSOR], (True, (8, 16), b"q")),        # the cell from the window
                ([CURSOR, KITTY], (True, None, b"")),                            # the cursor was faster
                ([b"\x1b_Gi=31;EINVAL:x\x1b\\" + CURSOR], (False, None, b"")),
                ([CURSOR], (False, None, b""))):
            with self.subTest(replies=replies), _win_console.ConsoleSession() as console, \
                    mock.patch.object(gallery, "GRAPHICS_WAIT_S", 0.05):
                self.windows.events += [keys(reply) for reply in replies]
                self.assertEqual(gallery.ask_terminal(console), expected)

    def test_vote_note_with_umlaut_and_browse(self):
        self.view(keys(KITTY + CURSOR), keys(b"\x1b[A"), keys("cGröße"), keys(b"\r"), keys(b"\x1b[C"), keys(b"-q"))
        items = json.loads(Path(self.manifest).read_text(encoding="utf-8"))["items"]
        self.assertEqual([(item.get("vote"), item.get("note")) for item in items], [("up", "Größe"), ("down", None)])

    def test_a_resize_draws_again(self):
        def shrink():
            self.windows.size = os.terminal_size((40, 24))

        with mock.patch.object(gallery, "draw", wraps=gallery.draw) as draw:
            self.view(keys(KITTY + CELL + CURSOR), shrink, lambda: time.sleep(0.01), keys(b""), keys(b"q"))
        self.assertEqual([call.args[1] for call in draw.call_args_list], [(24, 80, 640, 384), (24, 40, 320, 384)])

    def test_closed_block_cleans_up_and_closes_nothing(self):
        closing = threading.Thread(target=lambda: self.windows.handler(2))
        self.assertEqual(self.view(keys(KITTY + CURSOR), closing.start), 0)
        closing.join(5)
        self.assertFalse(os.path.exists(gallery.state_file("block:v")))
        self.host.close.assert_not_called()
        self.assert_restored()

    def test_o_opens_the_file(self):
        with mock.patch.object(os, "startfile", create=True) as start, \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.view(keys(KITTY + CURSOR), keys(b"oq"))
            start.assert_called_once_with(self.images[0])
            start.side_effect = OSError("nothing opens this file")
            self.view(keys(KITTY + CURSOR), keys(b"oq"))
        self.assertIn("nothing opens this file", self.screen.text)

    def test_input_that_is_no_console(self):
        self.windows.no_console = True
        with self.assertRaisesRegex(ValueError, "Open the gallery in a terminal."):
            self.view()


class ConverterTest(FakeWindowsCase):
    def preview(self, programs):
        """(the result of preview, the commands that were run) for a JPEG file."""
        path = self.write(os.path.join(self.tmp, "a.jpg"), "x")
        searched, commands = [], []

        def find(name, env=None):
            searched.append(name)
            return programs.get(name)

        def run(argv, **kwargs):
            commands.append(argv)
            self.assertTrue(kwargs["creationflags"])
            Path(argv[-1].removeprefix("png:")).write_bytes(gallery.PNG_HEADER + struct.pack(">II", 1, 1))

        with mock.patch.object(_platform, "find_exe", find), mock.patch.object(subprocess, "run", run), \
                mock.patch.object(gallery.shutil, "which", side_effect=AssertionError), \
                mock.patch.object(sys, "platform", "win32"), mock.patch.dict(sys.modules, PIL=None):
            result = gallery.PreviewCache(self.tmp).preview({"path": path, "kind": "image"}, (1, 1))
        self.assertNotIn("convert", searched)      # the file system converter in System32
        return result, commands

    def test_converters_are_started_by_their_path(self):
        magick, ffmpeg = "C:\\magick\\magick.exe", "C:\\ffmpeg\\ffmpeg.exe"
        result, commands = self.preview({"magick": magick, "ffmpeg": ffmpeg})
        self.assertTrue(result)
        self.assertEqual([argv[0] for argv in commands], [magick])
        self.assertEqual([argv[0] for argv in self.preview({"ffmpeg": ffmpeg})[1]], [ffmpeg])

    def test_no_converter_and_a_batch_file(self):
        self.assertEqual(self.preview({}), (None, []))
        self.assertEqual(self.preview({"magick": "C:\\bin\\magick.cmd"}), (None, []))


class PaneTest(FakeWindowsCase):
    LAUNCHER = "C:\\Users\\A B\\ah01.exe"

    def setUp(self):
        super().setUp()
        self.ctx = {"host": "rex", "session_id": "session:1", "window_id": "window:1", "block_id": "block:c",
                    "bus_dir": None}
        os.environ.update(REX_BLOCK="block:c", REX_SESSION="session:1", REX_WINDOW_ID="window:1")
        self.file = self.write(os.path.join(os.path.realpath(self.tmp), "board.md"), "# Board\n")
        self.err = io.StringIO()

    def host(self, *others, process=None):
        blocks = [("block:c", "ah01 · demo", [0, 0, 0.65, 1]), *others]
        layout = {"block_id": blocks[0][0], "rect": blocks[0][2]}
        for block, _, rect in blocks[1:]:
            layout = {"split": {"before": layout, "after": {"block_id": block, "rect": rect}}}
        inspect = {"windows": [{"window_id": "window:1", "label": "main", "focused_block_id": "block:c", "layers": [
            {"blocks": [{"block_id": b[0], "label": b[1]} for b in blocks], "layout": layout}]}]}
        self.fake = FakeRex({("session", "inspect"): inspect, ("split",): {"block_ids": ["block:new"]},
                             ("block", "close"): "", ("block", "call"): process or {}})
        return host_rex.RexHost(env=os.environ, run=self.fake, sleep=lambda seconds: None)

    def open_board(self, host):
        return board.open_or_toggle_pane_rex(explicit_file=self.file, launcher=self.LAUNCHER, host=host, ctx=self.ctx,
                                             err=self.err)

    def test_board_block_is_opened(self):
        self.assertEqual(self.open_board(self.host()), 0, self.err.getvalue())
        argv, = self.fake.sent("split")
        self.assertEqual(argv[argv.index("--") + 1:], [self.LAUNCHER, "--board", self.file])
        self.assertEqual(argv[argv.index("--label") + 1], "board")

    def test_running_board_is_recognised_by_its_command_line(self):
        python = {"foreground": {"pid": 4711, "name": "python.exe"}}
        self.windows.process(subprocess.list2cmdline(["python.exe", self.LAUNCHER, "--board", self.file]))
        self.assertEqual(self.open_board(self.host(("block:b", "board", [0.65, 0, 0.35, 1]), process=python)), 0)
        self.assertEqual(self.fake.sent("split"), [])
        self.windows.process("python.exe other.py")
        self.assertEqual(self.open_board(self.host(("block:b", "board", [0.65, 0, 0.35, 1]), process=python)), 0)
        self.assertEqual(len(self.fake.sent("split")), 1)
        self.assertEqual(self.fake.sent("block", "close")[0][-1], "block:b")

    def test_gallery_block_is_opened(self):
        manifest = os.path.join(os.path.realpath(self.tmp), "gallery.json")
        self.assertEqual(gallery.open_or_toggle_pane_rex(explicit_file=manifest, host=self.host(), env=os.environ,
                                                         launcher=self.LAUNCHER), 0)
        argv, = self.fake.sent("split")
        self.assertEqual(argv[argv.index("--") + 1:], [self.LAUNCHER, "--lang", "en", "--gallery", manifest])
        self.assertEqual(argv[argv.index("--env") + 1], "AH01_STATE_DIR=" + self.state)
        self.assertEqual(argv[argv.index("--label") + 1], "gallery")

    def test_show_opens_the_block(self):
        image = self.write(os.path.join(self.tmp, "a.png"), "x")
        with mock.patch.object(gallery, "open_or_toggle_pane_rex", return_value=0) as opened:
            self.assertEqual(gallery.main("--show", [image]), 0)
        opened.assert_called_once()


@unittest.skipUnless(WINDOWS, "needs Windows")
class RealWindowsTest(unittest.TestCase):
    def test_command_line_of_a_real_process(self):
        arguments = [sys.executable, "-c", "import sys; sys.stdin.read()", "A B", 'a"b', "C:\\x y\\", ""]
        child = subprocess.Popen(arguments, stdin=subprocess.PIPE)
        try:
            self.assertEqual(_win_console.split_cmdline(_win_console.process_cmdline(child.pid)), arguments)
        finally:
            child.communicate()

    def test_a_pipe_is_no_console(self):
        script = "from ah01 import _win_console\ntry:\n    _win_console.ConsoleSession()\nexcept OSError:\n    print('none')\n"
        done = subprocess.run([sys.executable, "-B", "-c", script], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, env=dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(board.__file__))))
        self.assertEqual(done.stdout.strip(), "none", done.stderr)


if __name__ == "__main__":
    unittest.main()
