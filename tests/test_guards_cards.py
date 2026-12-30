"""Rules turned into code and the slimmer cards: the worker lock of the gallery, the composer guard in front
of every prompt, the task file a worker really owns, the worker card with the three steps for anything
unclear, the research profile and the legacy digests of the previous handbook and review profiles."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import time
from types import SimpleNamespace
from unittest import mock

from tests.helpers import Completed, FakeRex, IsolatedCase, SRC

from ah01 import cards, core, gallery, i18n, installer, runs
from ah01.host_rex import ComposerBusyError, RexHost, composer_text

SESSION, WINDOW, OWN = "sess-1", "window:1", "block:c"
SKILLS = os.path.join(SRC, "ah01", "skills")
REPO = os.path.dirname(SRC)


def run_main(command, args):
    """gallery.main with captured output: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = gallery.main(command, args)
    return code, out.getvalue(), err.getvalue()


class GalleryWorkerLockTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.image = os.path.join(os.path.realpath(self.tmp), "shot.png")
        self.write(self.image, "")
        self.manifest = os.path.join(os.path.realpath(self.tmp), "gallery.json")

    def test_require_conductor_for_gallery_reads_ah01_worker(self):
        gallery.require_conductor_for_gallery(env={})
        gallery.require_conductor_for_gallery(env={"AH01_WORKER": "  "})
        with self.assertRaises(gallery.WorkerRefused) as caught:
            gallery.require_conductor_for_gallery(env={"AH01_WORKER": "api"}, action="--gallery prune")
        self.assertIn("api", str(caught.exception))
        self.assertIn("--gallery prune", str(caught.exception))

    def test_every_writing_action_is_refused_for_a_worker_with_exit_2(self):
        gallery.update_manifest(self.manifest, {self.image: "image"})
        before = gallery.read_manifest(self.manifest)
        os.environ["AH01_WORKER"] = "api"
        os.environ["REX_BLOCK"] = "block:w1"       # would open a pane: must not even get there
        cases = (("--show", ["--no-open", self.image]), ("--show", ["--replace", self.image]),
                 ("--gallery", ["remove", self.image, "--file", self.manifest]),
                 ("--gallery", ["prune", "--downvoted", self.manifest]), ("--gallery", ["clear", self.manifest]),
                 ("--gallery", ["--open-pane"]), ("--gallery", ["--toggle-pane"]), ("--gallery", [self.manifest]),
                 ("--gallery", []))
        with mock.patch.object(gallery, "open_or_toggle_pane_rex") as opener, \
                mock.patch.object(gallery, "view") as viewer:
            for command, args in cases:
                with self.subTest(command=command, args=args):
                    code, out, err = run_main(command, args)
                    self.assertEqual(code, 2)
                    self.assertEqual(out, "")
                    self.assertIn("Refused", err)
                    self.assertIn("(api)", err)
            opener.assert_not_called()
            viewer.assert_not_called()
        self.assertEqual(gallery.read_manifest(self.manifest), before, "the manifest stays untouched")

    def test_listing_the_path_and_the_help_stay_open_for_a_worker(self):
        gallery.update_manifest(self.manifest, {self.image: "image"}, "first")
        os.environ["AH01_WORKER"] = "api"
        code, out, _ = run_main("--gallery", ["list", "--json", self.manifest])
        self.assertEqual(code, 0)
        self.assertEqual([item["path"] for item in json.loads(out)["items"]], [self.image])
        code, out, _ = run_main("--gallery", ["list", self.manifest])
        self.assertEqual((code, out.strip()), (0, f"{self.image} · first"))
        code, out, _ = run_main("--gallery", ["--path", self.manifest])
        self.assertEqual((code, out.strip()), (0, self.manifest))
        for command in ("--show", "--gallery"):
            code, out, _ = run_main(command, ["--help"])
            self.assertEqual(code, 0)
            self.assertIn("ah01 --show", out)

    def test_the_conductor_still_shows(self):
        os.environ["BUS_DIR"] = os.path.realpath(self.tmp)
        code, out, _ = run_main("--show", ["--no-open", self.image])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), self.manifest)
        self.assertEqual([item["path"] for item in gallery.read_manifest(self.manifest)["items"]], [self.image])

    def test_refusal_is_german_with_lang_de(self):
        i18n.set_language("de")
        os.environ["AH01_WORKER"] = "api"
        code, _, err = run_main("--gallery", ["clear", self.manifest])
        self.assertEqual(code, 2)
        self.assertIn("Abgelehnt: ah01 --gallery clear ist aus einem ah01-Worker (api) gesperrt", err)
        self.assertIn("Bildpfade im Bericht", err)


