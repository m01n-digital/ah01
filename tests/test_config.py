"""config.toml: location, defaults, validation, the conductor choice and ah01 --init."""
import json
import os
import stat
import sys
import unittest
from unittest import mock

from tests.helpers import IsolatedCase

from ah01 import agents, config

SAMPLE = '''
# a comment
language = "de"
enabled_agents = ["claude", "codex"]   # trailing comment
default_conductor = "claude"

[quota_limits]
claude = 75
codex = "none"

[context]
handover_percent = 66
worker_rotation_percent = 55

[quota]
fetch_claude_usage = false

[board]
auto_open = false
editor_command = ["code", "--goto", "{file}"]
viewer_command = ["glow", "{file}"]
'''


class LocationTest(IsolatedCase):
    def test_explicit_file_wins(self):
        self.assertEqual(config.config_path(), self.config_file)

    def test_xdg_config_home(self):
        del os.environ["AH01_CONFIG"]
        self.assertEqual(config.config_path(), os.path.join(self.tmp, "config", "ah01", "config.toml"))

    def test_home_fallback(self):
        del os.environ["AH01_CONFIG"]
        del os.environ["XDG_CONFIG_HOME"]
        self.assertEqual(config.config_path(), os.path.join(self.home, ".config", "ah01", "config.toml"))


class LoadTest(IsolatedCase):
    def test_defaults_without_a_file(self):
        cfg = config.load()
        self.assertFalse(cfg.exists)
        self.assertEqual(cfg.max_workers_in_window, 6)
        self.assertEqual(cfg.language, "en")
        self.assertEqual(cfg.enabled_agents, agents.DEFAULT_ENABLED_AGENTS)
        self.assertNotIn("pi", cfg.enabled_agents)
        self.assertEqual(cfg.conductor, "auto")
        self.assertEqual(cfg.quota_limits, {"claude": 70, "codex": 85, "agy": None, "pi": None})
        self.assertEqual(cfg.session_limits, {"claude": 90, "codex": 90, "agy": None, "pi": None})
        self.assertEqual(cfg.as_dict()["quota_limits"], {"agy": None, "claude": 70, "codex": 85})
        self.assertNotIn("pi", cfg.as_dict())
        self.assertEqual((cfg.session_limit("claude"), cfg.session_limit("agy")), (90, None))
        self.assertEqual((cfg.handover_percent, cfg.worker_rotation_percent, cfg.agy_window_tokens),
                         (80, 75, 512000))
        self.assertEqual((cfg.board_auto_open, cfg.board_editor, cfg.board_viewer), (True, (), ()))
        self.assertEqual(cfg.roles, config.DEFAULT_ROLES)
        self.assertEqual(cfg.warnings, ())

    def test_values_from_the_file(self):
        self.write(self.config_file, SAMPLE)
        cfg = config.load()
        self.assertTrue(cfg.exists)
        self.assertEqual(cfg.max_workers_in_window, 6)
        self.assertEqual(cfg.language, "de")
        self.assertEqual(cfg.enabled_agents, ("claude", "codex"))
        self.assertFalse(cfg.is_enabled("agy"))
        self.assertEqual(cfg.conductor, "claude")
        self.assertEqual(cfg.quota_limit("claude"), 75)
        self.assertIsNone(cfg.quota_limit("codex"))
        # SAMPLE is a file from before [session_limits] existed: the defaults apply, without a warning.
        self.assertEqual(cfg.session_limits, config.DEFAULT_SESSION_LIMITS)
        self.assertEqual((cfg.handover_percent, cfg.worker_rotation_percent), (66, 55))
        self.assertFalse(cfg.fetch_claude_usage)
        self.assertFalse(cfg.board_auto_open)
        self.assertEqual(cfg.board_editor, ("code", "--goto", "{file}"))
        self.assertEqual(cfg.board_viewer, ("glow", "{file}"))
        self.assertEqual(cfg.warnings, ())
        shown = cfg.as_dict()
        self.assertEqual((shown["board_auto_open"], shown["board_editor_command"], shown["board_viewer_command"]),
                         (False, ["code", "--goto", "{file}"], ["glow", "{file}"]))

    def test_worker_limit_validates_both_toml_parsers(self):
        for raw in ("", "1", "4", "12", "0", "-1", "13", "true", "6.5", '"six"'):
            source = "[layout]\n" + (f"max_workers_in_window = {raw}\n" if raw else "")
            for parser in (config.parse_toml, config.parse_minimal_toml):
                with self.subTest(raw=raw, parser=parser.__name__):
                    cfg = config.from_data(parser(source), self.config_file)
                    valid = raw in ("", "1", "4", "12")
                    self.assertEqual(cfg.max_workers_in_window, int(raw) if valid and raw else 6)
                    if valid:
                        self.assertEqual(cfg.warnings, ())
                    else:
                        self.assertEqual(len(cfg.warnings), 1)
                        self.assertIn("layout.max_workers_in_window", cfg.warnings[0])

    def test_board_settings_that_make_no_sense_fall_back_with_a_warning(self):
        self.write(self.config_file, '[board]\nauto_open = "yes"\neditor_command = "vim {file}"\n'
                                     'viewer_command = ["glow", 3]\n')
        cfg = config.load()
        self.assertEqual((cfg.board_auto_open, cfg.board_editor, cfg.board_viewer), (True, (), ()))
        self.assertEqual(len(cfg.warnings), 3)
        for name in ("board.auto_open", "board.editor_command", "board.viewer_command"):
            self.assertTrue(any(name in warning for warning in cfg.warnings), name)
        self.write(self.config_file, '[board]\neditor_command = []\nviewer_command = []\nauto_open = true\n')
        cfg = config.load()
        self.assertEqual((cfg.board_auto_open, cfg.board_editor, cfg.board_viewer, cfg.warnings), (True, (), (), ()))

    def test_inline_table_for_quota_limits(self):
        self.write(self.config_file, 'quota_limits = { claude = 60, codex = 90, agy = 50 }\n')
        self.assertEqual(config.load().quota_limits, {"claude": 60, "codex": 90, "agy": 50, "pi": None})

    def test_bad_values_fall_back_with_a_warning(self):
        self.write(self.config_file, 'language = "fr"\nenabled_agents = ["claude", "gpt"]\n'
                                     'default_conductor = "agy"\n[context]\nhandover_percent = 150\n')
        cfg = config.load()
        self.assertEqual(cfg.language, "en")
        self.assertEqual(cfg.enabled_agents, ("claude",))
        self.assertEqual(cfg.conductor, "auto")  # agy is not enabled
        self.assertEqual(cfg.handover_percent, 80)
        self.assertEqual(len(cfg.warnings), 4)

    def test_broken_file_never_raises(self):
        self.write(self.config_file, "this is = = not toml [\n")
        cfg = config.load()
        self.assertEqual(cfg.enabled_agents, agents.DEFAULT_ENABLED_AGENTS)
        self.assertEqual(len(cfg.warnings), 1)

    def test_reload_after_a_change(self):
        self.write(self.config_file, 'language = "de"\n')
        self.assertEqual(config.load().language, "de")
        self.write(self.config_file, 'language = "en"\n# longer file\n')
        self.assertEqual(config.load().language, "en")

    def test_minimal_parser_agrees_with_tomllib(self):
        for text in (SAMPLE, config.render(config.load()),
                     'a = [\n  "x",  # one\n  "y",\n]\nq = { claude = 70, agy = "none" }\n[t.u]\nk = true\n'):
            self.assertEqual(config.parse_minimal_toml(text), config.parse_toml(text))

    def test_minimal_parser_reads_free_text_and_quoted_keys(self):
        text = ('[roles]\ncode = "claude [large] {x} # no comment, a = b"  # a comment\n'
                '"data science" = "agy"\n"a=b" = \'c "d"\'\nMobile-2 = ["agy", "codex, [x"]\n'
                'path = "C:\\\\x\\\\"\nquote = "say \\"hi\\" \\u00e4"\n[t."u.v"]\nk = { "p q" = 1 }\n')
        parsed = config.parse_minimal_toml(text)
        self.assertEqual(parsed["roles"], {"code": "claude [large] {x} # no comment, a = b",
                                           "data science": "agy", "a=b": 'c "d"',
                                           "Mobile-2": ["agy", "codex, [x"], "path": "C:\\x\\",
                                           "quote": 'say "hi" ä'})
        if config._toml is not None:
            self.assertEqual(parsed, config._toml.loads(text))

    def test_minimal_parser_reports_the_line(self):
        with self.assertRaises(ValueError) as caught:
            config.parse_minimal_toml('language = "en"\nnonsense\n')
        self.assertIn("line 2", str(caught.exception))


