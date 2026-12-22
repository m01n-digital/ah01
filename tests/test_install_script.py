"""install.sh: which existing `ah01` it may replace, and what the removal instructions really do.

The script runs for real, in a private HOME and with a PATH that holds only the few tools it needs
plus stand-ins for uv and python3. Nothing is downloaded and nothing outside the test directory is
touched.
"""
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import unittest
from unittest import mock

from tests.helpers import REPO, IsolatedCase

SCRIPT = os.path.join(REPO, "install.sh")
TOOLS = ("sh", "dirname", "basename", "readlink", "grep", "ln", "mkdir", "cp", "cat", "sed", "head", "tr", "od",
         "base64")
HASH_TOOLS = ("sha256sum", "shasum", "openssl")  # install.sh uses the first one it finds
SYSTEM_PATH = "/bin:/usr/bin:/sbin:/usr/sbin"
FOREIGN = "#!/bin/sh\necho 'ah01 7.0 (local tool)'\n"
# What pip and uv write as bin/ah01 for the console script ah01 = ah01.cli:main.
LAUNCHER = """#!{python}
import sys
from ah01.cli import main
if __name__ == '__main__':
    sys.argv[0] = sys.argv[0].removesuffix('.exe')
    sys.exit(main())
"""

FAKE_UV = """#!/bin/sh
if [ "$1 $2 $3" = "tool dir --bin" ]; then
  echo "$FAKE_UV_BIN"
  exit 0
fi
echo "uv $*" >> "$FAKE_LOG"
"""

FAKE_PYTHON = """#!/bin/sh
echo "python $*" >> "$FAKE_LOG"
if [ "$1 $2" = "-m venv" ]; then
  mkdir -p "$3/bin"
  cp "$0" "$3/bin/python"
  echo '#!/bin/sh' > "$3/bin/ah01"
fi
exit 0
"""


@unittest.skipIf(sys.platform == "win32", "executes the POSIX install.sh script")
class InstallScriptCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.tools = os.path.join(self.tmp, "tools")
        os.makedirs(self.tools)
        for name in TOOLS:
            found = shutil.which(name, path=SYSTEM_PATH)
            self.assertIsNotNone(found, name)
            os.symlink(found, os.path.join(self.tools, name))
        hashers = [(name, shutil.which(name, path=SYSTEM_PATH)) for name in HASH_TOOLS]
        self.hasher = next(((name, found) for name, found in hashers if found), None)
        self.assertIsNotNone(self.hasher, "no SHA-256 tool on this system")
        os.symlink(self.hasher[1], os.path.join(self.tools, self.hasher[0]))
        self.log = os.path.join(self.tmp, "calls.log")
        self.uv_bin = os.path.join(self.home, ".local", "bin")

    def install(self, *args, path=None, **env):
        """Runs install.sh. PATH holds self.bin and the basic tools, so no system uv, pipx or ah01 counts."""
        full = {"HOME": self.home, "PATH": os.pathsep.join(path or [self.bin, self.tools]),
                "FAKE_LOG": self.log, "FAKE_UV_BIN": self.uv_bin}
        full.update(env)
        return subprocess.run(["/bin/sh", SCRIPT, *args], capture_output=True, text=True, env=full,
                              cwd=self.tmp, timeout=60)

    def calls(self):
        try:
            with open(self.log, encoding="utf-8") as handle:
                return handle.read().splitlines()
        except FileNotFoundError:
            return []

    def executable(self, path, text=FOREIGN):
        self.write(path, text)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def environment(self, name="tool-env", dist="ah01", script="ah01 = ah01.cli:main", record=True):
        """A Python environment as uv tool, pipx or venv leave it: the launcher bin/ah01, the package
        metadata and a RECORD that states the SHA-256 of the launcher."""
        env = os.path.join(self.tmp, name)
        self.write(os.path.join(env, "pyvenv.cfg"), "home = /usr/bin\n")
        launcher = self.executable(os.path.join(env, "bin", "ah01"),
                                   LAUNCHER.format(python=os.path.join(env, "bin", "python")))
        info = os.path.join(env, "lib", "python3.12", "site-packages", f"{dist}-0.1.0.dist-info")
        self.write(os.path.join(info, "METADATA"), f"Metadata-Version: 2.4\nName: {dist}\nVersion: 0.1.0\n")
        self.write(os.path.join(info, "entry_points.txt"), f"[console_scripts]\n{script}\n")
        if record:
            with open(launcher, "rb") as handle:
                data = handle.read()
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            self.write(os.path.join(info, "RECORD"),
                       f"../../../bin/ah01,sha256={digest},{len(data)}\n{dist}-0.1.0.dist-info/RECORD,,\n")
        return launcher

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()