CLAUDE_SCREEN = ["⏺ Done.", "", "╭────────────────────────────╮", "│ > {text} │", "╰────────────────────────────╯",
                 "  ? for shortcuts"]


def screen(text):
    return "\n".join(line.replace("{text}", text) for line in CLAUDE_SCREEN) + "\n"


class ComposerGuardTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.slept = []

    def host(self, capture):
        self.fake = FakeRex({("api", "call", "block.event"): "{}", ("send-key",): "", ("capture",): capture})
        return RexHost(env={"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "REX_BLOCK": OWN}, run=self.fake,
                       sleep=self.slept.append, now=time.time)

    def ctx(self):
        return {"host": "rex", "session_id": SESSION, "window_id": WINDOW, "block_id": OWN, "bus_dir": "",
                "bus_from_binding": False, "bound_bus_dir": None}

    def kinds(self):
        return [call[1] for call in self.fake.calls]

    def test_unsent_text_in_the_input_field_blocks_the_prompt(self):
        host = self.host(screen("halb getippter Satz"))
        with self.assertRaises(ComposerBusyError) as caught:
            host.prompt(self.ctx(), "block:w1", "▶ next step")
        self.assertIsInstance(caught.exception, core.HostError, "core.cmd_prompt handles it like every host error")
        self.assertEqual(caught.exception.pending_input, "halb getippter Satz")
        self.assertEqual(caught.exception.block_id, "block:w1")
        self.assertIn("halb getippter Satz", str(caught.exception))
        self.assertEqual(self.kinds(), ["capture"], "nothing pasted, no Enter")

    def test_force_sends_without_looking(self):
        host = self.host(screen("halb getippter Satz"))
        host.prompt(self.ctx(), "block:w1", "▶ next step", force=True)
        self.assertEqual(self.kinds(), ["api", "send-key"])

    def test_empty_field_placeholder_or_unreadable_screen_sends_as_before(self):
        for label, capture in (("empty field", screen("")), ("placeholder", "› Ask Codex to do anything\n"),
                               ("grey example", screen('Try "how does cards.py work?"')),
                               ("no composer", "plain output\nmore output\n"),
                               ("capture failed", Completed("", returncode=1, stderr="no block"))):
            with self.subTest(label):
                host = self.host(capture)
                host.prompt(self.ctx(), "block:w1", "▶ next step")
                self.assertEqual(self.kinds(), ["capture", "api", "send-key"])

    def test_a_queued_message_is_no_typing(self):
        tail = ["  ▸ queued: earlier message", "› ", "  ? for shortcuts"]
        self.assertEqual(composer_text(tail), "")
        self.assertIsNone(composer_text(["plain output"]))

    def test_dry_run_skips_the_check(self):
        os.environ["AH01_DRY_RUN"] = "1"
        host = self.host(screen("halb getippter Satz"))
        host.prompt(self.ctx(), "block:w1", "▶ next step")
        self.assertNotIn("capture", self.kinds())

    def test_message_is_german_with_lang_de(self):
        i18n.set_language("de")
        host = self.host(screen("x" * 200))
        with self.assertRaises(ComposerBusyError) as caught:
            host.prompt(self.ctx(), "block:w1", "▶ next step")
        text = str(caught.exception)
        self.assertTrue(text.startswith("Nicht gesendet: Im Eingabefeld von block:w1"), text)
        self.assertIn("…", text, "a long pending text is cut in the message, kept whole in pending_input")
        self.assertEqual(caught.exception.pending_input, "x" * 200)


class ActiveTaskFileTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.bus = os.path.join(self.state, "runs", "20261218-0718-demo-abcd")
        os.makedirs(self.bus)
        self.clock = 1_700_000_000

    def task(self, name):
        """task-<name>.md, each one newer than the one before."""
        path = os.path.join(self.bus, f"task-{name}.md")
        self.write(path, f"# {name}\n")
        self.clock += 10
        os.utime(path, (self.clock, self.clock))
        return path

    def registry(self, *names):
        self.write(runs.runtime_path(self.bus, "workers.json"),
                   json.dumps({f"block:{n}": {"name": n} for n in names}))

    def test_a_builder_never_inherits_its_reviewers_task(self):
        own = self.task("api")
        for suffix in ("check", "reviewer", "auditor"):
            self.task(f"api-{suffix}")
        self.assertEqual(cards.active_task_file(self.bus, "api"), own)
        self.assertEqual(cards.active_task_file(self.bus, "api-check"), os.path.join(self.bus, "task-api-check.md"))

    def test_newer_own_variants_still_count(self):
        self.task("api")
        for variant in ("api-2", "api-fix", "api-recheck"):     # -recheck: only a whole -check segment is a reviewer
            newest = self.task(variant)
            with self.subTest(variant=variant):
                self.assertEqual(cards.active_task_file(self.bus, "api"), newest)

    def test_the_task_of_another_registered_worker_is_not_a_variant(self):
        own = self.task("api")
        self.task("api-2")
        self.task("api-2-fix")
        self.registry("api", "api-2")
        self.assertEqual(cards.active_task_file(self.bus, "api"), own)
        self.assertEqual(cards.active_task_file(self.bus, "api-2"), os.path.join(self.bus, "task-api-2-fix.md"))

    def test_without_base_file_the_reviewer_task_is_not_taken_either(self):
        self.task("api-check")
        self.assertEqual(cards.active_task_file(self.bus, "api"), "")
        self.assertEqual(cards.active_task_file(self.bus, "api"), "", "no card from a foreign task")

    def test_bound_file_wins_when_it_is_a_file_in_the_bus(self):
        bound = self.task("api-old")
        self.task("api")
        self.task("api-new")
        self.assertEqual(cards.active_task_file(self.bus, "api", bound_file="task-api-old.md"), bound)
        self.assertEqual(cards.active_task_file(self.bus, "api", bound_file=bound), bound)
        newest = os.path.join(self.bus, "task-api-new.md")
        self.assertEqual(cards.active_task_file(self.bus, "api", bound_file="task-gone.md"), newest)
        outside = os.path.join(self.tmp, "task-api.md")
        self.write(outside, "# elsewhere\n")
        self.assertEqual(cards.active_task_file(self.bus, "api", bound_file=outside), newest)
        self.assertEqual(cards.active_task_file(self.bus, "api", bound_file="../task-api.md"), newest)


class WorkerCardTest(IsolatedCase):
    OLD_MAX = {"de": 2005, "en": 1990}      # measured on ecb9b3d, same task and result paths

    def card(self, lang, **kwargs):
        return cards.worker_card("builder", "/b/task-builder.md", "/b/result-builder.md", lang, profile="code",
                                 **kwargs)

    def test_card_names_the_three_steps_report_head_and_ack(self):
        for lang, needs in (
                ("de", ("Drei Stufen", "Risiko, offene Wahl oder Fehlendes -> sofort `ah01 --ask`",
                        "RÜCKFRAGE oben in den Bericht und ins Pane", "leicht Umkehrbares",
                        "erklärter Annahme im Berichtskopf unter `assumptions`", "niemals still raten",
                        "`ah01 --ack`", "`ah01 --report`", "Zeile 1 laut Auftrag (Standard STATUS: FERTIG)",
                        "summary, files, checks, gaps, assumptions, questions", "Pfade im Bericht",
                        "Host-Schutz")),
                ("en", ("Three steps", "risk, open choice or missing input -> `ah01 --ask` at once",
                        "Put QUESTION at the top of the report", "Easily reversible",
                        "explained assumption in the report head under `assumptions`", "Never guess silently",
                        "`ah01 --ack`", "`ah01 --report`", "Line 1 as the task says (default STATUS: DONE)",
                        "summary, files, checks, gaps, assumptions, questions", "paths in the report",
                        "Host safety"))):
            card = self.card(lang)
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, card)
            with self.subTest(lang=lang, check="slimmer"):
                self.assertNotIn("--show", card, "the gallery lock is code now, not prose")
                self.assertNotIn("DESIGN_AND_CONTENT", card)
                self.assertLess(len(card), self.OLD_MAX[lang])
                self.assertEqual(len(card.splitlines()), 8, "header, start line and six rules")

    def test_commands_use_the_launcher_the_worker_was_started_with(self):
        os.environ["AH01_EXECUTABLE"] = "/home/user/.local/bin/ah01-test"
        for lang in ("de", "en"):
            card = self.card(lang)
            for command in ("`ah01-test --ask`", "`ah01-test --ack`", "`ah01-test --report`"):
                self.assertIn(command, card)
        self.assertIn("`custom --ask`", self.card("en", launcher="custom"))
        bus = os.path.join(self.tmp, "bus")
        self.write(os.path.join(bus, "task-api.md"), "ROLE: builder\n")
        card = cards.initial_card("worker", "api", bus, launcher="/opt/bin/ah01-x", lang="en")
        self.assertIn("`ah01-x --ack`", card)

    def test_reviewer_card_keeps_its_addendum(self):
        bus = os.path.join(self.tmp, "bus")
        task = os.path.join(bus, "task-api-check.md")
        self.write(task, "ROLE: reviewer\nREVIEW PROFILE: code\nAgainst task-api.md\n")
        card = cards.task_worker_card("api-check", bus, task, "en")
        self.assertIn("[REVIEW MODE]", card)
        self.assertIn("`ah01 --ask`", card)

    def test_card_labels_are_calm_and_surprises_go_into_the_report(self):
        """Point labels are normal words; only the protocol markers the parsers read stay in capitals."""
        for lang, calm, loud, surprise in (
                ("de", ("3. Prüfprofil (code):", "4. Host-Schutz:", "5. Bilder:", "7. Stil (ASD-STE100):"),
                 ("PRÜFPROFIL", "HOST-SCHUTZ", "BILDER:", "STIL (ASD"),
                 "Überraschendes (veraltete Doku, unerwartete Falle) kurz unter gaps oder assumptions nennen."),
                ("en", ("3. Review profile (code):", "4. Host safety:", "5. Images:", "7. Style (ASD-STE100):"),
                 ("REVIEW PROFILE", "HOST SAFETY", "IMAGES:", "STYLE (ASD"),
                 "Note surprises (stale docs, an unexpected trap) briefly under gaps or assumptions.")):
            card = self.card(lang, cfg=SimpleNamespace(asd_ste100=True))
            for phrase in (*calm, surprise):
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, card)
            for phrase in loud:
                with self.subTest(lang=lang, gone=phrase):
                    self.assertNotIn(phrase, card)
            report = [line for line in card.splitlines() if line.startswith("6. ")][0]
            self.assertIn(surprise, report)
            self.assertTrue(card.startswith("[WORKER builder |"))

    def test_reviewer_filters_lab_cases_and_checks_weakened_tests(self):
        for lang, needs in (
                ("de", ("[REVIEW-MODUS]", "vor STATUS: NACHBESSERUNG NÖTIG am echten Code und realen Betrieb",
                        "Tritt er im normalen Einsatz auf?",
                        "Konstruierte Laborfälle, dokumentierte Design-Abwägungen und Stilfragen sind höchstens ein "
                        "kurzer HINWEIS unter STATUS: ABGENOMMEN, nie STATUS: NACHBESSERUNG NÖTIG",
                        "ob bestehende Tests abgeschwächt oder gelöscht wurden, statt den Code zu reparieren")),
                ("en", ("[REVIEW MODE]", "against the real code and real operation before STATUS: REVISION NEEDED",
                        "can it happen in normal use?",
                        "Constructed lab cases, documented design trade-offs and style questions are at most a short "
                        "NOTE under STATUS: APPROVED, never STATUS: REVISION NEEDED",
                        "whether existing tests were weakened or deleted instead of fixing the code"))):
            text = cards.reviewer_addendum("task-api.md", "/b/result-api-check.md", lang)
            point = [line for line in text.splitlines() if line.startswith("2. ")][0]
            for phrase in needs[1:]:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, point)
            self.assertTrue(text.startswith(needs[0]))


    def test_reviewer_treats_tone_weight_and_effect_of_copy_as_defects(self):
        """Four versions of a profile text were approved and then rejected by the user: the reviewer had filed tone, weight
        and overloaded paragraphs under style. For copy they are the product; for code style stays a NOTE."""
        for lang, style, needs in (
                ("de", "Stilfragen sind höchstens ein kurzer HINWEIS",
                 ("Im Profil `text` und bei öffentlichen, Profil- oder Werbetexten",
                  "gehören Ton, Gewichtung und Leserwirkung zum Produkt selbst",
                  "Schiefer Ton, falsche Gewichtung, ein falsches Bild der Person oder Firma, doppelte Einstiege und "
                  "überladene Absätze sind dort immer STATUS: NACHBESSERUNG NÖTIG",
                  "auch wenn der Builder-Auftrag sie vorgegeben hat")),
                ("en", "style questions are at most a short NOTE",
                 ("In profile `text` and for public, profile or promotional copy",
                  "tone, weight and effect on the reader are part of the product itself",
                  "An off tone, wrong weight, a false picture of the person or company, duplicate openings and overloaded "
                  "paragraphs always mean STATUS: REVISION NEEDED there", "even if the builder task asked for them"))):
            text = cards.reviewer_addendum("task-copy.md", "/b/result-copy-check.md", lang)
            point = [line for line in text.splitlines() if line.startswith("2. ")][0]
            for phrase in needs:
                with self.subTest(lang=lang, phrase=phrase):
                    self.assertIn(phrase, point)
                    self.assertLess(point.index(style), point.index(phrase), "the exception follows the style brake")
            self.assertNotRegex(text, "[–—]")

    def test_every_reviewer_card_carries_the_copy_exception(self):
        """Whatever profile the task names: a code or web-ui review can touch public copy as well."""
        for profile in ("text", "code", "web-ui", ""):
            task = os.path.join(self.tmp, "task-copy-check.md")
            self.write(task, "# Review\nROLE: reviewer\n" + (f"REVIEW PROFILE: {profile}\n" if profile else ""))
            card = cards.task_worker_card("copy-check", self.tmp, task, "en")
            with self.subTest(profile=profile):
                self.assertEqual(card.count("duplicate openings and overloaded paragraphs always mean"), 1)


