"""Size budgets, the proportionality brake, core rules, command coverage, CLI --help offload and typography
checks for the ah01 handbook and its three guides.

The pins below hold the rules, not the prose: short key phrases that must stay in the right place, so the
guides can be tightened without a word-for-word fight with the tests."""
import os
import re
import unittest

from ah01 import board, core, gallery, i18n, protocol
from tests.helpers import SRC

SKILLS_DIR = os.path.join(SRC, "ah01", "skills")
# Byte budgets per file (EN and DE), tightened in the skill diet after v0.2.15.
# The vendor choice and the lock on client commands (VendorChoiceTest) are new duties. The handbook was full to the last
# byte and nearly every phrase in it is pinned, so it went up from 7000 to 7500 and the review profiles from 7500 to
# 8100, where merging the two evidence points of the research profile already made some room.
# Own access before the user's hands (OwnMeansTest) is one more duty in R3. The handbook had 3 bytes left, so it went up
# from 7500 to 7800; every pinned phrase stayed.
# The three conductor guards (ConductorGuardsTest: large media searches go to workers, rejected results stay out of the
# gallery, parallel runs mix models) are new duties too. The handbook had 38 bytes left and went up from 7800 to 8320, the
# design guide had 5 and went up from 4200 to 4410 for the gallery lock; every pinned phrase stayed.
# Concepts and drafts for workers, single runs without the own-model reflex and roles by ability (RolesByAbilityTest) took
# the handbook from 8320 to 8530; it had 9 bytes left. Workers who think from the real sources took it to 8600.
# Worker names (WorkerNamesTest): `<name>` instead of `N`/`<n>` in ten places and the rule against numbers. The handbook had
# 9 bytes left and went up from 8600 to 8730; every pinned phrase stayed.
# The gate for copy (CopyGateTest) is a new duty in three files: one core field first and lean tasks in the design guide
# (4410 to 5040, it had 3 bytes left), tone, weight and the picture of the person or company as real defects in the review
# profiles (8100 to 8540, 2 left), the core field and the direct --correction in the handbook (8730 to 8820, 6 left).
BUDGETS = {
    "SKILL": 8820,
    "REVIEW_PROFILES": 8540,
    "DESIGN_AND_CONTENT": 5040,
    "SYSTEM_AND_OPS": 3800,
}
MIN_BYTES = 2000                # a guide that shrinks below this lost content, not ballast
MAX_HANDBOOK_BYTES = BUDGETS["SKILL"]
PROFILES = ("code", "text", "web-ui", "app-build", "server-live", "research")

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


def skill_name(base, lang):
    return f"{base}.de.md" if lang == "de" else f"{base}.md"


def read_skill(name):
    path = os.path.join(SKILLS_DIR, name)
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def size(name):
    return os.path.getsize(os.path.join(SKILLS_DIR, name))


def preamble(name):
    """The review profiles before the first profile section."""
    text = read_skill(name)
    return text[:text.index("\n## Profil")]


def paragraph(text, lead):
    """The single paragraph of `text` that starts with `lead`."""
    found = [part for part in text.split("\n\n") if part.startswith(lead)]
    assert len(found) == 1, (lead, len(found))
    return found[0]


def section(text, start, end=None):
    begin = text.index(start)
    stop = text.index(end, begin) if end else text.find("\n## ", begin + 1)
    return text[begin:stop if stop != -1 else len(text)]


def profile(name, key):
    heading = "## Profil: " if name.endswith(".de.md") else "## Profile: "
    return section(read_skill(name), heading + key + "\n")


class BudgetTest(unittest.TestCase):
    def test_solo_has_no_separate_handbook(self):
        self.assertFalse(any(name.upper().startswith("SOLO") for name in os.listdir(SKILLS_DIR)))
        for prompt in protocol.SOLO_START_PROMPTS.values():
            self.assertIn(prompt.lstrip("▶ "), core.AUTO_PROMPTS)

    def test_every_skill_file_stays_within_its_byte_budget(self):
        for base, budget in BUDGETS.items():
            for lang in ("en", "de"):
                name = skill_name(base, lang)
                with self.subTest(file=name):
                    self.assertLessEqual(size(name), budget, f"{name} is {size(name)} bytes, budget {budget}")
                    self.assertGreaterEqual(size(name), MIN_BYTES, name)

    def test_the_review_profiles_lost_more_than_half(self):
        """The trigger of the diet: 18.4 KB of review rules. They stay at less than half of that."""
        for lang in ("en", "de"):
            self.assertLess(size(skill_name("REVIEW_PROFILES", lang)), 18408 // 2)

    def test_no_private_paths_in_any_skill_file(self):
        for base in BUDGETS:
            for lang in ("en", "de"):
                text = read_skill(skill_name(base, lang)).lower()
                for word in ("/users/", "/home/", "~/"):
                    with self.subTest(file=skill_name(base, lang), word=word):
                        self.assertNotIn(word, text)

    def test_no_typographic_dashes_in_german_skill_files(self):
        for base in BUDGETS:
            text = read_skill(skill_name(base, "de"))
            self.assertNotIn("–", text, f"en-dash found in {base}.de.md")
            self.assertNotIn("—", text, f"em-dash found in {base}.de.md")


class ProportionalityBrakeTest(unittest.TestCase):
    """The brake against the review circus: real risk instead of the universe, no repeated full builds of one
    state, small things never block, trying something out stays local."""
    RULE_ONE = {
        "REVIEW_PROFILES.de.md": (
            "**Regel 1: Verhältnismäßigkeit, kein Prüf-Zirkus.**",
            "Prüfe das reale Risiko der Änderung, nicht das Universum",
            "Keine Mehrfach-Vollbuilds desselben Standes über Builder, Reviewer und Deployer",
            "Backup der betroffenen Daten, Einspielen, kurzer Live-Smoke",
            "keine Bestandslisten unberührter Ordner, keine Routen-Matrizen",
            "`STATUS: NACHBESSERUNG NÖTIG` nur bei echten Funktions-, Datenverlust-, Sicherheits-, Layout- oder "
            "Materialfehlern",
            "Formulierungswünsche in Nebendoku, Stilfragen und konstruierte Labor-Extremfälle",
            "blockieren nie, höchstens knapper `HINWEIS` unter `STATUS: ABGENOMMEN`",
            "schnell bauen, Basis-Check (baut, kein Crash, läuft), bei freigegebener Vorlage genau 1 kurzer blinder "
            "Vorlagen-Check (Perspektive, Proportionen, Alt-Flickwerk; auch in Spur 1), dann früh zeigen",
            "keine Härtungs- oder Release-Schleifen vor dem Nutzer-Go",
            "nach zwei Runden entscheidet der Nutzer"),
        "REVIEW_PROFILES.md": (
            "**Rule 1: proportionality, no review circus.**",
            "Check the real risk of the change, not the universe",
            "No repeated full builds of the same state across builder, reviewer and deployer",
            "backup of the affected data, apply, short live smoke",
            "no inventories of untouched folders, no route matrices",
            "`STATUS: REVISION NEEDED` only for real function, data-loss, security, layout or material defects",
            "wording wishes in side docs, style questions and constructed lab edge cases",
            "never block, at most a short `NOTE` under `STATUS: APPROVED`",
            "built fast, base check (builds, no crash, runs), with an approved template exactly 1 short blind template "
            "check (perspective, proportions, patched old build; also in Track 1), then show early",
            "no hardening or release loops before the user's go",
            "after two rounds the user decides"),
    }

    def test_rule_one_opens_the_review_profiles(self):
        for name, phrases in self.RULE_ONE.items():
            head = preamble(name)
            rule = paragraph(head, phrases[0])
            bold = re.findall(r"^\*\*[^*]+\*\*", head, re.M)
            with self.subTest(file=name):
                self.assertEqual(bold[0], phrases[0], "rule 1 is the first rule of the preamble")
                for phrase in phrases[1:]:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, rule)

    def test_track_one_is_wide_and_pragmatic(self):
        for name, lead, needs in (
                ("REVIEW_PROFILES.de.md", "**Spur 1 (kein Reviewer):**",
                 ("eindeutige Mini-Änderungen", "Konfig-Updates", "lokales Ausprobieren",
                  "Übernahme/Deploy geprüfter Stände mit Backup", "`SELBST-CHECK:`",
                  "Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen -> Spur 2")),
                ("REVIEW_PROFILES.md", "**Track 1 (no reviewer):**",
                 ("unambiguous mini changes", "config updates", "local tryouts",
                  "taking over or deploying reviewed states with a backup", "`SELF-CHECK:`",
                  "device, deletion, flash or permission safety checks -> Track 2"))):
            rule = paragraph(preamble(name), lead)
            for phrase in needs:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, rule)

    def test_handbook_carries_the_brake_as_r4_and_widens_track_one(self):
        for name, r4, branch3 in (
                ("SKILL.de.md",
                 ("**R4 Verhältnismäßig prüfen, kein Prüf-Zirkus.**", "Kurze Aufträge (Ziel, Grenzen, gezielte Checks)",
                  "keine Checklisten-Romane", "Abgenommene Stände bei Merge/Deploy nicht erneut voll testen",
                  "Backup + kurzer Live-Smoke", "Kleinkram und Doku-Nuancen blockieren nicht",
                  "„Ausprobieren“ = erst lokal scharfstellen, kein Release-Reflex"),
                 ("Konfig-Updates", "lokales Ausprobieren", "Übernahme/Deploy geprüfter Stände mit Backup",
                  "**Spur 1 (kein separates Review-Pane):** 1 Worker, `SELBST-CHECK:` am Ziel")),
                ("SKILL.md",
                 ("**R4 Review proportionately, no review circus.**", "Short tasks (goal, boundaries, targeted checks)",
                  "no checklist novels", "No new full test of approved states on merge/deploy",
                  "backup + short live smoke", "trifles and doc nuances never block",
                  "\"try it out\" = set it up locally first, no release reflex"),
                 ("config updates", "local tryouts", "taking over/deploying reviewed states with a backup",
                  "**Track 1 (no separate review pane):** 1 worker, `SELF-CHECK:` on target"))):
            text = read_skill(name)
            rule = [line for line in text.splitlines() if line.startswith("- **R4 ")]
            branch = [line for line in text[:text.index("## 1.")].splitlines() if line.startswith("3. **")]
            self.assertEqual((len(rule), len(branch)), (1, 1), name)
            for phrase in r4:
                with self.subTest(file=name, place="R4", phrase=phrase):
                    self.assertIn(phrase, rule[0])
            for phrase in branch3:
                with self.subTest(file=name, place="branch 3", phrase=phrase):
                    self.assertIn(phrase, branch[0])

    def test_task_template_is_short(self):
        for name, head in (("SKILL.de.md", "## 1. Ziel (berührte Bereiche, gezielte Checks)\n## 2. Grenzen\n"
                                           "## 3. Abschluss ($BUS_DIR/result-<name>.md; SELBST-CHECK)\n```"),
                           ("SKILL.md", "## 1. Goal (touched areas, targeted checks)\n## 2. Boundaries\n"
                                        "## 3. Completion ($BUS_DIR/result-<name>.md; SELF-CHECK)\n```")):
            self.assertIn(head, read_skill(name))

    def test_ops_guide_keeps_deploys_proportionate(self):
        for name, needs in (
                ("SYSTEM_AND_OPS.de.md", ("## 3. Deploy verhältnismäßig",
                                          "Gezieltes Backup der betroffenen Daten und ein kurzer Live-Smoke am Ziel reichen",
                                          "Keine Bestandslisten über fremde oder unberührte Ordner",
                                          "keine mehrfachen Vollbuilds desselben Standes bei einem Deploy")),
                ("SYSTEM_AND_OPS.md", ("## 3. Proportionate deploys",
                                       "A targeted backup of the affected data and a short live smoke on the target are enough",
                                       "No inventories of foreign or untouched folders",
                                       "no repeated full builds of the same state in one deploy"))):
            body = section(read_skill(name), needs[0])
            for phrase in needs[1:]:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, body)

    def test_design_guide_points_to_the_review_profiles_for_scope(self):
        for name, phrase in (("DESIGN_AND_CONTENT.de.md", "Prüfumfang und Verhältnismäßigkeit: `REVIEW_PROFILES.md`"),
                             ("DESIGN_AND_CONTENT.md", "Review scope and proportionality: `REVIEW_PROFILES.md`")):
            self.assertIn(phrase, read_skill(name).splitlines()[2])

    def test_web_ui_checks_changed_views_instead_of_everything(self):
        for name, needs in (("REVIEW_PROFILES.de.md", ("Geänderte Ansichten echt im Browser (Desktop und Mobil)",
                                                       "schneller Smoke der direkten Nachbarn",
                                                       "nicht jede Seite, jeden Link, jedes Formular")),
                            ("REVIEW_PROFILES.md", ("Changed views for real in the browser (desktop and mobile)",
                                                    "quick smoke of direct neighbours", "not every page, link and form"))):
            body = profile(name, "web-ui")
            for phrase in needs:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, body)
            self.assertNotIn("jedes interaktive Element", read_skill(name))
            self.assertNotIn("every interactive element", read_skill(name))