class BrokenFileTest(IsolatedCase):
    """A config.toml with wrong types or a key that is set twice: never a crash, and the same warning
    and the same values whichever parser reads it (tomllib from Python 3.11 on, the built-in one on 3.10)."""

    WRONG_TYPES = {
        "enabled_agents = true\n": "enabled_agents = True is not a list of agent names",
        "enabled_agents = 5\n": "enabled_agents = 5 is not a list of agent names",
        "enabled_agents = 1.5\n": "enabled_agents = 1.5 is not a list of agent names",
        "[enabled_agents]\nclaude = true\n": "is not a list of agent names",
        "enabled_agents = [true, 7, [\"claude\"]]\n": "enabled_agents: unknown agent(s) True, 7, ['claude'] ignored",
        "language = true\n": "language = True is unknown",
        "language = [\"de\"]\n": "language = ['de'] is unknown",
        "default_conductor = true\n": "default_conductor = True is unknown",
        "default_conductor = 3\n": "default_conductor = 3 is unknown",
        "quota_limits = true\n": "quota_limits = True is not a table",
        "context = 5\n": "context = 5 is not a table",
        "quota = [1, 2]\n": "quota = [1, 2] is not a table",
        "board = \"yes\"\n": "board = 'yes' is not a table",
        "roles = true\n": "roles = True is not a table",
        "[context]\nhandover_percent = true\n": "context.handover_percent = True is not a percentage",
        "[context]\nworker_rotation_percent = false\n": "context.worker_rotation_percent = False is not a percentage",
        "[context]\nhandover_percent = [64]\n": "context.handover_percent = [64] is not a percentage",
        "[context]\nagy_window_tokens = true\n": "context.agy_window_tokens = True is not a token count",
        "[quota_limits]\nclaude = true\ncodex = [1]\n": "quota_limits.claude = True is not a percentage",
        "session_limits = true\n": "session_limits = True is not a table",
        "[session_limits]\nclaude = true\ncodex = 500\nagy = \"soon\"\n":
            "session_limits.codex = 500 is not a percentage between 1 and 100, using 90.",
        "[quota]\nfetch_claude_usage = 1\n": "quota.fetch_claude_usage = 1 is not true or false",
        "[board]\nauto_open = \"no\"\neditor_command = true\n": "board.auto_open = 'no' is not true or false",
    }
    DUPLICATES = (
        '[roles]\ncode = "claude"\ncode = "codex"\n',                # the case of the review
        'language = "de"\nlanguage = "en"\n',                         # top level
        'language = "de"\n"language" = "en"\n',                       # the same key, once quoted
        '[context]\nhandover_percent = 60\n\n[quota]\n\n[context]\nworker_rotation_percent = 50\n',  # a table twice
        '[roles]\ncode = "claude"\n[roles]\ndocs = "agy"\n',
        'quota_limits = { claude = 70, claude = 80 }\n',              # inside an inline table
        '[quota_limits]\nclaude = 70\n\n[quota_limits]\ncodex = 80\n',
        '[session_limits]\nclaude = 90\nclaude = 95\n',             # the 5 hour limits: a key twice,
        '[session_limits]\nclaude = 90\n\n[session_limits]\ncodex = 80\n',   # the table twice,
        'session_limits = { codex = 70, codex = 80 }\n',             # and inside an inline table
    )

    def parsers(self):
        """(name, switch) per parser this Python has: the switch makes config.load use that parser."""
        found = [("built-in", mock.patch.object(config, "_toml", None))]
        if config._toml is not None:
            found.append(("tomllib", mock.patch.object(config, "_toml", config._toml)))
        return found

    def load_with(self, switch, text):
        self.write(self.config_file, text)
        config._cache.clear()
        with switch:
            return config.load()

    def test_wrong_types_never_crash_and_fall_back_with_a_warning(self):
        defaults = config.Config(path=self.config_file)
        for text, warning in self.WRONG_TYPES.items():
            seen = []
            for name, switch in self.parsers():
                cfg = self.load_with(switch, text)
                self.assertTrue(any(warning in line for line in cfg.warnings), (name, text, cfg.warnings))
                self.assertEqual((cfg.language, cfg.enabled_agents, cfg.conductor, cfg.handover_percent,
                                  cfg.worker_rotation_percent, cfg.agy_window_tokens, cfg.fetch_claude_usage,
                                  cfg.board_auto_open, cfg.board_editor, cfg.roles),
                                 (defaults.language, defaults.enabled_agents, defaults.conductor,
                                  defaults.handover_percent, defaults.worker_rotation_percent,
                                  defaults.agy_window_tokens, defaults.fetch_claude_usage,
                                  defaults.board_auto_open, defaults.board_editor, defaults.roles), (name, text))
                self.assertEqual(cfg.quota_limits, defaults.quota_limits, (name, text))
                self.assertEqual(cfg.session_limits, defaults.session_limits, (name, text))
                json.dumps(cfg.as_dict())
                seen.append((cfg.as_dict(), cfg.warnings))
            self.assertTrue(all(entry == seen[0] for entry in seen), f"the parsers disagree on {text!r}")

    def test_session_limits_read_the_same_with_both_parsers(self):
        for text, expected in (
                ('[session_limits]\nclaude = 80\ncodex = "none"\nagy = 95\n', {"claude": 80, "codex": None, "agy": 95}),
                ('session_limits = { claude = 100, codex = 0 }\n', {"claude": 100, "codex": None, "agy": None}),
                ('[session_limits]\ncodex = false\n', {"claude": 90, "codex": None, "agy": None}),
                # A config.toml written before the table existed: the defaults, and nothing to report.
                ('language = "de"\n[quota_limits]\nclaude = 75\n', {"claude": 90, "codex": 90, "agy": None})):
            for name, switch in self.parsers():
                cfg = self.load_with(switch, text)
                self.assertEqual(cfg.session_limits, dict(expected, pi=None), (name, text))
                self.assertEqual(cfg.as_dict()["session_limits"], expected, (name, text))
                self.assertEqual(cfg.warnings, (), (name, text))
        # A bad value only costs that one value, and the warning names table and default.
        for name, switch in self.parsers():
            cfg = self.load_with(switch, '[session_limits]\nclaude = 0.5\nagy = 101\ncodex = 77\n')
            self.assertEqual(cfg.session_limits, {"claude": 90, "codex": 77, "agy": None, "pi": None}, name)
            self.assertEqual(cfg.warnings, (
                "session_limits.agy = 101 is not a percentage between 1 and 100, using none.",
                "session_limits.claude = 0.5 is not a whole percentage between 1 and 100, using 90."), name)

    def test_inline_table_that_is_opened_again_is_a_parse_error_for_both_parsers(self):
        # tomllib rejects a [table] header for a table that an inline table already completed. The
        # built-in parser of Python 3.10 used to merge the two and took both limits without a word.
        for text, line in (
                ('session_limits = {claude = 81}\n[session_limits]\ncodex = 75\n', 2),
                ('quota_limits = { claude = 50 }\n\n[quota_limits]\ncodex = 60\n', 3),
                ('[context]\nlimits = { a = 1 }\n[context.limits]\nb = 2\n', 3),          # below a table
                ('x = { inner = { a = 1 } }\n[x.inner]\nb = 2\n', 2),                     # a nested inline table
                ('x = { a = 1 }\n[x.deeper]\nb = 2\n', 2)):                               # a child of one
            with self.assertRaises(ValueError, msg=text) as caught:
                config.parse_minimal_toml(text)
            self.assertRegex(str(caught.exception), rf"^line {line}: \[[\w.]+\] opens an inline table again$")
            if config._toml is not None:
                with self.assertRaises(ValueError, msg=text):
                    config._toml.loads(text)
            seen = []
            for name, switch in self.parsers():
                cfg = self.load_with(switch, text)
                self.assertEqual(len(cfg.warnings), 1, (name, text))
                self.assertIn("could not be read", cfg.warnings[0])
                self.assertIn("opens an inline table again", cfg.warnings[0])
                self.assertIn("Defaults are in use.", cfg.warnings[0])
                self.assertEqual((cfg.session_limits, cfg.quota_limits),
                                 (config.DEFAULT_SESSION_LIMITS, config.DEFAULT_QUOTA_LIMITS), (name, text))
                seen.append(cfg.as_dict())
            self.assertTrue(all(entry == seen[0] for entry in seen), (text, [entry["warnings"] for entry in seen]))
        # An inline table on its own, and a table next to one, are still fine.
        for text in ('session_limits = {claude = 81}\n[quota_limits]\ncodex = 75\n',
                     '[a]\nx = { b = 1 }\n[a.y]\nb = 2\n'):
            parsed = config.parse_minimal_toml(text)
            if config._toml is not None:
                self.assertEqual(parsed, config._toml.loads(text), text)

    def test_fraction_of_a_limit_is_reported_and_never_cut_off(self):
        # 89.9 used to be taken as 89 without a warning. A limit is a whole percentage.
        for table, default in (("quota_limits", 70), ("session_limits", 90)):
            for name, switch in self.parsers():
                cfg = self.load_with(switch, f"[{table}]\nclaude = 89.9\ncodex = 90.0\nagy = 0.0\n")
                limits = cfg.quota_limits if table == "quota_limits" else cfg.session_limits
                defaults = config.DEFAULT_QUOTA_LIMITS if table == "quota_limits" else config.DEFAULT_SESSION_LIMITS
                self.assertEqual(limits, defaults, (name, table))
                self.assertEqual(limits["claude"], default)
                self.assertEqual(cfg.warnings, (
                    f"{table}.agy = 0.0 is not a whole percentage between 1 and 100, using none.",
                    f"{table}.claude = 89.9 is not a whole percentage between 1 and 100, using {default}.",
                    f"{table}.codex = 90.0 is not a whole percentage between 1 and 100, "
                    f"using {defaults['codex']}."), (name, table))
                # Whole numbers, 0, false and "none" keep their meaning, and stay whole numbers.
                cfg = self.load_with(switch, f'[{table}]\nclaude = 89\ncodex = 0\nagy = "none"\n')
                limits = cfg.quota_limits if table == "quota_limits" else cfg.session_limits
                self.assertEqual((limits, cfg.warnings), ({"claude": 89, "codex": None, "agy": None, "pi": None}, ()),
                                 name)
                self.assertIs(type(limits["claude"]), int)

    def test_wrong_type_does_not_stop_the_commands(self):
        for text in ("enabled_agents = true\n", "[context]\nhandover_percent = true\n"):
            self.write(self.config_file, text)
            shown = self.cli("--config", "--json")
            self.assertEqual((shown.returncode, shown.stderr), (0, ""), text)
            data = json.loads(shown.stdout)
            self.assertEqual((data["enabled_agents"], data["handover_percent"]), (["agy", "claude", "codex"], 80))
            self.assertEqual(len(data["warnings"]), 1)
            self.assertIn("Warning: ", self.cli("--config").stdout)
            self.assertEqual(self.cli("--doctor", "--json").stderr, "")

    def test_key_or_table_that_is_set_twice_is_a_parse_error_for_both_parsers(self):
        for text in self.DUPLICATES:
            with self.assertRaises(ValueError, msg=text):
                config.parse_minimal_toml(text)
            if config._toml is not None:
                with self.assertRaises(ValueError, msg=text):
                    config._toml.loads(text)
            seen = []
            for name, switch in self.parsers():
                cfg = self.load_with(switch, text)
                self.assertEqual(len(cfg.warnings), 1, (name, text))
                self.assertIn("could not be read", cfg.warnings[0])
                self.assertRegex(cfg.warnings[0], r"\((line \d+: )?(duplicate key '\w+'|the table \[\w+\] is defined twice)\)")
                self.assertIn("Defaults are in use.", cfg.warnings[0])
                self.assertTrue(cfg.exists)
                seen.append(cfg.as_dict())
            # Not the last of the two values and not the first: the defaults, and word for word the same
            # warning, whichever parser read the file.
            self.assertEqual(dict(seen[0], warnings=[]),
                             dict(config.Config(path=self.config_file, exists=True).as_dict(), warnings=[]))
            self.assertTrue(all(entry == seen[0] for entry in seen), (text, [entry["warnings"] for entry in seen]))

    def test_other_parse_errors_read_the_same_for_both_parsers_too(self):
        for text in ('language = "en"\nnonsense\n', 'language = \n', '[context\nhandover_percent = 1\n'):
            seen = [self.load_with(switch, text).warnings for _, switch in self.parsers()]
            self.assertEqual(len(seen[0]), 1, text)
            self.assertTrue(all(entry == seen[0] for entry in seen), (text, seen))

    def test_duplicate_key_names_its_line(self):
        with self.assertRaises(ValueError) as caught:
            config.parse_minimal_toml('[roles]\ncode = "claude"\ndocs = "agy"\ncode = "codex"\n')
        self.assertEqual(str(caught.exception), "line 4: duplicate key 'code'")
        with self.assertRaises(ValueError) as caught:
            config.parse_minimal_toml('[roles]\na = "b"\n\n[roles]\n')
        self.assertEqual(str(caught.exception), "line 4: the table [roles] is defined twice")

    def test_what_is_no_duplicate_still_reads_the_same(self):
        for text in ('[roles]\ncode = "a"\n\n[context]\ncode = 1\n',            # the same name in two tables
                     '[a.b]\nx = 1\n\n[a]\ny = 2\n\n[a.c]\nx = 3\n',          # a parent table opened later
                     'x = { a = 1, b = { a = 2 } }\n', SAMPLE):
            parsed = config.parse_minimal_toml(text)
            if config._toml is not None:
                self.assertEqual(parsed, config._toml.loads(text), text)
        with self.assertRaises(ValueError):
            config.parse_minimal_toml('[a.b]\nx = 1\n\n[a]\nb = 2\n')     # b already is a table of a


