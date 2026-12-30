"""The hook in an isolated environment: cards, deduplication, thresholds, isolation, pane binding."""
import io
import itertools
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import unittest
from unittest import mock

from tests.helpers import IsolatedCase

from ah01 import cards, config, hook, protocol, runs


def context(out):
    """The injected text of a claude/codex answer ('' for an empty answer)."""
    return (out.get("hookSpecificOutput") or {}).get("additionalContext", "")


def message(out):
    """The injected text of an agy answer ('' for an empty answer)."""
    steps = out.get("injectSteps") or []
    return steps[0]["ephemeralMessage"] if steps else ""


class HookCase(IsolatedCase):
    BLOCK = "block:1"

    def setUp(self):
        super().setUp()
        self.bus = os.path.join(self.state, "runs", "20260101-0900-demo-ab12")
        os.makedirs(self.bus)
        os.environ.update(REX_BLOCK=self.BLOCK, REX_WINDOW_ID="window:1", REX_SESSION="session:1",
                          AH01_EXECUTABLE=os.path.join(self.bin, "ah01"))
        self.hook_state = os.path.join(self.state, "hook-state")

    def conductor(self):
        os.environ.update(AH01_CONDUCTOR="1", BUS_DIR=self.bus)

    def worker(self, name="builder", task="# Build it\nROLE: builder\n"):
        os.environ.update(AH01_WORKER=name, BUS_DIR=self.bus)
        os.environ.pop("AH01_CONDUCTOR", None)
        if task is not None:
            self.write(os.path.join(self.bus, f"task-{name}.md"), task)

    def pane_file(self, block=None):
        return os.path.join(self.hook_state, "pane-" + hook.safe_name(block or self.BLOCK) + ".json")

    def read_json(self, path):
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    def ctx(self, role, name, percent, agent="claude", session="s1"):
        entry = runs.ctx_entry(agent, role, name, self.BLOCK, session, used=percent * 2000, limit=200000,
                               source="claude_statusline")
        self.assertTrue(runs.write_ctx(self.bus, runs.ctx_key(role, name, self.BLOCK), entry))

    @staticmethod
    def prompt(text="hello", session="s1", event="UserPromptSubmit", **extra):
        return dict({"hook_event_name": event, "session_id": session, "prompt": text, "cwd": "/work"}, **extra)


class CodexBackgroundTests(HookCase):
    def setUp(self):
        super().setUp()
        self.worker()
        self.rollout = self.write(os.path.join(self.tmp, "rollout.jsonl"), "")
        hook.run_client(self.prompt(transcript_path=self.rollout), "codex")

    def snapshot(self):
        folders = (Path(self.hook_state), Path(runs.ctx_path(self.bus, "builder")).parent)
        return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                for folder in folders for p in folder.iterdir()}

    def assert_ignored(self, payload, client="codex"):
        before = self.snapshot()
        self.assertEqual(hook.run_client(payload, hook.recognize_client(client, payload)), {})
        self.assertEqual(self.snapshot(), before)

    def test_memory_worker_with_default_and_custom_home(self):
        del os.environ["CODEX_HOME"]
        self.assert_ignored(self.prompt(session="memory", cwd=os.path.join(self.home, ".codex", "memories"),
                                        transcript_path=""))
        os.environ["CODEX_HOME"] = os.path.join(self.tmp, "custom")
        self.assert_ignored(self.prompt(session="memory", cwd=os.path.join(os.environ["CODEX_HOME"],
                                                                           "memories", "nested"),
                                        transcript_path="  "))

    def test_shared_registration(self):
        payload = self.prompt(session="memory", cwd=os.path.join(os.environ["CODEX_HOME"], "memories"))
        self.assert_ignored(payload, "claude")
        for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
            with mock.patch.dict(os.environ, {key: "1"}):
                self.assertEqual(hook.recognize_client("claude", payload), "claude")

    def test_interactive_sessions_in_memory_directory_and_its_sibling(self):
        memories = os.path.join(os.environ["CODEX_HOME"], "memories")
        for session, cwd, path in (("interactive", memories, self.rollout),
                                   ("sibling", memories + "-backup", "")):
            out = hook.run_client(self.prompt(session=session, cwd=cwd, transcript_path=path), "codex")
            self.assertIn("[WORKER builder", context(out))
            if path:
                self.assertEqual(self.read_json(self.pane_file())["session_id"], session)

    def test_payload_sources(self):
        source = {"subagent": {"thread_spawn": {}}}
        for key in ("source", "thread_source"):
            for value in (source, json.dumps(source), "subagent", "memory_consolidation"):
                with self.subTest(key=key, value=value):
                    self.assert_ignored(self.prompt(session="child", transcript_path=self.rollout,
                                                    **{key: value}))

    def test_attached_threads_secondary_sources_and_exec(self):
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir(exist_ok=True)
        db = sqlite3.connect(home / "state_5.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE threads (id TEXT, source TEXT, thread_source TEXT, attached_thread_parent_id TEXT)")
        for n, fields in enumerate((("cli", "subagent", None), ("cli", "user", "parent"), ("exec", "user", None))):
            db.execute("INSERT INTO threads VALUES (?,?,?,?)", (str(n), *fields))
            db.commit()
            self.assert_ignored(self.prompt(session=str(n), transcript_path=self.rollout))
        self.assert_ignored(self.prompt(session="child", source="exec", transcript_path=self.rollout))
        self.assert_ignored(self.prompt(session="child", attached_thread_parent_id="p"))

    def test_database_source_and_locked_database(self):
        home = Path(os.environ["CODEX_HOME"])
        home.mkdir(exist_ok=True)
        db = sqlite3.connect(home / "state_5.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE threads (id TEXT, source TEXT)")
        db.execute("INSERT INTO threads VALUES (?, ?)", ("child", '{"subagent":{"thread_spawn":{}}}'))
        db.commit()
        payload = self.prompt(session="child", transcript_path=self.rollout)
        self.assert_ignored(payload)
        db.execute("BEGIN EXCLUSIVE")
        self.assert_ignored(payload)

    def test_empty_transcript_preserves_live_binding_until_next_rollout(self):
        before = self.read_json(self.pane_file())
        hook.pane_binding("codex", "unknown", {})
        self.assertEqual(self.read_json(self.pane_file()), before)
        new_path = self.write(os.path.join(self.tmp, "next.jsonl"), "")
        hook.pane_binding("codex", "next", {"transcript_path": new_path})
        binding = self.read_json(self.pane_file())
        self.assertEqual((binding["session_id"], binding["transcript_path"]), ("next", new_path))


