"""_platform.py: the POSIX calls, the Windows branches as far as a POSIX system can run them, and a
simulated Windows (SIMULATED_WINDOWS) in which the ported modules are imported and used.

The simulation takes away what Windows does not have (fcntl, dir_fd, O_NOFOLLOW, opening a folder, ...).
It is no proof for the real Win32 calls: RealWindowsTest and the platform independent tests are, on Windows."""
import ctypes
import errno
import os
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

from ah01 import _platform

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
POSIX = os.name == "posix"

SIMULATED_WINDOWS = r"""
import builtins, contextlib, ctypes, errno, os, pathlib, posixpath, shutil, signal, stat, subprocess, sys, tempfile
import fcntl as real_fcntl

real_import, real_open, real_listdir, real_kill = builtins.__import__, os.open, os.listdir, os.kill


def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    importer = (globals or {}).get("__name__") or ""
    if name in ("fcntl", "termios", "tty") and importer.startswith("ah01"):
        raise ModuleNotFoundError(f"No module named {name!r} (imported by {importer})")
    return real_import(name, globals, locals, fromlist, level)


def without_dir_fd(call):
    def wrapped(*args, **kwargs):
        if any(kwargs.get(key) is not None for key in ("dir_fd", "src_dir_fd", "dst_dir_fd")):
            raise NotImplementedError("dir_fd unavailable on this platform")
        return call(*args, **kwargs)
    return wrapped


def open_no_folder(path, flags, mode=0o777, *, dir_fd=None):
    if dir_fd is not None:
        raise NotImplementedError("dir_fd unavailable on this platform")
    if os.path.isdir(path):
        raise PermissionError(errno.EACCES, "Permission denied", path)
    return real_open(path, flags, mode)


def listdir_path(path="."):
    if not isinstance(path, (str, bytes, os.PathLike)):
        raise TypeError("listdir: path should be string, bytes, os.PathLike or None")
    return real_listdir(path)


def no_kill(pid, sig):
    raise AssertionError("os.kill must not be used on Windows")


builtins.__import__ = guarded_import
sys.platform = "win32"
for name in ("O_NOFOLLOW", "O_NONBLOCK", "O_DIRECTORY", "O_CLOEXEC", "fchmod", "getuid", "geteuid", "pread",
             "killpg", "getpgid", "fork"):
    delattr(os, name)
for name in ("SIGKILL", "SIGHUP", "SIGWINCH"):
    delattr(signal, name)
for name in ("stat", "lstat", "mkdir", "rmdir", "unlink", "rename", "replace", "link", "symlink", "readlink"):
    setattr(os, name, without_dir_fd(getattr(os, name)))
os.open, os.listdir, os.kill = open_no_folder, listdir_path, no_kill
shutil._use_fd_functions = False

from ah01 import _platform


def flock(fd, flags):
    # LockFileEx with flock: 1 fail at once, 2 exclusive, None unlock.
    real_fcntl.flock(fd, real_fcntl.LOCK_UN if flags is None else
                     (real_fcntl.LOCK_EX if flags & 2 else real_fcntl.LOCK_SH)
                     | (real_fcntl.LOCK_NB if flags & 1 else 0))


def alive(pid):
    try:
        real_kill(pid, 0)
    except OSError:
        return False
    return True


assert _platform.IS_WINDOWS
_platform._win_lock, _platform._win_pid_alive = flock, alive
_platform.ntpath = posixpath        # the paths of this system
_platform.WINDOWS_PROGRAMS = ("",)   # and its programs, which have no .exe
"""


def info(mode=stat.S_IFREG, attributes=0, tag=0):
    return types.SimpleNamespace(st_mode=mode, st_file_attributes=attributes, st_reparse_tag=tag)


class FolderCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ah01-platform-")
        self.addCleanup(temp.cleanup)
        self.tmp = os.path.realpath(temp.name)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, text="x"):
        with open(self.path(name), "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return self.path(name)

    def read(self, name):
        with open(self.path(name), encoding="utf-8", newline="") as handle:
            return handle.read()


def as_windows():
    return mock.patch.object(_platform, "IS_WINDOWS", True)


def as_posix():
    return mock.patch.object(_platform, "IS_WINDOWS", False)


class PathTest(unittest.TestCase):
    def test_components_of_windows_paths(self):
        with as_windows():
            for path, expected in (
                    ("C:\\Users\\demo", ("C:\\", ["Users", "demo"])), ("C:\\", ("C:\\", [])),
                    ("c:/Users//demo/", ("c:\\", ["Users", "demo"])),
                    ("C:\\a\\..\\b", ("C:\\", ["b"])),
                    ("\\\\srv\\share\\a", ("\\\\srv\\share\\", ["a"])),
                    ("\\\\srv\\share\\a\\b", ("\\\\srv\\share\\", ["a", "b"]))):
                with self.subTest(path=path):
                    self.assertEqual(_platform.split_path_components(path), expected)

    def test_components_of_posix_paths(self):
        with as_posix():
            self.assertEqual(_platform.split_path_components("/Users/demo"), ("/", ["Users", "demo"]))
            self.assertEqual(_platform.split_path_components("/"), ("/", []))
            self.assertEqual(_platform.split_path_components("/a\\b/c"), ("/", ["a\\b", "c"]))

    def test_strip_exe(self):
        for name, expected in (("claude.exe", "claude"), ("CODEX.EXE", "CODEX"), ("agy.cmd", "agy"), ("npm.Bat", "npm"),
                               ("claude", "claude"), ("exe", "exe"), ("my.exe.txt", "my.exe.txt"), ("", "")):
            self.assertEqual(_platform.strip_exe(name), expected)

    def test_user_home(self):
        windows = {"USERPROFILE": "C:\\Users\\demo", "HOMEDRIVE": "D:", "HOMEPATH": "\\home"}
        with as_windows():
            self.assertEqual(_platform.user_home(dict(windows, HOME="C:\\other")), "C:\\other")
            self.assertEqual(_platform.user_home(windows), "C:\\Users\\demo")
            self.assertEqual(_platform.user_home({"HOMEDRIVE": "D:", "HOMEPATH": "\\home"}), "D:\\home")
            self.assertEqual(_platform.user_home({}), os.path.expanduser("~"))
        with as_posix():
            self.assertEqual(_platform.user_home({"HOME": "/home/x"}), "/home/x")
            self.assertEqual(_platform.user_home(windows), os.path.expanduser("~"))

    def test_expand_home(self):
        with as_windows():
            env = {"USERPROFILE": "C:\\Users\\demo"}
            for path, expected in (("~", "C:\\Users\\demo"), ("~\\vault", "C:\\Users\\demo\\vault"),
                                   ("~/vault", "C:\\Users\\demo/vault"), ("~bob\\x", "~bob\\x"),
                                   ("C:\\~\\x", "C:\\~\\x"), ("", "")):
                self.assertEqual(_platform.expand_home(path, env), expected)
        with as_posix():
            for path, expected in (("~", "/home/x"), ("~/a", "/home/x/a"), ("~\\a", "~\\a"), ("~bob/a", "~bob/a"),
                                   ("a/~", "a/~")):
                self.assertEqual(_platform.expand_home(path, {"HOME": "/home/x"}), expected)
            self.assertEqual(_platform.expand_home("~/a", {"HOME": "/"}), "/a")

    def test_links_and_other_reparse_points(self):
        self.assertTrue(_platform.is_link_stat(info(stat.S_IFLNK)))
        self.assertTrue(_platform.is_link_stat(info(stat.S_IFDIR, 0x410, 0xA0000003)), "a junction")
        self.assertTrue(_platform.is_link_stat(info(stat.S_IFREG, 0x400)), "an unknown tag")
        self.assertFalse(_platform.is_link_stat(info(stat.S_IFREG, 0x420, 0x9000701A)), "a OneDrive file")
        self.assertFalse(_platform.is_link_stat(info(stat.S_IFREG, 0x20)))
        self.assertFalse(_platform.is_link_stat(os.lstat(__file__)))


class FolderTest(FolderCase):
    """The folder functions of this system. FolderAsWindowsTest runs the same with the Windows branches."""

    def test_entries(self):
        with _platform.open_dir(self.tmp) as folder:
            _platform.mkdir_in_dir(folder, "sub")
            fd = _platform.open_in_dir(folder, "a.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            os.write(fd, b"one\r\ntwo\n")
            os.close(fd)
            with self.assertRaises(FileExistsError):
                _platform.open_in_dir(folder, "a.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            self.assertEqual(sorted(_platform.listdir(folder)), ["a.txt", "sub"])
            self.assertEqual(_platform.read_regular("a.txt", 100, folder), b"one\r\ntwo\n")
            self.assertTrue(stat.S_ISREG(_platform.lstat_entry(folder, "a.txt").st_mode))
            self.assertTrue(stat.S_ISDIR(_platform.stat_entry(folder, "sub").st_mode))
            _platform.link_in_dir(folder, "a.txt", "b.txt")
            with self.assertRaises(FileExistsError):
                _platform.link_in_dir(folder, "a.txt", "b.txt")
            _platform.unlink_in_dir(folder, "a.txt")
            _platform.rename_in_dir(folder, "b.txt", "c.txt")
            self.write("d.txt", "old")
            _platform.replace_in_dir(folder, "c.txt", "d.txt")
            self.assertEqual(self.read("d.txt"), "one\r\ntwo\n")
            _platform.rmdir_in_dir(folder, "sub")
            self.assertEqual(_platform.listdir(folder), ["d.txt"])
            with self.assertRaises(FileNotFoundError):
                _platform.open_in_dir(folder, "gone", os.O_RDONLY)
            with self.assertRaises(FileNotFoundError):
                _platform.open_dir("gone", folder)

    def test_open_dir_create_dup_and_close(self):
        with _platform.open_dir(self.path("x", "y"), create=True) as folder:
            with _platform.open_dir("z", folder, create=True), _platform.open_dir("z", folder, create=True):
                pass
            copy = folder.dup()
        self.assertEqual(_platform.listdir(copy), ["z"], "a copy outlives the original")
        copy.close()
        copy.close()
        with self.assertRaises(TypeError):
            _platform.listdir(copy) if _platform.IS_WINDOWS else copy.__index__()

    def test_a_file_is_no_folder(self):
        self.write("file")
        with self.assertRaises(NotADirectoryError):
            _platform.open_dir(self.path("file"))

    def test_same_dir_notices_a_swap(self):
        os.mkdir(self.path("runs"))
        with _platform.open_dir(self.tmp) as parent, _platform.open_dir("runs", parent) as folder:
            self.assertTrue(_platform.same_dir(parent, "runs", folder))
            os.rename(self.path("runs"), self.path("moved"))
            self.assertFalse(_platform.same_dir(parent, "runs", folder))
            os.mkdir(self.path("runs"))
            self.assertFalse(_platform.same_dir(parent, "runs", folder))

    def test_links_are_never_followed(self):
        os.mkdir(self.path("real"))
        self.write("real/secret", "secret")
        os.symlink(self.path("real"), self.path("dirlink"), target_is_directory=True)
        os.symlink(self.path("real", "secret"), self.path("link"))
        with self.assertRaises(OSError):
            _platform.open_dir(self.path("dirlink"))
        with _platform.open_dir(self.path("dirlink"), follow=True) as folder:
            self.assertEqual(_platform.listdir(folder), ["secret"])
        with _platform.open_dir(self.tmp) as folder:
            with self.assertRaises(OSError):
                _platform.open_dir("dirlink", folder)
            with self.assertRaises(OSError):
                _platform.open_dir("dirlink", folder, create=True)
            for flags in (os.O_RDONLY, os.O_RDWR | os.O_CREAT, os.O_RDWR | os.O_CREAT | os.O_EXCL):
                with self.assertRaises(OSError):
                    _platform.open_in_dir(folder, "link", flags)
            self.assertIsNone(_platform.read_regular("link", 100, folder))
            self.assertTrue(stat.S_ISLNK(_platform.stat_entry(folder, "link").st_mode))
        with self.assertRaises(OSError):
            _platform.open_file(self.path("link"), os.O_RDONLY)
        with self.assertRaises(OSError):
            _platform.FileLock(self.path("link")).acquire()
        self.assertIsNone(_platform.read_regular(self.path("link"), 100))
        self.assertEqual(self.read("real/secret"), "secret")

    def test_read_regular_limits(self):
        path = self.write("file", "12345")
        self.assertEqual(_platform.read_regular(path, 5), b"12345")
        self.assertIsNone(_platform.read_regular(path, 4))
        self.assertIsNone(_platform.read_regular(self.path("gone"), 5))
        self.assertIsNone(_platform.read_regular(self.tmp, 5))
        with self.assertRaises(OSError) as caught:
            _platform.open_regular(path, 4)
        self.assertEqual(caught.exception.errno, errno.EFBIG)
        with self.assertRaises(FileNotFoundError):
            _platform.open_regular(self.path("gone"))

    def test_pread_and_replace(self):
        path = self.write("file", "0123456789")
        fd = os.open(path, os.O_RDONLY)
        try:
            self.assertEqual((_platform.pread(fd, 3, 4), _platform.pread(fd, 5, 0), _platform.pread(fd, 5, 20)),
                             (b"456", b"01234", b""))
        finally:
            os.close(fd)
        _platform.replace_atomic(self.write("new", "new"), path)
        self.assertEqual((self.read("file"), os.path.exists(self.path("new"))), ("new", False))
        with self.assertRaises(FileNotFoundError):
            _platform.replace_atomic(self.path("new"), path)

    def test_rmtree(self):
        os.makedirs(self.path("repo", ".git"))
        os.chmod(self.write("repo/.git/object"), 0o400)
        _platform.rmtree_readonly(self.path("repo"))
        self.assertEqual(os.listdir(self.tmp), [])


@unittest.skipUnless(POSIX, "runs as it is on Windows")
class FolderAsWindowsTest(FolderTest):
    def setUp(self):
        super().setUp()
        patch = as_windows()
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_plain_names(self):
        self.write("file")
        with _platform.open_dir(self.tmp) as folder:
            for name in ("", ".", "..", "a/b", "a\\b", "..\\x", "C:", "C:x", "file:stream", "a\0", None, b"file"):
                with self.subTest(name=name), self.assertRaises(OSError) as caught:
                    _platform.lstat_entry(folder, name)
                self.assertEqual(caught.exception.errno, errno.EINVAL)

    def test_a_replaced_folder_is_noticed(self):
        os.mkdir(self.path("a"))
        os.mkdir(self.path("b"))
        self.write("b/foreign", "foreign")
        with _platform.open_dir(self.path("a")) as folder:
            os.rename(self.path("a"), self.path("old"))
            os.symlink(self.path("b"), self.path("a"))
            with self.assertRaises(OSError):
                _platform.listdir(folder)
            self.assertIsNone(_platform.read_regular("foreign", 100, folder))

    def test_a_descriptor_is_refused(self):
        with self.assertRaises(TypeError):
            _platform.listdir(3)

    def test_a_sharing_violation_is_tried_again(self):
        source, target = self.write("new", "new"), self.write("file", "old")
        real, calls = os.replace, []

        def busy(*args):
            calls.append(args)
            if len(calls) < 4:
                raise PermissionError(errno.EACCES, "sharing violation")
            real(*args)

        with mock.patch.object(os, "replace", busy), mock.patch.object(_platform.time, "sleep"):
            _platform.replace_atomic(source, target)
        self.assertEqual((len(calls), self.read("file")), (4, "new"))
        with mock.patch.object(os, "replace", side_effect=PermissionError) as never, \
                mock.patch.object(_platform.time, "sleep") as sleep, self.assertRaises(PermissionError):
            _platform.replace_atomic(source, target)
        self.assertEqual(never.call_count, 8)
        self.assertLess(sum(call.args[0] for call in sleep.call_args_list), 0.5)

    def test_rmtree_makes_read_only_files_writable(self):
        os.mkdir(self.path("repo"))
        path = self.write("repo/object")
        os.chmod(path, 0o400)
        real = os.unlink

        def windows_unlink(name, *args, **kwargs):       # Windows refuses to remove a read-only file
            if not os.stat(name, **kwargs).st_mode & 0o200:
                raise PermissionError(errno.EACCES, "read-only", name)
            real(name, *args, **kwargs)

        with mock.patch.object(_platform.shutil, "_use_fd_functions", False, create=True), \
                mock.patch.object(os, "unlink", windows_unlink):
            _platform.rmtree_readonly(self.path("repo"))
        self.assertFalse(os.path.exists(self.path("repo")))

    def test_modes_and_owner_are_not_used(self):
        path = self.write("file")
        os.chmod(path, 0o644)
        fd = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        _platform.fchmod_if_supported(fd, 0o600)
        _platform.chmod_if_posix(path, 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o644)
        self.assertIsNone(_platform.getuid_if_supported())
        self.assertFalse(_platform.is_posix_mode_enforced())


@unittest.skipUnless(POSIX, "POSIX only")
class PosixHardeningTest(FolderCase):
    def test_every_open_is_pinned_and_never_follows_or_blocks(self):
        self.write("file")
        real, seen = os.open, []

        def spy(path, flags, *args, **kwargs):
            seen.append((path, flags, kwargs.get("dir_fd")))
            return real(path, flags, *args, **kwargs)

        with mock.patch.object(os, "open", spy):
            with _platform.open_dir(self.tmp) as folder:
                _platform.read_regular("file", 10, folder)
                _platform.open_dir("sub", folder, create=True).close()
                number = folder.fd
            _platform.read_regular(self.path("file"), 10)
        self.assertEqual([entry[2] for entry in seen], [None, number, number, None])
        needed = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        self.assertTrue(all(flags & needed == needed for _, flags, _ in seen), seen)
        self.assertTrue(all(seen[index][1] & os.O_DIRECTORY for index in (0, 2)))

    def test_a_pinned_folder_survives_a_swap(self):
        os.mkdir(self.path("a"))
        self.write("a/own", "own")
        with _platform.open_dir(self.path("a")) as folder:
            os.rename(self.path("a"), self.path("moved"))
            os.symlink("/", self.path("a"))
            self.assertEqual(_platform.listdir(folder), ["own"])

    def test_a_fifo_is_refused_without_waiting(self):
        os.mkfifo(self.path("pipe"))
        started = time.monotonic()
        self.assertIsNone(_platform.read_regular(self.path("pipe"), 10))
        with _platform.open_dir(self.tmp) as folder:
            self.assertIsNone(_platform.read_regular("pipe", 10, folder))
        self.assertLess(time.monotonic() - started, 2)

    def test_plain_descriptors_still_work_and_handles_work_as_descriptors(self):
        self.write("file", "text")
        fd = os.open(self.tmp, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, fd)
        self.assertEqual(_platform.read_regular("file", 10, fd), b"text")
        self.assertEqual(_platform.listdir(fd), ["file"])
        with _platform.open_dir(self.tmp) as folder:
            self.assertEqual(os.listdir(folder), ["file"])
            self.assertEqual(os.stat("file", dir_fd=folder).st_size, 4)
            self.assertTrue(_platform.same_dir(None, self.tmp, folder))

    def test_modes_are_set(self):
        path = self.write("file")
        fd = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        _platform.fchmod_if_supported(fd, 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        _platform.chmod_if_posix(path, 0o640)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o640)
        self.assertEqual(_platform.getuid_if_supported(), os.getuid())
        self.assertTrue(_platform.is_posix_mode_enforced())


class LockTest(FolderCase):
    def busy(self, **options):
        try:
            with _platform.FileLock(self.path("lock"), blocking=False, **options):
                return False
        except BlockingIOError:
            return True

    def test_exclusive_and_shared(self):
        with _platform.FileLock(self.path("lock")):
            self.assertTrue(self.busy())
            self.assertTrue(self.busy(shared=True))
        self.assertFalse(self.busy())
        with _platform.FileLock(self.path("lock"), shared=True):
            self.assertFalse(self.busy(shared=True))
            self.assertTrue(self.busy())
        self.assertFalse(self.busy())

    def test_lock_fd_on_a_read_only_descriptor_and_unlock(self):
        path = self.write("lock", "content")
        reader = os.open(path, os.O_RDONLY)
        self.addCleanup(os.close, reader)
        _platform.lock_fd(reader, shared=True, blocking=False)
        self.assertTrue(self.busy())
        self.assertEqual(self.read("lock"), "content", "a locked file can still be read")
        _platform.unlock_fd(reader)
        self.assertFalse(self.busy())

    def test_a_locked_file_can_be_appended_to(self):
        path = self.write("lock", "one\n")
        with _platform.FileLock(path):
            with open(path, "a", encoding="utf-8", newline="") as handle:
                handle.write("two\n")
        self.assertEqual(self.read("lock"), "one\ntwo\n")

    def test_timeout(self):
        with _platform.FileLock(self.path("lock")):
            started = time.monotonic()
            with self.assertRaises(BlockingIOError):
                _platform.FileLock(self.path("lock"), timeout=0.1).acquire()
            self.assertGreaterEqual(time.monotonic() - started, 0.1)
        with _platform.FileLock(self.path("lock"), timeout=0.1) as lock:
            with self.assertRaises(RuntimeError):
                lock.acquire()

    def test_another_process_waits_until_the_lock_is_free(self):
        script = ("import sys\nfrom ah01 import _platform\nprint('ready', flush=True)\n"
                  "with _platform.FileLock(sys.argv[1]):\n    print('locked', flush=True)\n")
        with _platform.FileLock(self.path("lock")):
            other = subprocess.Popen([sys.executable, "-B", "-c", script, self.path("lock")], text=True,
                                     stdout=subprocess.PIPE, env=dict(os.environ, PYTHONPATH=SRC))
            self.addCleanup(other.stdout.close)
            self.addCleanup(other.wait)
            self.addCleanup(other.kill)
            self.assertEqual(other.stdout.readline().strip(), "ready")
            time.sleep(0.2)
            self.assertIsNone(other.poll(), "it waits")
        self.assertEqual(other.stdout.readline().strip(), "locked")
        self.assertEqual(other.wait(timeout=10), 0)

    def test_a_folder_lock(self):
        fd = _platform.open_dir_lock(self.tmp, ".run.lock")
        other = _platform.open_dir_lock(self.tmp, ".run.lock")
        try:
            _platform.lock_fd(fd)
            with self.assertRaises(BlockingIOError):
                _platform.lock_fd(other, blocking=False)
        finally:
            os.close(fd)
            os.close(other)
        with self.assertRaises(OSError):
            _platform.open_dir_lock(self.path("gone"), ".run.lock")
        self.assertEqual(os.listdir(self.tmp), [".run.lock"] if _platform.IS_WINDOWS else [])

    def test_dir_lock_path(self):
        with as_windows():
            self.assertEqual(_platform.dir_lock_path(self.tmp, ".run.lock"), self.path(".run.lock"))
        with as_posix():
            self.assertEqual(_platform.dir_lock_path(self.tmp, ".run.lock"), self.tmp)


class ProcessTest(unittest.TestCase):
    def test_pid_alive(self):
        self.assertTrue(_platform.pid_alive(os.getpid()))
        self.assertTrue(_platform.pid_alive(str(os.getpid())))
        done = subprocess.Popen([sys.executable, "-c", ""])
        done.wait()
        self.assertFalse(_platform.pid_alive(done.pid))
        for value in (None, "", "x", 0, -1, 2 ** 70, float("inf"), float("nan")):
            self.assertFalse(_platform.pid_alive(value), value)

    def test_terminate_tree_ends_the_children_too(self):
        script = ("import subprocess, sys, time\n"
                  "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                  "print(child.pid, flush=True)\ntime.sleep(60)\n")
        proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True,
                                **_platform.detached_popen_kwargs())
        self.addCleanup(proc.stdout.close)
        child = int(proc.stdout.readline())
        _platform.terminate_tree(proc, 5.0)
        self.assertIsNotNone(proc.poll())
        deadline = time.monotonic() + 5
        while _platform.pid_alive(child) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertFalse(_platform.pid_alive(child))
        _platform.terminate_tree(proc)      # already gone: nothing happens

    @unittest.skipUnless(POSIX, "POSIX only")
    def test_terminate_tree_kills_what_ignores_sigterm_and_never_its_own_group(self):
        script = ("import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                  "print(1, flush=True)\ntime.sleep(60)\n")
        for options in (_platform.detached_popen_kwargs(), {}):     # {}: in the group of this test
            with self.subTest(options=options):
                proc = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, **options)
                self.addCleanup(proc.stdout.close)
                proc.stdout.readline()
                _platform.terminate_tree(proc, 0.2)
                self.assertEqual(proc.poll(), -signal.SIGKILL)

    def test_popen_arguments(self):
        with as_posix():
            self.assertEqual(_platform.detached_popen_kwargs(), {"start_new_session": True})
        with as_windows():
            self.assertEqual(_platform.detached_popen_kwargs(), {"creationflags": 0x08000200})
        done = subprocess.run([sys.executable, "-c", r"import sys; sys.stdout.buffer.write(b'\xe2\x94\x80\xff')"],
                              capture_output=True, **_platform.UTF8_SUBPROCESS)
        self.assertEqual(done.stdout, "─\ufffd")

    def test_windows_ends_the_tree_before_the_process(self):
        proc = mock.Mock(pid=77)
        proc.poll.side_effect = [None, None, None, 1]
        with as_windows(), mock.patch.object(_platform.subprocess, "run") as run, \
                mock.patch.dict(os.environ, SYSTEMROOT="D:\\Windows"):
            _platform.terminate_tree(proc, 0)
        self.assertEqual(run.call_args.args[0], ["D:\\Windows\\System32\\taskkill.exe", "/T", "/F", "/PID", "77"])
        proc.kill.assert_called_once_with()
        proc = mock.Mock(pid=77)
        proc.poll.return_value = 0
        with as_windows(), mock.patch.object(_platform.subprocess, "run") as run:
            _platform.terminate_tree(proc)
        run.assert_not_called()     # its number may belong to another process by now


class ProgramTest(FolderCase):
    """Which program is started: on Windows never one from the current directory."""

    def setUp(self):
        super().setUp()
        for folder in ("project", "tools", "Programs/Git/cmd"):
            os.makedirs(self.path(*folder.split("/")))
        for name in ("rex.exe", "git.exe", "taskkill.exe"):      # planted in the project
            self.write(os.path.join("project", name))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.path("project"))

    def test_windows_skips_the_current_directory(self):
        rex = self.write(os.path.join("tools", "rex.exe"))
        path = os.pathsep.join(["", ".", self.path("tools")])
        with as_windows():
            self.assertEqual(_platform.find_exe("rex", {"PATH": path}), rex)
            for empty in ({}, {"PATH": ""}, {"PATH": "." + os.pathsep}):
                self.assertIsNone(_platform.find_exe("rex", empty))
                self.assertIsNone(_platform.find_exe("git", empty))

    def test_git_in_its_usual_folder(self):
        git = self.write(os.path.join("Programs", "Git", "cmd", "git.exe"))
        env = {"PATH": self.path("tools"), "PROGRAMFILES": self.path("Programs")}
        with as_windows():
            self.assertEqual(_platform.find_exe("git", env), git)
            self.assertIsNone(_platform.find_exe("rex", env))
            on_path = self.write(os.path.join("tools", "git.exe"))
            self.assertEqual(_platform.find_exe("git", env), on_path)

    def test_programs_of_windows_itself(self):
        with as_windows():
            self.assertEqual(_platform.find_exe("taskkill", {"PATH": self.path("tools")}, system=True),
                             "C:\\Windows\\System32\\taskkill.exe")

    def test_start_arguments(self):
        rex = self.write(os.path.join("tools", "rex.exe"))
        with mock.patch.dict(os.environ, PATH=self.path("tools"), PROGRAMFILES=""), as_windows():
            self.assertEqual(_platform.program_argv(["rex", "ls"]), [rex, "ls"])
            self.assertEqual(_platform.program_argv(["C:\\x\\git.exe", "ls"]), ["C:\\x\\git.exe", "ls"])
            with self.assertRaises(FileNotFoundError):       # not the planted one either
                _platform.program_argv(["git", "status"])
        with as_posix():
            self.assertEqual(_platform.program_argv(["git", "status"]), ["git", "status"])

    def test_posix_asks_shutil_which(self):
        with as_posix(), mock.patch.object(_platform.shutil, "which", return_value="/x/rex") as which:
            self.assertEqual(_platform.find_exe("rex", {"PATH": "/x"}), "/x/rex")
        which.assert_called_once_with("rex", path="/x")


class ShellTest(FolderCase):
    def test_paths_in_a_command_line(self):
        with as_windows():
            for path, word in (("C:\\Users\\demo\\run-1\\handover.md", "C:/Users/demo/run-1/handover.md"),
                               ("C:\\Users\\Jörg\\PROGRA~1\\x.md", "C:/Users/Jörg/PROGRA~1/x.md"),
                               ("C:\\Users\\A B\\handover.md", '"C:/Users/A B/handover.md"'),
                               ("C:\\R&D (x)\\O'Brien.md", '"C:/R&D (x)/O\'Brien.md"'), ("ah01", "ah01")):
                self.assertEqual(_platform.shell_path(path), word)
                self.assertEqual(shlex.split(word), [path.replace("\\", "/")], "one word in Git Bash")
        with as_posix():
            for path in ("/Users/a b/handover.md", "/x/a\\b"):
                self.assertEqual(_platform.shell_path(path), path)
                self.assertEqual(_platform.shell_program(path), path)

    def test_keep_the_launcher_path_even_when_first_on_path(self):
        for folder in ("a b", "other"):
            os.mkdir(self.path(folder))
        own, other = (self.write(os.path.join(folder, "ah01-test.exe")) for folder in ("a b", "other"))
        with as_windows():
            with mock.patch.dict(os.environ, PATH=os.path.dirname(own)):
                self.assertEqual(_platform.shell_program(own), '"' + own.replace("\\", "/") + '"')
            with mock.patch.dict(os.environ, PATH=os.path.dirname(other) + os.pathsep + os.path.dirname(own)):
                self.assertEqual(_platform.shell_program(own), '"' + own.replace("\\", "/") + '"')
            with mock.patch.dict(os.environ, PATH=""):
                self.assertEqual(_platform.shell_program("C:\\bin\\ah01.exe"), "C:/bin/ah01.exe")


@unittest.skipUnless(POSIX, "the real calls run on Windows")
class Win32CallTest(unittest.TestCase):
    """Arguments and error codes of the Win32 calls, against a fake kernel32."""

    def setUp(self):
        self.api = mock.Mock()
        self.error = 0
        _platform._win32.cache_clear()
        self.addCleanup(_platform._win32.cache_clear)
        for patch in (as_windows(), mock.patch.object(ctypes, "WinDLL", lambda *_, **__: self.api, create=True),
                      mock.patch.object(ctypes, "get_last_error", lambda: self.error, create=True),
                      mock.patch.object(ctypes, "WinError", lambda code: OSError(code, "win"), create=True),
                      mock.patch.dict(sys.modules, msvcrt=mock.Mock(get_osfhandle=lambda fd: fd + 1000))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_lock_flags(self):
        for options, flags in (({}, 2), ({"blocking": False}, 3), ({"shared": True}, 0),
                               ({"shared": True, "blocking": False}, 1)):
            _platform.lock_fd(5, **options)
            handle, given, reserved, low, high, _ = self.api.LockFileEx.call_args.args
            self.assertEqual((handle, given, reserved, low, high), (1005, flags, 0, 1, 0))
        _platform.unlock_fd(5)
        self.assertEqual(self.api.UnlockFileEx.call_args.args[:4], (1005, 0, 1, 0))

    def test_the_locked_byte_is_far_behind_the_content(self):
        _, _, overlapped = _platform._win32()
        area = overlapped(Offset=_platform._LOCK_OFFSET)
        self.assertEqual((area.Offset, area.OffsetHigh, area.hEvent), (0x7FFF0000, 0, None))

    def test_lock_errors(self):
        self.api.LockFileEx.return_value = 0
        self.error = 33
        with self.assertRaises(BlockingIOError) as caught:
            _platform.lock_fd(5, blocking=False)
        self.assertEqual(caught.exception.errno, errno.EAGAIN)
        self.error = 6
        with self.assertRaises(OSError) as caught:
            _platform.lock_fd(5)
        self.assertNotIsInstance(caught.exception, BlockingIOError)

    def test_pid_alive(self):
        def exit_code(value):
            def call(handle, pointer):
                pointer._obj.value = value
                return 1
            return call

        with mock.patch.object(os, "kill", side_effect=AssertionError("signal 0 is Ctrl-C on Windows")):
            for value, expected in ((259, True), (0, False)):
                self.api.GetExitCodeProcess.side_effect = exit_code(value)
                self.assertIs(_platform.pid_alive(4711), expected)
            self.assertEqual(self.api.OpenProcess.call_args.args, (0x1000, False, 4711))
            self.assertEqual(self.api.CloseHandle.call_count, 2)
            self.api.OpenProcess.return_value = None
            for self.error, expected in ((5, True), (87, False)):
                self.assertIs(_platform.pid_alive(4711), expected)
            self.assertFalse(_platform.pid_alive(2 ** 40))


@unittest.skipUnless(_platform.IS_WINDOWS, "Windows only")
class RealWindowsTest(FolderCase):
    def test_a_junction_is_a_link(self):
        os.mkdir(self.path("real"))
        subprocess.run(["cmd", "/c", "mklink", "/J", self.path("junction"), self.path("real")], check=True,
                       capture_output=True)
        self.assertTrue(_platform.is_link(self.path("junction")))
        with self.assertRaises(OSError):
            _platform.open_dir(self.path("junction"))

    def test_stat_and_fstat_name_the_same_file(self):
        # progress._read_range compares the two.
        path = self.write("file")
        fd = os.open(path, os.O_RDONLY)
        try:
            self.assertEqual(_platform._ident(os.stat(path)), _platform._ident(os.fstat(fd)))
        finally:
            os.close(fd)

    def test_replacing_a_file_that_is_open_for_a_moment(self):
        target = self.write("file", "old")
        script = "import sys, time\nwith open(sys.argv[1]):\n    print(1, flush=True)\n    time.sleep(0.08)\n"
        reader = subprocess.Popen([sys.executable, "-c", script, target], stdout=subprocess.PIPE)
        with reader.stdout:
            reader.stdout.readline()
            _platform.replace_atomic(self.write("new", "new"), target)
        reader.wait()
        self.assertEqual(self.read("file"), "new")


@unittest.skipUnless(POSIX, "simulates Windows on POSIX")
class SimulatedWindowsTest(FolderCase):
    def simulate(self, code, *args):
        env = dict(os.environ, PYTHONPATH=SRC, PYTHONDONTWRITEBYTECODE="1", AH01_LANG="en",
                   USERPROFILE=self.path("home"), AH01_STATE_DIR=self.path("state"), AH01_CONFIG=self.path("config.toml"))
        for name in list(env):
            if name.startswith("REX_") or name in ("HOME", "BUS_DIR", "AH01_WORKER", "AH01_DRY_RUN", "AH01_ISOLATED",
                                                   "AH01_WORK_ROOT", "AH01_BOARD_FILE", "AH01_NO_MEMORY"):
                del env[name]
        os.makedirs(self.path("home"), exist_ok=True)
        done = subprocess.run([sys.executable, "-B", "-c", SIMULATED_WINDOWS + code, *args], env=env, cwd=self.tmp,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=60, **_platform.UTF8_SUBPROCESS)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def test_every_ported_module_can_be_imported(self):
        for name in ("_platform", "runs", "events", "protocol", "config", "progress", "pi_agent", "memory_store",
                     "memory_legacy", "memory", "board", "gallery", "updater", "agents", "core", "host_rex",
                     "worktree", "cards", "cli", "park"):
            with self.subTest(module=name):
                self.simulate(f"import ah01.{name}\n")

    def test_a_run_from_start_to_archive(self):
        self.simulate(r"""
import threading, time
from ah01 import config, events, protocol, runs
state = runs.state_dir()
run_id, bus = runs.create_run(state, "demo")
root = os.path.abspath("project")
os.makedirs(os.path.join(root, ".git"))
name, slug, found = runs.project(root)
runs.write_manifest(bus, runs.new_manifest(run_id, name, slug, root, {}, root, "claude", time.time()))
runs.write_atomic(os.path.join(bus, "brief.md"), "# Shop\n\ntext\n")
assert runs.record_activity(bus) and runs.record_activity(bus, time.time() + 9)
assert os.path.isdir(runs.private_runtime_dir(bus, "pi"))
with runs.locked_run(bus) as held:
    assert held and os.path.isfile(os.path.join(bus, runs.RUN_LOCK))
    with runs.locked_run(bus, timeout=0.05) as second:
        assert second is False
assert runs.update_manifest(bus, topic="x")["topic"] == "x"
assert runs.write_binding(state, "window:1", run_id, bus) and runs.read_binding(state, "window:1")["bus_dir"] == bus

question = events.append_event(bus, "ask", actor="w", data={"text": "?"})
events.append_answer(bus, question["id"], "yes")
threads = [threading.Thread(target=events.append_event, args=(bus, "decision")) for _ in range(8)]
[thread.start() for thread in threads], [thread.join() for thread in threads]
assert [event["seq"] for event in events.read_events(bus)] == list(range(1, 11))
report = os.path.join(bus, "result-w.md")
runs.write_atomic(report, protocol.format_report("done", summary="ok"))
assert protocol.read_report(report)["header"]["summary"] == "ok"

assert runs.symlink_on_path(bus) is None and runs.pid_alive(os.getpid())
assert runs.legacy_work_dir(bus) is None
assert [item[0] for item in runs.all_runs(state)] == [bus]
result = runs.archive(bus, state)
assert result["status"] == "archived" and result["brief_template"], result
assert sorted(os.listdir(bus)) == [".session.json", "brief.md", "events.jsonl", "result-w.md"], os.listdir(bus)
assert [os.path.basename(item["to"]) for item in result["moved"]] == [".runtime"], result["moved"]
assert runs.template_for(state, slug, root)["text"] == "# Shop\n\ntext\n"
assert runs.refresh_project_links(state, bus) is True and not os.path.exists(runs.projects_dir(state))
""")

    def test_memory_and_config(self):
        self.simulate(r"""
from ah01 import config, memory_legacy, memory_store as store
home = os.environ["USERPROFILE"]
assert config.memory_vault_path(env={"AH01_MEMORY_VAULT": "~\\wiki", "USERPROFILE": "/h"}) == "/h\\wiki"
assert config.clean_memory_vault("~\\wiki") == "~\\wiki"
config._replace("c.toml", b"a = 1\n", 0o600), config._replace("c.toml", b"a = 2\n", 0o600)
assert open("c.toml", "rb").read() == b"a = 2\n"

vault = store.vault_path("~/wiki")
assert vault == os.path.join(home, "wiki")
assert store.init_vault(vault)["language"] == "en"
page = '---\ntype: idea\nsummary: "Compare two routes on foot to see which one is quieter by day."\n' \
       'status: draft\nupdated: 2026-01-01\n---\n# Quiet routes\n\n' + "Walk both routes and listen. " * 8 + "\n"
with store.opened(vault, write=True) as wiki:
    first = wiki.save("Quiet routes", page)
with store.opened(vault, write=True) as wiki:
    wiki.save("Quiet routes", page.replace("listen", "count cars"), base=first["revision"])
    try:
        wiki.save("quiet ROUTES", page)
        raise AssertionError("the name exists")
    except store.Conflict:
        pass
with store.opened(vault, write=True) as wiki:
    wiki.move("Quiet routes", "Calm routes")
with store.opened(vault) as wiki:
    assert list(wiki.files) == ["Ideas/Calm routes.md"] and wiki.state == "current", wiki.files
    assert "count cars" in wiki.files["Ideas/Calm routes.md"]
assert memory_legacy.detect(vault) is False
with contextlib.ExitStack() as stack:
    assert memory_legacy._directory(stack, os.path.join(home, "new", "stage"), create=True).path
""")

    def test_board_and_gallery(self):
        done = self.simulate(r"""
from ah01 import _win_console, board, gallery, updater


class Console(_win_console.ConsoleSession):    # somebody presses q
    def __init__(self):
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def resume(self):
        pass

    suspend = resume

    def read_bytes(self, timeout_s):
        return b"q", False


_win_console.ConsoleSession = Console
assert board.main(["add", "First item"]) == 0
assert board.main(["check", "First"]) == 0
assert board.main(["list"]) == 0
assert board.main([]) == 0
assert board.main(["--open-pane"]) == 1        # not in a Rex window
image = os.path.abspath("a.png")
open(image, "wb").write(b"x")
assert gallery.main("--show", [image]) == 0
assert gallery.main("--gallery", ["list"]) == 0
assert gallery.main("--gallery", []) == 2      # not in a terminal
assert gallery.main("--gallery", ["--open-pane"]) == 2
assert [argv[0] for argv in gallery.conversion_commands("a.jpg", "b.png", False)] == ["magick", "ffmpeg"]
assert updater.maybe_auto_update("claude") == "off"
updater.write_entry("claude", {"last_outcome": "updated"})
assert updater.read_state()["claude"]["last_outcome"] == "updated"
""")
        self.assertIn("\x1b[?1049h", done.stdout)
        self.assertIn("\x1b[?1049l", done.stdout)
        self.assertEqual(done.stderr.count("No active Rex window"), 2, done.stderr)
        self.assertIn("Open the gallery in a terminal.", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