class WithUvTest(InstallScriptCase):
    def setUp(self):
        super().setUp()
        self.fake_bin("uv", FAKE_UV)

    def test_fresh_install_uses_uv_without_force(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"uv tool install {REPO}"])
        self.assertEqual(self.install("--editable").returncode, 0)
        self.assertEqual(self.calls()[-1], f"uv tool install --editable {REPO}")

    def test_foreign_command_on_path_with_an_ah01_version_line_is_refused(self):
        foreign = self.executable(os.path.join(self.bin, "ah01"))
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{foreign} already exists and is not an earlier installation", result.stderr)
        self.assertEqual(self.calls(), [], "nothing was installed")
        with open(foreign, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), FOREIGN)

    def test_foreign_file_at_the_target_is_refused_even_off_path(self):
        foreign = self.executable(os.path.join(self.uv_bin, "ah01"))  # ~/.local/bin is not on PATH here
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn(foreign, result.stderr)
        self.assertEqual(self.calls(), [])
        with open(foreign, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), FOREIGN)

    def test_force_installs_over_a_foreign_command(self):
        self.executable(os.path.join(self.uv_bin, "ah01"))
        result = self.install("--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"uv tool install --force {REPO}"])

    def test_earlier_installation_of_this_package_is_replaced_without_force(self):
        launcher = self.environment()
        os.makedirs(self.uv_bin)
        os.symlink(launcher, os.path.join(self.uv_bin, "ah01"))
        os.symlink(os.path.join(self.uv_bin, "ah01"), os.path.join(self.bin, "ah01"))  # found on PATH as well
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"uv tool install --force {REPO}"])

    def test_exchanged_launcher_behind_the_installed_link_is_refused_without_force(self):
        # The environment and its metadata are those of this package, but somebody put another program
        # in the place of the launcher. The metadata alone must not make it ours.
        launcher = self.environment()
        os.makedirs(self.uv_bin)
        link = os.path.join(self.uv_bin, "ah01")
        os.symlink(launcher, link)
        self.executable(launcher)  # FOREIGN, written over the launcher file
        result = self.install()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("belongs to an earlier installation of this package, but its launcher file", result.stderr)
        self.assertIn(os.path.realpath(launcher), result.stderr)
        self.assertEqual(self.calls(), [], "nothing was installed")
        self.assertEqual(self.read(launcher), FOREIGN, "the exchanged file is left untouched")
        self.assertEqual(os.readlink(link), launcher)
        forced = self.install("--force")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertEqual(self.calls(), [f"uv tool install --force {REPO}"])

    def test_edited_launcher_is_refused_even_if_it_still_imports_the_package(self):
        launcher = self.environment()
        os.makedirs(self.uv_bin)
        os.symlink(launcher, os.path.join(self.uv_bin, "ah01"))
        edited = self.read(launcher).replace("sys.exit(main())", "print('local patch')\n    sys.exit(main())")
        self.executable(launcher, edited)
        self.assertIn("from ah01.cli import main", edited)
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(launcher), edited)

    def test_launcher_without_a_record_entry_cannot_be_verified(self):
        for name, record in (("no-record", False), ("other-record", True)):
            launcher = self.environment(name, record=record)
            if record:
                info = os.path.join(os.path.dirname(os.path.dirname(launcher)), "lib", "python3.12", "site-packages",
                                    "ah01-0.1.0.dist-info")
                self.write(os.path.join(info, "RECORD"), "ah01/cli.py,sha256=" + "A" * 43 + ",10\n")
            target = os.path.join(self.uv_bin, "ah01")
            os.makedirs(self.uv_bin, exist_ok=True)
            if os.path.lexists(target):
                os.unlink(target)
            os.symlink(launcher, target)
            self.assertEqual(self.install().returncode, 1, name)
            self.assertEqual(self.calls(), [], name)

    def test_every_supported_hash_tool_recognises_the_unchanged_launcher(self):
        launcher = self.environment()
        os.makedirs(self.uv_bin)
        os.symlink(launcher, os.path.join(self.uv_bin, "ah01"))
        os.unlink(os.path.join(self.tools, self.hasher[0]))
        tried = []
        for name in HASH_TOOLS:
            found = shutil.which(name, path=SYSTEM_PATH)
            if not found:
                continue
            os.symlink(found, os.path.join(self.tools, name))
            result = self.install()
            os.unlink(os.path.join(self.tools, name))
            self.assertEqual(result.returncode, 0, f"{name}: {result.stderr}")
            tried.append(name)
        self.assertTrue(tried)
        self.assertEqual(self.calls(), [f"uv tool install --force {REPO}"] * len(tried))
        # Without any hash tool nothing can be verified: then it is not replaced either.
        self.assertEqual(self.install().returncode, 1)

    def test_environment_of_another_package_is_not_ours(self):
        cases = (self.environment("other-name", dist="ah01-tools"),
                 self.environment("other-script", script="ah01 = something.else:run"))
        for launcher in cases:
            target = os.path.join(self.uv_bin, "ah01")
            os.makedirs(self.uv_bin, exist_ok=True)
            if os.path.lexists(target):
                os.unlink(target)
            os.symlink(launcher, target)
            result = self.install()
            self.assertEqual(result.returncode, 1, launcher)
            self.assertEqual(self.calls(), [], launcher)

    def test_launcher_outside_a_python_environment_is_not_ours(self):
        launcher = self.environment()
        os.unlink(os.path.join(os.path.dirname(os.path.dirname(launcher)), "pyvenv.cfg"))
        os.makedirs(self.uv_bin)
        os.symlink(launcher, os.path.join(self.uv_bin, "ah01"))
        self.assertEqual(self.install().returncode, 1)

    def test_dangling_link_at_the_target_is_of_unknown_origin(self):
        os.makedirs(self.uv_bin)
        os.symlink(os.path.join(self.tmp, "gone", "bin", "ah01"), os.path.join(self.uv_bin, "ah01"))
        self.assertEqual(self.install().returncode, 1)
        self.assertEqual(self.calls(), [])

    def test_unknown_option(self):
        self.assertEqual(self.install("--yes").returncode, 2)