class ClientRoleTests(HookCase):
    def test_solo_turns_mode_switch_and_claude_isolation(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="claude")
        self.assertEqual(hook.resolve_role()["role"], "solo")
        first = context(hook.run_client(self.prompt(event="SessionStart")))
        self.assertIn("[AH01 Solo |", first)
        self.assertIn("AH01_ISOLATED=1", first)
        ready = context(hook.run_client(self.prompt(protocol.SOLO_START_PROMPTS["en"])))
        self.assertEqual(ready, cards.solo_ready())
        self.assertEqual(len(context(hook.run_client(self.prompt())).splitlines()), 2)
        self.ctx("solo", "", 81)
        text = context(hook.run_client(self.prompt()))
        self.assertIn("handover.md", text)
        self.assertNotIn("result-", text)
        self.assertNotIn("--watch", text)
        before = self.read_json(self.pane_file())
        for marker in ({"agent_id": "id"}, {"isSidechain": True},
                       {"transcript_path": "/x/subagents/a.jsonl"}):
            self.assertEqual(hook.run_client(self.prompt(session="child", **marker)), {})
            self.assertEqual(before, self.read_json(self.pane_file()))
        del os.environ["AH01_SOLO"]
        self.conductor()
        self.assertIn("You are the conductor", context(hook.run_client(self.prompt())))

    def test_claude_named_main_agent_gets_card_but_subagent_id_is_isolated(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="claude")
        main = self.prompt(event="SessionStart", agent_type="reviewer")
        self.assertIn("[AH01 Solo |", context(hook.run_client(main, "claude")))
        before = self.read_json(self.pane_file())
        child = self.prompt(event="SessionStart", session="child", agent_id="a1")
        self.assertEqual(hook.run_client(child, "claude"), {})
        self.assertEqual(before, self.read_json(self.pane_file()))


    def test_no_role_returns_nothing_but_binds_the_block(self):
        self.assertEqual(hook.run_client(self.prompt(), "claude"), {})
        binding = self.read_json(self.pane_file())
        self.assertEqual((binding["agent"], binding["session_id"], binding["cwd"]), ("claude", "s1", "/work"))
        self.assertIsInstance(binding["seen"], float)

    def test_no_block_means_no_binding(self):
        del os.environ["REX_BLOCK"]
        self.assertEqual(hook.run_client(self.prompt(), "claude"), {})
        self.assertFalse(os.path.exists(self.hook_state))

    def test_role_without_bus_is_no_role(self):
        os.environ["AH01_CONDUCTOR"] = "1"
        self.assertEqual(hook.run_client(self.prompt(), "claude"), {})

    def test_conductor_card_once_per_session(self):
        self.conductor()
        self.write(runs.runtime_path(self.bus, "quota.json"),
                   json.dumps({"claude": {"weekly_percent": 12.4}, "codex": {"weekly_percent": 40}}))
        first = hook.run_client(self.prompt(), "claude")
        text = context(first)
        self.assertEqual(first["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn(f"[AH01 | Bus: {self.bus} | Board: board.md | Quota: ", text)
        self.assertIn("claude 12% (limit 70)", text)
        self.assertIn("codex 40% (limit 85)", text)
        self.assertIn("You are the conductor.", text)
        self.assertIn("`ah01 --watch`", text)
        self.assertNotIn(protocol.START_PROMPTS["en"], text)
        self.assertEqual(context(hook.run_client(self.prompt("next"), "claude")), cards.language_reminder("en"))
        # a new session in the same block gets its own card
        self.write(os.path.join(self.bus, "board.md"), "- Active ⟳\n- Queued\n")
        next_card = context(hook.run_client(self.prompt(session="s2"), "claude"))
        self.assertIn("You are the conductor.", next_card)
        self.assertIn("Board: board.md (1/6 ⟳, 1 parked)", next_card)

    def test_conductor_card_puts_the_verdict_first_and_asks_for_one_bottom_line(self):
        """The reply layout (plain verdict first, clear to a fresh reader, no unasked internals, technical terms, a bottom
        line that is clear on its own and a single question when needed) appears once on each card. The old crisis rule
        and the counted sentences and paragraphs stay gone."""
        for lang, rule6, gone, bottom_line in (
                ("de", ("6. Nach dem Batch `ah01 --watch`", "klickbare Ziel-URL erst nach Ausrollen und Sichtprüfung", "Vorschlag nur belegt"),
                 ("Lang/Krise", "lang: `", "alle Namen", "nummeriert", "höchstens drei", "höchstens zwei", "Ab drei Sätzen",
                  "statt Wiederholung"), "`Fazit:`, das für sich allein verständlich ist"),
                ("en", ("6. Run `ah01 --watch` after the batch", "clickable target URL only after rollout and visual check",
                        "advice only with evidence"),
                 ("Long/incident", "long: `", "give all names", "numbered", "at most three", "at most two",
                  "From three sentences", "instead of repetition"), "`Bottom line:` that is clear on its own")):
            with self.subTest(lang=lang):
                card = cards.conductor_card(self.bus, "board.md", "q", True, lang=lang)
                turn = cards.conductor_card(self.bus, "board.md", "q", False, lang=lang)
                rule = [line for line in card.splitlines() if line.startswith("6. ")]
                self.assertEqual(len(rule), 1)
                for phrase in rule6:
                    self.assertIn(phrase, rule[0])
                for text in (card, turn):
                    self.assertEqual(text.count(cards.REPLY_SHAPE[lang]), 1)
                    self.assertEqual(text.count(bottom_line), 1)
                    for old in gone + ("Details:", "Kurz gesagt:", "In short:"):
                        self.assertNotIn(old, text)
                if lang == "de":
                    self.assertNotRegex(card + turn, "[—–]")

    def test_get_ready_line_only_for_the_start_prompt(self):
        self.conductor()
        for session, text in (("en", protocol.START_PROMPTS["en"]), ("de", protocol.START_PROMPTS["de"])):
            card = context(hook.run_client(self.prompt(text, session=session), "claude"))
            self.assertIn("2 lines only (quota, ready)", card)
        self.assertNotIn("2 lines only", context(hook.run_client(self.prompt("plain", session="other"), "claude")))

    def test_session_start_event_delivers_the_card(self):
        self.conductor()
        out = hook.run_client({"hook_event_name": "SessionStart", "session_id": "s1"}, "claude")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("You are the conductor.", context(out))
        self.assertEqual(context(hook.run_client(self.prompt("Build feature X"), "claude")), cards.language_reminder("en"))
        self.assertEqual(context(hook.run_client(self.prompt(protocol.START_PROMPTS["en"]), "claude")), cards.language_reminder("en"))

    def test_start_prompt_after_session_start_delivers_only_the_rule_once(self):
        self.conductor()
        for lang, rule in (("de", "Handbuch lesen, dann nur 2 Zeilen (Quota, bereit); "
                                  "noch kein Steckbrief/Projekt-Scan, keine anderen Läufe."),
                           ("en", "read the handbook, then 2 lines only (quota, ready); "
                                  "no brief/project scan, no other runs yet.")):
            with self.subTest(lang=lang):
                os.environ["AH01_LANG"] = lang
                prompt = protocol.START_PROMPTS[lang]
                start = hook.run_client(self.prompt("", session=lang, event="SessionStart"), "claude")
                self.assertIn("[AH01 | Bus:", context(start))
                self.assertNotIn(prompt, context(start))
                submit = self.prompt(prompt, session=lang)
                out = hook.run_client(submit, "claude")
                self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
                self.assertEqual(context(out), f"{prompt}: {rule}")
                self.assertEqual(context(hook.run_client(submit, "claude")), cards.language_reminder(lang))

    def test_language_on_full_card_and_followup(self):
        self.conductor()
        for lang, rule, reminder in (
                ("de", "Antworte immer Deutsch.",
                 f"[AH01 | Sprache: Antworte dem Nutzer auf Deutsch. {cards.REPLY_SHAPE['de']} "
                 f"{cards.TARGET_CHECK['de']} {cards.STAY_ON_TASK_TURN['de']} {cards.DELEGATE_TURN['de']} "
                 f"{cards.OWN_TOOLS_TURN['de']} {cards.VENDOR_TURN['de']} {cards.CONTEXT_TURN['de']}]"),
                ("en", "Always reply in English.",
                 f"[AH01 | Language: Reply to the user in English. {cards.REPLY_SHAPE['en']} "
                 f"{cards.TARGET_CHECK['en']} {cards.STAY_ON_TASK_TURN['en']} {cards.DELEGATE_TURN['en']} "
                 f"{cards.OWN_TOOLS_TURN['en']} {cards.VENDOR_TURN['en']} {cards.CONTEXT_TURN['en']}]")):
            os.environ["AH01_LANG"] = lang
            for client in ("claude", "codex"):
                with self.subTest(lang=lang, client=client):
                    start = context(hook.run_client(self.prompt(session=lang, event="SessionStart"), client))
                    self.assertIn(rule, start)
                    self.assertNotIn(reminder, start)
                    self.assertEqual(context(hook.run_client(self.prompt(session=lang), client)), reminder)

    def test_german_card(self):
        self.conductor()
        os.environ["AH01_LANG"] = "de"
        text = context(hook.run_client(self.prompt(protocol.START_PROMPTS["de"]), "claude"))
        self.assertIn("Du bist der Dirigent.", text)
        self.assertIn("nur 2 Zeilen", text)

    def test_worker_card_names_task_and_report(self):
        self.worker()
        text = context(hook.run_client(self.prompt(), "codex"))
        self.assertIn(f"[WORKER builder | Task: {self.bus}{os.sep}task-builder.md | Report: {self.bus}{os.sep}result-builder.md]",
                      text)
        self.assertIn("write the report and pane replies in English", text)
        self.assertNotIn("[REVIEW MODE]", text)
        self.assertEqual(hook.run_client(self.prompt("again"), "codex"), {})

    def test_worker_card_forbids_stopping_the_host_rex_server(self):
        from ah01 import cards
        task, result = os.path.join(self.bus, "task-builder.md"), os.path.join(self.bus, "result-builder.md")
        for lang, needs in (("en", ("Host safety", "`rex server stop`", "`rex server restart`", "`ah01 --park`",
                                    "own verified demo PID", "never via `rex server stop`")),
                            ("de", ("Host-Schutz", "`rex server stop`", "`rex server restart`", "`ah01 --park`",
                                    "eigene geprüfte Demo-PID", "nie über `rex server stop`"))):
            card = cards.worker_card("builder", task, result, lang)
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, card)

    def test_worker_card_keeps_workers_out_of_preview_and_gallery(self):
        """The gallery ban is a code lock now (gallery.require_conductor_for_gallery): the card keeps one short
        image rule (own tool, paths in the report, no unasked viewer) and no longer repeats the --show ban."""
        task, result = os.path.join(self.bus, "task-builder.md"), os.path.join(self.bus, "result-builder.md")
        for lang, needs in (("en", ("5. Images:", "own image/read tool", "paths in the report",
                                    "the conductor fills the gallery", "`open`/`xdg-open` only when the user explicitly asks",
                                    "6. Report:")),
                            ("de", ("5. Bilder:", "eigenen Bild-/Lese-Werkzeug", "Pfade im Bericht",
                                    "die Galerie befüllt der Dirigent", "`open`/`xdg-open` nur auf ausdrücklichen Wunsch des Nutzers",
                                    "6. Bericht:"))):
            card = cards.worker_card("builder", task, result, lang)
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, card)
            self.assertNotIn("--show", card)
            if lang == "de":
                self.assertNotRegex(card, "[—–]")

    def test_conductor_card_requires_evidence_before_claims_and_recommendations(self):
        for lang, bottom, rule_needs in (
                ("en", "advice only with evidence",
                 ("QUESTION only on open choice, missing input, risk", "never guess", "never guess",
                  "web/docs ≠ real state",
                  "\"unused\"/\"dead\"/\"safe\" only with measured evidence",
                  "never generalize partial measurements", "name gaps",
                  "block/delete only with usage evidence", "never guess, not even once refuted")),
                ("de", "Vorschlag nur belegt",
                 ("RÜCKFRAGE nur bei offener Wahl, Fehlendem, Risiko", "nie raten", "nie raten",
                  "Web/Doku ≠ Ist",
                  "„ungenutzt/tot/sicher“ nur mit Messbeleg",
                  "Teil-Messung nie verallgemeinern", "Lücken nennen",
                  "Sperren/Löschen nur mit Nutzungsbeleg", "nie raten, auch nach Widerlegung"))):
            card = cards.conductor_card(self.bus, "board.md", "q", True, lang=lang)
            lines = card.split("\n")
            rule = [line for line in lines if line.startswith("2. ")]
            with self.subTest(lang=lang):
                self.assertEqual(len(rule), 1)
                self.assertIn(bottom, [line for line in lines if line.startswith("6. ")][0])
                self.assertNotIn("with a recommendation)", card)
                self.assertNotIn("mit Vorschlag)", card)
                for phrase in rule_needs:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, rule[0])
                if lang == "de":
                    self.assertNotRegex(card, "[—–]")

    def test_worker_card_requires_evidence_before_claims(self):
        task, result = os.path.join(self.bus, "task-builder.md"), os.path.join(self.bus, "result-builder.md")
        for lang, needs, before in (
                ("en", ("Never claim something is \"unused\", \"dead\" or \"safe\" without real measured evidence",
                        "never over-generalize partial measurements", "state measurement gaps openly"),
                 "Put QUESTION at the top"),
                ("de", ("Behaupte niemals ungeprüft, etwas sei „ungenutzt“, „tot“ oder „sicher“",
                        "verallgemeinere keine Teil-Messungen", "nenne Messlücken offen"),
                 "RÜCKFRAGE oben in den Bericht")):
            card = cards.worker_card("builder", task, result, lang)
            rule = [line for line in card.split("\n") if line.startswith("1. ")]
            with self.subTest(lang=lang):
                self.assertEqual(len(rule), 1)
                for phrase in needs:
                    with self.subTest(lang=lang, phrase=phrase):
                        self.assertIn(phrase, rule[0])
                self.assertLess(rule[0].index(needs[0]), rule[0].index(before))
                if lang == "de":
                    self.assertNotRegex(card, "[—–]")

    def test_conductor_card_forbids_unasked_external_viewers(self):
        for lang, needs, turn_needs in (
                ("en", ("Images only `ah01 --show`", "`open`/`xdg-open` only when asked"),
                 ("images via `ah01 --show`", "`open` only when asked")),
                ("de", ("Bilder nur `ah01 --show`", "`open`/`xdg-open` nur auf Zuruf"),
                 ("Bilder per `ah01 --show`", "`open` nur auf Zuruf"))):
            card = cards.conductor_card(self.bus, "board.md", "q", True, lang=lang)
            turn = cards.conductor_card(self.bus, "board.md", "q", False, lang=lang)
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, card)
            for phrase in turn_needs:
                with self.subTest(lang=lang, phrase=phrase, card="turn"):
                    self.assertIn(phrase, turn)
            if lang == "de":
                self.assertNotRegex(card + turn, "[—–]")

    def test_conductor_cards_keep_the_own_launcher_in_the_gallery_command(self):
        """Review of 978a59a: the turn card lost the launcher in front of `--show`. The hook takes the short
        name of AH01_EXECUTABLE, a direct call keeps whatever launcher it is given, also a full path."""
        custom = os.path.join(self.bin, "ah01-test")
        os.environ["AH01_EXECUTABLE"] = custom
        info = dict(bus_dir=self.bus, board_file=os.path.join(self.bus, "board.md"))
        for lang in ("en", "de"):
            os.environ["AH01_LANG"] = lang
            for first in (True, False):
                with self.subTest(lang=lang, first=first):
                    self.assertIn("`ah01-test --show`", hook.conductor_card(info, first, False))
            with self.subTest(lang=lang, call="direct"):
                turn = cards.conductor_turn_card(self.bus, info["board_file"], "q", launcher=custom,
                                                 cfg=config.Config(path=""), lang=lang)
                self.assertIn(f"`{custom} --show`", turn.splitlines()[1])

    def test_worker_without_task_file_gets_no_card_until_it_exists(self):
        self.worker(task=None)
        self.assertEqual(hook.run_client(self.prompt(), "claude"), {})
        self.write(os.path.join(self.bus, "task-builder.md"), "ROLE: builder\n")
        self.assertIn("[WORKER builder", context(hook.run_client(self.prompt("go"), "claude")))

    def test_reviewer_gets_the_review_addendum(self):
        cases = (("check", "# Review\nROLE: reviewer\nAgainst task-builder.md\n", "task-builder.md"),
                 ("pruefer", "# Review\n**ROLLE:** reviewer\n", "task-<builder>.md or handover.md"),
                 ("api-reviewer", "# Review without a role line\n", "task-<builder>.md or handover.md"))
        for session, (name, task, hint) in enumerate(cases):
            self.worker(name, task)
            text = context(hook.run_client(self.prompt(session=f"r{session}"), "claude"))
            self.assertIn("[REVIEW MODE]", text, name)
            self.assertIn(f"against the user's verbatim task, brief.md, {hint} and decisions.md", text, name)
            self.assertIn("line 1 reads exactly STATUS: APPROVED or STATUS: REVISION NEEDED,", text, name)

    def test_review_addendum_keeps_the_review_on_what_the_change_touches(self):
        from ah01 import cards
        for lang, mode, rule in (
                ("en", "[REVIEW MODE]", "check the areas the change really touches, without repeating untouched, "
                                        "already approved suites by reflex."),
                ("de", "[REVIEW-MODUS]", "prüfe die tatsächlich berührten Bereiche, ohne unberührte, bereits "
                                         "abgenommene Alt-Suiten aus Reflex zu wiederholen.")):
            os.environ["AH01_LANG"] = lang
            self.worker("check", "# Review\nROLE: reviewer\nAgainst task-builder.md\n")
            text = context(hook.run_client(self.prompt(session=f"scope-{lang}"), "claude"))
            addendum = text[text.index(mode):]
            self.assertIn(rule, addendum, lang)
            self.assertEqual(addendum, cards.reviewer_addendum(
                "task-builder.md", os.path.join(self.bus, "result-check.md"), lang), lang)
            self.assertEqual(len(addendum.splitlines()), 6, "the card stays short")

    def test_worker_material_gate_and_critical_reviewer_addendum(self):
        from ah01 import cards
        for lang, worker_phrases, reviewer_phrases in (
                ("en", ("real material is missing", "unrelated industries", "no-tools shortcuts", "QUESTION"),
                 ("stay faithful to the approved template", "no silently mixing back earlier brainstorming",
                  "no blind task box-ticking", "real user and designer perspective",
                  "even if the task asked for them")),
                ("de", ("echtes Material fehlt", "fremden Branchen", "No-Tools-Abkürzungen", "RÜCKFRAGE"),
                 ("freigegebenen Vorlage treu", "kein stilles Hineinmischen älteren Brainstormings",
                  "kein blindes Auftrags-Abhaken", "Sicht von Nutzer und Gestalter",
                  "auch wenn er im Auftrag stand"))):
            os.environ["AH01_LANG"] = lang
            self.worker("check", "# Review\nROLE: reviewer\nAgainst task-builder.md\n")
            text = context(hook.run_client(self.prompt(session=f"gates-{lang}"), "claude"))
            for phrase in (*worker_phrases, *reviewer_phrases):
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, text)
            self.assertEqual(len(cards.reviewer_addendum(
                "task-builder.md", os.path.join(self.bus, "result-check.md"), lang).splitlines()), 6)

    def test_review_addendum_checks_the_verbatim_user_task_and_never_approves_unchecked(self):
        """A reviewer judges against the user's verbatim task and decisions.md, not only against the builder task
        and the brief; approval needs the user's task met, and after a fix the open findings are checked again."""
        from ah01 import cards
        for lang, needs in (
                ("en", ("against the user's verbatim task, brief.md, task-builder.md and decisions.md",
                        "meet the user's verbatim task (yes/no)", "APPROVED only if the user's verbatim task is met.",
                        "After a fix re-check the open findings on the new state; never approve unchecked.")),
                ("de", ("gegen den wörtlichen Nutzerauftrag, brief.md, task-builder.md und decisions.md",
                        "den wörtlichen Nutzerauftrag (ja/nein)", "ABGENOMMEN nur, wenn der wörtliche Nutzerauftrag erfüllt ist.",
                        "Nach einem Fix die offenen Mängel am neuen Stand erneut prüfen, nie ungeprüft abnehmen."))):
            addendum = cards.reviewer_addendum("task-builder.md", os.path.join(self.bus, "result-check.md"), lang)
            self.assertEqual(len(addendum.splitlines()), 6, "the card stays short")
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, addendum)
            self.assertNotIn("(", addendum[addendum.index("3. "):], "no addition the reviewer could copy into line 1")
            if lang == "de":
                self.assertNotRegex(addendum, "[—–]")

    def test_review_addendum_offers_exactly_the_two_first_lines_the_parser_reads(self):
        """The reviewer copies line 1 from the card: both offered lines stand bare, without a condition in brackets,
        and the real status parser reads them as approved and revision. The condition follows in its own sentence."""
        from ah01 import cards
        for lang, lead, join, condition in (
                ("en", "line 1 reads exactly ", " or ", "APPROVED only if the user's verbatim task is met."),
                ("de", "Zeile 1 lautet exakt ", " oder ", "ABGENOMMEN nur, wenn der wörtliche Nutzerauftrag erfüllt ist.")):
            addendum = cards.reviewer_addendum("task-builder.md", os.path.join(self.bus, "result-check.md"), lang)
            report = addendum[addendum.index(lead) + len(lead):]
            offered = report[:report.index(",")].split(join)
            with self.subTest(lang=lang):
                self.assertEqual(offered, [protocol.marker("approved", lang), protocol.marker("revision", lang)])
                self.assertEqual([protocol.parse_status(line) for line in offered], ["approved", "revision"])
                self.assertLess(report.index(","), report.index(condition), "the condition follows the offered lines")

    def test_hook_card_and_inlined_card_of_a_worker_are_the_same_text(self):
        from ah01 import cards
        cases = (("check", "# Review\nROLE: reviewer\nREVIEW PROFILE: code\nAgainst task-builder.md\n"),
                 ("pruefer", "# Review\n**ROLLE:** reviewer\n**PRÜFPROFIL:** web-ui\n"),
                 ("api-reviewer", "# Review without a role line\n"),
                 ("api-auditor", "ROLE: builder\n"), ("builder", "# Build it\nROLE: builder\nREVIEW PROFILE: text\n"))
        for lang in ("en", "de"):
            os.environ["AH01_LANG"] = lang
            for number, (name, task) in enumerate(cases):
                self.worker(name, task)
                from_hook = context(hook.run_client(self.prompt(session=f"{lang}{number}"), "codex"))
                inlined = cards.initial_card("worker", name, self.bus, lang=lang)
                self.assertEqual(from_hook, inlined, (lang, name))
                for key in ("approved", "revision"):
                    self.assertEqual(protocol.marker(key, lang) in inlined,
                                     name in ("check", "pruefer", "api-reviewer"), (lang, name, key))

    def test_worker_card_names_specific_review_profile_from_task_header(self):
        from ah01 import cards
        cases = (
            ("ui", "# Page\nROLLE: builder\nPRÜFPROFIL: web-ui\n", "web-ui"),
            ("core", "# Fix\nROLE: builder\nREVIEW PROFILE: code\n", "code"),
            ("copy", "# Article\n**REVIEW PROFILE:** text\n", "text"),
            ("bold_en", "# Article\n**REVIEW PROFILE**: text\n", "text"),
            ("bold_de", "# Seite\n**PRÜFPROFIL**: web-ui\n", "web-ui"),
            ("app", "# Native\n- **PRÜFPROFIL:** app-build\n", "app-build"),
            ("ops", "# Live\nREVIEW PROFILE: server-live\n", "server-live"),
            ("compound_code", "# Audit\nREVIEW PROFILE: code-audit\n", ""),
            ("compound_web", "# UI v2\nREVIEW PROFILE: web-ui-v2\n", ""),
            ("plain", "# No profile\nROLE: builder\n", ""),
        )
        for idx, (name, task, expected) in enumerate(cases):
            self.worker(name, task)
            task_path = os.path.join(self.bus, f"task-{name}.md")
            self.assertEqual(cards.task_review_profile(task_path), expected, name)
            for lang in ("en", "de"):
                os.environ["AH01_LANG"] = lang
                from_hook = context(hook.run_client(self.prompt(session=f"prof-{lang}-{idx}"), "codex"))
                inlined = cards.initial_card("worker", name, self.bus, lang=lang)
                self.assertEqual(from_hook, inlined, (lang, name))
                profiles_path = cards.review_profiles_file(lang)
                if expected:
                    if lang == "de":
                        self.assertIn(
                            f"3. Prüfprofil ({expected}): Vorspann und Abschnitt „Profil: {expected}“ in {profiles_path}.",
                            from_hook,
                        )
                    else:
                        self.assertIn(
                            f'3. Review profile ({expected}): preamble and section "Profile: {expected}" in {profiles_path}.',
                            from_hook,
                        )
                else:
                    if lang == "de":
                        self.assertIn(f"3. Prüfprofil: Vorspann und passender Abschnitt in {profiles_path}.", from_hook)
                    else:
                        self.assertIn(f"3. Review profile: preamble and matching section in {profiles_path}.", from_hook)

    def german_bus(self):
        """An existing German-language run: only steckbrief.md and offen.md are there."""
        self.write(os.path.join(self.bus, "steckbrief.md"), "# Steckbrief\n")
        self.write(os.path.join(self.bus, "offen.md"), "# Offen\n")
        os.environ["AH01_LANG"] = "de"

    def test_worker_and_reviewer_cards_name_the_brief_that_exists(self):
        self.german_bus()
        self.worker()
        text = context(hook.run_client(self.prompt(), "claude"))
        self.assertIn("schreibe Bericht und Antworten im Pane auf Deutsch", text)
        self.assertIn("der Auftrag, steckbrief.md daneben", text)
        self.assertNotIn("brief.md daneben", text.replace("steckbrief.md", ""))
        self.worker("pruefer", "# Review\n**ROLLE:** reviewer\n")
        text = context(hook.run_client(self.prompt(session="r1"), "codex"))
        self.assertIn("gegen den wörtlichen Nutzerauftrag, steckbrief.md,", text)
        self.assertNotIn(" brief.md", text)

    def test_conductor_and_handover_cards_name_the_files_that_exist(self):
        self.german_bus()
        self.conductor()
        handover = self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        os.environ["AH01_HANDOVER_FILE"] = handover
        text = context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["de"]), "claude"))
        self.assertIn("| Board: offen.md |", text)
        self.assertIn("1. Erst Steckbrief (steckbrief.md)", text)
        self.assertIn("decisions.md (falls vorhanden), steckbrief.md und offen.md", text)
        self.assertNotIn(" brief.md", text)
        self.assertNotIn("(brief.md)", text)
        self.assertNotIn("board.md", text)

    def test_cards_of_a_new_bus_keep_the_primary_names(self):
        from ah01 import cards
        self.assertEqual(cards.brief_name(self.bus), "brief.md")
        self.assertEqual(cards.brief_name(""), "brief.md")
        for lang in ("en", "de"):
            card = cards.initial_card("worker", "scout", self.bus, lang=lang)
            self.assertIn("brief.md", card)
            self.assertNotIn("steckbrief.md", card)
        self.write(os.path.join(self.bus, "steckbrief.md"), "# Steckbrief\n")
        for lang in ("en", "de"):
            self.assertIn("steckbrief.md", cards.initial_card("worker", "scout", self.bus, lang=lang))
            self.assertIn("(steckbrief.md)", cards.initial_card("conductor", "", self.bus, lang=lang))
        self.write(os.path.join(self.bus, "brief.md"), "# Brief\n")
        self.assertEqual(cards.brief_name(self.bus), "brief.md", "the primary name wins when both exist")

    def test_builder_role_line_beats_the_reviewer_suffix(self):
        self.worker("api-reviewer", "ROLE: builder\n")
        self.assertNotIn("[REVIEW MODE]", context(hook.run_client(self.prompt(), "claude")))

    def test_reviewer_hint_from_the_builder_task_next_to_it(self):
        self.write(os.path.join(self.bus, "task-api.md"), "ROLE: builder\n")
        self.worker("api-reviewer", "# Review\n")
        self.assertIn("against the user's verbatim task, brief.md, task-api.md and decisions.md",
                      context(hook.run_client(self.prompt(), "claude")))

    def test_changed_task_sends_the_card_again(self):
        self.worker()
        self.assertTrue(context(hook.run_client(self.prompt(), "claude")))
        self.assertEqual(hook.run_client(self.prompt("two"), "claude"), {})
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build it differently\nROLE: builder\nMore.\n")
        self.assertIn("[WORKER builder", context(hook.run_client(self.prompt("three"), "claude")))

    def test_newer_task_variant_wins(self):
        self.worker()
        newer = self.write(os.path.join(self.bus, "task-builder-fix.md"), "ROLE: builder\n")
        base = os.stat(os.path.join(self.bus, "task-builder.md"))
        os.utime(newer, ns=(base.st_atime_ns, base.st_mtime_ns + 10**9))
        self.assertIn(f"Task: {newer}", context(hook.run_client(self.prompt(), "claude")))

    def test_isolated_session_gets_no_card_and_no_binding(self):
        self.worker()
        os.environ["AH01_ISOLATED"] = "1"
        self.assertEqual(hook.run_client(self.prompt(), "claude"), {})
        self.assertFalse(os.path.exists(self.pane_file()))
        del os.environ["AH01_ISOLATED"]
        self.assertIn("[WORKER builder", context(hook.run_client(self.prompt(), "claude")))

    def test_isolated_session_never_overwrites_the_workers_context_state(self):
        self.worker()
        self.ctx("worker", "builder", 30, session="worker-session")
        os.environ["AH01_ISOLATED"] = "1"
        self.assertEqual(hook.run_client(self.prompt(session="sub-session"), "claude"), {})
        entry = runs.read_ctx(self.bus, "builder")
        self.assertEqual((entry["session_id"], entry["status"]), ("worker-session", "ok"))

    def test_recognize_client(self):
        self.assertEqual(hook.recognize_client("claude", {"transcript_path": "/h/.codex/sessions/r.jsonl"}), "codex")
        self.assertEqual(hook.recognize_client("claude", {"transcript_path": "/h/.claude/projects/x.jsonl"}), "claude")
        self.assertEqual(hook.recognize_client("claude", {}), "claude")
        os.environ["CODEX_THREAD_ID"] = "t1"
        self.assertEqual(hook.recognize_client("claude", {}), "codex")
        self.assertEqual(hook.recognize_client("agy", {}), "agy")


