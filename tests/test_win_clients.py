"""Client formats and filesystem paths used on Windows, also exercised on POSIX."""
import io
import json
import os
import shlex
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from tests.helpers import IsolatedCase
from ah01 import _platform, cards, config, doctor, hook, installer, statusline, web


@patch.object(_platform, "IS_WINDOWS", True)
class WindowsClientsTest(IsolatedCase):
    launcher = r"C:\Tools & Apps\O'Brien\ah01.exe"

    def test_registration_reinstall_and_removal(self):
        for kind in ("claude", "codex", "agy"):
            with self.subTest(kind=kind):
                path = Path(installer.hook_file(kind))
                foreign = {"type": "command", "command": 'logger "ah01 --hook --client codex"'}
                original = ({"ah01": {"PreInvocation": [foreign]}} if kind == "agy" else
                            {"hooks": {"UserPromptSubmit": [{"hooks": [foreign]}]}})
                self.write(str(path), json.dumps(original))
                for expected in ("installed", "unchanged"):
                    result = installer.install_hooks_for(kind, launcher=self.launcher)
                    self.assertEqual(result["status"], expected)
                    self.assertTrue(installer.hook_registered(kind))
                data = json.loads(path.read_bytes())
                if kind == "agy":
                    entries = data["ah01"]["PreInvocation"]
                    self.assertEqual(len(entries), 2)
                    entry = entries[1]
                    self.assertEqual(entry["command"], f'"{self.launcher}" --hook --client agy')
                else:
                    groups = data["hooks"]["UserPromptSubmit"]
                    self.assertEqual(len(groups), 2)
                    entry, = groups[1]["hooks"]
                    if kind == "claude":
                        self.assertEqual(data["hooks"]["SessionStart"], [groups[1]])
                        self.assertEqual(entry["command"], self.launcher)
                        self.assertEqual(entry["args"], ["--hook", "--client", "claude"])
                        self.assertEqual(data["statusLine"]["command"],
                                         "\"C:/Tools & Apps/O'Brien/ah01.exe\" --statusline")
                        self.assertEqual(installer.statusline_state(), "ours")
                    else:
                        self.assertTrue(entry["command"])
                        self.assertEqual(entry["commandWindows"],
                                         r"& 'C:\Tools & Apps\O''Brien\ah01.exe' --hook --client codex")
                self.assertEqual(entry["timeout"], 5)
                self.assertEqual(installer.own_hook_client(entry), kind)
                self.assertEqual(installer.uninstall_hooks_for(kind)["status"], "removed")
                self.assertFalse(installer.hook_registered(kind))
                self.assertEqual(json.loads(path.read_bytes()), original)

    def test_python_fallback(self):
        python = r"C:\Program Files\Python\python3.12.exe"
        with patch.object(sys, "executable", python), patch.object(os.path, "isfile", return_value=False), \
                patch("shutil.which", return_value=None):
            launcher = installer.launcher_command()
        for kind in ("claude", "codex", "agy"):
            entry = installer._entry(kind, launcher)
            args = ["-m", "ah01", "--hook", "--client", kind]
            if kind == "claude":
                self.assertEqual((entry["command"], entry["args"]), (python, args))
            elif kind == "codex":
                self.assertEqual(entry["commandWindows"], f"& '{python}' " + " ".join(args))
            else:
                self.assertEqual(entry["command"], f'"{python}" ' + " ".join(args))
            self.assertEqual(installer.own_hook_client(entry), kind)

    def test_wrapped_statusline_round_trip(self):
        path = installer.hook_file("claude")
        original = {"type": "command", "command": r'''"C:/O'Brien/line.exe" --text "$HOME"''', "padding": 1}
        self.write(path, json.dumps({"statusLine": original}))
        launcher = r'"C:\$Apps\python.exe" -m ah01'
        installer.install_hooks_for("claude", launcher=launcher, wrap_statusline=True)
        self.assertEqual(installer.install_hooks_for("claude", launcher=launcher)["status"], "unchanged")
        wrapped = json.loads(Path(path).read_bytes())["statusLine"]["command"]
        self.assertEqual(shlex.split(wrapped), ["C:/$Apps/python.exe", "-m", "ah01", "--statusline",
                                               "--pass-to", original["command"]])
        installer.uninstall_hooks_for("claude")
        self.assertEqual(json.loads(Path(path).read_bytes())["statusLine"], original)

    def test_ownership_on_both_platforms(self):
        for windows in (True, False):
            with patch.object(_platform, "IS_WINDOWS", windows):
                for program in ("ah01", "ah01.exe", "python", "python.exe", "python3", "python3.12.exe"):
                    prefix = ["-m", "ah01"] if program.startswith("python") else []
                    args = prefix + ["--hook", "--client", "claude"]
                    self.assertEqual(installer.own_hook_client(self.launcher.replace("ah01.exe", program), args),
                                     "claude")
                    self.assertEqual(installer.own_hook_client("C:\\bin\\" + program + " " + " ".join(args)),
                                     "claude")
                override = r"& 'C:\Tools\ah01.exe' --hook --client codex"
                self.assertEqual(installer.own_hook_client({"commandWindows": override}), "codex")
                for other in ({"command": "logger", "args": ["ah01.exe", "--hook", "--client", "claude"]},
                              {"commandWindows": override + " ; echo extra"},
                              {"command": self.launcher, "args": ["--hook", "--client", "claude", "extra"]},
                              {"command": self.launcher, "args": "--hook --client claude"},
                              {"commandWindows": r"& 'C:\Tools\python.exe' -m other --hook --client codex"}):
                    self.assertIsNone(installer.own_hook_client(other))

    def test_hook_utf8_on_cp1252_pipes(self):
        payload = {"prompt": "Grüße ▶"}
        raw = json.dumps(payload, ensure_ascii=False).encode()
        stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="cp1252")
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout), \
                patch.object(hook, "run_client", return_value=payload) as run:
            self.assertEqual(hook.main(["--client", "codex"]), 0)
        run.assert_called_once_with(payload, "codex")
        self.assertEqual(json.loads(stdout.buffer.getvalue()), payload)

    def test_launcher_and_client_paths(self):
        with patch.dict(os.environ, AH01_EXECUTABLE=self.launcher):
            self.assertEqual(hook.launcher_info(), ("ah01", self.launcher))
        self.assertEqual(hook.recognize_client("claude", {"transcript_path": r"C:\.codex\session"}), "codex")
        self.assertEqual(installer.agy_config_dir({"USERPROFILE": self.home}),
                         os.path.join(self.home, ".gemini", "config"))

    def test_handover_command_for_every_shell(self):
        """Git Bash drops a bare backslash, PowerShell needs `& ` before a quoted program, cmd.exe knows no
        single quotes. The hook brings the command exactly like this."""
        plain, blank = r"C:\Users\demo\.local\bin\ah01.exe", r"C:\Users\A B\.local\bin\ah01.exe"
        on_path = os.path.join(self.bin, "ah01.exe")
        self.write(on_path, "")
        for launcher, program in ((plain, "C:/Users/demo/.local/bin/ah01.exe"),
                                  (blank, '"C:/Users/A B/.local/bin/ah01.exe"'),
                                  (on_path, _platform.shell_path(on_path))):
            for bus, handover in ((r"C:\Users\demo\runs\r-1", "C:/Users/demo/runs/r-1/handover.md"),
                                  (r"C:\Users\A B\runs\r-1", '"C:/Users/A B/runs/r-1/handover.md"')):
                for lang, hint in (("de", "in PowerShell mit `& ` davor"), ("en", "in PowerShell with `& ` in front")):
                    conductor = cards.conductor_handover_notice(160, 80, bus, launcher, lang)
                    solo = cards.solo_handover_notice(80, lang, launcher)
                    for notice, command in ((conductor, f"{program} --successor --handover {handover}"),
                                            (solo, f"{program} --successor")):
                        self.assertIn(f"`{command}`", notice)
                        self.assertEqual(hint in notice, program.startswith('"'))
                        self.assertEqual(shlex.split(command)[0], program.strip('"'))

    def test_hook_brings_the_handover_command(self):
        info = {"role": "conductor", "bus_dir": self.home, "agent_name": ""}
        entry = {"status": "ok", "percent_used": 85, "used": 170000, "limit": 200000}
        with patch.dict(os.environ, AH01_EXECUTABLE=r"C:\bin\ah01.exe"):
            for role, command in (("conductor", "`C:/bin/ah01.exe --successor --handover "),
                                  ("solo", "`C:/bin/ah01.exe --successor`")):
                text = "\n".join(hook.context_notices(dict(info, role=role), entry, {}, config.load()))
                self.assertIn(command, text)
                self.assertNotIn(r"C:\bin", text)

    def test_agy_transcript_in_user_profile(self):
        del os.environ["HOME"]
        os.environ.update(USERPROFILE=self.home, AH01_ISOLATED="1")
        path = os.path.join(self.home, ".gemini", "antigravity-cli", "brain", "c-1",
                            ".system_generated", "logs", "transcript.jsonl")
        self.write(path, '{"type":"USER_INPUT"}\n')
        with patch.object(hook, "scan_transcript", wraps=hook.scan_transcript) as scan:
            hook.run_agy({"conversationId": "c-1"})
        scan.assert_called_once_with(path)

    def test_statusline_unicode_and_git_bash(self):
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        raw = '{"model":{"display_name":"Grüße ▶"}}'
        self.assertEqual(statusline.main([], stdin=io.StringIO(raw), stdout=stdout), 0)
        self.assertEqual(stdout.buffer.getvalue().decode(), "Grüße ▶\n")
        shell = os.path.join(self.bin, "bash.exe")
        self.write(shell, "")
        with patch("subprocess.Popen") as popen:
            statusline._start_statusline('"C:/Other App/line.exe"', {"SHELL": shell})
        self.assertEqual(popen.call_args.args[0], [shell, "-c", '"C:/Other App/line.exe"'])
        self.assertEqual(popen.call_args.kwargs["encoding"], "utf-8")

    def test_windows_write_probe_checks_parent_and_cleans_up(self):
        missing = Path(self.home) / "missing" / "state"
        with patch("os.access", return_value=False):
            self.assertTrue(doctor._writable(missing))
        self.assertEqual(list(Path(self.home).iterdir()), [])
        with patch.object(tempfile, "NamedTemporaryFile", side_effect=PermissionError):
            self.assertFalse(doctor._writable(missing))

    def test_heic_never_looks_for_system_convert(self):
        with (patch.object(web, "sips_available", return_value=False),
              patch.object(_platform, "find_exe", return_value=None) as find,
              patch("shutil.which") as which):
            with self.assertRaises(web.Failure):
                web.prepare_image("example.heic", "heic")
        find.assert_called_once_with("magick")
        which.assert_not_called()

    def test_upload_and_media_without_directory_descriptors(self):
        bus = Path(self.home).resolve()
        source = bus / "sample.png"
        data = b"\x00\x1a\r\n\xff"
        source.write_bytes(data)
        name, size = web.publish_upload(bus, source, "png")
        self.assertEqual(size, len(data))
        with web.open_uploads(bus, create=False) as folder:
            self.assertIsNone(folder.fd)
            self.assertEqual(web.upload_usage(folder), (1, size))
        path, = web.upload_paths(bus, [name])
        self.assertTrue(web.upload_presence(bus)(name))
        self.assertEqual(web.regular_bytes(path, size), (0, data))
        self.assertIsNone(web.regular_bytes(path, size - 1))
        with web.open_media(Path(path)) as stream:
            self.assertEqual(stream.read(), data)
        msg = {"role": "user", "text": web.prompt_with_uploads("test", [path])}
        web.extract_uploads(msg, bus, "w", web.upload_presence(bus))
        self.assertEqual(msg["attachments"][0]["name"], name)
        self.assertIsNotNone(web.UPLOAD_LINE.fullmatch(r"[Uploaded image] C:\work\uploads" + "\\" + name))

    def test_failed_publication_removes_partial_file(self):
        source = self.write(os.path.join(self.tmp, "sample.png"), "data")
        with patch.object(_platform, "replace_atomic", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                web.publish_upload(self.home, source, "png")
        self.assertEqual(os.listdir(os.path.join(self.home, web.UPLOAD_DIR)), [])

    def test_windows_test_environment(self):
        keys = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA")
        with patch.dict(self._saved_env, {key: key for key in keys}):
            env = self.clean_env()
        for key in keys:
            if key not in ("LOCALAPPDATA", "APPDATA"):
                self.assertEqual(env[key], key)
        self.assertEqual(env["LOCALAPPDATA"], os.path.join(self.home, "AppData", "Local"))
        self.assertEqual(env["APPDATA"], os.path.join(self.home, "AppData", "Roaming"))
        self.assertEqual(env["USERPROFILE"], self.home)
        self.assertEqual(env["PYTHONUTF8"], "1")
        fake = Path(self.fake_bin("sample"))
        self.assertEqual(fake.suffix, ".cmd")
        self.assertEqual(fake.read_bytes(), b"@echo off\r\nexit /b 0\r\n")