class ReviewProfilesTest(unittest.TestCase):
    """Every real protection rule stays, once and short, in the preamble; six profiles of 4 to 6 bullets."""

    def test_six_profiles_with_four_to_six_bullets(self):
        for name in ("REVIEW_PROFILES.md", "REVIEW_PROFILES.de.md"):
            text = read_skill(name)
            heads = re.findall(r"^## Profile?: (\S+)$", text, re.M)
            self.assertEqual(tuple(heads), PROFILES, name)
            for key in PROFILES:
                bullets = re.findall(r"^- ", profile(name, key), re.M)
                with self.subTest(file=name, profile=key):
                    self.assertGreaterEqual(len(bullets), 4)
                    self.assertLessEqual(len(bullets), 6)

    def test_protection_rules_stand_once_in_the_preamble(self):
        for name, rules in (
                ("REVIEW_PROFILES.de.md", {
                    "**Host-Schutz (Host-Rex-Server niemals stoppen):**": (
                        "`rex server stop`, `rex server restart`, `ah01 --park`", "eigene geprüfte Demo-PID per `kill`",
                        "`REX_SERVER` ohne `-S` ignoriert"),
                    "**Vorschau:**": (
                        "Bilder, Assets mit dem eigenen Bild- oder Lese-Werkzeug", "(`open`, `xdg-open`) öffnest du niemals ungefragt"),
                    "**Belegpflicht:**": (
                        "Nie raten", "nur mit echtem Messbeleg aus dem realen System",
                        "nie aus Bauchgefühl, Scanner-Hinweis, Web oder Doku", "Teil-Messungen nicht verallgemeinern",
                        "Messlücken kurz nennen", "`STATUS: ABGENOMMEN` nennt den geprüften Gegenstand",
                        "ein Dry-Run belegt keine Schreib-, Live- oder Fehlerpfade",
                        "statt Code-Vermutungen als Ursache zu verkaufen oder den Nutzer testen zu lassen"),
                    "**Echtes Material und Vorlagen-Treue:**": (
                        "sofort `RÜCKFRAGE`", "dünnem Prototyp-Bestand oder fremden Branchen",
                        "keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen",
                        "älteres Brainstorming nicht still wieder hineinmischen"),
                    "**Kritisch statt Abhaken:**": (
                        "gegen Nutzerziel, `brief.md`, `decisions.md` und das echte Produkt, auch gegen den Builder-Auftrag",
                        "doppelte Menüs, leblose Textwände", "**Blind-Sichtung bei Visuellem:**",
                        "zuerst nur die nackten Ergebnisbilder neben der freigegebenen Vorlage",
                        "ohne Bericht, Auftrag und Builder-Vergleichstafeln", "und urteilt über das Gesamtbild",
                        "erst danach folgen Bericht und Details",
                        "nie aus Standbildern oder 1-fps-Video als bestanden melden",
                        "offene Prüflücke für die Live-Sichtung des Nutzers"),
                    "**Technik und Gestaltung:**": (
                        "`scrollWidth`", "`design_and_copy`", "Profil `text`", "vor dem Veröffentlichen an den Nutzer"),
                }),
                ("REVIEW_PROFILES.md", {
                    "**Host safety (never stop the host Rex server):**": (
                        "`rex server stop`, `rex server restart`, `ah01 --park`", "own verified demo PID with `kill`",
                        "which ignores `REX_SERVER` without `-S`"),
                    "**Preview:**": (
                        "check images and assets with your own image or read tool", "Never open Preview or system viewers (`open`, `xdg-open`) unasked"),
                    "**Evidence first:**": (
                        "never guess", "only with real measured evidence from the live system",
                        "never from gut feel, a scanner hint, the web or docs", "Never over-generalize partial measurements",
                        "name measurement gaps briefly", "`STATUS: APPROVED` names the checked subject",
                        "a dry run never proves write, live or error paths",
                        "instead of selling code guesses as the cause or making the user test"),
                    "**Real material and template fidelity:**": (
                        "`QUESTION` at once", "thin prototype pool or unrelated industries",
                        "no staged dummy runs or \"no-tools\" shortcuts", "never silently mix earlier brainstorming back in"),
                    "**Critical, not box-ticking:**": (
                        "against the user's goal, `brief.md`, `decisions.md` and the real product, even against the builder task",
                        "duplicate menus, lifeless walls of text", "**Blind look for visuals:**",
                        "first sees only the bare result images next to the approved template",
                        "without report, task and builder comparison boards", "and judges the overall picture",
                        "report and details follow only after that",
                        "Never report motion feel, timing, game flow, sound or taste as passed from stills or 1-fps video",
                        "open review gap for the user's live look"),
                    "**Tech and design:**": (
                        "`scrollWidth`", "`design_and_copy`", "profile `text`", "to the user before publishing"),
                })):
            head = preamble(name)
            text = read_skill(name)
            for lead, phrases in rules.items():
                rule = paragraph(head, lead)
                with self.subTest(file=name, rule=lead):
                    self.assertEqual(text.count(lead), 1, "each protection rule stands once")
                for phrase in phrases:
                    with self.subTest(file=name, rule=lead, phrase=phrase):
                        self.assertIn(phrase, rule)

    def test_gallery_ban_left_the_preamble_for_the_code_lock(self):
        """gallery.require_conductor_for_gallery refuses --show and every writing --gallery action from a
        worker (exit 2), so the review profiles no longer repeat that ban as prose; the viewer rule stays."""
        for name in ("REVIEW_PROFILES.md", "REVIEW_PROFILES.de.md"):
            text = read_skill(name)
            for gone in ("ah01 --show", "populates the gallery", "befüllt ausschließlich der Dirigent"):
                with self.subTest(file=name, gone=gone):
                    self.assertNotIn(gone, text)
            self.assertIn("`xdg-open`", preamble(name))

    def test_research_profile_is_read_only_and_evidence_bound(self):
        for name, needs in (("REVIEW_PROFILES.de.md", ("Nur lesend", "echter Quelle", "Messlücken", "`RÜCKFRAGE`")),
                            ("REVIEW_PROFILES.md", ("Read-only", "real source", "measurement gaps", "`QUESTION`"))):
            body = profile(name, "research")
            for phrase in needs:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, body)

    def test_profiles_keep_their_specific_safeguards(self):
        for name, needs in (
                ("REVIEW_PROFILES.de.md", {
                    "code": ("`git status`/`git diff`", "Die zum Diff passenden Tests plus Basis-Check",
                             "Vor `STATUS: NACHBESSERUNG NÖTIG`: Befund real möglich?",
                             "Laborfall/Abwägung -> `HINWEIS`", "Tests abgeschwächt oder gelöscht?"),
                    "text": ("Fakten, Daten, Namen gegen die Quellen", "samt `--install-skill`",
                             "`STATUS: NACHBESSERUNG NÖTIG`", "`RÜCKFRAGE`"),
                    "web-ui": ("`RÜCKFRAGE`", "sauberer Zuschnitt und sichtbare Details",
                               "erst Nutzer-Sichtung, dann Härtung", "offene Prüflücke"),
                    "app-build": ("native Ziel-Laufzeit aus `brief.md`", "kein HTML- oder Canvas-Nachbau",
                                  "echte Screenshots oder Mitschnitte der laufenden App", "blockiert -> `RÜCKFRAGE`",
                                  "erst Nutzer-Sichtung, dann Härtung", "offene Prüflücke"),
                    "server-live": ("gezieltes Backup der betroffenen Dateien", "Irreversibles nur nach Freigabe",
                                    "echter Messbeleg vom Zielhost", "genauer Konfigurations-Diff", "Vorab-Prüfung",
                                    "nie auf Verdacht", "kurzer Live-Smoke von außen", "keine Voll-Inventur",
                                    "Rollback-Weg", "nie Geheimnisse im Klartext", "CMS", "Passwortmanager",
                                    "Bericht und Bus nur Eintragsname und Login-URL"),
                }),
                ("REVIEW_PROFILES.md", {
                    "code": ("`git status`/`git diff`", "Run the tests that fit the diff plus the base check",
                             "Before `STATUS: REVISION NEEDED`: can the finding occur in real use?",
                             "Lab case/trade-off -> `NOTE`", "Existing tests weakened or deleted?"),
                    "text": ("check facts, dates and names against the sources", "incl. `--install-skill`",
                             "`STATUS: REVISION NEEDED`", "`QUESTION`"),
                    "web-ui": ("`QUESTION`", "clean crop and visible detail",
                               "user look first, hardening second", "open review gap"),
                    "app-build": ("native target runtime from `brief.md`", "no HTML or canvas rebuild",
                                  "real screenshots or recordings of the running app", "blocked -> `QUESTION`",
                                  "user look first, hardening second", "open review gap"),
                    "server-live": ("targeted backup of the affected files", "irreversible steps only after approval",
                                    "measured evidence from the real host", "the exact configuration diff", "a pre-check",
                                    "never on a guess", "short live smoke from outside", "no full inventory",
                                    "rollback path", "never secrets in plain text", "CMS", "password manager",
                                    "report and bus get only the entry name and login URL"),
                })):
            for key, phrases in needs.items():
                body = profile(name, key)
                for phrase in phrases:
                    with self.subTest(file=name, profile=key, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_safeguards_repeated_in_profiles_stand_once_in_the_preamble(self):
        """v0.3.0 made room for the Track 1 gate: the release-notes, viewer and real-material bullets that
        repeated the preamble word for word left the code, text and web-ui profiles. The public text rule
        made room the same way: the staged-run ban left the app-build profile and the walls of text the text
        profile. The preamble always applies, so each rule still stands there, once."""
        for name, phrases in (
                ("REVIEW_PROFILES.de.md", ("Öffentliche Release Notes, README, Installationsanleitung: Profil `text`, "
                                           "vor dem Veröffentlichen an den Nutzer",
                                           "(`open`, `xdg-open`) öffnest du niemals ungefragt",
                                           "keine gestellten Scheinläufe oder „No-Tools“-Abkürzungen",
                                           "leblose Textwände", "ist `STATUS: NACHBESSERUNG NÖTIG`")),
                ("REVIEW_PROFILES.md", ("Public release notes, README and install guides: profile `text`, to the user "
                                        "before publishing",
                                        "Never open Preview or system viewers (`open`, `xdg-open`) unasked",
                                        "no staged dummy runs or \"no-tools\" shortcuts",
                                        "lifeless walls of text", "is `STATUS: REVISION NEEDED`"))):
            head, text = preamble(name), read_skill(name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, head)
            for gone in ("Release Notes nie nebenbei", "Bilder im Ergebnis selbst ansehen", "Echtes Material und Aufnahmen",
                         "Never publish release notes on the side", "View images in the result yourself",
                         "Real material and real captures"):
                with self.subTest(file=name, gone=gone):
                    self.assertNotIn(gone, text)


class PublicTextReviewTest(unittest.TestCase):
    """A public text page went live with a cryptic, context-free sentence at the top: only a tech review ran, and the
    re-review checked just the legal diff. Unclear public sentences are a defect, not style; the re-check of open
    defects never replaces one full read of the finished visible text as a visitor for clarity, in the language role
    of [roles]."""
    RULE_ONE = {
        "REVIEW_PROFILES.de.md": ("blockieren nie, höchstens knapper `HINWEIS` unter `STATUS: ABGENOMMEN`",
                                  "unverständliche oder kontextlose Sätze öffentlicher Seiten sind Mangel",
                                  "Nachprüfung nur der offenen Mängel (öffentliche Textseiten: plus Gesamttext)"),
        "REVIEW_PROFILES.md": ("never block, at most a short `NOTE` under `STATUS: APPROVED`",
                               "unclear or context-free sentences on public pages are a defect",
                               "Re-checks cover only the open defects (public text pages: plus the full text)"),
    }
    PROFILES = {
        "REVIEW_PROFILES.de.md": {
            "web-ui": ("öffentliche Textseiten: ganzen sichtbaren Text als Besucher auf Verständlichkeit lesen", "Sprach-Rolle nach `[roles]`"),
            "text": ("Nach Nachbesserungen den fertigen Gesamttext neu auf Verständlichkeit lesen, nicht nur den Diff",),
        },
        "REVIEW_PROFILES.md": {
            "web-ui": ("public text pages: read the whole visible text as a visitor for clarity", "language role per `[roles]`"),
            "text": ("After revisions read the finished full text again for clarity, not just the diff",),
        },
    }
    GUIDE = {
        "DESIGN_AND_CONTENT.de.md": {
            5: ("unverständliche, kryptische, kontextlose Sätze, falsche Referenzen sind `STATUS: NACHBESSERUNG NÖTIG`",),
            6: ("Textseiten auch nach Nachbesserungen ganz als Besucher mit der Sprach-Rolle aus `[roles]` gegenlesen, "
                "nie nur den Diff", "Ungesehenes oder Ungelesenes nie nur auf Technik-`STATUS: ABGENOMMEN`"),
        },
        "DESIGN_AND_CONTENT.md": {
            5: ("unclear, cryptic or context-free sentences, wrong references are `STATUS: REVISION NEEDED`",),
            6: ("read text pages in full as a visitor with the language role from `[roles]`, after revisions too, "
                "never just the diff", "never ship unseen or unread work live on a tech-only `STATUS: APPROVED`"),
        },
    }

    def test_rule_one_makes_unclear_public_sentences_a_defect_and_keeps_the_full_read(self):
        for name, (brake, defect, recheck) in self.RULE_ONE.items():
            rule = paragraph(preamble(name), "**Regel 1:" if name.endswith(".de.md") else "**Rule 1:")
            with self.subTest(file=name):
                self.assertIn(defect, rule)
                self.assertIn(recheck, rule)
                self.assertLess(rule.index(brake), rule.index(defect), "the exception follows the style brake")

    def test_web_ui_and_text_profiles_read_the_finished_full_text(self):
        for name, needs in self.PROFILES.items():
            for key, phrases in needs.items():
                body = profile(name, key)
                for phrase in phrases:
                    with self.subTest(file=name, profile=key, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_design_guide_reads_the_full_text_before_deploy(self):
        for name, sections in self.GUIDE.items():
            text = read_skill(name)
            for number, phrases in sections.items():
                body = section(text, f"## {number}.")
                for phrase in phrases:
                    with self.subTest(file=name, section=number, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_public_text_rule_stays_generic(self):
        for base in ("REVIEW_PROFILES", "DESIGN_AND_CONTENT"):
            for lang in ("en", "de"):
                text = read_skill(skill_name(base, lang)).lower()
                for word in ("datenschutz", "claude", "codex", "gpt-"):
                    with self.subTest(file=skill_name(base, lang), word=word):
                        self.assertNotIn(word, text)


class CopyGateTest(unittest.TestCase):
    """A short profile text took six versions: every criticism became a longer task with required content, bans and finished
    sentences for all fields at once, and reviewers filed tone and weight under style. Copy now starts with one core
    field, its tasks stay lean, and tone, weight and the picture of the person or company are real defects."""
    RULE_ONE = {
        "REVIEW_PROFILES.de.md": ("unverständliche oder kontextlose Sätze öffentlicher Seiten sind Mangel",
                                  "in Profil-, Über-uns- und Werbetexten (Profil `text`) auch ein falsches Bild der "
                                  "Person/Firma, falsche Gewichtung oder schiefer Ton (`STATUS: NACHBESSERUNG NÖTIG`, "
                                  "kein Stil-`HINWEIS`)"),
        "REVIEW_PROFILES.md": ("unclear or context-free sentences on public pages are a defect",
                               "in profile, about-us and promotional copy (profile `text`) so are a false picture of the "
                               "person/company, wrong weight or an off tone (`STATUS: REVISION NEEDED`, not a style `NOTE`)"),
    }
    READER = {
        "REVIEW_PROFILES.de.md": ("Stimmt das Bild der Person oder Firma, die Gewichtung und der Ton?",
                                  "Würde ein echter Leser das ernst nehmen?", "Doppelte Einstiege, überladene Absätze",
                                  "auch gegen den Auftrag", "`STATUS: NACHBESSERUNG NÖTIG`"),
        "REVIEW_PROFILES.md": ("Are the picture of the person or company, the weight and the tone right?",
                               "Would a real reader take it seriously?", "Duplicate openings, overloaded paragraphs",
                               "even against the task", "`STATUS: REVISION NEEDED`"),
    }
    GUIDE = {
        "DESIGN_AND_CONTENT.de.md": {
            "- **Erst ein Kernfeld bei Texten:**": (
                "Profil-, Über-uns- oder Werbetexten", "zuerst genau **1 zentrales Textfeld** in einer Sprache zeigen und "
                "freigeben lassen", "erst danach weitere Felder, Übersetzungen, Vorschaukarten"),
            "- **Schlanke Textaufträge statt Checklisten-Diktat:**": (
                "Nutzerziel, Leser, Fakten- und Stimmquelle, echte Tabus",
                "ohne vorformulierte Sätze, Absatz-Korsette, lange Verbotslisten",
                "Kritik am freigegebenen Text: kleinste Korrektur statt Neuschrieb",
                "Nach zwei abgelehnten Fassungen derselben Sache erst mit dem Nutzer Richtung und Beispielabsatz klären",
                "statt die nächste längere Verbotsliste zu schreiben"),
        },
        "DESIGN_AND_CONTENT.md": {
            "- **One core field first for copy:**": (
                "profile, about-us or promotional copy", "show exactly **1 central text field** in one language and get it "
                "approved first", "only then further fields, translations, preview cards"),
            "- **Lean copy tasks, no checklist dictation:**": (
                "user goal, reader, source for facts and voice, real taboos",
                "without pre-written sentences, paragraph corsets, long lists of bans",
                "Criticism of approved copy: smallest fix, no rewrite",
                "After two rejected versions of the same thing first settle direction and a sample paragraph with the user",
                "instead of writing the next, longer list of bans"),
        },
    }
    HANDBOOK = {
        "SKILL.de.md": ("bei Texten erst 1 Kernfeld in 1 Sprache",
                        "dann `--correction` (stellt direkt zu, Worker quittiert per `--ack`)"),
        "SKILL.md": ("for copy 1 core field in 1 language first",
                     "then `--correction` (delivers at once, the worker confirms with `--ack`)"),
    }

    def test_rule_one_makes_picture_weight_and_tone_of_copy_a_defect(self):
        for name, (public, copy) in self.RULE_ONE.items():
            rule = paragraph(preamble(name), "**Regel 1:" if name.endswith(".de.md") else "**Rule 1:")
            with self.subTest(file=name):
                self.assertIn(copy, rule)
                self.assertLess(rule.index(public), rule.index(copy), "it extends the exception for public pages")

    def test_text_profile_reads_as_a_real_reader(self):
        for name, phrases in self.READER.items():
            bullet = [line for line in profile(name, "text").splitlines() if phrases[0] in line]
            self.assertEqual(len(bullet), 1, name)
            for phrase in phrases[1:]:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, bullet[0])

    def test_design_guide_starts_copy_with_one_field_and_lean_tasks(self):
        for name, rules in self.GUIDE.items():
            gate = section(read_skill(name), "## 1.")
            for lead, phrases in rules.items():
                bullet = [line for line in gate.splitlines() if line.startswith(lead)]
                self.assertEqual(len(bullet), 1, (name, lead))
                for phrase in phrases:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, bullet[0])

    def test_handbook_names_the_core_field_and_the_direct_correction(self):
        for name, (field, correction) in self.HANDBOOK.items():
            text = read_skill(name)
            for lead, phrase in (("5. **", field), ("- **R6 ", correction)):
                line = [row for row in text.splitlines() if row.startswith(lead)]
                with self.subTest(file=name, phrase=phrase):
                    self.assertEqual(len(line), 1)
                    self.assertIn(phrase, line[0])

    def test_the_rules_stay_generic(self):
        for base in BUDGETS:
            for lang in ("en", "de"):
                text = read_skill(skill_name(base, lang)).lower()
                for word in ("linkedin", "m01n", "business", "forensi"):
                    with self.subTest(file=skill_name(base, lang), word=word):
                        self.assertNotIn(word, text)


class HandbookTest(unittest.TestCase):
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

    def test_handbooks_open_with_the_main_job_and_keep_model_choice_as_a_tool(self):
        """The main job stands above the decision tree: the user's current task verbatim at the top of brief.md
        and in every task, never rebuilt, brief and board switched at once on a change of topic, every result
        judged met yes or no. Chapter 4 keeps the model choice as a duty without calling it the main job, and
        chapter 5 locks approval after a fix and keeps unchecked copy out of the chat."""
        for name, lead, main, tree, model, lock in (
                ("SKILL.de.md", "**Hauptaufgabe:**",
                 ("aktuelle Nutzeraufgabe wörtlich, unverfälscht oben in `brief.md` und jeden Auftrag",
                  "nichts eigenmächtig umbauen/umdichten", "Themenwechsel: `brief.md`/`board.md` sofort umstellen",
                  "Jedes Ergebnis selbst hart prüfen: Aufgabe erfüllt, ja/nein?"),
                 "## Aufgabe kommt rein", ("**Modellwahl (Pflicht):**", "nie Client-Defaults"),
                 ("**Abnahme-Sperre:** „abgenommen“ erst nach neuer Prüfung",
                  "Texte/Entwürfe nie ungeprüft in den Chat")),
                ("SKILL.md", "**Main job:**",
                 ("pass on the user's current task verbatim, unaltered, at the top of `brief.md` and every task",
                  "never rebuild or rewrite it on your own", "topic change: switch `brief.md`/`board.md` at once",
                  "Check every result yourself, hard: task met, yes/no?"),
                 "## Task arrives", ("**Model choice (required):**", "never coast on client defaults"),
                 ("**Acceptance lock:** \"approved\" only after a fresh check",
                  "never post unchecked copy/drafts in chat"))):
            text = read_skill(name)
            with self.subTest(file=name):
                rule = paragraph(text, lead)
                self.assertLess(text.index(lead), text.index(tree), "the main job stands above the decision tree")
                self.assertEqual(text.count(lead), 1, "one main job only")
                for phrase in main:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, rule)
                roles = section(text, "## 4.")
                self.assertTrue(roles.splitlines()[2].startswith(model[0]), roles.splitlines()[2])
                self.assertIn(model[1], roles)
                for old in ("**Hauptaufgabe:** zuschneiden", "**Core job:**"):
                    self.assertNotIn(old, text)
                review = section(text, "## 5.")
                for phrase in lock:
                    with self.subTest(file=name, phrase=phrase):
                        self.assertIn(phrase, review)

    def test_r6_protects_running_workers_before_every_intervention(self):
        """A conductor sent keys into a worker it had not read: the watch runs in the background, the current
        output of the target pane is read before every intervention, and only a proven wrong track is stopped
        with Esc. All three stand in R6, in this order; chapter 6 keeps the read command."""
        for name, watch, read, stop in (
                ("SKILL.de.md", "`ah01 --watch` im Hintergrund",
                 "vor jedem Eingriff aktuelle Ausgabe des Ziel-Panes lesen",
                 "belegter Irrweg: `--send-key <name> esc` stoppen"),
                ("SKILL.md", "Background `ah01 --watch`",
                 "before every intervention read the target pane's current output",
                 "proven off track: stop with `--send-key <name> esc`")):
            text = read_skill(name)
            line = [row for row in text.splitlines() if row.startswith("- **R6 ")]
            with self.subTest(file=name):
                self.assertEqual(len(line), 1)
                for phrase in (watch, read, stop):
                    self.assertIn(phrase, line[0])
                self.assertLess(line[0].index(watch), line[0].index(read))
                self.assertLess(line[0].index(read), line[0].index(stop), "read first, then stop")
                self.assertIn("`--read <name> --lines 40`", section(text, "## 6."))

    def test_handbooks_use_the_built_in_worktree_commands(self):
        for name in ("SKILL.md", "SKILL.de.md"):
            text = read_skill(name)
            with self.subTest(file=name):
                self.assertIn("`--spawn <name> --worktree`", text)
                self.assertIn("`--worktree remove <name>`", text)
                self.assertNotIn("git worktree add", text, "the manual chain is replaced by --worktree")

    def test_handbooks_encode_the_core_gates(self):
        checks = {
            "SKILL.md": (
                r"never piggyback", r"Disjoint work in parallel, then cross-model review", r"overrides any serial .*handover\.md",
                r"no separate review pane", r"unambiguous mini changes", r"SELF-CHECK:",
                r"real-target gate", r"verified after switching", r"never fall back to `localhost`",
                r"forbids .*only reviewer checks on paper plans", r"1 real reference page", r"ah01 --show",
                r"design_and_copy", r"inspect rendered pages yourself", r"Template fidelity",
                r"Post-handover visual gate", r"never ship an unseen design, UI or content package",
                r"tech-only `APPROVED`", r"no blind fan-out on half-read templates or an unchecked reading",
                r"Capture user templates in full \(never guess from file heads",
                r"Before a variant fan-out mirror frame \+ direction, get a go \(`decisions\.md`\)",
                r"Reading to decide: yours", r"check header", r"R1 & show",
                r"local reversible logic fix \+ target test \(exclusions: review profiles\)", r"Unclear/failure -> Track 2",
                r"disabled, missing, over quota or lacking a tool", r"drop when done/waiting",
                r"end turn without timer", r"last Q&A", r"Pi harness only", r"0 ▲` = new direction",
                r"ask before global launchers/settings/hooks/skills", r"Never recommend compaction",
            ),
            "SKILL.de.md": (
                r"kein Huckepack-Parken", r"Dateifremdes parallel, dann Cross-Model-Review",
                r"Dateikonflikte prüfen \(Vorrang vor `handover\.md`\)", r"kein separates Review-Pane", r"eindeutige Mini-Änderungen",
                r"SELBST-CHECK:", r"Echtes-Ziel-Gate", r"nach dem Umschalten geprüft wurde",
                r"niemals auf `localhost` aus", r"verbietet .*nur Reviewer-Prüfungen auf Papierplänen",
                r"1 echte Referenzseite", r"ah01 --show", r"design_and_copy", r"Seiten gerendert selbst sichten",
                r"Vorlagen-Treue", r"Sichtprüfungs-Sperre nach Handover", r"nie Ungesehenes nur auf",
                r"Technik-`ABGENOMMEN`", r"kein blinder Fan-out auf halb gelesenen Vorlagen oder ungeprüfter Auslegung",
                r"Nutzer-Vorlagen ganz erfassen \(nie aus Dateiköpfen raten",
                r"Vor Varianten-Fan-out Rahmen \+ Richtung spiegeln \+ Go \(`decisions\.md`\)",
                r"Lesen zum Entscheiden: deins", r"Kopf prüfen", r"R1 & zeigen",
                r"lokaler reversibler Logik-Fix \+ Zieltest \(Ausschlüsse: Prüfprofile\)", r"Unklar/Fehlschlag -> Spur 2",
                r"deaktiviert, fehlt, Quota, Werkzeug", r"bei Abschluss/Warten weg", r"Turn ohne Timer beenden",
                r"letzte Frage \+ Antwort", r"nur Pi-Harness", r"0 ▲` = neue Richtung",
                r"globale Starter/Settings/Hooks/Skills nur nach Rückfrage", r"Nie Komprimierung empfehlen",
            ),
        }
        for name, patterns in checks.items():
            text = read_skill(name)
            for pattern in patterns:
                with self.subTest(file=name, pattern=pattern):
                    self.assertRegex(text, re.compile(pattern, re.IGNORECASE | re.DOTALL))

    def test_decision_tree_in_both_languages(self):
        for name, markers in (
                ("SKILL.md", ("## Task arrives -> Which branch?", "1. **Start", "2. **Question", "3. **Routine",
                              "4. **Other code", "5. **Website, UI, design", "Read `DESIGN_AND_CONTENT.md` first",
                              "6. **Context near limit or handover active**")),
                ("SKILL.de.md", ("## Aufgabe kommt rein -> Welcher Fall?", "1. **Start", "2. **Rückfrage",
                                 "3. **Routine", "4. **Übriger Code", "5. **Website, UI, Design",
                                 "ZUERST `DESIGN_AND_CONTENT.md` lesen", "(Paket: `DESIGN_AND_CONTENT.de.md`)",
                                 "6. **Kontext nahe Limit oder Handover aktiv**"))):
            head = read_skill(name)[:read_skill(name).index("## 1.")]
            for marker in markers:
                with self.subTest(file=name, marker=marker):
                    self.assertIn(marker, head)

    def test_handbook_wording_that_stays(self):
        expected = {
            "SKILL.md": (
                "or when asked to orchestrate agents", "research (Track 2)", "longer copy (Track 2)",
                "agreed target from `brief.md`", "real build/check/preview path", "`$BUS_DIR/decisions.md` verbatim",
                "destructive/product -> `[?]`", "1 line/task; re-read before acting",
                "BRIEF: $BUS_DIR/brief.md\nDECISIONS: $BUS_DIR/decisions.md",
                "**Base check** (always:", "**Area checks** (touched areas only)", "**Full run** (core changes, before release",
            ),
            "SKILL.de.md": (
                "oder auf Wunsch", "Rückfrage, kurze Auskunft, Entscheidung", "Recherche (Spur 2)",
                "größere Texte (Spur 2)", "das vereinbarte Ziel aus `brief.md`", "echter Build-/Prüf-/Vorschauweg",
                "`$BUS_DIR/decisions.md` wörtlich", "destruktiv/Produkt -> `[?]`", "1 Zeile/Aufgabe; vor dem Handeln neu lesen",
                "STECKBRIEF: $BUS_DIR/brief.md\nENTSCHEIDUNGEN: $BUS_DIR/decisions.md", "Fragen klären (`decisions.md`)",
                "**Basis-Check** (immer:", "**Bereichs-Checks** (nur Berührtes)", "**Gesamtlauf** (Kern-Umbau, vor Release",
            ),
        }
        for name, phrases in expected.items():
            text = read_skill(name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, text)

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

    def test_handbooks_keep_the_handover_without_brief_and_decisions(self):
        """The handover file stays lean: brief.md and decisions.md are not copied into it (both languages)."""
        self.assertIn("ohne `brief.md`/`decisions.md`", read_skill("SKILL.de.md"))
        self.assertRegex(read_skill("SKILL.md"), r"never copy `brief\.md`/`decisions\.md`")

    def test_handbooks_split_the_handover_and_keep_spawn_notes_out_of_the_chat(self):
        """The handover file keeps the system state apart from what the user knows (seen, not explained yet, last
        question with its answer); the one sentence per spawn goes to the board, not into the chat."""
        for name, handover, spawn in (
                ("SKILL.de.md", ("Systemstand (Fokus, Worker, Offenes, `$REX_BLOCK`)",
                                 "Nutzer-Wissensstand (gesehen/unerklärt, letzte Frage + Antwort)"),
                 "1 Satz/Start: Agent, Modell, Stufe, Grund ins Board statt Chat."),
                ("SKILL.md", ("system state (focus, workers, open items, `$REX_BLOCK`)",
                              "what the user knows (seen/unexplained, last Q&A)"),
                 "1 sentence/spawn: agent, model, level, why in the board; in chat only when asked.")):
            text = read_skill(name)
            hygiene = text[text.index("## 8."):text.index("## 9.")]
            roles = text[text.index("## 4."):text.index("## 5.")]
            with self.subTest(file=name):
                for phrase in handover:
                    self.assertIn(phrase, hygiene)
                self.assertLess(hygiene.index(handover[0]), hygiene.index(handover[1]))
                self.assertIn(spawn, roles)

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