class HandoverTests(HookCase):
    def test_handover_file_from_the_environment_is_announced_once(self):
        self.conductor()
        handover = self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        os.environ["AH01_HANDOVER_FILE"] = handover
        text = context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["en"]), "claude"))
        self.assertIn("You are the conductor.", text)
        self.assertIn(f"[HANDOVER ACTIVE]: Read {handover} now", text)
        self.assertIn("`ah01 --handover-check --json`", text)
        self.assertEqual(context(hook.run_client(self.prompt("next"), "claude")), cards.language_reminder("en"))

    def test_updated_handover_is_announced_to_the_successor_again(self):
        self.conductor()
        handover = self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        os.environ["AH01_HANDOVER_FILE"] = handover
        self.assertIn("[HANDOVER ACTIVE]", context(hook.run_client(self.prompt(), "claude")))
        st = os.stat(handover)
        os.utime(handover, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
        self.assertIn("[HANDOVER ACTIVE]", context(hook.run_client(self.prompt("two"), "claude")))
        self.assertEqual(context(hook.run_client(self.prompt("three"), "claude")), cards.language_reminder("en"))

    def test_launcher_signal_file_is_consumed(self):
        self.conductor()
        handover = self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        signal = self.write(runs.runtime_path(self.bus, "active-handover.txt"), handover + "\n")
        text = context(hook.run_client({"hook_event_name": "SessionStart", "session_id": "s1"}, "claude"))
        self.assertIn(f"[HANDOVER ACTIVE]: Read {handover} now", text)
        self.assertFalse(os.path.exists(signal))
        self.assertNotIn("2 lines only", text)
        self.assertEqual(context(hook.run_client(self.prompt(protocol.START_PROMPTS["en"]), "claude")), cards.language_reminder("en"))

    def test_explicit_handover_prompt_falls_back_to_the_bus_file(self):
        self.conductor()
        text = context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["de"]), "claude"))
        self.assertIn(f"Read {self.bus}{os.sep}handover.md now", text)

    def test_no_handover_without_a_signal(self):
        self.conductor()
        self.write(os.path.join(self.bus, "handover.md"), "# Old handover\n")
        self.assertNotIn("[HANDOVER ACTIVE]", context(hook.run_client(self.prompt(), "claude")))


class OldConductorReminderTests(HookCase):
    """After a handover the successor is reminded in every later turn, in one line, as long as
    previous-conductor.json names an old conductor block that is still open. Never in the handover turn
    itself, never for a worker, a subagent or an isolated session, and gone once the record is cleared."""
    OLD = "block:old"

    def setUp(self):
        super().setUp()
        self.notice = cards.old_conductor_open_notice(self.OLD, "ah01")
        self.handover = self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")

    def previous(self, **extra):
        record = dict({"conductor_block_id": self.OLD, "session_id": "session:1",
                       "handover_file": self.handover, "handover_mtime": time.time()}, **extra)
        runs.write_atomic(runs.runtime_path(self.bus, runs.PREVIOUS_CONDUCTOR_FILE), json.dumps(record))

    def signal(self):
        self.write(runs.runtime_path(self.bus, "active-handover.txt"), self.handover + "\n")

    def successor(self):
        """The caller that may settle the record: the new conductor block of the same Rex session."""
        return {"block_id": self.BLOCK, "session_id": "session:1", "worker": False}

    def test_notice_is_one_clear_line_in_both_languages(self):
        for lang in ("de", "en"):
            notice = cards.old_conductor_open_notice("block:x", "ah01-test", lang)
            self.assertEqual(len(notice.splitlines()), 1)
            for part in ("block:x", "`ah01-test --close block:x`", "ah01-test --handover-check --json",
                         "ready_to_close: true"):
                self.assertIn(part, notice)
            self.assertLessEqual(len(notice), 260)

    def test_claude_team_turn_one_without_and_turn_two_with_the_reminder(self):
        self.conductor()
        self.previous()
        self.signal()
        start = context(hook.run_client({"hook_event_name": "SessionStart", "session_id": "s1"}, "claude"))
        self.assertIn("[HANDOVER ACTIVE]", start)
        self.assertIn("ah01 --close <old_block_id>", start)
        self.assertNotIn(self.notice, start)
        first = context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["en"]), "claude"))
        self.assertNotIn(self.notice, first, "turn one already has the handover card")
        second = context(hook.run_client(self.prompt("next"), "claude"))
        self.assertEqual(second, cards.language_reminder("en") + "\n\n" + self.notice)
        self.assertIn(self.notice, context(hook.run_client(self.prompt("and on"), "claude")))
        self.assertTrue(runs.clear_previous_conductor(self.bus, self.OLD, self.successor()))
        self.assertEqual(context(hook.run_client(self.prompt("closed"), "claude")), cards.language_reminder("en"))

    def test_codex_team_reminder_after_the_handover_prompt(self):
        self.conductor()
        self.previous()
        self.signal()
        first = context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["de"]), "codex"))
        self.assertIn("[HANDOVER ACTIVE]", first)
        self.assertNotIn(self.notice, first)
        self.assertIn(self.notice, context(hook.run_client(self.prompt("next"), "codex")))
        os.unlink(runs.runtime_path(self.bus, runs.PREVIOUS_CONDUCTOR_FILE))
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("then"), "codex")))

    def test_solo_reminder_only_for_its_split_target(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="claude")
        self.previous(source_mode="solo", target_mode="solo", target_block_id=self.BLOCK)
        self.signal()
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt(protocol.HANDOVER_PROMPTS["en"]),
                                                              "claude")))
        self.assertIn(self.notice, context(hook.run_client(self.prompt("next"), "claude")))
        self.previous(source_mode="solo", target_mode="solo", target_block_id="block:someone-else")
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("again"), "claude")))
        self.previous(source_mode="solo", target_mode="solo", target_block_id=self.BLOCK, closed=True)
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("closed"), "claude")))

    def test_legacy_record_without_target_reminds_until_it_is_cleared(self):
        self.conductor()
        self.previous()
        hook.run_client(self.prompt("first"), "claude")
        self.assertIn(self.notice, context(hook.run_client(self.prompt("second"), "claude")))
        self.assertTrue(runs.clear_previous_conductor(self.bus, self.OLD, self.successor()))
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("third"), "claude")))

    def test_record_marked_closed_for_late_messages_no_longer_reminds(self):
        # The old window was closed by hand while late user messages still wait: --watch or --close mark
        # the record closed (closed_at) for --handover-check, and the hook stops naming the window.
        self.conductor()
        self.previous()
        hook.run_client(self.prompt("first"), "claude")
        self.assertIn(self.notice, context(hook.run_client(self.prompt("second"), "claude")))
        self.assertTrue(runs.mark_previous_conductor_closed(self.bus, self.OLD, self.successor()))
        self.assertTrue(runs.read_previous_conductor(self.bus)["closed_at"])
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("third"), "claude")))

    def test_never_for_the_old_block_another_session_workers_subagents_or_isolated_sessions(self):
        self.conductor()
        self.previous(conductor_block_id=self.BLOCK)        # the old conductor itself
        hook.run_client(self.prompt("first"), "claude")
        self.assertNotIn("Old conductor window", context(hook.run_client(self.prompt("second"), "claude")))
        self.previous(session_id="session:other")
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("third"), "claude")))
        self.previous()
        self.assertEqual(context(hook.run_client(self.prompt("sub", agent_id="a1"), "claude")), "")
        self.worker()
        for prompt in ("w1", "w2"):
            self.assertNotIn(self.notice, context(hook.run_client(self.prompt(prompt, session="w"), "claude")))
        os.environ["AH01_ISOLATED"] = "1"
        self.assertNotIn(self.notice, context(hook.run_client(self.prompt("iso", session="iso"), "claude")))
        self.assertEqual(hook.old_conductor_notice({"role": "conductor", "bus_dir": self.bus}), "")

    def test_agy_reminder_on_later_turns_only(self):
        self.conductor()
        self.previous()
        self.signal()

        def call(invocation, steps, text=protocol.HANDOVER_PROMPTS["en"]):
            return message(hook.run_agy({"conversationId": "c1", "rootConversationId": "c1",
                                         "invocationNum": invocation, "initialNumSteps": steps,
                                         "lastUserInput": text}))

        first = call(0, 10)
        self.assertIn("[HANDOVER ACTIVE]", first)
        self.assertNotIn(self.notice, first)
        self.assertNotIn(self.notice, call(1, 11))
        wake = call(0, 20)   # a wake-up turn keeps the handover prompt in lastUserInput
        self.assertIn(self.notice, wake)
        self.assertNotIn(self.notice, call(1, 21), "once per turn, not per model call")
        self.assertTrue(runs.clear_previous_conductor(self.bus, self.OLD, self.successor()))
        self.assertNotIn(self.notice, call(0, 30, "next"))
        os.environ.update(AH01_WORKER="builder")
        os.environ.pop("AH01_CONDUCTOR")
        self.previous()
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build\nROLE: builder\n")
        self.assertNotIn(self.notice, message(hook.run_agy({"conversationId": "w1", "rootConversationId": "w1",
                                                            "invocationNum": 0, "initialNumSteps": 1,
                                                            "lastUserInput": "go"})))


