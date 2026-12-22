"""Read-only process information on Windows. The DLLs are loaded only on first use."""
import ctypes as ct
import errno
import functools
import struct

_DWORD = ct.c_uint32
_PTR = ct.c_void_p
_INVALID_HANDLE = _PTR(-1).value
_NO_MORE_FILES = 18


class _Entry(ct.Structure):
    _fields_ = [
        ("dwSize", _DWORD), ("cntUsage", _DWORD), ("th32ProcessID", _DWORD),
        ("th32DefaultHeapID", ct.c_size_t), ("th32ModuleID", _DWORD),
        ("cntThreads", _DWORD), ("th32ParentProcessID", _DWORD),
        ("pcPriClassBase", ct.c_int32), ("dwFlags", _DWORD), ("szExeFile", ct.c_wchar * 260),
    ]


@functools.lru_cache(maxsize=1)
def _api():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    nt = ct.WinDLL("ntdll", use_last_error=True)
    for func, result, args in (
        (kernel.CreateToolhelp32Snapshot, _PTR, [_DWORD, _DWORD]),
        (kernel.Process32FirstW, ct.c_int, [_PTR, ct.POINTER(_Entry)]),
        (kernel.Process32NextW, ct.c_int, [_PTR, ct.POINTER(_Entry)]),
        (kernel.OpenProcess, _PTR, [_DWORD, ct.c_int, _DWORD]),
        (kernel.CloseHandle, ct.c_int, [_PTR]),
        (kernel.GetProcessTimes, ct.c_int, [_PTR, _PTR, _PTR, _PTR, _PTR]),
        (kernel.IsWow64Process, ct.c_int, [_PTR, _PTR]),
        (kernel.ReadProcessMemory, ct.c_int, [_PTR, _PTR, _PTR, ct.c_size_t, _PTR]),
        (nt.NtQueryInformationProcess, ct.c_int32, [_PTR, _DWORD, _PTR, _DWORD, _PTR]),
    ):
        func.restype, func.argtypes = result, args
    return kernel, nt


def _command(kernel, nt, handle):
    """Only read the native 64-bit layout. All pointers and lengths belong to another process."""
    wow = ct.c_int()
    if ct.sizeof(_PTR) != 8 or not kernel.IsWow64Process(handle, ct.byref(wow)) or wow.value:
        return None
    basic = (_PTR * 6)()  # PROCESS_BASIC_INFORMATION, PebBaseAddress is the second field
    if nt.NtQueryInformationProcess(handle, 0, basic, ct.sizeof(basic), None) != 0 or not basic[1]:
        return None

    def read(address, size):
        buffer = ct.create_string_buffer(size)
        count = ct.c_size_t()
        if kernel.ReadProcessMemory(handle, address, buffer, size, ct.byref(count)) and count.value == size:
            return buffer.raw
        return None

    pointer = read(basic[1] + 0x20, 8)   # PEB.ProcessParameters
    params = int.from_bytes(pointer, "little") if pointer else 0
    descriptor = read(params + 0x70, 16) if params else None  # RTL_USER_PROCESS_PARAMETERS.CommandLine
    if not descriptor:
        return None
    length, maximum, address = struct.unpack("<HH4xQ", descriptor)
    if not address or not length or length % 2 or length > maximum:
        return None
    raw = read(address, length)
    return raw.decode("utf-16-le", errors="replace") if raw else None


def _details(pid):
    kernel, nt = _api()
    handle = kernel.OpenProcess(0x1010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
    if not handle:  # access denied, protected process or already gone
        return None, None
    try:
        created, exited, system, user = (ct.c_uint64() for _ in range(4))
        start = None
        if kernel.GetProcessTimes(handle, ct.byref(created), ct.byref(exited), ct.byref(system), ct.byref(user)):
            start = created.value / 10_000_000 - 11644473600
        return start, _command(kernel, nt, handle)
    finally:
        kernel.CloseHandle(handle)


def process_cmdline(pid):
    """Command line of one process, or None when inaccessible. No snapshot needed."""
    return _details(pid)[1]


def process_table(now=None):
    """A single Toolhelp snapshot. Keep the tree even when individual details cannot be read.
    Creation times are absolute, so the caller's clock is not needed. Never return a partial snapshot."""
    kernel, _ = _api()
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snapshot in (None, 0, _INVALID_HANDLE):
        raise ct.WinError(ct.get_last_error())
    try:
        entry = _Entry()
        entry.dwSize = ct.sizeof(entry)
        table = {}
        more = kernel.Process32FirstW(snapshot, ct.byref(entry))
        while more:
            pid, name = entry.th32ProcessID, entry.szExeFile
            start, cmd = _details(pid)
            table[pid] = dict(ppid=entry.th32ParentProcessID, name=name, cmd=cmd or name,
                              start=start, accessible=bool(cmd))
            more = kernel.Process32NextW(snapshot, ct.byref(entry))
        error = ct.get_last_error()
        if error != _NO_MORE_FILES:
            raise ct.WinError(error)
        if not table:
            raise OSError(errno.EIO, "Empty process snapshot")
        return table
    finally:
        kernel.CloseHandle(snapshot)


def split_win_cmdline(cmd):
    """Split Windows CRT arguments, including empty strings and escaped quotes (inverse of list2cmdline)."""
    words = []
    i, end = 0, len(cmd)
    while i < end:
        if cmd[i] in " \t":
            i += 1
            continue
        quoted, word = False, []
        while i < end and (quoted or cmd[i] not in " \t"):
            start = i
            while i < end and cmd[i] == "\\":
                i += 1
            slashes = i - start
            if i < end and cmd[i] == '"':
                word.append("\\" * (slashes // 2))
                i += 1
                if slashes % 2:
                    word.append('"')
                elif quoted and i < end and cmd[i] == '"':
                    word.append('"')
                    i += 1
                else:
                    quoted = not quoted
            else:
                word.append("\\" * slashes)
                if i < end and (quoted or cmd[i] not in " \t"):
                    word.append(cmd[i])
                    i += 1
        words.append("".join(word))
    return words
