"""The Windows console for the full-screen views (board.py, gallery.py) and the command line of a process.

Standard library only (ctypes). Importing works on every system. The Windows API is loaded by _api() on first
use, so only on Windows. The structures have fixed field sizes: they are laid out the same everywhere.
"""
import ctypes
import functools
import math
import os
import re
import sys
import threading
import time
import types

from . import _platform

# Input modes
PROCESSED_INPUT, LINE_INPUT, ECHO_INPUT, WINDOW_INPUT = 0x1, 0x2, 0x4, 0x8
QUICK_EDIT, EXTENDED_FLAGS, VT_INPUT = 0x40, 0x80, 0x200   # QUICK_EDIT only counts together with EXTENDED_FLAGS
# Output modes
PROCESSED_OUTPUT, VT_PROCESSING = 0x1, 0x4

STD_INPUT_HANDLE, STD_OUTPUT_HANDLE = -10, -11
WAIT_OBJECT_0, WAIT_TIMEOUT = 0x0, 0x102
KEY_EVENT, WINDOW_BUFFER_SIZE_EVENT = 0x1, 0x4
CTRL_C_EVENT, CTRL_BREAK_EVENT = 0, 1

POLL_S = 0.25          # not every terminal reports a resize: the size is compared at least this often
CLOSE_GRACE_S = 4.0    # Windows ends the process about 5 s after its terminal was closed
CURSOR_REPORT = re.compile(rb"\x1b\[\d+;\d+R")


class KeyEvent(ctypes.Structure):
    _fields_ = [("down", ctypes.c_int32), ("repeat", ctypes.c_uint16), ("key_code", ctypes.c_uint16),
                ("scan_code", ctypes.c_uint16), ("char", ctypes.c_uint16), ("control_keys", ctypes.c_uint32)]


class _Event(ctypes.Union):
    _fields_ = [("key", KeyEvent), ("size", ctypes.c_int16 * 2)]


class InputRecord(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint16), ("event", _Event)]


@functools.lru_cache(maxsize=None)
def _api():
    """kernel32 and ntdll with declared signatures, last_error() and the type of a control handler."""
    flag, dword, handle = ctypes.c_int32, ctypes.c_uint32, ctypes.c_void_p
    pointer, size_t = ctypes.c_void_p, ctypes.c_size_t
    handler = ctypes.WINFUNCTYPE(flag, dword)
    kernel32, ntdll = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
    for library, name, result, arguments in (
            (kernel32, "GetStdHandle", handle, (dword,)),
            (kernel32, "GetConsoleMode", flag, (handle, ctypes.POINTER(dword))),
            (kernel32, "SetConsoleMode", flag, (handle, dword)),
            (kernel32, "SetConsoleCtrlHandler", flag, (handler, flag)),
            (kernel32, "WaitForSingleObject", dword, (handle, dword)),
            (kernel32, "ReadConsoleInputW", flag, (handle, ctypes.POINTER(InputRecord), dword, ctypes.POINTER(dword))),
            (kernel32, "FlushConsoleInputBuffer", flag, (handle,)),
            (kernel32, "OpenProcess", handle, (dword, flag, dword)),
            (kernel32, "IsWow64Process", flag, (handle, ctypes.POINTER(flag))),
            (kernel32, "ReadProcessMemory", flag, (handle, pointer, pointer, size_t, ctypes.POINTER(size_t))),
            (kernel32, "CloseHandle", flag, (handle,)),
            (ntdll, "NtQueryInformationProcess", flag, (handle, flag, pointer, dword, ctypes.POINTER(dword)))):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return types.SimpleNamespace(kernel32=kernel32, ntdll=ntdll, last_error=ctypes.get_last_error, handler=handler)


# ---------------------------------------------------------------------------
# The console of this process
# ---------------------------------------------------------------------------