class BusSizeTests(HookCase):
    """A run of several weeks piled up more than a megabyte in the files every successor reads. A conductor or Solo session
    gets one warning per session once they reach a threshold, from the file sizes alone."""
    KB = 1024
    MARK = {"en": "[LARGE BUS:", "de": "[BUS GROSS:"}

    def fill(self, **sizes):
        """Writes brief.md, board.md, decisions.md (or another <name>.md) with exactly this many bytes."""
        for name, size in sizes.items():
            self.write(os.path.join(self.bus, f"{name}.md"), "x" * size)

    def solo(self, agent="claude"):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT=agent)

    def ask(self, text="go", session="s1", client="claude", **extra):
        return context(hook.run_client(self.prompt(text, session=session, **extra), client))

    @staticmethod
    def agy(invocation=0, conv="c1", **extra):
        return message(hook.run_agy(dict({"conversationId": conv, "rootConversationId": conv,
                                          "invocationNum": invocation, "initialNumSteps": 10 + invocation,
                                          "lastUserInput": "go"}, **extra)))

    def test_thresholds(self):
        self.assertEqual((hook.BUS_WARN_TOTAL_BYTES, hook.BUS_WARN_FILE_BYTES), (120 * self.KB, 60 * self.KB))
        info = {"role": "conductor", "bus_dir": self.bus}
        self.assertEqual(hook.bus_size_notice(info, {}), "", "missing files count as 0")
        for sizes, expected in (
                ((60 * self.KB - 1, 0, 0), None),
                ((40 * self.KB, 40 * self.KB, 40 * self.KB - 1), None),
                ((60 * self.KB, 0, 0), (60, "brief.md", 60)),
                ((0, 0, 60 * self.KB), (60, "decisions.md", 60)),
                ((40 * self.KB, 30 * self.KB, 50 * self.KB), (120, "decisions.md", 50)),
                ((16 * self.KB, 40 * self.KB, 73 * self.KB), (129, "decisions.md", 73)),   # a real run, once missed
                ((10 * self.KB, 300 * self.KB, 20 * self.KB), (330, "board.md", 300))):
            self.fill(**dict(zip(("brief", "board", "decisions"), sizes)))
            with self.subTest(sizes=sizes):
                state = {}
                notice = hook.bus_size_notice(info, state)
                self.assertEqual(notice, cards.bus_size_warning("en", *expected) if expected else "")
                self.assertEqual(state, {"bus_size_warned": True} if expected else {})
                self.assertEqual(hook.bus_size_notice(info, {"bus_size_warned": True}), "")

    def test_only_the_three_files_count_and_none_is_read(self):
        self.fill(brief=50 * self.KB, gallery=500 * self.KB, handover=500 * self.KB)
        os.mkdir(os.path.join(self.bus, "board.md"))
        info = {"role": "conductor", "bus_dir": self.bus}
        self.assertEqual(hook.bus_size_notice(info, {}), "")
        self.fill(decisions=70 * self.KB)
        with mock.patch("builtins.open", side_effect=AssertionError("read a file")):
            self.assertEqual(hook.bus_size_notice(info, {}), cards.bus_size_warning("en", 120, "decisions.md", 70))

    def test_a_run_with_german_file_names_is_measured_by_the_file_it_has(self):
        self.write(os.path.join(self.bus, "steckbrief.md"), "x" * 90 * self.KB)
        self.assertIn("steckbrief.md at 90 KB", hook.bus_size_notice({"role": "conductor", "bus_dir": self.bus}, {}))

    def test_a_broken_role_never_raises(self):
        for info in (None, {}, {"role": "conductor"}, {"role": "conductor", "bus_dir": None},
                     {"role": "solo", "bus_dir": "\0"}):
            with self.subTest(info=info):
                self.assertEqual(hook.bus_size_notice(info, {}), "")

    def test_claude_and_codex_warn_once_per_session_in_both_languages(self):
        self.fill(brief=90 * self.KB)
        for client, lang, start in (("claude", "en", self.conductor), ("codex", "de", self.conductor),
                                    ("claude", "de", self.solo), ("codex", "en", self.solo)):
            os.environ["AH01_LANG"] = lang
            start()
            session = f"{client}-{lang}"
            with self.subTest(client=client, lang=lang):
                first = self.ask(session=session, client=client)
                self.assertTrue(first.startswith("[AH01"), "the card stays in front")
                self.assertEqual(first.count(cards.bus_size_warning(lang, 90, "brief.md", 90)), 1)
                for text in ("next", "and on"):
                    self.assertNotIn(self.MARK[lang], self.ask(text, session=session, client=client))
                self.assertIn(self.MARK[lang], self.ask(session=session + "-successor", client=client))

    def test_session_start_delivers_it_and_the_prompt_does_not_repeat_it(self):
        self.conductor()
        self.fill(brief=90 * self.KB)
        self.assertIn(self.MARK["en"], self.ask("", event="SessionStart"))
        self.assertNotIn(self.MARK["en"], self.ask())

    def test_a_running_session_is_warned_when_the_bus_grows(self):
        self.conductor()
        self.fill(brief=1 * self.KB)
        self.assertNotIn(self.MARK["en"], self.ask())
        self.fill(brief=90 * self.KB)
        self.assertEqual(self.ask("next"), cards.language_reminder("en") + "\n\n"
                         + cards.bus_size_warning("en", 90, "brief.md", 90))
        self.assertEqual(self.ask("then"), cards.language_reminder("en"))

    def test_agy_warns_once_per_session_and_independent_of_the_card(self):
        for lang, start in (("en", self.conductor), ("de", lambda: self.solo("agy"))):
            os.environ["AH01_LANG"] = lang
            start()
            conv = f"conv-{lang}"
            with self.subTest(lang=lang):
                self.fill(brief=1 * self.KB)
                self.assertNotIn(self.MARK[lang], self.agy(0, conv))
                self.fill(brief=90 * self.KB)
                self.assertEqual(self.agy(1, conv), cards.bus_size_warning(lang, 90, "brief.md", 90),
                                 "in the middle of a turn, without a card")
                for invocation in (2, 0, 1):
                    self.assertNotIn(self.MARK[lang], self.agy(invocation, conv))
                first = self.agy(0, conv + "-successor")
                self.assertTrue(first.startswith("[AH01"))
                self.assertIn(self.MARK[lang], first)

    def test_it_joins_the_other_notices(self):
        self.conductor()
        self.fill(brief=90 * self.KB)
        self.ctx("conductor", "", 82)
        runs.write_previous_conductor(self.bus, {"conductor_block_id": "block:old", "session_id": "session:1"})
        self.write(self.config_file, '[conductor_models]\nclaude = "claude-opus-9"\n')
        config._cache.clear()
        path = self.write(os.path.join(self.tmp, "claude.jsonl"), json.dumps(
            {"type": "assistant", "message": {"role": "assistant", "model": "claude-sonnet-9", "content": []}}) + "\n")
        text = self.ask(transcript_path=path)
        for part in ("MODEL MISMATCH", "You are the conductor", "AH01 HANDOVER AT ~82%", "block:old", self.MARK["en"]):
            with self.subTest(part=part):
                self.assertIn(part, text)
        self.assertTrue(text.startswith("[MODEL MISMATCH"))

    def test_never_for_workers_subagents_or_isolated_sessions(self):
        self.fill(brief=90 * self.KB, board=90 * self.KB, decisions=90 * self.KB)
        self.conductor()
        self.assertEqual(self.ask(agent_id="a1"), "")
        self.assertNotIn(self.MARK["en"], self.agy(0, "child", rootConversationId="root", parentConversationId="root"))
        with mock.patch.dict(os.environ, AH01_ISOLATED="1"):
            self.assertEqual(hook.bus_size_notice({"role": "conductor", "bus_dir": self.bus}, {}), "")
            self.assertNotIn(self.MARK["en"], self.ask(session="iso"))
            self.assertNotIn(self.MARK["en"], self.agy(0, "iso"))
        self.worker()
        self.assertIn("[WORKER builder", self.ask(session="w"))
        self.assertNotIn(self.MARK["en"], self.ask("next", session="w"))
        self.assertNotIn(self.MARK["en"], self.agy(0, "w"))


class ThresholdTests(HookCase):
    def handover_command(self):
        def argument(path):
            # A bare backslash would disappear in Git Bash.
            value = Path(path).as_posix()
            return f'"{value}"' if sys.platform == "win32" and " " in value else value

        launcher = argument(os.environ["AH01_EXECUTABLE"])
        handover = argument(Path(self.bus) / "handover.md")
        return f"`{launcher} --successor --handover {handover}`"

    def test_solo_claude_and_codex_handover_at_80_once(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus)
        expected = cards.solo_handover_notice(80, launcher_path=os.environ["AH01_EXECUTABLE"])
        for agent in ("claude", "codex"):
            os.environ["AH01_AGENT"] = agent
            for percent, due in ((79, False), (80, True), (81, False)):
                payload = self.prompt(session=agent)
                if agent == "claude":
                    self.ctx("solo", "", percent, session=agent)
                else:
                    info = {"last_token_usage": {"total_tokens": percent * 2000}, "model_context_window": 200000}
                    event = {"type": "event_msg", "payload": {"type": "token_count", "info": info}}
                    payload["transcript_path"] = self.write(os.path.join(self.tmp, "rollout"), json.dumps(event) + "\n")
                text = context(hook.run_client(payload, agent))
                self.assertEqual(expected in text, due, (agent, percent, text))

    def test_conductor_handover_notice_once(self):
        self.conductor()
        self.ctx("conductor", "", 75)
        first = context(hook.run_client(self.prompt(), "claude"))
        self.assertIn("You are the conductor.", first)
        self.assertIn("SYSTEM WARNING", first)
        self.assertNotIn("HANDOVER AT", first)
        self.ctx("conductor", "", 80)
        text = context(hook.run_client(self.prompt("next"), "claude"))
        self.assertIn("[SYSTEM INSTRUCTION (AH01 HANDOVER AT ~80% / 160k TOKENS)]", text)
        self.assertIn(self.handover_command(), text)
        self.assertNotIn("SYSTEM WARNING", text)
        self.assertEqual(context(hook.run_client(self.prompt("next"), "claude")), cards.language_reminder("en"))

    def test_handover_notice_keeps_the_client_in_both_languages(self):
        launcher = os.environ["AH01_EXECUTABLE"]
        command = self.handover_command()
        for lang, settings, restriction in (
                ("en", "same conductor client, model and effort",
                 "Change the client or model only if the user explicitly requests it"),
                ("de", "denselben Dirigenten-Client samt Modell und Denkstufe",
                 "Wechsle Client oder Modell nur auf ausdrücklichen Wunsch des Nutzers")):
            with self.subTest(lang=lang):
                notice = cards.conductor_handover_notice(140, 70, self.bus, launcher, lang)
                self.assertIn(command, notice)
                self.assertNotIn("--agent", notice)
                self.assertNotIn("<agent>", notice)
                self.assertIn(settings, notice)
                self.assertIn(restriction, notice)

    def test_handover_threshold_comes_from_the_config(self):
        self.conductor()
        self.write(self.config_file, "[context]\nhandover_percent = 70\n")
        self.ctx("conductor", "", 69)
        text = context(hook.run_client(self.prompt(), "claude"))
        self.assertIn("You are the conductor.", text)
        self.assertNotIn("HANDOVER AT", text)
        self.ctx("conductor", "", 70)
        text = context(hook.run_client(self.prompt("next"), "claude"))
        self.assertTrue(text.startswith(cards.language_reminder("en") + "\n\n"))
        self.assertIn("AH01 HANDOVER AT ~70%", text)
        self.assertNotIn("SYSTEM WARNING", text)

    def test_notice_is_armed_again_below_the_threshold(self):
        self.conductor()
        self.ctx("conductor", "", 80)
        self.assertIn("HANDOVER AT", context(hook.run_client(self.prompt(), "claude")))
        self.ctx("conductor", "", 20)
        self.assertEqual(context(hook.run_client(self.prompt("after compaction"), "claude")), cards.language_reminder("en"))
        self.ctx("conductor", "", 80)
        self.assertIn("HANDOVER AT ~80%", context(hook.run_client(self.prompt("later"), "claude")))

    def test_worker_rotation_notice(self):
        self.worker()
        self.ctx("worker", "builder", 74)
        self.assertNotIn("WORKER CONTEXT", context(hook.run_client(self.prompt(), "claude")))
        self.ctx("worker", "builder", 75)
        text = context(hook.run_client(self.prompt("next"), "claude"))
        self.assertIn("[WORKER CONTEXT ~75% / 150k TOKENS]", text)
        self.assertIn(f"write {self.bus}{os.sep}result-builder.md in time", text)
        self.write(self.config_file, "[context]\nworker_rotation_percent = 50\n")
        self.worker("second")
        self.ctx("worker", "second", 52, session="s9")
        self.assertIn("WORKER CONTEXT ~52%", context(hook.run_client(self.prompt(session="s9"), "claude")))

    def test_warning_levels(self):
        self.write(self.config_file, "[context]\nhandover_percent = 99\n")
        self.conductor()
        self.ctx("conductor", "", 78)
        self.assertIn('"[Context: ~78% (156k/200k tokens)]"', context(hook.run_client(self.prompt(), "claude")))
        self.assertEqual(context(hook.run_client(self.prompt("same level"), "claude")), cards.language_reminder("en"))
        self.ctx("conductor", "", 93)
        self.assertIn("compaction is imminent", context(hook.run_client(self.prompt("higher"), "claude")))
        self.assertEqual(context(hook.run_client(self.prompt("still high"), "claude")), cards.language_reminder("en"))

    def test_no_notice_at_session_start_or_for_another_session(self):
        self.conductor()
        self.ctx("conductor", "", 80, session="measured")
        out = hook.run_client({"hook_event_name": "SessionStart", "session_id": "measured"}, "claude")
        self.assertNotIn("HANDOVER AT", context(out))
        # a different session in the same block does not inherit the measurement, the entry is rebound
        self.assertNotIn("HANDOVER AT", context(hook.run_client(self.prompt(session="fresh"), "claude")))
        entry = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", self.BLOCK))
        self.assertEqual((entry["session_id"], entry["status"]), ("fresh", "unknown"))

    def test_unknown_state_gives_no_notice(self):
        self.conductor()
        text = context(hook.run_client(self.prompt(), "claude"))
        self.assertNotIn("HANDOVER", text)
        entry = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", self.BLOCK))
        self.assertEqual((entry["agent"], entry["session_id"], entry["status"]), ("claude", "s1", "unknown"))

    def test_codex_measurement_from_the_rollout_file(self):
        try:
            from ah01 import core  # noqa: F401
        except ImportError:
            self.skipTest("core.py is not available")
        self.conductor()
        rollout = self.write(os.path.join(self.home, ".codex", "sessions", "rollout-1.jsonl"), json.dumps({
            "timestamp": "2026-01-01T09:00:00.000Z", "type": "event_msg",
            "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 160000},
                                                         "model_context_window": 200000}}}) + "\n")
        client = hook.recognize_client("claude", {"transcript_path": rollout})
        self.assertEqual(client, "codex")
        text = context(hook.run_client(self.prompt(session="c1", transcript_path=rollout), client))
        self.assertIn("AH01 HANDOVER AT ~80% / 160k TOKENS", text)
        entry = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", self.BLOCK))
        self.assertEqual((entry["agent"], entry["source"], entry["percent_used"]), ("codex", "codex_rollout", 80.0))


