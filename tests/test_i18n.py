"""The German catalog is complete and consistent with the English source strings."""
import ast
import os
import string
import unittest
from unittest import mock

from tests.helpers import SRC, IsolatedCase

PACKAGE = os.path.join(SRC, "ah01")


def source_messages():
    """{message: [file:line, ...]} for every t("...") call in the package, plus calls whose first
    argument is not a string literal (those cannot be translated)."""
    found, bad = {}, []
    for folder, _, names in os.walk(PACKAGE):
        for name in sorted(names):
            if not name.endswith(".py") or os.path.basename(folder) == "lang":
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read(), path)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "t"):
                    continue
                where = f"{os.path.relpath(path, SRC)}:{node.lineno}"
                first = node.args[0] if node.args else None
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    found.setdefault(first.value, []).append(where)
                else:
                    bad.append(where)
    return found, bad


def placeholders(text):
    return sorted({name.split(".")[0].split("[")[0] for _, name, _, _ in string.Formatter().parse(text) if name})


class CatalogTest(IsolatedCase):
    def test_every_message_is_a_literal(self):
        _, bad = source_messages()
        self.assertEqual(bad, [], "t() needs a string literal as its first argument")

    def test_german_catalog_is_complete(self):
        from ah01 import i18n
        messages, _ = source_messages()
        german = i18n.catalog("de")
        missing = sorted(f"{where[0]}: {message!r}" for message, where in messages.items() if message not in german)
        self.assertEqual(missing, [], "messages without a German entry")

    def test_placeholders_match(self):
        from ah01 import i18n
        messages, _ = source_messages()
        german = i18n.catalog("de")
        wrong = [message for message in messages
                 if message in german and placeholders(message) != placeholders(german[message])]
        self.assertEqual(wrong, [], "German entries with different placeholders")

    def test_no_stale_entries(self):
        from ah01 import i18n
        messages, _ = source_messages()
        stale = sorted(key for key in i18n.catalog("de") if key not in messages)
        self.assertEqual(stale, [], "German entries without a source message")

    def test_no_typographic_dashes_in_german(self):
        from ah01 import i18n
        dashed = [key for key, value in i18n.catalog("de").items() if "–" in value or "—" in value]
        self.assertEqual(dashed, [])

    def test_no_typographic_dashes_in_german_handbook_profiles_and_cards(self):
        from ah01 import cards
        files = [os.path.join(PACKAGE, "skills", name) for name in cards.SKILL_FILES["de"]]
        self.assertEqual([os.path.basename(path) for path in files],
                         ["SKILL.de.md", "DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.de.md"])
        for path in files + [os.path.join(PACKAGE, "cards.py")]:     # the German cards are literals in cards.py
            with open(path, encoding="utf-8") as handle:
                dashed = [f"{os.path.basename(path)}:{number}" for number, line in enumerate(handle, 1)
                          if "\u2013" in line or "\u2014" in line]
            self.assertEqual(dashed, [], "typographic dashes")
        bus = os.path.join(self.tmp, "bus")
        task, result = os.path.join(bus, "task-check.md"), os.path.join(bus, "result-check.md")
        rendered = "\n".join((
            cards.worker_card("check", task, result, "de"),
            cards.reviewer_addendum("task-builder.md", result, "de"),
            cards.conductor_card(bus, os.path.join(bus, "board.md"), "", True, lang="de"),
            cards.handover_addendum(os.path.join(bus, "handover.md"), bus, os.path.join(bus, "board.md"), lang="de"),
            cards.compaction_notice(1, "de"), cards.warn_90_notice(180, 90, lang="de"),
            cards.warn_75_notice(150, 75, lang="de"), cards.conductor_handover_notice(160, 80, bus, lang="de"),
            cards.worker_rotation_notice(150, 75, result, "de")))
        self.assertIn("[REVIEW-MODUS]", rendered)
        self.assertNotIn("\u2013", rendered)
        self.assertNotIn("\u2014", rendered)


