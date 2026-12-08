"""The two conductor cards: the full start card and the two line turn card agy gets in every
follow-up turn. Size budgets, the rules that must never slip and the pointers to the guides."""
import hashlib
import itertools
import json
import os
import re
import time
import types

from tests.helpers import IsolatedCase

from ah01 import cards, config, runs

START_CARD_MAX = 2420           # characters, without the memory line and the handover addendum
TURN_CARD_MAX = 600             # characters, without the memory note
TURN_CARD_WITH_MEMORY_MAX = 710
# The reply rule, word for word: brief without filler and without an unasked tech dump, checked inside,
# every concrete name and consequence plus the next step or options, no style announcements.
REPLY_RULE = {
    "de": "Knapp, kein Gelaber, kein ungefragter Technik-Dump: intern prüfen; alle Namen, Folgen, "
          "nächsten Schritt/Optionen nennen, keine Stilansagen.",
    "en": "Brief, no filler, no unasked tech dump: check internally; give all names, consequences, "
          "next step/options; no style remarks.",
}
# The duties inside the rule, each checked on the rendered start card and turn anchor.
REPLY_DUTIES = {
    "de": ("Knapp, kein Gelaber", "kein ungefragter Technik-Dump", "intern prüfen", "alle Namen, Folgen",
           "nächsten Schritt/Optionen nennen", "keine Stilansagen"),
    "en": ("Brief, no filler", "no unasked tech dump", "check internally", "give all names, consequences",
           "next step/options", "no style remarks"),
}
OLD_BREVITY = {"de": ("Knapp, direkt, klare Optionen.", "Knapp, kein Gelaber."),
               "en": ("Brief, direct, clear options.", "Brief, no filler.")}
SKILL_PATH_BUDGET = 95          # the handbook path is measured as if it were this long (a typical venv)
# A realistic header: a bus of a real run and the quota of three agents.
BUS = "/home/user/.local/state/ah01/runs/20261130-2044-project-f35b"
QUOTA = "claude 37% (limit 70) · codex 40% (limit 85) · agy 12% (limit 85)"
VAULT = "/home/user/Documents/ah01-Vault"
# A regular run of a project with the longest slug runs.slug keeps (28 characters) under a long state
# directory: the bus path in the header is 114 characters long.
LONG_SLUG = runs.slug("reviewtools-and-release-checks-for-everyone")
LONG_BUS = "/home/" + "u" * 37 + "/.local/state/ah01/runs/20261130-2044-" + LONG_SLUG + "-f35b"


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