class VendorChoiceTest(unittest.TestCase):
    """A vendor question looked like a short lookup, so conductors answered it from memory or from price pages. The
    handbook now takes it out of that branch and sends a research scout at once; the research profile says what the
    scout has to check. The client's own slash commands stay out of ah01."""
    BRANCH = {
        "SKILL.de.md": ("**Ausnahme Anbieterwahl** (externe/bezahlte Dienste, APIs)",
                        "nie aus dem Gedächtnis, kurzem Nachlesen oder Preisseiten",
                        "sofort lesender `research`-Scout nach `[roles]`", "kritischer Vergleich, Negativ-Recherche",
                        "breiter Praxistest an echten Randfällen vor Konto/Geld/Codebau",
                        "(`REVIEW_PROFILES.md`, Profil `research`)"),
        "SKILL.md": ("**Exception vendor choice** (external/paid services, APIs)",
                     "never from memory, a quick read of your own or price pages",
                     "at once a read-only `research` scout per `[roles]`", "critical comparison, search for failures",
                     "broad practical test on real edge cases before account/money/code",
                     "(`REVIEW_PROFILES.md`, profile `research`)"),
    }
    READING = {"SKILL.de.md": "Lesen zum Entscheiden: deins, außer Anbieterwahl (Fall 2).",
               "SKILL.md": "Reading to decide: yours, except vendor choice (branch 2)."}
    LOCK = {"SKILL.de.md": ("**Immer strikt in ah01 bleiben:** nie client-eigene Slash-Commands (", ") empfehlen."),
            "SKILL.md": ("**Always stay strictly in ah01:** never recommend the client's own slash commands (", ").")}
    COMMANDS = "`/learn`, `/compact`, `/teamwork`, `/plan`, `/goal`, `/boost`"
    PROFILE = {
        "REVIEW_PROFILES.de.md": (
            "**Anbieter- und Dienstwahl:**", "mehrere ernsthafte Alternativen",
            "Zuverlässigkeit und Eignung vor billig/kostenlos", "Gezielte Negativ-Recherche", "reale Ausfälle",
            "Entwickler-Kritik (Issues, Foren, unabhängige Tests)", "regionale/sprachliche Eignung",
            "Kostenfallen (Mindestaufladung, bezahlte Fehler-Requests, Verfall, Erstattung)", "Seriosität",
            "Hersteller- und Preisseiten sind kein Qualitätsbeleg",
            "Vor Konto/Einzahlung und Codebau einen breiten Praxistest über echte Projekt- und Randfälle gegen reale "
            "Ergebnisse", "früher Datenmüll oder Fehlregionen = durchgefallen, kein Patch-Fall"),
        "REVIEW_PROFILES.md": (
            "**Vendor and service choice:**", "several serious alternatives", "reliability and fit before cheap/free",
            "Search specifically for the negative", "real outages",
            "developer criticism (issues, forums, independent tests)", "regional/language fit",
            "cost traps (minimum top-up, billed failed requests, expiry, refunds)", "trustworthiness",
            "vendor and price pages are no proof of quality",
            "Before any account/deposit and code, define a broad practical test on real project and edge cases against "
            "real results", "early junk data or wrong regions = failed, not a case for patching"),
    }

    def test_the_lookup_branch_sends_vendor_questions_to_a_scout(self):
        for name, phrases in self.BRANCH.items():
            text = read_skill(name)
            branch = [line for line in text[:text.index("## 1.")].splitlines() if line.startswith("2. **")]
            self.assertEqual(len(branch), 1, name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, branch[0])
            r2 = [line for line in text.splitlines() if line.startswith("- **R2 ")]
            with self.subTest(file=name, place="R2"):
                self.assertIn(self.READING[name], r2[0])

    def test_the_client_commands_stay_out_next_to_the_compaction_ban(self):
        for name, (lead, end) in self.LOCK.items():
            text = read_skill(name)
            branch = [line for line in text[:text.index("## 1.")].splitlines() if line.startswith("6. **")]
            with self.subTest(file=name):
                self.assertEqual(len(branch), 1)
                self.assertIn(lead + self.COMMANDS + end, branch[0])

    def test_the_research_profile_says_what_to_check(self):
        for name, phrases in self.PROFILE.items():
            bullet = [line for line in profile(name, "research").splitlines() if line.startswith("- " + phrases[0])]
            self.assertEqual(len(bullet), 1, name)
            for phrase in phrases[1:]:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, bullet[0])