class RolesTest(IsolatedCase):
    def parsers(self):
        """Both ways a file is read: tomllib where Python has it, and the parser of Python 3.10."""
        return [config.parse_minimal_toml] + ([config._toml.loads] if config._toml is not None else [])

    def test_missing_table_means_the_default_proposal(self):
        self.write(self.config_file, 'language = "de"\n')
        cfg = config.load()
        self.assertEqual((cfg.roles, cfg.warnings), (config.DEFAULT_ROLES_DE, ()))
        self.assertEqual(list(cfg.roles), ["code", "backend_and_infra", "review_and_security",
                                           "design_and_copy", "images", "research"])
        self.assertEqual(cfg.as_dict()["roles"], config.DEFAULT_ROLES_DE)
        cfg.roles["code"] = "changed"   # a copy: the defaults of the module stay what they are
        self.assertTrue(config.DEFAULT_ROLES_DE["code"].startswith("claude"))

    def test_default_roles_separate_tech_and_design_review(self):
        self.assertEqual(list(config.DEFAULT_ROLES), ["code", "backend_and_infra", "review_and_security",
                                                      "design_and_copy", "images", "research"])
        self.assertEqual(list(config.DEFAULT_ROLES_DE), list(config.DEFAULT_ROLES))
        self.assertIn("not design/copy", config.DEFAULT_ROLES["review_and_security"])
        self.assertIn("design, UX, image & content review", config.DEFAULT_ROLES["design_and_copy"])
        self.assertIn("nicht Gestaltung/Text", config.DEFAULT_ROLES_DE["review_and_security"])
        self.assertIn("Design-, UX-, Bild- und Sichtprüfung", config.DEFAULT_ROLES_DE["design_and_copy"])

    def test_german_copy_belongs_to_claude_in_the_german_default(self):
        """German: agy for English copy, claude writes and edits German copy. Design, UX and visual review name three
        vendors in both languages: with agy alone, a conductor of that kind sent all design work to itself."""
        role = config.DEFAULT_ROLES_DE["design_and_copy"]
        self.assertEqual(role, "agy, claude, codex (Design-, UX-, Bild- und Sichtprüfung, Art Direction, Layout; Anbieter "
                               "mischen statt immer dasselbe Modell); englische Texte: agy; deutsche Texte & Lektorat: claude")
        self.assertNotIn("Schreiben und Lektorat", role)
        self.assertEqual(config.default_roles("de")["design_and_copy"], role)
        self.assertEqual(config.DEFAULT_ROLES["design_and_copy"],
                         "agy, claude, codex (design, UX, image & content review, art direction, layout, natural writing, "
                         "editing; mix vendors instead of always the same model)")
        # A fresh config.toml carries the split of its language.
        config.init(language="de")
        self.assertEqual(config.load().roles["design_and_copy"], role)
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertIn("deutsche Texte & Lektorat: claude", handle.read())
        config.init(language="en")
        self.assertEqual(config.load().roles, config.DEFAULT_ROLES)

    def test_the_german_default_of_0_2_18_still_counts_as_untouched(self):
        old = dict(config.DEFAULT_ROLES_DE,
                   design_and_copy="agy (Gestaltungs-, UX-, Bild- und Inhaltsprüfung, Art Direction, Layout, "
                                   "Schreiben und Lektorat)")
        self.assertIn(old, config._PREVIOUS_DEFAULT_ROLES["de"])
        cfg = config.Config(path=self.config_file, exists=True, language="de", roles=old)
        self.write(self.config_file, config.render(cfg))
        config._cache.clear()
        self.assertEqual(config.init(language="en")["config"].roles, config.DEFAULT_ROLES)

    def test_the_defaults_of_0_5_2_still_count_as_untouched(self):
        for lang, other, copy in (
                ("en", "de", "agy (design, UX, image & content review, art direction, layout, natural writing, editing)"),
                ("de", "en", "agy (Design-, UX-, Bild- und Sichtprüfung, Art Direction, Layout, englische Texte); "
                             "deutsche Texte & Lektorat: claude")):
            with self.subTest(lang=lang):
                old = dict(config.default_roles(lang), design_and_copy=copy)
                self.assertIn(old, config._PREVIOUS_DEFAULT_ROLES[lang])
                cfg = config.Config(path=self.config_file, exists=True, language=lang, roles=old)
                self.write(self.config_file, config.render(cfg))
                config._cache.clear()
                self.assertEqual(config.init(language=other)["config"].roles, config.default_roles(other))

    def test_user_roles_replace_the_proposal_with_any_names(self):
        text = ('[roles]\ncode = "codex"\nmobile = "claude (Swift, Kotlin)"\ndocs = ["agy", "claude"]\n'
                'Data-Science_2 = "any"\n"release notes" = "agy"\n')
        expected = {"code": "codex", "mobile": "claude (Swift, Kotlin)", "docs": "agy, claude",
                    "Data-Science_2": "any", "release notes": "agy"}
        for parse in self.parsers():
            cfg = config.from_data(parse(text), self.config_file)
            self.assertEqual((cfg.roles, list(cfg.roles), cfg.warnings), (expected, list(expected), ()), parse)
        self.write(self.config_file, text)
        self.assertEqual(config.load().as_dict()["roles"], expected)

    def test_invalid_values_are_ignored_with_a_warning(self):
        text = ('[roles]\ncode = "claude"\nnumber = 3\nflag = true\nempty = ""\nblank = "   "\n'
                'nothing = []\nmixed = ["agy", 2]\nhollow = ["agy", ""]\ntable = { a = "b" }\n')
        for parse in self.parsers():
            cfg = config.from_data(parse(text), self.config_file)
            self.assertEqual(cfg.roles, {"code": "claude"}, parse)
            self.assertEqual(len(cfg.warnings), 8, cfg.warnings)
            for name in ("number", "flag", "empty", "blank", "nothing", "mixed", "hollow", "table"):
                self.assertTrue(any(w.startswith(f"roles.{name} = ") and w.endswith("Ignored.")
                                    for w in cfg.warnings), name)

    def test_nothing_valid_falls_back_to_the_proposal_with_a_warning(self):
        for text, count in (('[roles]\n', 1), ('[roles]\ncode = 1\ndocs = false\n', 3), ('roles = "claude"\n', 1),
                            ('roles = ["claude"]\n', 1), ('roles = 5\n', 1)):
            for parse in self.parsers():
                cfg = config.from_data(parse(text), self.config_file)
                self.assertEqual(cfg.roles, config.DEFAULT_ROLES, text)
                self.assertEqual(len(cfg.warnings), count, cfg.warnings)
                self.assertIn("using the default roles", cfg.warnings[-1])

    def test_line_breaks_and_control_characters_become_one_line(self):
        cfg = config.from_data({"roles": {"docs": "agy\n  and\tclaude\x00", " spaced\nname ": ["a\nb", "c"]}},
                               self.config_file)
        self.assertEqual((cfg.roles, cfg.warnings), ({"docs": "agy and claude", "spaced name": "a b, c"}, ()))

    def test_written_file_explains_the_list_and_reads_back(self):
        config.init()
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        lines = text.splitlines()
        start = lines.index("[roles]")
        self.assertEqual(lines[start + 1:start + 7],
                         [f'{name} = "{value}"' for name, value in config.DEFAULT_ROLES.items()])
        comment = " ".join(line.lstrip("# ") for line in lines[start - 4:start])
        for word in ("This list is yours", "add roles of your own", "`ah01 --config`", "Model size and effort",
                     "per task", "`ah01 --models`"):
            self.assertIn(word, comment)
        for parse in self.parsers():
            cfg = config.from_data(parse(text), self.config_file)
            self.assertEqual((cfg.roles, cfg.warnings), (config.DEFAULT_ROLES, ()))

    def test_special_names_and_values_are_quoted_and_survive_a_round_trip(self):
        roles = {"plain_Key-1": 'say "hi" \\ back', "data science": "agy # not a comment", "a.b": "x = y",
                 'q"uote': "[bracket", "ümlaut": "ä, ö"}
        text = config.render(config.Config(path=self.config_file, roles=roles))
        self.assertIn('plain_Key-1 = "say \\"hi\\" \\\\ back"', text.splitlines())
        self.assertIn('"data science" = "agy # not a comment"', text.splitlines())
        self.assertIn('"a.b" = "x = y"', text.splitlines())
        for parse in self.parsers():
            cfg = config.from_data(parse(text), self.config_file)
            self.assertEqual((cfg.roles, list(cfg.roles), cfg.warnings), (roles, list(roles), ()), parse)


class ConductorTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self._candidates = agents._CANDIDATES
        agents._CANDIDATES = {kind: () for kind in agents.VALID_AGENTS}  # only self.bin counts

    def tearDown(self):
        agents._CANDIDATES = self._candidates
        super().tearDown()

    def test_auto_prefers_agy_then_claude_and_never_codex_first(self):
        for name in ("codex", "claude"):
            self.fake_bin(name)
        self.assertEqual(config.default_conductor(), "claude")
        self.fake_bin("agy")
        self.assertEqual(config.default_conductor(), "agy")

    def test_auto_takes_codex_only_when_nothing_else_is_installed(self):
        self.fake_bin("codex")
        self.assertEqual(config.default_conductor(), "codex")

    def test_auto_without_any_cli_names_the_first_enabled(self):
        self.write(self.config_file, 'enabled_agents = ["codex", "claude"]\n')
        self.assertEqual(config.default_conductor(), "claude")

    def test_configured_conductor_wins(self):
        self.fake_bin("agy")
        self.write(self.config_file, 'default_conductor = "codex"\n')
        self.assertEqual(config.default_conductor(), "codex")


class InitTest(IsolatedCase):
    def test_agy_window_requires_a_whole_token_count(self):
        for value in (True, False, 999, 1000.5, "2000"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "--agy-window-tokens"):
                config.init(agy_window_tokens=value)
        self.assertFalse(os.path.exists(self.config_file))
        self.assertEqual(config.init(agy_window_tokens=1000)["config"].agy_window_tokens, 1000)

    def test_conductor_prefix_round_trip_and_validation(self):
        glyph = "\ue0a0"
        cfg = config.init(conductor_prefix=" " + glyph + " ")["config"]
        self.assertEqual(config.init(language="de")["config"].conductor_prefix, glyph)
        for parser in (config.parse_toml, config.parse_minimal_toml):
            for text in (config.render(cfg), '[layout]\nconductor_prefix = "\\ue0a0"'):
                self.assertEqual(config.from_data(parser(text), "").as_dict()["conductor_prefix"], glyph)
        for bad in (False, 1, "", "x" * 17, "ALt", "OLD", "Board", "GALLERY", "a·b", "\0x",
                    "x\x7f", "a\u200db", "\udfff", "x\u2028y", "x\u2029y"):
            with self.subTest(bad=bad):
                loaded = config.from_data({"layout": {"conductor_prefix": bad}}, "")
                self.assertEqual(loaded.conductor_prefix, "ah01")
                self.assertIn("conductor_prefix", loaded.warnings[0])
                with self.assertRaises(ValueError):
                    config.init(conductor_prefix=bad)
        self.assertEqual(config.load().conductor_prefix, glyph)

    def test_worker_limit_round_trip_and_update(self):
        cfg = config.init(max_workers_in_window=4)["config"]
        for parser in (config.parse_toml, config.parse_minimal_toml):
            self.assertEqual(parser(config.render(cfg))["layout"]["max_workers_in_window"], 4)
        self.assertEqual(config.init(language="de")["config"].max_workers_in_window, 4)
        for bad in (True, False, 6.0, 6.5, "6", 0, -1, 13):
            with self.subTest(value=bad), self.assertRaisesRegex(ValueError, "1.*12"):
                config.init(max_workers_in_window=bad)
        self.assertEqual(config.load().max_workers_in_window, 4)

    def test_creates_the_file_and_is_idempotent(self):
        first = config.init(language="de", enabled=["claude", "codex"], conductor="claude",
                            quota_limits={"claude": 75, "agy": None}, handover=65, rotation=58)
        self.assertTrue(first["created"])
        self.assertTrue(os.path.isfile(self.config_file))
        cfg = config.load()
        self.assertEqual((cfg.language, cfg.enabled_agents, cfg.conductor), ("de", ("claude", "codex"), "claude"))
        self.assertEqual((cfg.quota_limit("claude"), cfg.handover_percent, cfg.worker_rotation_percent), (75, 65, 58))
        self.assertEqual(cfg.warnings, ())
        again = config.init()
        self.assertFalse(again["changed"])
        self.assertIsNone(again["backup"])

    def test_session_limits_are_written_kept_and_changed_one_by_one(self):
        first = config.init(session_limits={"claude": 80, "codex": None})
        self.assertEqual(first["config"].session_limits, {"claude": 80, "codex": None, "agy": None, "pi": None})
        with open(self.config_file, encoding="utf-8") as handle:
            written = handle.read()
        self.assertIn('[session_limits]\nagy = "none"\nclaude = 80\ncodex = "none"\n', written)
        self.assertEqual(config.parse_minimal_toml(written)["session_limits"],
                         {"claude": 80, "codex": "none", "agy": "none"}, "the Python 3.10 parser reads it back")
        # Other options leave the 5 hour limits alone, and one agent can be changed without the others.
        kept = config.init(quota_limits={"claude": 60}, rotation=50)["config"]
        self.assertEqual((kept.session_limits, kept.quota_limit("claude")),
                         ({"claude": 80, "codex": None, "agy": None, "pi": None}, 60))
        changed = config.init(session_limits={"agy": 100})["config"]
        self.assertEqual(changed.session_limits, {"claude": 80, "codex": None, "agy": 100, "pi": None})
        self.assertEqual(changed.quota_limit("claude"), 60)
        self.assertFalse(config.init()["changed"])

    def test_a_file_without_session_limits_gets_the_defaults_on_the_next_init(self):
        self.write(self.config_file, 'language = "de"\n[quota_limits]\nclaude = 75\ncodex = "none"\n')
        result = config.init()
        self.assertTrue(result["changed"])
        cfg = result["config"]
        self.assertEqual((cfg.language, cfg.quota_limits),
                         ("de", {"claude": 75, "codex": None, "agy": None, "pi": None}))
        self.assertEqual(cfg.session_limits, {"claude": 90, "codex": 90, "agy": None, "pi": None})
        self.assertEqual(cfg.warnings, ())

    def test_update_keeps_other_values_and_a_backup(self):
        config.init(enabled=["claude", "codex"], handover=70)
        result = config.init(rotation=50)
        self.assertTrue(result["changed"])
        self.assertFalse(result["created"])
        self.assertTrue(os.path.isfile(self.config_file + ".bak"))
        cfg = config.load()
        self.assertEqual((cfg.enabled_agents, cfg.handover_percent, cfg.worker_rotation_percent),
                         (("claude", "codex"), 70, 50))

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def raw(self, path):
        with open(path, "rb") as handle:
            return handle.read()

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask and mode bits")
    def test_private_config_and_its_backup_stay_private_under_an_open_umask(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        config.init(enabled=["claude", "codex"])
        self.assertEqual(self.mode(self.config_file), 0o644)          # a new file follows the umask
        os.chmod(self.config_file, 0o600)
        before = self.raw(self.config_file)
        result = config.init(language="de")
        self.assertTrue(result["changed"])
        self.assertEqual(result["backup"], self.config_file + ".bak")
        self.assertEqual(self.mode(self.config_file), 0o600)
        self.assertEqual(self.mode(self.config_file + ".bak"), 0o600)
        self.assertEqual(self.raw(self.config_file + ".bak"), before)
        self.assertEqual(config.load().language, "de")
        self.assertEqual([name for name in os.listdir(os.path.dirname(self.config_file)) if name.endswith(".tmp")], [])
        # The same through the command line, as the review did it.
        shown = self.cli("--init", "--lang", "en", "--handover-threshold", "70")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual((self.mode(self.config_file), self.mode(self.config_file + ".bak")), (0o600, 0o600))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask and mode bits")
    def test_backup_is_owner_only_and_never_reopened_through_an_older_copy(self):
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        config.init()
        backup = self.config_file + ".bak"
        for config_mode, old_backup_mode, expected in ((0o644, None, 0o600), (0o644, 0o644, 0o600),
                                                       (0o640, 0o600, 0o600), (0o600, 0o644, 0o600),
                                                       (0o600, 0o400, 0o400), (0o400, None, 0o400)):
            if os.path.lexists(backup):
                os.unlink(backup)
            if old_backup_mode is not None:
                self.write(backup, "an older copy\n")
                os.chmod(backup, old_backup_mode)
            os.chmod(self.config_file, config_mode)
            before = self.raw(self.config_file)
            rotation = 40 + len(before) % 7 if config.load().worker_rotation_percent != 40 + len(before) % 7 else 39
            self.assertTrue(config.init(rotation=rotation)["changed"])
            self.assertEqual(self.mode(self.config_file), config_mode, (config_mode, old_backup_mode))
            self.assertEqual(self.mode(backup), expected, (config_mode, old_backup_mode))
            self.assertEqual(self.raw(backup), before)

    @unittest.skipIf(sys.platform == "win32", "requires POSIX umask and mode bits")
    def test_backup_never_appears_with_wider_bits_on_its_way(self):
        # The copy is created owner-only and renamed into place: no moment in which it is readable by others.
        old_umask = os.umask(0o022)
        self.addCleanup(os.umask, old_umask)
        config.init()
        os.chmod(self.config_file, 0o600)
        seen = []
        real_replace = os.replace

        def watching(source, target):
            seen.append((os.path.basename(target), stat.S_IMODE(os.stat(source).st_mode)))
            return real_replace(source, target)

        with mock.patch.object(os, "replace", watching):
            config.init(rotation=41)
        self.assertEqual(seen, [("config.toml.bak", 0o600), ("config.toml", 0o600)])

    def test_config_in_another_encoding_is_kept_byte_for_byte(self):
        os.makedirs(os.path.dirname(self.config_file))
        with open(self.config_file, "wb") as handle:
            handle.write(b'language = "de"  # ge\xe4ndert\n')
        os.chmod(self.config_file, 0o600)
        result = config.init(language="de")
        self.assertTrue(result["changed"])
        self.assertEqual(self.raw(self.config_file + ".bak"), b'language = "de"  # ge\xe4ndert\n')
        if sys.platform != "win32":
            self.assertEqual((self.mode(self.config_file), self.mode(self.config_file + ".bak")), (0o600, 0o600))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads every file")
    def test_config_that_cannot_be_read_is_never_replaced(self):
        config.init()
        before = self.raw(self.config_file)
        os.chmod(self.config_file, 0)
        try:
            with self.assertRaises(OSError):
                config.init(language="de")
            shown = self.cli("--init", "--handover-threshold", "70")
            self.assertEqual((shown.returncode, shown.stdout), (1, ""))
            self.assertIn("The config file was not written", shown.stderr)
            self.assertIn("Left untouched", shown.stderr)
            self.assertNotIn("Traceback", shown.stderr)
            self.assertFalse(os.path.exists(self.config_file + ".bak"))
        finally:
            os.chmod(self.config_file, 0o600)
        self.assertEqual(self.raw(self.config_file), before)

    def test_written_file_names_the_board_settings_and_reads_back(self):
        config.init()
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        for line in ("[board]", "auto_open = true", "editor_command = []", "viewer_command = []"):
            self.assertIn(line, text.splitlines(), line)
        cfg = config.load()
        self.assertEqual((cfg.board_auto_open, cfg.board_editor, cfg.board_viewer, cfg.warnings), (True, (), (), ()))
        self.assertEqual(config.from_data(config.parse_minimal_toml(text), self.config_file), cfg)

    def test_update_keeps_the_board_settings(self):
        self.write(self.config_file, '[board]\nauto_open = false\neditor_command = ["my editor", "{file}"]\n'
                                     'viewer_command = ["glow", "-p", "{file}"]\n')
        result = config.init(rotation=50)
        self.assertTrue(result["changed"])
        cfg = config.load()
        self.assertEqual((cfg.board_auto_open, cfg.board_editor, cfg.board_viewer),
                         (False, ("my editor", "{file}"), ("glow", "-p", "{file}")))
        self.assertEqual(cfg.worker_rotation_percent, 50)
        self.assertFalse(config.init()["changed"])

    def test_init_localizes_unmodified_defaults_in_both_directions(self):
        self.assertEqual(config.DEFAULT_ROLES_DE.keys(), config.DEFAULT_ROLES.keys())
        for lang in ("de", "en", "de"):
            config.init(language=lang)
            self.assertEqual(config.load().roles, config.default_roles(lang))
            self.assertFalse(config.init(language=lang)["changed"])

    def test_init_localizes_previous_default_roles_on_language_switch_and_keeps_custom(self):
        for source_lang, target_lang in (("en", "de"), ("de", "en")):
            with self.subTest(source=source_lang, target=target_lang):
                old_roles = dict(config._PREVIOUS_DEFAULT_ROLES[source_lang][0])
                cfg = config.Config(path=self.config_file, exists=True, language=source_lang, roles=old_roles)
                self.write(self.config_file, config.render(cfg))
                config._cache.clear()
                switched = config.init(language=target_lang)["config"]
                self.assertEqual(switched.language, target_lang)
                self.assertEqual(switched.roles, config.default_roles(target_lang))

                # Even a single customised entry based on the old defaults must stay untouched.
                custom = dict(old_roles)
                custom["design_and_copy"] = "agy (my custom design note)"
                cfg_custom = config.Config(path=self.config_file, exists=True, language=source_lang, roles=custom)
                self.write(self.config_file, config.render(cfg_custom))
                config._cache.clear()
                kept = config.init(language=target_lang)["config"]
                self.assertEqual(kept.language, target_lang)
                self.assertEqual(kept.roles, custom)

    def test_invalid_or_missing_german_roles_use_german_defaults(self):
        for roles in (None, False, {}, {"code": False}):
            data = {"language": "de"}
            if roles is not None:
                data["roles"] = roles
            self.assertEqual(config.from_data(data, self.config_file).roles, config.DEFAULT_ROLES_DE)

    def test_update_keeps_the_roles_of_the_user(self):
        config.init(enabled=["claude", "codex"])
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        start, end = text.index("[roles]"), text.index("[context]")
        own = '[roles]\ncode = "codex (everything)"\nmobile = "claude"\n"data science" = ["agy", "codex"]\n\n'
        self.write(self.config_file, text[:start] + own + text[end:])
        expected = {"code": "codex (everything)", "mobile": "claude", "data science": "agy, codex"}
        self.assertEqual(config.load().roles, expected)
        result = config.init(rotation=50, language="de")
        self.assertTrue(result["changed"])
        self.assertEqual((result["config"].roles, list(result["config"].roles)), (expected, list(expected)))
        with open(self.config_file, encoding="utf-8") as handle:
            written = handle.read()
        self.assertIn('code = "codex (everything)"\nmobile = "claude"\n"data science" = "agy, codex"\n', written)
        self.assertNotIn("backend_and_infra", written)
        self.assertFalse(config.init()["changed"])   # the canonical form is stable
        self.assertEqual(config.load().roles, expected)

    def test_rejects_nonsense(self):
        for kwargs in ({"enabled": ["gpt"]}, {"conductor": "gpt"}, {"language": "fr"}, {"handover": 0},
                       {"rotation": 100}, {"quota_limits": {"claude": 500}},
                       {"session_limits": {"claude": 0}}, {"session_limits": {"codex": 101}},
                       {"session_limits": {"gpt": 50}},
                       {"enabled": ["claude"], "conductor": "codex"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                config.init(**kwargs)
        self.assertFalse(os.path.exists(self.config_file))

    def test_conductor_falls_back_to_auto_when_disabled_later(self):
        config.init(enabled=["claude", "codex"], conductor="codex")
        config.init(enabled=["claude"])
        self.assertEqual(config.load().conductor, "auto")


if __name__ == "__main__":
    unittest.main()


class PiConfigTest(IsolatedCase):
    """Pi is optional: off by default, never a conductor, and invisible in the file until it is used."""
    # render() of v0.2.15 plus the commented [conductor_models] and [conductor_efforts] tables and the
    # commented asd_ste100 = false, and design_and_copy with three vendors instead of one
    DEFAULT_SHA256 = "777810dce43fd86bef8c1f03bcace8d00a4eb59f8758454ee587c22efff1a45a"

    def parsers(self):
        return BrokenFileTest.parsers(self)

    def load_with(self, switch, text):
        return BrokenFileTest.load_with(self, switch, text)

    def test_the_default_file_is_byte_for_byte_the_one_of_before(self):
        import hashlib
        text = config.render(config.Config(path=self.config_file))
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), self.DEFAULT_SHA256)
        self.assertNotIn("[pi]", text)
        self.assertNotIn('\npi = "none"', text)
        cfg = config.load()
        self.assertEqual((cfg.shows_pi(), cfg.listed_agents()), (False, ("agy", "claude", "codex")))
        self.assertNotIn("pi", cfg.as_dict())
        self.assertNotIn("pi", cfg.as_dict()["quota_limits"])
        self.assertNotIn("pi", cfg.as_dict()["session_limits"])

    def test_enabling_pi_shows_it_and_its_table(self):
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "codex", "pi"]\n')
        cfg = config.load()
        self.assertEqual((cfg.enabled_agents, cfg.warnings), (("agy", "claude", "codex", "pi"), ()))
        self.assertEqual(cfg.as_dict()["pi"], {"default_model": "", "default_effort": "", "offline": True,
                                               "max_parallel": 1, "extra_args": []})
        self.assertIn("\nmax_parallel = 1\n", config.render(cfg))
        self.assertEqual(cfg.as_dict()["quota_limits"]["pi"], None)
        text = config.render(cfg)
        self.assertIn('[quota_limits]\nagy = "none"\nclaude = 70\ncodex = 85\npi = "none"\n', text)
        self.assertIn('\n[pi]\n', text)
        self.assertIn('default_model = ""\n', text)

    def test_the_pi_table_reads_the_same_with_both_parsers_and_survives_a_round_trip(self):
        text = ('[pi]\ndefault_model = "ollama/qwen3:32b"\ndefault_effort = "low"\noffline = false\n'
                'extra_args = ["--no-mcp", "--no-extensions"]\n')
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                cfg = self.load_with(switch, text)
                self.assertEqual(cfg.warnings, ())
                self.assertEqual(cfg.pi_settings(), {"default_model": "ollama/qwen3:32b", "default_effort": "low",
                                                     "offline": False, "max_parallel": 1,
                                                     "extra_args": ["--no-mcp", "--no-extensions"]})
                self.assertTrue(cfg.shows_pi())
                self.assertNotIn("pi", cfg.enabled_agents)   # configured, but still off
                again = self.load_with(switch, config.render(cfg))
                self.assertEqual((again.pi_settings(), again.warnings), (cfg.pi_settings(), ()))
                self.assertEqual(config.render(again), config.render(cfg))

    def test_bad_pi_values_fall_back_with_a_warning(self):
        cases = {
            'default_model = "-x"': ("pi_default_model", "", "pi.default_model"),
            'default_model = "a b"': ("pi_default_model", "", "pi.default_model"),
            'default_effort = "huge"': ("pi_default_effort", "", "pi.default_effort"),
            "default_effort = 3": ("pi_default_effort", "", "pi.default_effort"),
            'offline = "yes"': ("pi_offline", True, "pi.offline"),
            "max_parallel = 0": ("pi_max_parallel", 1, "pi.max_parallel"),
            "max_parallel = 13": ("pi_max_parallel", 1, "pi.max_parallel"),
            'max_parallel = "2"': ("pi_max_parallel", 1, "pi.max_parallel"),
            "max_parallel = true": ("pi_max_parallel", 1, "pi.max_parallel"),
            "max_parallel = 1.5": ("pi_max_parallel", 1, "pi.max_parallel"),
            'extra_args = "--no-mcp"': ("pi_extra_args", (), "pi.extra_args"),
            'extra_args = ["--model", "x"]': ("pi_extra_args", (), "pi.extra_args ignored"),
            'extra_args = ["--provider=x"]': ("pi_extra_args", (), "entry 1 is no option ah01 passes on"),
            'extra_args = ["--session-dir", "/x"]': ("pi_extra_args", (), "pi.extra_args ignored"),
            'extra_args = ["-p"]': ("pi_extra_args", (), "pi.extra_args ignored"),
            'extra_args = [""]': ("pi_extra_args", (), "not a non-empty string"),
            'extra_args = ["a\\u001bb"]': ("pi_extra_args", (), "control characters"),
            "extra_args = [" + ", ".join(['"--no-mcp"'] * 33) + "]": ("pi_extra_args", (), "at most 32"),
        }
        for line, (field, value, warning) in cases.items():
            for name, switch in self.parsers():
                with self.subTest(line=line, parser=name):
                    cfg = self.load_with(switch, f"[pi]\n{line}\n")
                    self.assertNotIn("'x'", " ".join(cfg.warnings), "never the text of an entry")
                    self.assertEqual(getattr(cfg, field), value)
                    self.assertEqual(len(cfg.warnings), 1, cfg.warnings)
                    self.assertIn(warning, cfg.warnings[0])
        for effort in agents.EFFORTS:
            cfg = self.load_with(mock.patch.object(config, "_toml", None), f'[pi]\ndefault_effort = "{effort}"\n')
            self.assertEqual((cfg.pi_default_effort, cfg.warnings), (effort, ()))

    def test_max_parallel_defaults_to_one_and_is_read_and_kept(self):
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                self.assertEqual(self.load_with(switch, "[pi]\n").pi_max_parallel, 1)
                cfg = self.load_with(switch, "[pi]\nmax_parallel = 2\n")
                self.assertEqual((cfg.pi_max_parallel, cfg.warnings), (2, ()))
                self.assertEqual(self.load_with(switch, "[pi]\nmax_parallel = 12\n").pi_max_parallel, 12)
                again = self.load_with(switch, config.render(cfg))
                self.assertEqual((again.pi_max_parallel, again.warnings), (2, ()))
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "pi"]\n[pi]\nmax_parallel = 3\n')
        config._cache.clear()
        kept = config.init(enabled=["agy", "claude", "codex", "pi"])["config"]
        self.assertEqual(kept.pi_max_parallel, 3)
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertIn("\nmax_parallel = 3\n", handle.read())

    def test_pi_never_conducts(self):
        self.write(self.config_file, 'enabled_agents = ["claude", "pi"]\ndefault_conductor = "pi"\n')
        cfg = config.load()
        self.assertEqual(cfg.conductor, "auto")
        self.assertEqual(cfg.warnings, ("default_conductor = 'pi' only works as a worker, using auto.",))
        self.assertEqual(config.default_conductor(cfg), "claude")
        with self.assertRaisesRegex(ValueError, "only works as a worker"):
            config.init(conductor="pi")

    def test_only_pi_enabled_warns_and_never_fails_the_conductor_choice(self):
        saved = agents._CANDIDATES
        agents._CANDIDATES = {kind: () for kind in agents.VALID_AGENTS}
        try:
            self.write(self.config_file, 'enabled_agents = ["pi"]\n')
            cfg = config.load()
            self.assertEqual(cfg.enabled_agents, ("pi",))
            self.assertEqual(len(cfg.warnings), 1)
            self.assertIn("names no agent that can conduct", cfg.warnings[0])
            self.assertEqual(config.default_conductor(cfg), "agy")   # no IndexError: the start says "not enabled"
            self.fake_bin("claude")
            self.assertEqual(config.default_conductor(cfg), "claude")
        finally:
            agents._CANDIDATES = saved
        with open(self.config_file, encoding="utf-8") as handle:
            before = handle.read()
        with self.assertRaisesRegex(ValueError, "Pi only works as a worker"):
            config.init(enabled=["pi"])
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)   # refused: nothing written

    def test_init_enables_pi_on_request_and_keeps_its_table(self):
        result = config.init(enabled=["agy", "claude", "codex", "pi"])
        self.assertEqual(result["config"].enabled_agents, ("agy", "claude", "codex", "pi"))
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('enabled_agents = ["agy", "claude", "codex", "pi"]', text)
        self.assertIn("\n[pi]\n", text)
        text = text.replace('default_model = ""', 'default_model = "ollama/qwen3:32b"')
        self.write(self.config_file, text)
        config._cache.clear()
        kept = config.init(enabled=["agy", "claude"])["config"]
        self.assertEqual((kept.enabled_agents, kept.pi_default_model), (("agy", "claude"), "ollama/qwen3:32b"))
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertIn('default_model = "ollama/qwen3:32b"', handle.read())   # configured: the table stays
        with self.assertRaisesRegex(ValueError, r"allowed: agy, claude, codex, pi"):
            config.init(enabled=["gpt"])