class ConsoleSession:
    """The console in raw mode: `with ConsoleSession() as console: ...`. Keys, mouse reports and answers of the
    terminal arrive as the same bytes a POSIX terminal sends. The modes found at the start are always restored.

    ConsoleSession() raises OSError if input or output is no console. `closed` becomes True when the terminal is
    being closed (or Ctrl-Break was pressed): end the view then. Windows waits for the end of the with block, but
    only for a few seconds."""

    def __init__(self):
        self._api = _api()
        kernel32 = self._api.kernel32
        self._input = kernel32.GetStdHandle(STD_INPUT_HANDLE)
        self._output = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        self._input_mode, self._output_mode = self._mode(self._input), self._mode(self._output)
        self.closed = False
        self._size, self._resized = None, False
        self._size = self.terminal_size()
        self._high = None      # the first half of a character that arrives as two UTF-16 units
        self._done, self._handler = threading.Event(), None

    def _failed(self, name):
        return OSError(f"{name} failed (Windows error {self._api.last_error()})")

    def _mode(self, handle):
        mode = ctypes.c_uint32()
        if not self._api.kernel32.GetConsoleMode(handle, mode):
            raise self._failed("GetConsoleMode")
        return mode.value

    def __enter__(self):
        try:
            self.resume()
        except BaseException:
            self.suspend()
            raise
        self._handler = self._api.handler(self._on_control)    # the reference keeps the callback alive
        self._api.kernel32.SetConsoleCtrlHandler(self._handler, 1)
        return self

    def __exit__(self, *_):
        self.suspend()
        self._done.set()       # first: a handler that still waits would block its own removal
        self._api.kernel32.SetConsoleCtrlHandler(self._handler, 0)

    def _on_control(self, event):
        """Runs in a thread of its own. The process ends as soon as it returns from a close event."""
        if event == CTRL_C_EVENT:
            return 0           # Python turns it into KeyboardInterrupt
        self.closed = True
        if event != CTRL_BREAK_EVENT:
            self._done.wait(CLOSE_GRACE_S)
        return 1

    def resume(self):
        """Sets the raw modes (again), e.g. after an editor had the terminal."""
        off = PROCESSED_INPUT | LINE_INPUT | ECHO_INPUT | QUICK_EDIT
        set_mode = self._api.kernel32.SetConsoleMode
        if not (set_mode(self._output, self._output_mode | PROCESSED_OUTPUT | VT_PROCESSING)
                and set_mode(self._input, self._input_mode & ~off | WINDOW_INPUT | EXTENDED_FLAGS | VT_INPUT)):
            raise self._failed("SetConsoleMode")
        self._high = None

    def suspend(self):
        """Restores the modes found at the start. Never fails: the terminal may be gone already."""
        for handle, mode in ((self._input, self._input_mode), (self._output, self._output_mode)):
            self._api.kernel32.SetConsoleMode(handle, mode)

    def terminal_size(self):
        """(columns, rows), the last known size if the terminal does not answer."""
        try:
            return os.get_terminal_size()
        except OSError:
            return self._size or os.terminal_size((80, 24))

    def read_bytes(self, timeout_s):
        """(data, resized): waits until there is input, the size changed, the terminal closes or the time is up."""
        data = self._read(timeout_s, resize_ends=True)
        resized, self._resized = self._resized, False
        return data, resized

    def read_data(self, timeout_s):
        """Only the input. A resize seen meanwhile is reported by the next read_bytes."""
        return self._read(timeout_s, resize_ends=False)

    def _read(self, timeout_s, resize_ends):
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            wait = min(POLL_S, max(0.0, deadline - time.monotonic()))
            result = self._api.kernel32.WaitForSingleObject(self._input, math.ceil(wait * 1000))
            data = self._records() if result == WAIT_OBJECT_0 else b""
            if result not in (WAIT_OBJECT_0, WAIT_TIMEOUT):
                self.closed = True
            size = self.terminal_size()
            if size != self._size:
                self._size, self._resized = size, True
            if data or self.closed or (self._resized and resize_ends) or time.monotonic() >= deadline:
                return data

    def _records(self):
        """The bytes of the waiting input events. There is at least one, so this never blocks."""
        records, count = (InputRecord * 256)(), ctypes.c_uint32()
        if not self._api.kernel32.ReadConsoleInputW(self._input, records, len(records), count):
            self.closed = True
            return b""
        text = []
        for record in records[:count.value]:
            if record.type == WINDOW_BUFFER_SIZE_EVENT:
                self._resized = True
            elif record.type == KEY_EVENT and record.event.key.down and record.event.key.char:
                text.append(self._character(record.event.key))
        return "".join(text).encode("utf-8")

    def _character(self, key):
        code, high = key.char, self._high
        self._high = None
        if 0xD800 <= code < 0xDC00:
            self._high = code
            return ""
        if 0xDC00 <= code < 0xE000:
            if high is None:
                return ""
            code = 0x10000 + ((high - 0xD800) << 10) + (code - 0xDC00)
        return chr(code) * max(1, key.repeat)

    def flush_input(self):
        """Drops everything that was typed and not read yet."""
        self._api.kernel32.FlushConsoleInputBuffer(self._input)
        self._high = None

    def query_terminal(self, sequence, timeout_s, until=CURSOR_REPORT):
        """Sends a query and returns what comes back, up to the time limit or until the pattern `until` is found
        in it. Keys pressed meanwhile are part of the result."""
        sys.stdout.flush()
        sys.stdout.buffer.write(sequence)
        sys.stdout.buffer.flush()
        deadline, reply = time.monotonic() + timeout_s, b""
        while not self.closed and not until.search(reply) and time.monotonic() < deadline:
            reply += self.read_data(deadline - time.monotonic())
        return reply