class ActivityTests(HookCase):
    """Every real hook call of a conductor or worker in a run is a sign of work; isolated sessions and
    sessions without a role are not."""

    def setUp(self):
        super().setUp()
        runs.write_manifest(self.bus, runs.new_manifest("20260101-0900-demo-ab12", "demo", "demo", None,
                                                        {"block_id": self.BLOCK}, self.tmp, "claude", 1.0))
        self.activity = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)

    def last_sign(self):
        with open(self.activity, encoding="utf-8") as handle:
            return json.load(handle)["last_ts"]

    def test_claude_and_codex_prompts_of_a_role_count(self):
        for client in ("claude", "codex"):
            with self.subTest(client=client):
                if os.path.exists(self.activity):
                    os.unlink(self.activity)
                self.conductor() if client == "claude" else self.worker()
                with mock.patch.object(runs, "write_ctx", return_value=False), \
                        mock.patch.object(runs.time, "time", return_value=5000.0):
                    hook.run_client(self.prompt(session="s-" + client), client)
                self.assertEqual(self.last_sign(), 5000.0)                   # also without a new .ctx entry

    def test_agy_model_calls_of_a_role_count(self):
        self.conductor()
        with mock.patch.object(runs.time, "time", return_value=7000.0):
            hook.run_agy({"conversationId": "c1", "invocationNum": 0, "lastUserInput": "go"})
        self.assertEqual(self.last_sign(), 7000.0)

    def test_no_role_and_isolated_sessions_write_nothing(self):
        hook.run_client(self.prompt(), "claude")                             # no role
        os.environ.update(AH01_ISOLATED="1", AH01_WORKER="builder", BUS_DIR=self.bus)
        hook.run_client(self.prompt(session="iso"), "claude")
        hook.run_agy({"conversationId": "iso", "invocationNum": 0, "lastUserInput": "go"})
        self.assertFalse(os.path.exists(self.activity))

    def test_a_broken_activity_file_never_breaks_the_hook(self):
        self.conductor()
        os.makedirs(os.path.dirname(self.activity), exist_ok=True)
        os.symlink(os.path.join(self.tmp, "elsewhere"), runs.runtime_path(self.bus, runs.ACTIVITY_LOCK))
        self.assertIn("You are the conductor.", context(hook.run_client(self.prompt(), "claude")))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "elsewhere")))


