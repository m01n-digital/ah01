"""Migration contracts on isolated, bilingual v0.2 trees."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from ah01 import cli, config, memory_legacy as legacy
from tests.test_memory import MemoryCase


class Migration(MemoryCase):
    def setUp(self):
        super().setUp()
        self.stage = Path(self.tmp) / "new wiki"
        self.backup = Path(self.tmp) / "my backup"
        self.args = ("--stage", str(self.stage), "--backup", str(self.backup))

    def populate(self, lang="en"):
        daily, projects, topics, concepts = legacy.LAYOUT[lang]
        for folder in (daily, projects, topics, concepts, ".git", ".obsidian", "media"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "_Start.md").write_text("---\ntype: start\n---\n# Notes\n")
        (self.root / ".git" / "config").write_bytes(b"\xff\0")
        (self.root / ".obsidian" / "app.json").write_text("{}")
        (self.root / "media" / "picture.png").write_bytes(b"\0\x01\xff")
        (self.root / daily / "2026-02-01.md").write_text(
            f"# 2026-02-01\n## 10:45 · Note · Route\n- Project: [[{projects}/Pilot|Pilot]]\n"
            "Walk past the library.\n### Detail\nThe path is open.\n"
            "## 11:15 · Handover · Shift · Übergabe-Sync\nnoise one\n"
            "## 11:20 · Handover · Shift · Archive sync\nnoise two\n"
            "## 11:21 · Note · Shift\n<!-- ah01:sync run=demo items=123 -->\n")
        hub = ("Notes of your own are welcome anywhere outside the two lists.\n"
               "## Entries\n- [[2026-02-01]] (10:45): Route\n## Related\n- [[Pilot]]\n")
        (self.root / topics / "Empty.md").write_text("---\ntype: topic\n---\n# Empty\n" + hub)
        (self.root / projects / "Pilot.md").write_text(
            "---\ntype: project\n---\n# Pilot\n## My section\nQuiet streets.\n"
            "<!-- ah01:auto:start -->\nnoise\n<!-- ah01:auto:end -->\n" + hub + "Late addition.\n")
        (self.root / topics / "Footpaths.md").write_text(
            "---\ntype: topic\n---\n# Footpaths\n## Einträge\n- [[2026-02-01]] (10:45): Route\n"
            "Leave this paragraph in place.\n## Verwandt\n- [[Pilot]]\n")
        (self.root / concepts / "Library.md").write_text(
            "---\ntype: concept\nstatus: parked\nupdated: 2026-01-31\ncustom:\n  - item\n---\n\n"
            f"# Library\n\nWay home. [[{projects}/Pilot|Pilot]] and [[Empty]]\n")

    def test_reads_and_writes_on_old_vault(self):
        self.populate()
        before = self.files()
        self.assertTrue(self.invoke("status")["legacy"])
        self.assertIn("Pilot", self.invoke("search", "Quiet")["results"][0]["name"])
        self.assertEqual(self.invoke("recent")["entries"][0]["time"], "11:21")
        self.assertIn("Library", [r["name"] for r in self.invoke("links", "Pilot")["backlinks"]])
        for args in (("move", "Pilot", "Tour"), ("save", "Pilot", "--new", "--file", "/missing"),
                     ("reindex",), ("init",)):
            self.assertIn("migrate --plan", self.invoke(*args, code=1)["message"])
        self.assertEqual(before, self.files())

    def test_plan_and_prompt_are_read_only(self):
        self.populate("de")
        before = self.files()
        plan = self.invoke("migrate", "--plan")
        self.assertEqual(plan["language"], "de")
        self.assertEqual(plan["projects"], ["Projekte/Pilot.md"])
        self.assertEqual(plan["topics"], ["Themen/Footpaths.md"])
        self.assertEqual(plan["empty_hubs"], ["Themen/Empty.md"])
        self.assertEqual(plan["attachments"], ["media/picture.png"])
        self.assertEqual(len(plan["entries"]), 1)
        self.assertEqual(len(plan["sync_entries"]), 3)
        self.assertGreater(plan["noise_percent"], 0)
        self.assertIn(f"{plan['noise_percent']}%", plan["text"])
        de = self.real("migrate", "--plan", lang="de")
        self.assertEqual(de.returncode, 0, de.stderr)
        self.assertIn(str(plan["noise_percent"]).replace(".", ",") + " %", de.stdout.decode())
        self.assertIn("Wissen", self.invoke("migrate", "--prompt", *self.args)["text"])
        self.assertEqual(self.files(), before)
        self.assertFalse(self.stage.exists())
        self.assertFalse(self.backup.exists())

    def check_conversion(self, lang):
        self.populate(lang)
        daily, projects, topics, concepts = legacy.LAYOUT[lang]
        before = self.files()
        self.stage.mkdir()
        result = self.real("migrate", *self.args, "--json")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.files(), before)
        manifest = json.loads((self.backup / "migration-manifest.json").read_text())
        self.assertEqual(set(manifest["sha256"]), set(map(str, before)))
        for path, (data, _) in before.items():
            self.assertEqual((self.backup / "vault" / path).read_bytes(), data)
            self.assertEqual(manifest["sha256"][str(path)], hashlib.sha256(data).hexdigest())
        self.assertEqual(len(manifest["imported"]), 3)
        self.assertEqual(manifest["project_variants"], ["Pilot"])
        self.assertIn("The path is open.", manifest["entries"][0]["text"])
        self.assertNotIn("noise one", json.dumps(manifest))
        self.assertEqual(manifest["unresolved_links"][0]["target"], "Empty")
        self.assertFalse((self.stage / daily).exists())
        self.assertFalse((self.stage / topics).exists())
        self.assertFalse((self.stage / "migration-prompt.md").exists())
        self.assertEqual((self.stage / "Attachments/media/picture.png").read_bytes(), b"\0\x01\xff")
        project = (self.stage / projects / "Pilot.md").read_text()
        self.assertIn("Quiet streets.", project)
        self.assertIn("Late addition.", project)
        self.assertNotIn("noise", project)
        self.assertNotIn("## Entries", project)
        knowledge = self.stage / ("Wissen" if lang == "de" else "Knowledge")
        self.assertIn("Leave this paragraph", (knowledge / "Footpaths.md").read_text())
        self.assertFalse((knowledge / "Empty.md").exists())
        concept = (self.stage / concepts / "Library.md").read_text()
        for value in ("Way home.", "custom:\n  - item", "status: parked", "updated: 2026-01-31", "summary:"):
            self.assertIn(value, concept)
        prompt = self.real("migrate", "--prompt", *self.args)
        self.assertEqual(prompt.stdout, (self.backup / "migration-prompt.md").read_bytes())
        self.assertIn(b"--init --memory-vault", prompt.stdout)
        self.vault = str(self.stage)
        lint = self.invoke("lint")
        self.assertEqual((lint["language"], lint["index"], lint["errors"]), (lang, "current", []))
        self.assertEqual(self.invoke("links", "Library")["outgoing"][0]["name"], "Pilot")

    def test_stage_de(self):
        self.check_conversion("de")

    def test_stage_en(self):
        self.check_conversion("en")

    def test_generated_summary_keeps_sentence_boundaries(self):
        self.populate("de")
        first = "Wir meiden die Hauptstraße."
        second = "Wir vergleichen zwei Wege anhand der Skizze.png!"
        for name, gap in (("Route", " "), ("Wege", "\n\n")):
            (self.root / f"Konzepte/{name}.md").write_text(
                f"# {name}\n\n{first}{gap}{second} Eine dritte Aussage bleibt im Text.")
        self.invoke("migrate", *self.args)
        self.vault = str(self.stage)
        for name in ("Route", "Wege"):
            result = self.invoke("read", name)
            self.assertEqual(result["summary"], first + " " + second)
            self.assertIn("Eine dritte Aussage", result["text"])

    def test_existing_summary_and_annotated_status(self):
        self.populate()
        original = "A description written by the author before the route was tested."
        (self.root / "Concepts/Route.md").write_text(
            f"---\nstatus: active # checked\nsummary: {original}\n---\n# Route\n\nFollow the path.")
        self.invoke("migrate", *self.args)
        self.vault = str(self.stage)
        data = self.invoke("read", "Route")
        self.assertEqual(data["summary"], original)
        self.assertEqual(data["status"], "active")
        self.assertIn("status: active # checked", data["text"])

    def test_tiny_and_special_concepts(self):
        self.populate()
        for name, body in (("abc", ""), ("Special", "# TODO!\n\n**TBD**\n"),
                           ("Quotes", "---\r\nstatus: pending\r\nowner: 'A'\r\n---\r\n# A: B\r\n")):
            (self.root / "Concepts" / (name + ".md")).write_bytes(body.encode())
        self.invoke("migrate", *self.args)
        self.assertEqual(len(list((self.stage / "Concepts").glob("*.md"))), 4)
        self.assertIn("legacy_status: pending", (self.stage / "Concepts/Quotes.md").read_text())

    def test_attachments_and_colliding_titles(self):
        self.populate()
        original = "# Pilot\n\n![[picture.png]] and [file](../media/picture.png)\n"
        (self.root / "Topics/Pilot.md").write_text(original)
        self.invoke("migrate", *self.args)
        text = (self.stage / "Knowledge/Pilot (Knowledge).md").read_text()
        self.assertIn("![picture.png](../Attachments/media/picture.png)", text)
        self.assertIn("[file](../Attachments/media/picture.png)", text)
        self.assertIn("## Pilot", text)
        self.assertTrue((self.stage / "Projects/Pilot.md").exists())

    def test_markdown_with_multiple_titles_is_preserved(self):
        self.populate()
        body = "# First\n\nA paragraph.\n# Second\n\nSecond thought."
        (self.root / "Concepts/Thinking.md").write_text(body)
        self.invoke("migrate", *self.args)
        self.assertIn(body, (self.stage / "Concepts/Thinking.md").read_text())

    def test_verification_failure_stops_before_wiki_creation(self):
        self.populate()
        original = legacy._hash

        def corrupt(folder, name, output=None):
            expected = original(folder, name, output)
            if output:
                output.write(b"changed")
            return expected

        with mock.patch.object(legacy, "_hash", corrupt):
            error = self.invoke("migrate", *self.args, code=1)
        self.assertIn("SHA-256", error["message"])
        self.assertFalse(self.stage.exists())
        self.assertFalse((self.backup / "migration-prompt.md").exists())

    def test_unsafe_targets_rejected_before_backup(self):
        self.populate()
        alias = Path(self.tmp) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        for stage in (self.root, self.root / "inside", alias / "new", self.backup,
                      self.backup / "child", self.backup.parent, Path(self.home)):
            if stage == Path(self.home):
                (stage / "occupied").touch()
            self.invoke("migrate", "--stage", str(stage), "--backup", str(self.backup), code=1)
            self.assertFalse(self.backup.exists())

    def test_wrong_owner(self):
        self.populate()
        self.stage.mkdir()
        with mock.patch.object(os, "getuid", return_value=os.getuid()+1):
            self.invoke("migrate", *self.args, code=1)
        self.assertFalse(self.backup.exists())

    def test_symlink_and_fifo_in_hidden_metadata_never_followed(self):
        self.populate()
        link = self.root / ".git" / "external"
        link.symlink_to(self.home)
        self.assertIn("external", self.invoke("migrate", *self.args, code=1)["message"])
        self.assertFalse(self.stage.exists())
        link.unlink()
        os.mkfifo(link)
        self.invoke("migrate", "--stage", str(self.stage), "--backup", str(self.backup)+"2", code=1)
        self.assertFalse(self.stage.exists())

    def test_mixed_vault_never_claimed(self):
        self.populate()
        (self.root / "Themen").mkdir()
        before = self.files()
        self.invoke("migrate", "--plan", code=1)
        self.invoke("reindex", code=1)
        self.assertEqual(before, self.files())

    def test_disabled_cli_does_not_import_config(self):
        code = ("import sys; from ah01 import cli; "
                "rc = cli.main(['--memory', 'init', '--vault', 'forbidden', '--json']); "
                "assert rc == 1 and 'ah01.config' not in sys.modules and 'ah01.memory' not in sys.modules")
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.tmp, capture_output=True,
                                env=self.clean_env(AH01_NO_MEMORY="1", AH01_ISOLATED="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["error"], "disabled")
        self.assertFalse((Path(self.tmp) / "forbidden").exists())

    def test_disabled_even_before_config_and_explicit_vault(self):
        os.environ.pop("AH01_LANG", None)
        with mock.patch.dict(os.environ, AH01_NO_MEMORY="1"), mock.patch.object(config, "load") as load:
            with contextlib.redirect_stderr(io.StringIO()):
                for cmd in ("--help", "init", "migrate", "status", "log"):
                    self.assertEqual(cli.main(["--memory", cmd, "--vault", self.vault]), 1)
            self.assertEqual(config.memory_vault_path(), "")
            load.assert_not_called()
        self.assertFalse(self.root.exists())
