"""Setup commands end to end: --version, --help, --doctor, --init, --config, --install-skill,
--install-hooks, --statusline. The CLI runs as a subprocess in a clean environment with its own HOME.
"""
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

from tests.helpers import IsolatedCase

from ah01 import __version__, agents, cards, config, doctor, installer, runs, statusline


class NoSystemAgents(IsolatedCase):
    """Only executables in self.bin count as installed agent CLIs."""

    def setUp(self):
        super().setUp()
        self._candidates = agents._CANDIDATES
        agents._CANDIDATES = {kind: () for kind in agents.VALID_AGENTS}

    def tearDown(self):
        agents._CANDIDATES = self._candidates
        super().tearDown()


class BasicCliTest(IsolatedCase):
    def test_version(self):
        result = self.cli("--version")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, f"ah01 {__version__}"))

    def test_help_in_english_and_german(self):
        english = self.cli("--help")
        self.assertEqual(english.returncode, 0, english.stderr)
        for word in ("--spawn", "--watch", "--list", "--read", "--prompt", "--send-key", "--close", "--quota",
                     "--models", "--successor", "--handover", "--handover-check", "--park", "--resume-all",
                     "--doctor", "--init", "--install-skill", "--version", "--update-agents", "--auto-update"):
            self.assertIn(word, english.stdout)
        german = self.cli("--lang", "de", "--help")
        self.assertEqual(german.returncode, 0, german.stderr)
        self.assertNotEqual(german.stdout, english.stdout)
        self.assertIn("--spawn", german.stdout)

    def test_unknown_language_is_rejected(self):
        result = self.cli("--lang", "fr", "--version")
        self.assertEqual(result.returncode, 2)

    def test_outside_rex_a_start_fails_cleanly(self):
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Rex", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


class DoctorTest(NoSystemAgents):
    def test_json_structure_through_the_cli(self):
        result = self.cli("--doctor", "--json")
        data = json.loads(result.stdout)
        self.assertIn(result.returncode, (0, 1))
        self.assertEqual(data["ok"], result.returncode == 0)
        for key in ("version", "python", "rex", "agents", "usable_agents", "conductor", "config", "skills",
                    "hooks", "permissions", "launcher", "state_dir", "failed", "warnings", "checks"):
            self.assertIn(key, data)
        self.assertEqual(set(data["agents"]), set(agents.DEFAULT_ENABLED_AGENTS))   # pi only once enabled
        self.assertTrue(data["python"]["ok"])
        self.assertFalse(data["rex"]["in_session"])

    def test_missing_rex_and_agents_fail(self):
        result = doctor.collect()
        self.assertFalse(result["ok"])
        self.assertIn("rex", result["failed"])
        self.assertIn("agents", result["failed"])
        self.assertEqual(result["usable_agents"], [])

    def test_two_agents_and_rex_pass(self):
        for name in ("rex", "claude", "codex"):
            self.fake_bin(name)
        config.init(enabled=["claude", "codex"])
        result = doctor.collect()
        self.assertTrue(result["ok"], result["failed"])
        self.assertEqual(result["usable_agents"], ["claude", "codex"])
        self.assertEqual(result["conductor"], {"configured": "auto", "effective": "claude", "recommended": True})
        self.assertNotIn("agy", result["skills"])  # disabled agents are not checked
        self.assertIn("hook_claude", result["warnings"])  # not registered yet

    def test_codex_conductor_and_single_agent_warn(self):
        for name in ("rex", "codex"):
            self.fake_bin(name)
        config.init(enabled=["codex"], conductor="codex")
        result = doctor.collect()
        self.assertTrue(result["ok"])
        self.assertIn("conductor", result["warnings"])
        self.assertIn("agents", result["warnings"])

    def test_text_report_in_both_languages(self):
        out = io.StringIO()
        doctor.main([], out=out)
        self.assertIn("[fail]", out.getvalue())
        self.assertIn("rex is not on PATH", out.getvalue())
        os.environ["AH01_LANG"] = "de"
        out = io.StringIO()
        doctor.main([], out=out)
        self.assertIn("rex liegt nicht im PATH", out.getvalue())

    def fake_rex_whoami(self, answer, code=0):
        """A `rex` that answers `whoami --json` with this text and logs how it was called."""
        log = os.path.join(self.tmp, "rex-calls.log")
        reply = self.write(os.path.join(self.tmp, "whoami.json"), answer)
        if sys.platform == "win32":
            self.fake_bin("rex", f'@echo off\n>>"{log}" echo %*\ntype "{reply}"\nexit /b {code}\n')
        else:
            self.fake_bin("rex", f'#!/bin/sh\necho "$*" >> "{log}"\ncat "{reply}"\nexit {code}\n')
        return log

    def rex_check(self, **env):
        result = doctor.collect(dict(os.environ, **env))
        check = next(check for check in result["checks"] if check["name"] == "rex_session")
        return result["rex"], check

    def test_session_is_only_confirmed_for_the_own_block(self):
        # The case of the review: Rex answers with the (valid) session and an empty block id for a
        # block it does not know. That used to count as verified.
        place = {"REX_SESSION": "session:s1", "REX_WINDOW_ID": "window:w1", "REX_BLOCK": "block:mine"}
        for answer, verified in (
                ({"session_id": "session:s1", "window_id": "window:w1", "block_id": "block:mine"}, True),
                ({"session_id": "session:s1", "window_id": "", "block_id": ""}, False),
                ({"session_id": "session:s1", "block_id": "block:other"}, False),
                ({"session_id": "session:s1"}, False),
                ({}, False)):
            log = self.fake_rex_whoami(json.dumps(answer))
            rex, check = self.rex_check(**place)
            self.assertIs(rex["verified"], verified, answer)
            self.assertEqual(rex["in_session"], True)
            self.assertEqual(check["status"], "ok" if verified else "info", answer)
            if not verified:
                self.assertIn("does not know its block", check["detail"])
            with open(log, encoding="utf-8") as handle:
                self.assertEqual(set(handle.read().splitlines()), {"--autostart=false whoami --json"})
        # REX_BLOCK alone is enough when Rex confirms that block, also with a left-over session.
        self.fake_rex_whoami(json.dumps({"session_id": "session:today", "block_id": "block:mine"}))
        self.assertIs(self.rex_check(REX_BLOCK="block:mine")[0]["verified"], True)
        self.assertIs(self.rex_check(REX_BLOCK="block:mine", REX_SESSION="session:before")[0]["verified"], True)
        # Without REX_BLOCK there is only the session to go by.
        self.fake_rex_whoami(json.dumps({"session_id": "session:s1", "block_id": ""}))
        self.assertIs(self.rex_check(REX_SESSION="session:s1")[0]["verified"], True)
        self.fake_rex_whoami("{}")
        self.assertIs(self.rex_check(REX_SESSION="session:s1")[0]["verified"], False)

    def test_session_that_could_not_be_verified_is_not_reported_as_running(self):
        # No running server (the review took the socket away), an error, or no usable answer: unknown.
        place = {"REX_SESSION": "session:s1", "REX_BLOCK": "block:mine"}
        for answer, code in (("", 1), ("not json", 0), ("[]", 0)):
            self.fake_rex_whoami(answer, code)
            rex, check = self.rex_check(**place)
            self.assertIsNone(rex["verified"], (answer, code))
            self.assertEqual(check["status"], "info")
            self.assertIn("not verified", check["detail"])
            self.assertNotIn("Running inside a Rex session", check["detail"])
        out = io.StringIO()
        doctor.main([], env=dict(os.environ, **place), out=out)
        text = out.getvalue()
        self.assertIn("no running Rex server confirmed them (not verified)", text)
        self.assertNotIn("Running inside a Rex session.", text)
        os.environ["AH01_LANG"] = "de"
        from ah01 import i18n
        i18n.set_language("de")
        out = io.StringIO()
        doctor.main([], env=dict(os.environ, **place), out=out)
        self.assertIn("kein laufender Rex-Server hat sie bestätigt (nicht verifiziert)", out.getvalue())
        self.assertNotIn("Läuft in einer Rex-Session.", out.getvalue())
        # The block Rex does not know reads differently, in both languages.
        self.fake_rex_whoami(json.dumps({"session_id": "session:s1", "block_id": ""}))
        out = io.StringIO()
        doctor.main([], env=dict(os.environ, **place), out=out)
        self.assertIn("kennt seinen Block nicht", out.getvalue())
        self.assertNotIn("Läuft in einer Rex-Session.", out.getvalue())
        # And only a confirmed block is a session that is running.
        self.fake_rex_whoami(json.dumps({"session_id": "session:s1", "block_id": "block:mine"}))
        out = io.StringIO()
        doctor.main([], env=dict(os.environ, **place), out=out)
        self.assertIn("Läuft in einer Rex-Session.", out.getvalue())
        i18n.set_language("en")
        out = io.StringIO()
        doctor.main([], env=dict(os.environ, **place, AH01_LANG="en"), out=out)
        self.assertIn("Running inside a Rex session.", out.getvalue())
        # Through the real command line, as JSON.
        self.fake_rex_whoami(json.dumps({"session_id": "session:s1", "block_id": ""}))
        data = json.loads(self.cli("--doctor", "--json", env=place).stdout)
        self.assertEqual((data["rex"]["in_session"], data["rex"]["verified"]), (True, False))
        self.assertEqual(next(c["status"] for c in data["checks"] if c["name"] == "rex_session"), "info")

    def test_hooks_and_skill_are_seen_after_installing(self):
        for name in ("rex", "claude", "codex", "agy"):
            self.fake_bin(name)
        for kind in agents.SKILL_HOOK_AGENTS:
            installer.install_skill_to(installer.skill_dir(kind))
            installer.install_hooks_for(kind, launcher="/opt/tools/bin/ah01")
        result = doctor.collect()
        self.assertEqual({kind: info["status"] for kind, info in result["skills"].items()},
                         {kind: "current" for kind in agents.SKILL_HOOK_AGENTS})
        self.assertTrue(all(info["registered"] for info in result["hooks"].values()))
        self.assertEqual(result["hooks"]["claude"]["statusline"], "ours")
        self.assertIn("codex_hooks_feature", result["warnings"])  # config.toml does not enable hooks

    def test_permissions_are_checked_for_enabled_and_installed_clients_only(self):
        for name in ("rex", "claude", "codex"):
            self.fake_bin(name)
        config.init(enabled=["claude", "agy"])
        result = doctor.collect()
        self.assertTrue(result["ok"], result["failed"])
        self.assertEqual(result["permissions"], {"claude": installer.client_permissions_state("claude")})
        self.assertIn("permissions_claude", result["warnings"])
        self.assertIn("agent_agy", result["warnings"], "enabled but missing: this one warning is enough")
        self.assertEqual([c["name"] for c in result["checks"] if c["name"].startswith("permissions_")],
                         ["permissions_claude"])

    def test_permissions_report_in_both_languages(self):
        for name in ("rex", "claude", "codex", "agy"):
            self.fake_bin(name)
        config.init(enabled=["claude", "codex", "agy"])
        self.write(os.path.join(installer.codex_home(), "config.toml"), 'approval_policy = "never"\n')
        texts = {"en": ("autonomous permissions (YOLO) are not enabled", "autonomous permissions (YOLO) are enabled",
                        "stall on approval prompts", "Recommended guards"),
                 "de": ("Der autonome Modus (YOLO) ist nicht eingeschaltet", "Der autonome Modus (YOLO) ist eingeschaltet",
                        "an Bestätigungsdialogen hängenbleiben", "Empfohlene Schutzsperren")}
        for lang, (off, on, reason, guards) in texts.items():
            with self.subTest(lang=lang):
                result = self.cli("--lang", lang, "--doctor")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((result.stdout.count(off), result.stdout.count(on)), (3, 0))
                self.assertEqual((result.stdout.count(reason), result.stdout.count(guards)), (3, 2))
                for part in ('permissions.defaultMode = "bypassPermissions", skipDangerousModePermissionPrompt = true',
                             'sandbox_mode = "danger-full-access"', 'toolPermission = "always-proceed"',
                             installer.hook_file("claude"), installer.agy_settings_file(),
                             *installer.GUARD_RULES["claude"], *installer.GUARD_RULES["agy"]):
                    self.assertIn(part, result.stdout)
                self.assertNotIn('approval_policy = "never"', result.stdout, "only what is missing is named")
        self.write(installer.agy_settings_file(), '{"toolPermission": "always-proceed"}')
        for lang, (off, on, _, _) in texts.items():
            result = self.cli("--lang", lang, "--doctor")
            self.assertEqual((result.stdout.count(off), result.stdout.count(on)), (2, 1), lang)


class ClientPermissionsTest(IsolatedCase):
    """client_permissions_state: every setting has to be there, at the right place, with the right value."""

    def check(self, kind, path, cases):
        for text, missing in cases:
            with self.subTest(kind=kind, text=text):
                self.write(path, text)
                self.assertEqual(installer.client_permissions_state(kind),
                                 {"file": path, "autonomous": not missing, "missing": missing})

    def test_missing_and_unreadable_files(self):
        for kind, settings in installer.AUTONOMOUS_SETTINGS.items():
            state = installer.client_permissions_state(kind)
            self.assertEqual((state["autonomous"], state["missing"]), (False, [key for key, _ in settings]), kind)
            self.assertFalse(os.path.exists(state["file"]), "nothing is created")
            os.makedirs(state["file"])   # a folder in place of the file
            self.assertEqual(installer.client_permissions_state(kind), state)

    def test_claude_needs_both_settings(self):
        mode, skip = "permissions.defaultMode", "skipDangerousModePermissionPrompt"
        bypass = '"permissions": {"defaultMode": "bypassPermissions"}'
        self.check("claude", installer.hook_file("claude"), (
            ("{%s, \"%s\": true}" % (bypass, skip), []),
            ("{%s}" % bypass, [skip]),
            ("{%s, \"%s\": false}" % (bypass, skip), [skip]),
            ("{%s, \"%s\": \"true\"}" % (bypass, skip), [skip]),
            ("{%s, \"%s\": 1}" % (bypass, skip), [skip]),
            ('{"%s": true}' % skip, [mode]),
            ('{"%s": true, "permissions": {"defaultMode": "acceptEdits"}}' % skip, [mode]),
            ('{"%s": true, "permissions": ["bypassPermissions"]}' % skip, [mode]),
            ('{"%s": true, "defaultMode": "bypassPermissions"}' % skip, [mode]),
            ('{"%s": true, "%s": "bypassPermissions"}' % (skip, mode), [mode]),
            ("{ not json", [mode, skip]),
            ("[]", [mode, skip]),
            ("", [mode, skip])))

    def test_codex_counts_only_the_top_level(self):
        approval, sandbox = "approval_policy", "sandbox_mode"
        both = 'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n'
        self.check("codex", os.path.join(installer.codex_home(), "config.toml"), (
            (both, []),
            ('model = "x"\n' + both + "\n[features]\nhooks = true\n", []),
            ("  approval_policy='never'   # no prompts\nsandbox_mode\t=\t'danger-full-access'# full\n", []),
            (both.replace("\n", "\r\n") + "[tui]\r\n", []),
            ('notify = [\n  "tool",\n]\n' + both, []),
            ('developer_instructions = """\n[note]\n"""\n' + both, []),
            ("[features]\n" + both, [approval, sandbox]),
            ('[projects."/work"]\n' + both, [approval, sandbox]),
            ("  [features]\n" + both, [approval, sandbox]),
            ('approval_policy = "never"\n[features]\nsandbox_mode = "danger-full-access"\n', [sandbox]),
            ("# " + both, [approval]),
            ('developer_instructions = """\n%s"""\n' % both, [approval, sandbox]),
            ('approval_policy = "on-request"  # not "never"\nsandbox_mode = "workspace-write"\n', [approval, sandbox]),
            ("approval_policy = never\nsandbox_mode = true\n", [approval, sandbox]),
            ('my_approval_policy = "never"\nsandbox_mode_x = "danger-full-access"\n', [approval, sandbox]),
            ("", [approval, sandbox])))

    def test_codex_byte_order_mark_hides_neither_a_setting_nor_a_table(self):
        both = 'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n'
        path = os.path.join(installer.codex_home(), "config.toml")
        for end in ("\n", "\r\n"):
            self.check("codex", path, (
                ("\ufeff" + both.replace("\n", end), []),
                ("\ufeff" + ("[profiles.demo]\n" + both).replace("\n", end), ["approval_policy", "sandbox_mode"])))
            self.write(path, "\ufeff" + "[features]\nhooks = true\n".replace("\n", end))
            self.assertIs(installer.codex_hooks_enabled(), True)

    def test_codex_quotes_in_comments_and_text_in_strings_are_told_apart(self):
        approval, sandbox = "approval_policy", "sandbox_mode"
        both = 'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n'
        self.check("codex", os.path.join(installer.codex_home(), "config.toml"), (
            ('# Use """ for multiline instructions\ndeveloper_instructions = """\n' + both + '"""\n', [approval, sandbox]),
            ("# Use \'\'\' here\ndeveloper_instructions = \'\'\'\n" + both + "\'\'\'\n", [approval, sandbox]),
            ('# developer_instructions = """\n' + both + '# """\n', []),
            ("# it\'s \'\'\'\n" + both + "# \'\'\'\n", []),
            ('model = "a # b"  # say """\n' + both + '# """\n', []),
            ("model = \'\"\"\"\'\n" + both, []),
            ('model = "\'\'\'"\n' + both + "note = \"\'\'\'\"\n", []),
            ('developer_instructions = """\n# not a comment """\n' + both, []),
            ('developer_instructions = """a \\""" b\n' + both + '"""\n', [approval, sandbox]),
            ('developer_instructions = """a\n"quoted""""\n' + both, []),
            ("developer_instructions = \'\'\'\n\"\"\"\n\'\'\'\n" + both, []),
            ('developer_instructions = """\n' + both, [approval, sandbox]),
            ('notify = [\n  ["a", "]"],  # [\n  ["b"],\n]\n' + both, []),
            ("[[skills]]  # approval\n" + both, [approval, sandbox])))

    def test_codex_hooks_switch_is_read_in_its_toml_context(self):
        path = os.path.join(installer.codex_home(), "config.toml")
        for text, expected in (("[features]  # on\nhooks = true  # yes\n", True), ("[features]\nhooks = false\n", False),
                               ("[ features ]\nhooks=true\n[tui]\nhooks = false\n", True),
                               ('note = """\n[features]\nhooks = true\n"""\n', None), ("hooks = true\n", None),
                               ("[features]\n# hooks = true\n", None), ('[features]\nhooks = "true"\n', None)):
            with self.subTest(text=text):
                self.write(path, text)
                self.assertIs(installer.codex_hooks_enabled(), expected)

    def test_powershell_guards_are_only_recommended_on_native_windows(self):
        for windows in (False, True):
            with mock.patch.object(installer._platform, "IS_WINDOWS", windows):
                rules = installer.guard_rules("claude")
                self.assertEqual(rules[:3], installer.GUARD_RULES["claude"])
                self.assertEqual(rules[3:], ("PowerShell(rex server stop*)", "PowerShell(rex server restart*)",
                                             "PowerShell(ah01 --park*)") if windows else ())
                self.assertEqual((installer.guard_rules("agy"), installer.guard_rules("codex")),
                                 (installer.GUARD_RULES["agy"], ()))

    def test_agy_needs_always_proceed(self):
        path = os.path.join(self.home, ".gemini", "antigravity-cli", "settings.json")
        self.assertEqual(installer.agy_settings_file(), path)
        self.check("agy", path, (
            ('{"toolPermission": "always-proceed", "colorScheme": "dark"}', []),
            ('{"toolPermission": "request-review"}', ["toolPermission"]),
            ('{"permissions": {"toolPermission": "always-proceed"}}', ["toolPermission"]),
            ("{}", ["toolPermission"]),
            ("{ not json", ["toolPermission"])))

    @unittest.skipIf(sys.platform == "win32", "symlinks need extra rights on Windows")
    def test_linked_config_is_followed(self):
        target = self.write(os.path.join(self.tmp, "dotfiles", "agy.json"), '{"toolPermission": "always-proceed"}')
        path = installer.agy_settings_file()
        os.makedirs(os.path.dirname(path))
        os.symlink(target, path)
        self.assertTrue(installer.client_permissions_state("agy")["autonomous"])


