"""What differs between POSIX (macOS, Linux) and Windows, in one place. Standard library only.

On POSIX every function is the hardened call the modules always made: directories are pinned as descriptors,
entries are reached with dir_fd, symlinks are never followed (O_NOFOLLOW) and a FIFO never blocks
(O_NONBLOCK). Windows has no dir_fd and cannot open a folder. There a DirHandle holds the checked real path,
and every access checks the name, the folder and the entry first. That is a check before use, not a pinned
descriptor: a process of the same user could still swap a folder in between.

A folder argument (`folder`, `dir_handle`) is a DirHandle. On POSIX a plain descriptor works as well.
"""
import contextlib
import errno
import functools
import ntpath
import os
import posixpath
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    fcntl = None
else:
    import fcntl

# For every subprocess whose output is read as text: Windows would otherwise decode it as cp1252.
UTF8_SUBPROCESS = {"encoding": "utf-8", "errors": "replace"}


def utf8_streams():
    """Windows: a pipe gets its text as UTF-8 and not as cp1252, which has no ▶ and ends the command with an
    error. Agents read every command through a pipe. A console is UTF-8 already."""
    for stream in (sys.stdin, sys.stdout, sys.stderr) if IS_WINDOWS else ():
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if not hasattr(stream, "reconfigure"):
            continue
        if stream is sys.stdout and not stream.isatty():
            # Redirected Markdown (including migration prompts) must match the saved UTF-8 bytes.
            stream.reconfigure(newline="\n", **UTF8_SUBPROCESS)
        elif encoding != "utf8":
            stream.reconfigure(**UTF8_SUBPROCESS)


# Flags that Windows does not know count as 0 there.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_SAFE_FLAGS = _NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _SAFE_FLAGS

_REPARSE_POINT = 0x400           # FILE_ATTRIBUTE_REPARSE_POINT
_NAME_SURROGATE = 0x20000000     # the tag bit of symlinks, junctions and other links to somewhere else
_SHARING_PAUSES_S = (0.01, 0.02, 0.03, 0.04, 0.05, 0.05, 0.05)   # between eight tries
_LOCK_OFFSET = 0x7FFF0000        # far behind the content: a lock never blocks reading or appending


# ---------------------------------------------------------------------------
# Paths and the home directory
# ---------------------------------------------------------------------------

def user_home(env=None):
    """$HOME, on Windows otherwise %USERPROFILE% or %HOMEDRIVE%%HOMEPATH%, at last os.path.expanduser."""
    env = os.environ if env is None else env
    home = env.get("HOME")
    if not home and IS_WINDOWS:
        home = env.get("USERPROFILE")
        if not home and env.get("HOMEDRIVE") and env.get("HOMEPATH"):
            home = env["HOMEDRIVE"] + env["HOMEPATH"]
    return home or os.path.expanduser("~")


def expand_home(path, env=None):
    """`path` with a leading ~ or ~/ (on Windows also ~\\) replaced by user_home. Any other path, ~name
    included, stays as it is."""
    seps = "/\\" if IS_WINDOWS else "/"
    if path == "~":
        return user_home(env)
    if path[:1] == "~" and path[1] in seps:
        return user_home(env).rstrip(seps) + path[1:]
    return path


def split_path_components(path):
    """(root, components) of an absolute path: ("/", ["Users", "x"]), on Windows ("C:\\", ["Users", "x"])
    and for a share ("\\\\server\\share\\", ["x"]). Joined from the root on, they name every folder on the way."""
    flavour = ntpath if IS_WINDOWS else posixpath
    drive, rest = flavour.splitdrive(flavour.normpath(path))
    return drive + flavour.sep, [part for part in rest.split(flavour.sep) if part]


def strip_exe(name):
    """A program name without .exe, .cmd or .bat at its end (any case), to compare it with "claude"."""
    return re.sub(r"\.(?:exe|cmd|bat)\Z", "", name, flags=re.I)


