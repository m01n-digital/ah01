"""Size budget, core rules, command coverage, CLI --help offload and typography checks for ah01."""
import os
import re
import unittest

from ah01 import board, core, gallery, i18n
from tests.helpers import SRC

SKILLS_DIR = os.path.join(SRC, "ah01", "skills")
MAX_HANDBOOK_BYTES = 8000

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
    "DESIGN_AND_CONTENT.md",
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
        for name in ("SKILL.de.md", "DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.de.md"):
            text = read_skill(name)
            self.assertNotIn("\u2013", text, f"en-dash found in {name}")
            self.assertNotIn("\u2014", text, f"em-dash found in {name}")

    def test_decision_tree_and_design_guide_exist_in_both_languages(self):
        tree_checks = {
            "SKILL.md": (
                "## Task arrives -> Which branch?",
                "1. **Start",
                "2. **Question",
                "3. **Routine",
                "4. **Code",
                "5. **Website, UI, design",
                "Read `DESIGN_AND_CONTENT.md` first",
                "6. **Context near limit or handover active**",
            ),
            "SKILL.de.md": (
                "## Aufgabe kommt rein -> Welcher Fall?",
                "1. **Start",
                "2. **Rückfrage",
                "3. **Routine",
                "4. **Code",
                "5. **Website, UI, Design",
                "ZUERST `DESIGN_AND_CONTENT.md` lesen",
                "6. **Kontext nahe Limit oder Handover aktiv**",
            ),
        }
        for name, markers in tree_checks.items():
            text = read_skill(name)
            head = text[:text.index("## 1.")]
            for marker in markers:
                with self.subTest(file=name, marker=marker):
                    self.assertIn(marker, head)

        guide_checks = {
            "DESIGN_AND_CONTENT.md": (
                "## 1.", "1 real reference page", "ah01 --show", "decisions.md",
                "## 2.", "Template fidelity", "earlier brainstorming", "QUESTION",
                "## 3.", "topical-fit", "thin prototype pool", "unrelated industries",
                "## 4.", "Authenticity gate", "Staged dummy runs", '"no-tools" shortcuts',
                "## 5.", "scrollWidth", "design_and_copy", "duplicate menus", "STATUS: REVISION NEEDED",
                "## 6.", "Post-handover visual gate", "STATUS: APPROVED",
                "## 7.", "--show --replace", "--gallery list --json", "0 ▲",
            ),
            "DESIGN_AND_CONTENT.de.md": (
                "## 1.", "1 echte Referenzseite", "ah01 --show", "decisions.md",
                "## 2.", "Vorlagen-Treue", "vorherigem Brainstorming", "RÜCKFRAGE",
                "## 3.", "Passungs-Sperre", "dünnen Prototyp-Bestand", "fremden Branchen",
                "## 4.", "Echtheits-Sperre", "Gestellte Scheinläufe", "„No-Tools“-Abkürzungen",
                "## 5.", "scrollWidth", "design_and_copy", "doppelte Menüs", "STATUS: NACHBESSERUNG NÖTIG",
                "## 6.", "Sichtprüfungs-Sperre nach Handover", "STATUS: ABGENOMMEN",
                "## 7.", "--show --replace", "--gallery list --json", "0 ▲",
            ),
        }
        for name, phrases in guide_checks.items():
            path = os.path.join(SKILLS_DIR, name)
            self.assertTrue(os.path.isfile(path), name)
            size = os.path.getsize(path)
            self.assertGreaterEqual(size, 2500, name)
            self.assertLessEqual(size, 5000, name)
            text = read_skill(name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_handbooks_and_profiles_encode_four_quality_gates(self):
        handbook_checks = {
            "SKILL.md": {
                "reference_gate": (
                    r"forbids .*only reviewer checks on paper plans",
                    r"1 real reference page",
                    r"ah01 --show",
                    r"decisions\.md",
                ),
                "tech_vs_design_review": (
                    r"scrollWidth",
                    r"design_and_copy",
                    r"inspect real rendered views of new/changed pages",
                ),
                "post_handover_visual_gate": (
                    r"Post-handover visual gate",
                    r"never ship an unseen design, UI or content package",
                    r"tech-only `APPROVED`",
                ),
                "template_fidelity": (
                    r"Template fidelity",
                    r"never silently mix back earlier brainstorming",
                    r"ask before deviating \(`QUESTION`\)",
                ),
                "authenticity_gate": (
                    r"Authenticity gate",
                    r"staged dummy runs",
                    r'"no-tools" shortcuts',
                ),
                "restored_rules": (
                    r"Reading to decide: yours",
                    r"check header",
                    r"R1 & show",
                    r"fixed tool",
                    r"without logic, architecture or security risk",
                    r"deploys as agreed",
                    r"Escalate to Track 2 on failure or logic/layout/safety scope",
                    r"disabled, missing, over quota or lacking a tool",
                    r"drop when done/waiting",
                    r"end turn without timer",
                    r"last Q&A",
                    r"Pi harness only",
                    r"0 ▲` = new direction",
                ),
            },
            "SKILL.de.md": {
                "reference_gate": (
                    r"verbietet .*nur Reviewer-Prüfungen auf Papierplänen",
                    r"1 echte Referenzseite",
                    r"ah01 --show",
                    r"decisions\.md",
                ),
                "tech_vs_design_review": (
                    r"scrollWidth",
                    r"design_and_copy",
                    r"echte gerenderte Ansichten neuer/geänderter Seiten",
                ),
                "post_handover_visual_gate": (
                    r"Sichtprüfungs-Sperre nach Handover",
                    r"niemals ein ungesehenes Design-, UI- oder Inhalts-Paket",
                    r"Technik-`ABGENOMMEN`",
                ),
                "template_fidelity": (
                    r"Vorlagen-Treue",
                    r"älteres Brainstorming nie still hineinmischen",
                    r"Abweichungen nur nach `RÜCKFRAGE`",
                ),
                "authenticity_gate": (
                    r"Echtheits-Sperre",
                    r"gestellte Scheinläufe",
                    r"„No-Tools“-Abkürzungen",
                ),
                "restored_rules": (
                    r"Lesen zum Entscheiden: deins",
                    r"Kopf prüfen",
                    r"R1 & zeigen",
                    r"festem Werkzeug",
                    r"ohne Logik-, Architektur- oder Sicherheitsrisiko",
                    r"vereinbartes Deploy",
                    r"Bei Fehlschlag oder Ausweitung auf Logik, Layout oder Sicherheit -> Spur 2",
                    r"deaktiviert, fehlt, Quota oder Werkzeug",
                    r"bei Abschluss/Warten weg",
                    r"Turn ohne Timer beenden",
                    r"letzte Frage \+ Antwortstatus",
                    r"nur Pi-Harness",
                    r"0 ▲` = neue Richtung",
                ),
            },
        }
        for name, groups in handbook_checks.items():
            text = read_skill(name)
            for gate, patterns in groups.items():
                for pattern in patterns:
                    with self.subTest(file=name, gate=gate, pattern=pattern):
                        self.assertRegex(text, re.compile(pattern, re.IGNORECASE | re.DOTALL))

        profile_checks = {
            "REVIEW_PROFILES.md": (
                "Tech review vs. design and content review:",
                "scrollWidth",
                "design_and_copy",
                "Real material and topical fit (hard gate):",
                "thin prototype pool",
                "unrelated industries",
                "Template fidelity (approved draft beats earlier brainstorming):",
                "never be silently mixed back in",
                "Authenticity gate (no staged demo or evidence shortcuts):",
                "staged dummy runs",
                '"no-tools" shortcuts',
                "Critical review, not blind box-ticking:",
                "duplicate menus",
                "lifeless walls of text",
                "even when they were written into the builder task",
            ),
            "REVIEW_PROFILES.de.md": (
                "Technik-Review vs. Gestaltungs- und Inhalts-Review:",
                "scrollWidth",
                "design_and_copy",
                "Echtes Material und thematische Passung (harte Sperre):",
                "dünnen Prototyp-Bestand",
                "fremden Branchen",
                "Vorlagen-Treue (freigegebener Entwurf schlägt älteres Brainstorming):",
                "nicht still wieder hineingemischt werden",
                "Echtheits-Sperre (keine gestellten Demo- oder Beleg-Abkürzungen):",
                "gestellte Scheinläufe",
                "„No-Tools“-Abkürzungen",
                "Kritisches Review statt blindem Auftrags-Abhaken:",
                "doppelte Menüs",
                "leblose Textwände",
                "auch wenn er so im Builder-Auftrag stand",
            ),
        }
        for name, phrases in profile_checks.items():
            text = read_skill(name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)
            for section in ("text", "web-ui"):
                body = text[text.index(f": {section}\n"):].split("\n## ")[0]
                with self.subTest(file=name, section=section):
                    self.assertIn("QUESTION" if name == "REVIEW_PROFILES.md" else "RÜCKFRAGE", body)
                    self.assertIn("STATUS: REVISION NEEDED" if name == "REVIEW_PROFILES.md"
                                  else "STATUS: NACHBESSERUNG NÖTIG", body)
            for section in ("web-ui", "app-build"):
                body = text[text.index(f": {section}\n"):].split("\n## ")[0]
                with self.subTest(file=name, section=section, gate="authenticity"):
                    self.assertIn("staged dummy runs" if name == "REVIEW_PROFILES.md" else "gestellte Scheinläufe", body)
                    self.assertIn('"no-tools" shortcuts' if name == "REVIEW_PROFILES.md" else "„No-Tools“-Abkürzungen", body)


if __name__ == "__main__":
    unittest.main()