class UpdateAgentsCliTest(NoSystemAgents):
    """Only the parts that never look for an agent CLI run as a real `ah01` process here: the rest of
    --update-agents is covered with fake agents in test_updater.py."""

    def test_usage_and_help(self):
        for argv in (("--update-agents", "--bogus"), ("--update-agents", "--agent", "vim"), ("--update-agents", "--agent")):
            result = self.cli(*argv)
            self.assertEqual(result.returncode, 2, argv)
            self.assertNotIn("Traceback", result.stderr)
        result = self.cli("--update-agents", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--check", result.stdout)
        german = self.cli("--lang", "de", "--update-agents", "--help")
        self.assertIn("Aktualisiert die Agenten-CLIs", german.stdout)

    def test_init_auto_update_and_config(self):
        result = self.cli("--config")
        self.assertIn("agent updates:           off, by hand with ah01 --update-agents", result.stdout)
        result = self.cli("--init", "--auto-update", "on")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(config.load().auto_update)
        self.assertIn("agent updates:           before each start (checks every 6 h, timeout 120 s)", result.stdout)
        data = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(data["updates"], {"auto_update": True, "check_interval_hours": 6, "timeout_seconds": 120})
        self.assertEqual(self.cli("--init", "--auto-update=off").returncode, 0)
        config._cache.clear()
        self.assertFalse(config.load().auto_update)
        result = self.cli("--init", "--auto-update", "maybe")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--auto-update expects on or off", result.stderr)
        german = self.cli("--lang", "de", "--config")
        self.assertIn("Agenten-Updates:         aus, von Hand mit ah01 --update-agents", german.stdout)


    def test_init_asd_ste100_and_config(self):
        result = self.cli("--config")
        self.assertIn("  ASD-STE100 style:        off (on: ah01 --init --asd-ste100 on)\n", result.stdout)
        self.assertIs(json.loads(self.cli("--config", "--json").stdout)["asd_ste100"], False)
        result = self.cli("--init", "--asd-ste100", "on")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("  ASD-STE100 style:        on, short and clear answers (off: ah01 --init --asd-ste100 off)",
                      result.stdout)
        config._cache.clear()
        self.assertTrue(config.load().asd_ste100)
        self.assertIs(json.loads(self.cli("--config", "--json").stdout)["asd_ste100"], True)
        german = self.cli("--lang", "de", "--config")
        self.assertIn("  ASD-STE100-Stil:         an, kurze und klare Antworten (aus: ah01 --init --asd-ste100 off)",
                      german.stdout)
        self.assertEqual(self.cli("--init", "--handover-threshold", "70").returncode, 0)
        config._cache.clear()
        self.assertTrue(config.load().asd_ste100, "an --init without the option keeps it")
        self.assertEqual(self.cli("--init", "--asd-ste100=off").returncode, 0)
        config._cache.clear()
        self.assertFalse(config.load().asd_ste100)
        german = self.cli("--lang", "de", "--config")
        self.assertIn("  ASD-STE100-Stil:         aus (an: ah01 --init --asd-ste100 on)", german.stdout)
        result = self.cli("--init", "--asd-ste100", "maybe")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--asd-ste100 expects on or off", result.stderr)
        self.assertIn("--asd-ste100 erwartet on oder off",
                      self.cli("--lang", "de", "--init", "--asd-ste100", "maybe").stderr)
        for lang, words in (("en", "--asd-ste100 switches the style rule"), ("de", "--asd-ste100 schaltet die Stilregel")):
            self.assertIn(words, self.cli("--lang", lang, "--help").stdout)


class InitTest(NoSystemAgents):
    def test_full_wish_list_without_questions(self):
        for name in ("claude", "codex"):
            self.fake_bin(name)
        result = self.cli("--init", "--lang", "en", "--agents", "claude,codex", "--conductor", "claude",
                          "--quota-limit", "claude=75", "--quota-limit", "codex=85", "--handover-threshold", "65",
                          "--session-limit", "claude=80", "--session-limit=codex=none",
                          "--worker-rotation", "60", "--install-skill", "--install-hooks", stdin="")
        self.assertEqual(result.returncode, 0, result.stderr)
        cfg = config.load()
        self.assertEqual((cfg.enabled_agents, cfg.conductor, cfg.quota_limit("claude"), cfg.handover_percent),
                         (("claude", "codex"), "claude", 75, 65))
        self.assertEqual((cfg.session_limit("claude"), cfg.session_limit("codex"), cfg.session_limit("agy")),
                         (80, None, None))
        self.assertIn("5h session limits (%):   claude 80, codex none", result.stdout)
        for kind in ("claude", "codex"):
            self.assertTrue(os.path.isfile(os.path.join(installer.skill_dir(kind), "SKILL.md")))
            self.assertTrue(installer.hook_registered(kind))
        self.assertFalse(os.path.exists(installer.skill_dir("agy")))
        self.assertFalse(installer.hook_registered("agy"))
        self.assertNotIn("Codex is a strong worker", result.stdout)

    def test_broken_hook_config_fails_the_whole_init(self):
        self.fake_bin("claude")
        broken = self.write(installer.hook_file("claude"), '{"hooks": {broken')
        result = self.cli("--init", "--agents", "claude,codex", "--install-hooks", "--json")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertIs(data["ok"], False)
        self.assertEqual(data["failed"], ["hooks.claude"])
        self.assertEqual((data["hooks"]["claude"]["status"], data["hooks"]["codex"]["status"]),
                         ("error", "installed"))
        with open(broken, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), '{"hooks": {broken', "the broken file stays exactly as it was")
        self.assertFalse(os.path.exists(broken + ".bak-ah01"))
        self.assertTrue(config.load().exists, "the config itself is written")
        text = self.cli("--init", "--agents", "claude", "--install-hooks")
        self.assertEqual(text.returncode, 1)
        self.assertIn("Setup incomplete, not installed: hooks.claude", text.stderr)

    def test_skipped_skill_target_fails_the_whole_init(self):
        elsewhere = os.path.join(self.tmp, "maintained-elsewhere")
        os.makedirs(elsewhere)
        os.makedirs(os.path.dirname(installer.skill_dir("claude")))
        os.symlink(elsewhere, installer.skill_dir("claude"))
        result = self.cli("--init", "--agents", "claude,codex", "--install-skill", "--json")
        data = json.loads(result.stdout)
        self.assertEqual((result.returncode, data["ok"], data["failed"]), (1, False, ["skills.claude"]))
        self.assertEqual(os.listdir(elsewhere), [])
        self.assertTrue(os.path.isfile(os.path.join(installer.skill_dir("codex"), "SKILL.md")))

    def test_init_without_failures_reports_ok(self):
        result = self.cli("--init", "--agents", "claude", "--install-hooks", "--install-skill", "--json")
        data = json.loads(result.stdout)
        self.assertEqual((result.returncode, data["ok"], data["failed"]), (0, True, []))

    def test_first_init_enables_what_is_installed(self):
        self.fake_bin("claude")
        self.fake_bin("agy")
        result = self.cli("--init", "--json")
        data = json.loads(result.stdout)
        # The subprocess also sees CLIs in the usual system locations, so ask the unpatched lookup.
        agents._CANDIDATES = self._candidates
        expected = [kind for kind in agents.DEFAULT_ENABLED_AGENTS if agents.find_agent_binary(kind)]
        self.assertIn("agy", expected)
        self.assertIn("claude", expected)
        self.assertEqual(data["config"]["enabled_agents"], expected)
        self.assertEqual(data["conductor"], "agy")
        self.assertTrue(data["created"])

    def test_codex_conductor_prints_a_note_but_is_accepted(self):
        self.fake_bin("codex")
        self.fake_bin("claude")
        result = self.cli("--init", "--agents", "codex,claude", "--conductor", "codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("not recommended as a native conductor", result.stdout)
        self.assertEqual(config.load().conductor, "codex")
        german = self.cli("--init", "--lang", "de")
        self.assertIn("nicht empfohlen", german.stdout)
        self.assertEqual(config.load().language, "de")

    def test_bad_values_exit_2_and_write_nothing(self):
        for args in (["--agents", "gpt"], ["--conductor", "nobody"], ["--quota-limit", "claude"],
                     ["--session-limit", "claude"], ["--session-limit", "claude=soon"],
                     ["--session-limit", "claude=140"], ["--session-limit", "gpt=50"],
                     ["--handover-threshold", "abc"], ["--handover-threshold", "140"], ["--bogus"]):
            result = self.cli("--init", *args)
            self.assertEqual(result.returncode, 2, args)
            self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(os.path.exists(self.config_file))

    def test_agy_window_is_shown_and_preserved_on_update(self):
        result = self.cli("--init", "--agy-window-tokens", "384000")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("384000 tokens", result.stdout)
        updated = self.cli("--init", "--lang", "de")
        self.assertEqual(updated.returncode, 0, updated.stderr)
        self.assertIn("384000 Tokens", updated.stdout)
        for value in ("999", "2.5", "true"):
            with self.subTest(value=value):
                invalid = self.cli("--init", "--lang", "de", "--agy-window-tokens", value)
                self.assertEqual(invalid.returncode, 2)
                self.assertIn("--agy-window-tokens erwartet eine ganze Zahl ab 1000", invalid.stderr)
        self.assertIn("384000 tokens", self.cli("--config", "--lang", "en").stdout)
        self.assertEqual(json.loads(self.cli("--config", "--json").stdout)["agy_window_tokens"], 384000)

    def test_config_command(self):
        self.cli("--init", "--agents", "claude", "--quota-limit", "claude=none", "--handoff-threshold", "70")
        shown = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual((shown["enabled_agents"], shown["quota_limits"]["claude"], shown["handover_percent"]),
                         (["claude"], None, 70))
        self.assertEqual(self.cli("--config", "--path").stdout.strip(), self.config_file)
        self.assertIn("claude", self.cli("--config").stdout)
        # The 5 hour limits: defaults in a config that was written without the option, shown in text
        # and JSON, kept by a later --init and changed by --session-limit.
        self.assertEqual(shown["session_limits"], {"claude": 90, "codex": 90, "agy": None})
        self.assertIn("  5h session limits (%):   claude 90\n", self.cli("--config").stdout)
        self.assertIn("  5h-Grenzen (%):          claude 90\n", self.cli("--lang", "de", "--config").stdout)
        changed = json.loads(self.cli("--init", "--session-limit", "claude=85", "--session-limit", "agy=none",
                                      "--json").stdout)
        self.assertEqual(changed["config"]["session_limits"], {"claude": 85, "codex": 90, "agy": None})
        self.assertEqual(changed["config"]["quota_limits"]["claude"], None, "the weekly limit is untouched")
        self.cli("--init", "--handover-threshold", "66")
        shown = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual((shown["session_limits"]["claude"], shown["handover_percent"]), (85, 66))
        wrong = self.cli("--init", "--session-limit", "claude")
        self.assertEqual(wrong.returncode, 2)
        self.assertIn("--session-limit expects AGENT=PERCENT or AGENT=none", wrong.stderr)

    def test_config_shows_the_default_roles(self):
        shown = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(shown["roles"], config.DEFAULT_ROLES)
        self.assertEqual(list(shown["roles"]), list(config.DEFAULT_ROLES))   # in the order of the file
        english = self.cli("--config").stdout.splitlines()
        start = english.index("  roles (preferred agent per kind of task, edit [roles] in config.toml):")
        self.assertEqual(english[start + 1:], [
            "    code:                claude (large structured code, components, refactoring, build pipelines)",
            "    backend_and_infra:   codex (backend, shell, servers, DNS, infrastructure)",
            "    review_and_security: codex (cross-model code, tech & security review only; not design/copy; claude or agy when codex built)",
            "    design_and_copy:     agy, claude, codex (design, UX, image & content review, art direction, layout, natural writing, editing; mix vendors instead of always the same model)",
            "    images:              agy, codex (claude does not generate images)",
            "    research:            any enabled agent with free quota"])
        german = self.cli("--lang", "de", "--config").stdout.splitlines()
        start = german.index("  Rollen (bevorzugter Agent je Aufgabenart, [roles] in config.toml bearbeiten):")
        self.assertEqual(german[start + 1:], english[-6:])   # the entries are the user's text, never translated
        readme_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")
        with open(readme_path, encoding="utf-8") as handle:
            readme = handle.read()
        for key, value in config.DEFAULT_ROLES.items():
            self.assertIn(f'{key} = "{value}"', readme)

    def test_roles_of_the_user_survive_init_and_show_up_in_config(self):
        self.assertEqual(self.cli("--init", "--agents", "claude,codex").returncode, 0)
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        start, end = text.index("[roles]"), text.index("[context]")
        self.write(self.config_file, text[:start] + '[roles]\ncode = "codex"\nmobile = "claude (Swift)"\n'
                                                    'docs = ["agy", "claude"]\nbroken = 7\n\n' + text[end:])
        expected = {"code": "codex", "mobile": "claude (Swift)", "docs": "agy, claude"}
        shown = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(shown["roles"], expected)
        self.assertEqual(len(shown["warnings"]), 1)
        text = self.cli("--config").stdout
        for line in ("    code:   codex", "    mobile: claude (Swift)", "    docs:   agy, claude"):
            self.assertIn(line, text.splitlines())
        self.assertIn("Warning: roles.broken = 7 must be a non-empty string", text)
        self.assertNotIn("backend_and_infra", text)
        result = self.cli("--init", "--worker-rotation", "55", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual((data["changed"], data["config"]["roles"], data["config"]["warnings"]),
                         (True, expected, []))
        again = self.cli("--init")
        self.assertIn("Config unchanged", again.stdout)
        self.assertIn("    mobile: claude (Swift)", again.stdout.splitlines())
        self.assertEqual(json.loads(self.cli("--config", "--json").stdout)["roles"], expected)


class SkillTest(IsolatedCase):
    def test_install_into_any_directory_without_touching_home(self):
        target = os.path.join(self.tmp, "skill-out")
        result = self.cli("--install-skill", "--dir", target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(os.listdir(target)),
                         ["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SKILL.md", "SYSTEM_AND_OPS.md"])
        self.assertEqual(os.listdir(self.home), [])
        with open(os.path.join(target, "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("---\nname: ah01\n"))
        self.assertIn("You conduct visible Rex agent panes", text)

    def test_handbook_starts_with_the_get_ready_rule(self):
        for lang, markers in (
                ("en", ("▶ Conductor: get ready", "two lines at most", "No repo scan", "no other runs")),
                ("de", ("▶ Dirigent bereitmachen", "max. 2 Zeilen", "Kein Repo-Scan", "keine anderen Läufe"))):
            with open(cards.skill_file(lang), encoding="utf-8") as handle:
                start = handle.read().split("## 1.", 1)[0]
            for marker in markers:
                self.assertIn(marker, start, lang)

    def test_handbook_teaches_the_live_board_in_both_languages(self):
        from ah01 import board as board_mod
        from ah01 import i18n
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        for lang, chapters in (("en", ("## 2. Work cycle", "## 7. Board, file bus and status values",
                                       "## 9. Command reference")),
                               ("de", ("## 2. Arbeitszyklus", "## 7. Board, Datei-Bus und Status-Werte",
                                       "## 9. Befehlsreferenz"))):
            target = os.path.join(self.tmp, f"skill-{lang}")
            self.cli("--lang", lang, "--install-skill", "--dir", target)
            with open(os.path.join(target, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            starts = [text.index(chapter) for chapter in chapters]
            cycle = text[starts[0]:text.index("## 3.")]
            board = text[starts[1]:text.index("## 8.")]
            for part in (cycle, board):
                self.assertIn("⟳", part, lang)
            for word in ("ah01 --board", "ah01 --board --help", "- [?]", "- [x]", "- [ ]"):
                self.assertIn(word, board, (lang, word))
            i18n.set_language(lang)
            cli_help = board_mod.help_text()
            for word in ("ah01 --board --open-pane", "ah01 --board list", "ah01 --board add",
                         "ah01 --board check", "ah01 --board uncheck"):
                self.assertIn(word, cli_help, (lang, word))

    def test_handbook_teaches_roles_model_levels_and_transparency_in_both_languages(self):
        for lang, words in (
                ("en", ("`[roles]` wins", "`--model`, `--effort` per worker deliberately by difficulty", "local models/GPU workers max 1 at once",
                        "1 sentence/spawn: agent, model, level, why",
                        "deviate only if disabled, missing, over quota or lacking a tool")),
                ("de", ("`[roles]` hat Vorrang", "`--model`, `--effort` bewusst nach Schwere", "lokale/GPU-Worker max. 1 gleichzeitig",
                        "1 Satz/Start: Agent, Modell, Stufe, Grund",
                        "abweichen nur begründet (deaktiviert, fehlt, Quota, Werkzeug)"))):
            target = os.path.join(self.tmp, f"skill-roles-{lang}")
            self.cli("--lang", lang, "--install-skill", "--dir", target)
            with open(os.path.join(target, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            intro = text[:text.index("## 1.")]
            chapter = text[text.index("## 4."):text.index("## 5.")]
            for word in ("ah01 --config", "ah01 --help"):
                self.assertIn(word, intro, (lang, word))
            for word in ("ah01 --quota", "ah01 --models", "`agy`", "`claude`", "`codex`", *words):
                self.assertIn(word, chapter, (lang, word))
            # Nothing else was cut: board, handover, successor and park are still taught.
            for word in ("--park", "--resume-all", "--handover", "--board", "--successor"):
                self.assertIn(word, text, (lang, word))

    def test_web_ui_profile_names_general_image_checks(self):
        for lang, gone, kept, preamble_kept in (
                ("en", ("double boards", "collage", "stamp-sized"),
                 ("clean crop and visible detail", "approved template", "user look first, hardening second"),
                 ("unrelated industries", "duplicate menus", "earlier brainstorming", "staged dummy runs")),
                ("de", ("Doppel-Boards", "Kollagekanten", "Briefmarken"),
                 ("sauberer Zuschnitt und sichtbare Details", "freigegebene Vorlage", "erst Nutzer-Sichtung, dann Härtung"),
                 ("fremden Branchen", "doppelte Menüs", "älteres Brainstorming", "gestellten Scheinläufe"))):
            target = os.path.join(self.tmp, f"profiles-{lang}")
            self.cli("--lang", lang, "--install-skill", "--dir", target)
            with open(os.path.join(target, "REVIEW_PROFILES.md"), encoding="utf-8") as handle:
                text = handle.read()
            profile = text[text.index(": web-ui\n"):]
            profile = profile[:profile.index("\n## ")]
            # Skill diet: four short points since v0.3.0, the shared gates live once in the preamble.
            self.assertEqual(len(re.findall(r"^- ", profile, re.M)), 4, lang)
            for phrase in kept:
                self.assertIn(phrase, profile, (lang, phrase))
            head = text[:text.index("\n## ")]
            for phrase in preamble_kept:
                self.assertIn(phrase, head, (lang, phrase))
            for phrase in gone:
                self.assertNotIn(phrase, text, (lang, phrase))

    def test_handbook_and_profiles_teach_change_scoped_checks_in_both_languages(self):
        expected = {
            "en": {"levels": ("**Base check**", "**Area checks**", "**Full run**",
                              "touched areas only", "before release"),
                   "r4": ("No new full test of approved states on merge/deploy", "backup + short live smoke"),
                   "template": "## 1. Goal (touched areas, targeted checks)",
                   "preamble": ("**Rule 1: proportionality, no review circus.**",
                                "`git diff`, the task and the base check from `brief.md`", "before a release",
                                "Re-checks cover only the open defects"),
                   "code": ("Run the tests that fit the diff plus the base check",),
                   "app-build": ("only the check runs of the changed areas", "filter check scripts to the changed view"),
                   "web-ui": ("Changed views for real", "quick smoke of direct neighbours")},
            "de": {"levels": ("**Basis-Check**", "**Bereichs-Checks**", "**Gesamtlauf**",
                              "nur Berührtes", "vor Release"),
                   "r4": ("Abgenommene Stände bei Merge/Deploy nicht erneut voll testen", "Backup + kurzer Live-Smoke"),
                   "template": "## 1. Ziel (berührte Bereiche, gezielte Checks)",
                   "preamble": ("**Regel 1: Verhältnismäßigkeit, kein Prüf-Zirkus.**",
                                "`git diff`, Auftrag und Basis-Check aus `brief.md`", "vor Release",
                                "Nachprüfung nur der offenen Mängel"),
                   "code": ("Die zum Diff passenden Tests plus Basis-Check",),
                   "app-build": ("nur die Prüfläufe der geänderten Bereiche", "Prüfskripte auf die geänderte Ansicht filtern"),
                   "web-ui": ("Geänderte Ansichten echt im Browser", "schneller Smoke der direkten Nachbarn")}}
        for lang, want in expected.items():
            target = os.path.join(self.tmp, f"skill-scope-{lang}")
            self.cli("--lang", lang, "--install-skill", "--dir", target)
            with open(os.path.join(target, "SKILL.md"), encoding="utf-8") as handle:
                text = handle.read()
            brief = text[text.index("## 3."):text.index("## 4.")]
            for word in want["levels"]:
                self.assertIn(word, brief, (lang, word))
            rule = [line for line in text.splitlines() if line.startswith("- **R4 ")]
            for word in want["r4"]:
                self.assertIn(word, rule[0], (lang, word))
            self.assertIn(want["template"], text[text.index("## 7."):text.index("## 8.")], lang)

            with open(os.path.join(target, "REVIEW_PROFILES.md"), encoding="utf-8") as handle:
                profiles = handle.read()
            preamble = profiles[:profiles.index("\n## ")]
            scope = [part for part in preamble.split("\n\n") if part.startswith(want["preamble"][0])]
            self.assertEqual(len(scope), 1, lang)
            for word in want["preamble"]:
                self.assertIn(word, scope[0], (lang, word))
            for profile in ("code", "app-build", "web-ui"):
                section = profiles[profiles.index(f": {profile}\n"):].split("\n## ")[0]
                for word in want[profile]:
                    self.assertIn(word, section, (lang, profile, word))
            # The protection rules next to it are still there.
            for word in ("QUESTION" if lang == "en" else "RÜCKFRAGE", "git status", "`brief.md`"):
                self.assertIn(word, profiles, (lang, word))

    def test_german_handbook(self):
        target = os.path.join(self.tmp, "skill-de")
        self.cli("--lang", "de", "--install-skill", "--dir", target)
        with open(os.path.join(target, "SKILL.md"), encoding="utf-8") as handle:
            self.assertIn("# ah01: Agenten in Rex dirigieren", handle.read())
        with open(os.path.join(target, "DESIGN_AND_CONTENT.md"), encoding="utf-8") as handle:
            self.assertIn("Leitfaden für Design", handle.read())
        with open(os.path.join(target, "REVIEW_PROFILES.md"), encoding="utf-8") as handle:
            self.assertIn("Prüfprofile", handle.read())

    def test_targets_follow_home(self):
        result = self.cli("--install-skill", "--target", "all", "--json")
        data = json.loads(result.stdout)
        self.assertEqual(data["claude"]["dir"], os.path.join(self.home, ".claude", "skills", "ah01"))
        self.assertEqual(data["codex"]["dir"], os.path.join(self.home, ".codex", "skills", "ah01"))
        self.assertEqual(data["agy"]["dir"], os.path.join(self.home, ".gemini", "config", "skills", "ah01"))
        self.assertTrue(all(item["status"] == "installed" for item in data.values()))
        again = json.loads(self.cli("--install-skill", "--target", "claude", "--json").stdout)
        self.assertEqual(again["claude"]["status"], "unchanged")

    def test_existing_file_is_backed_up_and_symlink_is_left_alone(self):
        target = installer.skill_dir("claude")
        self.write(os.path.join(target, "SKILL.md"), "my own notes\n")
        result = installer.install_skill_to(target)
        self.assertEqual(result["status"], "updated")
        with open(os.path.join(target, "SKILL.md.bak"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "my own notes\n")
        elsewhere = os.path.join(self.tmp, "maintained-elsewhere")
        self.write(os.path.join(elsewhere, "SKILL.md"), "someone else's skill\n")
        link = installer.skill_dir("codex")
        os.makedirs(os.path.dirname(link))
        os.symlink(elsewhere, link)
        skipped = self.cli("--install-skill", "--target", "codex")
        self.assertEqual(skipped.returncode, 1)
        with open(os.path.join(elsewhere, "SKILL.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "someone else's skill\n")
        self.assertEqual(installer.install_skill_to(link, force=True)["status"], "updated")

    WINDOWS_1252 = b"Eigene \xe4nderung\n"   # "Eigene änderung" as Windows-1252: no valid UTF-8

    def raw(self, path, data=None):
        if data is None:
            with open(path, "rb") as handle:
                return handle.read()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def packaged(self, name="SKILL.md", lang="en"):
        return self.raw(installer.packaged_skill(lang)[name])

    def test_existing_file_that_is_no_utf8_is_backed_up_byte_for_byte(self):
        folder = installer.skill_dir("claude")
        target = self.raw(os.path.join(folder, "SKILL.md"), self.WINDOWS_1252)
        os.chmod(target, 0o600)
        self.assertEqual(installer.skill_status("claude")["status"], "differs")   # there, not "missing"
        result = self.cli("--install-skill", "--target", "claude", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)["claude"]
        self.assertEqual((data["status"], data["files"]),
                         ("updated", list(installer.INSTALLED_FILES)))
        self.assertEqual(self.raw(target + ".bak"), self.WINDOWS_1252)            # not one byte is lost
        if sys.platform != "win32":
            self.assertEqual(self.mode(target + ".bak"), 0o600)
        if sys.platform != "win32":
            self.assertEqual(self.mode(target), 0o600)
        self.assertEqual(self.raw(target), self.packaged())
        self.assertEqual(sorted(os.listdir(folder)),
                         ["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SKILL.md", "SKILL.md.bak",
                          "SYSTEM_AND_OPS.md"])
        self.assertEqual(installer.skill_status("claude")["status"], "current")

    def test_second_install_in_another_language_keeps_the_copy_of_my_own_file(self):
        folder = installer.skill_dir("claude")
        target = self.raw(os.path.join(folder, "SKILL.md"), self.WINDOWS_1252)
        os.chmod(target, 0o600)
        self.assertEqual(self.cli("--install-skill", "--target", "claude").returncode, 0)
        self.assertEqual(self.raw(target), self.packaged())
        german = self.cli("--lang", "de", "--install-skill", "--target", "claude", "--json")
        self.assertEqual(german.returncode, 0, german.stderr)
        self.assertEqual(json.loads(german.stdout)["claude"]["status"], "updated")
        self.assertEqual(self.raw(target), self.packaged(lang="de"))
        self.assertNotEqual(self.packaged(lang="de"), self.packaged())
        self.assertEqual(self.raw(target + ".bak"), self.WINDOWS_1252)     # still my text, not the English handbook
        if sys.platform != "win32":
            self.assertEqual(self.mode(target + ".bak"), 0o600)
        self.assertEqual(self.cli("--install-skill", "--target", "claude").returncode, 0)   # and back again
        self.assertEqual(self.raw(target + ".bak"), self.WINDOWS_1252)
        if sys.platform != "win32":
            self.assertEqual(self.mode(target + ".bak"), 0o600)
        # The other files had no copy yet: there the English text ah01 replaced is kept, as before.
        self.assertEqual(sorted(os.listdir(folder)),
                         ["DESIGN_AND_CONTENT.md", "DESIGN_AND_CONTENT.md.bak",
                          "REVIEW_PROFILES.md", "REVIEW_PROFILES.md.bak", "SKILL.md", "SKILL.md.bak",
                          "SYSTEM_AND_OPS.md", "SYSTEM_AND_OPS.md.bak"])

    def test_packaged_file_without_a_copy_and_my_own_file_are_still_kept(self):
        folder = os.path.join(self.tmp, "skill-switch")
        self.assertEqual(installer.install_skill_to(folder)["status"], "installed")
        target = os.path.join(folder, "SKILL.md")
        self.assertEqual(installer.install_skill_to(folder, lang="de")["status"], "updated")
        self.assertEqual(self.raw(target + ".bak"), self.packaged())       # no copy yet: the English text is kept
        self.raw(target, b"my own second version\n")
        self.assertEqual(installer.install_skill_to(folder, lang="de")["status"], "updated")
        self.assertEqual(self.raw(target + ".bak"), b"my own second version\n")   # my own file always is

    def test_existing_file_that_cannot_be_kept_is_never_replaced(self):
        # Each case: something is at the place of SKILL.md that cannot be read or cannot be copied.
        def blocked_backup(target):
            self.raw(target, self.WINDOWS_1252)
            os.makedirs(target + ".bak")           # the copy cannot be written: a folder is in its place

        def a_folder(target):
            os.makedirs(target)

        def a_dangling_link(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.symlink(os.path.join(self.tmp, "gone.md"), target)

        def unreadable(target):
            self.raw(target, self.WINDOWS_1252)
            os.chmod(target, 0)

        cases = [("codex", blocked_backup), ("agy", a_folder), ("claude", a_dangling_link)]
        if hasattr(os, "geteuid") and os.geteuid() != 0:                       # root reads every file
            cases.append(("claude", unreadable))
        for kind, prepare in cases:
            folder = installer.skill_dir(kind)
            shutil.rmtree(os.path.dirname(folder), ignore_errors=True)
            target = os.path.join(folder, "SKILL.md")
            prepare(target)
            before = os.lstat(target)
            with self.assertRaises(OSError, msg=prepare.__name__):
                installer.install_skill_to(folder)
            after = os.lstat(target)
            self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                             (before.st_ino, before.st_size, before.st_mtime_ns), prepare.__name__)
            result = self.cli("--install-skill", "--target", kind, "--json")
            self.assertEqual(result.returncode, 1, prepare.__name__)
            data = json.loads(result.stdout)[kind]
            self.assertEqual(data["status"], "error", prepare.__name__)
            self.assertIn("Left untouched", data["note"])
            self.assertEqual(os.lstat(target).st_ino, before.st_ino, prepare.__name__)
            self.assertEqual([name for name in os.listdir(folder) if name.endswith(".tmp")], [])
            self.assertEqual(installer.skill_status(kind)["status"], "differs", prepare.__name__)
            self.assertEqual(installer.read_receipt(), {}, "a failed installation is not noted")
            if prepare is unreadable:
                os.chmod(target, 0o600)
                self.assertEqual(self.raw(target), self.WINDOWS_1252)
            if prepare is blocked_backup:
                self.assertEqual(self.raw(target), self.WINDOWS_1252)

    def test_failed_target_does_not_stop_the_other_targets(self):
        os.makedirs(os.path.join(installer.skill_dir("claude"), "SKILL.md"))
        result = self.cli("--install-skill", "--target", "claude,codex", "--json")
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertEqual((data["claude"]["status"], data["codex"]["status"]), ("error", "installed"))
        self.assertEqual(installer.read_receipt(), {installer.skill_dir("codex"): "codex"})

    def test_text_that_only_differs_in_its_line_endings_is_kept_as_it_was(self):
        folder = installer.skill_dir("claude")
        windows = self.packaged().replace(b"\n", b"\r\n")
        target = self.raw(os.path.join(folder, "SKILL.md"), windows)
        self.assertEqual(installer.skill_status("claude")["status"], "differs")
        self.assertEqual(installer.install_skill_to(folder)["status"], "updated")
        self.assertEqual(self.raw(target + ".bak"), windows)

    # -- The receipt and --uninstall-skill -----------------------------------

    def receipt(self):
        with open(os.path.join(self.state, "installed-skills.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def test_install_notes_where_it_wrote_and_nothing_else(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        self.assertEqual(installer.read_receipt(), {})
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        path = os.path.join(self.state, "installed-skills.json")
        self.assertEqual(installer.receipt_file(), path)
        self.assertEqual(self.receipt(), {"schema_version": 1,
                                          "skills": {installer.skill_dir("codex"): {"agent": "codex"}}})
        if sys.platform != "win32":
            self.assertEqual(self.mode(path), 0o600)
        self.assertEqual(self.cli("--install-skill", "--dir", os.path.join(self.tmp, "anywhere")).returncode, 0)
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)       # unchanged
        self.assertEqual(installer.read_receipt(), {installer.skill_dir("codex"): "codex"})
        self.assertEqual(self.cli("--init", "--agents", "claude,agy", "--install-skill").returncode, 0)
        self.assertEqual(installer.read_receipt(), {installer.skill_dir(kind): kind for kind in ("agy", "claude", "codex")})
        if sys.platform != "win32":
            self.assertEqual(self.mode(path), 0o600)

    def test_broken_receipt_counts_as_nothing_noted(self):
        for text in ("{ not json", "[]", json.dumps({"skills": {"relative/path": {"agent": "claude"},
                                                                "/abs": {"agent": "somebody"}, "/x": "claude"}})):
            self.write(installer.receipt_file(), text)
            self.assertEqual(installer.read_receipt(), {}, text)

    def test_uninstall_takes_only_what_install_put_there(self):
        # Installed for Codex only. Under Claude lies a copy somebody put there by hand, byte for byte
        # the packaged handbook: the version is the same, but ah01 never installed for Claude.
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        by_hand = self.raw(os.path.join(installer.skill_dir("claude"), "SKILL.md"), self.packaged())
        profiles = self.raw(os.path.join(installer.skill_dir("claude"), "REVIEW_PROFILES.md"),
                            self.packaged("REVIEW_PROFILES.md"))
        before = (os.stat(by_hand).st_ino, os.stat(by_hand).st_mtime_ns)
        result = self.cli("--uninstall-skill", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(list(data["skills"]), ["codex"])
        self.assertEqual((data["skills"]["codex"]["status"], data["skills"]["codex"]["files"]),
                         ("removed", list(installer.INSTALLED_FILES)))
        self.assertFalse(os.path.exists(installer.skill_dir("codex")), "the emptied folder is gone")
        self.assertTrue(os.path.isdir(os.path.dirname(installer.skill_dir("codex"))), "only the ah01 folder goes")
        self.assertEqual(self.raw(by_hand), self.packaged())
        self.assertEqual(self.raw(profiles), self.packaged("REVIEW_PROFILES.md"))
        self.assertEqual((os.stat(by_hand).st_ino, os.stat(by_hand).st_mtime_ns), before)
        self.assertFalse(os.path.exists(installer.receipt_file()), "the receipt is settled")
        # Now nothing is noted any more: nothing goes, and the user is told how to name an agent.
        again = self.cli("--uninstall-skill")
        self.assertEqual((again.returncode, again.stderr), (0, ""))
        self.assertIn("nothing was removed", again.stdout)
        self.assertIn("ah01 --uninstall-skill --target claude|codex|agy", again.stdout)
        self.assertEqual(self.raw(by_hand), self.packaged())
        # Only the explicit choice takes the copy under Claude.
        chosen = json.loads(self.cli("--uninstall-skill", "--target", "claude", "--json").stdout)
        self.assertEqual(chosen["skills"]["claude"]["status"], "removed")
        self.assertFalse(os.path.exists(installer.skill_dir("claude")))

    def test_uninstall_without_a_receipt_removes_nothing(self):
        copies = [self.raw(os.path.join(installer.skill_dir(kind), "SKILL.md"), self.packaged())
                  for kind in ("claude", "codex", "agy")]
        result = self.cli("--uninstall-skill", "--json")
        data = json.loads(result.stdout)
        self.assertEqual((result.returncode, data["ok"], data["skills"]), (0, True, {}))
        self.assertIn("--target", data["note"])
        self.assertEqual(data["receipt"], installer.receipt_file())
        for path in copies:
            self.assertEqual(self.raw(path), self.packaged())
        german = self.cli("--lang", "de", "--uninstall-skill")
        self.assertIn("Es wurde nichts entfernt", german.stdout)

    def test_uninstall_keeps_edited_and_foreign_files_and_the_backups(self):
        self.raw(os.path.join(installer.skill_dir("claude"), "SKILL.md"), self.WINDOWS_1252)
        for kind, lang in (("claude", "en"), ("codex", "de"), ("agy", "en")):
            self.assertEqual(self.cli("--lang", lang, "--install-skill", "--target", kind).returncode, 0)
        edited = os.path.join(installer.skill_dir("agy"), "SKILL.md")
        with open(edited, "ab") as handle:
            handle.write(b"\nA local addition.\n")
        note = self.write(os.path.join(installer.skill_dir("codex"), "NOTES.md"), "mine\n")
        data = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]
        self.assertEqual({kind: entry["status"] for kind, entry in data.items()},
                         {"agy": "removed", "claude": "removed", "codex": "removed"})
        self.assertEqual(os.listdir(installer.skill_dir("claude")), ["SKILL.md.bak"])        # the copy of my file
        self.assertEqual(self.raw(os.path.join(installer.skill_dir("claude"), "SKILL.md.bak")), self.WINDOWS_1252)
        self.assertEqual(os.listdir(installer.skill_dir("codex")), ["NOTES.md"])             # German copy recognised
        self.assertTrue(os.path.isfile(note))
        self.assertEqual(os.listdir(installer.skill_dir("agy")), ["SKILL.md"])
        self.assertEqual((data["agy"]["files"], data["agy"]["kept"]),
                         (["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md"], ["SKILL.md"]))
        self.assertIn("SKILL.md", data["agy"]["note"])
        self.assertTrue(self.raw(edited).endswith(b"\nA local addition.\n"))
        self.assertEqual(installer.read_receipt(), {}, "what stays is the user's from now on")

    def test_uninstall_never_enters_a_linked_folder_and_never_follows_a_linked_file(self):
        elsewhere = os.path.join(self.tmp, "maintained-elsewhere")
        self.assertEqual(self.cli("--install-skill", "--dir", elsewhere).returncode, 0)
        os.makedirs(os.path.dirname(installer.skill_dir("claude")))
        os.symlink(elsewhere, installer.skill_dir("claude"))
        self.assertEqual(self.cli("--install-skill", "--target", "claude", "--force").returncode, 0)
        self.assertEqual(self.cli("--install-skill", "--target", "codex").returncode, 0)
        linked = os.path.join(installer.skill_dir("codex"), "SKILL.md")
        os.unlink(linked)
        os.symlink(os.path.join(elsewhere, "SKILL.md"), linked)    # the same bytes, but through a link
        data = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]
        self.assertEqual((data["claude"]["status"], data["claude"]["files"]), ("skipped", []))
        self.assertEqual(sorted(os.listdir(elsewhere)),
                         ["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SKILL.md", "SYSTEM_AND_OPS.md"])
        self.assertEqual((data["codex"]["files"], data["codex"]["kept"]),
                         (["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md"], ["SKILL.md"]))
        self.assertTrue(os.path.islink(linked))
        self.assertEqual(installer.read_receipt(), {installer.skill_dir("claude"): "claude"},
                         "the skipped folder stays noted, the handled one is settled")

    def test_uninstall_finds_the_folder_of_another_client_location(self):
        other = os.path.join(self.tmp, "codex-home")
        self.assertEqual(self.cli("--install-skill", "--target", "codex", env={"CODEX_HOME": other}).returncode, 0)
        folder = os.path.join(other, "skills", "ah01")
        self.assertTrue(os.path.isfile(os.path.join(folder, "SKILL.md")))
        data = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]   # without CODEX_HOME
        self.assertEqual((data["codex"]["dir"], data["codex"]["status"]), (folder, "removed"))
        self.assertFalse(os.path.exists(folder))

    def test_uninstall_usage(self):
        self.assertEqual(self.cli("--uninstall-skill", "--target", "bogus").returncode, 2)
        self.assertEqual(self.cli("--uninstall-skill", "--force").returncode, 2)
        missing = json.loads(self.cli("--uninstall-skill", "--target", "all", "--json").stdout)
        self.assertEqual({kind: entry["status"] for kind, entry in missing["skills"].items()},
                         {"agy": "missing", "claude": "missing", "codex": "missing"})
        for lang, word in (("en", "--uninstall-skill [--target claude|codex|agy|all]"),
                           ("de", "--uninstall-skill [--target claude|codex|agy|all]")):
            self.assertIn(word, self.cli("--lang", lang, "--help").stdout)
        self.assertIn("Removes the installed handbook again", self.cli("--help").stdout)
        self.assertIn("Entfernt das installierte Handbuch wieder", self.cli("--lang", "de", "--help").stdout)

    def test_cards_point_to_packaged_files_that_exist(self):
        for lang in ("en", "de"):
            self.assertTrue(os.path.isfile(cards.skill_file(lang)), lang)
            self.assertTrue(os.path.isfile(cards.design_guide_file(lang)), lang)
            self.assertTrue(os.path.isfile(cards.review_profiles_file(lang)), lang)
            self.assertTrue(os.path.isfile(cards.ops_guide_file(lang)), lang)
            self.assertEqual(installer.packaged_skill(lang)["SYSTEM_AND_OPS.md"], cards.ops_guide_file(lang))

    def test_legacy_two_file_install_updates_and_uninstalls_cleanly(self):
        folder = installer.skill_dir("claude")
        self.raw(os.path.join(folder, "SKILL.md"), self.packaged("SKILL.md"))
        self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), self.packaged("REVIEW_PROFILES.md"))
        self.assertEqual(installer.skill_status("claude")["status"], "differs")
        update = json.loads(self.cli("--install-skill", "--target", "claude", "--json").stdout)["claude"]
        self.assertEqual((update["status"], update["files"]), ("updated", ["DESIGN_AND_CONTENT.md", "SYSTEM_AND_OPS.md"]))
        self.assertEqual(installer.skill_status("claude")["status"], "current")
        removed = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]["claude"]
        self.assertEqual((removed["status"], removed["files"]),
                         ("removed", list(installer.INSTALLED_FILES)))
        self.assertFalse(os.path.exists(folder))
        # Direct uninstall of a legacy 2-file folder also removes both files cleanly.
        self.raw(os.path.join(folder, "SKILL.md"), self.packaged("SKILL.md"))
        self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), self.packaged("REVIEW_PROFILES.md"))
        legacy_rm = json.loads(self.cli("--uninstall-skill", "--target", "claude", "--json").stdout)["skills"]["claude"]
        self.assertEqual((legacy_rm["status"], legacy_rm["files"]), ("removed", ["SKILL.md", "REVIEW_PROFILES.md"]))
        self.assertFalse(os.path.exists(folder))

    def _previous_release_files(self, lang="en"):
        """Load unmodified cf11691 skill files via git when available; else return None."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        suffix = ".de.md" if lang == "de" else ".md"
        result = {}
        for installed, src_name in (("SKILL.md", f"SKILL{suffix}"), ("REVIEW_PROFILES.md", f"REVIEW_PROFILES{suffix}")):
            proc = subprocess.run(
                ["git", "-C", repo, "show", f"cf11691:src/ah01/skills/{src_name}"],
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0 or not proc.stdout:
                return None
            result[installed] = proc.stdout
        return result

    def test_378014b_handbooks_are_known_packaged_versions(self):
        """The handbooks of v0.2.8 to v0.2.11 (manual git worktree line) stay recognised for upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["SKILL.md"]
        for digest in ("d2fec07b85d3a07c48a41bfffe681f13fa83e45b242520bca3a5e8f153f1cc7d",
                       "fe1121092fe00833e9252bac6c8c757a0c129bd897eedb5abde3a64eedba45f5"):
            self.assertIn(digest, known)
        for suffix in (".md", ".de.md"):
            proc = subprocess.run(["git", "-C", repo, "show", f"378014b:src/ah01/skills/SKILL{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                continue            # no history available (for example an unpacked sdist)
            self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)
            with open(os.path.join(repo, "src", "ah01", "skills", f"SKILL{suffix}"), "rb") as handle:
                self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known, "the current handbook is not legacy")

    def test_c059700_handbooks_are_known_packaged_versions(self):
        """The handbooks of v0.2.12 (built-in --worktree, before the R3 counterweight) stay recognised for
        upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["SKILL.md"]
        for digest in ("186dcae99faf73ef2eb4cb7cf445625925c46e9e5954caa70e8311ec6e79d4ba",
                       "0bd34e08f34bd5db7950fea53f0ac7065fd65bb3c563b1e194ea5b9a313b00fe"):
            self.assertIn(digest, known)
        for suffix in (".md", ".de.md"):
            with open(os.path.join(repo, "src", "ah01", "skills", f"SKILL{suffix}"), "rb") as handle:
                self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known, "the current handbook is not legacy")
            proc = subprocess.run(["git", "-C", repo, "show", f"c059700:src/ah01/skills/SKILL{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                continue            # no history available (for example an unpacked sdist)
            self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)

    def test_1a35968_guide_and_profiles_are_known_packaged_versions(self):
        """The design guide and review profiles of v0.2.10 to v0.2.13 (before the two-stage motion rule and the
        honest AI review limit) stay recognised for upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name, digests in (
                ("DESIGN_AND_CONTENT", ("3576af37622874ad0b082b8452808726f576853cb3719718a2199291e9aa6a0d",
                                        "87ed29c0cfea2caf7ea768c4344efc2273b1877746ee06a25588ce4143abfc4b")),
                ("REVIEW_PROFILES", ("351180aaf20b5baa4bf78a9597720b5010802a2ce5c10fab017830ffe3136012",
                                     "3b8b11dc4f01d1ffc04046b38cced7c7238ae8f58a4e7e5778c4a6a26001e4b2"))):
            known = installer._PREVIOUS_PACKAGED_SHA256[f"{name}.md"]
            for digest in digests:
                with self.subTest(file=name, digest=digest):
                    self.assertIn(digest, known)
            for suffix in (".md", ".de.md"):
                with open(os.path.join(repo, "src", "ah01", "skills", f"{name}{suffix}"), "rb") as handle:
                    self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known, "the current file is not legacy")
                for commit in ("1a35968", "373923c"):
                    proc = subprocess.run(["git", "-C", repo, "show", f"{commit}:src/ah01/skills/{name}{suffix}"],
                                          capture_output=True, check=False)
                    if proc.returncode != 0 or not proc.stdout:
                        continue    # no history available (for example an unpacked sdist)
                    with self.subTest(file=f"{name}{suffix}", commit=commit):
                        self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)

    def test_55c763d_guide_and_profiles_are_known_packaged_versions(self):
        """The design guide and review profiles of v0.2.16 (before the base image gate, the blind template check
        and the rule against patching the old build) stay recognised for upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name, digests in (
                ("DESIGN_AND_CONTENT", ("5bd31a032d9630689eebede683e7c04d02d02b6e6b9c9d4b8fa02b1d05cc5e9c",
                                        "6ffc807b5d3a2ea646197ddd15ba70e250cbd64422baae42b52512065e768231")),
                ("REVIEW_PROFILES", ("05bba6f6ca7638cf83fac8b61e5c6382697c0c7d9b26ea37ba8afba1d69c7ec0",
                                     "8e327f5fac5c8062b447b7eac15f51509e0426bf75eb74cdd5cc0d87cca4fdaa"))):
            known = installer._PREVIOUS_PACKAGED_SHA256[f"{name}.md"]
            for digest in digests:
                with self.subTest(file=name, digest=digest):
                    self.assertIn(digest, known)
            for suffix in (".md", ".de.md"):
                with open(os.path.join(repo, "src", "ah01", "skills", f"{name}{suffix}"), "rb") as handle:
                    self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known, "the current file is not legacy")
                proc = subprocess.run(["git", "-C", repo, "show", f"55c763d:src/ah01/skills/{name}{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode != 0 or not proc.stdout:
                    continue        # no history available (for example an unpacked sdist)
                with self.subTest(file=f"{name}{suffix}", commit="55c763d"):
                    self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)

    def test_1d59827_design_guide_is_a_known_packaged_version(self):
        """The design guide of v0.2.17 to v0.2.20 (before the full-text read of public text pages in v0.3.0) stays
        recognised for upgrade and uninstall, and the current guide is not legacy."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["DESIGN_AND_CONTENT.md"]
        for lang, suffix, digest in (
                ("en", ".md", "0ad56cfcdb8450fe14efec37810705b0c1fd2ce8ddb7450f21a4e8d33e863639"),
                ("de", ".de.md", "4fbb835184c7ab1b9ab0682fc35c80c9a042651be7f6905500e26aa6c8cd24e2")):
            with self.subTest(lang=lang):
                self.assertIn(digest, known)
                current = self.packaged("DESIGN_AND_CONTENT.md", lang=lang)
                self.assertNotIn(hashlib.sha256(current).hexdigest(), known, "the current file is not legacy")
                proc = subprocess.run(["git", "-C", repo, "show", f"1d59827:src/ah01/skills/DESIGN_AND_CONTENT{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    V0220 = {"SKILL": ("174c75d", "14e58c1f1d1a15c33c9fc3716a31c0bf81389ab092014d0311f8477772b4e0d6",
                       "7e37f2c2ce5cbdc2aa55914858878b792781f32b49d4fdc7cb0f667ff2273a6d"),
             "REVIEW_PROFILES": ("1d59827", "7dc60eea7b1f36cbbd4cf92d60b62290bda127d1c145223aaa7cdbf1a5322442",
                                 "b40d8a0a9d425976d2c8bb9352222a5975c29b2f6a175c97146e41388c56041b")}

    def _files_of_v0220(self, lang):
        """The handbook (v0.2.16 to v0.2.20) and review profiles (v0.2.17 to v0.2.20) as shipped before the
        Track 1 gate of v0.3.0, from git; None without history (for example an unpacked sdist)."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        suffix = ".de.md" if lang == "de" else ".md"
        files = {}
        for name, (commit, _, _) in self.V0220.items():
            proc = subprocess.run(["git", "-C", repo, "show", f"{commit}:src/ah01/skills/{name}{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                return None
            files[f"{name}.md"] = proc.stdout
        return files

    def test_v0220_handbook_and_profiles_are_known_packaged_versions(self):
        """The handbook and review profiles of v0.2.20 (before the Track 1 gate) stay recognised for upgrade and
        uninstall, and the current files are not legacy."""
        for name, (commit, en, de) in self.V0220.items():
            known = installer._PREVIOUS_PACKAGED_SHA256[f"{name}.md"]
            for lang, digest in (("en", en), ("de", de)):
                with self.subTest(file=name, lang=lang):
                    self.assertIn(digest, known)
                    current = self.packaged(f"{name}.md", lang=lang)
                    self.assertNotIn(hashlib.sha256(current).hexdigest(), known, "the current file is not legacy")
        for lang in ("en", "de"):
            files = self._files_of_v0220(lang)
            if files is None:
                continue            # no history available
            for name, (commit, en, de) in self.V0220.items():
                with self.subTest(file=name, lang=lang, commit=commit):
                    self.assertEqual(hashlib.sha256(files[f"{name}.md"]).hexdigest(), en if lang == "en" else de)

    def test_v0220_install_keeps_the_user_backup_and_uninstall_keeps_edits(self):
        """--install-skill recognises clean v0.2.20 files: next to an existing user SKILL.md.bak no further
        copy is made (unknown files would land in SKILL.md.bak.1) and the user backup stays byte for byte;
        --uninstall-skill removes clean v0.2.20 files and keeps an edited one."""
        for lang in ("en", "de"):
            files = self._files_of_v0220(lang)
            if files is None:
                self.skipTest("no git history for the v0.2.20 files")
            with self.subTest(lang=lang, step="install"):
                folder = os.path.join(self.tmp, f"v0220-{lang}")
                user_backup = b"my own notes\n"
                self.raw(os.path.join(folder, "SKILL.md.bak"), user_backup)
                for name, data in files.items():
                    self.raw(os.path.join(folder, name), data)
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual(updated["status"], "updated")
                self.assertEqual(updated["backups"],
                                 {"REVIEW_PROFILES.md": os.path.join(folder, "REVIEW_PROFILES.md.bak")})
                for name in installer.INSTALLED_FILES:
                    self.assertEqual(self.raw(os.path.join(folder, name)), self.packaged(name, lang=lang))
                self.assertEqual(self.raw(os.path.join(folder, "SKILL.md.bak")), user_backup)
                self.assertFalse(os.path.exists(os.path.join(folder, "SKILL.md.bak.1")))
            with self.subTest(lang=lang, step="uninstall"):
                folder = installer.skill_dir("codex")
                self.raw(os.path.join(folder, "SKILL.md"), files["SKILL.md"] + b" ")
                self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), files["REVIEW_PROFILES.md"])
                installer._write_receipt({folder: "codex"})
                removed = installer.uninstall_skills()["codex"]
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", ["REVIEW_PROFILES.md"], ["SKILL.md"]))
                self.assertEqual(self.raw(os.path.join(folder, "SKILL.md")), files["SKILL.md"] + b" ")
                os.remove(os.path.join(folder, "SKILL.md"))
                self.raw(os.path.join(folder, "SKILL.md"), files["SKILL.md"])
                self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), files["REVIEW_PROFILES.md"])
                installer._write_receipt({folder: "codex"})
                removed = installer.uninstall_skills()["codex"]
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", ["SKILL.md", "REVIEW_PROFILES.md"], []))
                self.assertFalse(os.path.exists(folder))

    def test_v030_handbooks_are_known_packaged_versions(self):
        """The handbooks of v0.3.0 (f93b2a4, before the main job above the decision tree) stay recognised for
        upgrade and uninstall, and the current handbooks are not legacy."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["SKILL.md"]
        for lang, suffix, digest in (
                ("en", ".md", "bb49e282b800838146ce36d3850b0390380d21653aa0dc9ac917ca606b212b71"),
                ("de", ".de.md", "510b82951ec6d8847c55d923c48843dc6ced4ba9cc36982a72a48c61edb512b5")):
            with self.subTest(lang=lang):
                self.assertIn(digest, known)
                current = self.packaged("SKILL.md", lang=lang)
                self.assertNotIn(hashlib.sha256(current).hexdigest(), known, "the current handbook is not legacy")
                proc = subprocess.run(["git", "-C", repo, "show", f"f93b2a4:src/ah01/skills/SKILL{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_33a950c_review_profiles_are_known_packaged_versions(self):
        """The profiles shipped before the host-safety paragraph stay recognised for upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"]
        for digest in ("bc861182317c83c6b5bc0c37b5de7ce2864fee98e170ada138cc1fa379604da0",
                       "98ccc21ef758e6682259434509ca4d88732a585fab5cca1344a4a63afc07af13"):
            self.assertIn(digest, known)
        for suffix in (".md", ".de.md"):
            proc = subprocess.run(["git", "-C", repo, "show", f"33a950c:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                continue            # no history available (for example an unpacked sdist)
            self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)

    def test_750e5c3_review_profiles_are_known_packaged_versions(self):
        """The profiles shipped before the server-live evidence/diff/pre-check rule stay recognised."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"]
        for digest in ("7d588b93a72e243ac761c0987464178729617c046dbc8310e963d6b620b81c7d",
                       "76c5a2634ceab712cc955d7d17c63f8c024a1bfb8eb51eab7fad0e3c89a605ec"):
            self.assertIn(digest, known)
        for suffix in (".md", ".de.md"):
            proc = subprocess.run(["git", "-C", repo, "show", f"750e5c3:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                continue            # no history available (for example an unpacked sdist)
            self.assertIn(hashlib.sha256(proc.stdout).hexdigest(), known)

    def test_upgrade_from_previous_release_preserves_existing_user_backups(self):
        user_skill = b"my original personal skill notes\n"
        user_profiles = b"my original personal review profiles\n"
        for lang in ("en", "de"):
            prev = self._previous_release_files(lang)
            patch_ctx = None
            if prev is None:
                prev = {
                    "SKILL.md": f"previous packaged skill ({lang})\n".encode("utf-8"),
                    "REVIEW_PROFILES.md": f"previous packaged profiles ({lang})\n".encode("utf-8"),
                }
                patched = {
                    name: installer._PREVIOUS_PACKAGED_SHA256[name] | {hashlib.sha256(data).hexdigest()}
                    for name, data in prev.items()
                }
                patch_ctx = mock.patch.dict(installer._PREVIOUS_PACKAGED_SHA256, patched)
            with self.subTest(lang=lang):
                folder = os.path.join(self.tmp, f"upgrade-{lang}")
                self.raw(os.path.join(folder, "SKILL.md.bak"), user_skill)
                self.raw(os.path.join(folder, "REVIEW_PROFILES.md.bak"), user_profiles)
                self.raw(os.path.join(folder, "SKILL.md"), prev["SKILL.md"])
                self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), prev["REVIEW_PROFILES.md"])
                if patch_ctx is not None:
                    with patch_ctx:
                        updated = installer.install_skill_to(folder, lang=lang)
                else:
                    updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual(updated["status"], "updated")
                self.assertEqual(updated["files"], list(installer.INSTALLED_FILES))
                for name in installer.INSTALLED_FILES:
                    self.assertEqual(self.raw(os.path.join(folder, name)), self.packaged(name, lang=lang))
                self.assertEqual(self.raw(os.path.join(folder, "SKILL.md.bak")), user_skill)
                self.assertEqual(self.raw(os.path.join(folder, "REVIEW_PROFILES.md.bak")), user_profiles)

    RELEASE_V052 = {      # the handbooks of v0.5.2, before the rule on worker names
        "en": "23c3b25e1f52cc4fbb8f2ba73531bdacbc4a3c6443db603c7ac8ce6e57836438",
        "de": "ce6ffc279c93f9eb9e419212202af9511cd6cb53244723d8123ecf2a4ca62db4",
    }

    def test_upgrade_from_v052_brings_the_current_handbook_and_keeps_user_backups(self):
        """An unmodified handbook of v0.5.2 is replaced without a copy next to the user's own <name>.bak."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mine = b"my own notes\n"
        for lang, digest in self.RELEASE_V052.items():
            suffix = ".de.md" if lang == "de" else ".md"
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["SKILL.md"])
                current = self.packaged("SKILL.md", lang=lang)
                self.assertNotEqual(hashlib.sha256(current).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"eb6d8d9:src/ah01/skills/SKILL{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode != 0 or not proc.stdout:
                    continue            # no history available (for example an unpacked sdist)
                self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)
                folder = os.path.join(self.tmp, f"upgrade-v052-{lang}")
                self.raw(os.path.join(folder, "SKILL.md"), proc.stdout)
                self.raw(os.path.join(folder, "SKILL.md.bak"), mine)
                self.assertEqual(installer.install_skill_to(folder, lang=lang)["status"], "updated")
                self.assertEqual(self.raw(os.path.join(folder, "SKILL.md")), current)
                self.assertEqual(self.raw(os.path.join(folder, "SKILL.md.bak")), mine)
                self.assertFalse(os.path.lexists(os.path.join(folder, "SKILL.md.bak.1")))

    def test_v052_review_profiles_are_replaced_without_a_copy_and_removed_on_uninstall(self):
        """The untouched REVIEW_PROFILES of v0.5.2 count as shipped by ah01: an upgrade makes no numbered copy
        next to the user's own <name>.bak, and --uninstall-skill leaves nothing of that release behind."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        mine = b"my own notes\n"
        for lang, suffix, digest in (
                ("en", ".md", "39cc86a3be531eb0b6ecd682742e90e3b05e6676df22269ca66807c1bc9601fa"),
                ("de", ".de.md", "e115b022d90f5ed8f21a8bf7327ba558dd3f88e3df22346a5bd17b35af9b4186")):
            with self.subTest(lang=lang, step="digest"):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
            release = {}
            for name in installer.INSTALLED_FILES:
                source = f"eb6d8d9:src/ah01/skills/{name[:-len('.md')]}{suffix}"
                proc = subprocess.run(["git", "-C", repo, "show", source], capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:
                    release[name] = proc.stdout
            if len(release) != len(installer.INSTALLED_FILES):
                continue            # no history available (for example an unpacked sdist)
            old = release["REVIEW_PROFILES.md"]
            current = self.packaged("REVIEW_PROFILES.md", lang=lang)
            with self.subTest(lang=lang, step="recognised"):
                self.assertEqual(hashlib.sha256(old).hexdigest(), digest)
                self.assertNotEqual(old, current)
                self.assertTrue(installer._is_shipped_file("REVIEW_PROFILES.md", old, ()))
                self.assertFalse(installer._is_shipped_file("REVIEW_PROFILES.md", old + b" ", ()))
            with self.subTest(lang=lang, step="upgrade"):
                folder = os.path.join(self.tmp, f"profiles-v052-{lang}")
                for name, data in release.items():
                    self.raw(os.path.join(folder, name), data)
                    self.raw(os.path.join(folder, name + ".bak"), mine)
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["backups"]), ("updated", {}))
                self.assertEqual(self.raw(os.path.join(folder, "REVIEW_PROFILES.md")), current)
                for name in release:
                    self.assertEqual(self.raw(os.path.join(folder, name + ".bak")), mine)
                    self.assertFalse(os.path.lexists(os.path.join(folder, name + ".bak.1")))
            with self.subTest(lang=lang, step="uninstall"):
                folder = installer.skill_dir("codex")
                for name, data in release.items():
                    self.raw(os.path.join(folder, name), data)
                installer._write_receipt({folder: "codex"})
                removed = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]["codex"]
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", list(installer.INSTALLED_FILES), []))
                self.assertFalse(os.path.exists(folder))

    def test_legacy_previous_release_uninstall_removes_unmodified_and_keeps_edited(self):
        prev = self._previous_release_files("en")
        use_cli = prev is not None
        if prev is None:
            prev = {
                "SKILL.md": b"previous packaged skill (synthetic)\n",
                "REVIEW_PROFILES.md": b"previous packaged profiles (synthetic)\n",
            }
            patched = {
                name: installer._PREVIOUS_PACKAGED_SHA256[name] | {hashlib.sha256(data).hexdigest()}
                for name, data in prev.items()
            }
            ctx = mock.patch.dict(installer._PREVIOUS_PACKAGED_SHA256, patched)
        else:
            ctx = contextlib.nullcontext()
        with ctx:
            folder = installer.skill_dir("codex")
            self.raw(os.path.join(folder, "SKILL.md"), prev["SKILL.md"])
            self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), prev["REVIEW_PROFILES.md"])
            self.assertEqual(installer.skill_status("codex")["status"], "differs")
            installer._write_receipt({folder: "codex"})
            if use_cli:
                rm = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]["codex"]
            else:
                rm = installer.uninstall_skills()["codex"]
            self.assertEqual((rm["status"], rm["files"], rm["kept"]),
                             ("removed", ["SKILL.md", "REVIEW_PROFILES.md"], []))
            self.assertFalse(os.path.exists(folder))
            self.assertEqual(installer.read_receipt(), {})
            # 1-byte edit on a previous packaged file must be preserved.
            edited_skill = prev["SKILL.md"] + b" "
            self.raw(os.path.join(folder, "SKILL.md"), edited_skill)
            self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), prev["REVIEW_PROFILES.md"])
            installer._write_receipt({folder: "codex"})
            if use_cli:
                partial = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]["codex"]
            else:
                partial = installer.uninstall_skills()["codex"]
            self.assertEqual((partial["status"], partial["files"], partial["kept"]),
                             ("removed", ["REVIEW_PROFILES.md"], ["SKILL.md"]))
            self.assertEqual(self.raw(os.path.join(folder, "SKILL.md")), edited_skill)
            self.assertFalse(os.path.exists(os.path.join(folder, "REVIEW_PROFILES.md")))

    def test_edited_file_never_replaces_a_copy_that_is_already_there(self):
        """A locally edited 1f52652 file next to a <name>.bak with a text of its own: both are kept."""
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        files = self._files_of_1f52652("en") or {}
        for name in installer.INSTALLED_FILES:      # SYSTEM_AND_OPS.md came later: its current text, edited
            files.setdefault(name, self.packaged(name))
        folder = installer.skill_dir("codex")
        earlier = {name: f"my earlier copy of {name}\n".encode("utf-8") for name in installer.INSTALLED_FILES}
        edits = {}
        for name, data in files.items():
            edits[name] = data + b"\nA local addition.\n"
            os.chmod(self.raw(os.path.join(folder, name), edits[name]), 0o600)
            os.chmod(self.raw(os.path.join(folder, name + ".bak"), earlier[name]), 0o644)
        result = self.cli("--install-skill", "--target", "codex", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)["codex"]
        self.assertEqual((data["status"], data["files"]), ("updated", list(installer.INSTALLED_FILES)))
        self.assertEqual(data["backups"],
                         {name: os.path.join(folder, name + ".bak.1") for name in installer.INSTALLED_FILES})
        for name in installer.INSTALLED_FILES:
            path = os.path.join(folder, name)
            with self.subTest(name=name):
                self.assertEqual(self.raw(path), self.packaged(name))
                self.assertEqual(self.raw(path + ".bak"), earlier[name], "the copy that was there is untouched")
                if sys.platform != "win32":
                    self.assertEqual(self.mode(path + ".bak"), 0o644)
                self.assertEqual(self.raw(path + ".bak.1"), edits[name], "the local edit is kept byte for byte")
                if sys.platform != "win32":
                    self.assertEqual(self.mode(path + ".bak.1"), 0o600, "never more open than the edited file")
                self.assertIn(f"{name} -> {name}.bak.1", data["note"])
        # The plain report names the copies too.
        target = os.path.join(folder, "DESIGN_AND_CONTENT.md")
        self.raw(target, edits["DESIGN_AND_CONTENT.md"] + b"Once more.\n")
        plain = self.cli("--install-skill", "--target", "codex")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertIn("DESIGN_AND_CONTENT.md -> DESIGN_AND_CONTENT.md.bak.2", plain.stdout)
        self.assertEqual(self.raw(target + ".bak.2"), edits["DESIGN_AND_CONTENT.md"] + b"Once more.\n")
        self.assertEqual(self.raw(target + ".bak"), earlier["DESIGN_AND_CONTENT.md"])
        self.assertEqual(self.raw(target + ".bak.1"), edits["DESIGN_AND_CONTENT.md"])
        self.assertEqual(self.raw(target), self.packaged("DESIGN_AND_CONTENT.md"))
        self.assertEqual([name for name in os.listdir(folder) if name.endswith(".tmp")], [])
        # Uninstall takes the packaged files only: every copy stays, and so does the folder.
        removed = json.loads(self.cli("--uninstall-skill", "--json").stdout)["skills"]["codex"]
        self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                         ("removed", list(installer.INSTALLED_FILES), []))
        self.assertEqual(sorted(os.listdir(folder)),
                         ["DESIGN_AND_CONTENT.md.bak", "DESIGN_AND_CONTENT.md.bak.1", "DESIGN_AND_CONTENT.md.bak.2",
                          "REVIEW_PROFILES.md.bak", "REVIEW_PROFILES.md.bak.1", "SKILL.md.bak", "SKILL.md.bak.1",
                          "SYSTEM_AND_OPS.md.bak", "SYSTEM_AND_OPS.md.bak.1"])

    def test_copy_name_taken_by_a_link_or_all_names_taken_is_never_written_through(self):
        folder = os.path.join(self.tmp, "skill-linked-copy")
        elsewhere = self.raw(os.path.join(self.tmp, "elsewhere.md"), b"a file somewhere else\n")
        target = self.raw(os.path.join(folder, "SKILL.md"), b"my own handbook\n")
        os.symlink(elsewhere, target + ".bak")
        os.symlink(os.path.join(self.tmp, "gone.md"), target + ".bak.1")           # a dangling link
        links = [target + ".bak", target + ".bak.1"]
        destinations = [os.readlink(link) for link in links]
        result = installer.install_skill_to(folder)
        self.assertEqual(result["backups"]["SKILL.md"], target + ".bak.2")
        self.assertEqual(self.raw(target + ".bak.2"), b"my own handbook\n")
        self.assertEqual(self.raw(elsewhere), b"a file somewhere else\n", "the link was not followed")
        self.assertEqual([os.readlink(link) for link in links], destinations)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone.md")))
        self.assertEqual(self.raw(target), self.packaged())
        # No free name left: the call ends before the file is replaced.
        self.raw(target, b"my next handbook\n")
        before = os.lstat(target)
        with mock.patch.object(installer, "SKILL_BACKUP_LIMIT", 2):
            with self.assertRaises(OSError) as caught:
                installer.install_skill_to(folder)
        self.assertIn("Left untouched", str(caught.exception))
        self.assertEqual(self.raw(target), b"my next handbook\n")
        self.assertEqual(os.lstat(target).st_ino, before.st_ino)
        self.assertEqual(self.raw(target + ".bak.2"), b"my own handbook\n")
        self.assertEqual(sorted(os.listdir(folder)),
                         ["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md",
                          "SKILL.md", "SKILL.md.bak", "SKILL.md.bak.1", "SKILL.md.bak.2", "SYSTEM_AND_OPS.md"])

    RELEASE_1F52652 = {           # the skill files shipped before the template and fan-out gate
        ("SKILL.md", "en"): "026bcb9468e29c577cd29fa58825fea552db4f1f5eee9b4267818feb6f174295",
        ("SKILL.md", "de"): "c9bb0752121a5e51b4f2f5193de25deb63f4fa007c300ad1cedd5deaa3681a07",
        ("DESIGN_AND_CONTENT.md", "en"): "ee75ae8fc9dbf7221ef292477c92809beacd714e39f6d8152faa421bd65a95d5",
        ("DESIGN_AND_CONTENT.md", "de"): "c94e0a61edfe5056c086ead7dde8ddceda0ade900071a369a0e36af407dbc69e",
    }

    def _files_of_1f52652(self, lang):
        """The three unmodified skill files of 1f52652 from the git history, or None without that history.
        SYSTEM_AND_OPS.md did not exist then."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        suffix = ".de.md" if lang == "de" else ".md"
        files = {}
        for name in ("SKILL.md", "DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md"):
            proc = subprocess.run(["git", "-C", repo, "show", f"1f52652:src/ah01/skills/{name[:-3]}{suffix}"],
                                  capture_output=True, check=False)
            if proc.returncode != 0 or not proc.stdout:
                return None             # no history available (for example an unpacked sdist)
            files[name] = proc.stdout
        return files

    def test_1f52652_handbook_and_design_guide_are_known_packaged_versions(self):
        """The files shipped before the template and fan-out gate stay recognised for upgrade and uninstall."""
        for (name, lang), digest in self.RELEASE_1F52652.items():
            with self.subTest(name=name, lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                self.assertNotEqual(hashlib.sha256(self.packaged(name, lang=lang)).hexdigest(), digest,
                                    "the packaged file changed, so the old one must be a known previous version")
                files = self._files_of_1f52652(lang)
                if files is not None:
                    self.assertEqual(hashlib.sha256(files[name]).hexdigest(), digest)

    def test_04c2689_handbooks_are_known_packaged_versions(self):
        """The handbooks shipped before the handover-answer rule stay recognised for upgrade and uninstall."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        known = installer._PREVIOUS_PACKAGED_SHA256["SKILL.md"]
        for lang, suffix, digest in (
                ("en", ".md", "59f57428b006415e8ddd38c2b57fb230e493d1d63c31d64d28a931d2d8c143dc"),
                ("de", ".de.md", "0617c8d8a943ad74ff2c8e204ac0ca07c0659ed4e79383007ff5eeb57d8a98e9")):
            with self.subTest(lang=lang):
                self.assertIn(digest, known)
                self.assertNotEqual(hashlib.sha256(self.packaged("SKILL.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"04c2689:src/ah01/skills/SKILL{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_a659868_design_guide_and_review_profiles_are_known_packaged_versions(self):
        """The files of v0.1.1 stay recognised for upgrade and uninstall after the CMS password rule."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name, lang, suffix, digest in (
                ("DESIGN_AND_CONTENT.md", "en", ".md", "7ab2759efe0cae9533ac2a0250b2d1a4d69d63390f4c3a17a925af1a2996db55"),
                ("DESIGN_AND_CONTENT.md", "de", ".de.md", "608f4f6f26f90f5ce9f5c25d64bc4b28a7a8ccf6e360853d8e4618ec80cb373d"),
                ("REVIEW_PROFILES.md", "en", ".md", "125260fc53a4ddfe244cda3b19e181630cc9e1daaef5dd30bfbd854a0b8f55a4"),
                ("REVIEW_PROFILES.md", "de", ".de.md", "b58ecfe946c0b1daf0008cd0326d22615f7c60c3c6206d09790812ad87151bc1")):
            with self.subTest(name=name, lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                self.assertNotEqual(hashlib.sha256(self.packaged(name, lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"a659868:src/ah01/skills/{name[:-3]}{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_9901a72_review_profiles_are_known_packaged_versions(self):
        """The REVIEW_PROFILES of v0.1.2 stay recognised after the preview and gallery rule."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, suffix, digest in (
                ("en", ".md", "f6ef9ff82c818711ee811a38f438df2f2b9c1b41a49e4f685d13a1621138a036"),
                ("de", ".de.md", "df4d091f576474c55b01926215256c8e2f39b8e622a59499fc8d1bf8d80a8f86")):
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
                self.assertNotEqual(hashlib.sha256(self.packaged("REVIEW_PROFILES.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"9901a72:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_51f2d3f_review_profiles_are_known_packaged_versions(self):
        """The REVIEW_PROFILES of v0.1.3 stay recognised after the evidence rule."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, suffix, digest in (
                ("en", ".md", "e0f12f8af75747d6077ce7256bfe45f5bb788de79df40e7d5770bc60a1fa84db"),
                ("de", ".de.md", "27335f091dee7059bfb615bafa453f9d680f4e2f8560d3c30612ce02a7400f10")):
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
                self.assertNotEqual(hashlib.sha256(self.packaged("REVIEW_PROFILES.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"51f2d3f:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    V029_PACKAGED = (            # the design guide and review profiles of v0.2.2 to v0.2.9, before the blind-review flow
        ("DESIGN_AND_CONTENT.md", "en", ".md", "4bf74e5", "DESIGN_AND_CONTENT",
         "8eb60ca1a7c19166699ec5997b9b902cda80da88b6241807bef7ecd3a30597e9"),
        ("DESIGN_AND_CONTENT.md", "de", ".de.md", "4bf74e5", "DESIGN_AND_CONTENT",
         "465900fd6ac1ec03c5359cd46d2c259b2306ebb9decb64ee0fbee6e0dfb2e997"),
        ("REVIEW_PROFILES.md", "en", ".md", "ed2e495", "REVIEW_PROFILES",
         "8e410128824841fe990d03467821f5811506b89446526b499012fa816db331b7"),
        ("REVIEW_PROFILES.md", "de", ".de.md", "ed2e495", "REVIEW_PROFILES",
         "6276aca9f8c1592094d5f8b9715c0eac7672c3f493860b6bdaa89b9d55b12776"),
    )

    def test_v029_design_guide_and_review_profiles_are_known_packaged_versions(self):
        """The files shipped up to v0.2.9 stay recognised for upgrade and uninstall after the blind-review flow."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name, lang, suffix, commit, stem, digest in self.V029_PACKAGED:
            with self.subTest(name=name, lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                self.assertNotEqual(hashlib.sha256(self.packaged(name, lang=lang)).hexdigest(), digest,
                                    "the packaged file changed, so the old one must be a known previous version")
                proc = subprocess.run(["git", "-C", repo, "show", f"{commit}:src/ah01/skills/{stem}{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    V020_REVIEW_PROFILES = {      # the REVIEW_PROFILES of v0.2.0, before the device and acceptance-scope rules
        "en": "e652081c20b73e5a2cccf006ef59002d954c2032c1bcb22a29ca860298e915f9",
        "de": "09f9c9a4ff92688cac386d9f0f373bbdfbaa140f9f974fa181d69904950f0b84",
    }

    def test_0b7c028_review_profiles_of_v020_are_known_packaged_versions(self):
        """The REVIEW_PROFILES of v0.2.0 stay recognised after the device and acceptance-scope rules."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, digest in self.V020_REVIEW_PROFILES.items():
            suffix = ".de.md" if lang == "de" else ".md"
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
                self.assertNotEqual(hashlib.sha256(self.packaged("REVIEW_PROFILES.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"0b7c028:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:    # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_v020_install_gets_system_and_ops_on_upgrade_and_loses_it_on_uninstall(self):
        """A skill folder of v0.2.0 (three files, no SYSTEM_AND_OPS.md): --install-skill adds the new guide
        and replaces the old profiles without a copy; --uninstall-skill takes all four, an edited guide stays."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, kind in (("en", "claude"), ("de", "codex")):
            suffix = ".de.md" if lang == "de" else ".md"
            proc = subprocess.run(["git", "-C", repo, "show", f"0b7c028:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                  capture_output=True, check=False)
            old_profiles = proc.stdout if proc.returncode == 0 and proc.stdout else None
            with self.subTest(lang=lang):
                folder = installer.skill_dir(kind)
                for name in ("SKILL.md", "DESIGN_AND_CONTENT.md"):
                    self.raw(os.path.join(folder, name), self.packaged(name, lang=lang))
                if old_profiles is not None:
                    self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), old_profiles)
                else:                   # without history: the current profiles stand in
                    self.raw(os.path.join(folder, "REVIEW_PROFILES.md"), self.packaged("REVIEW_PROFILES.md", lang=lang))
                self.assertEqual(installer.skill_status(kind)["status"], "differs")
                result = self.cli("--lang", lang, "--install-skill", "--target", kind, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)[kind]
                expected = (["REVIEW_PROFILES.md"] if old_profiles is not None else []) + ["SYSTEM_AND_OPS.md"]
                # The old profiles had no copy yet: they are kept once, as for every replaced file. The
                # new guide had nothing to replace.
                copies = ({"REVIEW_PROFILES.md": os.path.join(folder, "REVIEW_PROFILES.md.bak")}
                          if old_profiles is not None else {})
                self.assertEqual((data["status"], data["files"], data["backups"]), ("updated", expected, copies))
                self.assertEqual(self.raw(os.path.join(folder, "SYSTEM_AND_OPS.md")),
                                 self.packaged("SYSTEM_AND_OPS.md", lang=lang))
                self.assertEqual(installer.skill_status(kind)["status"], "current")
                self.assertFalse(os.path.lexists(os.path.join(folder, "SYSTEM_AND_OPS.md.bak")))
                removed = json.loads(self.cli("--uninstall-skill", "--target", kind, "--json").stdout)["skills"][kind]
                self.assertEqual((removed["status"], removed["files"]), ("removed", list(installer.INSTALLED_FILES)))
                if old_profiles is not None:
                    self.assertEqual(os.listdir(folder), ["REVIEW_PROFILES.md.bak"])   # copies always stay
                    os.unlink(os.path.join(folder, "REVIEW_PROFILES.md.bak"))
                    os.rmdir(folder)
                self.assertFalse(os.path.exists(folder))
                # An edited guide is the user's own from then on: uninstall keeps it.
                self.assertEqual(self.cli("--lang", lang, "--install-skill", "--target", kind).returncode, 0)
                guide = os.path.join(folder, "SYSTEM_AND_OPS.md")
                with open(guide, "ab") as handle:
                    handle.write(b"\nMy own server notes.\n")
                kept = json.loads(self.cli("--uninstall-skill", "--target", kind, "--json").stdout)["skills"][kind]
                self.assertEqual((kept["status"], kept["kept"]), ("removed", ["SYSTEM_AND_OPS.md"]))
                self.assertEqual(os.listdir(folder), ["SYSTEM_AND_OPS.md"])
                os.unlink(guide)

    RELEASE_V027 = {      # handbook and ops guide of v0.2.1 to v0.2.7, before the brevity and rex split rules
        ("SKILL.md", "en"): "cfe68d96b28c1a4faaa271187e1e33e1d4ba78f070684827bcb61096ca160cda",
        ("SKILL.md", "de"): "6222dbfd7ee9e2345dc28025137c0fac011dfdc617133cabcaddbbe30655736d",
        ("SYSTEM_AND_OPS.md", "en"): "0f743f0f7a17e64d2c07edd46a26475114ee037a0221a67f864d7e4143a5bb15",
        ("SYSTEM_AND_OPS.md", "de"): "2bc19ab616d985a4ddfc7cd9d80810b8df55676dbb2b58a0ecc18f60f485b340",
    }
    V027_FILES = ("SKILL.md", "DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md")

    def _files_of_v027(self, lang):
        """The four unmodified skill files of v0.2.7 from the git tag, or None when the tag is missing (for
        example an unpacked sdist)."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            known = subprocess.run(["git", "-C", repo, "cat-file", "-e", "v0.2.7^{commit}"],
                                   capture_output=True, check=False).returncode == 0
        except OSError:
            known = False               # no git at all
        if not known:
            return None
        suffix = ".de.md" if lang == "de" else ".md"
        files = {}
        for name in self.V027_FILES:
            proc = subprocess.run(["git", "-C", repo, "show", f"v0.2.7:src/ah01/skills/{name[:-3]}{suffix}"],
                                  capture_output=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(proc.stdout, name)
            files[name] = proc.stdout
        return files

    def test_v027_handbooks_and_ops_guides_are_known_packaged_versions(self):
        """The handbook and the ops guide shipped up to v0.2.7 stay recognised for upgrade and uninstall."""
        for (name, lang), digest in self.RELEASE_V027.items():
            with self.subTest(name=name, lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                self.assertNotEqual(hashlib.sha256(self.packaged(name, lang=lang)).hexdigest(), digest,
                                    "the packaged file changed, so the old one must be a known previous version")
                files = self._files_of_v027(lang)
                if files is not None:
                    self.assertEqual(hashlib.sha256(files[name]).hexdigest(), digest)

    def test_upgrade_from_v027_keeps_user_backups_and_uninstall_skill_removes_it_cleanly(self):
        """A v0.2.7 folder whose <name>.bak copies hold the user's own texts: --install-skill replaces the
        old handbook and ops guide without touching those copies or adding new ones, and --uninstall-skill
        takes an untouched v0.2.7 folder completely and keeps a file the user changed."""
        mine = {name: f"my own {name}\n".encode("utf-8") for name in self.V027_FILES}
        for lang, kind in (("en", "claude"), ("de", "codex")):
            files = self._files_of_v027(lang)
            if files is None:
                self.skipTest("no git history with v0.2.7")
            with self.subTest(lang=lang):
                folder = os.path.join(self.tmp, f"from-v027-{lang}")
                for name, data in files.items():
                    self.raw(os.path.join(folder, name), data)
                    self.raw(os.path.join(folder, name + ".bak"), mine[name])
                expected = [name for name in installer.INSTALLED_FILES
                            if files.get(name) != self.packaged(name, lang=lang)]
                self.assertIn("SKILL.md", expected)
                self.assertIn("SYSTEM_AND_OPS.md", expected)
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["files"], updated["backups"]), ("updated", expected, {}))
                for name in installer.INSTALLED_FILES:
                    self.assertEqual(self.raw(os.path.join(folder, name)), self.packaged(name, lang=lang))
                    self.assertEqual(self.raw(os.path.join(folder, name + ".bak")), mine[name],
                                     "the user's own backup is never replaced by a file ah01 shipped")
                self.assertEqual(sorted(os.listdir(folder)),
                                 sorted(list(installer.INSTALLED_FILES) + [n + ".bak" for n in files]))
                # An untouched v0.2.7 folder goes completely on --uninstall-skill.
                old = installer.skill_dir(kind)
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data)
                self.assertEqual(installer.skill_status(kind)["status"], "differs")
                result = self.cli("--uninstall-skill", "--target", kind, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                removed = json.loads(result.stdout)["skills"][kind]
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", list(installer.INSTALLED_FILES), []))
                self.assertFalse(os.path.exists(old))
                # One changed byte makes the old ops guide the user's own: it stays.
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data + (b" " if name == "SYSTEM_AND_OPS.md" else b""))
                result = self.cli("--uninstall-skill", "--target", kind, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                removed = json.loads(result.stdout)["skills"][kind]
                self.assertEqual(removed["kept"], ["SYSTEM_AND_OPS.md"])
                self.assertEqual(os.listdir(old), ["SYSTEM_AND_OPS.md"])
                shutil.rmtree(old)

    RELEASE_V021 = {      # the files of v0.2.1 (ba956a1), before the public release copy rule
        ("DESIGN_AND_CONTENT.md", "en"): "88d6d43c2350bda85fde2d0f70295bb7c2a7552dc02b0554ec4be8220d747c56",
        ("DESIGN_AND_CONTENT.md", "de"): "86df41e6b71679d610cb6d5970175b9dfe6a91fd7703268e911009de07849ec2",
        ("REVIEW_PROFILES.md", "en"): "9fc11f3b9fd07fa8aa797da7a7f96a5e421de83629335ee86f5503de47e3b7c2",
        ("REVIEW_PROFILES.md", "de"): "163f0a81806e1bcb514d4c0e9c3cb07ad4a474a6600a198b071ab4bb469a665c",
    }

    V021_FILES = ("SKILL.md", "DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md")

    def _files_of_v021(self, lang):
        """The four unmodified skill files of v0.2.1 (ba956a1) from the git history, or None only when that
        commit is missing (for example an unpacked sdist). The list is fixed: a handbook added later is
        simply not part of v0.2.1 and never turns this into a silent skip."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            known = subprocess.run(["git", "-C", repo, "cat-file", "-e", "ba956a1^{commit}"],
                                   capture_output=True, check=False).returncode == 0
        except OSError:
            known = False               # no git at all
        if not known:
            return None
        suffix = ".de.md" if lang == "de" else ".md"
        files = {}
        for name in self.V021_FILES:
            proc = subprocess.run(["git", "-C", repo, "show", f"ba956a1:src/ah01/skills/{name[:-3]}{suffix}"],
                                  capture_output=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(proc.stdout, name)
            files[name] = proc.stdout
        return files

    def test_ba956a1_design_guide_and_review_profiles_of_v021_are_known_packaged_versions(self):
        """DESIGN_AND_CONTENT and REVIEW_PROFILES of v0.2.1 stay recognised after the public release copy rule."""
        for (name, lang), digest in self.RELEASE_V021.items():
            with self.subTest(name=name, lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                self.assertNotEqual(hashlib.sha256(self.packaged(name, lang=lang)).hexdigest(), digest,
                                    "the packaged file changed, so the old one must be a known previous version")
                files = self._files_of_v021(lang)
                if files is not None:
                    self.assertEqual(hashlib.sha256(files[name]).hexdigest(), digest)

    def test_upgrade_from_v021_keeps_user_backups_and_uninstall_skill_removes_it_cleanly(self):
        """A v0.2.1 folder whose <name>.bak copies hold the user's own texts: --install-skill replaces the
        old guide and profiles without touching those copies or adding new ones; --uninstall-skill takes
        an untouched v0.2.1 folder completely and keeps a file the user changed."""
        mine = {name: f"my own {name}\n".encode("utf-8") for name in self.V021_FILES}
        for lang, kind in (("en", "claude"), ("de", "codex")):
            files = self._files_of_v021(lang)
            if files is None:
                self.skipTest("no git history with ba956a1")
            shipped = [name for name in installer.INSTALLED_FILES if name in files]
            with self.subTest(lang=lang):
                folder = os.path.join(self.tmp, f"from-v021-{lang}")
                for name, data in files.items():
                    self.raw(os.path.join(folder, name), data)
                    self.raw(os.path.join(folder, name + ".bak"), mine[name])
                expected = [name for name in installer.INSTALLED_FILES
                            if files.get(name) != self.packaged(name, lang=lang)]
                self.assertIn("DESIGN_AND_CONTENT.md", expected)
                self.assertIn("REVIEW_PROFILES.md", expected)
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["files"], updated["backups"]), ("updated", expected, {}))
                for name in installer.INSTALLED_FILES:
                    self.assertEqual(self.raw(os.path.join(folder, name)), self.packaged(name, lang=lang))
                    if name in files:       # a handbook added after v0.2.1 is installed, nothing to keep
                        self.assertEqual(self.raw(os.path.join(folder, name + ".bak")), mine[name],
                                         "the user's own backup is never replaced by a file ah01 shipped")
                self.assertEqual(sorted(os.listdir(folder)),
                                 sorted(list(installer.INSTALLED_FILES) + [n + ".bak" for n in files]))
                # An untouched v0.2.1 folder goes completely on --uninstall-skill.
                old = installer.skill_dir(kind)
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data)
                self.assertEqual(installer.skill_status(kind)["status"], "differs")
                result = self.cli("--uninstall-skill", "--target", kind, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                removed = json.loads(result.stdout)["skills"][kind]
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", shipped, []))
                self.assertFalse(os.path.exists(old))
                # One changed byte makes the old profiles the user's own: they stay.
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data + (b" " if name == "REVIEW_PROFILES.md" else b""))
                partial = json.loads(self.cli("--uninstall-skill", "--target", kind, "--json").stdout)["skills"][kind]
                self.assertEqual((partial["files"], partial["kept"]),
                                 ([n for n in shipped if n != "REVIEW_PROFILES.md"], ["REVIEW_PROFILES.md"]))
                self.assertEqual(os.listdir(old), ["REVIEW_PROFILES.md"])
                os.unlink(os.path.join(old, "REVIEW_PROFILES.md"))
                os.rmdir(old)

    def test_4bf74e5_review_profiles_of_v022_to_v025_are_known_packaged_versions(self):
        """The REVIEW_PROFILES shipped from v0.2.2 to v0.2.5 stay recognised after the no-guess-tests rule:
        an upgrade replaces the untouched copy and leaves the user's own backup alone, one changed byte
        makes the copy the user's own, and it is kept next to it."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, suffix, digest in (
                ("en", ".md", "354c26ee77f1fc48ec44cfd9dc1a1ac5f1ec54a45204554257d3132eeb8d2776"),
                ("de", ".de.md", "b2b7cfe49ac0a7f1e0da2f40857895f8224a7f73cbdc1ab700d2514f780bb2da")):
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
                self.assertNotEqual(hashlib.sha256(self.packaged("REVIEW_PROFILES.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"40dfa44:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode != 0 or not proc.stdout:    # no history in an unpacked sdist
                    continue
                self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)
                folder = os.path.join(self.tmp, f"from-v025-{lang}")
                for name in installer.INSTALLED_FILES:
                    self.raw(os.path.join(folder, name), self.packaged(name, lang=lang))
                target = os.path.join(folder, "REVIEW_PROFILES.md")
                self.raw(target, proc.stdout)
                self.raw(target + ".bak", b"my own profiles\n")
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["files"], updated["backups"]),
                                 ("updated", ["REVIEW_PROFILES.md"], {}))
                self.assertEqual(self.raw(target), self.packaged("REVIEW_PROFILES.md", lang=lang))
                self.assertEqual(self.raw(target + ".bak"), b"my own profiles\n")
                self.raw(target, proc.stdout + b" ")
                kept = installer.install_skill_to(folder, lang=lang)
                self.assertEqual(kept["backups"], {"REVIEW_PROFILES.md": target + ".bak.1"})
                self.assertEqual(self.raw(target + ".bak.1"), proc.stdout + b" ")
                self.assertEqual(self.raw(target + ".bak"), b"my own profiles\n")

    def test_eea4dd3_review_profiles_of_v026_are_known_packaged_versions(self):
        """The REVIEW_PROFILES shipped in v0.2.6 stay recognised after the reality-check sharpening:
        an upgrade replaces the untouched copy and leaves the user's own backup alone, one changed byte
        makes the copy the user's own, and it is kept next to it."""
        repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang, suffix, digest in (
                ("en", ".md", "14804b3bc9b58f207bc2b2916db3cd78837af5cb064d4271d952f40f0d1f49bc"),
                ("de", ".de.md", "5a700ba37e4d6a2552b838aef4e969da3faf63793aa0bab52fc9b2b649147f00")):
            with self.subTest(lang=lang):
                self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"])
                self.assertNotEqual(hashlib.sha256(self.packaged("REVIEW_PROFILES.md", lang=lang)).hexdigest(), digest)
                proc = subprocess.run(["git", "-C", repo, "show", f"eea4dd3:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode != 0 or not proc.stdout:    # no history in an unpacked sdist
                    continue
                self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)
                folder = os.path.join(self.tmp, f"from-v026-{lang}")
                for name in installer.INSTALLED_FILES:
                    self.raw(os.path.join(folder, name), self.packaged(name, lang=lang))
                target = os.path.join(folder, "REVIEW_PROFILES.md")
                self.raw(target, proc.stdout)
                self.raw(target + ".bak", b"my own profiles\n")
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["files"], updated["backups"]),
                                 ("updated", ["REVIEW_PROFILES.md"], {}))
                self.assertEqual(self.raw(target), self.packaged("REVIEW_PROFILES.md", lang=lang))
                self.assertEqual(self.raw(target + ".bak"), b"my own profiles\n")
                self.raw(target, proc.stdout + b" ")
                kept = installer.install_skill_to(folder, lang=lang)
                self.assertEqual(kept["backups"], {"REVIEW_PROFILES.md": target + ".bak.1"})
                self.assertEqual(self.raw(target + ".bak.1"), proc.stdout + b" ")
                self.assertEqual(self.raw(target + ".bak"), b"my own profiles\n")

    def test_upgrade_from_1f52652_keeps_user_backups_and_uninstalls_cleanly(self):
        mine = {name: f"my own {name}\n".encode("utf-8") for name in installer.INSTALLED_FILES}
        for lang in ("en", "de"):
            files = self._files_of_1f52652(lang)
            if files is None:
                self.skipTest("no git history with 1f52652")
            with self.subTest(lang=lang):
                folder = os.path.join(self.tmp, f"from-1f52652-{lang}")
                for name, data in files.items():
                    self.raw(os.path.join(folder, name), data)
                    self.raw(os.path.join(folder, name + ".bak"), mine[name])
                updated = installer.install_skill_to(folder, lang=lang)
                self.assertEqual((updated["status"], updated["files"]),
                                 ("updated", list(installer.INSTALLED_FILES)))
                for name in installer.INSTALLED_FILES:
                    self.assertEqual(self.raw(os.path.join(folder, name)), self.packaged(name, lang=lang))
                    if name in files:       # SYSTEM_AND_OPS.md is new: installed, nothing to keep
                        self.assertEqual(self.raw(os.path.join(folder, name + ".bak")), mine[name],
                                         "the user's own backup is never replaced by a file ah01 shipped")
                    else:
                        self.assertFalse(os.path.lexists(os.path.join(folder, name + ".bak")))
                # A folder still holding the untouched 1f52652 files goes completely on uninstall.
                old = os.path.join(self.tmp, f"still-1f52652-{lang}")
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data)
                removed = installer.uninstall_skill_from(old)
                self.assertEqual((removed["status"], removed["files"], removed["kept"]),
                                 ("removed", list(files), []))
                self.assertFalse(os.path.exists(old))
                # One changed byte makes the old handbook the user's own: it stays.
                for name, data in files.items():
                    self.raw(os.path.join(old, name), data + (b" " if name == "SKILL.md" else b""))
                partial = installer.uninstall_skill_from(old)
                self.assertEqual((partial["files"], partial["kept"]),
                                 (["DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md"], ["SKILL.md"]))
                self.assertEqual(os.listdir(old), ["SKILL.md"])


class HookInstallTest(IsolatedCase):
    LAUNCHER = "/opt/tools/bin/ah01"
    STATUS_LAUNCHER = f'"{LAUNCHER}"' if sys.platform == "win32" else LAUNCHER

    def hook_command(self, kind):
        if sys.platform == "win32":
            if kind == "claude":
                return self.LAUNCHER  # the client receives args separately
            if kind == "codex":
                return "ah01 --hook --client codex"
            return f'"{self.LAUNCHER}" --hook --client agy'
        return self.LAUNCHER + " --hook --client " + kind

    def test_claude_settings_keep_everything_else(self):
        path = installer.hook_file("claude")
        self.write(path, json.dumps({"model": "opus", "hooks": {"UserPromptSubmit": [
            {"hooks": [{"type": "command", "command": "date"}]}]}}))
        self.assertFalse(installer.hook_registered("claude"))
        result = installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        self.assertEqual(result["status"], "installed")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["model"], "opus")
        commands = [h["command"] for group in data["hooks"]["UserPromptSubmit"] for h in group["hooks"]]
        self.assertEqual(commands, ["date", self.hook_command("claude")])
        self.assertEqual(len(data["hooks"]["SessionStart"]), 1)
        if sys.platform == "win32":
            self.assertEqual(data["hooks"]["SessionStart"][0]["hooks"][0]["args"], ["--hook", "--client", "claude"])
        self.assertEqual(data["statusLine"]["command"], f"{self.STATUS_LAUNCHER} --statusline")
        self.assertTrue(os.path.isfile(path + ".bak-ah01"))
        self.assertTrue(installer.hook_registered("claude"))
        self.assertEqual(installer.install_hooks_for("claude", launcher=self.LAUNCHER)["status"], "unchanged")

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_private_config_stays_private_and_so_does_its_backup(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        path = self.write(installer.hook_file("claude"), json.dumps({"env": {"TOKEN": "secret"}}))
        os.chmod(path, 0o600)
        self.assertEqual(installer.install_hooks_for("claude", launcher=self.LAUNCHER)["status"], "installed")
        self.assertEqual(self.mode(path), 0o600)
        self.assertEqual(self.mode(path + ".bak-ah01"), 0o600)
        with open(path + ".bak-ah01", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"env": {"TOKEN": "secret"}})
        self.assertEqual(installer.uninstall_hooks_for("claude")["status"], "removed")
        self.assertEqual(self.mode(path), 0o600)
        self.assertEqual([name for name in os.listdir(os.path.dirname(path)) if name.endswith(".tmp")], [])

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_backup_of_an_open_config_is_still_owner_only(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        path = self.write(installer.hook_file("codex"), "{}")
        os.chmod(path, 0o644)
        installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertEqual(self.mode(path), 0o644, "the config keeps the bits it had")
        self.assertEqual(self.mode(path + ".bak-ah01"), 0o600)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_new_config_follows_the_umask(self):
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertEqual(self.mode(installer.hook_file("codex")), 0o600)

    def test_config_behind_a_symlink_is_written_through(self):
        real = self.write(os.path.join(self.tmp, "dotfiles", "settings.json"), "{}")
        os.chmod(real, 0o600)
        link = installer.hook_file("claude")
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        self.assertTrue(os.path.islink(link))
        if sys.platform != "win32":
            self.assertEqual(self.mode(real), 0o600)
        self.assertTrue(installer.hook_registered("claude"))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_skill_backup_is_not_more_open_than_the_file(self):
        folder = os.path.join(self.tmp, "skill")
        target = self.write(os.path.join(folder, "SKILL.md"), "my own notes\n")
        os.chmod(target, 0o600)
        installer.install_skill_to(folder)
        self.assertEqual(self.mode(target), 0o600)
        self.assertEqual(self.mode(target + ".bak"), 0o600)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def legacy_backup(self, kind, config_text, config_mode=0o644):
        """A config with the 0644 backup an older version of the installer left next to it."""
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        path = self.write(installer.hook_file(kind), config_text)
        os.chmod(path, config_mode)
        backup = self.write(path + ".bak-ah01", '{"env": {"TOKEN": "first version"}}')
        os.chmod(backup, 0o644)
        return path, backup

    @unittest.skipIf(sys.platform == "win32", "checks tightening of POSIX permissions on an existing backup")
    def test_open_backup_of_an_older_version_is_closed_and_keeps_its_content(self):
        # Three runs that all meet the old 0644 copy: a change, a run without a change, a removal.
        own = json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": self.hook_command("codex"), "timeout": 5}]}]}})
        cases = (("changing install", "{}", lambda: installer.install_hooks_for("codex", launcher=self.LAUNCHER),
                  "installed"),
                 ("unchanged install", own, lambda: installer.install_hooks_for("codex", launcher=self.LAUNCHER),
                  "unchanged"),
                 ("uninstall", own, lambda: installer.uninstall_hooks_for("codex"), "removed"),
                 ("uninstall without a hook", "{}", lambda: installer.uninstall_hooks_for("codex"), "unchanged"))
        for name, config_text, action, status in cases:
            path, backup = self.legacy_backup("codex", config_text)
            self.assertEqual(self.mode(backup), 0o644, name)
            result = action()
            self.assertEqual(result["status"], status, name)
            self.assertEqual(self.mode(backup), 0o600, name)
            self.assertEqual(self.read(backup), '{"env": {"TOKEN": "first version"}}',
                             f"{name}: the first copy is never overwritten")
            self.assertEqual(len([note for note in result["notes"] if backup in note]), 1,
                             f"{name}: the run says that it closed the copy")
            self.assertEqual(self.mode(path), 0o644, f"{name}: the config itself keeps its bits")
            again = installer.install_hooks_for("codex", launcher=self.LAUNCHER)
            self.assertNotIn(backup, " ".join(again["notes"]), f"{name}: nothing left to close")

    def test_open_backup_behind_a_linked_config_is_closed_as_well(self):
        real = self.write(os.path.join(self.tmp, "dotfiles", "settings.json"), "{}")
        backup = self.write(real + ".bak-ah01", '{"first": true}')
        os.chmod(backup, 0o664)
        link = installer.hook_file("claude")
        os.makedirs(os.path.dirname(link))
        os.symlink(real, link)
        installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        if sys.platform != "win32":
            self.assertEqual(self.mode(backup), 0o600)
        self.assertEqual(self.read(backup), '{"first": true}')

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_owner_only_backup_and_unparsable_config_are_left_as_they_are(self):
        path, backup = self.legacy_backup("codex", "{ not json")
        os.chmod(backup, 0o400)
        result = installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertEqual((result["status"], len(result["notes"])), ("error", 1))
        self.assertEqual(self.mode(backup), 0o400, "already owner-only: not touched")
        os.chmod(backup, 0o644)
        result = installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertEqual((result["status"], len(result["notes"])), ("error", 2), "closed copy and parse error")
        self.assertEqual(self.mode(backup), 0o600, "the copy is closed even when the config cannot be parsed")
        self.assertEqual(self.read(path), "{ not json")

    def test_skill_update_never_reopens_through_an_older_open_backup(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        folder = os.path.join(self.tmp, "skill")
        target = self.write(os.path.join(folder, "SKILL.md"), "private local notes\n")
        os.chmod(target, 0o600)
        backup = self.write(target + ".bak", "copy of an earlier update\n")
        os.chmod(backup, 0o644)
        self.assertEqual(installer.install_skill_to(folder)["status"], "updated")
        # The earlier copy is somebody's own text: it stays, the private notes get a name of their own.
        self.assertEqual(self.read(backup), "copy of an earlier update\n")
        self.assertEqual(self.read(backup + ".1"), "private local notes\n")
        if sys.platform != "win32":
            self.assertEqual(self.mode(backup + ".1"), 0o600, "the 0644 of the old copy must not win over the 0600 file")
        if sys.platform != "win32":
            self.assertEqual(self.mode(target), 0o600)
        self.assertEqual([name for name in os.listdir(folder) if name.endswith(".tmp")], [])

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask or file mode bits")
    def test_write_enforces_the_stricter_of_existing_and_requested_mode(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        path = os.path.join(self.tmp, "file")
        for existing, requested, expected in ((0o644, 0o600, 0o600), (0o600, 0o644, 0o600), (0o640, 0o604, 0o600),
                                              (0o644, None, 0o644), (None, 0o600, 0o600), (None, None, 0o644)):
            if os.path.lexists(path):
                os.unlink(path)
            if existing is not None:
                self.write(path, "old")
                os.chmod(path, existing)
            installer._write(path, "new", mode=requested)
            self.assertEqual(self.mode(path), expected, (existing, requested))
            self.assertEqual(self.read(path), "new")

    def test_only_a_call_of_ah01_itself_counts_as_its_hook(self):
        for kind in ("agy", "claude", "codex"):
            for command in (f"/opt/tools/bin/ah01 --hook --client {kind}", f"ah01 --hook --client {kind}",
                            f"'/opt/my tools/bin/ah01' --hook --client {kind}",
                            f"/usr/bin/python3 -m ah01 --hook --client {kind}",
                            f"/x/venv/bin/python3.12 -m ah01 --hook --client {kind}"):
                self.assertEqual(installer.own_hook_client(command), kind, command)
        for command in ('logger "ah01 --hook --client claude"', "logger ah01 --hook --client claude",
                        "echo /opt/tools/bin/ah01 --hook --client claude",
                        "/usr/local/bin/audit --note 'python3 -m ah01 --hook --client codex'",
                        "/opt/tools/bin/ah01-wrapper --hook --client claude",
                        "/opt/tools/bin/not-ah01 --hook --client claude",
                        "env X=1 /opt/tools/bin/ah01 --hook --client claude",
                        "/opt/tools/bin/ah01 --hook --client claude && say done",
                        "/opt/tools/bin/ah01 --hook --client nobody", "/opt/tools/bin/ah01 --hook",
                        "/opt/tools/bin/ah01 --statusline", "python3 -m other ah01 --hook --client claude",
                        "/opt/tools/bin/ah01 --hook --client 'claude", "", None, 7):
            self.assertIsNone(installer.own_hook_client(command), repr(command))

    def test_hook_that_only_mentions_ah01_in_its_arguments_survives_install_and_uninstall(self):
        mention = {"type": "command", "command": 'logger "ah01 --hook --client claude"'}
        alone = {"type": "command", "command": "logger -t audit ah01 --hook --client claude"}
        data = {"hooks": {"UserPromptSubmit": [{"matcher": "*", "hooks": [mention]}, {"hooks": [alone]}],
                          "SessionStart": [{"hooks": [mention]}]}}
        path = self.write(installer.hook_file("claude"), json.dumps(data))
        self.assertFalse(installer.hook_registered("claude"), "a mention is not a registered hook")
        self.assertEqual(installer.uninstall_hooks_for("claude")["status"], "unchanged")
        self.assertEqual(json.loads(self.read(path)), data)
        self.assertEqual(installer.install_hooks_for("claude", launcher=self.LAUNCHER)["status"], "installed")
        own = self.hook_command("claude")
        self.assertEqual(self.commands(path), [[mention["command"]], [alone["command"]], [own]])
        self.assertEqual(self.commands(path, "SessionStart"), [[mention["command"]], [own]])
        self.assertEqual(installer.install_hooks_for("claude", launcher=self.LAUNCHER)["status"], "unchanged")
        self.assertEqual(installer.uninstall_hooks_for("claude")["status"], "removed")
        self.assertEqual(self.commands(path), [[mention["command"]], [alone["command"]]])
        self.assertEqual(self.commands(path, "SessionStart"), [[mention["command"]]])
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["hooks"]["UserPromptSubmit"][0],
                             {"matcher": "*", "hooks": [mention]})

    def test_mention_in_the_same_group_as_the_real_hook_survives(self):
        for kind in ("claude", "codex"):
            mention = {"type": "command", "command": f'logger "ah01 --hook --client {kind}"'}
            own = {"type": "command", "command": f"/old/bin/ah01 --hook --client {kind}", "timeout": 5}
            path = self.write(installer.hook_file(kind),
                              json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [mention, own]}]}}))
            installer.install_hooks_for(kind, launcher=self.LAUNCHER)
            self.assertEqual(self.commands(path), [[mention["command"]], [self.hook_command(kind)]])
            installer.uninstall_hooks_for(kind)
            self.assertEqual(self.commands(path), [[mention["command"]]])

    def test_agy_entry_that_only_mentions_ah01_survives(self):
        mention = {"type": "command", "command": "logger 'ah01 --hook --client agy'"}
        path = self.write(installer.hook_file("agy"), json.dumps({"mine": {"PreInvocation": [mention]}}))
        self.assertFalse(installer.hook_registered("agy"))
        installer.install_hooks_for("agy", launcher=self.LAUNCHER)
        installer.uninstall_hooks_for("agy")
        self.assertEqual(json.loads(self.read(path)), {"mine": {"PreInvocation": [mention]}})

    def test_status_line_that_only_mentions_ah01_is_somebody_elses(self):
        line = {"type": "command", "command": "my-line --label 'ah01 --statusline'"}
        path = self.write(installer.hook_file("claude"), json.dumps({"statusLine": line}))
        self.assertEqual(installer.statusline_state(), "other")
        installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        installer.uninstall_hooks_for("claude")
        self.assertEqual(json.loads(self.read(path))["statusLine"], line)

    def shared_group(self, kind, event="UserPromptSubmit"):
        """A config in which a foreign hook shares one group with ah01's hook, next to a foreign group."""
        own = {"type": "command", "command": f"/old/bin/ah01 --hook --client {kind}", "timeout": 5}
        other = {"type": "command", "command": "/usr/local/bin/audit-prompt --strict"}
        data = {"hooks": {event: [{"matcher": "*", "hooks": [own, other]},
                                  {"hooks": [{"type": "command", "command": "date"}]}],
                          "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}}
        return self.write(installer.hook_file(kind), json.dumps(data)), other

    def commands(self, path, event="UserPromptSubmit"):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return [[hook["command"] for hook in group["hooks"]] for group in data["hooks"].get(event, [])]

    def test_foreign_hook_in_the_same_group_survives_install_and_uninstall(self):
        for kind in ("claude", "codex"):
            path, other = self.shared_group(kind)
            self.assertEqual(installer.install_hooks_for(kind, launcher=self.LAUNCHER)["status"], "installed")
            self.assertEqual(self.commands(path), [[other["command"]], ["date"],
                                                   [self.hook_command(kind)]], kind)
            with open(path, encoding="utf-8") as handle:
                group = json.load(handle)["hooks"]["UserPromptSubmit"][0]
            self.assertEqual(group, {"matcher": "*", "hooks": [other]}, "matcher and member stay as they were")
            self.assertEqual(installer.install_hooks_for(kind, launcher=self.LAUNCHER)["status"], "unchanged")
            self.assertEqual(installer.uninstall_hooks_for(kind)["status"], "removed")
            self.assertEqual(self.commands(path), [[other["command"]], ["date"]], kind)
            self.assertEqual(self.commands(path, "Stop"), [["say done"]], kind)
            self.assertFalse(installer.hook_registered(kind))

    def test_uninstall_alone_keeps_the_foreign_member_of_a_shared_group(self):
        path, other = self.shared_group("claude")
        self.assertEqual(installer.uninstall_hooks_for("claude")["status"], "removed")
        self.assertEqual(self.commands(path), [[other["command"]], ["date"]])

    def test_agy_groups_keep_their_other_entries(self):
        path = installer.hook_file("agy")
        own = {"type": "command", "command": "/old/bin/ah01 --hook --client agy"}
        other = {"type": "command", "command": "x"}
        self.write(path, json.dumps({"mine": {"PreInvocation": [own, other], "PostInvocation": [other]},
                                     "ah01": {"PreInvocation": [own], "PostInvocation": [other]}}))
        installer.install_hooks_for("agy", launcher=self.LAUNCHER)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["mine"], {"PreInvocation": [other], "PostInvocation": [other]})
        self.assertEqual(data["ah01"]["PostInvocation"], [other], "other events under ah01's key are kept")
        self.assertEqual([e["command"] for e in data["ah01"]["PreInvocation"]],
                         [self.hook_command("agy")])
        installer.uninstall_hooks_for("agy")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"mine": {"PreInvocation": [other], "PostInvocation": [other]},
                                                 "ah01": {"PostInvocation": [other]}})

    def test_reinstall_replaces_the_old_launcher_path(self):
        installer.install_hooks_for("codex", launcher="/old/bin/ah01")
        installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        with open(installer.hook_file("codex"), encoding="utf-8") as handle:
            groups = json.load(handle)["hooks"]["UserPromptSubmit"]
        self.assertEqual([g["hooks"][0]["command"] for g in groups], [self.hook_command("codex")])
        if sys.platform == "win32":
            self.assertEqual(groups[0]["hooks"][0]["commandWindows"], f"& '{self.LAUNCHER}' --hook --client codex")

    def test_existing_statusline_is_only_wrapped_on_request(self):
        path = installer.hook_file("claude")
        self.write(path, json.dumps({"statusLine": {"type": "command", "command": "my-line --fancy", "padding": 0}}))
        result = installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        self.assertEqual(len(result["notes"]), 1)
        self.assertEqual(installer.statusline_state(), "other")
        installer.install_hooks_for("claude", launcher=self.LAUNCHER, wrap_statusline=True)
        with open(path, encoding="utf-8") as handle:
            line = json.load(handle)["statusLine"]
        self.assertEqual(line, {"type": "command", "padding": 0,
                                "command": f"{self.STATUS_LAUNCHER} --statusline --pass-to 'my-line --fancy'"})
        self.assertEqual(installer.statusline_state(), "ours")
        installer.uninstall_hooks_for("claude")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["statusLine"]["command"], "my-line --fancy")
        self.assertNotIn("UserPromptSubmit", data.get("hooks", {}))

    def test_agy_format_and_uninstall(self):
        path = installer.hook_file("agy")
        self.write(path, json.dumps({"other": {"PreInvocation": [{"type": "command", "command": "x"}]}}))
        installer.install_hooks_for("agy", launcher=self.LAUNCHER)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data["ah01"]["PreInvocation"][0]["command"], self.hook_command("agy"))
        self.assertTrue(installer.hook_registered("agy"))
        self.assertFalse(installer.hook_registered("codex"))
        self.assertEqual(installer.uninstall_hooks_for("agy")["status"], "removed")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), {"other": {"PreInvocation": [{"type": "command", "command": "x"}]}})

    def test_unparsable_file_is_left_untouched(self):
        path = self.write(installer.hook_file("codex"), "{ not json")
        result = installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertEqual(result["status"], "error")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{ not json")
        self.assertFalse(installer.hook_registered("codex"))

    def test_codex_feature_switch_is_read(self):
        self.assertIsNone(installer.codex_hooks_enabled())
        self.write(os.path.join(installer.codex_home(), "config.toml"), "[features]\nmemories = true\nhooks = true\n")
        self.assertTrue(installer.codex_hooks_enabled())

    def test_codex_hook_is_only_active_with_the_feature_switched_on(self):
        toml = os.path.join(installer.codex_home(), "config.toml")
        self.assertFalse(installer.hook_active("codex"), "not registered")
        installer.install_hooks_for("codex", launcher=self.LAUNCHER)
        self.assertTrue(installer.hook_registered("codex"))
        self.assertFalse(installer.hook_active("codex"), "registered, feature not stated")
        self.write(toml, "[features]\nhooks = false\n")
        self.assertFalse(installer.hook_active("codex"), "registered, feature switched off")
        self.write(toml, "[features]\nhooks = true\n")
        self.assertTrue(installer.hook_active("codex"))
        installer.install_hooks_for("claude", launcher=self.LAUNCHER)
        self.assertTrue(installer.hook_active("claude"), "the switch only exists in Codex")

    def test_cli_install_and_uninstall(self):
        result = self.cli("--install-hooks", "--target", "codex,agy", "--json")
        data = json.loads(result.stdout)
        self.assertEqual({kind: item["status"] for kind, item in data.items()}, {"codex": "installed", "agy": "installed"})
        self.assertFalse(os.path.exists(installer.hook_file("claude")))
        removed = json.loads(self.cli("--uninstall-hooks", "--json").stdout)
        self.assertEqual(removed["codex"]["status"], "removed")
        self.assertEqual(self.cli("--install-hooks", "--target", "nobody").returncode, 2)


class StatuslineTest(IsolatedCase):
    PAYLOAD = {"session_id": "abc-123", "transcript_path": "/x/t.jsonl", "model": {"display_name": "Opus"},
               "context_window": {"context_window_size": 200000,
                                  "current_usage": {"input_tokens": 1000, "cache_creation_input_tokens": 9000,
                                                    "cache_read_input_tokens": 40000, "output_tokens": 500}}}

    def make_run(self):
        run_id, run_dir = runs.create_run(self.state, "demo")
        runs.write_manifest(run_dir, runs.new_manifest(run_id, "demo", "demo", None, {}, self.tmp, "claude", 1.0))
        return run_dir

    def run_tap(self, argv, payload, **env):
        out = io.StringIO()
        code = statusline.main(argv, stdin=io.BytesIO(json.dumps(payload).encode()), stdout=out,
                               env=dict(os.environ, **env))
        return code, out.getvalue()

    def test_measurement(self):
        self.assertEqual(statusline.measurement(self.PAYLOAD), (50000, 200000, None))
        self.assertEqual(statusline.measurement({"context_window": {"used_percentage": 12.5}}), (None, None, 12.5))
        self.assertEqual(statusline.measurement({}), (None, None, None))

    def test_solo_status_and_claude_subagents(self):
        bus = self.make_run()
        env = dict(AH01_SOLO="1", BUS_DIR=bus, REX_BLOCK="block:7")
        code, line = self.run_tap([], dict(self.PAYLOAD, agent_type="reviewer"), **env)
        self.assertEqual(code, 0)
        self.assertIn("ah01 Solo", line)
        key = runs.ctx_key("conductor", "", "block:7")
        before = runs.read_ctx(bus, key)
        self.assertEqual(before["role"], "solo")
        for marker in ({"agent_id": "id"}, {"isSidechain": True},
                       {"transcript_path": "/x/subagents/a.jsonl"}):
            self.assertIsNone(statusline.store(dict(self.PAYLOAD, session_id="child", **marker), env))
            self.assertEqual(runs.read_ctx(bus, key), before)

    def test_conductor_context_is_stored(self):
        run_dir = self.make_run()
        code, line = self.run_tap([], self.PAYLOAD, AH01_CONDUCTOR="1", BUS_DIR=run_dir, REX_BLOCK="block:7")
        self.assertEqual(code, 0)
        self.assertIn("ctx 25%", line)
        entry = runs.read_ctx(run_dir, runs.ctx_key("conductor", "", "block:7"))
        self.assertEqual((entry["agent"], entry["status"], entry["percent_used"], entry["session_id"]),
                         ("claude", "ok", 25.0, "abc-123"))

    def test_the_model_the_hook_stored_stays_for_the_same_session_only(self):
        run_dir = self.make_run()
        env = {"AH01_WORKER": "w", "BUS_DIR": run_dir, "REX_BLOCK": "block:7"}
        key = runs.ctx_key("worker", "w", "block:7")
        statusline.store(self.PAYLOAD, env)
        self.assertNotIn("model", runs.read_ctx(run_dir, key))
        runs.write_ctx(run_dir, key, dict(runs.read_ctx(run_dir, key), model="claude-sonnet-5-5"))
        statusline.store(self.PAYLOAD, env)
        self.assertEqual(runs.read_ctx(run_dir, key)["model"], "claude-sonnet-5-5")
        statusline.store(dict(self.PAYLOAD, session_id="new-session"), env)
        self.assertNotIn("model", runs.read_ctx(run_dir, key))

    def test_the_model_claude_names_counts_and_a_stored_one_only_for_an_unchanged_transcript(self):
        # The case of the review: the hook stored Opus, a /model switch let Sonnet answer, and the status
        # line kept writing the old Opus, so --list and --watch showed it.
        run_dir = self.make_run()
        transcript = self.write(os.path.join(self.tmp, "t.jsonl"), '{"type": "user"}\n')
        env = {"AH01_WORKER": "w", "BUS_DIR": run_dir, "REX_BLOCK": "block:7"}
        key = runs.ctx_key("worker", "w", "block:7")
        payload = dict(self.PAYLOAD, transcript_path=transcript)
        statusline.store(payload, env)
        runs.write_ctx(run_dir, key, dict(runs.read_ctx(run_dir, key), model="claude-opus-5-5"))
        statusline.store(payload, env)
        self.assertEqual(runs.read_ctx(run_dir, key)["model"], "claude-opus-5-5", "unchanged transcript")
        with open(transcript, "a", encoding="utf-8") as handle:
            handle.write('{"type": "assistant", "message": {"model": "claude-sonnet-5-5"}}\n')
        statusline.store(payload, env)
        self.assertNotIn("model", runs.read_ctx(run_dir, key), "the transcript grew: the old model is dropped")
        for model in ({"id": "claude-sonnet-5-5", "display_name": "Sonnet"}, "claude-sonnet-5-5"):
            statusline.store(dict(payload, model=model), env)
            self.assertEqual(runs.read_ctx(run_dir, key)["model"], "claude-sonnet-5-5")
        for model in ({"display_name": "Opus"}, {"id": "<synthetic>"}, {"id": "two words"}, {"id": 5}, None):
            with self.subTest(model=model):
                self.assertEqual(statusline.model_id({"model": model}), "")

    def test_nothing_is_stored_without_a_role_or_when_isolated(self):
        run_dir = self.make_run()
        self.run_tap([], self.PAYLOAD, BUS_DIR=run_dir, REX_BLOCK="block:7")
        self.run_tap([], self.PAYLOAD, AH01_WORKER="w", AH01_ISOLATED="1", BUS_DIR=run_dir, REX_BLOCK="block:7")
        self.assertFalse(os.path.exists(os.path.join(run_dir, ".runtime")))

    def test_an_idle_status_line_that_repeats_itself_is_no_work(self):
        # Codex' counter-check: two calls, same session, same tokens, 16 seconds apart: 0 active seconds.
        run_dir = self.make_run()
        transcript = os.path.join(self.tmp, "t.jsonl")
        self.write(transcript, '{"type": "assistant"}\n')
        payload = dict(self.PAYLOAD, transcript_path=transcript)
        env = {"AH01_WORKER": "w", "BUS_DIR": run_dir, "REX_BLOCK": "block:7"}
        activity = runs.runtime_path(run_dir, runs.ACTIVITY_FILE)

        def active():
            return runs.read_run_timing(run_dir, 10 ** 10)["active_s"]

        clock = [2_000_000_000.0]
        with mock.patch.object(runs.time, "time", side_effect=lambda: clock[0]):
            self.assertIsNotNone(statusline.store(payload, env))                   # the first entry starts
            clock[0] += 16
            self.assertIsNotNone(statusline.store(payload, env))                   # a timer call, nothing moved
            self.assertEqual(active(), 0.0)
            with open(activity, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["last_ts"], 2_000_000_000.0)
            entry = runs.read_ctx(run_dir, runs.ctx_key("worker", "w", "block:7"))
            self.assertEqual(entry["percent_used"], 25.0)                          # the context is still kept
            clock[0] += 16
            more = json.loads(json.dumps(payload))
            more["context_window"]["current_usage"]["input_tokens"] += 2000        # a new answer: tokens moved
            statusline.store(more, env)
            self.assertEqual(active(), 32.0)
            clock[0] += 16
            statusline.store(more, env)                                            # idle again
            self.assertEqual(active(), 32.0)
            with open(transcript, "a", encoding="utf-8") as handle:                # the transcript grew
                handle.write('{"type": "tool_result"}\n')
            clock[0] += 16
            statusline.store(more, env)
            self.assertEqual(active(), 64.0)
            clock[0] += 16
            statusline.store(dict(more, session_id="other"), env)                  # another session
            self.assertEqual(active(), 80.0)

    def test_shows_progress(self):
        entry = {"session_id": "s", "used": 1, "limit": 2, "percent_used": 50.0, "transcript_mtime_ns": 5,
                 "transcript_size": 9, "measured_at": "later"}
        self.assertTrue(statusline.shows_progress(None, entry))
        self.assertFalse(statusline.shows_progress(dict(entry, measured_at="earlier"), entry))
        for key, value in (("session_id", "t"), ("used", 3), ("limit", 4), ("percent_used", 51.0),
                           ("transcript_mtime_ns", 6), ("transcript_size", 10)):
            self.assertTrue(statusline.shows_progress(dict(entry, **{key: value}), entry), key)
        bare = {k: v for k, v in entry.items() if not k.startswith("transcript")}
        self.assertFalse(statusline.shows_progress(bare, bare))                     # no transcript: numbers only
        self.assertIsNone(statusline.transcript_stamp("relative.jsonl"))
        self.assertIsNone(statusline.transcript_stamp(os.path.join(self.tmp, "missing.jsonl")))
        self.assertIsNone(statusline.transcript_stamp(self.tmp))                    # a folder is no transcript

    def test_pass_to_runs_the_other_command(self):
        command = f'"{sys.executable}" -c "import sys; print(sys.stdin.read()); sys.exit(3)"'
        result = self.cli("--statusline", "--pass-to", command, stdin=json.dumps(self.PAYLOAD))
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout), self.PAYLOAD)