class OwnMeansTest(unittest.TestCase):
    """A conductor asked the user for lists and screenshots although it had API access and a browser worker. R3, the rule
    on asking, now sends it to its own means first and names where the browser stops."""
    NEEDS = {
        "SKILL.de.md": ("**Eigene Mittel zuerst:**", "vor jeder Bitte um Daten, Listen, Screenshots oder Web-Klicks",
                        "eigene APIs, Zugänge, Skripte und Browser-/Computer-Use-Worker laut `[roles]` ausschöpfen",
                        "Stopp vor Login, 2FA, CAPTCHA, irreversiblen Klicks", "Nutzer nur bei echter Sperre"),
        "SKILL.md": ("**Own means first:**", "before asking for data, lists, screenshots or web clicks",
                     "exhaust your own APIs, credentials, scripts and browser/computer use workers per `[roles]`",
                     "stop before login, 2FA, CAPTCHA, irreversible clicks", "involve the user only at a real block"),
    }

    def test_r3_sends_the_conductor_to_its_own_means_first(self):
        for name, phrases in self.NEEDS.items():
            text = read_skill(name)
            r3 = [line for line in text.splitlines() if line.startswith("- **R3 ")]
            self.assertEqual(len(r3), 1, name)
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, r3[0])
            self.assertEqual(text.count(phrases[0]), 1, name)