class ModelMismatchTests(HookCase):
    """[conductor_models]: a conductor on another model is warned once per pair; a worker against the
    AH01_MODEL of its start, never against [conductor_models]; never a subagent or an isolated session, and
    nothing is ever changed or blocked."""

    HELIUM = "MODEL MISMATCH WARNING: This conductor is running on gemini-helium-medium instead of the configured "

    def configure(self, models, efforts=""):
        self.write(self.config_file, f"[conductor_models]\n{models}\n[conductor_efforts]\n{efforts}\n")
        config._cache.clear()

    def transcript(self, *models, name="transcript.jsonl"):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "USER_INPUT", "content": "go"}) + "\n")
            for model in models:
                handle.write(json.dumps({"type": "PLANNER_RESPONSE", "model": model, "input_tokens": 1000}) + "\n")
        return path

    def agy(self, path, invocation=0, conv="conv-1", **extra):
        payload = dict({"conversationId": conv, "rootConversationId": conv, "invocationNum": invocation,
                        "initialNumSteps": 10 + invocation, "lastUserInput": "go", "transcriptPath": path}, **extra)
        return message(hook.run_agy(payload))

    def test_incident_warns_once_and_again_after_a_new_switch(self):
        self.configure('agy = "gemini-4-neon-xhigh"')
        self.conductor()
        helium = self.transcript("gemini-4-neon-xhigh", "gemini-helium-medium")
        with open(helium, "rb") as handle:
            before = handle.read()
        first = self.agy(helium)
        self.assertTrue(first.startswith("[" + self.HELIUM + "gemini-4-neon-xhigh."), first)
        self.assertIn('"[Model mismatch: gemini-helium-medium instead of gemini-4-neon-xhigh]"', first)
        self.assertIn("ah01 --successor --model gemini-4-neon-xhigh", first)
        self.assertIn("You are the conductor", first, "the card still comes")
        self.assertNotIn(self.HELIUM, self.agy(helium, invocation=1), "no repeat within the turn")
        self.assertNotIn(self.HELIUM, self.agy(helium, invocation=0, initialNumSteps=40), "nor in the next turn")
        with open(helium, "rb") as handle:
            self.assertEqual(handle.read(), before, "the transcript is never touched")
        state = self.read_json(os.path.join(self.hook_state, "agy-conv-1.json"))
        self.assertEqual(state["warned_model_mismatch"], "gemini-helium-medium|gemini-4-neon-xhigh")
        back = self.transcript("gemini-helium-medium", "gemini-4-neon-xhigh")
        self.assertNotIn("MODEL MISMATCH", self.agy(back, invocation=0, initialNumSteps=50))
        self.assertNotIn("warned_model_mismatch", self.read_json(os.path.join(self.hook_state, "agy-conv-1.json")))
        self.assertIn(self.HELIUM, self.agy(self.transcript("gemini-helium-medium"), invocation=0, initialNumSteps=60))

    def test_no_false_alarm_for_family_level_and_case(self):
        self.conductor()
        for models, efforts, running in (
                ('agy = "gemini-4-neon-xhigh"', "", "gemini-4-neon-xhigh"),
                ('agy = "GEMINI-4-NEON-XHIGH"', "", "gemini-4-neon-xhigh"),
                ('agy = "gemini-4-neon"', 'agy = "xhigh"', "gemini-4-neon-xhigh"),
                ('agy = "gemini-4-neon"', 'agy = "ultra"', "gemini-4-neon-xhigh"),
                ('agy = "gemini-4-neon"', "", "gemini-4-neon-high"),
                ('agy = "gemini-4-carbon"', 'agy = "xhigh"', "gemini-4-carbon-high"),
                ('claude = "opus"', "", "gemini-helium-medium")):       # nothing configured for agy
            with self.subTest(models=models, efforts=efforts, running=running):
                self.configure(models, efforts)
                text = self.agy(self.transcript(running), conv=f"c-{hook.safe_name(models + efforts)}")
                self.assertNotIn("MODEL MISMATCH", text)
        self.configure('agy = "gemini-4-neon"', 'agy = "xhigh"')
        text = self.agy(self.transcript("gemini-4-neon-high"), conv="level")
        self.assertIn("running on gemini-4-neon-high instead of the configured gemini-4-neon-xhigh.", text)

    def test_helper_steps_and_variants_of_agy_are_no_mismatch(self):
        self.conductor()
        self.configure('agy = "gemini-4-neon-xhigh"')
        for number, models in enumerate((("gemini-4-neon-xhigh", "gemini-flash-worker-agy"),
                                         ("gemini-helium-medium", "gemini-4-neon-xhigh", "gemini-flash-worker-agy"),
                                         ("gemini-flash-worker-agy",))):
            with self.subTest(models=models):
                self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript(*models), conv=f"helper-{number}"))
        self.configure('agy = "gemini-4-hydrogen-high"')
        self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript("gemini-4-hydrogen-tiered-high"), conv="tiered"))
        # A real other model behind the helper step is reported, with the selectable name.
        text = self.agy(self.transcript("gemini-helium-medium", "gemini-flash-worker-agy"), conv="helium")
        self.assertIn("running on gemini-helium-medium instead of the configured gemini-4-hydrogen-high.", text)

    def test_the_last_model_that_is_no_helper_counts_with_and_without_the_model_cache(self):
        # The case of the review: without models-cache.json the orchestrator was dropped and the search
        # went back to the older gemini-4-neon-high: no warning although the session ran on another model.
        self.conductor()
        self.configure('agy = "gemini-4-neon-high"')
        catalog = runs.runtime_path(self.bus, "models-cache.json")
        for cached in (False, True):
            if cached:
                runs.write_atomic(catalog, json.dumps({"fetched_at": time.time(), "models": [
                    {"slug": slug} for slug in ("gemini-4-neon-high", "gemini-pro-orchestrator-neon")]}))
            for number, (models, running) in enumerate((
                    (("gemini-4-neon-high", "gemini-pro-orchestrator-neon", "gemini-flash-worker-agy"),
                     "gemini-pro-orchestrator-neon"),
                    # An unknown model that is no helper is a difference as it is, never the older one.
                    (("gemini-4-neon-high", "gemini-5-argon-high", "gemini-flash-worker-agy"), "gemini-5-argon-high"),
                    (("gemini-4-neon-xhigh", "gemini-flash-worker-agy", "gemini-3.8-flash-tiered"),
                     "gemini-3.8-flash-tiered"))):
                with self.subTest(cached=cached, models=models):
                    conv = f"orch-{cached}-{number}"
                    text = self.agy(self.transcript(*models), conv=conv)
                    self.assertEqual(text.count("MODEL MISMATCH"), 1, text)
                    self.assertIn(f"running on {running} instead of the configured gemini-4-neon-high.", text)
                    self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript(*models), conv=conv, invocation=1))
                    stored = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", self.BLOCK)) or {}
                    self.assertEqual(stored.get("model"), running)

    def test_never_for_workers_subagents_isolated_sessions_or_without_a_transcript_model(self):
        self.configure('agy = "gemini-4-neon-xhigh"')
        helium = self.transcript("gemini-helium-medium")
        self.worker()
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="worker"))
        self.conductor()
        os.environ.pop("AH01_WORKER", None)
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="child", parentConversationId="conv-1"))
        with mock.patch.dict(os.environ, AH01_ISOLATED="1"):
            self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="isolated"))
        self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript(name="fresh.jsonl"), conv="fresh"))
        self.assertNotIn("MODEL MISMATCH", self.agy(os.path.join(self.tmp, "missing.jsonl"), conv="missing"))
        self.assertIn(self.HELIUM, self.agy(helium, conv="main"))

    def test_solo_and_german(self):
        self.configure('agy = "gemini-4-neon-xhigh"')
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="agy", AH01_LANG="de")
        text = self.agy(self.transcript("gemini-helium-medium"))
        self.assertTrue(text.startswith("[ACHTUNG MODELL-ABWEICHUNG: Diese Solo-Sitzung läuft auf gemini-helium-medium "
                                        "statt auf dem konfigurierten gemini-4-neon-xhigh."), text)
        self.assertIn('"[Modell-Abweichung: gemini-helium-medium statt gemini-4-neon-xhigh]"', text)
        self.assertTrue(cards.model_mismatch_notice("a", "b", lang="de").startswith(
            "[ACHTUNG MODELL-ABWEICHUNG: Dieser Dirigent läuft auf a statt auf dem konfigurierten b."))

    def claude_transcript(self, model, effort=None):
        line = {"type": "assistant", "message": {"role": "assistant", "model": model, "content": []}}
        if effort:
            line["effort"] = effort
        return self.write(os.path.join(self.tmp, ".claude", "projects", "p", "s1.jsonl"), json.dumps(line) + "\n")

    def test_claude_conductor(self):
        self.configure('claude = "claude-opus-5-5"')
        self.conductor()
        path = self.claude_transcript("claude-sonnet-5-5")
        first = context(hook.run_client(self.prompt(transcript_path=path), "claude"))
        self.assertTrue(first.startswith("[MODEL MISMATCH WARNING: This conductor is running on claude-sonnet-5-5 "
                                         "instead of the configured claude-opus-5-5."), first)
        self.assertIn("You are the conductor", first)
        self.assertNotIn("MODEL MISMATCH", context(hook.run_client(self.prompt("next", transcript_path=path), "claude")))
        for models, running in (('claude = "opus"', "claude-opus-5-5"), ('claude = "claude-opus-5-5[1m]"', "claude-opus-5-5"),
                                ('claude = "claude-opus-5-5"', "claude-opus-5-5-20261101")):
            with self.subTest(models=models, running=running):
                self.configure(models)
                path = self.claude_transcript(running)
                self.assertNotIn("MODEL MISMATCH", context(hook.run_client(
                    self.prompt("again", session="s-" + hook.safe_name(models + running), transcript_path=path),
                    "claude")))
        self.configure('claude = "opus"')
        self.worker()
        self.assertNotIn("MODEL MISMATCH", context(hook.run_client(
            self.prompt(session="w1", transcript_path=self.claude_transcript("claude-haiku-5-5")), "claude")))

    def test_codex_conductor(self):
        self.configure('codex = "gpt-6.3-astra"')
        self.conductor()
        rollout = self.write(os.path.join(self.tmp, "rollout.jsonl"), json.dumps(
            {"type": "turn_context", "payload": {"model": "gpt-5-mini", "effort": "low"}}) + "\n")
        text = context(hook.run_client(self.prompt(transcript_path=rollout), "codex"))
        self.assertTrue(text.startswith("[MODEL MISMATCH WARNING: This conductor is running on gpt-5-mini instead "
                                        "of the configured gpt-6.3-astra."), text)

    # -- Workers: AH01_MODEL and AH01_EFFORT of their start ---------------------------------------------

    WORKER = "MODEL MISMATCH WARNING: This worker is running on "

    def worker_ctx(self, name="builder"):
        return runs.read_ctx(self.bus, runs.ctx_key("worker", name, self.BLOCK)) or {}

    def test_agy_worker_incident_warns_once_and_stores_the_running_model(self):
        # web-sky-review: started with --model gemini-4-neon-high --effort medium, which agy starts as
        # gemini-4-neon-medium (agent_flags), and ran on gemini-helium-medium.
        self.configure('agy = "gemini-4-neon-xhigh"')   # [conductor_models] never counts for a worker
        self.worker()
        os.environ.update(AH01_AGENT="agy", AH01_MODEL="gemini-4-neon-high", AH01_EFFORT="medium")
        helium = self.transcript("gemini-4-neon-high", "gemini-flash-worker-agy", "gemini-helium-medium")
        first = self.agy(helium)
        self.assertTrue(first.startswith(
            "[" + self.WORKER + "gemini-helium-medium instead of the requested gemini-4-neon-medium. Report the "
            "mismatch at once at the top of your report (for a review or a demanding task as a QUESTION"), first)
        self.assertIn("\n\n[WORKER builder | Task:", first, "the worker card still comes, after the warning")
        self.assertNotIn("successor", first)
        self.assertEqual(self.worker_ctx()["model"], "gemini-helium-medium")
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, invocation=1), "no repeat within the turn")
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, invocation=0, initialNumSteps=40), "nor in the next")
        state = self.read_json(os.path.join(self.hook_state, "agy-conv-1.json"))
        self.assertEqual(state["warned_model_mismatch"], "gemini-helium-medium|gemini-4-neon-medium")
        back = self.transcript("gemini-helium-medium", "gemini-4-neon-medium", "gemini-flash-worker-agy")
        self.assertNotIn("MODEL MISMATCH", self.agy(back, invocation=0, initialNumSteps=50))
        self.assertNotIn("warned_model_mismatch", self.read_json(os.path.join(self.hook_state, "agy-conv-1.json")))
        self.assertEqual(self.worker_ctx()["model"], "gemini-4-neon-medium", "the helper step is never stored")

    def test_agy_worker_expects_the_model_its_start_really_passed(self):
        # The case of the review: --model gemini-4-neon-high (or -xhigh) with --effort medium starts
        # gemini-4-neon-medium. That run is no difference; gemini-4-neon-high and another family are one,
        # reported exactly once.
        self.worker()
        for model in ("gemini-4-neon-high", "gemini-4-neon-xhigh"):
            os.environ.update(AH01_AGENT="agy", AH01_MODEL=model, AH01_EFFORT="medium")
            for running, warned in (("gemini-4-neon-medium", False), ("gemini-4-neon-high", True),
                                    ("gemini-helium-medium", True)):
                with self.subTest(model=model, running=running):
                    conv = "start-" + hook.safe_name(model + running)
                    text = self.agy(self.transcript(running), conv=conv)
                    self.assertEqual(text.count("MODEL MISMATCH"), 1 if warned else 0, text)
                    if warned:
                        self.assertIn(self.WORKER + f"{running} instead of the requested gemini-4-neon-medium.", text)
                    self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript(running), conv=conv, invocation=1))
                    self.assertEqual(self.worker_ctx()["model"], running)

    def test_agy_worker_without_false_alarm_or_without_a_requested_model(self):
        self.worker()
        os.environ.update(AH01_AGENT="agy")
        for model, effort, running in (("gemini-4-neon-high", "", "gemini-4-neon-high"),
                                       ("GEMINI-4-NEON-HIGH", "medium", "gemini-4-neon-high"),
                                       ("gemini-4-neon", "high", "gemini-4-neon-high"),
                                       ("gemini-4-neon", "", "gemini-4-neon-xhigh"),
                                       ("gemini-4-carbon", "xhigh", "gemini-4-carbon-high"),
                                       ("gemini-4-hydrogen-high", "", "gemini-4-hydrogen-tiered-high"),
                                       ("gemini-4-neon-high", "", "gemini-flash-worker-agy")):
            with self.subTest(model=model, effort=effort, running=running):
                os.environ.update(AH01_MODEL=model, AH01_EFFORT=effort)
                conv = "c-" + hook.safe_name(model + effort + running)
                self.assertNotIn("MODEL MISMATCH", self.agy(self.transcript(running), conv=conv))
        os.environ.update(AH01_MODEL="gemini-4-neon", AH01_EFFORT="xhigh")
        self.assertIn(self.WORKER + "gemini-4-neon-high instead of the requested gemini-4-neon-xhigh.",
                      self.agy(self.transcript("gemini-4-neon-high"), conv="level"))
        helium = self.transcript("gemini-helium-medium")
        os.environ.pop("AH01_MODEL")
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="no-model"))
        self.assertNotIn("model", self.worker_ctx(), "nothing compared, nothing stored")
        os.environ.update(AH01_MODEL="gemini-4-neon-high", AH01_AGENT="claude")
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="other-client"))

    def test_never_for_a_subagent_or_an_isolated_session_of_a_worker(self):
        self.worker()
        os.environ.update(AH01_AGENT="agy", AH01_MODEL="gemini-4-neon-high")
        helium = self.transcript("gemini-helium-medium")
        self.assertIn(self.WORKER, self.agy(helium, conv="main"))
        self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="child", parentConversationId="main"))
        with mock.patch.dict(os.environ, AH01_ISOLATED="1"):
            self.assertNotIn("MODEL MISMATCH", self.agy(helium, conv="isolated"))
            self.assertNotIn("MODEL MISMATCH", context(hook.run_client(
                self.prompt(session="iso", transcript_path=self.claude_transcript("claude-haiku-5-5")), "claude")))
        with mock.patch.dict(os.environ, AH01_AGENT="claude", AH01_MODEL="claude-opus-5-5"):
            self.assertEqual(hook.run_client(dict(self.prompt(session="sub"), agent_id="a1", agent_type="Explore"),
                                             "claude"), {})

    def test_worker_in_german(self):
        self.worker()
        os.environ.update(AH01_AGENT="agy", AH01_MODEL="gemini-4-neon-high", AH01_LANG="de")
        text = self.agy(self.transcript("gemini-helium-medium"))
        self.assertTrue(text.startswith(
            "[ACHTUNG MODELL-ABWEICHUNG: Dieser Worker läuft auf gemini-helium-medium statt auf dem angeforderten "
            "gemini-4-neon-high. Melde die Abweichung sofort ganz oben im Bericht (bei Review oder anspruchsvoller "
            "Aufgabe als RÜCKFRAGE, nicht still abnehmen lassen).]"), text)

    def test_claude_worker(self):
        self.worker()
        os.environ.update(AH01_AGENT="claude", AH01_MODEL="claude-opus-5-5", AH01_EFFORT="high")
        path = self.claude_transcript("claude-sonnet-5-5")
        first = context(hook.run_client(self.prompt(transcript_path=path), "claude"))
        self.assertTrue(first.startswith(
            "[" + self.WORKER + "claude-sonnet-5-5 instead of the requested claude-opus-5-5."), first)
        self.assertIn("\n\n[WORKER builder | Task:", first)
        self.assertEqual(self.worker_ctx()["model"], "claude-sonnet-5-5")
        self.assertNotIn("MODEL MISMATCH", context(hook.run_client(self.prompt("next", transcript_path=path), "claude")))
        path = self.claude_transcript("claude-opus-5-5[1m]")
        self.assertNotIn("MODEL MISMATCH", context(hook.run_client(self.prompt("again", transcript_path=path), "claude")))
        self.assertEqual(self.worker_ctx()["model"], "claude-opus-5-5[1m]")
        self.assertNotIn("warned_model_mismatch", self.read_json(os.path.join(self.hook_state, "claude-s1.json")))

    def test_the_stored_model_names_the_transcript_stamp_it_was_read_at(self):
        # Finding 4: without an ah01 status line the hook alone stores the model; with the stamp of the
        # transcript it read, so --list and --watch see that a later answer (a /model switch) is newer.
        self.worker()
        os.environ.update(AH01_AGENT="claude", AH01_MODEL="opus", AH01_EFFORT="high")
        path = self.claude_transcript("claude-opus-5-5")
        hook.run_client(self.prompt(transcript_path=path), "claude")
        entry = self.worker_ctx()
        st = os.stat(path)
        self.assertEqual((entry["model"], entry["model_mtime_ns"], entry["model_size"]),
                         ("claude-opus-5-5", st.st_mtime_ns, st.st_size))
        self.assertEqual(runs.model_stamp(entry), (st.st_mtime_ns, st.st_size))
        self.assertNotIn("transcript_mtime_ns", entry, "the status line measurement stays its own")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n")
        hook.run_client(self.prompt("next", transcript_path=path), "claude")
        self.assertEqual(self.worker_ctx()["model_size"], os.stat(path).st_size, "the stamp follows the file")
        self.assertIsNone(runs.model_stamp({"model": "x"}))
        self.assertIsNone(runs.model_stamp({"model_mtime_ns": True, "model_size": 3}))
        self.assertEqual(runs.model_stamp({"transcript_mtime_ns": 5, "transcript_size": 6}), (5, 6))

    def test_codex_worker(self):
        self.worker()
        os.environ.update(AH01_AGENT="codex", AH01_MODEL="gpt-6.3-astra")
        rollout = self.write(os.path.join(self.tmp, "rollout.jsonl"), json.dumps(
            {"type": "turn_context", "payload": {"model": "gpt-5-mini", "effort": "low"}}) + "\n")
        text = context(hook.run_client(self.prompt(transcript_path=rollout), "codex"))
        self.assertTrue(text.startswith("[" + self.WORKER + "gpt-5-mini instead of the requested gpt-6.3-astra."),
                        text)
        self.assertEqual(self.worker_ctx()["model"], "gpt-5-mini")


