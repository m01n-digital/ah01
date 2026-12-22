"""install.ps1: which existing `ah01` it may replace on Windows, and what it installs.

The checks of the text run everywhere. The script itself runs for real where a PowerShell is installed:
Windows PowerShell 5.1 and PowerShell 7 on Windows, pwsh elsewhere (with OS=Windows_NT and the Windows
folder layout, which shows the decisions of the script but not the behaviour of Windows itself). It gets a
private profile and a PATH with nothing but stand-ins for uv, pipx and Python. Nothing is downloaded.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import unittest
import venv

from tests.helpers import REPO, SRC, IsolatedCase

WINDOWS = sys.platform == "win32"
SCRIPT = os.path.join(REPO, "install.ps1")
# What uv and pip write is a small program with this script at its end. The tests need only its bytes.
LAUNCHER = b"MZ launcher\n#!python.exe\nimport sys\nfrom ah01.cli import main\nsys.exit(main())\n"
RECORD_PATH = "../../Scripts/ah01.exe"


def find_shells():
    """Every PowerShell on this machine, Windows PowerShell 5.1 first."""
    found = []
    if WINDOWS:
        found.append(os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "WindowsPowerShell",
                                  "v1.0", "powershell.exe"))
    found.append(shutil.which("pwsh"))
    return [path for path in found if path and os.path.isfile(path)]


SHELLS = find_shells()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def read(path):
    with open(path, "rb") as handle:
        return handle.read()


def record_line(data, path=RECORD_PATH):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
    return f"{path},sha256={digest},{len(data)}\n"


def build_environment(env, launcher=LAUNCHER, dist="ah01", script="ah01 = ah01.cli:main", record=None):
    """A Python environment as uv tool, pipx or pip leave it on Windows. Returns its Scripts\\ah01.exe."""
    if not os.path.exists(os.path.join(env, "pyvenv.cfg")):
        write(os.path.join(env, "pyvenv.cfg"), "home = C:\\Python312\n")
    info = os.path.join(env, "Lib", "site-packages", f"{dist}-0.1.0.dist-info")
    write(os.path.join(info, "METADATA"), f"Metadata-Version: 2.4\nName: {dist}\nVersion: 0.1.0\n")
    write(os.path.join(info, "entry_points.txt"), f"[console_scripts]\n{script}\n")
    write(os.path.join(info, "RECORD"), (record_line(launcher) if record is None else record)
          + f"{dist}-0.1.0.dist-info/RECORD,,\n")
    return write(os.path.join(env, "Scripts", "ah01.exe"), launcher)


def program(folder, name, *arguments):
    """An executable <folder>/<name> that calls fake_program(*arguments, <its own arguments>)."""
    code = f"import sys; sys.path[:0] = {[REPO, SRC]!r}; from tests.test_install_ps1 import fake_program; " \
           f"sys.exit(fake_program({', '.join(map(repr, arguments))}, *sys.argv[1:]))"
    helper = write(os.path.join(folder, name + "-fake.py"), code + "\n")
    if WINDOWS:
        return write(os.path.join(folder, name + ".cmd"), f'@"{sys.executable}" -B "{helper}" %*\r\n')
    path = write(os.path.join(folder, name + ".exe"), f'#!/bin/sh\nexec "{sys.executable}" -B "{helper}" "$@"\n')
    os.chmod(path, 0o755)
    return path


def fake_program(kind, *args):
    """The stand-ins. They log every call that changes something and do what the original does with files."""
    args = list(args)

    def answer(text):
        sys.stdout.buffer.write(text.encode("utf-8") + b"\n")
        return 0

    def log():
        with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps([kind] + args) + "\n")
        print(f"{kind}: working", file=sys.stderr)  # like uv, which reports on stderr
        return int(os.environ.get("FAKE_EXIT", "0"))

    if kind == "uv" and args[:2] == ["tool", "dir"]:
        return answer(os.environ["FAKE_UV_BIN" if args[2:] == ["--bin"] else "FAKE_UV_TOOLS"])
    if kind == "pipx" and args[:2] == ["environment", "--value"]:
        return answer(os.environ["FAKE_" + args[2]])
    if kind == "python" and args[0] == "-c":
        return subprocess.call([sys.executable, *args]) if "FAKE_OLD_PYTHON" not in os.environ else answer("False")
    code = log()
    if code:
        return code
    if kind in ("uv", "pipx"):
        tools, target = (("FAKE_UV_TOOLS", "FAKE_UV_BIN") if kind == "uv"
                         else ("FAKE_PIPX_LOCAL_VENVS", "FAKE_PIPX_BIN_DIR"))
        launcher = build_environment(os.path.join(os.environ[tools], "ah01"))
        os.makedirs(os.environ[target], exist_ok=True)
        # Like fs::copy in uv: an existing file is overwritten, a link is followed.
        shutil.copyfile(launcher, os.path.join(os.environ[target], "ah01.exe"))
    elif kind == "python" and "FAKE_STORE_PYTHON" not in os.environ:  # -m venv DIR
        folder = args[2]
        if WINDOWS:
            venv.create(folder, with_pip=False)
            write(os.path.join(folder, "Lib", "site-packages", "pip", "__main__.py"),
                  f"import sys; sys.path[:0] = {[REPO, SRC]!r}\nfrom tests.test_install_ps1 import fake_program\n"
                  "sys.exit(fake_program('venv-python', '-m', 'pip', *sys.argv[1:]))\n")
        else:
            write(os.path.join(folder, "pyvenv.cfg"), "home = /usr/bin\n")
            program(os.path.join(folder, "Scripts"), "python", "venv-python")
    elif kind == "venv-python":  # -m pip install ...
        build_environment(os.environ["AH01_VENV"], record="" if "FAKE_NO_RECORD" in os.environ else None)
    return 0


class ScriptTextTest(unittest.TestCase):
    """What can be said about install.ps1 without a PowerShell."""

    def setUp(self):
        self.data = read(SCRIPT)
        self.text = self.data.decode("ascii", "replace").replace("\r\n", "\n")
        # Without strings and comments: only what PowerShell takes as code.
        self.code = re.sub(r"'[^'\n]*'|\"[^\"\n]*\"|#[^\n]*",
                           lambda match: "" if match.group()[0] == "#" else "''", self.text)

    def test_plain_ascii_without_a_bom(self):
        # Windows PowerShell 5.1 reads a file without a BOM in the ANSI code page of the system.
        self.assertEqual([hex(byte) for byte in self.data if byte > 126], [])
        self.assertTrue(self.data.startswith(b"# Installs ah01"))

    def test_no_syntax_that_needs_powershell_7(self):
        for operator in ("??", "&&", "||", "?.", "?["):
            self.assertNotIn(operator, self.code)
        self.assertNotRegex(self.code, r"\s\?\s[^{\n]*\s:\s", "ternary operator")
        self.assertNotRegex(self.code, r"(?i)-Parallel\b|\$Is(Windows|MacOS|Linux)\b|\bclean\s*\{")

    def test_strict_mode_and_documented_options(self):
        self.assertIn("Set-StrictMode -Version Latest", self.code)
        self.assertIn("$ErrorActionPreference = 'Stop'", self.text)
        self.assertIn("param([switch]$Editable, [switch]$Force, [switch]$Help)", self.code)
        header = self.text[:self.text.index("\nparam(")]
        for word in ("-Editable", "-Force", "-Help", "AH01_VENV", "AH01_BIN", "ah01 --init", "ah01 --doctor"):
            self.assertIn(word, header)

    def test_programs_are_only_started_in_the_two_functions_for_uv_pipx_and_python(self):
        self.assertEqual(re.findall(r"&\s*[^\s&]+", self.code), ["& $Program", "& $Program"])
        self.assertNotRegex(self.code, r"(?i)Invoke-Expression|\biex\b|Start-Process|Invoke-Item|Diagnostics\.Process")
        started = set(re.findall(r"(?:Read|Invoke)-Tool (\$\w+)", self.code))
        self.assertEqual(started, {"$uv", "$pipx", "$python", "$program", "$venvPython"})


@unittest.skipUnless(SHELLS, "no PowerShell on this machine")
class ParserTest(unittest.TestCase):
    def test_every_powershell_here_parses_the_script(self):
        command = ("$tokens = $null; $errors = $null; "
                   "[void][System.Management.Automation.Language.Parser]::ParseFile("
                   f"'{SCRIPT.replace(chr(39), chr(39) * 2)}', [ref]$tokens, [ref]$errors); "
                   "$errors | ForEach-Object { $_.ToString() }; 'errors: ' + @($errors).Count")
        for shell in SHELLS:
            result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", command],
                                    capture_output=True, text=True, errors="replace", timeout=120)
            self.assertEqual(result.stdout.strip(), "errors: 0", f"{shell}: {result.stderr}")


@unittest.skipUnless(SHELLS, "no PowerShell on this machine")
class InstallPs1Case(IsolatedCase):
    shell = SHELLS[0] if SHELLS else None

    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.tmp, "calls.log")
        self.marker = os.path.join(self.tmp, "foreign-was-run")
        self.user_bin = os.path.join(self.home, ".local", "bin")
        self.uv_tools = os.path.join(self.tmp, "roaming", "uv", "tools")
        self.pipx_venvs = os.path.join(self.tmp, "local", "pipx", "pipx", "venvs")
        self.venv = os.path.join(self.tmp, "local", "ah01", "venv")
        for name in ("roaming", "local"):
            os.makedirs(os.path.join(self.tmp, name))

    def install(self, *args, path=None, cwd=None, shell=None, command=None, **env):
        """Runs install.ps1. PATH holds self.bin (and System32), so no uv, pipx or ah01 of this machine counts."""
        folders = list(path or [self.bin])
        if WINDOWS:
            folders.append(os.path.join(os.environ["SYSTEMROOT"], "System32"))
        full = self.clean_env(
            OS="Windows_NT", USERPROFILE=self.home, PATH=os.pathsep.join(folders),
            APPDATA=os.path.join(self.tmp, "roaming"), LOCALAPPDATA=os.path.join(self.tmp, "local"),
            FAKE_LOG=self.log, FAKE_UV_BIN=self.user_bin, FAKE_UV_TOOLS=self.uv_tools,
            FAKE_PIPX_LOCAL_VENVS=self.pipx_venvs, FAKE_PIPX_BIN_DIR=self.user_bin, AH01_VENV=self.venv,
            POWERSHELL_TELEMETRY_OPTOUT="1", POWERSHELL_UPDATECHECK="Off")
        full.update(env)
        start = [shell or self.shell, "-NoProfile", "-NonInteractive"]
        if WINDOWS:
            start += ["-ExecutionPolicy", "Bypass"]
        start += ["-Command", command] if command else ["-File", SCRIPT, *args]
        return subprocess.run(start, capture_output=True, text=True, errors="replace", env=full,
                              cwd=cwd or self.tmp, timeout=120)

    def calls(self):
        try:
            with open(self.log, encoding="utf-8") as handle:
                return [json.loads(line) for line in handle]
        except FileNotFoundError:
            return []

    def foreign(self, path):
        """Somebody else's program. It leaves a marker if it is ever started."""
        if path.endswith((".cmd", ".bat")):
            write(path, f'@echo ah01 7.0 (local tool)\r\n@echo run > "{self.marker}"\r\n')
        else:
            write(path, f'#!/bin/sh\necho "ah01 7.0 (local tool)"\necho run > "{self.marker}"\n')
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        return path

    def link(self, target, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            os.symlink(target, path)
        except OSError as exc:  # Windows without developer mode
            self.skipTest(f"no symbolic links: {exc}")
        return path

    def assert_refused(self, result, path, text="already exists and is not an earlier installation"):
        before = read(path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        flat = " ".join(result.stderr.split())
        self.assertIn(text, flat)
        self.assertIn(os.path.basename(path), flat)
        self.assertIn("It was left untouched.", flat)
        self.assertEqual(self.calls(), [], "nothing was installed")
        self.assertEqual(read(path), before)
        self.assertFalse(os.path.exists(self.marker), "a foreign program was started")


class WithUvTest(InstallPs1Case):
    def setUp(self):
        super().setUp()
        program(self.bin, "uv", "uv")
        self.target = os.path.join(self.user_bin, "ah01.exe")
        self.environment = os.path.join(self.uv_tools, "ah01")

    def installed(self):
        """An earlier uv installation: the environment and, as uv does it on Windows, a copy of its launcher."""
        write(self.target, read(build_environment(self.environment)))

    def test_fresh_install_and_reinstall(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [["uv", "tool", "install", REPO]])
        self.assertIn(f"Note: {self.user_bin} is not on your PATH.", result.stdout)
        self.assertIn("Next steps: ah01 --init   then   ah01 --doctor", result.stdout)
        # The copy in the bin folder is recognised as our own, also when it is found on PATH.
        result = self.install("-Editable", path=[self.bin, self.user_bin])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[1:], [["uv", "tool", "install", "--force", "--reinstall", "--editable", REPO]])
        self.assertNotIn("Note:", result.stdout)

    def test_foreign_commands_are_refused_and_never_started(self):
        for number, name in enumerate(("ah01.exe", "ah01.cmd", "ah01.bat", "ah01.ps1")):
            for where in ("path", "target"):
                with self.subTest(name=name, where=where):
                    # The target folder is not on PATH here.
                    folder = os.path.join(self.tmp, f"other{number}") if where == "path" else self.user_bin
                    path = self.foreign(os.path.join(folder, name))
                    content = read(path)
                    result = self.install(path=[self.bin, folder] if where == "path" else None)
                    self.assert_refused(result, path)
                    self.assertEqual(read(path), content)
                    os.unlink(path)

    def test_foreign_command_behind_an_own_one_on_path_is_found(self):
        self.installed()
        path = self.foreign(os.path.join(self.tmp, "later", "ah01.cmd"))
        self.assert_refused(self.install(path=[self.bin, self.user_bin, os.path.dirname(path)]), path)

    def test_force_installs_over_a_foreign_command(self):
        self.foreign(self.target)
        result = self.install("-Force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [["uv", "tool", "install", "--force", "--reinstall", REPO]])
        self.assertEqual(read(self.target), LAUNCHER)
        self.assertFalse(os.path.exists(self.marker))

    def test_force_names_a_foreign_command_that_still_comes_first(self):
        first = self.foreign(os.path.join(self.tmp, "first", "ah01.cmd"))
        result = self.install("-Force", path=[self.bin, os.path.dirname(first), self.user_bin])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("comes first on your PATH and hides", result.stdout)
        self.assertFalse(os.path.exists(self.marker))

    def test_exchanged_copy_and_exchanged_launcher_are_refused_without_force(self):
        for path in (self.target, os.path.join(self.environment, "Scripts", "ah01.exe")):
            with self.subTest(path=path):
                self.installed()
                write(path, LAUNCHER + b"print('local patch')\n")
                self.assert_refused(self.install(), path, "belongs to an earlier installation of this package, "
                                                          "but its launcher file")
        self.assertEqual(self.install("-Force").returncode, 0)
        self.assertEqual(read(path), LAUNCHER)

    def test_launcher_that_the_record_does_not_confirm_is_refused(self):
        swapped = record_line(LAUNCHER).swapcase()  # another SHA-256: base64 is case-sensitive
        swapped = RECORD_PATH + ",sha256=" + swapped.split("=")[1]
        for record in ("", "ah01/cli.py,sha256=" + "A" * 43 + ",10\n", swapped):
            with self.subTest(record=record):
                self.installed()
                build_environment(self.environment, record=record)
                self.assert_refused(self.install(), self.target, "but its launcher file")

    def test_both_spellings_of_the_path_in_the_record(self):
        for path in ("..\\..\\Scripts\\ah01.exe", "../../../Scripts/ah01.exe"):
            self.installed()
            build_environment(self.environment, record=record_line(LAUNCHER, path))
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_environment_of_another_package_is_not_ours(self):
        for change in ({"dist": "ah01-tools"}, {"script": "ah01 = something.else:run"}):
            with self.subTest(**change):
                shutil.rmtree(self.environment, ignore_errors=True)
                write(self.target, read(build_environment(self.environment, **change)))
                self.assert_refused(self.install(), self.target)

    def test_launcher_without_pyvenv_cfg_is_not_ours(self):
        self.installed()
        os.unlink(os.path.join(self.environment, "pyvenv.cfg"))
        self.assert_refused(self.install(), self.target)

    def test_launcher_inside_its_own_environment_on_path_is_ours(self):
        launcher = build_environment(os.path.join(self.tmp, "dev [env]"))  # brackets are wildcards in PowerShell
        result = self.install(path=[self.bin, os.path.dirname(launcher)])
        self.assertEqual(result.returncode, 0, result.stderr)
        write(launcher, b"MZ something else")
        os.unlink(self.log)
        self.assert_refused(self.install(path=[self.bin, os.path.dirname(launcher)]), launcher, "but its launcher file")

    def test_earlier_installation_with_pipx_or_venv_is_recognised(self):
        for environment in (os.path.join(self.pipx_venvs, "ah01"), self.venv):
            with self.subTest(environment=environment):
                write(self.target, read(build_environment(environment)))
                result = self.install()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--force", self.calls()[-1])
                shutil.rmtree(environment)
                shutil.rmtree(self.environment)

    def test_own_link_is_replaced_without_writing_through_it(self):
        launcher = build_environment(os.path.join(self.pipx_venvs, "ah01"), launcher=LAUNCHER + b"older")
        self.link(launcher, self.target)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(os.path.islink(self.target))
        self.assertEqual(read(self.target), LAUNCHER)
        self.assertEqual(read(launcher), LAUNCHER + b"older", "the file behind the link is untouched")

    def test_foreign_and_dangling_links(self):
        path = self.foreign(os.path.join(self.tmp, "tools", "ah01.exe"))
        content = read(path)
        self.link(path, self.target)
        self.assert_refused(self.install(), self.target)
        self.assertEqual(self.install("-Force").returncode, 0)
        self.assertEqual(read(path), content, "-Force replaces the link, not the file behind it")
        os.unlink(self.log)
        os.unlink(self.target)
        self.link(os.path.join(self.tmp, "gone", "Scripts", "ah01.exe"), self.target)
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_current_directory_and_relative_path_entries_do_not_count(self):
        folder = os.path.join(self.tmp, "downloads")
        self.foreign(os.path.join(folder, "ah01.exe"))
        self.foreign(os.path.join(folder, "uv.cmd" if WINDOWS else "uv.exe"))
        result = self.install(path=["", ".", self.bin], cwd=folder)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [["uv", "tool", "install", REPO]])
        self.assertFalse(os.path.exists(self.marker), "a program from the current directory was started")

    def test_folder_with_an_umlaut(self):
        folder = os.path.join(self.tmp, "J\u00f6rg", "bin")
        self.foreign(os.path.join(folder, "ah01.exe"))  # only found if the answer of uv is read as UTF-8
        self.assertEqual(self.install(FAKE_UV_BIN=folder).returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_failure_of_uv_is_reported(self):
        result = self.install(FAKE_EXIT="3")
        self.assertEqual(result.returncode, 1)
        self.assertIn("uv tool install failed (exit code 3)", result.stderr)
        self.assertNotIn("Next steps", result.stdout)

    def test_redirected_error_output_does_not_stop_the_installation(self):
        # In Windows PowerShell 5.1 every line on stderr becomes an error record here.
        quoted = SCRIPT.replace("'", "''")
        result = self.install(command=f"& '{quoted}' 2>&1 | Out-String; exit $LASTEXITCODE")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Next steps", result.stdout)
        self.assertEqual(read(self.target), LAUNCHER)

    def test_options(self):
        for option in ("-Yes", "--yes", "extra"):
            result = self.install(option)
            self.assertEqual(result.returncode, 2, option)
            self.assertIn(f"unknown option {option}", result.stderr)
        result = self.install("-Help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("-Editable", result.stdout)
        self.assertEqual(self.calls(), [])

    def test_other_systems_are_sent_to_install_sh(self):
        result = self.install(OS="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Use ./install.sh here", result.stderr)

    @unittest.skipUnless(WINDOWS, "only Windows locks files that are open")
    def test_command_in_use_stops_the_installation_before_it_starts(self):
        self.installed()
        with open(self.target, "rb"):
            result = self.install()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("cannot be replaced", result.stderr)
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(len(SHELLS) > 1, "only one PowerShell on this machine")
    def test_the_other_powershell_decides_the_same(self):
        self.assertEqual(self.install(shell=SHELLS[1]).returncode, 0)
        self.assertEqual(self.install(shell=SHELLS[1]).returncode, 0)
        self.foreign(self.target)
        self.assertEqual(self.install(shell=SHELLS[1]).returncode, 1)
        self.assertEqual(len(self.calls()), 2)


class WithPipxTest(InstallPs1Case):
    def test_fresh_install_reinstall_and_foreign_command(self):
        program(self.bin, "pipx", "pipx")
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.install("-Editable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [["pipx", "install", REPO], ["pipx", "install", "--force", "--editable", REPO]])
        os.unlink(self.log)
        path = self.foreign(os.path.join(self.user_bin, "ah01.cmd"))
        self.assert_refused(self.install(), path)


class VenvFallbackTest(InstallPs1Case):
    """No uv and no pipx on PATH: a private venv plus a copy of its launcher in AH01_BIN."""

    def setUp(self):
        super().setUp()
        program(self.bin, "python", "python")
        self.target_dir = os.path.join(self.tmp, "userbin")  # deliberately not on PATH
        self.target = os.path.join(self.target_dir, "ah01.exe")
        self.pip = ["venv-python", "-m", "pip", "install", "--quiet", "--upgrade", "--no-deps"]

    def install(self, *args, **env):
        return super().install(*args, **{"AH01_BIN": self.target_dir, **env})

    def test_fresh_install_and_reinstall(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [["python", "-m", "venv", self.venv], self.pip + [REPO]])
        self.assertEqual(read(self.target), LAUNCHER)
        self.assertEqual(os.listdir(self.target_dir), ["ah01.exe"])
        self.assertIn(f"Note: {self.target_dir} is not on your PATH.", result.stdout)
        result = self.install("-Editable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls()[-1], self.pip + ["--editable", REPO])

    def test_foreign_file_at_the_target_is_refused_before_anything_is_created(self):
        self.foreign(self.target)
        self.assert_refused(self.install(), self.target)
        self.assertFalse(os.path.exists(self.venv), "no venv is created for a refused installation")
        self.assertEqual(self.install("-Force").returncode, 0)
        self.assertEqual(read(self.target), LAUNCHER)

    def test_exchanged_launcher_in_the_venv_is_refused(self):
        self.assertEqual(self.install().returncode, 0)
        os.unlink(self.log)
        launcher = self.foreign(os.path.join(self.venv, "Scripts", "ah01.exe"))
        self.assert_refused(self.install(), launcher, "but its launcher file")
        self.assertEqual(self.install("-Force").returncode, 0)
        self.assertEqual(read(launcher), LAUNCHER)

    def test_directory_at_the_target_stops_the_installation_even_with_force(self):
        os.makedirs(self.target)
        result = self.install("-Force")
        self.assertEqual(result.returncode, 1)
        self.assertIn("is a directory", result.stderr)
        self.assertEqual(os.listdir(self.target), [])
        self.assertEqual(self.calls(), [])

    def test_launcher_without_a_matching_record_is_not_copied(self):
        result = self.install(FAKE_NO_RECORD="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match the RECORD", result.stderr)
        self.assertFalse(os.path.exists(self.target_dir))

    def test_no_suitable_python(self):
        result = self.install(FAKE_OLD_PYTHON="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no Python 3.10 or newer found", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_environment_that_ends_up_elsewhere(self):
        result = self.install(FAKE_STORE_PYTHON="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Set AH01_VENV to a folder outside", result.stderr)
        self.assertFalse(os.path.exists(self.target))


if __name__ == "__main__":
    unittest.main()