class ConductorGuardsTest(unittest.TestCase):
    """A conductor viewed dozens of images itself, showed the user images the review had rejected and ran one model several
    times in parallel; another made up visual concepts itself and started its own model against the user's wish. The handbook
    names all of it in the chapters on core rules, roles and gallery, the design guide repeats the gallery lock where the
    gallery is explained."""
    HANDBOOK = {
        "SKILL.de.md": {
            "## 1.": ("Konzept-, Ideen-, visuelle Entwürfe: an Worker, nie selbst zusammenreimen",
                      "sie denken aus echten Quellen selbst, statt Vorgekautes abzuzeichnen",
                      "Große Bild-, Medien-, Archiv-Suchen: an Worker statt Dutzende Dateien in den eigenen Kontext",
                      "finale Favoriten, Stichproben selbst sichten"),
            "## 4.": ("**Modellvielfalt:** parallele Such-, Auswahl-, Prüfläufe",
                      "passende aktive Modelle nach `[roles]` über Anbieter mischen", "nie nur eines oder das eigene mehrfach",
                      "auch einzelne Entwürfe, Suchen nie reflexartig ans eigene Modell",
                      "Nutzer will ein anderes Modell oder lehnt eines ab: sofort wechseln, nicht diskutieren"),
            "## 5.": ("**Galerie-Sperre:** Abgelehntes/Aussortiertes nie per `--show` zeigen oder als Vorschlag durchwinken",
                      "auch nicht bei leeren Händen", "erst nachbessern oder neu suchen lassen")},
        "SKILL.md": {
            "## 1.": ("Concepts, ideas, visual drafts: to workers, never made up yourself",
                      "they think from the real sources instead of copying pre-chewed ideas",
                      "Large image, media, archive searches: to workers, not dozens of files into your own context",
                      "inspect final favorites, samples yourself"),
            "## 4.": ("**Model mix:** parallel search, selection, review runs",
                      "mix suitable active models per `[roles]` across vendors", "never just one or your own several times",
                      "single drafts, searches never to your own model by reflex either",
                      "user wants a different model or objects to one: switch at once, no arguing"),
            "## 5.": ("**Gallery lock:** never `--show` rejected/sorted-out results or wave them through as a proposal",
                      "even when empty-handed", "have them fixed or searched anew first")},
    }
    GUIDE = {
        "DESIGN_AND_CONTENT.de.md": ("**Galerie-Sperre:** Bei `STATUS: NACHBESSERUNG NÖTIG`",
                                     "Abgelehntes oder Aussortiertes nie trotzdem zeigen oder als Vorschlag durchwinken",
                                     "auch nicht bei leeren Händen", "erst nachbessern oder neu suchen lassen"),
        "DESIGN_AND_CONTENT.md": ("**Gallery lock:** on `STATUS: REVISION NEEDED`",
                                  "never show rejected or sorted-out results anyway or wave them through as a proposal",
                                  "even when empty-handed", "have them fixed or searched anew first"),
    }

    def test_handbook_names_each_guard_once_in_its_chapter(self):
        for name, chapters in self.HANDBOOK.items():
            text = read_skill(name)
            for chapter, phrases in chapters.items():
                for phrase in phrases:
                    with self.subTest(file=name, chapter=chapter, phrase=phrase):
                        self.assertIn(phrase, section(text, chapter))
                        self.assertEqual(text.count(phrase), 1)

    def test_drafts_and_media_searches_stand_with_the_rule_on_delegation(self):
        for name, chapters in self.HANDBOOK.items():
            r2 = [line for line in read_skill(name).splitlines() if line.startswith("- **R2 ")]
            for phrase in chapters["## 1."]:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, r2[0])

    def test_design_guide_locks_the_gallery(self):
        for name, phrases in self.GUIDE.items():
            for phrase in phrases:
                with self.subTest(file=name, phrase=phrase):
                    self.assertIn(phrase, section(read_skill(name), "## 7."))