# ---------------------------------------------------------------------------
# The command line of a process
# ---------------------------------------------------------------------------

def process_cmdline(pid):
    """The command line of one process. None if it is not available: no such process, no access (it runs as
    administrator), a 32-bit process, or not on Windows."""
    if not _platform.IS_WINDOWS or ctypes.sizeof(ctypes.c_void_p) != 8:
        return None
    try:
        pid = int(pid)
    except (TypeError, ValueError, OverflowError):
        return None
    if not 0 < pid <= 0xFFFFFFFF:
        return None
    api = _api()
    process = api.kernel32.OpenProcess(0x1010, 0, pid)    # QUERY_LIMITED_INFORMATION | VM_READ
    if not process:
        return None
    try:
        wow64 = ctypes.c_int32()
        if not api.kernel32.IsWow64Process(process, wow64) or wow64.value:
            return None
        basic = (ctypes.c_uint64 * 6)()                   # PROCESS_BASIC_INFORMATION, [1] is the PEB
        if api.ntdll.NtQueryInformationProcess(process, 0, basic, ctypes.sizeof(basic), None) != 0 or not basic[1]:
            return None
        parameters = _read_memory(api, process, basic[1] + 0x20, 8)          # PEB.ProcessParameters
        parameters = int.from_bytes(parameters or b"", "little")
        text = _read_memory(api, process, parameters + 0x70, 16) if parameters else None    # .CommandLine
        if not text:
            return None
        length, address = int.from_bytes(text[:2], "little"), int.from_bytes(text[8:], "little")
        text = _read_memory(api, process, address, length) if length and address else b""
        return None if text is None else text.decode("utf-16-le", errors="replace")
    finally:
        api.kernel32.CloseHandle(process)


def _read_memory(api, process, address, size):
    buffer, count = ctypes.create_string_buffer(size), ctypes.c_size_t()
    done = api.kernel32.ReadProcessMemory(process, address, buffer, size, count)
    return buffer.raw if done and count.value == size else None


def split_cmdline(text):
    """The arguments of a Windows command line, by the rules of the C runtime (CommandLineToArgvW)."""
    text = text.strip(" \t\r\n\0")
    if not text:
        return []
    # The program: quotes only group, a backslash is always a backslash.
    program = re.match(r'(?:"[^"]*"?|[^ \t"])+', text).group()
    arguments, current, quoted, position = [program.replace('"', "")], None, False, len(program)
    while position < len(text):
        slashes = re.compile(r"\\*").match(text, position).group()
        position += len(slashes)
        char = text[position:position + 1]
        if char == '"':
            current = (current or "") + "\\" * (len(slashes) // 2)
            if len(slashes) % 2:
                current += '"'
            elif quoted and text[position + 1:position + 2] == '"':
                current += '"'          # "" inside quotes is one quote
                position += 1
            else:
                quoted = not quoted
        elif char and (quoted or char not in " \t"):
            current = (current or "") + slashes + char
        else:                           # a space between two arguments, or the end
            if slashes:
                current = (current or "") + slashes
            if current is not None:
                arguments.append(current)
            current = None
        position += 1
    if current is not None:
        arguments.append(current)
    return arguments
