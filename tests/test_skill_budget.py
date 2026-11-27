"""Size budget, core rules, command coverage, CLI --help offload and typography checks for ah01."""
import os
import re
import unittest

from ah01 import board, core, gallery, i18n
from tests.helpers import SRC

SKILLS_DIR = os.path.join(SRC, "ah01", "skills")
MAX_HANDBOOK_BYTES = 10000

CORE_TOKENS = (
    "--quota",
    "--models",
    "--config",
    "--spawn",
    "--watch",
    "--list",
    "--read",
    "--send-key",
    "--prompt",
    "--close",
    "--show --replace",
    "--gallery list --json",
    "--board",
    "--successor",
    "--handover-check --json",
    "--park",
    "--resume-all",
    "ah01 --help",
    "ah01 --board --help",
    "ah01 --gallery --help",
    "git worktree",
    "$WORK_DIR",
    "decisions.md",
    "REVIEW_PROFILES.md",
)


def read_skill(name):
    path = os.path.join(SKILLS_DIR, name)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class SkillBudgetTest(unittest.TestCase):
    def test_handbooks_stay_within_byte_budget(self):
        for name in ("SKILL.md", "SKILL.de.md"):
            size = os.path.getsize(os.path.join(SKILLS_DIR, name))
            self.assertLessEqual(
                size,
                MAX_HANDBOOK_BYTES,
                f"{name} is {size} bytes, exceeding the {MAX_HANDBOOK_BYTES}-byte budget",
            )

    def test_handbooks_keep_all_core_commands_and_concepts(self):
        for name in ("SKILL.md", "SKILL.de.md"):
            text = read_skill(name)
            for token in CORE_TOKENS:
                with self.subTest(file=name, token=token):
                    self.assertIn(token, text)

    def test_handbooks_encode_the_three_new_core_rules(self):
        checks = {
            "SKILL.md": {
                "anti_piggyback": (
                    r"never piggyback",
                    r"never park it behind a running worker",
                    r"overrides any serial .*handover\.md",
                ),
                "track1_fast_path": (
                    r"no separate review pane",
                    r"unambiguous mini changes",
                    r"SELF-CHECK:",
                ),
                "real_target_gate": (
                    r"real-target gate",
                    r"verified after switching",
                    r"never (fall back to|substitute) `localhost`",
                ),
            },
            "SKILL.de.md": {
                "anti_piggyback": (
                    r"kein Huckepack-Parken",
                    r"klemme ihn niemals hinter einen laufenden Worker",
                    r"schlägt jede serielle .*handover\.md",
                ),
                "track1_fast_path": (
                    r"kein separates Review-Pane",
                    r"eindeutige Mini-Änderungen",
                    r"SELBST-CHECK:",
                ),
                "real_target_gate": (
                    r"Echtes-Ziel-Gate",
                    r"nach dem Umschalten geprüft wurde",
                    r"niemals auf `localhost` aus",
                ),
            },
        }
        for name, rule_groups in checks.items():
            text = read_skill(name)
            for rule, patterns in rule_groups.items():
                for pattern in patterns:
                    with self.subTest(file=name, rule=rule, pattern=pattern):
                        self.assertRegex(text, re.compile(pattern, re.IGNORECASE | re.DOTALL))

    def test_offloaded_syntax_lives_in_cli_help_in_both_languages(self):
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        for lang in ("en", "de"):
            i18n.set_language(lang)
            main_help = core.usage_text("ah01")
            gallery_help = gallery.usage()
            board_help = board.help_text()

            for token in (
                "--agy-window-tokens",
                "--conductor-prefix",
                "--worker-rotation",
                "--handover-threshold",
                "--max-workers-in-window",
                "already_running",
                "resume that conversation by hand" if lang == "en" else "Fortsetzen von Hand",
                "empty agy" if lang == "en" else "leere agy-Neustarts",
            ):
                with self.subTest(lang=lang, source="core.usage_text", token=token):
                    self.assertIn(token, " ".join(main_help.split()))

            for token in (
                "--show --replace",
                "ah01 --show",
                "--gallery list --json",
                "remove",
                "prune --downvoted",
                "clear",
                "--open-pane",
                "--toggle-pane",
                "--path",
                "←/→",
                "↑/↓",
                "Enter",
                "o",
                "r",
                "q",
                "$BUS_DIR/gallery.json",
                "original files on disk" if lang == "en" else "Originaldateien bleiben",
            ):
                with self.subTest(lang=lang, source="gallery.usage", token=token):
                    self.assertIn(token, gallery_help)
            self.assertRegex(gallery_help, r"\bc\b")
            self.assertRegex(gallery_help, r"\bx\b")
            self.assertRegex(gallery_help, r"\bs\b")

            for token in (
                "--open-pane",
                "--toggle-pane",
                "--path",
                "list",
                "add",
                "check",
                "uncheck",
                "edit",
                "- [ ]",
                "- [x]",
                "- [?]",
                "⟳",
                "## Today",
                "Urgent",
                "## Heute",
                "Dringend",
            ):
                with self.subTest(lang=lang, source="board.help_text", token=token):
                    self.assertIn(token, board_help)

    def test_review_profiles_include_track1_mini_changes(self):
        en_line = read_skill("REVIEW_PROFILES.md")
        de_line = read_skill("REVIEW_PROFILES.de.md")
        self.assertIn("unambiguous mini changes", en_line)
        self.assertIn("SELF-CHECK:", en_line)
        self.assertIn("eindeutige Mini-Änderungen", de_line)
        self.assertIn("SELBST-CHECK:", de_line)

    def test_no_typographic_dashes_in_german_skill_files(self):
        for name in ("SKILL.de.md", "REVIEW_PROFILES.de.md"):
            text = read_skill(name)
            self.assertNotIn("\u2013", text, f"en-dash found in {name}")
            self.assertNotIn("\u2014", text, f"em-dash found in {name}")


if __name__ == "__main__":
    unittest.main()