class RolesByAbilityTest(unittest.TestCase):
    """One agent stood first with "no quota" and everything visual, so a conductor of that kind sent all design work to
    itself. The chapter on roles lists abilities only, and concepts and image generation have more than one agent."""
    ROLES = {
        "SKILL.de.md": {"agy": ("Bilderzeugung", "Design-/UX-/Inhalts-Review", "Englisch"),
                        "claude": ("Code", "Builds", "Konzepte", "Prosa/Deutsch", "keine Bilderzeugung"),
                        "codex": ("Backend", "Infra", "Code-/Sicherheits-Review", "Bilderzeugung", "Konzepte",
                                  "kein Dirigent (nur Pi-Harness)")},
        "SKILL.md": {"agy": ("image generation", "design/UX/content review", "English"),
                     "claude": ("code", "builds", "concepts", "prose", "no image generation"),
                     "codex": ("backend", "infra", "code/security review", "image generation", "concepts",
                               "not conductor (Pi harness only)")},
    }

    def test_each_agent_is_listed_by_its_abilities(self):
        for name, agents in self.ROLES.items():
            chapter = section(read_skill(name), "## 4.")
            for agent, abilities in agents.items():
                entry = re.findall(rf"\*\*`{agent}`\*\*: ([^\n]*?)(?=; \*\*`|\.\n)", chapter)
                with self.subTest(file=name, agent=agent):
                    self.assertEqual(len(entry), 1, "one entry, without a remark between name and abilities")
                    listed = re.split(r"[,;] ", entry[0])
                    for ability in abilities:
                        self.assertIn(ability, listed)

    def test_no_agent_is_favoured_by_its_quota(self):
        for name, remark in (("SKILL.de.md", "ohne Quota"), ("SKILL.md", "no quota")):
            with self.subTest(file=name):
                self.assertNotIn(remark, read_skill(name))