class LanguageTest(IsolatedCase):
    def test_board_watch_hint_keeps_event_advice_in_both_languages(self):
        from ah01 import core, i18n
        for lang, counts in (("en", ("4 open board", "2 worker slot")), ("de", ("4 offene Punkte", "2 freien Worker-Plätzen"))):
            i18n.set_language(lang)
            for outcome, kinds in (("timeout", set()), ("event", set()), ("event", {"context"}), ("event", {"question"})):
                with self.subTest(lang=lang, outcome=outcome, kinds=kinds):
                    base = core.watch_hint("ah01", outcome, kinds)
                    hint = core.watch_hint("ah01", outcome, kinds, free_slots=2, parked_count=4)
                    self.assertTrue(hint.startswith(base))
                    action = ("sofort parallel", "Nie hinter laufende Worker") if lang == "de" else (
                        "in parallel now", "Never queue them behind a running worker")
                    for part in (*counts, *action, "git worktree", "$WORK_DIR"):
                        self.assertIn(part, hint)
                    self.assertEqual(core.watch_hint("ah01", outcome, kinds, 0, 4), base)
                    self.assertEqual(core.watch_hint("ah01", outcome, kinds, 2, 0), base)
            for kinds in ({"rate_limit"}, {"question", "rate_limit"}):
                self.assertEqual(core.watch_hint("ah01", "event", kinds, 2, 4), core.watch_hint("ah01", "event", kinds))

    def test_board_counts_in_conductor_header(self):
        from ah01 import cards, config, protocol
        board = os.path.join(self.tmp, "board.md")
        cfg = config.Config(path="", max_workers_in_window=4)
        for lang, suffix in (("en", "parked"), ("de", "geparkt")):
            with self.subTest(lang=lang):
                self.write(board, "- Active ⟳\n- [?] Ask\n")
                def card(get_ready=False):
                    return cards.conductor_card(self.tmp, board, "quota", True, get_ready=get_ready, cfg=cfg, lang=lang)
                header = f"[AH01 | Bus: {self.tmp} | Board: board.md | Quota: quota]"
                self.assertEqual(card().splitlines()[0], header)
                for active in (0, 1):
                    self.write(board, "- First\n- [ ] Second\n" + "- Active ⟳\n" * active)
                    expected = f"board.md ({active}/4 ⟳, 2 {suffix})"
                    self.assertEqual(card().splitlines()[0], header.replace("board.md", expected))
                with mock.patch.object(protocol, "board_counts") as scan:
                    self.assertEqual(card(get_ready=True).splitlines()[0], header)
                    scan.assert_not_called()

    def test_conductor_dispatch_review_and_target_rules_in_both_languages(self):
        from ah01 import cards
        for lang, dispatch, delivery in (
                ("de", ("sofort parallel im eigenen Pane", "dateifremde Mini-Aufträge", "Nie hinter laufende Worker"),
                 ("1 schneller Worker", "Änderung, Build, vereinbartes Deploy", "SELBST-CHECK: am Ziel", "Staging",
                  "Cross-Model", "STATUS: ABGENOMMEN", "Nach dem Umschalten am vereinbarten Ziel prüfen",
                  "erst dann live melden und URL nennen")),
                ("en", ("in parallel now, one pane each", "small new requests touching other files",
                        "Never queue them behind a running worker"),
                 ("1 fast worker edits, builds, deploys as agreed", "SELF-CHECK: on target", "staging",
                  "cross-model", "STATUS: APPROVED", "After cutover verify the agreed target",
                  "before reporting live status or URL"))):
            with self.subTest(lang=lang):
                card = cards.conductor_card(self.tmp, "", "", True, lang=lang)
                for part in (*dispatch, *delivery, "git worktree", "$WORK_DIR", "localhost", "--watch"):
                    self.assertIn(part, card)

    def test_conductor_card_puts_templates_and_direction_before_the_fan_out(self):
        from ah01 import cards
        for lang, gate, dispatch in (
                ("en", ("First capture the user's templates in full", "never guess from file heads",
                        "they bind from minute one", "before fanning out on your reading or on variants",
                        "mirror frame and direction briefly + get a go",
                        "never build blindly in parallel on half-read files"),
                 "With free slots"),
                ("de", ("Erst Nutzer-Vorlagen vollständig erfassen", "nie aus Dateiköpfen raten",
                        "sie gelten ab Minute eins", "vor Auslegungs- oder Varianten-Fan-out",
                        "Rahmen und Richtung kurz spiegeln + Go holen",
                        "statt blind parallel auf halb gelesenen Dateien loszubauen"),
                 "Bei freien Plätzen")):
            with self.subTest(lang=lang):
                card = cards.conductor_card(self.tmp, "", "", True, lang=lang)
                rule = [line for line in card.splitlines() if line.startswith("3. ")]
                self.assertEqual(len(rule), 1)
                for phrase in gate:
                    self.assertIn(phrase, rule[0])
                    self.assertLess(rule[0].index(phrase), rule[0].index(dispatch),
                                    "the gate stands before the call to start in parallel")
                self.assertEqual(len(card.splitlines()), 9, "the card stays as compact as before")

    def test_quality_gates_in_cards_in_both_languages(self):
        from ah01 import cards
        bus = self.tmp
        board = os.path.join(bus, "board.md")
        task = os.path.join(bus, "task-builder.md")
        result = os.path.join(bus, "result-builder.md")
        cases = (
            ("en",
             ("decision tree", "DESIGN_AND_CONTENT.md", "1 real reference page", "never mass-build blindly",
              "never silently mix back earlier brainstorming", "pure tech check is never enough", "design_and_copy",
              "inspect real rendered samples yourself"),
             ("Never ship an unseen design, UI or content package live", "tech-only APPROVED", "decisions.md"),
             ("real material is missing", "unrelated industries", "no-tools shortcuts", "QUESTION"),
             ("stay faithful to the approved template", "no blind task box-ticking",
              "even if the task asked for them", "STATUS: REVISION NEEDED")),
            ("de",
             ("Entscheidungsbaum", "DESIGN_AND_CONTENT.de.md", "1 echte Referenzseite", "nie blind durchbauen",
              "älteres Brainstorming nie still hineinmischen", "Technik-Check reicht nicht", "design_and_copy",
              "echte gerenderte Stichproben"),
             ("niemals ein ungesehenes Design-, UI- oder Inhalts-Paket", "Technik-ABGENOMMEN", "decisions.md"),
             ("echtes Material fehlt", "fremden Branchen", "No-Tools-Abkürzungen", "RÜCKFRAGE"),
             ("freigegebenen Vorlage treu", "kein blindes Auftrags-Abhaken",
              "auch wenn er im Auftrag stand", "STATUS: NACHBESSERUNG NÖTIG")),
        )
        for lang, conductor_need, handover_need, worker_need, reviewer_need in cases:
            with self.subTest(lang=lang):
                c_card = cards.conductor_card(bus, board, "ok", True, lang=lang)
                h_card = cards.handover_addendum("handover.md", bus, board, lang=lang)
                w_card = cards.worker_card("builder", task, result, lang=lang)
                r_card = cards.reviewer_addendum("task-builder.md", result, lang=lang)
                for phrase in conductor_need:
                    self.assertIn(phrase, c_card)
                for phrase in handover_need:
                    self.assertIn(phrase, h_card)
                for phrase in worker_need:
                    self.assertIn(phrase, w_card)
                for phrase in reviewer_need:
                    self.assertIn(phrase, r_card)

    def test_gallery_card_and_watch_hint_in_both_languages(self):
        from ah01 import cards, core, gallery, i18n, protocol
        path = os.path.join(self.tmp, "gallery.json")
        header = f"[AH01 | Bus: {self.tmp} | Board: board.md | Quota: ok]"
        def card(lang, ready=False):
            return cards.conductor_card(self.tmp, "board.md", "ok", True, get_ready=ready, lang=lang).splitlines()[0]
        for lang, progress, done, count, notes in (
                ("de", "1 ▲, 0 ▼ (offen)", "Bewertung fertig (1 ▲, 0 ▼)", "13 Bilder", "+1 Notiz"),
                ("en", "1 ▲, 0 ▼ (in progress)", "review done (1 ▲, 0 ▼)", "13 items", "+1 note")):
            i18n.set_language(lang)
            self.assertEqual(card(lang), header)
            gallery.update_manifest(path, {f"/design/{i}.png": "image" for i in range(13)})
            self.assertIn(count, card(lang))
            gallery.set_vote(path, "/design/1.png", "up")
            gallery.set_note(path, "/design/1.png", "Bold")
            self.assertIn(progress, card(lang))
            gallery.complete_review(path)
            for phrase in (done, notes, count):
                self.assertIn(phrase, card(lang))
            with mock.patch.object(protocol, "gallery_review_summary") as scan:
                self.assertEqual(card(lang, ready=True), header)
                scan.assert_not_called()
            hint = core.watch_hint("ah01", "event", {"gallery_review"})
            for part in ("Bewertung" if lang == "de" else "Gallery review", "--gallery list --json", "decisions.md", "--watch"):
                self.assertIn(part, hint)
            os.unlink(path)

    def test_gallery_help_and_video_controls_in_both_languages(self):
        from ah01 import gallery, i18n
        for lang, help_word, control in (("en", "Append files", "o to play"), ("de", "Dateien oder Ordner", "o zum Abspielen")):
            i18n.set_language(lang)
            self.assertIn(help_word, gallery.usage())
            self.assertIn(control, i18n.t("Video · o to play"))

    def test_handover_cards_carry_decisions_in_both_languages(self):
        from ah01 import cards
        bus = self.tmp
        board = os.path.join(bus, "board.md")
        for lang, no_copy, on_demand in (("en", "Do not copy", "only when needed"),
                                          ("de", "Kopiere weder", "nur bei konkretem Bedarf")):
            with self.subTest(lang=lang):
                card = cards.conductor_card(bus, board, "", True, lang=lang)
                notice = cards.conductor_handover_notice(410, 80, bus, lang=lang)
                entry = cards.handover_addendum("handover.md", bus, board, lang=lang)
                for rendered in (card, notice, entry):
                    self.assertIn("decisions.md", rendered)
                    self.assertIn("brief.md", rendered)
                self.assertIn(no_copy, notice)
                if lang == "de":
                    precedence = ("Prüfe Dateikonflikte", "Vorrang vor jedem „später mitnehmen“", "sofort parallel")
                else:
                    precedence = ("for file conflicts yourself", "overrides any handover note",
                                  "in parallel as soon as slots are free")
                for phrase in (*precedence, "board.md", "result-*.md", "task-*.md", on_demand, "late_messages",
                               "answered: true", "pending_input", "ready_to_close: true", "--list", "--handover-check --json"):
                    self.assertIn(phrase, entry)

    def test_default_is_english(self):
        from ah01 import i18n
        os.environ.pop("AH01_LANG")
        self.assertEqual(i18n.language(), "en")
        self.assertEqual(i18n.t("Skill:"), "Skill:")

    def test_successor_help_describes_settings_and_overrides(self):
        for lang, settings, flags in (
                ("en", "same conductor client, model and effort", "--agent, --model or --effort only for an explicit change"),
                ("de", "Dirigenten-Client, Modell und Denkstufe", "--agent, --model oder --effort nur für einen ausdrücklichen Wechsel")):
            with self.subTest(lang=lang):
                help_text = self.cli("--help", env={"AH01_LANG": lang})
                self.assertEqual(help_text.returncode, 0, help_text.stderr)
                self.assertIn("--agy-window-tokens TOKENS", help_text.stdout)
                section = help_text.stdout.split("\n  --successor ", 1)[1].split("\n  --handover ", 1)[0]
                self.assertIn("$BUS_DIR/handover.md", section)
                self.assertIn(settings, " ".join(section.split()))
                self.assertIn(flags, " ".join(section.split()))

    def test_env_selects_german(self):
        from ah01 import i18n
        os.environ["AH01_LANG"] = "de_DE.UTF-8"
        self.assertEqual(i18n.language(), "de")
        self.assertNotEqual(i18n.t("Fewer than two usable agents: cross-model review needs two."),
                            "Fewer than two usable agents: cross-model review needs two.")

    def test_config_selects_german_and_env_wins(self):
        from ah01 import i18n
        os.environ.pop("AH01_LANG")
        self.write(self.config_file, 'language = "de"\n')
        self.assertEqual(i18n.language(), "de")
        os.environ["AH01_LANG"] = "en"
        self.assertEqual(i18n.language(), "en")

    def test_placeholder_may_be_called_message(self):
        # core.main reports every host error with this text. The placeholder name must not collide
        # with the parameter of t(), or the error ends in a traceback instead of a message.
        from ah01 import i18n
        self.assertEqual(i18n.t("Error: {message}", message="rex is down"), "Error: rex is down")
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(i18n.t("Error: {message}", message="rex is down"), "Fehler: rex is down")

    def test_unknown_message_falls_back_to_english(self):
        from ah01 import i18n
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(i18n.t("not in any catalog {x}", x=1), "not in any catalog 1")


if __name__ == "__main__":
    unittest.main()