def is_link_stat(info):
    """True if an lstat() result is a symlink or, on Windows, a junction or another reparse point that leads
    somewhere else. Reparse points that are the file itself (OneDrive, deduplication) are none."""
    if stat.S_ISLNK(info.st_mode):
        return True
    if not getattr(info, "st_file_attributes", 0) & _REPARSE_POINT:
        return False
    tag = getattr(info, "st_reparse_tag", 0)
    return not tag or bool(tag & _NAME_SURROGATE)


def is_link(path):
    """os.path.islink that also knows junctions (see is_link_stat)."""
    try:
        return is_link_stat(os.lstat(path))
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Folders and their entries
# ---------------------------------------------------------------------------

class DirHandle:
    """An open folder: a descriptor on POSIX, the checked real path and its identity on Windows. Close it,
    or use it in a with statement. On POSIX it also goes wherever os expects a descriptor."""

    __slots__ = ("fd", "path", "ident")

    def __init__(self, fd=None, path=None, ident=None):
        self.fd, self.path, self.ident = fd, path, ident

    def __index__(self):
        if self.fd is None:
            raise TypeError("this folder has no descriptor (Windows, or already closed)")
        return self.fd

    def dup(self):
        return DirHandle(None if self.fd is None else os.dup(self.fd), self.path, self.ident)

    def close(self):
        fd, self.fd, self.path = self.fd, None, None
        if fd is not None:
            os.close(fd)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _fd(folder):
    """The descriptor of a folder argument on POSIX (None stays None: relative to the working directory)."""
    return folder.__index__() if isinstance(folder, DirHandle) else folder


def _link_error(path):
    return OSError(errno.ELOOP, "is a link", path)


def _ident(info):
    return info.st_dev, info.st_ino


def _checked_folder(folder):
    """Windows: the path of an open DirHandle that still is the folder it was opened on."""
    if not isinstance(folder, DirHandle) or folder.path is None:
        raise TypeError("expected an open DirHandle")
    info = os.lstat(folder.path)
    if is_link_stat(info) or _ident(info) != folder.ident:
        raise OSError(errno.ENOENT, "the folder was replaced", folder.path)
    return folder.path


def _entry(folder, name):
    """Windows: the path of the entry `name` of the folder. The name must be one plain component, without a
    separator, a drive or a stream (a.txt:b)."""
    if not isinstance(name, str) or name in ("", ".", "..") or any(char in name for char in "/\\:\0"):
        raise OSError(errno.EINVAL, "not a plain name", name)
    return os.path.join(_checked_folder(folder), name)