class QuotaWarningTest(IsolatedCase):
    """Edge cases from the review: the start-up line of a ready start and quota warnings in the header
    (two 5 hour notes and a reported weekly limit) must still fit both budgets."""
    VAULT_98 = "/home/user/Documents/" + "v" * (98 - len("/home/user/Documents/"))

    def warned_quota(self, lang):
        now = time.time()
        snapshot = {
            "claude": {"weekly_percent": 40, "session_percent": 95, "session_reset_at": now + 3600},
            "codex": {"weekly_percent": 100, "session_percent": 95, "session_reset_at": now + 3600,
                      "rate_limit_reached": True, "rate_limit_scope": "week", "weekly_reset_at": now + 3 * 86400},
        }
        path = runs.runtime_path(self.tmp, "quota.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        quota = cards.quota_line(self.tmp, cfg=config.Config(path=""), lang=lang)
        for warning in (("5h 95%", "Wochenlimit") if lang == "de" else ("5h 95%", "weekly limit")):
            self.assertIn(warning, quota)
        self.assertEqual(quota.count("5h 95%"), 2)
        return quota

    def test_ready_start_card_with_quota_warnings_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, True, get_ready=True,
                                            cfg=config.Config(path=""), lang=lang)
                self.assertEqual(card.splitlines()[-1], cards.start_prompt_line(lang))
                self.assertIn(quota, card.splitlines()[0])
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)

    def test_ready_start_card_of_a_long_run_path_with_quota_warnings_stays_within_budget(self):
        self.assertEqual((len(LONG_SLUG), len(LONG_BUS)), (28, 114))
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(LONG_BUS, os.path.join(LONG_BUS, "board.md"), quota, True,
                                            get_ready=True, cfg=config.Config(path=""), lang=lang)
                self.assertIn(f"Bus: {LONG_BUS} |", card.splitlines()[0])
                self.assertIn(quota, card.splitlines()[0])
                self.assertEqual(card.splitlines()[-1], cards.start_prompt_line(lang))
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)

    def test_turn_card_with_quota_warnings_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                plain = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False,
                                             cfg=config.Config(path=""), lang=lang)
                self.assertIn(quota, plain.splitlines()[0])
                self.assertEqual(len(plain.splitlines()), 2)
                self.assertLessEqual(len(plain), TURN_CARD_MAX)
                with_memory = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False,
                                                   cfg=config.Config(path="", memory_vault=self.VAULT_98), lang=lang)
                self.assertEqual(len(self.VAULT_98), 98)
                self.assertIn(self.VAULT_98, with_memory.splitlines()[1])
                self.assertEqual(len(with_memory.splitlines()), 2)
                self.assertLessEqual(len(with_memory), TURN_CARD_WITH_MEMORY_MAX)

    def test_turn_card_of_a_64_character_bus_with_quota_warnings_stays_within_budget(self):
        """Review of 978a59a: a 64 character bus with quota warnings broke the 600 character budget. The
        turn card keeps the launcher in its gallery command; a longer launcher only adds its extra name."""
        bus = BUS.replace("project", "ah01-public")
        self.assertEqual(len(bus), 64)
        for lang in ("en", "de"):
            quota = self.warned_quota(lang)
            by_launcher = {}
            for launcher in ("ah01", "ah01-test"):
                with self.subTest(lang=lang, launcher=launcher):
                    card = cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, False,
                                                launcher=launcher, cfg=config.Config(path=""), lang=lang)
                    self.assertIn(quota, card.splitlines()[0])
                    self.assertEqual(len(card.splitlines()), 2)
                    self.assertIn(f"`{launcher} --show`", card.splitlines()[1])
                    by_launcher[launcher] = card
            with self.subTest(lang=lang):
                self.assertLessEqual(len(by_launcher["ah01"]), TURN_CARD_MAX)
                self.assertEqual(len(by_launcher["ah01-test"]) - len(by_launcher["ah01"]), len("-test"))
                if lang == "en":
                    self.assertLessEqual(len(by_launcher["ah01-test"]), TURN_CARD_MAX)

    def test_turn_card_with_a_custom_launcher_stays_within_budget(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(BUS, os.path.join(BUS, "board.md"), quota, False, launcher="ah01-test",
                                            cfg=config.Config(path=""), lang=lang)
                self.assertIn("`ah01-test --show`", card)
                self.assertLessEqual(len(card), TURN_CARD_MAX)

    def test_ready_start_card_of_a_long_run_path_with_a_custom_launcher_stays_within_budget(self):
        """Review of 978a59a: the ready start with quota warnings, the 114 character bus and the launcher
        `ah01-test` (named twice: gallery and watch) broke the start budget in English."""
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                card = cards.conductor_card(LONG_BUS, os.path.join(LONG_BUS, "board.md"), quota, True,
                                            get_ready=True, launcher="ah01-test", cfg=config.Config(path=""),
                                            lang=lang)
                self.assertIn(f"Bus: {LONG_BUS} |", card.splitlines()[0])
                self.assertIn("`ah01-test --show`", card)
                self.assertIn("`ah01-test --watch`", card)
                self.assertLessEqual(measured(card, lang), START_CARD_MAX)


FOUR_AGENTS = ("agy", "claude", "codex", "pi")
THREE_AGENTS = ("agy", "claude", "codex")
# The last release before Pi (v0.2.15, 5b43b76): card_digest of its cards.py for every case of
# ThreeAgentCardsUnchangedTest, made once with `git show 5b43b76:src/ah01/cards.py` (see there).
V0215_CARD_SHA256 = {
    ("en", "default"): "7f46d6e132cc817dc1c9c4ffb45cb5d2505eb59419c0cc788770e41210769767",
    ("en", "three"): "7f46d6e132cc817dc1c9c4ffb45cb5d2505eb59419c0cc788770e41210769767",
    ("en", "two"): "44b4cf3372e4d6bafb9ed9713e122a328dc73dfd976e1672e54ec036d8f72475",
    ("en", "memory"): "714698f1fd20ebd8bfe4ee897317415b0bb087f76573fb30610a92ef1bc649ce",
    ("en", "pi table only"): "7f46d6e132cc817dc1c9c4ffb45cb5d2505eb59419c0cc788770e41210769767",
    ("de", "default"): "20481392822956b0c0b7f255842e989f58a3e544f37d3ecc52920bb4a3e8f760",
    ("de", "three"): "20481392822956b0c0b7f255842e989f58a3e544f37d3ecc52920bb4a3e8f760",
    ("de", "two"): "65f8e61d0fcb827f268db518e9628ff76b45c6e65bfb953cf792c7038835f2e5",
    ("de", "memory"): "d152289c5275e3747332d244dec24dabce2f3c1b7865f98aa6a85e874d1f47cc",
    ("de", "pi table only"): "20481392822956b0c0b7f255842e989f58a3e544f37d3ecc52920bb4a3e8f760",
}


class FourAgentBudgetTest(IsolatedCase):
    """Pi enabled as a fourth agent: the worst cases of QuotaWarningTest (quota warnings, a 64 character
    bus, the 114 character bus, the launcher ah01-test, a 98 character vault) still fit every budget, and
    no card with four agents is longer than the same card with three."""

    def warned_quota(self, lang, agents=FOUR_AGENTS):
        QuotaWarningTest.warned_quota(self, lang)   # the snapshot of the three agents with a usage source
        path = runs.runtime_path(self.tmp, "quota.json")
        with open(path, encoding="utf-8") as handle:
            snapshot = json.load(handle)
        snapshot["pi"] = {"enabled": True}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle)
        quota = cards.quota_line(self.tmp, cfg=config.Config(path="", enabled_agents=agents), lang=lang)
        self.assertEqual(quota.count("5h 95%"), 2)
        return quota

    def cases(self):
        """(name, card for agents, budget) of every worst case."""
        bus64 = BUS.replace("project", "ah01-public")
        vault = QuotaWarningTest.VAULT_98

        def card(lang, agents, bus=BUS, first=False, launcher="ah01", vault_path=""):
            quota = self.warned_quota(lang, agents)
            return cards.conductor_card(bus, os.path.join(bus, "board.md"), quota, first, get_ready=first,
                                        launcher=launcher, lang=lang,
                                        cfg=config.Config(path="", enabled_agents=agents, memory_vault=vault_path))

        for lang in ("en", "de"):
            yield lang, "start", lambda a, lang=lang: measured(card(lang, a, first=True), lang), START_CARD_MAX
            yield lang, "start long bus", lambda a, lang=lang: measured(card(lang, a, LONG_BUS, True), lang), \
                START_CARD_MAX
            yield lang, "start long bus ah01-test", \
                lambda a, lang=lang: measured(card(lang, a, LONG_BUS, True, "ah01-test"), lang), START_CARD_MAX
            yield lang, "turn", lambda a, lang=lang: len(card(lang, a)), TURN_CARD_MAX
            yield lang, "turn memory", lambda a, lang=lang: len(card(lang, a, vault_path=vault)), \
                TURN_CARD_WITH_MEMORY_MAX
            yield lang, "turn ah01-test", lambda a, lang=lang: len(card(lang, a, launcher="ah01-test")), TURN_CARD_MAX
            yield lang, "turn bus64", lambda a, lang=lang: len(card(lang, a, bus64)), TURN_CARD_MAX
            yield lang, "start bus64 ah01-test", \
                lambda a, lang=lang: measured(card(lang, a, bus64, True, "ah01-test"), lang), START_CARD_MAX
            yield lang, "turn bus64 ah01-test", lambda a, lang=lang: len(card(lang, a, bus64, launcher="ah01-test")), \
                TURN_CARD_MAX
            # Everything at once: 64 character bus, ah01-test, both 5h warnings, weekly limit, 98 character vault.
            yield lang, "turn bus64 ah01-test memory", \
                lambda a, lang=lang: len(card(lang, a, bus64, launcher="ah01-test", vault_path=vault)), \
                TURN_CARD_WITH_MEMORY_MAX

    def test_every_worst_case_with_four_agents_fits_and_is_not_longer_than_with_three(self):
        """Every budget holds with Pi enabled, in both languages and without an exception. (Without Pi the
        German turn card of the combined worst case is longer, as it was in v0.2.15: see
        ThreeAgentCardsUnchangedTest.)"""
        for lang, name, size, budget in self.cases():
            with self.subTest(lang=lang, case=name):
                four, three = size(FOUR_AGENTS), size(THREE_AGENTS)
                self.assertLessEqual(four, budget)
                self.assertLessEqual(four, three)

    def test_german_turn_anchor_with_pi_keeps_every_reply_duty(self):
        cfg = config.Config(path="", enabled_agents=FOUR_AGENTS)
        anchor = turn_card("de", cfg).splitlines()[1]
        self.assertIn("Knapp, kein Gelaber/ungefragter Technik-Dump: intern prüfen; alle Namen, Folgen, "
                      "nächsten Schritt/Optionen nennen, keine Stilansagen.", anchor)
        for phrase in ("Dirigent, Deutsch.", "Durchziehen, nie zerfragen", "Unverständnis: Stopp", "nie raten",
                       "Web ≠ Ist", "Lücken nennen", "parallel delegieren", "Bilder `ah01 --show`",
                       "nie ungefragt `open`", "lang/Krise: eigenständig `Fazit:` unten"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, anchor)
        self.assertEqual(turn_card("en", cfg).splitlines()[1], turn_card("en").splitlines()[1])

    def test_pi_leaves_the_quota_line_without_a_limit_and_shows_up_with_one(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                quota = self.warned_quota(lang)
                self.assertEqual(quota, self.warned_quota(lang, THREE_AGENTS))
                self.assertNotIn("pi", quota.split(" · ")[-1])
                self.assertFalse(any(part.startswith("pi ") for part in quota.split(" · ")))
                limits = dict(config.DEFAULT_QUOTA_LIMITS, pi=50)
                with_limit = cards.quota_line(self.tmp, cfg=config.Config(path="", enabled_agents=FOUR_AGENTS,
                                                                          quota_limits=limits), lang=lang)
                self.assertIn("pi ?% (" + ("Grenze" if lang == "de" else "limit") + " 50)", with_limit)

    def test_rule_four_names_pi_in_its_short_form(self):
        cfg = config.Config(path="", enabled_agents=FOUR_AGENTS)
        expected = {"de": "4. agy, claude, codex, pi: nach [roles]/Quota, keine Bilder mit claude.",
                    "en": "4. agy, claude, codex, pi: by [roles]/quota; no images with claude."}
        for lang, rule in expected.items():
            with self.subTest(lang=lang):
                self.assertIn(rule, start_card(lang, cfg).splitlines())
        three = {"de": "4. agy, claude, codex: nach [roles]/Quota wählen, keine Bilder mit claude.",
                 "en": "4. Pick from agy, claude, codex by [roles]/quota; no images with claude."}
        for lang, rule in three.items():
            with self.subTest(lang=lang, agents=3):
                self.assertIn(rule, start_card(lang).splitlines())


def normalized(text, lang):
    """A card or quota line without what depends on the machine or the clock: the handbook path, and the
    reset times of the quota warnings (HH:MM, or a date with HH:MM)."""
    text = text.replace(cards.skill_file(lang), "<handbook>")
    text = re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", "<date time>", text)
    return re.sub(r"\b\d{2}:\d{2}\b", "<time>", text)


def three_agent_configs():
    return {"default": config.Config(path=""),
            "three": config.Config(path="", enabled_agents=THREE_AGENTS),
            "two": config.Config(path="", enabled_agents=("claude", "codex")),
            "memory": config.Config(path="", memory_vault=QuotaWarningTest.VAULT_98),
            "pi table only": config.Config(path="", pi_configured=True, pi_default_model="ollama/x",
                                           quota_limits=dict(config.DEFAULT_QUOTA_LIMITS, pi=None))}


def card_digest(module, tmp, lang, cfg, quota):
    """SHA-256 of the quota line and the four conductor cards (start and turn, each with the 64 character
    bus and `ah01` and with the 114 character bus and `ah01-test`) of one configuration, normalized."""
    parts = [module.quota_line(tmp, cfg=cfg, lang=lang)]
    for (bus, launcher), first in itertools.product(((BUS, "ah01"), (LONG_BUS, "ah01-test")), (True, False)):
        parts.append(module.conductor_card(bus, os.path.join(bus, "board.md"), quota, first, get_ready=first,
                                           launcher=launcher, cfg=cfg, lang=lang))
    return hashlib.sha256("\n\0\n".join(normalized(part, lang) for part in parts).encode("utf-8")).hexdigest()


class ThreeAgentCardsUnchangedTest(IsolatedCase):
    """Without Pi enabled the cards are those of the release before Pi (v0.2.15, 5b43b76), byte for byte.
    The reference is checked in as SHA-256 digests (card_digest), so the test also runs in a source
    export without .git. They were made once from the cards.py of 5b43b76 with exactly these cases and
    the current config module (see V0215_CARD_SHA256). Retire it with the next deliberate change of the
    cards."""

    def test_conductor_cards_and_quota_line_are_byte_identical(self):
        for lang in ("en", "de"):
            quota = QuotaWarningTest.warned_quota(self, lang)
            for label, cfg in three_agent_configs().items():
                with self.subTest(lang=lang, cfg=label):
                    self.assertEqual(card_digest(cards, self.tmp, lang, cfg, quota), V0215_CARD_SHA256[lang, label])

    def test_the_digest_sees_a_change_of_one_character(self):
        quota = QuotaWarningTest.warned_quota(self, "de")
        changed = types.SimpleNamespace(quota_line=cards.quota_line,
                                        conductor_card=lambda *args, **kwargs: cards.conductor_card(
                                            *args, **kwargs).replace("Dirigent", "Dirigentin", 1))
        cfg = three_agent_configs()["default"]
        self.assertEqual(card_digest(cards, self.tmp, "de", cfg, quota), V0215_CARD_SHA256["de", "default"])
        self.assertNotEqual(card_digest(changed, self.tmp, "de", cfg, quota), V0215_CARD_SHA256["de", "default"])


class StartCardTest(IsolatedCase):
    RULES = {
        "en": (
            ("You are the conductor.", "Always reply in English.", REPLY_RULE["en"], "Read it once in full.",
             "First: UI, design, media, copy -> DESIGN_AND_CONTENT.md; servers,"),
            ("1. Brief (brief.md) first", "real build/check/preview path in every task",
             "instructions/corrections in decisions.md at once"),
            ("2. Finish tasks, required parts, own fixes, don't over-ask;",
             "QUESTION only on open choice, missing input, risk", "user confused = hard stop, explain/show first",
             "Evidence first: never guess", "web/docs ≠ real state",
             "\"unused\"/\"dead\"/\"safe\" only with measured evidence",
             "never generalize partial measurements", "name gaps", "block/delete only with usage evidence",
             "never guess, not even once refuted", "No user tests on guesses: verify, fix yourself first."),
            ("3. Delegate code, builds, deploys, images (task-<name>.md)", "unless asked to build",
             "Capture templates in full", "get a go before a variant fan-out", "Fill free slots (max 6) now in parallel",
             "--worktree under $WORK_DIR", "never queue behind workers"),
            ("4. Pick from", "by [roles]/quota", "no images with claude."),
            ("5. Never overwrite user work unasked.", "Track 1 only harmless routine/mini fixes",
             "SELF-CHECK: on target", "logic/layout/device/security risk -> Track 2",
             "STATUS: APPROVED only for checked scope", "dry run ≠ live/error path",
             "Live only after checking the real target", "no localhost for servers",
             "Images only via `ah01 --show`",
             "`open`/`xdg-open` only when asked"),
            ("6. Run `ah01 --watch` after the batch", "parked items/free slots even on timeout",
             "at the bottom", "self-contained `Bottom line:` line at the bottom, no pointing back",
             "1-2 status sentences + URL", "open decisions numbered in plain language",
             "advice only with evidence", "no duplicates", "no file/flag/commit clutter"),
        ),
        "de": (
            ("Du bist der Dirigent.", "Antworte immer auf Deutsch.", REPLY_RULE["de"], "Lies es einmal ganz."),
            ("1. Erst Steckbrief (brief.md)", "echter Build-/Prüf-/Vorschauweg in jeden Auftrag",
             "Vorgaben/Korrekturen sofort in decisions.md"),
            ("2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen;",
             "RÜCKFRAGE nur bei offener Wahl, Fehlendem, Risiko", "Unverständnis = harter Stopp, erst erklären/zeigen",
             "Belegpflicht: nie raten", "Web/Doku ≠ Ist", "„ungenutzt/tot/sicher“ nur mit Messbeleg",
             "Teil-Messung nie verallgemeinern", "Messlücken nennen",
             "Sperren/Löschen nur mit Nutzungsbeleg", "nie raten, auch nach Widerlegung",
             "Kein Nutzer-Test auf Verdacht: selbst belegen/fixen."),
            ("3. Code, Builds, Deploys, Bilder delegieren (task-<name>.md)", "außer auf Zuruf",
             "Vorlagen ganz erfassen", "vor Varianten-Fan-out Go holen",
             "Freie Plätze (max. 6) sofort parallel", "--worktree unter $WORK_DIR",
             "nie hinter laufende Worker"),
            ("4. ", "nach [roles]/Quota wählen", "keine Bilder mit claude."),
            ("5. Nutzerarbeit nie ungefragt überschreiben.", "Spur 1 nur harmlose Routine/Mini-Fixes",
             "SELBST-CHECK: am Ziel", "Logik-/Layout-/Geräte-/Sicherheitsrisiko -> Spur 2",
             "STATUS: ABGENOMMEN nur für Geprüftes", "Dry-Run ≠ Live-/Fehlerpfad",
             "Live erst nach Prüfung am echten Ziel", "kein localhost für Server",
             "Bilder nur via `ah01 --show`",
             "`open`/`xdg-open` nur auf Zuruf"),
            ("6. Nach dem Batch `ah01 --watch`", "auch bei Timeout Geparktes/freie Plätze prüfen",
             "unten eigene Zeile `Fazit:`", "eigenständig ohne Rückverweis", "1-2 Sätze Stand + URL",
             "offene Entscheidungen nummeriert im Klartext", "Vorschlag nur belegt", "nichts doppeln",
             "kein Datei-/Flag-/Commit-Salat"),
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

    def test_memory_line_keeps_ideas_out_of_board_one_liners(self):
        cfg = config.Config(path="", memory_vault=VAULT)
        for lang, needs in (
                ("en", ("Never squeeze a worked out idea or parked concept into a board one-liner",
                        "`ah01 --memory concept --title ... --project ... --stdin`", "in full", "Concepts/",
                        "link to it from the board", "`ah01 --memory log --title ... --project ... --kind ...`")),
                ("de", ("Ausgearbeitete Ideen und geparkte Konzepte nie auf einen Board-Einzeiler eindampfen",
                        "`ah01 --memory concept --title ... --project ... --stdin`", "vollständig", "Konzepte/",
                        "vom Board dorthin verlinken", "`ah01 --memory log --title ... --project ... --kind ...`"))):
            with self.subTest(lang=lang):
                line = start_card(lang, cfg).splitlines()[-1]
                self.assertEqual(line, cards.memory_line(VAULT, "ah01", lang))
                for phrase in needs:
                    self.assertIn(phrase, line)
                self.assertEqual(len(line.splitlines()), 1)
                self.assertNotRegex(line, "[–—]")
                for launcher in ("/venv/bin/ah01",):
                    self.assertIn(f"`{launcher} --memory concept ", cards.memory_line(VAULT, launcher, lang))

    def test_concept_rule_stays_out_of_the_turn_card_and_the_cards_without_a_vault(self):
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                self.assertNotIn("--memory concept", start_card(lang))
                self.assertNotIn("--memory concept", turn_card(lang))
                with_memory = turn_card(lang, config.Config(path="", memory_vault=VAULT))
                self.assertNotIn("--memory concept", with_memory)
                self.assertEqual(len(with_memory.splitlines()), 2)
                self.assertLessEqual(len(with_memory), TURN_CARD_WITH_MEMORY_MAX)

    def test_no_typographic_dashes_in_german_cards(self):
        for card in (start_card("de"), turn_card("de"),
                     turn_card("de", config.Config(path="", memory_vault=VAULT))):
            self.assertNotRegex(card, "[–—]")


class TurnCardTest(IsolatedCase):
    def test_anchor_names_the_rules_that_slip_first(self):
        for lang, needs in (
                ("en", ("Conductor, English.", REPLY_RULE["en"], "Finish tasks, don't over-ask",
                        "confusion = stop", "never guess", "web ≠ reality",
                        "name gaps", "delegate, parallel", "images `ah01 --show`", "never `open` unasked",
                        "long/incident: standalone `Bottom line:` last")),
                ("de", ("Dirigent, Deutsch.", REPLY_RULE["de"], "Durchziehen, nie zerfragen", "Unverständnis: Stopp",
                        "nie raten", "Web ≠ Ist", "Lücken nennen", "parallel delegieren", "Bilder `ah01 --show`",
                        "nie ungefragt `open`", "lang/Krise: eigenständig `Fazit:` unten"))):
            anchor = turn_card(lang).splitlines()[1]
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, anchor)

    def test_reply_rule_sits_in_the_role_line_and_in_the_turn_anchor_only_once(self):
        """The reply rule is one sentence: once in the role line of the start card and once in the anchor
        of every follow-up turn, never repeated in the rules, and the old brevity phrases are gone."""
        for lang, rule in REPLY_RULE.items():
            with self.subTest(lang=lang):
                card = start_card(lang).splitlines()
                self.assertIn(rule, card[1])
                self.assertEqual("\n".join(card).count(rule), 1)
                anchor = turn_card(lang).splitlines()[1]
                self.assertEqual(anchor.count(rule), 1)
                for old in OLD_BREVITY[lang]:
                    self.assertNotIn(old, "\n".join(card))
                    self.assertNotIn(old, anchor)

    def test_reply_rule_carries_every_duty_in_both_rendered_cards(self):
        """Brief and complete: the rendered start card (role line) and the turn anchor each carry every duty,
        and the card never teaches the style remark itself."""
        for lang, duties in REPLY_DUTIES.items():
            with self.subTest(lang=lang):
                self.assertEqual(REPLY_RULE[lang], cards.REPLY_RULE[lang])
                for line in (start_card(lang).splitlines()[1], turn_card(lang).splitlines()[1]):
                    for duty in duties:
                        with self.subTest(lang=lang, duty=duty, line=line[:20]):
                            self.assertIn(duty, line)
                for card in (start_card(lang), turn_card(lang)):
                    self.assertNotIn("normalem Deutsch", card)
                    self.assertNotIn("in normal English", card)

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


class HandoverRealityCheckTest(IsolatedCase):
    """The premise check lives only in the handover addendum, never in the everyday conductor cards."""
    SENTENCES = {
        "de": "Prüfe laufende Aufträge und Ergebnisse zuerst auf sachliche Grundfakten gegen das echte "
              "Produkt/System, statt Vorgänger-Prämissen blind weiterzuschieben.",
        "en": "Check running tasks and deliverables first against real product/system facts instead of "
              "blindly carrying forward a predecessor's premise.",
    }

    def test_handover_addendum_carries_the_premise_check_once(self):
        for lang, sentence in self.SENTENCES.items():
            with self.subTest(lang=lang):
                addendum = cards.handover_addendum("handover.md", BUS, os.path.join(BUS, "board.md"), lang=lang)
                self.assertEqual(addendum.count(sentence), 1)

    def test_everyday_cards_stay_free_of_the_premise_check(self):
        for lang, sentence in self.SENTENCES.items():
            with self.subTest(lang=lang):
                for card in (start_card(lang), turn_card(lang)):
                    self.assertNotIn(sentence, card)
                    self.assertNotIn(sentence[:30], card)


class CounterweightRuleTest(IsolatedCase):
    """v0.2.13: given tasks, their obvious parts and own fixes are finished without pointless questions;
    QUESTION only for a real open choice, missing material or risk; a user who does not understand is a hard
    stop. Fitted into the unchanged budgets by tightening, not by growing the cards."""
    START = {
        "de": ("2. Aufträge, Pflichtteile, eigene Fixes durchziehen, nicht zerfragen;",
               "RÜCKFRAGE nur bei offener Wahl, Fehlendem, Risiko",
               "Unverständnis = harter Stopp, erst erklären/zeigen"),
        "en": ("2. Finish tasks, required parts, own fixes, don't over-ask;",
               "QUESTION only on open choice, missing input, risk",
               "user confused = hard stop, explain/show first"),
    }
    ANCHOR = {"de": ("Durchziehen, nie zerfragen", "Unverständnis: Stopp"),
              "en": ("Finish tasks, don't over-ask", "confusion = stop")}

    def test_start_card_rule_two_carries_the_counterweight_before_the_evidence_rule(self):
        for lang, phrases in self.START.items():
            with self.subTest(lang=lang):
                rule = start_card(lang).splitlines()[3]
                for phrase in phrases:
                    self.assertIn(phrase, rule)
                evidence = "Belegpflicht" if lang == "de" else "Evidence first"
                self.assertLess(rule.index(phrases[-1]), rule.index(evidence))
                self.assertNotIn("Unklar? RÜCKFRAGE." if lang == "de" else "Unclear? Ask", rule)

    def test_turn_anchor_carries_the_counterweight(self):
        for lang, phrases in self.ANCHOR.items():
            with self.subTest(lang=lang):
                anchor = turn_card(lang).splitlines()[1]
                for phrase in phrases:
                    self.assertIn(phrase, anchor)

    def test_open_stays_allowed_on_request_and_the_bottom_line_stays_self_contained(self):
        """Tightening must not turn the open rule into an absolute ban nor drop the self-contained bottom line."""
        for lang, start_open, turn_open, start_bottom, turn_bottom in (
                ("de", "`open`/`xdg-open` nur auf Zuruf", "nie ungefragt `open`",
                 "eigenständig ohne Rückverweis", "lang/Krise: eigenständig `Fazit:` unten"),
                ("en", "`open`/`xdg-open` only when asked", "never `open` unasked",
                 "self-contained `Bottom line:`", "long/incident: standalone `Bottom line:` last")):
            with self.subTest(lang=lang):
                card, anchor = start_card(lang), turn_card(lang).splitlines()[1]
                self.assertIn(start_open, card)
                self.assertIn(turn_open, anchor)
                self.assertIn(start_bottom, card.splitlines()[7])
                self.assertIn(turn_bottom, anchor)
                for absolute in ("kein `open`", "no `open`"):
                    self.assertNotIn(absolute, card + anchor)

    def test_gallery_flags_live_in_the_handbook_not_twice_in_the_start_card(self):
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                card = start_card(lang)
                self.assertNotIn("`--show --replace`", card)
                self.assertNotIn("`--gallery list --json`", card)
                with open(cards.skill_file(lang), encoding="utf-8") as handle:
                    handbook = handle.read()
                review = handbook[handbook.index("## 5."):handbook.index("## 6.")]
                self.assertIn("`ah01 --show --replace`", review)
                self.assertIn("`--gallery list --json`", review)