class AgyTests(HookCase):
    def test_solo_agy_handover_at_80_once(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="agy")
        expected = cards.solo_handover_notice(80, launcher_path=os.environ["AH01_EXECUTABLE"])
        for i, tokens in enumerate((400000, 409600, 410000)):
            path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": tokens})
            text = message(hook.run_agy(self.call(invocation=i, transcriptPath=path)))
            self.assertEqual(expected in text, i == 1, text)

    def transcript(self, *steps):
        path = os.path.join(self.tmp, "transcript.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            for step in steps:
                handle.write(json.dumps(step) + "\n")
        return path

    @staticmethod
    def call(conv="conv-1", invocation=0, text="go", **extra):
        return dict({"conversationId": conv, "rootConversationId": conv, "invocationNum": invocation,
                     "initialNumSteps": 10 + invocation, "lastUserInput": text}, **extra)

    USER = {"type": "USER_INPUT", "content": "go"}

    def test_solo_early_native_child_and_isolated_rotation(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="agy")
        self.assertIn("[AH01 Solo", message(hook.run_agy(self.call())))
        before = self.read_json(self.pane_file())
        self.assertEqual(hook.run_agy({"conversationId": "early"}), {})
        self.assertEqual(self.read_json(self.pane_file()), before)
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 470000})
        with mock.patch.dict(os.environ, AH01_ISOLATED="1"):
            text = message(hook.run_agy(self.call(conv="sub", transcriptPath=path)))
            self.assertNotIn("result-", text)
            self.assertNotIn("AH01 Solo", text)
        self.assertEqual(before, self.read_json(self.pane_file()))
        del os.environ["AH01_SOLO"]
        self.conductor()
        self.assertIn("You are the conductor", message(hook.run_agy(self.call(invocation=1))))

    def test_turn_deduplication_with_invocation_num(self):
        self.conductor()
        path = self.transcript(self.USER)
        self.assertIn("You are the conductor.", message(hook.run_agy(self.call(invocation=0, transcriptPath=path))))
        self.assertEqual(hook.run_agy(self.call(invocation=1, transcriptPath=path)), {})
        self.assertEqual(hook.run_agy(self.call(invocation=2, transcriptPath=path)), {})
        again = message(hook.run_agy(self.call(invocation=0, transcriptPath=path)))
        # A normal follow-up turn gets the two line turn card, not the full start card again.
        self.assertEqual(again, cards.conductor_turn_card(self.bus, os.path.join(self.bus, "board.md"),
                                                          cards.quota_line(self.bus), lang="en"))
        self.assertEqual(len(again.splitlines()), 2)
        self.assertTrue(again.startswith(f"[AH01 | Bus: {self.bus} | Board: board.md | Quota: "))
        self.assertIn("You conduct and reply in English.", again)
        self.assertNotIn(cards.language_reminder("en"), again)
        self.assertNotIn("You are the conductor.", again)
        self.assertNotIn("Read it in full.", again)  # a turn card, not the first card of the session

    def test_full_start_card_only_at_start_compaction_handover_and_policy_change(self):
        """agy repeats the card in every turn: the full start card comes with the session start, a
        compaction, a handover and a changed handbook or SYSTEM_AND_OPS guide, otherwise only the two
        line turn card."""
        self.conductor()
        guide = self.write(os.path.join(self.tmp, "SYSTEM_AND_OPS.md"), "# Guide\n")
        full_marks = ("Read it in full.", "SYSTEM_AND_OPS.md", "1. Brief (", "6. Run `ah01 --watch`")

        def turn(number, path, text="go"):
            return message(hook.run_agy(self.call(text=text, invocation=0, transcriptPath=path,
                                                  initialNumSteps=100 + number)))

        def assert_full(card):
            for mark in full_marks:
                self.assertIn(mark, card)

        def assert_turn(card):
            self.assertEqual(len(card.splitlines()), 2, card)
            self.assertTrue(card.startswith(f"[AH01 | Bus: {self.bus} | Board: board.md | Quota: "))
            self.assertIn("Finish tasks instead of over-asking. Review proportionately instead of running a review circus.", card)
            for mark in full_marks:
                self.assertNotIn(mark, card)

        with mock.patch.object(cards, "ops_guide_file", return_value=guide):
            path = self.transcript(self.USER)
            assert_full(turn(1, path))                                  # session start
            assert_turn(turn(2, path))                                  # normal follow-up turns
            assert_turn(turn(3, path))
            compacted = self.transcript(self.USER, {"type": "CHECKPOINT"})
            assert_full(turn(4, compacted))                             # compaction
            assert_turn(turn(5, compacted))
            self.write(guide, "# Guide\nA new rule for servers.\n")
            assert_full(turn(6, compacted))                             # SYSTEM_AND_OPS changed
            assert_turn(turn(7, compacted))
            self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
            handed = turn(8, compacted, protocol.HANDOVER_PROMPTS["en"])
            assert_full(handed)                                         # handover
            self.assertIn("[HANDOVER ACTIVE]", handed)
            assert_turn(turn(9, compacted))

    def test_skill_sig_follows_handbook_and_system_and_ops_guide(self):
        handbook = self.write(os.path.join(self.tmp, "SKILL.md"), "# Handbook\n")
        guide = self.write(os.path.join(self.tmp, "SYSTEM_AND_OPS.md"), "# Guide\n")
        with mock.patch.object(cards, "skill_file", return_value=handbook), \
                mock.patch.object(cards, "ops_guide_file", return_value=guide):
            first = hook.skill_sig()
            self.assertIn(handbook, first)
            self.assertIn(guide, first)
            self.assertEqual(hook.skill_sig(), first)
            self.write(guide, "# Guide\nOne more rule.\n")
            second = hook.skill_sig()
            self.assertNotEqual(second, first)
            self.write(handbook, "# Handbook\nOne more rule.\n")
            self.assertNotEqual(hook.skill_sig(), second)
        for lang in ("en", "de"):       # the real guides exist, so the signature is never empty for them
            os.environ["AH01_LANG"] = lang
            self.assertIn(cards.ops_guide_file(lang), hook.skill_sig())

    def test_first_card_asks_to_read_the_handbook_and_get_ready(self):
        self.conductor()
        text = message(hook.run_agy(self.call(text=protocol.START_PROMPTS["en"], transcriptPath=self.transcript(self.USER))))
        self.assertIn("Read it in full.", text)
        self.assertIn("2 lines only", text)
        later = message(hook.run_agy(self.call(text=protocol.START_PROMPTS["en"], transcriptPath=self.transcript(self.USER))))
        self.assertNotIn("2 lines only", later)

    def test_handover_suppresses_get_ready_in_first_card(self):
        self.conductor()
        os.environ["AH01_HANDOVER_FILE"] = self.write(os.path.join(self.bus, "handover.md"), "# Handover")
        card = message(hook.run_agy(self.call(text=protocol.START_PROMPTS["en"],
                                              transcriptPath=self.transcript(self.USER))))
        self.assertIn("[HANDOVER ACTIVE]", card)
        self.assertNotIn("2 lines only", card)

    def test_turn_key_from_the_transcript_without_invocation_num(self):
        self.conductor()
        payload = {"conversationId": "conv-2", "rootConversationId": "conv-2", "lastUserInput": "go"}
        path = self.transcript(self.USER)
        self.assertTrue(message(hook.run_agy(dict(payload, transcriptPath=path))))
        self.assertEqual(hook.run_agy(dict(payload, transcriptPath=path)), {})
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 1000}, self.USER)
        self.assertTrue(message(hook.run_agy(dict(payload, transcriptPath=path))))

    def test_handover_notice_and_context_state_from_the_transcript(self):
        self.conductor()
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 379600,
                                           "cache_read_tokens": 30000, "tool_calls": [{"name": "x"}]})
        text = message(hook.run_agy(self.call(transcriptPath=path)))
        self.assertIn("You are the conductor.", text)
        self.assertIn("[SYSTEM INSTRUCTION (AH01 HANDOVER AT ~80% / 410k TOKENS)]", text)
        self.assertIn("SYSTEM WARNING", text)
        entry = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", self.BLOCK))
        self.assertEqual((entry["agent"], entry["source"], entry["used"], entry["limit"], entry["percent_used"]),
                         ("agy", "agy_transcript", 409600, 512000, 80.0))
        self.assertEqual(hook.run_agy(self.call(invocation=1, transcriptPath=path)), {})

    def test_agy_window_and_threshold_come_from_the_config(self):
        self.write(self.config_file, "[context]\nhandover_percent = 50\nagy_window_tokens = 400000\n")
        self.conductor()
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 180000})
        self.assertNotIn("HANDOVER AT", message(hook.run_agy(self.call(transcriptPath=path))))
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 210000})
        self.assertIn("AH01 HANDOVER AT ~52% / 210k TOKENS", message(hook.run_agy(self.call(transcriptPath=path))))

    def test_compaction_notice_and_rearming(self):
        self.conductor()
        high = {"type": "PLANNER_RESPONSE", "input_tokens": 475000}
        text = message(hook.run_agy(self.call(transcriptPath=self.transcript(self.USER, high))))
        self.assertIn("HANDOVER AT ~93%", text)
        self.assertIn("compaction is imminent", text)
        compacted = self.transcript(self.USER, high, {"type": "CHECKPOINT"})
        text = message(hook.run_agy(self.call(invocation=1, transcriptPath=compacted)))
        self.assertIn("compaction #1", text)
        self.assertIn("Read it in full.", text)  # the card comes again after a compaction
        self.assertEqual(hook.run_agy(self.call(invocation=2, transcriptPath=compacted)), {})
        refilled = self.transcript(self.USER, high, {"type": "CHECKPOINT"},
                                   {"type": "PLANNER_RESPONSE", "input_tokens": 420000})
        text = message(hook.run_agy(self.call(invocation=3, transcriptPath=refilled)))
        self.assertIn("HANDOVER AT ~82%", text)
        self.assertIn('"[Context: ~82% (420k/512k tokens)]"', text)

    def test_worker_card_and_rotation_notice(self):
        self.worker()
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 384000})
        text = message(hook.run_agy(self.call(transcriptPath=path)))
        self.assertIn("[WORKER builder | Task:", text)
        self.assertIn("[WORKER CONTEXT ~75% / 384k TOKENS]", text)

    def test_session_without_role_gets_only_warnings_and_binds_the_block(self):
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 409600})
        text = message(hook.run_agy(self.call(transcriptPath=path)))
        self.assertIn('"[Context: ~80% (410k/512k tokens)]"', text)
        self.assertNotIn("conductor", text)
        self.assertNotIn("HANDOVER", text)
        binding = self.read_json(self.pane_file())
        self.assertEqual((binding["agent"], binding["session_id"]), ("agy", "conv-1"))

    def test_native_subagent_gets_no_card_and_keeps_the_binding(self):
        self.conductor()
        path = self.transcript(self.USER)
        self.assertTrue(message(hook.run_agy(self.call(transcriptPath=path))))
        sub = {"conversationId": "sub-1", "rootConversationId": "conv-1", "parentConversationId": "conv-1",
               "invocationNum": 0, "lastUserInput": ""}
        self.assertEqual(hook.run_agy(sub), {})
        self.assertEqual(hook.run_agy(dict(sub, invocationNum=1, parentConversationId="", rootConversationId="")), {})
        binding = self.read_json(self.pane_file())
        self.assertEqual(binding["session_id"], "conv-1")
        self.assertIn("subagent_seen", binding)

    def test_subagent_recognised_by_its_first_transcript_step(self):
        self.conductor()
        path = self.transcript({"type": "SYSTEM_MESSAGE", "content": "[Message] sender=conv-1 do this"})
        self.assertEqual(hook.run_agy({"conversationId": "sub-2", "invocationNum": 0, "transcriptPath": path}), {})

    def test_incomplete_start_data_next_to_an_active_main_session(self):
        self.conductor()
        self.assertTrue(message(hook.run_agy(self.call(transcriptPath=self.transcript(self.USER)))))
        missing = os.path.join(self.tmp, "not-yet.jsonl")
        unclear = {"conversationId": "sub-3", "invocationNum": 0, "transcriptPath": missing, "lastUserInput": ""}
        self.assertEqual(hook.run_agy(unclear), {})
        # not sticky: with a transcript that starts with USER_INPUT it is a main session and gets its card
        with open(missing, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(self.USER) + "\n")
        self.assertIn("You are the conductor.", message(hook.run_agy(dict(unclear, invocationNum=1))))
        self.assertEqual(self.read_json(self.pane_file())["session_id"], "sub-3")

    def test_isolated_agy_session_gets_only_warnings_and_rotation(self):
        self.worker()
        os.environ["AH01_ISOLATED"] = "1"
        path = self.transcript(self.USER, {"type": "PLANNER_RESPONSE", "input_tokens": 409600})
        text = message(hook.run_agy(self.call(transcriptPath=path)))
        self.assertIn("[WORKER CONTEXT ~80% / 410k TOKENS]", text)
        self.assertIn(f"{self.bus}{os.sep}result-builder.md", text)
        self.assertIn('"[Context: ~80%', text)
        self.assertNotIn("[WORKER builder", text)
        self.assertFalse(os.path.exists(self.pane_file()))
        self.assertIsNone(runs.read_ctx(self.bus, "builder"))

    def test_probe_log(self):
        self.conductor()
        os.environ["AH01_HOOK_PROBE"] = "1"
        hook.run_agy(self.call(transcriptPath=self.transcript(self.USER)))
        with open(os.path.join(self.hook_state, "probe.log"), encoding="utf-8") as handle:
            line = json.loads(handle.readline())
        self.assertEqual((line["conversationId"], line["role"], line["card"], line["isolated"]),
                         ("conv-1", "conductor", True, False))


class MainTests(HookCase):
    def run_main(self, argv, stdin):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), mock.patch.object(sys, "stdout", out):
            code = hook.main(argv)
        return code, json.loads(out.getvalue())

    def test_main_for_claude_and_agy(self):
        self.conductor()
        code, out = self.run_main(["--client", "claude"], json.dumps(self.prompt()))
        self.assertEqual(code, 0)
        self.assertIn("You are the conductor.", context(out))
        code, out = self.run_main(["--client=agy"], json.dumps({"conversationId": "c", "invocationNum": 0}))
        self.assertEqual(code, 0)
        self.assertIn("You are the conductor.", message(out))

    def test_broken_input_and_internal_errors_end_in_an_empty_answer(self):
        self.conductor()
        self.assertEqual(self.run_main(["--client", "claude"], "not json"), (0, {"hookSpecificOutput": mock.ANY}))
        self.assertEqual(self.run_main(["--client", "claude"], "[1, 2]")[0], 0)
        with mock.patch.object(hook, "run_client", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(["--client", "codex"], json.dumps(self.prompt())), (0, {}))
        with mock.patch.object(hook, "run_agy", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(["--client", "agy"], "{}"), (0, {}))

    def test_cli_entry_if_available(self):
        """`ah01 --hook --client claude` through the real entry point, once cli.py routes it."""
        if not os.path.isfile(os.path.join(os.path.dirname(hook.__file__), "cli.py")):
            self.skipTest("cli.py is not available")
        done = self.cli("--hook", "--client", "claude", stdin=json.dumps(self.prompt()),
                        env={"AH01_CONDUCTOR": "1", "BUS_DIR": self.bus, "REX_BLOCK": self.BLOCK})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("You are the conductor.", context(json.loads(done.stdout)))


if __name__ == "__main__":
    unittest.main()


class DelegateTurnTests(HookCase):
    """The anchors on delegating and on staying on the task through the hook itself: in every follow-up turn of a team
    conductor, whatever the client, and never in Solo, which has no workers, nor in a worker, a subagent or an isolated session."""
    CLIENTS = ("claude", "codex", "agy")
    ANCHORS = (cards.DELEGATE_TURN, cards.STAY_ON_TASK_TURN)

    def turns(self, client, session, **extra):
        """The start of a session and two follow-up turns, as the client gets them."""
        if client == "agy":
            return [message(hook.run_agy(AgyTests.call(conv=session, invocation=0, initialNumSteps=10 + 20 * number)))
                    for number in range(3)]
        return [context(hook.run_client(self.prompt(f"turn {number}", session=session, event=event, **extra), client))
                for number, event in enumerate(("SessionStart", "UserPromptSubmit", "UserPromptSubmit"))]

    def test_every_follow_up_turn_of_a_team_conductor_carries_it_once(self):
        self.conductor()
        for lang, client in itertools.product(("de", "en"), self.CLIENTS):
            os.environ.update(AH01_LANG=lang, AH01_AGENT=client)
            start, *later = self.turns(client, f"team-{client}-{lang}")
            for anchor in self.ANCHORS:
                with self.subTest(lang=lang, client=client, anchor=anchor[lang]):
                    self.assertNotIn(anchor[lang], start, "the start card has the full rules")
                    self.assertEqual([text.count(anchor[lang]) for text in later], [1, 1])
            self.assertIn(cards.STAY_ON_TASK[lang], start)

    def test_solo_never_gets_it(self):
        for lang, client in itertools.product(("de", "en"), self.CLIENTS):
            os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_LANG=lang, AH01_AGENT=client)
            for number, text in enumerate(self.turns(client, f"solo-{client}-{lang}")):
                with self.subTest(lang=lang, client=client, turn=number):
                    self.assertIn("[AH01 Solo |", text)
                    for rule in (*self.ANCHORS, cards.STAY_ON_TASK):
                        self.assertNotIn(rule[lang], text)

    def test_workers_subagents_and_isolated_sessions_never_get_it(self):
        self.conductor()
        for client, mark in (("claude", {"agent_id": "a1"}), ("codex", {"source": {"subagent": {"thread_spawn": {}}}})):
            texts = self.turns(client, f"sub-{client}", **mark)
            self.assertEqual(texts, ["", "", ""], client)
            with mock.patch.dict(os.environ, AH01_ISOLATED="1"):
                texts += self.turns(client, f"isolated-{client}")
            for anchor in self.ANCHORS:
                self.assertNotIn(anchor["en"], "\n".join(texts), client)
        self.worker()
        for client in self.CLIENTS:
            start, *later = self.turns(client, f"worker-{client}")
            with self.subTest(client=client):
                self.assertIn("[WORKER builder", start)
                for rule in (*self.ANCHORS, cards.STAY_ON_TASK):
                    self.assertNotIn(rule["en"], "\n".join((start, *later)))


