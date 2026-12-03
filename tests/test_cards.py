"""The two conductor cards: the full start card and the two line turn card agy gets in every
follow-up turn. Size budgets, the rules that must never slip and the pointers to the guides."""
import os

from tests.helpers import IsolatedCase

from ah01 import cards, config

START_CARD_MAX = 2300           # characters, without the memory line and the handover addendum
TURN_CARD_MAX = 500             # characters, without the memory note
TURN_CARD_WITH_MEMORY_MAX = 600
SKILL_PATH_BUDGET = 95          # the handbook path is measured as if it were this long (a typical venv)
# A realistic header: a bus of a real run and the quota of three agents.
BUS = "/home/user/.local/state/ah01/runs/20261130-2044-project-f35b"
QUOTA = "claude 37% (limit 70) · codex 40% (limit 85) · agy 12% (limit 85)"
VAULT = "/home/user/Documents/ah01-Vault"


def start_card(lang, cfg=None, **options):
    return cards.conductor_card(BUS, os.path.join(BUS, "board.md"), QUOTA, True,
                                cfg=cfg or config.Config(path=""), lang=lang, **options)


def turn_card(lang, cfg=None):
    return cards.conductor_card(BUS, os.path.join(BUS, "board.md"), QUOTA, False,
                                cfg=cfg or config.Config(path=""), lang=lang)


def measured(card, lang):
    """Length of a start card with the handbook path normalised to SKILL_PATH_BUDGET characters, so
    the budget does not depend on where the package happens to be installed."""
    return len(card) - len(cards.skill_file(lang)) + SKILL_PATH_BUDGET


class SizeTest(IsolatedCase):
    def test_start_card_stays_within_its_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                card = start_card(lang)
                self.assertIn(cards.skill_file(lang), card)
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)
                self.assertEqual(len(card.splitlines()), 8, "header, role line and the six rules")

    def test_turn_card_is_two_lines_within_its_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                card = turn_card(lang)
                self.assertLessEqual(len(card), TURN_CARD_MAX)
                self.assertEqual(len(card.splitlines()), 2)
                self.assertEqual(card.splitlines()[0], start_card(lang).splitlines()[0], "the same live header")
                with_memory = turn_card(lang, config.Config(path="", memory_vault=VAULT))
                self.assertLessEqual(len(with_memory), TURN_CARD_WITH_MEMORY_MAX)
                self.assertEqual(len(with_memory.splitlines()), 2)
                self.assertIn(VAULT, with_memory.splitlines()[1])
                self.assertNotIn(VAULT, card)

    def test_turn_card_is_much_shorter_than_the_start_card(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                self.assertLess(len(turn_card(lang)) * 4, len(start_card(lang)))


class StartCardTest(IsolatedCase):
    RULES = {
        "en": (
            ("You are the conductor.", "Always reply to the user in English.", "Read it once in full."),
            ("1. Settle the brief (brief.md) first", "real build/check/preview path in every task", "decisions.md"),
            ("2. Unclear? Ask (QUESTION).", "Evidence before every claim or recommendation", "never guess",
             "web search and docs ≠ real state", "state measurement gaps openly", "Once refuted, stop guessing."),
            ("3. Delegate code, builds, deploys and images (task-<name>.md)", "unless asked to build",
             "Capture templates in full", "get a go before a variant fan-out", "(max 6) in parallel now",
             "git worktree under $WORK_DIR", "never queue behind a running worker"),
            ("4. Pick from", "by [roles] and quota", "No images with claude."),
            ("5. Never overwrite user work unasked.", "Track 1 only for harmless routine and mini fixes",
             "SELF-CHECK: on target", "Logic, layout, device or security risk -> Track 2",
             "STATUS: APPROVED only for the scope really checked", "dry run ≠ live or error path",
             "Live only after checking the agreed target", "no localhost for servers",
             "Images only via `ah01 --show`", "`--show --replace`", "`--gallery list --json`",
             "external viewers (`open`, `xdg-open`) only when the user asks"),
            ("6. Run `ah01 --watch` after the batch", "parked items and free slots even on timeout",
             "standalone `Bottom line:` line", "never pointing back up", "with URL",
             "a recommendation only when backed by evidence"),
        ),
        "de": (
            ("Du bist der Dirigent.", "Antworte dem Nutzer immer auf Deutsch.", "Lies es einmal vollständig."),
            ("1. Erst den Steckbrief (brief.md) klären", "echter Build-/Prüf-/Vorschauweg in jeden Auftrag",
             "decisions.md"),
            ("2. Unklar? RÜCKFRAGE.", "Belegpflicht vor jeder Behauptung oder Empfehlung", "nie raten",
             "Web-Suche und Doku ≠ realer Zustand", "Messlücken offen nennen", "Nach Widerlegung nicht weiter raten."),
            ("3. Code, Builds, Deploys, Bilder delegieren (task-<name>.md)", "außer auf Zuruf",
             "Vorlagen ganz erfassen", "vor Varianten-Fan-out Rahmen spiegeln + Go holen",
             "Freie Plätze (max. 6) sofort parallel", "git worktree unter $WORK_DIR",
             "nie hinter laufende Worker hängen"),
            ("4. ", "Wahl nach [roles] und Quota", "Keine Bilder mit claude."),
            ("5. Nutzerarbeit nie ungefragt überschreiben.", "Spur 1 nur für harmlose Routine und Mini-Fixes",
             "SELBST-CHECK: am Ziel", "Logik-, Layout-, Geräte- oder Sicherheitsrisiko -> Spur 2",
             "STATUS: ABGENOMMEN nur für den wirklich geprüften Umfang", "Dry-Run ≠ Live- oder Fehlerpfad",
             "Live erst nach Prüfung am vereinbarten Ziel", "kein localhost für Server",
             "Bilder nur via `ah01 --show`", "`--show --replace`", "`--gallery list --json`",
             "externe Viewer (`open`, `xdg-open`) nur auf ausdrücklichen Wunsch"),
            ("6. Nach dem Batch `ah01 --watch`", "auch bei Timeout geparkte Punkte und freie Plätze prüfen",
             "eigener Zeile `Fazit:`", "eigenständig ohne Rückverweis nach oben", "inkl. URL",
             "Vorschlag nur wenn belegt"),
        ),
    }

    def test_every_hard_rule_stays_in_its_line(self):
        for lang, rules in self.RULES.items():
            lines = start_card(lang).splitlines()
            self.assertTrue(lines[0].startswith(f"[AH01 | Bus: {BUS} | Board: board.md | Quota: {QUOTA}"))
            for line, phrases in zip(lines[1:], rules):
                for phrase in phrases:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, line)

    def test_guides_are_pointed_to_by_topic(self):
        for lang, design_topics, ops_topics in (
                ("en", "UI, design, media, copy -> DESIGN_AND_CONTENT.md",
                 "servers, hardware, OS setup, audits, deleting, blocking -> SYSTEM_AND_OPS.md"),
                ("de", "UI, Design, Medien, Texte -> DESIGN_AND_CONTENT.de.md",
                 "Server, Hardware, OS-Setup, Audits, Löschen, Sperren -> SYSTEM_AND_OPS.de.md")):
            with self.subTest(lang=lang):
                role = start_card(lang).splitlines()[1]
                self.assertIn(design_topics, role)
                self.assertIn(ops_topics, role)
                for guide in (cards.design_guide_file(lang), cards.ops_guide_file(lang)):
                    self.assertEqual(os.path.dirname(guide), os.path.dirname(cards.skill_file(lang)),
                                     "the guides lie next to the handbook the card names")
                    self.assertTrue(os.path.isfile(guide))

    def test_no_duplicates_of_the_handbook_and_the_design_guide(self):
        for lang in ("en", "de"):
            card = start_card(lang)
            for gone in ("1 real reference page", "1 echte Referenzseite", "design_and_copy",
                         "Keep galleries small", "Galerie klein halten", "Block 1/2"):
                with self.subTest(lang=lang, phrase=gone):
                    self.assertNotIn(gone, card)

    def test_memory_line_and_get_ready_line_come_after_the_rules(self):
        cfg = config.Config(path="", memory_vault=VAULT)
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                plain = start_card(lang).splitlines()
                card = start_card(lang, cfg).splitlines()
                self.assertEqual(card[:-1], plain)
                self.assertIn(VAULT, card[-1])
                ready = start_card(lang, cfg, get_ready=True).splitlines()
                self.assertEqual(ready[-1], cards.start_prompt_line(lang))

    def test_no_typographic_dashes_in_german_cards(self):
        for card in (start_card("de"), turn_card("de"),
                     turn_card("de", config.Config(path="", memory_vault=VAULT))):
            self.assertNotRegex(card, "[–—]")