if __name__ == "__main__":
    unittest.main()


class PiSetupTest(NoSystemAgents):
    """Pi is optional and worker-only: no skill, no hook, never switched on unasked, and --doctor checks
    its models.json without ever opening auth.json."""
    SECRET = "sk-test-secret-value"

    def pi_home(self, models=None):
        folder = os.path.join(self.home, ".pi", "agent")
        self.write(os.path.join(folder, "auth.json"), json.dumps({"ollama": {"key": self.SECRET}}))
        if models is not None:
            self.write(os.path.join(folder, "models.json"), json.dumps(models))
        return folder

    def test_installer_never_takes_pi_for_another_client(self):
        for call in (installer.skill_dir, installer.hook_file):
            with self.subTest(call=call.__name__), self.assertRaisesRegex(ValueError, "pi has no skill and no hook"):
                call("pi")
        self.assertFalse(installer.hook_active("pi"))
        with self.assertRaisesRegex(ValueError, "pi has no skill and no hook"):
            installer.targets("pi")
        with self.assertRaisesRegex(ValueError, "pi has no skill and no hook"):
            installer.targets("claude,pi")
        self.assertEqual(installer.targets("all", agents.VALID_AGENTS), ["agy", "claude", "codex"])
        self.assertEqual(installer.targets(None, ("claude", "pi")), ["claude"])
        result = self.cli("--install-skill", "--target", "pi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pi has no skill and no hook", result.stderr + result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_first_init_never_switches_pi_on_and_installs_nothing_for_it(self):
        for name in ("claude", "agy", "pi"):
            self.fake_bin(name)
        data = json.loads(self.cli("--init", "--json").stdout)
        # The subprocess also sees CLIs in the usual system locations: pi there or not, it stays off.
        self.assertIn("agy", data["config"]["enabled_agents"])
        self.assertNotIn("pi", data["config"]["enabled_agents"])
        self.assertNotIn("pi", data["config"])
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertNotIn("[pi]", handle.read())
        result = self.cli("--init", "--agents", "agy,claude,codex,pi", "--install-skill", "--install-hooks",
                          "--json")
        self.assertNotIn("Traceback", result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["config"]["enabled_agents"], ["agy", "claude", "codex", "pi"])
        self.assertEqual(set(data["skills"]), {"agy", "claude", "codex"})
        self.assertEqual(set(data["hooks"]), {"agy", "claude", "codex"})
        self.assertFalse(os.path.exists(os.path.join(self.home, ".pi")))
        self.assertIn("pi", data["config"])
        refused = self.cli("--init", "--agents", "pi", "--json")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("Pi only works as a worker", refused.stdout + refused.stderr)

    def test_a_refused_key_in_extra_args_never_reaches_config_or_doctor(self):
        self.fake_bin("claude")
        self.fake_bin("pi")
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "ollama/x"\n'
                                     'extra_args = ["--no-mcp", "--api-key=FAKE-SECRET-MARKER"]\n')
        for args in (("--config", "--json"), ("--doctor", "--json"), ("--config",), ("--doctor",),
                     ("--lang", "de", "--doctor")):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertNotIn("Traceback", result.stderr)
                self.assertNotIn("FAKE-SECRET-MARKER", result.stdout + result.stderr)
        shown = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(shown["pi"]["extra_args"], [])
        self.assertTrue(any("entry 2" in warning for warning in shown["warnings"]), shown["warnings"])

    def test_doctor_with_only_pi_enabled_names_no_conductor_and_fails(self):
        for name in ("agy", "claude", "pi"):
            self.fake_bin(name)
        self.write(self.config_file, 'enabled_agents = ["pi"]\n[pi]\ndefault_model = "ollama/x"\n')
        config._cache.clear()
        result = doctor.collect()
        self.assertFalse(result["ok"])
        self.assertEqual(result["usable_agents"], ["pi"])
        self.assertIsNone(result["conductor"]["effective"])
        conductor = [c for c in result["checks"] if c["name"] == "conductor"]
        self.assertEqual([c["status"] for c in conductor], ["fail"])
        self.assertIn("No agent that can conduct is enabled", conductor[0]["detail"])
        self.assertFalse([c for c in result["checks"] if "Default conductor" in c["detail"]])
        for kind in ("agy", "claude", "codex"):
            self.assertFalse([c for c in result["checks"] if c["status"] == "ok" and c["name"] == f"agent_{kind}"])
        english = self.cli("--doctor")
        self.assertEqual(english.returncode, 1)
        self.assertNotIn("Default conductor", english.stdout)
        self.assertIn("No agent that can conduct is enabled (only workers: pi).", english.stdout)
        german = self.cli("--lang", "de", "--doctor")
        self.assertEqual(german.returncode, 1)
        self.assertIn("Kein Agent aktiviert, der dirigieren kann (nur Worker: pi).", german.stdout)
        self.assertNotIn("Standard-Dirigent", german.stdout)
        data = json.loads(self.cli("--doctor", "--json").stdout)
        self.assertFalse(data["ok"])
        self.assertIsNone(data["conductor"]["effective"])

    def test_doctor_with_an_enabled_but_missing_conductor_and_only_pi_installed_fails(self):
        self.fake_bin("pi")
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "ollama/x"\n')
        config._cache.clear()
        result = doctor.collect()
        self.assertFalse(result["ok"])
        self.assertIn("conductor_usable", result["failed"])

    def test_config_shows_pi_only_once_it_is_used(self):
        plain = self.cli("--config")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("pi worker", plain.stdout)
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "ollama/qwen3:32b"\n'
                                     'extra_args = ["--no-mcp"]\n')
        shown = self.cli("--config")
        self.assertIn("  pi worker:               model ollama/qwen3:32b, effort -, offline true, max parallel 1, "
                      "extra args --no-mcp", shown.stdout)
        german = self.cli("--lang", "de", "--config")
        self.assertIn("  Pi-Worker:               Modell ollama/qwen3:32b", german.stdout)
        self.assertIn("max. parallel 1, weitere Optionen --no-mcp", german.stdout)
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n[pi]\nmax_parallel = 2\n')
        self.assertIn("max parallel 2", self.cli("--config").stdout)
        self.assertEqual(json.loads(self.cli("--config", "--json").stdout)["pi"]["max_parallel"], 2)

    def test_doctor_checks_pi_only_when_enabled_and_never_reads_its_keys(self):
        self.fake_bin("claude")
        self.fake_bin("pi")
        self.pi_home({"providers": {"ollama": {"apiKey": self.SECRET, "models": [
            {"id": "qwen3:32b", "contextWindow": 65536}, {"id": "small"}]}}})
        plain = doctor.collect()
        self.assertNotIn("pi", plain["agents"])
        self.assertFalse([c for c in plain["checks"] if c["name"].startswith("pi_")])
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "qwen3:32b"\n')
        config._cache.clear()
        real_open = os.open
        opened = []

        def spy(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        with mock.patch("os.open", side_effect=spy):
            result = doctor.collect()
        self.assertFalse([path for path in opened if path.endswith("auth.json")])
        self.assertIn("pi", result["agents"])
        checks = {c["name"]: c for c in result["checks"] if c["name"].startswith("pi_")}
        self.assertEqual(checks["pi_models"]["status"], "ok")
        self.assertEqual(checks["pi_default_model"]["status"], "ok")
        self.assertIn("ollama/qwen3:32b (65536 tokens context)", checks["pi_default_model"]["detail"])
        self.assertNotIn(self.SECRET, json.dumps(result))
        self.assertNotIn("pi", result["skills"])
        self.assertNotIn("pi", result["hooks"])
        for model, status in (("small", "info"), ("unknown", "warn"), ("", "info")):
            with self.subTest(model=model):
                self.write(self.config_file, f'enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "{model}"\n')
                config._cache.clear()
                checks = {c["name"]: c for c in doctor.collect()["checks"] if c["name"].startswith("pi_")}
                self.assertEqual(checks["pi_default_model"]["status"], status)
        os.remove(os.path.join(self.home, ".pi", "agent", "models.json"))
        checks = {c["name"]: c for c in doctor.collect()["checks"] if c["name"].startswith("pi_")}
        self.assertEqual(checks["pi_models"]["status"], "info")
        through_cli = self.cli("--doctor", "--json")
        self.assertNotIn("Traceback", through_cli.stderr)
        self.assertIn("pi", json.loads(through_cli.stdout)["agents"])