class UpdatesConfigTest(IsolatedCase):
    """[updates]: off by default, validated, and only written once it is used."""

    def parsers(self):
        return BrokenFileTest.parsers(self)

    def load_with(self, switch, text):
        return BrokenFileTest.load_with(self, switch, text)

    def test_defaults(self):
        cfg = config.load()
        self.assertEqual((cfg.auto_update, cfg.update_check_interval_hours, cfg.update_timeout_seconds),
                         (False, 6, 120))
        self.assertEqual(cfg.as_dict()["updates"], {"auto_update": False, "check_interval_hours": 6,
                                                    "timeout_seconds": 120})
        self.assertNotIn("[updates]", config.render(cfg))

    def test_values_with_both_parsers(self):
        text = "[updates]\nauto_update = true\ncheck_interval_hours = 24\ntimeout_seconds = 300\n"
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                cfg = self.load_with(switch, text)
                self.assertEqual((cfg.auto_update, cfg.update_check_interval_hours, cfg.update_timeout_seconds,
                                  cfg.warnings), (True, 24, 300, ()))
                again = self.load_with(switch, config.render(cfg))
                self.assertEqual(config.render(again), config.render(cfg))
                self.assertIn("\n[updates]\n", config.render(again))
                for line in ("auto_update = true", "check_interval_hours = 24", "timeout_seconds = 300"):
                    self.assertIn(f"\n{line}\n", config.render(again))

    def test_bad_values_fall_back_with_a_warning(self):
        for line, field, default in (("auto_update = \"yes\"", "auto_update", False),
                                     ("auto_update = 1", "auto_update", False),
                                     ("check_interval_hours = 0", "update_check_interval_hours", 6),
                                     ("check_interval_hours = 169", "update_check_interval_hours", 6),
                                     ("check_interval_hours = 2.5", "update_check_interval_hours", 6),
                                     ("timeout_seconds = 14", "update_timeout_seconds", 120),
                                     ("timeout_seconds = 601", "update_timeout_seconds", 120),
                                     ("timeout_seconds = true", "update_timeout_seconds", 120)):
            for name, switch in self.parsers():
                with self.subTest(line=line, parser=name):
                    cfg = self.load_with(switch, f"[updates]\n{line}\n")
                    self.assertEqual(getattr(cfg, field), default)
                    self.assertEqual(len(cfg.warnings), 1)
                    self.assertIn("updates.", cfg.warnings[0])
        for name, switch in self.parsers():
            cfg = self.load_with(switch, "updates = true\n")
            self.assertFalse(cfg.auto_update)
            self.assertIn("updates = True is not a table", cfg.warnings[0])

    def test_limits_are_accepted(self):
        for hours, seconds in ((1, 15), (168, 600)):
            cfg = self.load_with(self.parsers()[0][1],
                                 f"[updates]\ncheck_interval_hours = {hours}\ntimeout_seconds = {seconds}\n")
            self.assertEqual((cfg.update_check_interval_hours, cfg.update_timeout_seconds, cfg.warnings),
                             (hours, seconds, ()))

    def test_init_switches_it_and_keeps_it(self):
        result = config.init(auto_update=True)
        self.assertTrue(result["config"].auto_update)
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("[updates]\n", text)
        self.assertIn("\nauto_update = true\n", text)
        kept = config.init(handover=70)["config"]
        self.assertTrue(kept.auto_update)
        off = config.init(auto_update=False)["config"]
        self.assertFalse(off.auto_update)
        with open(self.config_file, encoding="utf-8") as handle:
            self.assertIn("\nauto_update = false\n", handle.read(), "a table that is there stays")
        with self.assertRaisesRegex(ValueError, "--auto-update expects on or off"):
            config.init(auto_update="yes")