class WorkerNamesTest(unittest.TestCase):
    """The handbook had shortened the worker name to `N` and `<n>`, so conductors numbered their panes 1, 2, 3. The
    placeholder is `<name>` everywhere, and the step that writes the task file says what such a name looks like."""
    RULE = {
        "SKILL.de.md": ("2. **Beauftragen.** ",
                        "`<name>` immer kurz und sprechend (`audit-web`, `review-api`), nie eine Nummer wie `1` oder `2`"),
        "SKILL.md": ("2. **Brief.** ",
                     "`<name>` is always short and descriptive (`audit-web`, `review-api`), never a number like `1` or `2`"),
    }
    COMMANDS = ("--send-key <name> esc", "task-<name>.md", "--spawn <name> --worktree", "--worktree check <name>",
                "--worktree remove <name>", "--read <name> --lines 40", "result-<name>.md", "ah01 --spawn <name> --kind",
                "ah01 --prompt <name> --wait", "ah01 --close <name>")
    # A bare N after a command that takes a worker, or <n> anywhere but in the id of a correction (C<n>).
    NUMBERED = re.compile(r"(?<!C)<[nN]>|--(?:spawn|close|prompt|read|send-key|worktree (?:check|remove)) N\b"
                          r"|\b(?:task|result|wt)-N\b")

    def test_the_rule_on_names_stands_where_the_task_is_written(self):
        for name, (lead, rule) in self.RULE.items():
            text = read_skill(name)
            step = [line for line in section(text, "## 2.").splitlines() if line.startswith(lead)]
            with self.subTest(file=name):
                self.assertEqual(len(step), 1)
                self.assertIn(rule, step[0])
                self.assertEqual(text.count(rule), 1)

    def test_every_command_names_the_worker(self):
        for name in self.RULE:
            text = read_skill(name)
            for command in self.COMMANDS:
                with self.subTest(file=name, command=command):
                    self.assertIn(command, text)

    def test_no_guide_and_no_help_shortens_the_worker_name_to_a_number(self):
        for sample in ("--spawn N --kind", "task-<n>.md", "--worktree check N"):
            self.assertRegex(sample, self.NUMBERED)
        self.assertNotRegex("a correction (C<n>), --read <name> --lines N", self.NUMBERED)
        texts = {f"{base}{suffix}": read_skill(f"{base}{suffix}") for base in BUDGETS for suffix in (".md", ".de.md")}
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        for lang in ("en", "de"):
            i18n.set_language(lang)
            texts[f"--help ({lang})"] = core.usage_text("ah01")
        for name, text in texts.items():
            with self.subTest(source=name):
                self.assertNotRegex(text, self.NUMBERED)