class SkillAndProfileTest(IsolatedCase):
    @staticmethod
    def read(name):
        with open(os.path.join(SKILLS, name), encoding="utf-8") as handle:
            return handle.read()

    def test_task_template_has_purpose_scope_and_the_research_profile(self):
        for name, lines in (("SKILL.de.md", ("PRÜFPROFIL: code | text | web-ui | app-build | server-live | research",
                                             "ENTSCHEIDUNGEN: $BUS_DIR/decisions.md\nWOZU: ", "\nUMFANG: ")),
                            ("SKILL.md", ("REVIEW PROFILE: code | text | web-ui | app-build | server-live | research",
                                          "DECISIONS: $BUS_DIR/decisions.md\nPURPOSE: ", "\nSCOPE: "))):
            text = self.read(name)
            template = text[text.index("```markdown"):text.index("## 8.")]
            for line in lines:
                with self.subTest(file=name, line=line):
                    self.assertIn(line, template)

    def test_handbooks_name_the_new_commands_and_the_assumption_step(self):
        for name, step in (("SKILL.de.md", "sonst erklärte Annahme, nie still raten"),
                           ("SKILL.md", "else a stated assumption, no silent guessing")):
            text = self.read(name)
            for command in ("`--report`", "`--ask`", "`--answer`", "`--ack`", "`--verdict`", "`--correction`",
                            "`--worktree check <name>`"):
                with self.subTest(file=name, command=command):
                    self.assertIn(command, text)
            r3 = [line for line in text.splitlines() if line.startswith("- **R3 ")][0]
            self.assertIn(step, r3)

    def test_review_profiles_carry_the_research_profile_last(self):
        for name, heading in (("REVIEW_PROFILES.de.md", "## Profil: research\n"),
                              ("REVIEW_PROFILES.md", "## Profile: research\n")):
            text = self.read(name)
            self.assertEqual(text.count(heading), 1, name)
            body = text[text.index(heading):]
            self.assertEqual(body.count("\n- "), 4, name)