class PiExtraArgsTest(unittest.TestCase):
    """[pi] extra_args against the parser of Pi 1.5.2: only listed options, each with exactly its values."""

    def check(self, args):
        return config.pi_extra_args(args)

    def test_options_without_value(self):
        for flag in config.PI_FLAGS_NO_VALUE:
            with self.subTest(flag=flag):
                self.assertEqual(self.check([flag]), ((flag,), []))
        options, problems = self.check(["--no-mcp=1"])
        self.assertEqual((options, [number for number, _ in problems]), ((), [1]))

    def test_options_with_one_value(self):
        self.assertEqual(self.check(["--tools", "read,bash"]), (("--tools", "read,bash"), []))
        self.assertEqual(self.check(["--tools=read,bash"]), (("--tools", "read,bash"), []),
                         "the = form is split: Pi itself only reads the separate form")
        self.assertEqual(self.check(["-e", "./ext.ts", "--no-mcp"]), (("-e", "./ext.ts", "--no-mcp"), []))
        self.assertEqual(self.check(["--mcp-config", "mcp.json"]), (("--mcp-config", "mcp.json"), []))

    def test_refused(self):
        cases = {
            "a lone -e (it would swallow the provider of ah01)": ["-e"],
            "-e before another option": ["-e", "--no-mcp"],
            "a value that starts with @": ["--skill", "@file"],
            "a value with a space at its start": ["--theme", " dark"],
            "an empty value": ["--theme", ""],
            "a value with a control character": ["--theme", "a\x1bb"],
            "a file attachment": ["@secret.txt"],
            "the end of the options": ["--"],
            "a space before an option": [" --no-mcp"],
            "a space after an option": ["--no-mcp "],
            "a short option with =": ["-e=x"],
            "an unknown option": ["--whatever"],
            "plain text": ["hello"],
            "a reserved option": ["--provider", "x"],
            "a reserved option with =": ["--api-key=FAKE-SECRET-MARKER"],
            "a mode": ["--mode", "json"],
            "print": ["-p"],
            "a session": ["--session=/x"],
            "not a string": [3],
        }
        for label, args in cases.items():
            with self.subTest(label):
                options, problems = self.check(args)
                self.assertTrue(problems)
                self.assertTrue(all(isinstance(number, int) for number, _ in problems))
                self.assertNotIn("FAKE-SECRET-MARKER", repr(problems))
                self.assertNotIn("secret.txt", repr(problems))

    def test_numbers_count_entries_from_one(self):
        _, problems = self.check(["--no-mcp", "--tools", "read", "--api-key=FAKE-SECRET-MARKER"])
        self.assertEqual([number for number, _ in problems], [4])

    def test_a_refused_key_never_reaches_the_warnings(self):
        data = {"enabled_agents": ["claude", "pi"], "pi": {"extra_args": ["--no-mcp", "--api-key=FAKE-SECRET-MARKER"]}}
        cfg = config.from_data(data, "/x/config.toml")
        self.assertEqual(cfg.pi_extra_args, ())
        self.assertEqual(len(cfg.warnings), 1)
        self.assertIn("entry 2", cfg.warnings[0])
        self.assertNotIn("FAKE-SECRET-MARKER", " ".join(cfg.warnings))
        self.assertNotIn("FAKE-SECRET-MARKER", json.dumps(cfg.as_dict()))