class DesignGuideTest(unittest.TestCase):
    GUIDES = {
        "DESIGN_AND_CONTENT.md": {
            1: ("**Capture templates in full first:**", "never guess from file heads", "read-only scout",
                "actually view or render visual, running or animated templates",
                "**No parallel fan-out on an unchecked reading:**",
                "get a short go (`$BUS_DIR/decisions.md`) before parallel builders start", "1 real reference page",
                "ah01 --show", "decisions.md"),
            2: ("bind from minute one", "never silently reinterpret them", "earlier brainstorming",
                "Deviate only after `QUESTION`"),
            3: ("topic of the page or article", "Real material missing", "stop and raise `QUESTION` immediately",
                "thin prototype pool", "stock clichés", "unrelated industries"),
            4: ("Authenticity gate", "staged dummy runs", "\"no-tools\" shortcuts", "Real capture or run blocked",
                "stop and raise `QUESTION` immediately"),
            5: ("`scrollWidth`", "design_and_copy", "**User look first, hardening second:**",
                "base check (builds, no crash, runs)", "no performance, CSP or review loops before the user's go",
                "open review gap", "**Blind review for visuals:**", "bare result images next to the approved template",
                "without report and checklist", "duplicate menus", "lifeless walls of text", "STATUS: REVISION NEEDED"),
            6: ("full desktop and mobile, not just partial crops", "Post-handover visual gate", "STATUS: APPROVED",
                "password manager", "CMS", "bus", "**Public product copy:**", "never a side task of a code release worker",
                "`--install-skill`", "`text` / `design_and_copy`", "show them to the user before publishing"),
            7: ("--show --replace", "--gallery list --json", "0 ▲", "prune --downvoted"),
        },
        "DESIGN_AND_CONTENT.de.md": {
            1: ("**Vorlagen zuerst ganz erfassen:**", "nie aus Dateiköpfen raten", "Read-Only-Scout",
                "Visuelles, Laufendes oder Animiertes echt ansehen oder rendern",
                "**Kein paralleler Fan-out auf ungeprüfter Auslegung:**",
                "ein kurzes Go (`$BUS_DIR/decisions.md`) holen, bevor parallele Builder loslaufen",
                "1 echte Referenzseite", "ah01 --show", "decisions.md"),
            2: ("ab Minute eins verbindlich", "nie still uminterpretieren", "vorherigem Brainstorming",
                "Abweichungen nur nach `RÜCKFRAGE`"),
            3: ("zu Seite oder Artikel passen", "Fehlt echtes Material", "stoppe sofort und stelle eine `RÜCKFRAGE`",
                "dünnem Prototyp-Bestand", "beliebigen Platzhaltern", "fremden Branchen"),
            4: ("Echtheits-Sperre", "gestellte Scheinläufe", "„No-Tools“-Abkürzungen",
                "Echte Aufnahme oder Lauf blockiert", "stoppe sofort und stelle eine `RÜCKFRAGE`"),
            5: ("`scrollWidth`", "design_and_copy", "**Erst Nutzer-Sichtung, dann Härtung:**",
                "Basis-Check (baut, kein Crash, läuft)", "keine Performance-, CSP- oder Review-Schleifen vor dem Nutzer-Go",
                "offene Prüflücke", "**Blind-Review bei Visuellem:**", "nackte Ergebnisbilder neben der freigegebenen Vorlage",
                "ohne Bericht und Checkliste", "doppelte Menüs", "leblose Textwände", "STATUS: NACHBESSERUNG NÖTIG"),
            6: ("Desktop und Mobil, nicht nur Teil-Screenshots", "Sichtprüfungs-Sperre nach Handover", "STATUS: ABGENOMMEN",
                "Passwortmanager", "CMS", "Bus", "**Öffentliche Produkttexte:**",
                "nie Nebenaufgabe eines Code-Release-Workers", "`--install-skill`", "`text` / `design_and_copy`",
                "dem Nutzer vorlegen"),
            7: ("--show --replace", "--gallery list --json", "0 ▲", "prune --downvoted"),
        },
    }

    def test_guide_sections_carry_their_rules(self):
        for name, sections in self.GUIDES.items():
            text = read_skill(name)
            self.assertIn("public copy" if name == "DESIGN_AND_CONTENT.md" else "öffentliche Texte", text.splitlines()[2])
            for number, phrases in sections.items():
                body = section(text, f"## {number}.")
                for phrase in phrases:
                    with self.subTest(file=name, section=number, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_user_look_comes_before_the_blind_review_and_the_judgement(self):
        for name, order in (("DESIGN_AND_CONTENT.md", ("**User look first", "**Blind review", "**Critical judgement")),
                            ("DESIGN_AND_CONTENT.de.md", ("**Erst Nutzer-Sichtung", "**Blind-Review", "**Kritisches Urteil"))):
            body = section(read_skill(name), "## 5.")
            positions = [body.index(lead) for lead in order]
            self.assertEqual(positions, sorted(positions), name)

    def test_first_look_order_is_base_image_base_check_blind_check_then_show(self):
        for name, order in (("DESIGN_AND_CONTENT.md", ("bare base image", "run the base check", "the blind check below",
                                                       "then show it early", "**Blind review")),
                            ("DESIGN_AND_CONTENT.de.md", ("reine Grundbild", "bauen, Basis-Check", "den Blind-Check unten",
                                                          "dann früh zeigen", "**Blind-Review"))):
            body = section(read_skill(name), "## 5.")
            positions = [body.index(step) for step in order]
            self.assertEqual(positions, sorted(positions), name)


class BaseImageGateTest(unittest.TestCase):
    """No review loops before the user's go means: build only the bare base image fast and show it early, never
    finish everything silently up front; one short blind template check guards that first look, and a newly
    approved draft is rebuilt from the template instead of patching the old build."""
    GUIDE = {
        "DESIGN_AND_CONTENT.de.md": {
            2: ("**Kein Alt-Flickwerk:**", "Aufbau, Kamera, Raum oder Layout", "aus der Vorlage neu aufsetzen",
                "nie Altes still weiterflicken"),
            5: ("schnell nur das reine Grundbild (Aufbau, Kamera, Proportionen)", "früh zeigen",
                "Nie still alles fertigbauen", "Varianten, Tageszeiten, Wetter, Mobil- oder Poster-Serien",
                "keine Code-Härtung", "genau **1 kurzer blinder Vorlagen-Check**",
                "(Perspektive, Proportionen, Alt-Flickwerk)"),
        },
        "DESIGN_AND_CONTENT.md": {
            2: ("**No patching the old build:**", "structure, camera, space or layout",
                "rebuild cleanly from the template", "never silently patch the old one"),
            5: ("build only the bare base image (structure, camera, proportions) fast", "show it early",
                "Never silently finish everything up front", "variants, times of day, weather, mobile or poster series",
                "no code hardening", "exactly **1 short blind template check**",
                "(perspective, proportions, patched old build)"),
        },
    }
    PROFILES = {
        "REVIEW_PROFILES.de.md": {
            "**Regel 1:": ("nur das reine Grundbild (Aufbau, Kamera, Proportionen)", "nie still alles fertigbauen",
                           "genau 1 kurzer blinder Vorlagen-Check (Perspektive, Proportionen, Alt-Flickwerk"),
            "**Echtes Material und Vorlagen-Treue:**": ("Neuer Entwurf ändert Aufbau, Kamera, Raum oder Layout",
                                                        "neu aus der Vorlage aufsetzen, kein Alt-Flickwerk"),
        },
        "REVIEW_PROFILES.md": {
            "**Rule 1:": ("only the bare base image (structure, camera, proportions)", "never silently finish everything",
                          "exactly 1 short blind template check (perspective, proportions, patched old build"),
            "**Real material and template fidelity:**": ("A new draft changes structure, camera, space or layout",
                                                         "rebuild from the template, no patching the old build"),
        },
    }
    # web-ui and app-build point to rule 1 for the steps (base image, blind check, show early), pinned above.
    VISUAL_PROFILES = {"REVIEW_PROFILES.de.md": "erst Nutzer-Sichtung, dann Härtung (Regel 1; Gefühl als offene Prüflücke)",
                       "REVIEW_PROFILES.md": "user look first, hardening second (rule 1; feel as open review gap)"}

    def test_design_guide_builds_the_base_image_first_and_never_patches_the_old_build(self):
        for name, sections in self.GUIDE.items():
            text = read_skill(name)
            for number, phrases in sections.items():
                body = section(text, f"## {number}.")
                for phrase in phrases:
                    with self.subTest(file=name, section=number, phrase=phrase):
                        self.assertIn(phrase, body)

    def test_review_profiles_carry_the_base_image_gate(self):
        for name, rules in self.PROFILES.items():
            head = preamble(name)
            for lead, phrases in rules.items():
                rule = paragraph(head, lead)
                for phrase in phrases:
                    with self.subTest(file=name, rule=lead, phrase=phrase):
                        self.assertIn(phrase, rule)
            for key in ("web-ui", "app-build"):
                with self.subTest(file=name, profile=key):
                    self.assertIn(self.VISUAL_PROFILES[name], profile(name, key))


class SystemAndOpsGuideTest(unittest.TestCase):
    REQUIRED = {
        "SYSTEM_AND_OPS.md": (
            # 1. evidence from the target system
            "Web search and docs are hypotheses, never evidence", "specific machine, server or live image",
            "Never write \"unused\", \"dead\", \"safe\" or \"the cause is\" without real measured evidence",
            "package list, service, log, `lsblk`, screenshot", "Never over-generalize partial measurements",
            "name measurement gaps openly",
            # 2. findings before destructive steps
            "Before deleting, partitioning, flashing, blocking or disabling", "unambiguous target mapping",
            "Never act on suspicion.", "ask for a screenshot with a `QUESTION`, never guess", "Check read-only first",
            "only after the user has confirmed the target",
            # 4. preconditions and Track 2
            "USB mouse", "live desktop", "password", "boot key", "backup step",
            "must never be cut from the short instructions for the user",
            "Changes to device, deletion, flash or permission safety checks go to Track 2 (cross-model review)",
            "A dry run never proves write, live or error paths", "every acceptance names the checked scope and open gaps",
            # 5. stop after a refutation
            "name the false statement, the missing evidence and the unknown state at once", "never guess again, no excuses",
            # 7. commands that need the user's own input
            "Applies to `sudo` (also `ssh -t <host> sudo ...`), one-time login, OAuth",
            "Agents neither know nor store passwords", "the user does not type long commands",
            "get the user's go with the exact command, target and reason", "destructive steps still follow section 2",
            "open the pane yourself",
            "rex split -b \"$REX_BLOCK\" --split=below --wait --label <name> --json -- ssh -t <host> sudo <command>",
            "the user only enters the password or confirmation", "the call returns the exit status",
            "Never log secrets or write them to the bus, vault, files or chat",
            "Never read the pane with `rex block capture` (it returns the whole scrollback)",
            "judge the result by the exit status or a secret-free check",
            "Afterwards close a pane that is still open: `rex block close <block>`",
        ),
        "SYSTEM_AND_OPS.de.md": (
            "Web-Suche und Doku sind Hypothesen, niemals Belege", "konkreten Rechners, Servers oder Live-Images",
            "Niemals „ungenutzt“, „tot“, „sicher“ oder „Ursache ist“ ohne echten Messbeleg vom Zielsystem",
            "Paketliste, Dienst, Log, `lsblk`, Bildschirmfoto", "Teil-Messungen nie verallgemeinern",
            "Messlücken offen nennen",
            "Vor Löschen, Partitionieren, Flashen, Sperren oder Abschalten", "eindeutige Zielzuordnung",
            "Niemals auf Verdacht.", "per `RÜCKFRAGE` nach Bildschirmfoto fragen, nie raten", "Erst rein lesend prüfen",
            "erst, wenn der Nutzer das Ziel bestätigt hat",
            "USB-Maus", "Live-Desktop", "Passwort", "Boot-Taste", "Backup-Schritt",
            "nie aus der Kurzanleitung an den Nutzer wegkürzen",
            "Änderungen an Geräte-, Lösch-, Flash- oder Berechtigungs-Schutzprüfungen gehören in Spur 2 (Cross-Model-Review)",
            "Ein Dry-Run belegt keine Schreib-, Live- oder Fehlerpfade", "jede Abnahme nennt den geprüften Umfang und offene Lücken",
            "sofort falsche Aussage, fehlenden Beleg und unbekannten Zustand benennen", "nie erneut raten, keine Ausreden",
            "Gilt für `sudo` (auch `ssh -t <Host> sudo ...`), einmaligen Login, OAuth",
            "Agenten kennen und speichern keine Passwörter", "der Nutzer tippt keine langen Befehle ab",
            "Vorher Go des Nutzers mit exaktem Befehl, Ziel und Grund", "destruktive Eingriffe folgen weiter Abschnitt 2",
            "das Pane selbst öffnen",
            "rex split -b \"$REX_BLOCK\" --split=below --wait --label <Name> --json -- ssh -t <Host> sudo <Befehl>",
            "der Nutzer gibt nur Passwort oder Bestätigung ein", "der Aufruf liefert den Exitstatus",
            "Geheimnisse niemals loggen oder in Bus, Vault, Dateien oder Chat schreiben",
            "Das Pane niemals mit `rex block capture` lesen (liefert den ganzen Scrollback)",
            "Ergebnis über Exitstatus oder geheimnisfreien Check belegen",
            "Ein offenes Pane danach schließen: `rex block close <Block>`",
        ),
    }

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
            body = read_skill(name).split("## 7.")[1]
            for token in ("rex split", "-b \"$REX_BLOCK\"", "--split=below", "--wait", "--label", "--json",
                          "rex block close", "block_ids[0]"):
                with self.subTest(file=name, token=token):
                    self.assertIn(token, body)
            # rex block capture returns screen and the whole scrollback: it may only appear as a ban,
            # never in a command that is meant to be run.
            self.assertEqual(body.count("rex block capture"), 1, name)
            self.assertNotIn("capture -b", body, name)
            self.assertNotIn("--keep-open", body, name)

    def test_guide_stays_generic(self):
        for name in self.REQUIRED:
            text = read_skill(name).lower()
            self.assertIsNone(re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", text), "no IP addresses")


if __name__ == "__main__":
    unittest.main()
