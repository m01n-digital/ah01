"""Shared test scaffolding. Every test runs in a private directory in the system temp folder with a minimal, clean
environment: no real home directory, no real config, no Rex session, no agent CLI.

Nothing in the test suite may start the real `rex`. Host calls go through the injected `run`
callable of RexHost (see FakeRex).
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

# Compiled files record the absolute path of the checkout. The suite leaves none behind: not for the
# modules it imports from here on, and not for the `python -m ah01` processes it starts (clean_env).
# Run it with PYTHONDONTWRITEBYTECODE=1 to cover the test modules themselves as well.
sys.dont_write_bytecode = True

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(REPO, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from ah01 import _platform

GIT = shutil.which("git.exe") if sys.platform == "win32" else None
TMP_ROOT = tempfile.gettempdir()
TMP_PREFIX = "ah01-public-test-"


def worker_grid(count, board=True):
    """Expected pane rectangles for zero to eight workers, in units of window width and height."""
    rects = {"c": dict(x=0, y=0, w=0.65 if board or count else 1, h=1)}
    top = 0.25 if board else 0
    if board:
        rects["b"] = dict(x=0.65, y=0, w=0.35, h=top if count else 1)
    rows = min(count, 3)
    for i in range(rows):
        height = (1 - top) / rows
        y = top + i * height
        width = 0.175 if count >= i + 4 else 0.35
        rects[f"w{i + 1}"] = dict(x=0.65, y=y, w=width, h=height)
        if count >= i + 4:
            rects[f"w{i + 4}"] = dict(x=0.825, y=y, w=width, h=height)
    for n, anchor in ((7, "w3"), (8, "w6")):
        if count >= n:
            cell = rects[anchor]
            cell["h"] /= 2
            rects[f"w{n}"] = dict(cell, y=cell["y"] + cell["h"])
    return rects


class IsolatedCase(unittest.TestCase):
    """Replaces os.environ by a minimal one that points every ah01 location into self.tmp.

    self.home, self.state, self.config_file and self.bin are ready to use. self.bin is first on PATH,
    fake_bin() puts executables there."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix=TMP_PREFIX, dir=TMP_ROOT)
        self.home = os.path.join(self.tmp, "home")
        self.bin = os.path.join(self.tmp, "bin")
        self.state = os.path.join(self.tmp, "state", "ah01")
        self.config_file = os.path.join(self.tmp, "config", "ah01", "config.toml")
        for folder in (self.home, self.bin):
            os.makedirs(folder)
        self._saved_env = dict(os.environ)
        os.environ.clear()
        os.environ.update(self.clean_env())
        self._saved_cwd = os.getcwd()
        self._reset_caches()

    def tearDown(self):
        os.chdir(self._saved_cwd)
        os.environ.clear()
        os.environ.update(self._saved_env)
        self._reset_caches()
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _reset_caches():
        from ah01 import config, i18n
        config._cache.clear()
        i18n.set_language(None)

    def clean_env(self, **extra):
        """A minimal environment for this test directory. Also the env to pass to subprocesses."""
        env = {
            "HOME": self.home,
            "PATH": os.pathsep.join([self.bin, "/usr/bin", "/bin"]),
            "LANG": "en_US.UTF-8",
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"),
            "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
            "AH01_STATE_DIR": self.state,
            "AH01_CONFIG": self.config_file,
            "AH01_WORK_ROOT": os.path.join(self.tmp, "work"),
            "AH01_LANG": "en",
            # Explicit client directories: with CLAUDE_CONFIG_DIR set, the quota code never asks the
            # system keychain for a login, so no test can reach a real account or the network.
            "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude"),
            "CODEX_HOME": os.path.join(self.home, ".codex"),
            "PYTHONPATH": SRC,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        if _platform.IS_WINDOWS:
            # setUp clears os.environ before calling us. Keep the system variables, never the real PATH.
            for key in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP"):
                if key in self._saved_env:
                    env[key] = self._saved_env[key]
            # Agent discovery also searches AppData, even if PATH contains no client.
            env.update(USERPROFILE=self.home, PYTHONUTF8="1", PATH=self.bin,
                       LOCALAPPDATA=os.path.join(self.home, "AppData", "Local"),
                       APPDATA=os.path.join(self.home, "AppData", "Roaming"))
            if GIT:
                env["PATH"] += os.pathsep + os.path.dirname(GIT)
            if env.get("SYSTEMROOT"):
                env["PATH"] += os.pathsep + os.path.join(env["SYSTEMROOT"], "System32")
        env.update(extra)
        return env

    def fake_bin(self, name, script="#!/bin/sh\nexit 0\n"):
        """Creates an executable in self.bin (first on PATH) and returns its path."""
        path = os.path.join(self.bin, name)
        if _platform.IS_WINDOWS:
            if not path.lower().endswith(".cmd"):
                path += ".cmd"
            if script == "#!/bin/sh\nexit 0\n":
                script = "@echo off\nexit /b 0\n"
            with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(script.replace("\r\n", "\n"))
            return path
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(script)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def cli(self, *args, env=None, stdin=None, cwd=None):
        """Runs `python -m ah01 <args>` in the clean environment. Returns CompletedProcess."""
        return subprocess.run([sys.executable, "-m", "ah01", *args], capture_output=True, **_platform.UTF8_SUBPROCESS,
                              env=self.clean_env(**(env or {})), input=stdin, cwd=cwd or self.tmp, timeout=60)


class Completed:
    """Minimal stand-in for subprocess.CompletedProcess."""

    def __init__(self, stdout="", returncode=0, stderr=""):
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr


class FakeRex:
    """A `run` callable for RexHost that answers Rex CLI calls from a table and records every call.

    answers maps a tuple of leading argv words (after "rex", options like -s/-b and their values are
    part of argv as sent) to a response: a dict or list (returned as JSON), a string, an Exception
    (raised), or a callable(argv) returning one of those. The longest matching key wins. Unknown calls
    fail the test with an AssertionError, so no test can reach a real Rex by accident."""

    def __init__(self, answers=None):
        self.answers = dict(answers or {})
        self.calls = []

    def __call__(self, argv, **kwargs):
        argv = list(argv)
        self.calls.append(argv)
        if argv[0] != "rex":
            return self.other(argv, **kwargs)
        words = [a for a in argv[1:]]
        best = None
        for key in self.answers:
            if self._matches(key, words) and (best is None or len(key) > len(best)):
                best = key
        if best is None:
            raise AssertionError(f"unexpected rex call: {argv}")
        answer = self.answers[best]
        if callable(answer):
            answer = answer(argv)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Completed):
            return answer
        if isinstance(answer, (dict, list)):
            return Completed(json.dumps(answer))
        return Completed(str(answer))

    @staticmethod
    def _matches(key, words):
        """All words of the key appear in argv in this order (not necessarily adjacent)."""
        position = 0
        for word in key:
            try:
                position = words.index(word, position) + 1
            except ValueError:
                return False
        return True

    def other(self, argv, **kwargs):
        """Non-rex commands (ps, lsof): empty success by default. Override per test if needed."""
        return Completed("")

    def sent(self, *words):
        """All recorded rex calls that contain the given words in order."""
        return [argv for argv in self.calls if argv[0] == "rex" and self._matches(words, argv[1:])]