class BlockedModelsConfigTest(IsolatedCase):
    """[blocked_models]: models ah01 neither lists nor starts."""

    TEXT = ('[blocked_models]\nagy = "Bar-1-0"\nclaude = [" Foo-5-2 ", "foo-5-2", "", "foo-4-0"]\n'
            'codex = []\npi = ["local/qux:8b"]\n')

    def parsers(self):
        return BrokenFileTest.parsers(self)

    def load_with(self, switch, text):
        return BrokenFileTest.load_with(self, switch, text)

    def test_empty_by_default_and_the_file_stays_as_it_was(self):
        cfg = config.load()
        self.assertEqual(cfg.blocked_models, {kind: () for kind in ("agy", "claude", "codex", "pi")})
        self.assertFalse(cfg.blocked_models_configured)
        self.assertNotIn("blocked_models", config.render(cfg))
        self.assertNotIn("blocked_models", cfg.as_dict())
        self.assertNotIn("locked models", self.cli("--config").stdout)

    def test_values_are_normalized_with_both_parsers_and_round_trip(self):
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                cfg = self.load_with(switch, self.TEXT)
                self.assertEqual(cfg.warnings, ())
                self.assertEqual(cfg.blocked_models, {"agy": ("bar-1-0",), "claude": ("foo-5-2", "foo-4-0"),
                                                      "codex": (), "pi": ("local/qux:8b",)})
                self.assertTrue(cfg.blocked_models_configured)
                again = self.load_with(switch, config.render(cfg))
                self.assertEqual((again.blocked_models, again.warnings), (cfg.blocked_models, ()))

    def test_bad_values_are_reported_and_ignored(self):
        for text, warning in (
                ("blocked_models = 5\n", "blocked_models = 5 is not a table"),
                ("[blocked_models]\nclaude = 3\n", "blocked_models.claude = 3 is not a model name"),
                ("[blocked_models]\nclaude = [true]\n", "blocked_models.claude: True is not a model name"),
                ('[blocked_models]\nclaude = ["a\\u0007b"]\n', "blocked_models.claude: 'a\\x07b' is not a model name"),
                ('[blocked_models]\nclaude = "foo 5"\n', "blocked_models.claude: 'foo 5' is not a model name"),
                ('[blocked_models]\nother = "foo-5-2"\n', "blocked_models.other is no agent")):
            for name, switch in self.parsers():
                with self.subTest(text=text, parser=name):
                    cfg = self.load_with(switch, text)
                    self.assertEqual(len(cfg.warnings), 1, cfg.warnings)
                    self.assertIn(warning, cfg.warnings[0])
                    self.assertFalse(any(cfg.blocked_models.values()))
        cfg = self.load_with(self.parsers()[0][1], '[blocked_models]\nclaude = [7, "foo-5-2"]\n')
        self.assertEqual(cfg.blocked_for("claude"), ("foo-5-2",), "a bad entry does not drop the good ones")

    def test_init_keeps_the_table(self):
        for text, expected in ((self.TEXT, ("foo-5-2", "foo-4-0")), ("[blocked_models]\n", ())):
            with self.subTest(text=text):
                self.write(self.config_file, text)
                config._cache.clear()
                kept = config.init(handover=70)["config"]
                self.assertEqual((kept.blocked_for("claude"), kept.blocked_models_configured, kept.handover_percent),
                                 (expected, True, 70))

    def test_only_the_exact_version_is_blocked(self):
        cfg = config.Config(path="", blocked_models={"claude": ("foo-5-2",), "agy": ("bar-1-0", "baz-2-high")})
        for kind, model, resolved, entry in (
                ("claude", "foo-5-2", None, "foo-5-2"), ("claude", " FOO-5-2 ", None, "foo-5-2"),
                ("claude", "foo-5-2[1m]", None, "foo-5-2"), ("claude", "opus", "foo-5-2", "foo-5-2"),
                ("claude", "opus", "foo-5-3", None), ("claude", "foo-5-3", None, None), ("claude", "foo-6", None, None),
                ("claude", "foo-5-20", None, None), ("claude", "foo-5-2-high", None, None),
                ("claude", "", None, None), ("claude", None, None, None), ("codex", "foo-5-2", None, None),
                ("agy", "bar-1-0", None, "bar-1-0"), ("agy", "bar-1-0-high", None, "bar-1-0"),
                ("agy", "bar-1-0-xhigh", None, "bar-1-0"), ("agy", "bar-1-1-high", None, None),
                ("agy", "bar-1-00", None, None), ("agy", "bar-1-0-pro", None, None),
                ("agy", "baz-2-high", None, "baz-2-high"), ("agy", "baz-2-low", None, None), ("agy", "baz-2", None, None),
                ("agy", "baz-2", "baz-2-high", "baz-2-high")):
            with self.subTest(kind=kind, model=model, resolved=resolved):
                self.assertEqual(cfg.is_model_blocked(kind, model, resolved), entry)

    def test_config_command_shows_the_blocks(self):
        self.write(self.config_file, self.TEXT)
        shown = "agy bar-1-0; claude foo-5-2, foo-4-0; pi local/qux:8b\n"
        self.assertIn("  blocked models:          " + shown, self.cli("--config").stdout)
        self.assertIn("  Gesperrte Modelle:       " + shown, self.cli("--config", env={"AH01_LANG": "de"}).stdout)
        data = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(data["blocked_models"], {"agy": ["bar-1-0"], "claude": ["foo-5-2", "foo-4-0"], "codex": [],
                                                  "pi": ["local/qux:8b"]})