class SoloRulesUpdateTests(HookCase):
    """An update of ah01 while a Solo session runs. Solo does not load the handbook, so its delivery signature carries
    the rules of its own start card: after a change the full card comes once, then the short one again."""
    STOP = {"de": "frühe Mülltreffer oder Fehlregionen bedeuten Abbruch statt Wegpatchen",
            "en": "early junk hits or wrong regions mean stop instead of patching around them"}
    CLIENTS = ("claude", "codex", "agy")

    def solo(self, lang, client):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_LANG=lang, AH01_AGENT=client)

    def turn(self, client, session, number):
        """One user turn; number 0 is the start of the session."""
        if client == "agy":
            return message(hook.run_agy(AgyTests.call(conv=session, invocation=0, initialNumSteps=10 + 20 * number)))
        event = "UserPromptSubmit" if number else "SessionStart"
        return context(hook.run_client(self.prompt(f"turn {number}", session=session, event=event), client))

    def assert_full(self, text, lang):
        for rule in (self.STOP[lang], cards.SOLO_VENDOR_CHECK[lang], cards.CONTEXT_LOCK[lang], cards.SOLO_OWN_TOOLS[lang]):
            self.assertEqual(text.count(rule), 1)
        self.assertNotIn(cards.SOLO_VENDOR_TURN[lang], text)

    def assert_short(self, text, lang):
        self.assertEqual(len(text.splitlines()), 2, text)
        self.assertEqual(text.count(cards.SOLO_VENDOR_TURN[lang]), 1)
        self.assertEqual(text.count(cards.SOLO_OWN_TOOLS_TURN[lang]), 1)
        self.assertNotIn(self.STOP[lang], text)

    def test_a_session_from_before_the_update_gets_the_full_card_once(self):
        for lang, client in itertools.product(("de", "en"), self.CLIENTS):
            with self.subTest(lang=lang, client=client):
                self.solo(lang, client)
                session = f"old-{client}-{lang}"
                self.assert_full(self.turn(client, session, 0), lang)
                path = os.path.join(self.hook_state, f"{client}-{session}.json")
                state = self.read_json(path)
                state["skill_sig"] = f"solo|{self.bus}|{lang}|"     # what every version up to 9266bfc stored
                self.write(path, json.dumps(state))
                self.assert_full(self.turn(client, session, 1), lang)
                self.assert_short(self.turn(client, session, 2), lang)
                self.assert_short(self.turn(client, session, 3), lang)

    def test_a_changed_rule_brings_the_full_card_once_and_unchanged_rules_never(self):
        for lang, client in itertools.product(("de", "en"), self.CLIENTS):
            with self.subTest(lang=lang, client=client):
                self.solo(lang, client)
                session = f"new-{client}-{lang}"
                with mock.patch.dict(cards.CONTEXT_LOCK, {lang: "The rule before the update."}):
                    self.assertIn("The rule before the update.", self.turn(client, session, 0))
                    self.assert_short(self.turn(client, session, 1), lang)
                self.assert_full(self.turn(client, session, 2), lang)
                self.assert_short(self.turn(client, session, 3), lang)

    def test_the_signature_ignores_live_state_and_settings(self):
        """Quota, board, wiki and style rule change all the time or have notices of their own: no full card for them."""
        for lang in ("de", "en"):
            with self.subTest(lang=lang):
                self.solo(lang, "claude")
                info = hook.resolve_role()
                before = hook.delivery_sig(info)
                self.assertTrue(before.startswith(f"solo|{self.bus}|{lang}|"))
                self.write(os.path.join(self.bus, "board.md"), "# Board\n- [ ] one\n- [~] two\n")
                self.write(os.path.join(self.bus, "steckbrief.md"), "# Brief\n")
                with mock.patch.object(cards, "quota_line", return_value="claude 99%"), \
                        mock.patch.object(cards, "ste100", return_value=True), \
                        mock.patch.object(config, "memory_vault_path", return_value="/wiki"):
                    self.assertEqual(hook.delivery_sig(info), before)
                for rule in (cards.SOLO_VENDOR_CHECK, cards.SOLO_OWN_TOOLS):
                    with mock.patch.dict(rule, {lang: "Another rule."}):
                        self.assertNotEqual(hook.delivery_sig(info), before)


class Ste100LiveTests(HookCase):
    """asd_ste100 is read at every hook call: switched in config.toml (or by `ah01 --init --asd-ste100`), it
    counts from the next turn on in conductor, Solo and worker sessions, without a restart. Off it was never
    on: nothing changes, not even the session state."""

    RULE = cards.STE100_RULE
    OFF = cards.STE100_OFF

    def switch(self, on):
        self.write(self.config_file, f"asd_ste100 = {'true' if on else 'false'}\n")
        config._cache.clear()

    def claude(self, text, client="claude", event="UserPromptSubmit"):
        return context(hook.run_client(self.prompt(text, event=event), client))

    def test_claude_and_codex_conductor(self):
        for client in ("claude", "codex"):
            for lang in ("en", "de"):
                with self.subTest(client=client, lang=lang):
                    os.environ["AH01_LANG"] = lang
                    self.conductor()
                    session = f"{client}-{lang}"
                    self.switch(True)
                    start = context(hook.run_client(self.prompt("go", session=session, event="SessionStart"), client))
                    self.assertIn("\n" + self.RULE[lang] + "\n", start)
                    turn = context(hook.run_client(self.prompt("next", session=session), client))
                    self.assertIn(cards.language_reminder(lang, cfg=config.load()), turn)
                    self.assertIn(self.RULE[lang], turn)
                    self.switch(False)
                    off = context(hook.run_client(self.prompt("again", session=session), client))
                    self.assertNotIn(self.RULE[lang], off)
                    self.assertIn(self.OFF[lang], off)
                    self.assertIn(cards.language_reminder(lang), off)
                    later = context(hook.run_client(self.prompt("more", session=session), client))
                    self.assertNotIn("ASD-STE100", later, "the off notice comes once")
                    self.switch(True)
                    self.assertIn(self.RULE[lang], context(hook.run_client(self.prompt("on", session=session), client)))

    def test_reply_structure_in_every_regular_followup_turn(self):
        """Team conductors of claude and codex get the full reply layout (REPLY_SHAPE) at the start and in every
        regular follow-up turn, in both languages, with asd_ste100 on and off, exactly once, next to the language
        reminder, the hard check on the visible target and the switchable style rule."""
        for client, lang, ste in itertools.product(("claude", "codex"), ("en", "de"), (True, False)):
            with self.subTest(client=client, lang=lang, ste=ste):
                os.environ["AH01_LANG"] = lang
                self.conductor()
                self.switch(ste)
                session = f"{client}-{lang}-{ste}"
                shape = cards.REPLY_SHAPE[lang]
                start = context(hook.run_client(self.prompt("go", session=session, event="SessionStart"), client))
                self.assertEqual(start.count(shape), 1)
                for text in ("next", "and again"):
                    turn = context(hook.run_client(self.prompt(text, session=session), client))
                    self.assertEqual(turn.count(shape), 1)
                    self.assertIn(cards.language_reminder(lang, cfg=config.load()), turn)
                    self.assertEqual(self.RULE[lang] in turn, ste)
                    self.assertEqual(turn.count(cards.TARGET_CHECK[lang]), 1)
                    for duty in (cards.REPLY_CHOICE[lang].strip(), cards.ONE_PATH[lang]):
                        self.assertIn(duty, turn)
                    if lang == "de":
                        self.assertNotRegex(turn, "[\u2013\u2014]")

    def test_the_standing_rules_reach_every_client_and_turn(self):
        """The vendor rule, the lock on client commands and own access first, through the hook itself: in full at the
        start and in short in every follow-up turn, for claude and codex (reminder), agy (turn card) and Solo, in both
        languages."""
        for lang in ("en", "de"):
            os.environ["AH01_LANG"] = lang
            full = (cards.VENDOR_CHECK[lang], cards.CONTEXT_LOCK[lang], cards.OWN_TOOLS[lang])
            short = (cards.VENDOR_TURN[lang], cards.CONTEXT_TURN[lang], cards.OWN_TOOLS_TURN[lang])
            for client in ("claude", "codex"):
                self.conductor()
                session = f"vendor-{client}-{lang}"
                start = context(hook.run_client(self.prompt("go", session=session, event="SessionStart"), client))
                turns = [context(hook.run_client(self.prompt(text, session=session), client)) for text in ("a", "b")]
                for texts, rules in (([start], full), (turns, short)):
                    for text, rule in itertools.product(texts, rules):
                        with self.subTest(lang=lang, client=client, rule=rule[:40]):
                            self.assertEqual(text.count(rule), 1)
            os.environ["AH01_AGENT"] = "agy"
            conv = f"vendor-{lang}"
            start = message(hook.run_agy(AgyTests.call(conv=conv, invocation=0)))
            turn = message(hook.run_agy(AgyTests.call(conv=conv, invocation=0, initialNumSteps=30)))
            for text, rules in ((start, full), (turn, short)):
                for rule in rules:
                    with self.subTest(lang=lang, client="agy", rule=rule[:40]):
                        self.assertEqual(text.count(rule), 1)
        os.environ.pop("AH01_CONDUCTOR", None)
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="claude")
        for lang in ("en", "de"):
            os.environ["AH01_LANG"] = lang
            session = f"vendor-solo-{lang}"
            start = context(hook.run_client(self.prompt("go", session=session, event="SessionStart"), "claude"))
            turn = context(hook.run_client(self.prompt("next", session=session), "claude"))
            for text, rules in ((start, (cards.SOLO_VENDOR_CHECK[lang], cards.CONTEXT_LOCK[lang], cards.SOLO_OWN_TOOLS[lang])),
                                (turn, (cards.SOLO_VENDOR_TURN[lang], cards.CONTEXT_TURN[lang],
                                        cards.SOLO_OWN_TOOLS_TURN[lang]))):
                for rule in rules:
                    with self.subTest(lang=lang, client="solo", rule=rule[:40]):
                        self.assertEqual(text.count(rule), 1)

    def test_solo_cards_carry_the_options_duty(self):
        """Solo start and Solo turn carry the whole reply layout, with the options-only-on-a-real-choice clause,
        for claude and codex, in both languages, with and without asd_ste100."""
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus)
        for client, lang, ste in itertools.product(("claude", "codex"), ("en", "de"), (True, False)):
            with self.subTest(client=client, lang=lang, ste=ste):
                os.environ.update(AH01_LANG=lang, AH01_AGENT=client)
                self.switch(ste)
                session = f"solo-{client}-{lang}-{ste}"
                start = context(hook.run_client(self.prompt("go", session=session, event="SessionStart"), client))
                turn = context(hook.run_client(self.prompt("next", session=session), client))
                for text in (start, turn):
                    self.assertEqual(text.count(cards.REPLY_SHAPE[lang]), 1)
                    self.assertEqual(text.count(cards.REPLY_CHOICE[lang].strip()), 1)
                    self.assertEqual(self.RULE[lang] in text, ste)

    def test_claude_solo(self):
        os.environ.update(AH01_SOLO="1", BUS_DIR=self.bus, AH01_AGENT="claude")
        self.switch(True)
        self.assertIn(self.RULE["en"], self.claude("go", event="SessionStart"))
        self.assertIn(self.RULE["en"], self.claude("next"))
        self.switch(False)
        off = self.claude("again")
        self.assertIn("[AH01 Solo |", off)
        self.assertNotIn(self.RULE["en"], off)
        self.assertIn(self.OFF["en"], off)
        self.assertNotIn("ASD-STE100", self.claude("more"))

    def test_claude_worker(self):
        self.worker()
        first = self.claude("go")
        self.assertIn("[WORKER builder |", first)
        self.assertNotIn("ASD-STE100", first)
        self.switch(True)
        on = self.claude("next")
        self.assertEqual(on, cards.ste100_notice(True, "worker"), "the short rule once, without the whole card")
        self.assertNotIn("ASD-STE100", self.claude("more"))
        self.switch(False)
        self.assertEqual(self.claude("again"), self.OFF["en"])
        self.assertEqual(self.claude("quiet"), "")
        self.switch(True)
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build it again\nROLE: builder\n")
        card = self.claude("new task")
        self.assertIn("[WORKER builder |", card)
        self.assertEqual(card.count("ASD-STE100"), 1, "the new card carries the rule, no extra notice")
        self.assertTrue(card.endswith(cards.STE100_WORKER_RULE["en"]))

    def test_agy_conductor_and_worker(self):
        self.conductor()
        os.environ["AH01_AGENT"] = "agy"
        self.switch(True)
        self.assertIn(self.RULE["en"], message(hook.run_agy(AgyTests.call(invocation=0))))
        self.assertIn(self.RULE["en"], message(hook.run_agy(AgyTests.call(invocation=0, initialNumSteps=30))))
        self.switch(False)
        off = message(hook.run_agy(AgyTests.call(invocation=0, initialNumSteps=50)))
        self.assertIn("You conduct and reply in English.", off)
        self.assertNotIn(self.RULE["en"], off)
        self.assertIn(self.OFF["en"], off)
        self.assertNotIn("ASD-STE100", message(hook.run_agy(AgyTests.call(invocation=0, initialNumSteps=70))))

        # agy gets the worker card with every turn: it carries the setting of that turn itself.
        self.worker()
        self.assertNotIn("ASD-STE100", message(hook.run_agy(AgyTests.call(conv="w", invocation=0))))
        self.switch(True)
        on = message(hook.run_agy(AgyTests.call(conv="w", invocation=0, initialNumSteps=40)))
        self.assertTrue(on.startswith("[WORKER builder |"), on)
        self.assertTrue(on.endswith(cards.STE100_WORKER_RULE["en"]))
        self.assertEqual(on.count("ASD-STE100"), 1)
        self.assertEqual(message(hook.run_agy(AgyTests.call(conv="w", invocation=1, initialNumSteps=40))), "",
                         "nothing again within the turn")
        self.switch(False)
        off = message(hook.run_agy(AgyTests.call(conv="w", invocation=0, initialNumSteps=60)))
        self.assertTrue(off.startswith(self.OFF["en"] + "\n\n[WORKER builder |"), off)
        self.assertEqual(off.count("ASD-STE100"), 1)

    def test_off_never_touches_the_session_state(self):
        self.worker()
        self.claude("go")
        self.claude("next")
        state = self.read_json(os.path.join(self.hook_state, "claude-s1.json"))
        self.assertNotIn("asd_ste100", state)

    def test_an_isolated_session_never_gets_it(self):
        self.worker()
        os.environ["AH01_ISOLATED"] = "1"
        self.switch(True)
        self.claude("go")
        self.switch(False)
        self.assertNotIn("ASD-STE100", self.claude("next"))