class LegacyDigestTest(IsolatedCase):
    """The handbook and review profiles of ecb9b3d (the review profiles of v0.3.0 are the same bytes) stay known
    as clean installs, so the upgrade to this version replaces them instead of keeping a backup."""
    DIGESTS = {
        "SKILL.md": ("1ab008f046b7abba934b2757f63234e0fa89e81f1e08463e2debd742b5aa6d12",
                     "678973af1b63fbe79f718ffe89d455813127c52ce42be84c821f93f529814788"),
        "REVIEW_PROFILES.md": ("e8ee72e5204e8fb2ad1e3e9476271b9a75fce63a8b01fd7a47538b4b9cb6052c",
                               "bdf88841b53e817ea6c4e54737bed45c4f62341dd65402f4316f475ff2c40a1e"),
    }
    # The review profiles before the lab-case filter of the code profile (a000a60, EN and DE).
    DIGESTS_A000A60 = ("a02ca6dc33ba7abd3ed84406a35b61bd19af3b4286f8507d23581b50ccf88daa",
                       "0348e416bd9509e6a5d0c574d83469d13d16877a5502cfc6142b3045fc2363ec")

    # The handbook and the review profiles of v0.4.0 to v0.5.1, before the vendor rule and the lock on client commands.
    DIGESTS_V051 = {
        "SKILL": ("6ad32d1", "9e8fe6c3713f4d5e78de4279eb28bb584a13dc9830231f8a52ceecc584387a8c",
                  "8d04c46b06ee47cd1f1054f3afca57c0886de0aac493fac517954b44b1960591"),
        "REVIEW_PROFILES": ("a9ce483", "64afd3d05724678375c2ec67726b5d85a73ea41132841a2225b6e7fac6e0df1f",
                            "48ad5efc49914431131455c33b1168c5cd2417caa4008f57818e314376a94748"),
    }

    # The handbook and the design guide of v0.5.2 (the guide unchanged since v0.3.0), before the three conductor guards.
    DIGESTS_V052 = {
        "SKILL": ("23c3b25e1f52cc4fbb8f2ba73531bdacbc4a3c6443db603c7ac8ce6e57836438",
                  "ce6ffc279c93f9eb9e419212202af9511cd6cb53244723d8123ecf2a4ca62db4"),
        "DESIGN_AND_CONTENT": ("419f03e95a592be7705fe7bb397f0c393ab9af2e82f903d910692f49af7e6471",
                               "0f3f0b0fdc16fc51cecedab1ed76012d3e661497119feb1016819909a6911b07"),
    }

    def test_untouched_files_of_v052_are_replaced_and_the_users_backup_stays(self):
        """Known by digest, recognised by _is_shipped_file and replaced by --install-skill next to the user's own backup,
        which stays as it is; one changed byte makes the file the user's own, so it is kept as a further copy."""
        for base, digests in self.DIGESTS_V052.items():
            for digest, suffix, lang in zip(digests, (".md", ".de.md"), ("en", "de")):
                with self.subTest(file=base + suffix):
                    name = f"{base}.md"
                    self.assertIn(digest, installer._PREVIOUS_PACKAGED_SHA256[name])
                    with open(os.path.join(SKILLS, base + suffix), "rb") as handle:
                        current = handle.read()
                    self.assertNotIn(hashlib.sha256(current).hexdigest(), installer._PREVIOUS_PACKAGED_SHA256[name],
                                     "the current file is not legacy")
                    proc = subprocess.run(["git", "-C", REPO, "show", f"eb6d8d9:src/ah01/skills/{base}{suffix}"],
                                          capture_output=True, check=False)
                    if proc.returncode != 0 or not proc.stdout:     # no history in an unpacked sdist
                        continue
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)
                    self.assertTrue(installer._is_shipped_file(name, proc.stdout, ()))
                    self.assertFalse(installer._is_shipped_file(name, proc.stdout + b" ", ()))
                    folder = os.path.join(self.tmp, f"v052-{base}-{lang}")
                    installer.install_skill_to(folder, lang=lang)
                    target = os.path.join(folder, name)
                    with open(target + ".bak", "wb") as handle:
                        handle.write(b"my own text\n")
                    for old, backups in ((proc.stdout, {}), (proc.stdout + b" ", {name: target + ".bak.1"})):
                        with open(target, "wb") as handle:
                            handle.write(old)
                        updated = installer.install_skill_to(folder, lang=lang)
                        self.assertEqual((updated["status"], updated["files"], updated["backups"]),
                                         ("updated", [name], backups))
                        with open(target, "rb") as handle:
                            self.assertEqual(handle.read(), current)
                        with open(target + ".bak", "rb") as handle:
                            self.assertEqual(handle.read(), b"my own text\n")

    def test_files_of_v051_are_known_and_the_current_ones_are_not(self):
        for base, (commit, *digests) in self.DIGESTS_V051.items():
            known = installer._PREVIOUS_PACKAGED_SHA256[f"{base}.md"]
            for digest, suffix in zip(digests, (".md", ".de.md")):
                with self.subTest(file=base + suffix):
                    self.assertIn(digest, known)
                    with open(os.path.join(SKILLS, base + suffix), "rb") as handle:
                        self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known,
                                         "the current file is not legacy")
                    proc = subprocess.run(["git", "-C", REPO, "show", f"{commit}:src/ah01/skills/{base}{suffix}"],
                                          capture_output=True, check=False)
                    if proc.returncode == 0 and proc.stdout:     # no history in an unpacked sdist
                        self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_review_profiles_of_a000a60_are_known(self):
        known = installer._PREVIOUS_PACKAGED_SHA256["REVIEW_PROFILES.md"]
        for digest, suffix in zip(self.DIGESTS_A000A60, (".md", ".de.md")):
            with self.subTest(file="REVIEW_PROFILES" + suffix):
                self.assertIn(digest, known)
                proc = subprocess.run(["git", "-C", REPO, "show", f"a000a60:src/ah01/skills/REVIEW_PROFILES{suffix}"],
                                      capture_output=True, check=False)
                if proc.returncode == 0 and proc.stdout:     # no history in an unpacked sdist
                    self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)

    def test_previous_files_are_known_and_the_current_ones_are_not(self):
        for name, digests in self.DIGESTS.items():
            known = installer._PREVIOUS_PACKAGED_SHA256[name]
            base = name[:-len(".md")]
            for digest, suffix in zip(digests, (".md", ".de.md")):
                with self.subTest(file=base + suffix):
                    self.assertIn(digest, known)
                    with open(os.path.join(SKILLS, base + suffix), "rb") as handle:
                        self.assertNotIn(hashlib.sha256(handle.read()).hexdigest(), known,
                                         "the current file is not legacy")
                    proc = subprocess.run(["git", "-C", REPO, "show", f"ecb9b3d:src/ah01/skills/{base}{suffix}"],
                                          capture_output=True, check=False)
                    if proc.returncode == 0 and proc.stdout:     # no history in an unpacked sdist
                        self.assertEqual(hashlib.sha256(proc.stdout).hexdigest(), digest)