class VenvFallbackTest(InstallScriptCase):
    """No uv and no pipx on PATH: a private venv plus a link in $AH01_BIN."""

    def setUp(self):
        super().setUp()
        self.fake_bin("python3", FAKE_PYTHON)
        self.venv = os.path.join(self.tmp, "share", "ah01-venv")
        self.target_dir = os.path.join(self.tmp, "userbin")  # deliberately not on PATH
        self.target = os.path.join(self.target_dir, "ah01")

    def install(self, *args, **env):
        return super().install(*args, AH01_VENV=self.venv, AH01_BIN=self.target_dir, **env)

    def test_fresh_install_links_the_venv_launcher(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.readlink(self.target), os.path.join(self.venv, "bin", "ah01"))
        self.assertIn(f"Note: {self.target_dir} is not on your PATH.", result.stdout)

    def test_foreign_file_at_the_link_target_is_refused_before_anything_is_created(self):
        self.executable(self.target)
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{self.target} already exists and is not an earlier installation", result.stderr)
        self.assertFalse(os.path.islink(self.target))
        with open(self.target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), FOREIGN)
        self.assertFalse(os.path.exists(self.venv), "no venv is created for a refused installation")
        self.assertEqual(self.calls(), [])

    def test_force_replaces_the_foreign_file_with_the_link(self):
        self.executable(self.target)
        result = self.install("--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.readlink(self.target), os.path.join(self.venv, "bin", "ah01"))

    def test_own_earlier_link_is_replaced_without_force(self):
        launcher = self.environment("old-venv")
        os.makedirs(self.target_dir)
        os.symlink(launcher, self.target)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.readlink(self.target), os.path.join(self.venv, "bin", "ah01"))

    def test_exchanged_launcher_in_the_venv_is_refused_before_anything_is_touched(self):
        # An earlier venv installation, linked into $AH01_BIN. Afterwards the launcher file behind the
        # link was exchanged for an independent program: the package metadata still looks like ours.
        launcher = self.environment(os.path.join("share", "ah01-venv"))
        self.assertEqual(os.path.dirname(os.path.dirname(launcher)), self.venv)
        os.makedirs(self.target_dir)
        os.symlink(launcher, self.target)
        self.executable(launcher)  # FOREIGN
        result = self.install()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("but its launcher file", result.stderr)
        self.assertIn("It was left untouched.", result.stderr)
        self.assertEqual(self.read(launcher), FOREIGN, "the exchanged launcher is not overwritten")
        self.assertEqual(os.readlink(self.target), launcher)
        self.assertEqual(self.calls(), [], "no venv and no pip run for a refused installation")
        self.assertEqual(self.install("--force").returncode, 0)
        self.assertNotEqual(self.read(launcher), FOREIGN, "--force installs over it")

    def test_directory_at_the_target_stops_the_installation_even_with_force(self):
        os.makedirs(self.target)
        result = self.install("--force")
        self.assertEqual(result.returncode, 1)
        self.assertIn("is a directory", result.stderr)
        self.assertEqual(os.listdir(self.target), [])


class ShippedFilesTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "checks POSIX executable mode bits")
    def test_install_script_is_executable(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))

    def test_no_instruction_removes_a_folder_recursively(self):
        for name in ("README.md", os.path.join("docs", "INSTALL_PROMPT.md"), os.path.join("docs", "AWESOME_REX_ENTRY.md")):
            with open(os.path.join(REPO, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertIsNone(re.search(r"\brm\s+-\w*[rR]", text), name)

    def test_prompt_in_the_readme_is_the_one_in_the_install_document(self):
        blocks = []
        for name, heading in (("README.md", "## Install by prompt (recommended)"),
                              (os.path.join("docs", "INSTALL_PROMPT.md"), "## The prompt")):
            with open(os.path.join(REPO, name), encoding="utf-8") as handle:
                text = handle.read()
            blocks.append(re.search(r"```text\n(.*?)```", text[text.index(heading):], re.S).group(1))
        self.assertEqual(blocks[0], blocks[1])
        self.assertIn("never pass `--force` on your own", blocks[0])
        # Native Windows: its own installer, -Force only with consent, and one command without a shell's
        # line continuation or a bare comma, which PowerShell would turn into two arguments.
        steps = " ".join(re.search(r"^2\. .*?(?=^4\. )", blocks[0], re.S | re.M).group(0).split())
        self.assertIn("on native Windows with `.\\install.ps1` in PowerShell", steps)
        self.assertIn("(`-Force` for `install.ps1`). Use it only after I agreed.", steps)
        self.assertIsNone(re.search(r"[\\`^]$", blocks[0], re.M), "a line continuation")
        command = re.search(r"^ +(ah01 --init --lang .*)$", blocks[0], re.M).group(1)
        self.assertIn('--agents "claude,codex" ', command)
        self.assertTrue(command.endswith("--install-skill --install-hooks"))
        # An existing status line of Claude Code: the agent asks before it wraps it, and says what is
        # missing otherwise.
        self.assertIn("ah01 --install-hooks --target claude --wrap-statusline", blocks[0])
        self.assertIn("Ask me whether ah01 may wrap my status line. Only if I agree", blocks[0])
        self.assertEqual(re.findall(r"^(\d+)\. ", blocks[0], re.M), [str(number) for number in range(1, 11)])
        # The optional mobile web app: asked after setup, loopback only, nothing without consent.
        self.assertIn('ah01 (pronounced "ahoy"', blocks[0])
        self.assertIn("- Mobile web app (PWA): optional", blocks[0])
        self.assertIn("- Shared memory vault: optional", blocks[0])
        flat8 = " ".join(blocks[0].split())
        self.assertIn("Do nothing of the following without my clear yes. If I say no, continue with step 10.", flat8)
        self.assertIn("ask me after step 8 whether you should now also set up the mobile web app", flat8)
        self.assertIn("ask me after step 9 whether you should set up a shared Markdown memory vault", flat8)
        self.assertIn("never pass `--host 0.0.0.0` and never open a router port", flat8)
        self.assertIn("Before `tailscale serve --bg 8787`, ask me", flat8)
        self.assertIn("`tailscale serve --https=443 --set-path=/ off`", flat8)
        # The optional shared memory vault: asked after setup, never touches existing vaults without consent.
        self.assertIn("ah01 --memory init", flat8)
        self.assertIn("Do nothing without my clear yes. If I say no, stop here.", flat8)
        self.assertIn("Never touch any existing Obsidian vault of mine unless I explicitly name that path", flat8)
        self.assertIn("ah01 --memory status", flat8)
        flat = " ".join(blocks[0].split())
        # Only codex is there and the conductor was left on "default": the agent asks instead of
        # letting the automatic choice fall on codex without a word.
        self.assertIn('If I left the conductor on "default" and neither `agy` nor `claude` is installed and '
                      "enabled (only `codex` is), the automatic choice would fall on codex: stop and ask me first",
                      flat)
        self.assertIn("agy or claude is the recommended conductor", flat)
        self.assertIn("Pass `--conductor codex` in step 4 only after I agreed", flat)
        # A registered Codex hook that Codex does not run: the doctor's warning is brought to a decision,
        # and Codex's own config is only changed with consent.
        self.assertIn('If "warnings" names `codex_hooks_feature`', flat)
        self.assertIn("`hooks = true` is missing under `[features]` in `~/.codex/config.toml`", flat)
        self.assertIn("no context warnings and no handover instruction", flat)
        self.assertIn("ask before you touch that file. Only if I agree, set `hooks = true` under `[features]`", flat)

    def test_prompt_asks_before_it_switches_a_client_to_autonomous_permissions(self):
        from ah01 import installer
        with open(os.path.join(REPO, "docs", "INSTALL_PROMPT.md"), encoding="utf-8") as handle:
            document = handle.read()
        prompt = re.search(r"```text\n(.*?)```", document, re.S).group(1)
        self.assertIn("- Autonomous permissions (YOLO mode): ask ", prompt)
        self.assertLess(prompt.index("- Autonomous permissions"), prompt.index("- Mobile web app (PWA)"))
        step = " ".join(re.search(r"^7\. .*?(?=^8\. )", prompt, re.S | re.M).group(0).split())
        for kind in installer.AUTONOMOUS_SETTINGS:
            self.assertIn(f"`permissions_{kind}`", step)
        # Consent, the risk, the backup and what stays as it was.
        for promise in ('says "no"', 'If my wish says "ask", change nothing until I clearly say yes.',
                        "runs commands and changes files without asking me", "`<file>.bak-ah01-yolo`",
                        "never overwrite a copy that is already there", "the next free name instead, `<file>.bak-ah01-yolo.1`",
                        "If a file does not exist yet, create it with only the settings above.",
                        "`Bash(...)` rules only cover the Bash tool. On native Windows", "Keep all existing settings, hooks and permission",
                        "before the first `[section]`", "The two Codex settings contain no such guard",
                        "Then run `ah01 --doctor --json` again"):
            self.assertIn(promise, step)
        # The settings and guards of the prompt are the ones the doctor looks for and recommends.
        for settings in installer.AUTONOMOUS_SETTINGS.values():
            for key, value in settings:
                self.assertRegex(step, rf'{key.split(".")[-1]}"?(:| =) {re.escape(json.dumps(value))}')
        for rules in installer.GUARD_RULES.values():
            self.assertIn(f'"deny": {json.dumps(list(rules))}', step)
        self.assertIn(json.dumps(list(installer.POWERSHELL_GUARD_RULES))[1:-1], step)
        summary = " ".join(re.search(r"^8\. .*?(?=^9\. )", prompt, re.S | re.M).group(0).split())
        self.assertIn("which client configs you changed for autonomous permissions, which of them are new and where the backups are", summary)
        self.assertIn('"No, keep bypass permissions" keeps the mode I agreed to', summary)

    def test_the_four_places_that_promise_a_resume_name_the_manual_case(self):
        # A block where an agent already runs again without confirming its parked conversation is left
        # alone by --resume-all (status already_running, the command by hand): README, awesome-rex and
        # the EN/DE CLI help all say so, while the slim handbooks point to `ah01 --help`.
        from ah01 import core, i18n
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        places = {"README.md": 2, os.path.join("docs", "AWESOME_REX_ENTRY.md"): 1}
        for name, count in places.items():
            with open(os.path.join(REPO, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertEqual(text.count("already_running"), count, name)
            flat = " ".join(text.replace("#", " ").split())
            self.assertRegex(flat, r"resume (that conversation )?by hand|Fortsetzen von Hand", name)
        for lang, pattern in (("en", r"resume (that conversation )?by hand"), ("de", r"Fortsetzen von Hand")):
            i18n.set_language(lang)
            text = core.usage_text("ah01")
            self.assertEqual(text.count("already_running"), 1, f"ah01 --help ({lang})")
            self.assertRegex(" ".join(text.split()), pattern, f"ah01 --help ({lang})")
        for skill in (os.path.join("src", "ah01", "skills", "SKILL.md"),
                      os.path.join("src", "ah01", "skills", "SKILL.de.md")):
            with open(os.path.join(REPO, skill), encoding="utf-8") as handle:
                text = handle.read()
            self.assertRegex(text, r"--park.*--resume-all.*ah01 --help", skill)
        with open(os.path.join(REPO, "src", "ah01", "park.py"), encoding="utf-8") as handle:
            self.assertIn('"already_running", hint, target', handle.read())

    def test_no_placeholder_is_left_for_the_repository_address(self):
        for name in ("README.md", os.path.join("docs", "INSTALL_PROMPT.md"), os.path.join("docs", "AWESOME_REX_ENTRY.md")):
            with open(os.path.join(REPO, name), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("your-username", text, name)
            self.assertNotIn("timposant/ah01", text, name)
            self.assertIn("https://github.com/m01n-digital/ah01", text, name)
        with open(os.path.join(REPO, "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        self.assertIn("https://ah01.m01n.com", readme)
        media_refs = re.findall(r"docs/media/[^\s)\"']+\.png", readme)
        self.assertTrue(media_refs, "README.md should reference docs/media/*.png screenshots")
        for rel in media_refs:
            self.assertTrue(os.path.isfile(os.path.join(REPO, rel)), f"Missing media file: {rel}")


class PromptPromisesTest(IsolatedCase):
    """The two cases the install prompt brings to a decision exist in the program as the prompt
    describes them: with codex alone the automatic choice is codex, and a registered Codex hook
    without the feature switch is a warning of the doctor, not a failure."""

    def setUp(self):
        super().setUp()
        from ah01 import agents
        # Only executables in self.bin count as installed: no agent CLI of this machine is found.
        patcher = mock.patch.object(agents, "_CANDIDATES", {kind: () for kind in agents.VALID_AGENTS})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fake_bin("rex")
        self.fake_bin("codex")

    def run_cli(self, *argv):
        from ah01 import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(list(argv))
        return code, json.loads(out.getvalue())

    def test_codex_alone_becomes_the_conductor_and_its_hook_without_the_switch_is_a_warning(self):
        code, data = self.run_cli("--init", "--install-skill", "--install-hooks", "--json")
        self.assertEqual((code, data["ok"]), (0, True))
        self.assertEqual((data["config"]["enabled_agents"], data["conductor"]), (["codex"], "codex"))
        code, doctor = self.run_cli("--doctor", "--json")
        self.assertEqual(code, 0)
        self.assertIn("codex_hooks_feature", doctor["warnings"])
        self.assertNotIn("codex_hooks_feature", doctor["failed"])
        # What the prompt lets the agent do after the user agreed.
        self.write(os.path.join(self.home, ".codex", "config.toml"), 'model = "x"\n\n[features]\nhooks = true\n')
        _, doctor = self.run_cli("--doctor", "--json")
        self.assertNotIn("codex_hooks_feature", doctor["warnings"])

    def test_fresh_clients_warn_until_the_settings_of_the_prompt_are_there(self):
        from ah01 import installer
        names = {"permissions_claude", "permissions_codex", "permissions_agy"}
        self.fake_bin("claude")
        self.fake_bin("agy")
        code, data = self.run_cli("--init", "--install-skill", "--install-hooks", "--json")
        self.assertEqual((code, data["ok"]), (0, True))
        code, doctor = self.run_cli("--doctor", "--json")
        self.assertEqual(code, 0)
        self.assertLessEqual(names, set(doctor["warnings"]), "--init leaves the permission modes alone")
        self.assertEqual(names & set(doctor["failed"]), set())
        with open(os.path.join(REPO, "docs", "INSTALL_PROMPT.md"), encoding="utf-8") as handle:
            step = re.search(r"^7\. .*?(?=^8\. )", handle.read(), re.S | re.M).group(0)
        # What the prompt lets the agent do after the user agreed, taken from its text word for word.
        claude, codex, agy = (re.search(pattern, step, re.S | re.M).group(1) for pattern in (
            r"settings\.json`:\n(.*?)^      `Bash", r"second time:\n(.*?)^   c\)",
            r"antigravity-cli/settings\.json`:\n(.*?)^   The deny"))
        path = installer.hook_file("claude")
        with open(path, encoding="utf-8") as handle:
            settings = json.load(handle)
        self.write(path, json.dumps({**settings, **json.loads("{" + claude + "}")}))
        self.write(os.path.join(installer.codex_home(), "config.toml"), codex + "\n[features]\nhooks = true\n")
        self.write(installer.agy_settings_file(), "{" + agy + "}")
        code, doctor = self.run_cli("--doctor", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(names & set(doctor["warnings"]), set())
        self.assertEqual({c["name"] for c in doctor["checks"] if c["status"] == "ok"} & names, names)
        self.assertTrue(all(doctor["hooks"][kind]["registered"] for kind in ("claude", "codex", "agy")))


def removal_instructions():
    """The shell block under "Removing it again" in docs/INSTALL_PROMPT.md, word for word."""
    with open(os.path.join(REPO, "docs", "INSTALL_PROMPT.md"), encoding="utf-8") as handle:
        text = handle.read()
    section = text[text.index("## Removing it again"):]
    return re.search(r"```bash\n(.*?)```", section, re.S).group(1)


class RemovalInstructionsTest(IsolatedCase):
    """Runs the documented removal exactly as written, in a private HOME with the real CLI."""

    def setUp(self):
        super().setUp()
        self.fake_bin("ah01", f'#!/bin/sh\nexec "{sys.executable}" -m ah01 "$@"\n')
        self.uv_log = os.path.join(self.tmp, "uv.log")
        self.fake_bin("uv", f'#!/bin/sh\necho "uv $*" >> "{self.uv_log}"\n')
        self.scratch = os.path.join(self.tmp, "scratch")
        os.makedirs(self.scratch)
        from ah01 import installer
        self.installer = installer

    def folder(self, kind):
        return self.installer.skill_dir(kind)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def remove(self):
        result = subprocess.run(["/bin/sh", "-eu", "-c", removal_instructions()], capture_output=True, text=True,
                                env=self.clean_env(TMPDIR=self.scratch), cwd=self.tmp, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(os.listdir(self.scratch), [], "the comparison copies are cleaned up")
        return result

    def test_block_deletes_nothing_itself(self):
        # Three commands and no rm, no loop over folders: what goes is decided by ah01 --uninstall-skill,
        # which compares every file first and only looks where ah01 installed.
        commands = [line.split("#")[0].strip() for line in removal_instructions().splitlines() if line.strip()]
        self.assertEqual(commands, ["ah01 --uninstall-hooks", "ah01 --uninstall-skill", "uv tool uninstall ah01"])
        self.assertIsNone(re.search(r"\b(rm|rmdir|find|xargs)\b", removal_instructions()))

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_identical_copy_under_an_agent_ah01_never_installed_for_stays(self):
        # Installed for Codex only. Under Claude lies a copy put there by hand that is byte for byte the
        # packaged SKILL.md: the same content, but not installed by ah01 for that agent.
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        with open(self.installer.packaged_skill("en")["SKILL.md"], "rb") as handle:
            packaged = handle.read()
        by_hand = os.path.join(self.folder("claude"), "SKILL.md")
        os.makedirs(self.folder("claude"))
        with open(by_hand, "wb") as handle:
            handle.write(packaged)
        os.chmod(by_hand, 0o640)
        before = os.stat(by_hand)
        with open(os.path.join(self.folder("codex"), "SKILL.md"), "rb") as handle:
            self.assertEqual(handle.read(), packaged, "the two files really are identical")
        result = self.remove()
        skills = result.stdout.split("Skill:\n", 1)[1]
        self.assertIn("codex: removed", skills)
        self.assertNotIn("claude", skills, "the folder of the other agent is not even looked at")
        self.assertFalse(os.path.exists(self.folder("codex")), "the installed copy and its empty folder are gone")
        after = os.stat(by_hand)
        with open(by_hand, "rb") as handle:
            self.assertEqual(handle.read(), packaged)
        self.assertEqual((after.st_ino, after.st_mtime_ns, after.st_size, stat.S_IMODE(after.st_mode)),
                         (before.st_ino, before.st_mtime_ns, before.st_size, 0o640), "completely untouched")
        self.assertEqual(os.listdir(self.folder("claude")), ["SKILL.md"])
        self.assertFalse(os.path.exists(self.installer.receipt_file()))
        self.assertEqual(self.read(self.uv_log), "uv tool uninstall ah01\n")

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_removal_without_any_installed_skill_still_runs_through(self):
        result = self.remove()
        self.assertIn("nothing was removed", result.stdout)
        self.assertEqual(self.read(self.uv_log), "uv tool uninstall ah01\n")

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_handbook_of_an_agent_ah01_never_installed_for_stays(self):
        # The skill was installed for Codex only. Claude has a handbook somebody wrote by hand in a
        # folder of the same name: the removal must not take it for ah01's.
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        own = self.write(os.path.join(self.folder("claude"), "SKILL.md"), "---\nname: ah01\n---\nmy own handbook\n")
        profiles = self.write(os.path.join(self.folder("claude"), "REVIEW_PROFILES.md"), "my own profiles\n")
        self.remove()
        self.assertFalse(os.path.exists(self.folder("codex")), "the installed copy and its empty folder are gone")
        self.assertEqual(self.read(own), "---\nname: ah01\n---\nmy own handbook\n")
        self.assertEqual(self.read(profiles), "my own profiles\n")
        self.assertFalse(os.path.exists(self.folder("agy")), "nothing is created for an agent without a skill")
        self.assertEqual(self.read(self.uv_log), "uv tool uninstall ah01\n")

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_installed_copies_go_in_both_languages_and_edited_ones_stay(self):
        self.assertEqual(self.cli("--install-skill", "--target", "claude").returncode, 0)
        self.assertEqual(self.cli("--lang", "de", "--install-skill", "--target", "codex").returncode, 0)
        self.assertEqual(self.cli("--install-skill", "--target", "agy").returncode, 0)
        edited = os.path.join(self.folder("agy"), "SKILL.md")
        with open(edited, "a", encoding="utf-8") as handle:
            handle.write("\nA local addition.\n")
        note = self.write(os.path.join(self.folder("claude"), "NOTES.md"), "mine\n")
        self.remove()
        self.assertEqual(os.listdir(self.folder("claude")), ["NOTES.md"], "a folder with other files stays")
        self.assertEqual(self.read(note), "mine\n")
        self.assertFalse(os.path.exists(self.folder("codex")), "the German copy is recognised as well")
        self.assertEqual(os.listdir(self.folder("agy")), ["SKILL.md"], "the edited handbook stays, the copy goes")
        self.assertTrue(self.read(edited).endswith("\nA local addition.\n"))

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_linked_skill_folder_and_backups_are_left_alone(self):
        elsewhere = os.path.join(self.tmp, "maintained-elsewhere")
        self.assertEqual(self.cli("--install-skill", "--dir", elsewhere).returncode, 0)
        os.makedirs(os.path.dirname(self.folder("claude")))
        os.symlink(elsewhere, self.folder("claude"))
        self.write(os.path.join(self.folder("codex"), "SKILL.md"), "an older handbook\n")
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        self.remove()
        self.assertEqual(sorted(os.listdir(elsewhere)),
                         ["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SKILL.md", "SYSTEM_AND_OPS.md"])
        self.assertTrue(os.path.islink(self.folder("claude")))
        self.assertEqual(os.listdir(self.folder("codex")), ["SKILL.md.bak"])
        self.assertEqual(self.read(os.path.join(self.folder("codex"), "SKILL.md.bak")), "an older handbook\n")

    @unittest.skipIf(sys.platform == "win32", "runs the documented /bin/sh removal commands")
    def test_hooks_are_removed_and_other_client_locations_are_honoured(self):
        codex_home = os.path.join(self.tmp, "codex-home")
        os.environ["CODEX_HOME"] = codex_home
        self.assertEqual(self.cli("--install-skill", "--target", "codex", env={"CODEX_HOME": codex_home}).returncode, 0)
        self.assertEqual(self.cli("--install-hooks", "--target", "codex", env={"CODEX_HOME": codex_home}).returncode, 0)
        self.assertTrue(self.installer.hook_registered("codex"))
        result = subprocess.run(["/bin/sh", "-eu", "-c", removal_instructions()], capture_output=True, text=True,
                                env=self.clean_env(TMPDIR=self.scratch, CODEX_HOME=codex_home), cwd=self.tmp,
                                timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.installer.hook_registered("codex"))
        self.assertFalse(os.path.exists(os.path.join(codex_home, "skills", "ah01")))


if __name__ == "__main__":
    unittest.main()
