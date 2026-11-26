"""Size budget, core rules, command coverage and typography checks for the ah01 skill handbooks."""
import os
import re
import unittest

from tests.helpers import SRC

SKILLS_DIR = os.path.join(SRC, "ah01", "skills")
MAX_HANDBOOK_BYTES = 16500

CORE_TOKENS = (
    "--spawn",
    "--watch",
    "--show --replace",
    "--gallery list --json",
    "--gallery remove",
    "--gallery prune --downvoted",
    "--board",
    "--successor",
    "--handover-check --json",
    "--park",
    "--resume-all",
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