class TurnCardTest(IsolatedCase):
    def test_anchor_names_the_rules_that_slip_first(self):
        for lang, needs in (
                ("en", ("Conductor, in English.", "Evidence first, never guess", "web search ≠ real state",
                        "state gaps", "delegate and start in parallel", "images only via `ah01 --show`",
                        "never `open`/Preview unasked", "self-contained `Bottom line:` that never points back up")),
                ("de", ("Dirigent, auf Deutsch.", "Belegpflicht, nie raten", "Web-Suche ≠ realer Zustand",
                        "Messlücken offen", "delegieren und parallel starten", "Bilder nur via `ah01 --show`",
                        "nie ungefragt `open`/Vorschau", "eigenständigem `Fazit:` ohne Rückverweis"))):
            anchor = turn_card(lang).splitlines()[1]
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, anchor)

    def test_turn_card_function_and_first_false_are_the_same(self):
        cfg = config.Config(path="")
        for lang in ("en", "de"):
            self.assertEqual(cards.conductor_turn_card(BUS, os.path.join(BUS, "board.md"), QUOTA, cfg=cfg, lang=lang),
                             turn_card(lang))

    def test_turn_card_header_keeps_board_and_gallery_status(self):
        board = os.path.join(self.tmp, "board.md")
        with open(board, "w", encoding="utf-8") as handle:
            handle.write("- Active ⟳\n- [ ] Waiting\n")
        cfg = config.Config(path="", max_workers_in_window=4)
        for lang, parked in (("en", "parked"), ("de", "geparkt")):
            card = cards.conductor_card(self.tmp, board, "q", False, cfg=cfg, lang=lang)
            self.assertIn(f"Board: board.md (1/4 ⟳, 1 {parked})", card.splitlines()[0])

    def test_ops_guide_file_follows_the_language(self):
        self.assertTrue(cards.ops_guide_file("en").endswith(os.path.join("skills", "SYSTEM_AND_OPS.md")))
        self.assertTrue(cards.ops_guide_file("de").endswith(os.path.join("skills", "SYSTEM_AND_OPS.de.md")))
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(cards.ops_guide_file(), cards.ops_guide_file("de"))