class ConductorModelsConfigTest(IsolatedCase):
    """[conductor_models] and [conductor_efforts]: the fixed model and effort of a conductor per client."""

    TEXT = ('[conductor_models]\nagy = "gemini-4-neon-xhigh"\nclaude = ""\ncodex = "gpt-6.3-astra"\n'
            '[conductor_efforts]\nagy = ""\nclaude = "XHIGH"\ncodex = "high"\n')

    def parsers(self):
        return BrokenFileTest.parsers(self)

    def load_with(self, switch, text):
        return BrokenFileTest.load_with(self, switch, text)

    def test_defaults_are_the_clients_own(self):
        cfg = config.load()
        self.assertEqual((cfg.conductor_models, cfg.conductor_efforts),
                         ({"agy": "", "claude": "", "codex": ""}, {"agy": "", "claude": "", "codex": ""}))
        self.assertEqual((cfg.conductor_model("agy"), cfg.conductor_effort("claude"), cfg.conductor_model("pi")),
                         ("", "", ""))
        self.assertEqual(cfg.as_dict()["conductor_models"], {"agy": "", "claude": "", "codex": ""})

    def test_values_with_both_parsers_and_round_trip(self):
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                cfg = self.load_with(switch, self.TEXT)
                self.assertEqual(cfg.warnings, ())
                self.assertEqual(cfg.conductor_models, {"agy": "gemini-4-neon-xhigh", "claude": "",
                                                        "codex": "gpt-6.3-astra"})
                self.assertEqual(cfg.conductor_efforts, {"agy": "", "claude": "xhigh", "codex": "high"})
                again = self.load_with(switch, config.render(cfg))
                self.assertEqual((again.conductor_models, again.conductor_efforts, again.warnings),
                                 (cfg.conductor_models, cfg.conductor_efforts, ()))
                self.assertIn('\n[conductor_models]\nagy = "gemini-4-neon-xhigh"\nclaude = ""\n'
                              'codex = "gpt-6.3-astra"\n', config.render(again))

    def test_bad_values_are_reported_and_ignored(self):
        for text, warning in (
                ('[conductor_efforts]\nagy = "turbo"\n', "conductor_efforts.agy = 'turbo' is unknown"),
                ('[conductor_efforts]\nclaude = 3\n', "conductor_efforts.claude = 3 is unknown"),
                ('[conductor_models]\nagy = "gemini 4"\n', "conductor_models.agy = 'gemini 4' is not a model name"),
                ('[conductor_models]\ncodex = "--yolo"\n', "conductor_models.codex = '--yolo' is not a model name"),
                ('[conductor_models]\ncodex = true\n', "conductor_models.codex = True is not a model name"),
                ('[conductor_models]\npi = "ollama/qwen"\n', "conductor_models.pi is no conductor"),
                ("conductor_models = 5\n", "conductor_models = 5 is not a table")):
            for name, switch in self.parsers():
                with self.subTest(text=text, parser=name):
                    cfg = self.load_with(switch, text)
                    self.assertEqual(len(cfg.warnings), 1, cfg.warnings)
                    self.assertIn(warning, cfg.warnings[0])
                    self.assertEqual((cfg.conductor_models, cfg.conductor_efforts),
                                     ({"agy": "", "claude": "", "codex": ""}, {"agy": "", "claude": "", "codex": ""}))

    def test_config_command_shows_the_values(self):
        self.write(self.config_file, self.TEXT)
        data = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual(data["conductor_models"], {"agy": "gemini-4-neon-xhigh", "claude": "", "codex": "gpt-6.3-astra"})
        self.assertEqual(data["conductor_efforts"], {"agy": "", "claude": "xhigh", "codex": "high"})
        text = self.cli("--config").stdout
        self.assertIn("  conductor models:        agy gemini-4-neon-xhigh, claude -, codex gpt-6.3-astra\n", text)
        self.assertIn("  conductor efforts:       agy -, claude xhigh, codex high\n", text)
        german = self.cli("--config", env={"AH01_LANG": "de"}).stdout
        self.assertIn("  Dirigenten-Modelle:      agy gemini-4-neon-xhigh, claude -, codex gpt-6.3-astra\n", german)
        self.assertIn("  Dirigenten-Denkstufen:   agy -, claude xhigh, codex high\n", german)

    def test_init_writes_the_commented_tables_and_keeps_the_values(self):
        for language in ("en", "de"):
            with self.subTest(language=language):
                if os.path.exists(self.config_file):
                    os.unlink(self.config_file)
                config._cache.clear()
                config.init(language=language)
                with open(self.config_file, encoding="utf-8") as handle:
                    text = handle.read()
                self.assertIn('[conductor_models]\nagy = ""\nclaude = ""\ncodex = ""\n', text)
                self.assertIn('[conductor_efforts]\nagy = ""\nclaude = ""\ncodex = ""\n', text)
                self.assertIn('# For agy a full name with its level, e.g. agy = "gemini-4-neon-xhigh".', text)
                self.assertIn("Workers (--spawn) never use it.", text)
        self.write(self.config_file, self.TEXT)
        config._cache.clear()
        kept = config.init(handover=70)["config"]
        self.assertEqual((kept.conductor_model("agy"), kept.conductor_effort("claude"), kept.handover_percent),
                         ("gemini-4-neon-xhigh", "xhigh", 70))

    DOTTED = ('enabled_agents = ["agy", "claude", "codex"]\n'
              'conductor_models.agy = "gemini-4-neon-xhigh"\nconductor_efforts.claude = "high"\n')

    def test_dotted_keys_read_the_same_with_both_parsers_and_init_keeps_them(self):
        # The case of the review: tomllib read the two dotted lines, the built-in parser of Python 3.10
        # ignored them without a word, and init() wrote the tables back empty.
        for name, switch in self.parsers():
            with self.subTest(parser=name):
                cfg = self.load_with(switch, self.DOTTED)
                self.assertEqual(cfg.warnings, ())
                self.assertEqual((cfg.conductor_models, cfg.conductor_efforts),
                                 ({"agy": "gemini-4-neon-xhigh", "claude": "", "codex": ""},
                                  {"agy": "", "claude": "high", "codex": ""}))
                with switch:
                    kept = config.init(handover=71)["config"]
                    self.assertEqual((kept.conductor_model("agy"), kept.conductor_effort("claude"),
                                      kept.handover_percent), ("gemini-4-neon-xhigh", "high", 71))
                    with open(self.config_file, encoding="utf-8") as handle:
                        written = handle.read()
                    self.assertIn('[conductor_models]\nagy = "gemini-4-neon-xhigh"\n', written)
                    self.assertIn('[conductor_efforts]\nagy = ""\nclaude = "high"\n', written)
                    config._cache.clear()
                    again = config.load()
                    self.assertEqual((again.conductor_model("agy"), again.conductor_effort("claude"),
                                      again.handover_percent, again.warnings), ("gemini-4-neon-xhigh", "high", 71, ()))

    def test_the_built_in_parser_reads_dotted_keys_as_tomllib_does(self):
        same = {
            'conductor_models.agy = "gemini-4-neon-xhigh"\nconductor_efforts.claude = "high"\n':
                {"conductor_models": {"agy": "gemini-4-neon-xhigh"}, "conductor_efforts": {"claude": "high"}},
            '[conductor_models]\nagy = "x"\n[conductor_efforts]\nclaude = "high"\n':
                {"conductor_models": {"agy": "x"}, "conductor_efforts": {"claude": "high"}},
            'a . b = 1\na."b.c" = 2\n"d.e" = 3\na.\'f.g\'.h = 4\n': {"a": {"b": 1, "b.c": 2, "f.g": {"h": 4}}, "d.e": 3},
            'a.b = "x.y = z" # c.d = 1\n': {"a": {"b": "x.y = z"}},
            '[a]\nb.c = 1\nb.d = 2\n': {"a": {"b": {"c": 1, "d": 2}}},
            'a.b = 1\n[a.c]\nd = 2\n': {"a": {"b": 1, "c": {"d": 2}}},
            '[a.b.c]\nx = 1\n[a]\nb.y = 2\n': {"a": {"b": {"c": {"x": 1}, "y": 2}}},
            'x = {a.b = 1, a.c = 2, d = 3}\n': {"x": {"a": {"b": 1, "c": 2}, "d": 3}},
        }
        for text, data in same.items():
            with self.subTest(text=text):
                self.assertEqual(config.parse_minimal_toml(text), data)
                if config._toml is not None:
                    self.assertEqual(config._toml.loads(text), data)
        for text in ('a.b = 1\na.b = 2\n', 'a = 1\na.b = 2\n', 'a = {b = 1}\na.c = 2\n', 'a.b = 1\n[a]\nc = 2\n',
                     '[a]\nb.c = 1\n[a.b]\nd = 2\n', '[a.b]\nc = 1\n[a]\nb.d = 2\n', 'a..b = 1\n',
                     'conductor_models.agy = "x"\n[conductor_models]\nclaude = "y"\n',
                     'x = {a = {b = 1}, a.c = 2}\n', 'x = {a.b = 1, a = 2}\n'):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, r"^line \d+: "):
                    config.parse_minimal_toml(text)
                if config._toml is not None:
                    with self.assertRaises(ValueError):
                        config._toml.loads(text)


class AsdSte100ConfigTest(IsolatedCase):
    """asd_ste100: the style rule after ASD-STE100, off by default, read alike by tomllib and the parser of
    Python 3.10, kept by every init() that does not name it."""

    def parsers(self):
        return BrokenFileTest.parsers(self)

    def load_with(self, switch, text):
        return BrokenFileTest.load_with(self, switch, text)

    def test_default_is_off(self):
        cfg = config.load()
        self.assertFalse(cfg.asd_ste100)
        self.assertIs(cfg.as_dict()["asd_ste100"], False)
        self.assertIn("\nasd_ste100 = false\n", config.render(cfg))

    def test_both_parsers_read_it_alike(self):
        for text, value in (("asd_ste100 = true\n", True), ("asd_ste100 = false\n", False),
                            ('language = "de"\nasd_ste100 = true\n[context]\nhandover_percent = 70\n', True)):
            for name, switch in self.parsers():
                with self.subTest(text=text, parser=name):
                    cfg = self.load_with(switch, text)
                    self.assertEqual((cfg.asd_ste100, cfg.warnings), (value, ()))
                    again = self.load_with(switch, config.render(cfg))
                    self.assertEqual((again.asd_ste100, again.warnings), (value, ()))

    def test_a_value_that_is_no_boolean_warns_and_is_off(self):
        for text in ('asd_ste100 = "on"\n', "asd_ste100 = 1\n", "asd_ste100 = []\n"):
            for name, switch in self.parsers():
                with self.subTest(text=text, parser=name):
                    cfg = self.load_with(switch, text)
                    self.assertFalse(cfg.asd_ste100)
                    self.assertEqual(len(cfg.warnings), 1, cfg.warnings)
                    self.assertIn("is not true or false, using false.", cfg.warnings[0])
                    self.assertTrue(cfg.warnings[0].startswith("asd_ste100 = "))

    def test_init_sets_keeps_and_upgrades(self):
        self.write(self.config_file, 'language = "de"\n[context]\nhandover_percent = 71\n')   # an older file
        config._cache.clear()
        result = config.init()
        self.assertFalse(result["config"].asd_ste100)
        with open(self.config_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("\nasd_ste100 = false\n", text)
        self.assertIn("ASD-STE100", text.split("asd_ste100 = false")[0].rsplit("\n\n", 1)[1], "with its comment")
        self.assertEqual((result["config"].language, result["config"].handover_percent), ("de", 71))
        self.assertTrue(config.init(asd_ste100=True)["config"].asd_ste100)
        self.assertTrue(config.init(handover=72)["config"].asd_ste100, "a call that does not name it keeps it")
        config._cache.clear()
        for name, switch in self.parsers():
            with self.subTest(parser=name), switch:
                config._cache.clear()
                cfg = config.load()
                self.assertEqual((cfg.asd_ste100, cfg.handover_percent, cfg.warnings), (True, 72, ()))
        self.assertFalse(config.init(asd_ste100=False)["config"].asd_ste100)
        with self.assertRaises(ValueError):
            config.init(asd_ste100="on")
