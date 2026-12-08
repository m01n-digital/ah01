"""Size budget, core rules, command coverage, CLI --help offload and typography checks for ah01."""
import os
import re
import unittest

from ah01 import board, core, gallery, i18n, protocol
from tests.helpers import SRC

SKILLS_DIR = os.path.join(SRC, "ah01", "skills")
MAX_HANDBOOK_BYTES = 8500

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

    def test_handbooks_carry_the_counterweight_in_r3(self):
        """v0.2.13: R3 asks only on an open choice or risk (as the start card), finishes given tasks and stops hard on user confusion."""
        for name, needs in (
                ("SKILL.de.md", ("**R3 Fragen, nie raten, nie zerfragen.**",
                                 "Erteilte Aufträge, selbstverständliche Pflichtteile, eigene Fixes direkt fertigmachen",
                                 "`RÜCKFRAGE`, `[?]` nur bei offener Wahl, Risiko, fehlendem Material, Blockade",
                                 "Unverständnis = harter Stopp: einfach erklären",
                                 "via `--show`/erreichbare URL zeigen", "nie eigenmächtig weiter",
                                 "`sudo`/Login: Go, dann selbst `rex split` (`SYSTEM_AND_OPS.md` 7)")),
                ("SKILL.md", ("**R3 Ask, never guess, never over-ask.**",
                              "Finish given tasks, obvious required parts and your own fixes directly",
                              "`QUESTION`, `[?]` only for an open choice, risk, missing material or a blocked run",
                              "User confused = hard stop: explain simply",
                              "show via `--show`/reachable URL", "never push on alone",
                              "`sudo`/login: get a go, then open the pane yourself with `rex split`"))):
            line = [row for row in read_skill(name).splitlines() if row.startswith("- **R3 ")]
            with self.subTest(file=name):
                self.assertEqual(len(line), 1)
                for phrase in needs:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, line[0])
                self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), MAX_HANDBOOK_BYTES)
        self.assertNotRegex(read_skill("SKILL.de.md"), "[–—]")

    def test_handbooks_use_the_built_in_worktree_commands(self):
        for name in ("SKILL.md", "SKILL.de.md"):
            text = read_skill(name)
            with self.subTest(file=name):
                self.assertIn("`--spawn <n> --worktree`", text)
                self.assertIn("`--worktree remove <n>`", text)
                self.assertNotIn("git worktree add", text, "the manual chain is replaced by --worktree")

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
                    r"klemme keinen neuen Auftrag hinter einen laufenden Worker",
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

    def test_optional_pi_worker_lives_in_cli_help_not_in_the_handbooks(self):
        # Pi is off by default and only a worker: its syntax is in --help (both languages), so the
        # handbooks keep their byte budget and say nothing about it.
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        for lang in ("en", "de"):
            i18n.set_language(lang)
            text = " ".join(core.usage_text("ah01").split())
            for token in ("[--kind agy|claude|codex|pi]", "Pi (--pi, --kind pi)", "enabled_agents",
                          "--spawn NAME --kind pi --model provider/", "default_model in [pi]",
                          "never conducts" if lang == "en" else "dirigiert nie"):
                with self.subTest(lang=lang, token=token):
                    self.assertIn(token, text)
        for name in ("SKILL.md", "SKILL.de.md"):
            with self.subTest(name=name):
                self.assertNotIn("--kind pi", read_skill(name))
                self.assertNotIn("--pi", read_skill(name))

    def test_review_profiles_include_track1_mini_changes(self):
        en_line = read_skill("REVIEW_PROFILES.md")
        de_line = read_skill("REVIEW_PROFILES.de.md")
        self.assertIn("unambiguous mini changes", en_line)
        self.assertIn("SELF-CHECK:", en_line)
        self.assertIn("eindeutige Mini-Änderungen", de_line)
        self.assertIn("SELBST-CHECK:", de_line)

    def test_review_profiles_carry_the_host_safety_paragraph(self):
        for name, needs in (
                ("REVIEW_PROFILES.md", ("**Host safety (never stop the host Rex server):**",
                                        "`rex server stop`, `rex server restart`, `ah01 --park`",
                                        "own verified demo PID with `kill`",
                                        "which ignores `REX_SERVER` without `-S`")),
                ("REVIEW_PROFILES.de.md", ("**Host-Schutz (Host-Rex-Server niemals stoppen):**",
                                           "`rex server stop`, `rex server restart`, `ah01 --park`",
                                           "eigene geprüfte Demo-PID per `kill`",
                                           "`REX_SERVER` ohne `-S` ignoriert"))):
            text = read_skill(name)
            for phrase in needs:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)
            self.assertLess(text.index(needs[0]), text.index("\n## Profil"))

    def test_server_live_profile_requires_evidence_diff_and_precheck(self):
        checks = (
            (
                "REVIEW_PROFILES.md",
                "## Profile: server-live\n",
                (
                    "Before asking the user to approve a server configuration change",
                    "measured evidence from the real host",
                    "exact configuration diff",
                    "pre-check of the proposed rule or config",
                    "Never mix measured host facts with untested assumptions",
                    "never ask for approval on a guess",
                ),
            ),
            (
                "REVIEW_PROFILES.de.md",
                "## Profil: server-live\n",
                (
                    "Lege vor jeder Freigabe-Frage zu einer Server-Konfigurationsänderung",
                    "echten Messbeleg vom Zielhost",
                    "genauen Konfigurations-Diff",
                    "Vorab-Prüfung der vorgeschlagenen Regel oder Konfiguration",
                    "Vermische niemals gemessene Server-Fakten mit ungetesteten Vermutungen",
                    "bitte niemals auf Verdacht um Freigabe",
                ),
            ),
        )
        for name, heading, phrases in checks:
            text = read_skill(name)
            section = text[text.index(heading):].split("\n## ")[0]
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, section)

    def test_review_profiles_keep_workers_out_of_preview_and_gallery(self):
        for name, head, old, pre_needs, text_needs in (
                ("REVIEW_PROFILES.md", "## Profile: text", "(for example via `ah01 --show`)",
                 ("own image or read tool", "Never open Preview or system viewers (`open`, `xdg-open`) unasked",
                  "do not call `ah01 --show` on your own", "explicitly asks",
                  "where `DESIGN_AND_CONTENT` names `ah01 --show`", "only the conductor populates"),
                 ("own image or read tool", "no `open`/`xdg-open`", "no `ah01 --show` on your own")),
                ("REVIEW_PROFILES.de.md", "## Profil: text", "(zum Beispiel über `ah01 --show`)",
                 ("eigenen Bild- oder Lese-Werkzeug", "Vorschau oder System-Viewer (`open`, `xdg-open`) öffnest du niemals ungefragt", "nicht eigenmächtig `ah01 --show`",
                  "ausdrücklichen Wunsch des Nutzers", "wo `DESIGN_AND_CONTENT` `ah01 --show` nennt",
                  "ausschließlich der Dirigent"),
                 ("eigenen Bild- oder Lese-Werkzeug", "kein `open`/`xdg-open`", "kein eigenmächtiges `ah01 --show`"))):
            text = read_skill(name)
            preamble = text[:text.index("\n## Profile" if name == "REVIEW_PROFILES.md" else "\n## Profil")]
            start = text.index(head)
            end = text.find("\n## ", start + 1)
            section = text[start:end if end != -1 else len(text)]
            with self.subTest(file=name):
                self.assertNotIn(old, text)
                for phrase in pre_needs:
                    with self.subTest(part="preamble", phrase=phrase):
                        self.assertIn(phrase, preamble)
                for phrase in text_needs:
                    with self.subTest(part="text profile", phrase=phrase):
                        self.assertIn(phrase, section)

    def test_review_profiles_preamble_requires_evidence_before_claims(self):
        for name, split, needs in (
                ("REVIEW_PROFILES.md", "\n## Profile",
                 ("**Evidence before claims and recommendations (all profiles):**",
                  "never claim from gut feel or from a generic scanner hint alone that a service, port, account "
                  "or feature is \"unused\", \"dead\", \"safe\" or \"can be blocked/disabled/deleted\" "
                  "without real measured evidence from the live system",
                  "Never over-generalize partial measurements (for example, do not generalize 0 SSH logins to web traffic)",
                  "state measurement gaps openly (for example, an insufficient log level or unchecked hosts and clients)",
                  "Recommend blocking, disabling or deleting only with real usage evidence",
                  "otherwise inspect read-only first or mark the item explicitly as unverified",
                  "(never recommend on a guess)")),
                ("REVIEW_PROFILES.de.md", "\n## Profil",
                 ("**Belegpflicht vor Behauptungen und Empfehlungen (alle Profile):**",
                  "Behaupte niemals aus dem Bauch heraus oder allein anhand eines generischen Scanner-Hinweises, "
                  "ein Dienst, Port, Konto oder Feature sei „ungenutzt“, „tot“, „sicher“ oder "
                  "„kann gesperrt/gelöscht werden“, ohne echten Messbeleg aus dem realen System",
                  "Verallgemeinere Teil-Messungen nicht (zum Beispiel 0 SSH-Logins nicht auf Web-Traffic übertragen)",
                  "benenne Messlücken offen (zum Beispiel unzureichendes Log-Level oder ungeprüfte Hosts und Clients)",
                  "Empfiehl Sperren, Abschalten oder Löschen nur mit echtem Nutzungs-Nachweis",
                  "andernfalls prüfe zuerst rein lesend oder markiere den Punkt ausdrücklich als ungeprüft",
                  "(kein Vorschlag auf Verdacht)"))):
            text = read_skill(name)
            preamble = text[:text.index(split)]
            paragraphs = [p for p in preamble.split("\n\n") if p.startswith(needs[0])]
            with self.subTest(file=name):
                self.assertEqual(len(paragraphs), 1, "one standalone paragraph in the preamble")
                for phrase in needs:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, paragraphs[0])

    def test_review_profiles_critical_review_checks_the_whole_picture_against_the_real_product(self):
        for name, needs in (
                ("REVIEW_PROFILES.md",
                 ("**Critical review, not blind box-ticking:**",
                  "First check whether the overall picture and the basic facts match the real product/system, "
                  "including against the builder task itself",
                  "individually correct figures are not enough when the example or story as a whole contradicts real use",
                  "check directly against the user's goal, `brief.md`, `decisions.md` and the real product/repo "
                  "instead of only ticking off a checklist from the builder task")),
                ("REVIEW_PROFILES.de.md",
                 ("**Kritisches Review statt blindem Auftrags-Abhaken:**",
                  "Prüfe zuerst, ob das dargestellte Gesamtbild und die Grundfakten zum echten Produkt/System passen, "
                  "auch gegen den Builder-Auftrag selbst",
                  "isoliert korrekte Einzelzahlen reichen nicht, wenn das Beispiel oder die Geschichte als Ganzes "
                  "der realen Nutzung widerspricht",
                  "direkt gegen Nutzerziel, `brief.md`, `decisions.md` und das echte Produkt/Repo, "
                  "statt nur eine Checkliste aus dem Builder-Auftrag abzuhaken"))):
            text = read_skill(name)
            paragraphs = [p for p in text.split("\n\n") if p.startswith(needs[0])]
            with self.subTest(file=name):
                self.assertEqual(len(paragraphs), 1, "one standalone paragraph")
                for phrase in needs:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, paragraphs[0])

    def test_blind_review_comes_first_for_visual_results_in_guide_and_profiles(self):
        """Visual results get a blind first look: bare result images against the plain approved template, before
        the builder report, the task checklist and self-labelled comparison boards."""
        guides = {
            "DESIGN_AND_CONTENT.md": (
                "**Blind review for visuals (UI, design, 3D, images, video):**",
                "a fresh reviewer without chat history first inspects only bare result images, **blind**",
                "no self-labelled builder comparison boards", "plain approved template",
                "**without** `result-<builder>.md` or the task checklist",
                "The first verdict covers only the overall picture (style, proportions, quality, fit to the template)",
                "report, tech metrics and detail checklist follow only if it passes"),
            "DESIGN_AND_CONTENT.de.md": (
                "**Blind-Review bei Visuellem (UI, Design, 3D, Bilder, Video):**",
                "Ein frischer Prüfer ohne Chat-Vorgeschichte", "**zuerst blind**", "nur nackte Ergebnisbilder",
                "keine selbstbeschrifteten Builder-Vergleichstafeln", "reinen freigegebenen Vorlage",
                "**ohne** `result-<builder>.md` und Auftrags-Checkliste",
                "Erstes Urteil nur zum Gesamtbild (Stil, Proportionen, Qualität, Passung zur Vorlage)",
                "erst nach bestandenem Erstblick Bericht, Technik-Metriken, Detail-Checkliste"),
        }
        for name, phrases in guides.items():
            text = read_skill(name)
            section = text[text.index("## 5."):text.index("## 6.")]
            self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), 5000, name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, section)
            with self.subTest(file=name, order="blind review before critical judgement"):
                self.assertLess(section.index(phrases[0]), section.index(
                    "**Critical judgement" if name == "DESIGN_AND_CONTENT.md" else "**Kritisches Urteil"))

        profiles = {
            "REVIEW_PROFILES.md": (
                "**Critical review, not blind box-ticking:**", "\n## Profile",
                ("**Blind inspection first for visual results (UI, design, 3D, images, video):**",
                 "a fresh reviewer without chat history first inspects only the bare result images",
                 "against the plain approved template",
                 "without `result-<builder>.md`, without the builder task and its checklist and without "
                 "self-labelled builder comparison boards",
                 "The first verdict covers only the overall picture (style, proportions, quality, fit to the template)",
                 "only when this blind first look passes are the report, tech metrics and detail points compared, "
                 "otherwise the verdict is `STATUS: REVISION NEEDED` right away",
                 "The fact check that follows starts for visual results only after that; for everything else it is "
                 "the first step.")),
            "REVIEW_PROFILES.de.md": (
                "**Kritisches Review statt blindem Auftrags-Abhaken:**", "\n## Profil",
                ("**Blind-Sichtung zuerst bei visuellen Ergebnissen (UI, Design, 3D, Bilder, Video):**",
                 "Ein frischer Prüfer ohne Chat-Vorgeschichte sichtet zuerst nur die nackten Ergebnisbilder",
                 "gegen die reine freigegebene Vorlage",
                 "ohne `result-<builder>.md`, ohne Builder-Auftrag samt Checkliste und ohne selbstbeschriftete "
                 "Builder-Vergleichstafeln",
                 "Das erste Urteil gilt allein dem Gesamtbild (Stil, Proportionen, Qualität, Passung zur Vorlage)",
                 "erst wenn dieser blinde Erstblick besteht, werden Bericht, Technik-Metriken und Detailpunkte "
                 "abgeglichen, sonst gilt sofort `STATUS: NACHBESSERUNG NÖTIG`",
                 "Der folgende Fakten-Abgleich beginnt bei visuellen Ergebnissen erst danach, bei allen anderen ist "
                 "er der erste Schritt.")),
        }
        for name, (lead, split, phrases) in profiles.items():
            text = read_skill(name)
            preamble = text[:text.index(split)]
            paragraphs = [p for p in preamble.split("\n\n") if p.startswith(lead)]
            self.assertEqual(len(paragraphs), 1, name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, paragraphs[0])
            fact_check = "First check whether" if name == "REVIEW_PROFILES.md" else "Prüfe zuerst, ob das dargestellte"
            comparison = "Where possible, check directly" if name == "REVIEW_PROFILES.md" else "Prüfe nach Möglichkeit direkt"
            with self.subTest(file=name, order="blind look before the fact check and the checklist comparison"):
                self.assertLess(paragraphs[0].index(phrases[0]), paragraphs[0].index(fact_check))
                self.assertLess(paragraphs[0].index(fact_check), paragraphs[0].index(comparison))
            with self.subTest(file=name, check="one wording for the builder boards"):
                self.assertNotIn("collage" if name == "REVIEW_PROFILES.md" else "Vergleichscollagen", text)
        restored = {
            "DESIGN_AND_CONTENT.md": ("topic of the page or article", "stock clichés", "JSON-LD, security."),
            "DESIGN_AND_CONTENT.de.md": ("zu Seite oder Artikel passen", "beliebigen Platzhaltern", "JSON-LD, Sicherheit.",
                                         "Teil-Screenshots) und relevante per `ah01 --show` zeigen",
                                         "Release Notes vor Veröffentlichung selbst sichten, dem Nutzer vorlegen",
                                         "Bildzuschnitt/-qualität, Passung"),
        }
        for name, phrases in restored.items():
            for phrase in phrases:
                with self.subTest(file=name, restored=phrase):
                    self.assertIn(phrase, read_skill(name))
        for name in ("DESIGN_AND_CONTENT.md", "DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.md", "REVIEW_PROFILES.de.md"):
            with self.subTest(file=name, check="generic"):
                text = read_skill(name)
                self.assertNotIn("/Users/", text)

    def test_motion_work_gets_user_look_before_hardening_and_an_honest_ai_review_limit(self):
        """v0.2.14: animation, 3D, look, game feel, sound and creative prototypes go to the user after a base check;
        heavy Track 2 hardening waits for the user's go, and reviewers never sign off motion feel or taste from stills."""
        guides = {
            "DESIGN_AND_CONTENT.md": (
                "**User look first, hardening second:**", "**Blind review for visuals",
                ("animation, 3D motion, shader/look, game feel, sound or creative prototypes",
                 "the user feels live in seconds", "AI cannot judge them reliably from stills, 1-fps video or metrics",
                 "basic check (builds, no crash, preview runs), show at once",
                 "before the user's go on direction/motion no performance, CSP, reduced-motion or review loops",
                 "full Track 2 hardening only after it, before deploy/handover",
                 "(flag as open review gap for live look)")),
            "DESIGN_AND_CONTENT.de.md": (
                "**Erst Nutzer-Sichtung, dann Härtung:**", "**Blind-Review bei Visuellem",
                ("Animation, 3D-Bewegung, Shader/Look, Spielgefühl, Sound, Kreativ-Prototypen",
                 "spürt der Nutzer live in Sekunden", "KI per Standbild/1-fps-Video/Metrik nie sicher",
                 "Basis-Check (baut, kein Crash, Vorschau läuft), sofort zeigen",
                 "vor Nutzer-Go auf Richtung/Bewegung keine Performance-, CSP-, Reduced-Motion- oder Review-Schleifen",
                 "volle Spur-2-Härtung danach, vor Deploy/Übergabe",
                 "(offene Prüflücke für Live-Sichtung melden)")),
        }
        for name, (lead, blind, phrases) in guides.items():
            text = read_skill(name)
            self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), 5000, name)
            self.assertNotIn("/Users/", text)
            with self.subTest(file=name, check="public copy of any length stays in scope"):
                self.assertIn("public copy" if name == "DESIGN_AND_CONTENT.md" else "öffentliche Texte",
                              text.splitlines()[2])
            section = text[text.index("## 5."):text.index("## 6.")]
            rule = [line for line in section.splitlines() if line.startswith("- " + lead)]
            self.assertEqual(len(rule), 1, name)
            with self.subTest(file=name, order="own point before the blind review"):
                self.assertLess(section.index(lead), section.index(blind))
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, rule[0])
        profiles = {
            "REVIEW_PROFILES.md": (
                "\n## Profile", ("## Profile: web-ui", "## Profile: app-build"),
                ("**User look first, hardening second (motion, 3D, look, game feel, sound and experiments):**",
                 "No heavy final hardening (performance benchmarks, CSP, reduced motion, detail metrics, multi-round "
                 "review loops) on unseen animation, 3D, shader, game-feel, sound or creative prototypes before the user "
                 "has approved direction and motion live.",
                 "a quick base check (build, no crash, running preview) and showing it right away are enough",
                 "full Track 2 hardening runs only after the user's go.",
                 "**Honest AI review limit (no fake sign-off on motion feel and taste):**",
                 "Real motion feel, timing, weight, game flow, sound impact and subjective aesthetics cannot be reliably "
                 "signed off from stills, 1-fps video sampling or isolated tech metrics.",
                 "Reviewers never wave these dimensions through as passed",
                 "name them explicitly as an open review gap for the user's live look."),
                ("user look first, hardening second", "only a base check and showing it right away",
                 "never report motion feel, timing, game flow, sound or taste as passed from stills or 1-fps video",
                 "open review gap for the user's live look")),
            "REVIEW_PROFILES.de.md": (
                "\n## Profil", ("## Profil: web-ui", "## Profil: app-build"),
                ("**Erst Nutzer-Sichtung, dann Härtung (Bewegung, 3D, Look, Spielgefühl, Sound und Experimente):**",
                 "Keine schweren Abschluss-Härtungen (Performance-Benchmarks, CSP, Reduced Motion, Detail-Metriken, "
                 "mehrstufige Review-Schleifen) auf ungesichteten Animations-, 3D-, Shader-, Spielgefühl-, Sound- oder "
                 "Kreativ-Prototypen, bevor der Nutzer Richtung und Bewegung live freigegeben hat.",
                 "Vor diesem Go reicht ein schneller Basis-Check (Build, kein Absturz, laufende Vorschau) und das "
                 "sofortige Zeigen",
                 "volle Spur-2-Härtung läuft erst nach dem Nutzer-Go.",
                 "**Ehrliche KI-Prüfgrenze (keine Schein-Abnahme von Bewegungsgefühl und Geschmack):**",
                 "Echtes Bewegungsgefühl, Timing, Gewicht, Spielflow, Klangwirkung und subjektive Ästhetik lassen sich "
                 "über Standbilder, 1-fps-Video-Sampling oder isolierte Technik-Metriken nicht verlässlich abnehmen.",
                 "Reviewer winken diese Dimensionen niemals pauschal als bestanden durch",
                 "benennen sie ausdrücklich als offene Prüflücke für die Live-Sichtung des Nutzers."),
                ("erst Nutzer-Sichtung, dann Härtung", "nur Basis-Check und sofort zeigen",
                 "nie aus Standbildern oder 1-fps-Video als bestanden melden",
                 "offene Prüflücke für die Live-Sichtung des Nutzers")),
        }
        for name, (split, heads, phrases, bullet_phrases) in profiles.items():
            text = read_skill(name)
            self.assertNotIn("/Users/", text)
            preamble = text[:text.index(split)]
            paragraphs = [p for p in preamble.split("\n\n") if p.startswith(phrases[0])]
            self.assertEqual(len(paragraphs), 1, name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, paragraphs[0])
            for head in heads:
                start = text.index(head)
                section = text[start:text.index("\n## ", start + 1)]
                bullets = [line for line in section.splitlines() if bullet_phrases[0] in line]
                self.assertEqual(len(bullets), 1, (name, head))
                for phrase in bullet_phrases:
                    with self.subTest(file=name, profile=head, phrase=phrase):
                        self.assertIn(phrase, bullets[0])
        for name in ("DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.de.md"):
            with self.subTest(file=name, check="no typographic dashes"):
                self.assertNotIn("\u2013", read_skill(name))
                self.assertNotIn("\u2014", read_skill(name))

    def test_review_profiles_preamble_limits_acceptance_and_routes_safety_checks_to_track_2(self):
        for name, split, needs in (
                ("REVIEW_PROFILES.md", "\n## Profile",
                 ("Web search and documentation never prove the state of a specific device or image.",
                  "An acceptance (`STATUS: APPROVED`) always names the checked subject and the open measurement gaps",
                  "a dry run or syntax check never proves write, live or error paths",
                  "Changes to device, deletion, flash or permission safety checks always belong in Track 2, "
                  "never in Track 1.",
                  "Static code guesses without runtime evidence must never be presented as a confirmed root cause "
                  "or pushed onto the user to test manually.",
                  "For reproducible defects, agents prove, fix and verify the cause themselves first using code, "
                  "logs or runtime traces; ask the user to test only after your own verification or when a real "
                  "technical barrier (hardware, login, external app UI) prevents testing it yourself.")),
                ("REVIEW_PROFILES.de.md", "\n## Profil",
                 ("Web-Suche und Doku belegen keinen konkreten Geräte- oder Image-Zustand.",
                  "Eine Abnahme (`STATUS: ABGENOMMEN`) benennt immer klar den geprüften Gegenstand und offene Messlücken",
                  "ein Dry-Run oder Syntax-Check belegt niemals Schreib-, Live- oder Fehlerpfade",
                  "Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören zwingend in "
                  "Spur 2, nicht in Spur 1.",
                  "Statische Code-Vermutungen ohne Laufzeitbeleg dürfen niemals als bestätigte Ursache verkauft "
                  "oder als manuelles Ausprobieren an den Nutzer delegiert werden.",
                  "Bei reproduzierbaren Fehlern belegen, beheben und verifizieren Agenten die Ursache zuerst selbst "
                  "über Code, Logs oder Laufzeit-Traces; der Nutzer testet erst nach eigenem Nachweis oder wenn eine "
                  "echte technische Sperre (Hardware, Login, fremde App-Steuerung) eigene Prüfung verhindert."))):
            text = read_skill(name)
            preamble = text[:text.index(split)]
            evidence = [p for p in preamble.split("\n\n") if p.startswith("**Evidence before" if name == "REVIEW_PROFILES.md"
                                                                         else "**Belegpflicht vor")]
            self.assertEqual(len(evidence), 1)
            for phrase in needs:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, evidence[0])

    def test_no_typographic_dashes_in_german_skill_files(self):
        for name in ("SKILL.de.md", "DESIGN_AND_CONTENT.de.md", "REVIEW_PROFILES.de.md", "SYSTEM_AND_OPS.de.md"):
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
                    r"Failure or logic/layout/safety scope -> Track 2",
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
                    r"neue/geänderte Seiten echt gerendert selbst sichten",
                ),
                "post_handover_visual_gate": (
                    r"Sichtprüfungs-Sperre nach Handover",
                    r"nie Ungesehenes \(Design/UI/Inhalt\) nur auf",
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
                    r"ohne Logik-/Architektur-/Sicherheitsrisiko",
                    r"vereinbartes Deploy",
                    r"Fehlschlag/Ausweitung auf Logik, Layout, Sicherheit -> Spur 2",
                    r"deaktiviert, fehlt, Quota, Werkzeug",
                    r"bei Abschluss/Warten weg",
                    r"Turn ohne Timer beenden",
                    r"letzte Frage \+ Antwort",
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
        self.assertIn("sauberer Zuschnitt und sichtbare Details", read_skill("REVIEW_PROFILES.de.md"))

    def test_cms_password_manager_rule_and_byte_budgets(self):
        for name, phrase in (("DESIGN_AND_CONTENT.md", "password manager"), ("DESIGN_AND_CONTENT.de.md", "Passwortmanager"),
                             ("REVIEW_PROFILES.md", "password manager"), ("REVIEW_PROFILES.de.md", "Passwortmanager")):
            with self.subTest(name=name):
                text = read_skill(name)
                body = text[text.index("server-live"):] if name.startswith("REVIEW") else text
                self.assertIn(phrase, body)
                self.assertIn("CMS", body)
                self.assertTrue("Bus" in body or "bus" in body)
                self.assertNotIn("/Users/", text)
        for name in ("DESIGN_AND_CONTENT.md", "DESIGN_AND_CONTENT.de.md"):
            self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), 5000, name)
        for name in ("SKILL.md", "SKILL.de.md"):
            self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), MAX_HANDBOOK_BYTES, name)

    def test_public_release_copy_and_entry_points_rule_in_design_guide_and_profiles(self):
        """Release notes, README intro and install guide are product copy: checked under `text`, entry
        points and complete update commands (with --install-skill) included, shown to the user first."""
        guides = {
            "DESIGN_AND_CONTENT.md": (
                "**Public product copy:**", "release notes", "README intros", "install guides",
                "never a side task of a code release worker", "For new features or handbook changes",
                "check the entry points too", "README overview", "complete setup and update commands",
                "`--install-skill`", "`text` / `design_and_copy`", "show them to the user before publishing"),
            "DESIGN_AND_CONTENT.de.md": (
                "**Öffentliche Produkttexte:**", "Release Notes", "README-Einstieg", "Installationsanleitung",
                "nie Nebenaufgabe eines Code-Release-Workers", "Bei neuen Funktionen oder Handbuch-Änderungen",
                "Einstiegsflächen mitprüfen", "README-Überblick", "vollständige Setup- und Update-Befehle",
                "`--install-skill`", "`text` / `design_and_copy`", "dem Nutzer vorlegen"),
        }
        for name, phrases in guides.items():
            text = read_skill(name)
            self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), 5000, name)
            section = text[text.index("## 6."):text.index("## 7.")]
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, section)

        profiles = {
            "REVIEW_PROFILES.md": (
                "\n## Profile", "**Tech review vs. design and content review:**",
                ("Public release notes, changelogs, README intros and install guides are product copy",
                 "not a technical side task", "this reviewer checks them under profile `text`",
                 "shows the release notes to the user before publishing"),
                ("For public release notes, changelogs, README intros and install guides",
                 "from the user's point of view", "new features clearly explained",
                 "setup and update commands complete", "`--install-skill` when handbooks changed",
                 "missing from the README overview or the install guide", "`STATUS: REVISION NEEDED`"),
                ("A release worker under `code` never publishes public release notes",
                 "unchecked on the side", "profile `text`", "shown to the user before publishing"),
            ),
            "REVIEW_PROFILES.de.md": (
                "\n## Profil", "**Technik-Review vs. Gestaltungs- und Inhalts-Review:**",
                ("Öffentliche Release Notes, Changelogs, README-Einstiege und Installationsanleitungen sind Produkttexte",
                 "keine Technik-Nebenaufgabe", "prüft dieser Reviewer sie nach Profil `text`",
                 "legt die Release Notes dem Nutzer vor"),
                ("Prüfe öffentliche Release Notes, Changelogs, README-Einstieg und Installationsanleitungen",
                 "aus Nutzersicht", "neue Funktionen klar erklärt", "Update-Befehle vollständig",
                 "bei geänderten Handbüchern einschließlich `--install-skill`",
                 "im README-Überblick oder in der Installationsanleitung", "`STATUS: NACHBESSERUNG NÖTIG`"),
                ("Ein Release-Worker unter `code` veröffentlicht öffentliche Release Notes",
                 "nie ungeprüft nebenbei", "Profil `text`", "dem Nutzer vor dem Veröffentlichen vorgelegt"),
            ),
        }
        for name, (split, lead, pre_needs, text_needs, code_needs) in profiles.items():
            text = read_skill(name)
            preamble = text[:text.index(split)]
            paragraphs = [p for p in preamble.split("\n\n") if p.startswith(lead)]
            self.assertEqual(len(paragraphs), 1, name)
            heading = split.strip()
            for part, needs, body in (
                    ("preamble", pre_needs, paragraphs[0]),
                    ("text", text_needs, text[text.index(f"{heading}: text\n"):].split("\n## ")[0]),
                    ("code", code_needs, text[text.index(f"{heading}: code\n"):].split("\n## ")[0])):
                for phrase in needs:
                    with self.subTest(file=name, part=part, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_template_and_fan_out_gate_in_handbooks_and_design_guide(self):
        handbooks = {
            "SKILL.md": (
                "- **R2 ",
                ("no blind fan-out on half-read templates or an unchecked reading", "(2.1)"),
                ("capture user templates in full", "never guess from file heads", "view visual/running ones",
                 "Before a direction/variant fan-out mirror frame + direction, get a go (`decisions.md`)"),
            ),
            "SKILL.de.md": (
                "- **R2 ",
                ("kein blinder Fan-out auf halb gelesenen Vorlagen oder ungeprüfter Auslegung", "(2.1)"),
                ("Nutzer-Vorlagen ganz erfassen", "nie aus Dateiköpfen raten", "Visuelles/Laufendes ansehen",
                 "Vor Richtungs-/Varianten-Fan-out Rahmen + Richtung spiegeln + Go (`decisions.md`)"),
            ),
        }
        for name, (rule_start, rule_phrases, step_phrases) in handbooks.items():
            text = read_skill(name)
            rule = [line for line in text[text.index("## 1."):text.index("## 2.")].splitlines()
                    if line.startswith(rule_start)]
            step = [line for line in text[text.index("## 2."):text.index("## 3.")].splitlines()
                    if line.startswith("1. ")]
            self.assertEqual((len(rule), len(step)), (1, 1), name)
            for phrase in rule_phrases:
                with self.subTest(file=name, place="R2", phrase=phrase):
                    self.assertIn(phrase, rule[0])
            for phrase in step_phrases:
                with self.subTest(file=name, place="cycle step 1", phrase=phrase):
                    self.assertIn(phrase, step[0])

        guides = {
            "DESIGN_AND_CONTENT.md": (
                ("or a parallel variant fan-out", "**Capture templates in full first:**",
                 "for existing user work or templates, read the relevant core files completely",
                 "never guess from file heads", "read-only scout",
                 "view or render visual, running or animated templates",
                 "**No parallel fan-out on an unchecked reading:**",
                 "even when several proposals or variants are requested",
                 "mirror the constraints derived from the templates and the planned direction in a few lines",
                 "get a short go (`$BUS_DIR/decisions.md`) before parallel builders start",
                 "as soon as the user asks what you understood"),
                ("from minute one", "not only once a new draft is approved", "never silently reinterpret them",
                 "extend them on your own", "add elements foreign to them",
                 "Any deviation, addition or break in style requires `QUESTION` first"),
            ),
            "DESIGN_AND_CONTENT.de.md": (
                ("oder parallelem Varianten-Fan-out", "**Vorlagen zuerst ganz erfassen:**",
                 "Lies bei bestehenden Nutzerarbeiten oder Vorlagen die relevanten Kern-Dateien vollständig",
                 "nie aus Dateiköpfen raten", "Read-Only-Scout",
                 "visuelle, laufende oder animierte Vorlagen echt an oder rendere sie",
                 "**Kein paralleler Fan-out auf ungeprüfter Auslegung:**",
                 "Auch wenn mehrere Vorschläge oder Varianten gefragt sind",
                 "die aus den Vorlagen abgeleiteten Rahmenbedingungen und die geplante Richtung",
                 "hole ein kurzes Go (`$BUS_DIR/decisions.md`), bevor parallele Builder loslaufen",
                 "sobald der Nutzer nach deinem Verständnis fragt"),
                ("ab Minute eins", "nicht erst nach einer neuen Entwurfs-Freigabe", "nie still uminterpretieren",
                 "eigenmächtig erweitern", "fremde Elemente dazuerfinden",
                 "Jede Abweichung, Ergänzung oder jeder Stilbruch erfordert vorab eine `RÜCKFRAGE`"),
            ),
        }
        for name, sections in guides.items():
            text = read_skill(name)
            for number, phrases in zip((1, 2), sections):
                section = text[text.index(f"## {number}."):text.index(f"## {number + 1}.")]
                for phrase in phrases:
                    with self.subTest(file=name, section=number, phrase=phrase):
                        self.assertIn(phrase, section)

    def test_design_guide_stops_on_missing_material_or_blocked_runs_and_allows_detail_crops(self):
        """Missing material and a blocked real run halt the work until the user answers; full desktop and
        mobile views are required, extra detail crops stay allowed."""
        guides = {
            "DESIGN_AND_CONTENT.md": {
                3: ("Real material missing", "stop and raise `QUESTION` immediately"),
                4: ("Real capture or run blocked", "stop and raise `QUESTION` immediately"),
                6: ("full desktop and mobile, not just partial crops",),
            },
            "DESIGN_AND_CONTENT.de.md": {
                3: ("Fehlt echtes Material", "stoppe sofort und stelle eine `RÜCKFRAGE`"),
                4: ("Echte Aufnahme oder Lauf blockiert", "stoppe sofort und stelle eine `RÜCKFRAGE`"),
                6: ("Desktop und Mobil, nicht nur Teil-Screenshots",),
            },
        }
        for name, sections in guides.items():
            text = read_skill(name)
            for number, phrases in sections.items():
                section = text[text.index(f"## {number}."):text.index(f"## {number + 1}.")]
                lines = [line for line in section.splitlines() if phrases[0] in line]
                self.assertEqual(len(lines), 1, (name, number))
                for phrase in phrases:
                    with self.subTest(file=name, section=number, phrase=phrase):
                        self.assertIn(phrase, lines[0])

    def test_status_line_markers_are_recognized_by_protocol_parser(self):
        expected_markers = {
            "STATUS: DONE": "done",
            "STATUS: FERTIG": "done",
            "QUESTION": "question",
            "RÜCKFRAGE": "question",
            "STATUS: SPLIT RECOMMENDED": "split",
            "STATUS: AUFTEILUNG EMPFOHLEN": "split",
            "STATUS: APPROVED": "approved",
            "STATUS: ABGENOMMEN": "approved",
            "STATUS: REVISION NEEDED": "revision",
            "STATUS: NACHBESSERUNG NÖTIG": "revision",
        }
        non_status_tokens = {"SELF-CHECK:", "SELBST-CHECK:", "[?]", "- [x]"}
        for name in ("SKILL.md", "SKILL.de.md"):
            text = read_skill(name)
            chapter7 = text[text.index("## 7."):text.index("## 8.")]
            status_lines = [line for line in chapter7.splitlines() if line.startswith("**Status**")]
            self.assertEqual(len(status_lines), 1, name)
            tokens = re.findall(r"`([^`]+)`", status_lines[0])
            status_tokens = [tok for tok in tokens if tok not in non_status_tokens]
            self.assertEqual(set(status_tokens), set(expected_markers), (name, status_tokens))
            for tok in status_tokens:
                with self.subTest(file=name, marker=tok):
                    self.assertEqual(protocol.parse_status(tok), expected_markers[tok])

    def test_restored_handbook_rules_and_calm_wording(self):
        expected = {
            "SKILL.md": (
                "or when asked to orchestrate agents",
                "verbatim mini copy",
                "research (Track 2)",
                "longer copy (Track 2)",
                "agreed target from `brief.md`",
                "real build/check/preview path",
                "`$BUS_DIR/decisions.md` verbatim",
                "destructive/product -> `[?]`",
                "wait `idle`/`done`, correct",
                "1 line/task; re-read before acting",
                "BRIEF: $BUS_DIR/brief.md\nDECISIONS: $BUS_DIR/decisions.md",
                "## 1. Goal/context (preview, touched areas and targeted checks)",
                "## 2. Boundaries\n## 3. Sources\n## 4. Completion/safety",
            ),
            "SKILL.de.md": (
                "oder auf Wunsch",
                "Rückfrage, kurze Auskunft, Entscheidung",
                "wörtlicher Mini-Text",
                "1 leichter Worker",
                "Recherche (Spur 2)",
                "größere Texte (Spur 2)",
                "(Paket: `DESIGN_AND_CONTENT.de.md`)",
                "selbst sichten",
                "das vereinbarte Ziel aus `brief.md`",
                "globale Starter/Settings/Hooks/Skills nur nach Rückfrage",
                "fehlendes Material",
                "Alle aktiven Agenten",
                "bis Reset laut `recommendation`",
                "Panes schließen, wartende Aufgaben starten",
                "echter Build-/Prüf-/Vorschauweg",
                "`$BUS_DIR/decisions.md` wörtlich",
                "**Basis-Check** (immer:",
                "destruktiv/Produkt -> `[?]`",
                "altes Pane schließen",
                "`idle`/`done` abwarten, korrigieren",
                "1 Zeile/Aufgabe; vor dem Handeln neu lesen",
                "STECKBRIEF: $BUS_DIR/brief.md\nENTSCHEIDUNGEN: $BUS_DIR/decisions.md",
                "## 1. Ziel/Kontext (Vorschau, berührte Bereiche und gezielte Prüfungen)",
                "## 2. Grenzen\n## 3. Quellen\n## 4. Abschluss/Sicherheit",
                "Fragen klären (`decisions.md`)",
            ),
        }
        for name, phrases in expected.items():
            text = read_skill(name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()


class SystemAndOpsGuideTest(unittest.TestCase):
    MIN_BYTES, MAX_BYTES = 1800, 5000
    REQUIRED = {
        "SYSTEM_AND_OPS.md": (
            # 1. evidence from the target system and image
            "Web search, search summaries and general documentation are hypotheses, never evidence",
            "specific machine, server or live image",
            "Never write \"preinstalled\", \"unused\", \"dead\", \"safe\" or \"the cause is\" without real measured evidence",
            "package list, running service, log, `lsblk`, a real screenshot",
            "Never over-generalize partial measurements", "name measurement gaps openly",
            # 2. real findings before destructive or locking steps
            "Before deleting, partitioning, flashing, blocking or disabling",
            "the exact wording of any warning and an unambiguous target mapping", "Never act on suspicion.",
            "ask for a screenshot or a read-only device output with a targeted `QUESTION`",
            # 3. complete handover of preconditions
            "USB mouse", "live desktop", "password", "boot key", "backup step", "known warning of the old OS",
            "must never be cut from the short instructions for the user",
            # 4. Track 2 for safety checks, honest acceptance limits
            "Changes to device, deletion, flash or permission safety checks always go to Track 2 (cross-model review)",
            "A syntax check or a dry run never proves write, live or error paths.",
            "the scope really checked and the open gaps", "never as a blanket \"all approved\"",
            # 5. stop after a user refutation
            "name the false statement, the missing evidence and the unknown state at once",
            "Never guess again from search hits in the second attempt", "never invent excuses",
            # 7. commands that need the user's own input: a terminal pane instead of typing
            "Applies to `sudo` (also `ssh -t <host> sudo ...`), one-time login or OAuth",
            "Agents neither know nor store passwords", "the user should not have to type long commands",
            "get the user's go with the exact command, the target and why input is needed",
            "Destructive or locking steps still follow sections 2 to 6",
            "open the terminal pane yourself in the current Rex tab",
            "rex split -b \"$REX_BLOCK\" --split=below --wait --label <name> --json -- ssh -t <host> sudo <command>",
            "The user only enters the password or confirmation", "returns the command's exit status",
            "Never log, record or write passwords, tokens or secrets to the bus, vault, files or chat",
            "Never read the pane with `rex block capture`: it returns the screen and the whole scrollback",
            "Judge the result by the exit status or a separate secret-free check on the target",
            "Afterwards close a pane that is still open: `rex block close <block>`",
        ),
        "SYSTEM_AND_OPS.de.md": (
            "Web-Suche, Suchzusammenfassungen und allgemeine Doku sind Hypothesen, niemals Belege",
            "konkreten Rechners, Servers oder Live-Images",
            "Niemals „vorinstalliert“, „ungenutzt“, „tot“, „sicher“ oder „Ursache ist“ ohne echten Messbeleg vom Zielsystem",
            "Paketliste, laufender Dienst, Log, `lsblk`, echtes Bildschirmfoto",
            "Teil-Messungen nie verallgemeinern", "Messlücken immer offen nennen",
            "Vor Löschen, Partitionieren, Flashen, Sperren oder Abschalten",
            "exakten Warnwortlaut und eindeutige Zielzuordnung", "Niemals auf Verdacht.",
            "gezielt per `RÜCKFRAGE` nach Bildschirmfoto oder lesender Geräteausgabe fragen",
            "USB-Maus", "Live-Desktop", "Passwort", "Boot-Taste", "Backup-Schritt", "bekannte Alt-OS-Warnung",
            "niemals aus der Kurzanleitung an den Nutzer wegkürzen",
            "Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören zwingend in Spur 2 (Cross-Model-Review)",
            "Syntax-Check oder Dry-Run belegen niemals Schreib-, Live- oder Fehlerpfade.",
            "den wirklich geprüften Umfang und die offenen Lücken", "niemals pauschal „alles abgenommen“",
            "sofort die falsche Aussage, den fehlenden Beleg und den unbekannten Zustand benennen",
            "Niemals im zweiten Anlauf erneut aus Suchtreffern raten", "niemals Ausreden (wie „Tempo“) erfinden",
            # 7. Befehle mit eigener Eingabe des Nutzers: Terminal-Pane statt Abtippen
            "Gilt für `sudo` (auch `ssh -t <Host> sudo ...`), einmaligen Login oder OAuth",
            "Agenten kennen und speichern keine Passwörter", "der Nutzer soll keine langen Befehle abtippen",
            "Go des Nutzers einholen, mit exaktem Befehl, Ziel und dem Grund, warum Eingabe nötig ist",
            "Destruktive oder sperrende Eingriffe folgen weiter den Abschnitten 2 bis 6",
            "das Terminal-Pane selbst im aktuellen Rex-Tab öffnen",
            "rex split -b \"$REX_BLOCK\" --split=below --wait --label <Name> --json -- ssh -t <Host> sudo <Befehl>",
            "Der Nutzer gibt nur Passwort oder Bestätigung ein", "liefert den Exitstatus des Befehls",
            "Passwörter, Tokens und Geheimnisse niemals loggen, mitschneiden oder in Bus, Vault, Dateien oder Chat schreiben",
            "Das Pane niemals mit `rex block capture` lesen: Das liefert Bildschirm und den gesamten Scrollback",
            "Das Ergebnis über den Exitstatus oder einen separaten geheimnisfreien Check am Ziel belegen",
            "Danach ein noch offenes Pane schließen: `rex block close <Block>`",
        ),
    }

    def test_guide_exists_in_both_languages_within_its_size_range(self):
        for name in self.REQUIRED:
            size = os.path.getsize(os.path.join(SKILLS_DIR, name))
            with self.subTest(file=name):
                self.assertGreaterEqual(size, self.MIN_BYTES)
                self.assertLessEqual(size, self.MAX_BYTES)

    def test_guide_carries_every_required_rule(self):
        for name, phrases in self.REQUIRED.items():
            text = " ".join(read_skill(name).split())
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_both_languages_have_the_same_structure(self):
        en, de = read_skill("SYSTEM_AND_OPS.md"), read_skill("SYSTEM_AND_OPS.de.md")
        for marker in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7."):
            with self.subTest(marker=marker):
                self.assertEqual(en.count(marker), 1)
                self.assertEqual(de.count(marker), 1)
        self.assertEqual(en.count("\n- "), de.count("\n- "))

    def test_rex_split_rule_uses_the_real_cli_syntax(self):
        """The commands in section 7 are the ones the installed rex CLI knows (`rex split --help`,
        `rex block close --help`): the pane is opened next to the conductor block and closed again."""
        for name in ("SYSTEM_AND_OPS.md", "SYSTEM_AND_OPS.de.md"):
            section = read_skill(name).split("## 7.")[1]
            for token in ("rex split", "-b \"$REX_BLOCK\"", "--split=below", "--wait", "--label", "--json",
                          "rex block close"):
                with self.subTest(file=name, token=token):
                    self.assertIn(token, section)
            # rex block capture returns screen and the whole scrollback: it may only appear as a ban,
            # never in a command that is meant to be run.
            self.assertEqual(section.count("rex block capture"), 1, name)
            self.assertNotIn("capture -b", section, name)
            self.assertNotIn("--keep-open", section, name)

    def test_handbooks_carry_the_short_brevity_and_rex_split_anchors(self):
        for name, brevity, split in (
                ("SKILL.md", "Reply in English, brief, clear options, no filler;",
                 "`sudo`/login: get a go, then open the pane yourself with `rex split` (`SYSTEM_AND_OPS.md` 7)"),
                ("SKILL.de.md", "Deutsch, knapp;",
                 "`sudo`/Login: Go, dann selbst `rex split` (`SYSTEM_AND_OPS.md` 7)")):
            text = read_skill(name)
            with self.subTest(file=name):
                self.assertIn(brevity, text)
                self.assertIn(split, text)
                self.assertLessEqual(os.path.getsize(os.path.join(SKILLS_DIR, name)), MAX_HANDBOOK_BYTES)

    def test_guide_stays_generic(self):
        for name in self.REQUIRED:
            text = read_skill(name).lower()
            for word in ("/users/", "/home/", "~/"):     # no local paths: the guide is generic
                with self.subTest(file=name, word=word):
                    self.assertNotIn(word, text)
            self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text), "no IP addresses")


class HandoverHintTest(unittest.TestCase):
    def test_handbooks_keep_the_handover_without_brief_and_decisions(self):
        """The handover file stays lean: brief.md and decisions.md are not copied into it (both languages)."""
        self.assertIn("ohne `brief.md`/`decisions.md`", read_skill("SKILL.de.md"))
        self.assertRegex(read_skill("SKILL.md"), r"never copy `brief\.md`/`decisions\.md`")