def _open_checked(path, flags, mode=0o600):
    """Windows: os.open without following a link. The entry is looked at before and after the open."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        if not flags & os.O_CREAT:
            raise
    else:
        if flags & os.O_CREAT and flags & os.O_EXCL:
            raise FileExistsError(errno.EEXIST, "exists already", path)
        if is_link_stat(info):
            raise _link_error(path)
        if stat.S_ISDIR(info.st_mode):
            raise IsADirectoryError(errno.EISDIR, "is a folder", path)
    fd = retry_sharing(os.open, path, flags | _BINARY, mode)
    try:
        if is_link(path):
            raise _link_error(path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_dir(path, parent=None, *, follow=False, create=False):
    """A real folder as a DirHandle, never through a symlink at `path` itself (follow=True allows one). With
    `parent` the path is the plain name of an entry of that open folder. create=True makes missing folders
    first (0700). Raises OSError."""
    if create:
        if parent is None:
            os.makedirs(path, mode=0o700, exist_ok=True)
        else:
            with contextlib.suppress(FileExistsError):   # there already, or a link: the open decides
                mkdir_in_dir(parent, path)
    if not IS_WINDOWS:
        return DirHandle(os.open(path, _DIR_FLAGS & ~_NOFOLLOW if follow else _DIR_FLAGS, dir_fd=_fd(parent)))
    real = os.path.abspath(path) if parent is None else _entry(parent, path)
    info = os.lstat(real)
    if is_link_stat(info):
        if not follow:
            raise _link_error(real)
        real = os.path.realpath(real)
        info = os.lstat(real)
    if not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError(errno.ENOTDIR, "not a folder", real)
    return DirHandle(path=real, ident=_ident(info))


def listdir(folder):
    return os.listdir(_checked_folder(folder) if IS_WINDOWS else _fd(folder))


def lstat_entry(folder, name):
    return os.lstat(_entry(folder, name)) if IS_WINDOWS else os.lstat(name, dir_fd=_fd(folder))


def stat_entry(folder, name, *, follow_symlinks=False):
    """os.stat of an entry. By default a link is not followed. On Windows it never is: with
    follow_symlinks=True a link is refused (ELOOP)."""
    if not IS_WINDOWS:
        return os.stat(name, dir_fd=_fd(folder), follow_symlinks=follow_symlinks)
    path = _entry(folder, name)
    info = os.stat(path, follow_symlinks=False)
    if follow_symlinks and is_link_stat(info):
        raise _link_error(path)
    return info


def same_dir(parent, name, folder):
    """True if the entry `name` of `parent` still is a real folder and the very one `folder` is open on."""
    try:
        now = lstat_entry(parent, name)
        opened = folder.ident if IS_WINDOWS else _ident(os.fstat(_fd(folder)))
    except OSError:
        return False
    return stat.S_ISDIR(now.st_mode) and not is_link_stat(now) and _ident(now) == opened


def mkdir_in_dir(folder, name, mode=0o700):
    if IS_WINDOWS:
        os.mkdir(_entry(folder, name), mode)
    else:
        os.mkdir(name, mode, dir_fd=_fd(folder))


def rmdir_in_dir(folder, name):
    if IS_WINDOWS:
        os.rmdir(_entry(folder, name))
    else:
        os.rmdir(name, dir_fd=_fd(folder))


def unlink_in_dir(folder, name):
    if IS_WINDOWS:
        retry_sharing(os.unlink, _entry(folder, name))
    else:
        os.unlink(name, dir_fd=_fd(folder))


def rename_in_dir(folder, source, target):
    """os.rename within one folder. On Windows an existing target is never replaced (FileExistsError)."""
    if IS_WINDOWS:
        retry_sharing(os.rename, _entry(folder, source), _entry(folder, target))
    else:
        os.rename(source, target, src_dir_fd=_fd(folder), dst_dir_fd=_fd(folder))


def replace_in_dir(folder, source, target):
    """os.replace within one folder: `target` is replaced atomically."""
    if IS_WINDOWS:
        replace_atomic(_entry(folder, source), _entry(folder, target))
    else:
        os.replace(source, target, src_dir_fd=_fd(folder), dst_dir_fd=_fd(folder))


def link_in_dir(folder, source, target):
    """A hard link within one folder: FileExistsError if `target` exists. A symlink is linked itself on POSIX
    and refused on Windows. FAT and exFAT know no hard links (OSError)."""
    if not IS_WINDOWS:
        os.link(source, target, src_dir_fd=_fd(folder), dst_dir_fd=_fd(folder), follow_symlinks=False)
        return
    path = _entry(folder, source)
    if is_link(path):
        raise _link_error(path)
    os.link(path, _entry(folder, target))


def open_in_dir(folder, name, flags, mode=0o600):
    """os.open of an entry (binary) that never follows a link and never waits for a FIFO. Check fstat() for a
    regular file before anything is read. The caller closes the descriptor."""
    if IS_WINDOWS:
        return _open_checked(_entry(folder, name), flags, mode)
    return os.open(name, flags | _SAFE_FLAGS, mode, dir_fd=_fd(folder))


def open_file(path, flags, mode=0o600):
    """open_in_dir for a whole path: only its last component is protected against links."""
    if IS_WINDOWS:
        return _open_checked(path, flags, mode)
    return os.open(path, flags | _SAFE_FLAGS, mode)


def open_regular(path, max_bytes=None, dir_handle=None):
    """A read-only descriptor of a regular file of at most `max_bytes`. A link, a FIFO, a device, a folder or
    a larger file raises OSError. With `dir_handle` the path is an entry of that folder."""
    if dir_handle is None:
        fd = open_file(path, os.O_RDONLY)
    else:
        fd = open_in_dir(dir_handle, path, os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
        if max_bytes is not None and info.st_size > max_bytes:
            raise OSError(errno.EFBIG, "file too large", path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_regular(path, max_bytes, dir_handle=None):
    """The content of a regular file (see open_regular), or None if it is missing, unsafe, unreadable or
    larger than `max_bytes`, also when it grows while it is read."""
    try:
        fd = open_regular(path, max_bytes, dir_handle)
    except OSError:
        return None
    try:
        parts, rest = [], max_bytes + 1
        while rest > 0:
            block = os.read(fd, min(65536, rest))
            if not block:
                break
            parts.append(block)
            rest -= len(block)
        return b"".join(parts) if rest > 0 else None
    except OSError:
        return None
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Windows API
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _win32():
    """(ctypes, kernel32 with declared signatures, OVERLAPPED). Loaded on first use, only on Windows."""
    import ctypes
    from ctypes import wintypes

    class Overlapped(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                    ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    dword, handle, overlapped = wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(Overlapped)
    for name, result, arguments in (
            ("LockFileEx", wintypes.BOOL, (handle, dword, dword, dword, dword, overlapped)),
            ("UnlockFileEx", wintypes.BOOL, (handle, dword, dword, dword, overlapped)),
            ("OpenProcess", handle, (dword, wintypes.BOOL, dword)),
            ("GetExitCodeProcess", wintypes.BOOL, (handle, ctypes.POINTER(dword))),
            ("CloseHandle", wintypes.BOOL, (handle,))):
        function = getattr(api, name)
        function.restype, function.argtypes = result, arguments
    return ctypes, api, Overlapped


def _win_lock(fd, flags):
    """LockFileEx (flags: 1 fail at once, 2 exclusive) or, with None, UnlockFileEx for one byte."""
    import msvcrt
    ctypes, api, overlapped = _win32()
    area, handle = overlapped(Offset=_LOCK_OFFSET), msvcrt.get_osfhandle(fd)
    if flags is None:
        done = api.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(area))
    else:
        done = api.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(area))
    if done:
        return
    code = ctypes.get_last_error()
    if flags is not None and code == 33:        # ERROR_LOCK_VIOLATION
        raise BlockingIOError(errno.EAGAIN, "locked by another process")
    raise ctypes.WinError(code)


# ---------------------------------------------------------------------------
# Locks
# ---------------------------------------------------------------------------

def lock_fd(fd, *, shared=False, blocking=True):
    """An advisory lock on an open file (flock, on Windows LockFileEx). BlockingIOError if it is taken and
    blocking is False. It ends with unlock_fd, the descriptor or the process. A shared lock also works on a
    read-only descriptor. Never turn a shared lock into an exclusive one: on Windows that blocks itself."""
    if IS_WINDOWS:
        _win_lock(fd, (0 if shared else 2) | (0 if blocking else 1))
    else:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if blocking else fcntl.LOCK_NB))


def unlock_fd(fd):
    if IS_WINDOWS:
        _win_lock(fd, None)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


def dir_lock_path(folder, lock_name):
    """What stands for the lock of a folder: the folder itself on POSIX, a lock file in it on Windows."""
    return os.path.join(folder, lock_name) if IS_WINDOWS else folder


def open_dir_lock(folder, lock_name):
    """A descriptor for lock_fd that locks a whole folder (see dir_lock_path). OSError without the folder."""
    path = dir_lock_path(folder, lock_name)
    if IS_WINDOWS:
        return _open_checked(path, os.O_RDWR | os.O_CREAT)
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY)


class FileLock:
    """The lock of a lock file, made if it is missing: `with FileLock(path): ...`. With blocking=False, or
    after `timeout` seconds, a taken lock raises BlockingIOError. A link in place of the file raises OSError."""

    def __init__(self, path, *, shared=False, blocking=True, timeout=None, dir_handle=None):
        self.path, self.shared, self.blocking = path, shared, blocking
        self.timeout, self.dir_handle, self.fd = timeout, dir_handle, None

    def acquire(self):
        if self.fd is not None:
            raise RuntimeError("this lock is already held")
        flags = os.O_RDWR | os.O_CREAT
        fd = (open_file(self.path, flags) if self.dir_handle is None
              else open_in_dir(self.dir_handle, self.path, flags))
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, "not a regular file", self.path)
            deadline = None if self.timeout is None else time.monotonic() + max(0.0, self.timeout)
            while True:
                try:
                    lock_fd(fd, shared=self.shared, blocking=self.blocking and deadline is None)
                    break
                except BlockingIOError:
                    if not self.blocking or time.monotonic() >= deadline:
                        raise
                time.sleep(0.02)
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return self

    def release(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)   # closing the file gives the lock back

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.release()


# ---------------------------------------------------------------------------
# Files: replace, remove, rights, reading at an offset
# ---------------------------------------------------------------------------

def retry_sharing(call, *args, **kwargs):
    """call(*args, **kwargs). On Windows a PermissionError is tried again for a quarter of a second: another
    process (a reader, a virus scanner) may have the file open in this very moment."""
    for pause in _SHARING_PAUSES_S if IS_WINDOWS else ():
        try:
            return call(*args, **kwargs)
        except PermissionError:
            time.sleep(pause)
    return call(*args, **kwargs)


def replace_atomic(source, target):
    """os.replace, on Windows with retry_sharing."""
    retry_sharing(os.replace, source, target)


def rmtree_readonly(path):
    """shutil.rmtree. On Windows read-only files (the objects of a .git folder) are made writable first."""
    if not IS_WINDOWS:
        shutil.rmtree(path)
        return

    def writable(call, name, error):
        error = error[1] if isinstance(error, tuple) else error
        if not isinstance(error, PermissionError):
            raise error
        os.chmod(name, stat.S_IREAD | stat.S_IWRITE)
        call(name)

    shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": writable})


def is_posix_mode_enforced():
    """False on Windows: st_mode is made up there, the ACL of the user profile protects the files."""
    return not IS_WINDOWS


def fchmod_if_supported(fd, mode):
    if not IS_WINDOWS:
        os.fchmod(fd, mode)


def chmod_if_posix(path, mode):
    if not IS_WINDOWS:
        os.chmod(path, mode)


def getuid_if_supported():
    """The user id, or None on Windows (st_uid is always 0 there: skip the comparison)."""
    return None if IS_WINDOWS else os.getuid()


def pread(fd, size, offset):
    """os.pread. On Windows it moves the file position: only for a descriptor nobody else reads from."""
    if not IS_WINDOWS:
        return os.pread(fd, size, offset)
    os.lseek(fd, offset, os.SEEK_SET)
    return os.read(fd, size)


# ---------------------------------------------------------------------------
# Programs and command lines
# ---------------------------------------------------------------------------

WINDOWS_PROGRAMS = (".com", ".exe", ".bat", ".cmd")   # what a process can be started from
# Where an installer puts a program that it does not always add to PATH: (environment variable, folders).
_WINDOWS_PLACES = {"git": ("PROGRAMFILES", ("Git", "cmd"))}
_PLAIN_WORD = re.compile(r"[\w./:~+@-]+")    # needs no quotes in Git Bash, PowerShell and cmd.exe


def find_on_windows_path(name, env):
    """Like shutil.which with PATHEXT, but only from the absolute folders on PATH and never from the current
    directory, which Windows searches first: a program in the folder of some project must not run instead."""
    known = [ext.strip().lower() for ext in (env.get("PATHEXT") or "").split(";")]
    extensions = [ext for ext in known if ext in WINDOWS_PROGRAMS] or WINDOWS_PROGRAMS
    for folder in (env.get("PATH") or "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not os.path.isabs(folder):
            continue
        for extension in extensions:
            candidate = os.path.join(folder, name + extension)
            if os.path.isfile(candidate):
                return os.path.abspath(candidate)
    return None


def find_exe(name, env=None, *, system=False):
    """The path of a program (its name without .exe), or None. POSIX: shutil.which. Windows: PATH without the
    current directory (find_on_windows_path), then its usual folder. system=True: a program of Windows itself,
    always the one in System32, whether it is there or not."""
    env = os.environ if env is None else env
    if not IS_WINDOWS:
        return shutil.which(name, path=env.get("PATH"))
    if system:
        return ntpath.join(env.get("SYSTEMROOT") or "C:\\Windows", "System32", name + ".exe")
    found = find_on_windows_path(name, env)
    variable, folders = _WINDOWS_PLACES.get(name, ("", ()))
    if not found and env.get(variable):
        candidate = os.path.join(env[variable], *folders, name + ".exe")
        found = candidate if os.path.isfile(candidate) else None
    return found


def program_argv(argv):
    """`argv` as it may be started. On Windows a bare program name becomes its absolute path, because
    CreateProcess would take a rex.exe or git.exe from the current directory first. If it is not found the
    start fails here (FileNotFoundError) and is never left to Windows. On POSIX nothing changes."""
    argv = list(argv)
    if IS_WINDOWS and not re.search(r"[\\/:]", argv[0]):
        found = find_exe(argv[0])
        if not found:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), argv[0])
        argv[0] = found
    return argv


def shell_path(path):
    """A path as one argument of a command line that an agent is told to run. Which shell that is on Windows
    depends on the agent, so the text has to work in Git Bash, PowerShell and cmd.exe: forward slashes (Git
    Bash drops a bare backslash) and double quotes only where a character needs them. POSIX: unchanged."""
    if not IS_WINDOWS:
        return path
    path = path.replace("\\", "/")
    return path if _PLAIN_WORD.fullmatch(path) else f'"{path}"'


def shell_program(path):
    """The program at the start of such a command line. PowerShell takes a quoted path there for a mere string
    and wants `& ` before it, which the other two do not know. So on Windows: the short name if PATH leads to
    this very .exe, otherwise shell_path. Only a path with a blank or the like that is not on PATH comes back
    in quotes. The caller then has to mention the `& `."""
    if IS_WINDOWS and path.lower().endswith(".exe"):
        name = strip_exe(ntpath.basename(path))
        found = find_exe(name) if _PLAIN_WORD.fullmatch(name) else None
        if found and os.path.normcase(found) == os.path.normcase(os.path.abspath(path)):
            return name
    return shell_path(path)


# ---------------------------------------------------------------------------
# Processes
# ---------------------------------------------------------------------------

def pid_alive(pid):
    """True if the process exists, also when it belongs to another user."""
    try:
        pid = int(pid)
    except (TypeError, ValueError, OverflowError):
        return False
    if pid <= 0:
        return False
    if IS_WINDOWS:
        return _win_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return False
    return True


def _win_pid_alive(pid):
    # Never os.kill(pid, 0) here: on Windows signal 0 is CTRL_C_EVENT.
    if pid > 0xFFFFFFFF:
        return False
    ctypes, api, _ = _win32()
    handle = api.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5           # ERROR_ACCESS_DENIED: it exists
    try:
        code = ctypes.c_ulong()
        return bool(api.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
    finally:
        api.CloseHandle(handle)


def detached_popen_kwargs():
    """Popen arguments for a process of its own that Ctrl-C in this terminal does not reach."""
    if IS_WINDOWS:
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {"start_new_session": True}


def terminate_tree(proc, grace_s=1.0):
    """Ends a process started with detached_popen_kwargs together with its children and reaps it. POSIX:
    SIGTERM to its group, after `grace_s` SIGKILL. Windows knows no gentle end: taskkill ends the tree while
    the process still lives (afterwards its children could no longer be found), then kill() as a fallback."""
    if IS_WINDOWS:
        if proc.poll() is None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run([find_exe("taskkill", system=True), "/T", "/F", "/PID", str(proc.pid)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
            if not _ended(proc, grace_s):
                proc.kill()
                _ended(proc, grace_s)
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            proc.send_signal(sig)      # it leads no group of its own (or has ended: then nothing is sent)
        except PermissionError:
            pass
        if _ended(proc, grace_s, group=True):
            return


def _ended(proc, wait_s, group=False):
    """Waits up to `wait_s` seconds until the process, with group=True its whole group, is gone."""
    deadline = time.monotonic() + wait_s
    while True:
        if proc.poll() is not None and not (group and _group_alive(proc.pid)):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True
