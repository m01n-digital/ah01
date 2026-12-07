"""The shared memory (`ah01 --memory`): vault layout, entries, wikilinks and hubs, reading and the graph,
sync of a run, the safety net of handover and archive, path and secret protection, the lock, config,
conductor card and command line, in English and German."""
import contextlib
import datetime
import fcntl
import io
import json
import os
import re
import shutil
import stat
import threading
import time
import unittest
from unittest import mock

from tests.helpers import IsolatedCase


class MemoryCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        from ah01 import i18n
        self.vault = os.path.join(self.tmp, "vault")
        i18n.set_language("en")

    def init(self, lang="en", **options):
        from ah01 import memory
        return memory.init_vault(self.vault, lang=lang, **options)

    def log(self, title, **options):
        from ah01 import memory
        options.setdefault("lang", "en")
        options.setdefault("date", "2026-12-03")
        return memory.log_entry(self.vault, title, **options)

    def read(self, *parts):
        with open(os.path.join(self.vault, *parts), encoding="utf-8") as handle:
            return handle.read()

    def files(self):
        out = []
        for folder, dirs, names in os.walk(self.vault):
            dirs[:] = [d for d in dirs if d != ".git"]
            out += [os.path.relpath(os.path.join(folder, name), self.vault) for name in names]
        return sorted(out)

    def make_bus(self, decisions="", board="", brief="# Brief: Demo shop\n", run_id="20261203-1300-demo-abcd",
                 project="Demo"):
        bus = os.path.join(self.tmp, "bus-" + run_id)
        self.write(os.path.join(bus, "brief.md"), brief)
        self.write(os.path.join(bus, "decisions.md"), decisions)
        self.write(os.path.join(bus, "board.md"), board)
        self.write(os.path.join(bus, ".session.json"), json.dumps({"run_id": run_id, "project": project}))
        return bus


# ---------------------------------------------------------------------------
# Names, links, secrets
# ---------------------------------------------------------------------------

class NameAndLinkTest(MemoryCase):
    def test_note_names_stay_readable_and_safe(self):
        from ah01 import memory
        self.assertEqual(memory.note_name("Größe & Übersicht"), "Größe & Übersicht")
        self.assertEqual(memory.note_name("m01n.com"), "m01n.com")
        self.assertEqual(memory.note_name("Release v0.2.0"), "Release v0.2.0")
        self.assertEqual(memory.note_name("../../etc/passwd"), "etc-passwd")
        self.assertEqual(memory.note_name("a/b\\c|d"), "a-b-c-d")
        self.assertEqual(memory.note_name('Was?* "neu" <x>: ja'), "Was neu x ja")
        self.assertEqual(memory.note_name(".hidden"), "hidden")
        self.assertEqual(memory.note_name("a..b...c"), "a.b.c")
        self.assertEqual(memory.note_name("tab\there\nnew\x00line"), "tab here new line")
        self.assertEqual(memory.note_name("[[Ziel|Alias]]"), "Ziel")
        self.assertEqual(memory.note_name("[[Ziel#Abschnitt]]"), "Ziel")
        self.assertEqual(memory.note_name("Note.md"), "Note")
        self.assertLessEqual(len(memory.note_name("x" * 500)), memory.MAX_NAME)
        for bad in ("", "..", "...", "/", " . ", "[[]]", "|"):
            with self.subTest(bad=bad), self.assertRaises(memory.VaultError):
                memory.note_name(bad)

    def test_wikilinks_with_alias_heading_and_folder(self):
        from ah01 import memory
        text = "See [[Alpha]], [[Beta|the beta]], [[Gamma#Part]], [[Projects/Delta.md]], [[alpha]] and [[^x]]."
        self.assertEqual(memory.wikilinks(text), ["Alpha", "Beta", "Gamma", "Delta"])
        self.assertEqual(memory.link_target("Ziel#Abschnitt|Alias"), "Ziel")
        self.assertEqual(memory.split_list(["A, B", "[[C]]", " ", "D,,"]), ["A", "B", "C", "D"])


class SecretTest(MemoryCase):
    SECRETS = (
        "-----BEGIN OPENSSH PRIVATE KEY-----", "-----BEGIN RSA PRIVATE KEY-----",
        "ghp_" + "a1B2" * 9, "gho_" + "Z9y8" * 9, "github_pat_" + "11ABC" * 10,
        "sk-" + "proj" * 10, "sk-ant-" + "api03" * 8, "xoxb-" + "1234567890-abcdef",
        "AIza" + "Sy" * 18, "Authorization: Bearer " + "eyJhbGciOi" * 4,
        "password=hunter2go", "api_key = 'abcdef123456'", "token=abc123def", "API-KEY=zzzyyyxxx", "API-KEY=zz9yyyxxx",
        'secret = "abc"', "token=abcdefghijklmnopqr", "password=sommer",
    )
    HARMLESS = (
        "task-builder and risk-free skipped", "token count 512000 tokens", "password=<from the manager>",
        "token=$GITHUB_TOKEN", "api_key={value}", "Bearer short", "ghp_ is the prefix of GitHub tokens",
        "sk-learn is a library", "Use the password manager", "AIza is how Google keys start",
        "token = next(iterator)", "secret = load_key()", "token = self.token", "password = None",
        "token = iterator", "for token in tokens: total = token",
    )

    def test_obvious_secrets_are_found(self):
        from ah01 import memory
        for text in self.SECRETS:
            with self.subTest(text=text[:12]):
                self.assertIsNotNone(memory.find_secret("before " + text + " after"))

    def test_harmless_text_passes(self):
        from ah01 import memory
        for text in self.HARMLESS:
            with self.subTest(text=text):
                self.assertIsNone(memory.find_secret(text))

    def test_log_refuses_a_secret_without_writing_or_showing_it(self):
        from ah01 import memory
        self.init()
        before = {name: self.read(name) for name in self.files()}
        secret = "ghp_" + "Q" * 36
        for field in ("title", "summary", "decision"):
            with self.subTest(field=field), self.assertRaises(memory.VaultError) as caught:
                options = {"summary": "ok", field: f"leaked {secret}"}
                title = options.pop("title", "A title")
                self.log(title, **options)
            self.assertNotIn(secret, str(caught.exception))
            self.assertIn("GitHub token", str(caught.exception))
        self.assertEqual({name: self.read(name) for name in self.files() if name != memory.LOCK_FILE},
                         {name: text for name, text in before.items() if name != memory.LOCK_FILE})
        result = self.cli("--memory", "log", "--vault", self.vault, "--title", "x", "--summary", "password=" + "s3cr3tpass",
                          env={"AH01_LANG": "de"})
        self.assertEqual(result.returncode, 1)
        self.assertIn("Geheimnis", result.stderr)
        self.assertNotIn("s3cr3tpass", result.stderr + result.stdout)


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------

class InitTest(MemoryCase):
    def test_init_creates_the_layout_in_both_languages(self):
        from ah01 import memory
        for lang, folders in (("en", ("Daily", "Projects", "Topics")), ("de", ("Tagebuch", "Projekte", "Themen"))):
            with self.subTest(lang=lang):
                shutil.rmtree(self.vault, ignore_errors=True)
                result = self.init(lang=lang)
                for folder in folders:
                    self.assertTrue(os.path.isdir(os.path.join(self.vault, folder)))
                with open(os.path.join(self.vault, ".obsidian", "app.json"), encoding="utf-8") as handle:
                    self.assertEqual(json.load(handle), {"useMarkdownLinks": False, "newLinkFormat": "shortest"})
                start = self.read(memory.START_FILE)
                self.assertEqual(start.count(memory.AUTO_START), 1)
                self.assertEqual(start.count(memory.AUTO_END), 1)
                self.assertIn("Letzte Einträge" if lang == "de" else "Recent entries", start)
                self.assertIn("_Start.md", result["created"])
                self.assertIsNone(result["git"])
                self.assertFalse(os.path.exists(os.path.join(self.vault, ".git")))

    def test_init_never_overwrites_existing_files(self):
        from ah01 import memory
        self.write(os.path.join(self.vault, ".obsidian", "app.json"), '{"mine": true}\n')
        self.write(os.path.join(self.vault, memory.START_FILE), "# My own start page\n")
        self.write(os.path.join(self.vault, ".gitignore"), "mine\n")
        result = self.init(git=True)
        self.assertEqual(self.read(".obsidian", "app.json"), '{"mine": true}\n')
        self.assertEqual(self.read(memory.START_FILE), "# My own start page\n")
        self.assertEqual(self.read(".gitignore"), "mine\n")
        self.assertNotIn(memory.START_FILE, result["created"])
        again = self.init(git=True)
        self.assertEqual(again["created"], [])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_init_with_git(self):
        result = self.init(git=True)
        self.assertEqual(result["git"], "created")
        self.assertTrue(os.path.isdir(os.path.join(self.vault, ".git")))
        self.assertIn(".ah01-memory.lock", self.read(".gitignore"))
        self.assertEqual(self.init(git=True)["git"], "exists")

    def test_existing_folders_of_the_other_language_are_reused(self):
        os.makedirs(os.path.join(self.vault, "Daily"))
        os.makedirs(os.path.join(self.vault, "Projekte"))
        self.init(lang="de")
        self.log("Eintrag", project="Shop", topics=["SEO"], lang="de")
        self.log("Entry", project="Shop", topics=["SEO"], lang="en")
        for twin in ("Tagebuch", "Projects", "Topics"):
            self.assertFalse(os.path.exists(os.path.join(self.vault, twin)), twin)
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Daily", "2026-12-03.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Projekte", "Shop.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Themen", "SEO.md")))

    def test_init_refuses_a_file_in_place_of_the_vault(self):
        from ah01 import memory
        self.write(self.vault, "not a folder")
        with self.assertRaises(memory.VaultError):
            self.init()

    def test_cli_init_with_set_config(self):
        from ah01 import config
        result = self.cli("--memory", "init", self.vault, "--set-config", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["config"], self.config_file)
        config._cache.clear()
        self.assertEqual(config.load().memory_vault, os.path.realpath(self.vault))
        self.assertEqual(self.cli("--memory", "init").returncode, 0)  # the configured vault, nothing new


# ---------------------------------------------------------------------------
# log: entries, hubs, back links, start page
# ---------------------------------------------------------------------------

class LogTest(MemoryCase):
    def test_entry_hubs_and_cross_links(self):
        self.init()
        result = self.log("Vault built", project="ah01", topics=["Obsidian", "Wikilinks"],
                          links=["m01n.com", "2026-12-01", "[[Obsidian|the app]]"], tags=["release", "#memory"],
                          summary="Uses [[Rex]] and [[Obsidian#Graph]].", decision="Keep it flat", kind="milestone",
                          run="run-1", clock="13:10")
        daily = self.read("Daily", "2026-12-03.md")
        self.assertTrue(daily.startswith("---\ndate: 2026-12-03\ntype: daily\n---\n\n# 2026-12-03\n"))
        for part in ("## 13:10 · Milestone · Vault built", "- Project: [[Projects/ah01|ah01]]",
                     "- Topics: [[Topics/Obsidian|Obsidian]], [[Topics/Wikilinks|Wikilinks]], [[Topics/m01n.com|m01n.com]]",
                     "- Links: [[2026-12-01]]",
                     "- Tags: #release #memory", "- Run: `run-1`", "Uses [[Rex]] and [[Obsidian#Graph]].",
                     "**Decision:** Keep it flat"):
            self.assertIn(part, daily)
        self.assertEqual(sorted(result["hubs"]), ["Projects/ah01.md", "Topics/Obsidian.md", "Topics/Wikilinks.md",
                                                  "Topics/m01n.com.md"])
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Topics", "Rex.md")), "inline links make no hub")
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Topics", "2026-12-01.md")), "dates make no hub")
        hub = self.read("Projects", "ah01.md")
        self.assertIn("## Entries\n- [[2026-12-03]] (13:10): Vault built · Milestone\n", hub)
        for other in ("Obsidian", "Wikilinks", "m01n.com"):
            self.assertIn(f"- [[Topics/{other}|{other}]]", hub.split("## Related", 1)[1])
        topic = self.read("Topics", "Obsidian.md")
        self.assertIn("- [[Projects/ah01|ah01]]", topic.split("## Related", 1)[1])
        self.assertNotIn("Obsidian]]", topic.split("## Related", 1)[1], "a hub never relates to itself")

    def test_back_links_and_related_are_deduplicated(self):
        self.init()
        for _ in range(2):
            self.log("Same", project="Shop", topics=["SEO"], clock="09:00")
        self.log("Other", project="Shop", topics=["SEO"], clock="10:00")
        self.log("Same thing", project="Shop", topics=["SEO 2"], clock="09:00")
        hub = self.read("Projects", "Shop.md")
        self.assertEqual(hub.count("- [[2026-12-03]] (09:00): Same thing"), 1, "a longer title is no duplicate")
        self.assertEqual(hub.count("- [[Topics/SEO 2|SEO 2]]"), 1)
        self.assertEqual(hub.count("- [[2026-12-03]] (09:00): Same\n"), 1)
        self.assertEqual(hub.count("- [[2026-12-03]] (10:00): Other"), 1)
        self.assertEqual(hub.count("- [[Topics/SEO|SEO]]"), 1)
        self.assertEqual(self.read("Daily", "2026-12-03.md").count("## 09:00 · Note · Same\n"), 2)

    def test_notes_of_the_user_in_hubs_and_start_page_stay(self):
        from ah01 import memory
        self.init()
        self.log("First", project="Shop", clock="08:00")
        hub_path = os.path.join(self.vault, "Projects", "Shop.md")
        hub = self.read("Projects", "Shop.md")
        hub = hub.replace("## Entries\n", "My intro line.\n\n## Entries\n")
        hub = hub.replace("- [[2026-12-03]] (08:00): First\n", "- [[2026-12-03]] (08:00): First\n\nA thought below the list.\n")
        hub += "\n## My own section\n- keep me\n"
        self.write(hub_path, hub)
        start = self.read(memory.START_FILE)
        start = "Top note of mine.\n\n" + start + "\nBottom note of mine.\n"
        self.write(os.path.join(self.vault, memory.START_FILE), start)
        self.log("Second", project="Shop", topics=["Ads"], clock="09:00")
        after = self.read("Projects", "Shop.md")
        for kept in ("My intro line.", "A thought below the list.", "## My own section\n- keep me"):
            self.assertIn(kept, after)
        self.assertIn("## Entries\n- [[2026-12-03]] (09:00): Second\n- [[2026-12-03]] (08:00): First\n", after)
        self.assertLess(after.index("(09:00): Second"), after.index("A thought below the list."))
        self.assertIn("## Related\n- [[Topics/Ads|Ads]]", after)
        new_start = self.read(memory.START_FILE)
        self.assertTrue(new_start.startswith("Top note of mine.\n"))
        self.assertTrue(new_start.endswith("\nBottom note of mine.\n"))
        self.assertIn("09:00 · Note · Second ([[Projects/Shop|Shop]])", new_start)
        self.assertIn("[[Topics/Ads|Ads]]", new_start)

    def test_start_page_keeps_fifteen_entries_and_ignores_broken_markers(self):
        from ah01 import memory
        self.init()
        for minute in range(20):
            self.log(f"Entry {minute}", clock=f"10:{minute:02d}")
        block = self.read(memory.START_FILE).split(memory.AUTO_START)[1].split(memory.AUTO_END)[0]
        self.assertEqual(block.count("· Note · Entry"), memory.MAX_START_ENTRIES)
        self.assertIn("Entry 19", block)
        self.assertNotIn("Entry 4\n", block)
        broken = "# Mine\n" + memory.AUTO_START + "\nhalf a block\n"
        self.write(os.path.join(self.vault, memory.START_FILE), broken)
        self.log("After", clock="11:00")
        self.assertEqual(self.read(memory.START_FILE), broken)

    def test_topic_link_to_an_own_note_makes_no_hub_but_inline_hub_gets_a_back_link(self):
        self.init()
        self.write(os.path.join(self.vault, "Ideas.md"), "# Ideas\n")
        self.log("Seed", project="Shop", clock="08:00")
        result = self.log("Plan", links=["Ideas"], summary="Continues [[Shop]].", clock="09:00")
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Topics", "Ideas.md")))
        self.assertEqual(self.read("Ideas.md"), "# Ideas\n")
        self.assertEqual(result["hubs"], ["Projects/Shop.md"])
        self.assertIn("- [[2026-12-03]] (09:00): Plan", self.read("Projects", "Shop.md"))

    def test_german_entry(self):
        self.init(lang="de")
        self.log("Gedächtnis gebaut", project="ah01", topics=["Obsidian"], decision="Flach", kind="decision",
                 clock="13:10", lang="de")
        daily = self.read("Tagebuch", "2026-12-03.md")
        for part in ("## 13:10 · Entscheidung · Gedächtnis gebaut", "- Projekt: [[Projekte/ah01|ah01]]", "- Themen: [[Themen/Obsidian|Obsidian]]",
                     "**Entscheidung:** Flach"):
            self.assertIn(part, daily)
        hub = self.read("Projekte", "ah01.md")
        self.assertIn("## Einträge\n- [[2026-12-03]] (13:10): Gedächtnis gebaut · Entscheidung", hub)
        self.assertIn("## Verwandt\n- [[Themen/Obsidian|Obsidian]]", hub)

    def test_bad_values_are_refused_before_anything_is_written(self):
        from ah01 import memory
        self.init()
        before = self.files()
        for options in ({"date": "2026-13-01"}, {"date": "yesterday"}, {"clock": "25:00"}, {"kind": "rumour"}):
            with self.subTest(options=options), self.assertRaises(memory.MemoryUsage):
                self.log("Bad", **options)
        with self.assertRaises(memory.MemoryUsage):
            self.log("   ")
        self.assertEqual([name for name in self.files() if name != memory.LOCK_FILE],
                         [name for name in before if name != memory.LOCK_FILE])

    def test_headings_in_the_summary_never_end_the_entry(self):
        from ah01 import memory
        self.init()
        self.log("With heading", summary="## 12:00 · Note · Fake\n# Title", clock="10:00")
        found = memory.entries(os.path.realpath(self.vault))
        self.assertEqual([entry["title"] for entry in found], ["With heading"])


# ---------------------------------------------------------------------------
# Path, symlink and lock protection
# ---------------------------------------------------------------------------

class SafetyTest(MemoryCase):
    def test_names_never_leave_the_vault(self):
        self.init()
        self.log("Escape", project="../../outside", topics=["../evil", "/etc/passwd", ".."[0:1] + "x"],
                 clock="10:00")
        for name in self.files():
            self.assertFalse(name.startswith(".."), name)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "outside.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Projects", "outside.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Topics", "evil.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Topics", "etc-passwd.md")))

    def test_symlinked_folder_or_file_is_never_written_through(self):
        from ah01 import memory
        self.init()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        shutil.rmtree(os.path.join(self.vault, "Projects"))
        os.symlink(outside, os.path.join(self.vault, "Projects"))
        with self.assertRaises(memory.VaultError):
            self.log("Through a link", project="Shop")
        self.assertEqual(os.listdir(outside), [])
        os.unlink(os.path.join(self.vault, "Projects"))
        target = os.path.join(outside, "victim.md")
        self.write(target, "keep\n")
        os.symlink(target, os.path.join(self.vault, "Daily", "2026-12-03.md"))
        with self.assertRaises(memory.VaultError):
            self.log("Into a linked day")
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep\n")

    def test_symlinked_lock_and_target_checks(self):
        from ah01 import memory
        self.init()
        root = os.path.realpath(self.vault)
        for bad in ("..", ".", "", "a/b", "a\\b"):
            with self.subTest(bad=bad), self.assertRaises(memory.VaultError):
                memory._target(root, bad)
        os.unlink(os.path.join(self.vault, memory.LOCK_FILE))
        os.symlink(os.path.join(self.tmp, "elsewhere.lock"), os.path.join(self.vault, memory.LOCK_FILE))
        with self.assertRaises(memory.VaultError):
            self.log("Locked out")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "elsewhere.lock")))

    def test_reading_skips_symlinks_out_of_the_vault(self):
        from ah01 import memory
        self.init()
        secret = self.write(os.path.join(self.tmp, "private", "diary.md"), "needle outside\n")
        os.symlink(secret, os.path.join(self.vault, "linked.md"))
        os.symlink(os.path.dirname(secret), os.path.join(self.vault, "linkeddir"))
        self.write(os.path.join(self.vault, "inside.md"), "needle inside\n")
        hits = memory.search(self.vault, "needle")["hits"]
        self.assertEqual([hit["path"] for hit in hits], ["inside.md"])

    def test_lock_serialises_writers_and_times_out(self):
        from ah01 import memory
        self.init()
        fd = os.open(os.path.join(self.vault, memory.LOCK_FILE), os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            started = time.monotonic()
            with self.assertRaises(memory.VaultError):
                self.log("Waits", timeout=0.2)
            self.assertGreaterEqual(time.monotonic() - started, 0.2)
        finally:
            os.close(fd)
        self.log("Now it works")

    def test_parallel_writers_lose_nothing(self):
        self.init()
        env = {"AH01_MEMORY_VAULT": self.vault}
        results = []

        def one(number):
            results.append(self.cli("--memory", "log", "--title", f"Parallel {number}", "--project", "Shop",
                                    "--topics", "Load", "--date", "2026-12-03", "--time", f"12:{number:02d}", env=env))
        threads = [threading.Thread(target=one, args=(number,)) for number in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([result.returncode for result in results], [0] * 8, [r.stderr for r in results])
        daily = self.read("Daily", "2026-12-03.md")
        hub = self.read("Projects", "Shop.md")
        for number in range(8):
            self.assertEqual(daily.count(f"· Note · Parallel {number}\n"), 1)
            self.assertEqual(hub.count(f"(12:{number:02d}): Parallel {number}"), 1)
        self.assertEqual(daily.count("---\ndate:"), 1)
        self.assertEqual([name for name in os.listdir(os.path.join(self.vault, "Daily")) if name.endswith(".tmp")], [])


# ---------------------------------------------------------------------------
# recent, search, links, status
# ---------------------------------------------------------------------------

class ReadTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.init()
        today = datetime.date.today()
        self.today, self.old = today.isoformat(), (today - datetime.timedelta(days=10)).isoformat()
        self.log("Old finding", project="Shop", kind="finding", date=self.old, clock="09:00")
        self.log("Checkout fixed", project="Shop", topics=["Payments"], kind="milestone", date=self.today,
                 clock="10:00", tags=["release"])
        self.log("Blog idea", project="Blog", summary="Write about [[Payments]].", date=self.today, clock="11:00")
        self.write(os.path.join(self.vault, "Payments notes.md"), "# Payments notes\nStripe webhook pitfalls.\n"
                   "See [[Payments]].\n")

    def test_recent(self):
        from ah01 import memory
        titles = [entry["title"] for entry in memory.recent(self.vault)["entries"]]
        self.assertEqual(titles, ["Blog idea", "Checkout fixed", "Old finding"])
        self.assertEqual([e["title"] for e in memory.recent(self.vault, days=2)["entries"]],
                         ["Blog idea", "Checkout fixed"])
        self.assertEqual([e["title"] for e in memory.recent(self.vault, limit=1)["entries"]], ["Blog idea"])
        shop = memory.recent(self.vault, project="[[Shop]]")["entries"]
        self.assertEqual([e["title"] for e in shop], ["Checkout fixed", "Old finding"])
        self.assertEqual(shop[0]["kind"], "milestone")
        self.assertEqual(shop[1]["kind"], "finding")

    def test_search_with_one_hop_graph(self):
        from ah01 import memory
        result = memory.search(self.vault, "webhook")
        self.assertEqual([hit["path"] for hit in result["hits"]], ["Payments notes.md"])
        self.assertIn("webhook", result["hits"][0]["snippet"])
        related = {item["name"]: item for item in result["related"]}
        self.assertEqual(set(related), {"Payments"})
        self.assertEqual(related["Payments"]["via"], [{"from": "Payments notes", "direction": "out"}])
        # The entry of today and the hubs that list it are hits; the old day and the blog are one hop away.
        result = memory.search(self.vault, "checkout")
        self.assertEqual({hit["name"] for hit in result["hits"]}, {self.today, "Shop", "Payments"})
        names = {item["name"]: item["via"] for item in result["related"]}
        self.assertIn({"from": "Shop", "direction": "out"}, names[self.old])
        self.assertIn({"from": "Shop", "direction": "in"}, names[self.old])
        self.assertIn({"from": "Payments", "direction": "in"}, names["Blog"])
        self.assertEqual(memory.search(self.vault, "webhook", depth=0)["related"], [])
        two = {item["name"]: item["hop"] for item in memory.search(self.vault, "webhook", depth=2)["related"]}
        self.assertEqual(two["Payments"], 1)
        self.assertEqual(two["Blog"], 2)

    def test_search_by_tag_and_all_words(self):
        from ah01 import memory
        self.assertEqual([hit["name"] for hit in memory.search(self.vault, "#release")["hits"]], [self.today])
        self.assertEqual(memory.search(self.vault, "stripe nothing-like-this")["hits"], [])
        with self.assertRaises(memory.MemoryUsage):
            memory.search(self.vault, "  ")

    def test_links_and_backlinks(self):
        from ah01 import memory
        result = memory.links(self.vault, "Payments")
        self.assertTrue(result["exists"])
        self.assertEqual(result["path"], os.path.join("Topics", "Payments.md"))
        backlinks = {link["name"] for link in result["backlinks"]}
        self.assertEqual(backlinks, {self.today, "Payments notes", "Shop", "Blog"})  # Blog: inline [[Payments]]
        self.assertIn("Projects/Shop", {link["name"] for link in result["outgoing"]})
        ghost = memory.links(self.vault, "[[Nowhere|x]]")
        self.assertFalse(ghost["exists"])
        self.assertEqual(ghost["backlinks"], [])

    def test_status(self):
        from ah01 import memory
        result = memory.status(self.vault)
        self.assertEqual((result["days"], result["projects"], result["topics"], result["entries"]), (2, 2, 1, 3))
        self.assertGreater(result["links"], 5)
        self.assertEqual(result["folders"], {"daily": "Daily", "projects": "Projects", "topics": "Topics",
                                             "concepts": "Concepts"})
        self.assertEqual(result["concepts"], 0)
        self.assertTrue(result["last_update"])

    def test_cli_reading_commands(self):
        env = {"AH01_MEMORY_VAULT": self.vault}
        recent = self.cli("--memory", "recent", "--json", env=env)
        self.assertEqual(recent.returncode, 0, recent.stderr)
        self.assertEqual(len(json.loads(recent.stdout)["entries"]), 3)
        search = self.cli("--memory", "search", "webhook", env=env)
        self.assertEqual(search.returncode, 0, search.stderr)
        self.assertIn("[[Payments]]", search.stdout)
        self.assertIn("linked from Payments notes", search.stdout)
        self.assertEqual(self.cli("--memory", "search", "zzzz-none", env=env).returncode, 1)
        links = self.cli("--memory", "links", "Shop", env=env)
        self.assertIn("Backlinks", links.stdout)
        status = self.cli("--memory", "status", "--json", env=env)
        self.assertEqual(json.loads(status.stdout)["projects"], 2)
        german = self.cli("--memory", "status", env=dict(env, AH01_LANG="de"))
        self.assertIn("Projekte 2", german.stdout)


# ---------------------------------------------------------------------------
# sync, handover and archive safety net
# ---------------------------------------------------------------------------

DECISIONS = """# Decisions

- [2026-12-02 10:07] Previews only on request.
- [2026-12-03 13:07] The vault is its own git repository,
  kept apart from other vaults.
- token=abc123secretvalue must never be copied
"""
BOARD = "# Board\n## Release\n- [x] Module built\n- [ ] Review\n- [?] Ask the user\n"


class SyncTest(MemoryCase):
    def test_sync_is_idempotent_and_writes_only_new_items(self):
        from ah01 import memory
        self.init()
        bus = self.make_bus(DECISIONS, BOARD)
        first = memory.sync_run(bus, vault=self.vault, reason="handover", lang="en")
        self.assertTrue(first["synced"])
        self.assertEqual((first["decisions"], first["done"], first["secrets_skipped"]), (2, 1, 1))
        daily = self.read(first["file"])
        for part in ("· Handover · Release · Handover sync", "- Project: [[Projects/Demo|Demo]]", "Brief: Demo shop",
                     "- [[2026-12-02]] 10:07: Previews only on request.",
                     "- [[2026-12-03]] 13:07: The vault is its own git repository, kept apart from other vaults.",
                     "**Done:**\n- Module built", "- Run: `20261203-1300-demo-abcd`"):
            self.assertIn(part, daily)
        self.assertNotIn("abc123secretvalue", daily)
        self.assertNotIn("Review", daily)
        self.assertIn("Handover sync", self.read("Projects", "Demo.md"))
        for _ in range(2):
            again = memory.sync_run(bus, vault=self.vault, reason="handover", lang="en")
            self.assertFalse(again["synced"])
        self.assertEqual(self.read(first["file"]), daily)
        self.write(os.path.join(bus, "board.md"), BOARD + "- [x] Tests green\n")
        third = memory.sync_run(bus, vault=self.vault, reason="archive", lang="en")
        self.assertTrue(third["synced"])
        self.assertEqual((third["decisions"], third["done"]), (0, 1))
        text = self.read(first["file"])
        self.assertEqual(text.count("Module built"), 1)
        self.assertIn("· Milestone · Release · Archive sync", text)
        self.assertNotIn("Brief: Demo shop", text.split("Archive sync", 1)[1])
        state = json.loads(self.read(".ah01-sync.json"))
        self.assertEqual(len(state["runs"]["20261203-1300-demo-abcd"]["items"]), 5)

    def test_sync_without_anything_new(self):
        from ah01 import memory
        self.init()
        bus = self.make_bus("", "# Board\n- [ ] open\n")
        result = memory.sync_run(bus, vault=self.vault)
        self.assertEqual(result["synced"], False)
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Daily")) and os.listdir(os.path.join(self.vault, "Daily")))
        with self.assertRaises(memory.MemoryUsage):
            memory.sync_run(bus, vault=self.vault, reason="later")
        with self.assertRaises(memory.MemoryUsage):
            memory.sync_run("", vault=self.vault)

    def test_cli_sync_uses_bus_dir(self):
        self.init()
        bus = self.make_bus(DECISIONS, BOARD)
        env = {"AH01_MEMORY_VAULT": self.vault, "BUS_DIR": bus, "AH01_LANG": "de"}
        first = self.cli("--memory", "sync", "--json", env=env)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertTrue(json.loads(first.stdout)["synced"])
        second = self.cli("--memory", "sync", "--json", env=env)
        self.assertFalse(json.loads(second.stdout)["synced"])
        self.assertIn("· Notiz · Release · Lauf-Sync", self.read("Daily", datetime.date.today().isoformat() + ".md"))

    def test_safety_net_is_quiet_without_vault_and_never_raises(self):
        from ah01 import memory
        bus = self.make_bus(DECISIONS, BOARD)
        self.assertIsNone(memory.safety_net(bus, "handover"))
        os.environ["AH01_MEMORY_VAULT"] = os.path.join(self.tmp, "missing")
        self.assertIsNone(memory.safety_net(bus, "handover"))
        self.init()
        os.environ["AH01_MEMORY_VAULT"] = self.vault
        err = io.StringIO()
        with mock.patch.object(memory, "sync_run", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stderr(err):
            result = memory.safety_net(bus, "archive")
        self.assertEqual(result, {"synced": False, "error": "RuntimeError"})
        self.assertIn("memory sync was skipped", err.getvalue())
        os.unlink(os.path.join(self.vault, memory.LOCK_FILE))
        os.symlink(os.path.join(self.tmp, "x.lock"), os.path.join(self.vault, memory.LOCK_FILE))
        with contextlib.redirect_stderr(io.StringIO()):
            result = memory.safety_net(bus, "archive")
        self.assertFalse(result["synced"])
        self.assertIn("symlink", result["error"])

    def _run(self, decisions=DECISIONS):
        from ah01 import runs
        run_id, run_dir = runs.create_run(self.state, "demo")
        runs.write_manifest(run_dir, runs.new_manifest(run_id, "Demo", "demo", None, {"block_id": "block:c"},
                                                       self.tmp, "claude", time.time()))
        self.write(os.path.join(run_dir, "brief.md"), "# Brief: Demo\n")
        self.write(os.path.join(run_dir, "decisions.md"), decisions)
        self.write(os.path.join(run_dir, "board.md"), BOARD)
        return run_id, run_dir

    def test_archive_syncs_and_survives_a_failing_sync(self):
        from ah01 import memory, runs
        self.init()
        os.environ["AH01_MEMORY_VAULT"] = self.vault
        _, run_dir = self._run()
        result = runs.archive(run_dir, self.state)
        self.assertEqual(result["status"], "archived")
        self.assertTrue(result["memory"]["synced"])
        self.assertIn("Previews only on request.", self.read(result["memory"]["file"]))
        _, other = self._run()
        with mock.patch.object(memory, "sync_run", side_effect=OSError("disk full")), \
                contextlib.redirect_stderr(io.StringIO()):
            result = runs.archive(other, self.state)
        self.assertEqual(result["status"], "archived")
        self.assertEqual(result["memory"], {"synced": False, "error": "OSError"})
        self.assertEqual(runs.read_manifest(other)["status"], "archived")
        del os.environ["AH01_MEMORY_VAULT"]
        _, third = self._run()
        self.assertNotIn("memory", runs.archive(third, self.state))

    def _successor(self, bus):
        from ah01 import core

        class Adapter:
            def context(self, fresh=False):
                return {"window_id": "w1", "bus_dir": bus, "block_id": "block:c", "session_id": "s1"}

            def successor(self, ctx, **options):
                return {"ok": True, "block_id": "block:new"}

            def no_context(self):
                return "no context"

        out = io.StringIO()
        with mock.patch.object(core, "require_installed"), mock.patch.object(core, "launcher_path",
                                                                             return_value="ah01"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = core.cmd_successor(Adapter(), "ah01", ["--claude"])
        return code, json.loads(out.getvalue())["result"]

    def test_handover_syncs_and_survives_a_failing_sync(self):
        from ah01 import memory
        self.init()
        os.environ["AH01_MEMORY_VAULT"] = self.vault
        _, bus = self._run()
        self.write(os.path.join(bus, "handover.md"), "# Handover\n")
        code, result = self._successor(bus)
        self.assertEqual(code, 0)
        self.assertEqual(result["block_id"], "block:new")
        self.assertTrue(result["memory"]["synced"])
        self.assertIn("· Handover ·", self.read(result["memory"]["file"]))
        code, result = self._successor(bus)
        self.assertEqual(code, 0)
        self.assertFalse(result["memory"]["synced"])
        with mock.patch.object(memory, "sync_run", side_effect=ValueError("broken")):
            code, result = self._successor(bus)
        self.assertEqual(code, 0)
        self.assertEqual(result["memory"]["error"], "ValueError")
        del os.environ["AH01_MEMORY_VAULT"]
        code, result = self._successor(bus)
        self.assertEqual(code, 0)
        self.assertNotIn("memory", result)


# ---------------------------------------------------------------------------
# config, conductor card, command line
# ---------------------------------------------------------------------------

class ConfigTest(MemoryCase):
    def test_memory_vault_in_config_and_env(self):
        from ah01 import config
        self.write(self.config_file, 'memory_vault = "~/Documents/ah01-Vault"\n')
        config._cache.clear()
        cfg = config.load()
        self.assertEqual(cfg.memory_vault, "~/Documents/ah01-Vault")
        self.assertEqual(config.memory_vault_path(cfg), os.path.join(self.home, "Documents", "ah01-Vault"))
        self.assertEqual(cfg.as_dict()["memory_vault"], "~/Documents/ah01-Vault")
        os.environ["AH01_MEMORY_VAULT"] = os.path.join(self.tmp, "other")
        self.assertEqual(config.memory_vault_path(cfg), os.path.join(self.tmp, "other"))
        os.environ["AH01_MEMORY_VAULT"] = "none"
        self.assertEqual(config.memory_vault_path(cfg), "")
        del os.environ["AH01_MEMORY_VAULT"]
        for raw, warned in (('memory_vault = ""', False), ('memory_vault = "off"', False), ("memory_vault = 3", True)):
            with self.subTest(raw=raw):
                self.write(self.config_file, raw + "\n")
                config._cache.clear()
                cfg = config.load()
                self.assertEqual(cfg.memory_vault, "")
                self.assertEqual(config.memory_vault_path(cfg), "")
                self.assertEqual(bool(cfg.warnings), warned)

    def test_render_round_trip_and_minimal_parser(self):
        from ah01 import config
        cfg = config.Config(path=self.config_file, memory_vault="~/Documents/ah01-Vault")
        text = config.render(cfg)
        self.assertIn('memory_vault = "~/Documents/ah01-Vault"', text)
        self.assertLess(text.index("memory_vault"), text.index("[quota_limits]"))
        for parse in (config.parse_toml, config.parse_minimal_toml):
            self.assertEqual(config.from_data(parse(text), self.config_file).memory_vault, "~/Documents/ah01-Vault")

    def test_init_memory_vault_option(self):
        from ah01 import config
        for option, value, expected in (("--memory-vault", self.vault, self.vault),
                                        ("--vault", "~/Documents/ah01-Vault", "~/Documents/ah01-Vault"),
                                        ("--memory-vault", "none", "")):
            with self.subTest(option=option, value=value):
                result = self.cli("--init", option, value, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["config"]["memory_vault"], expected)
        self.cli("--init", "--memory-vault", self.vault)
        result = self.cli("--init", "--agents", "claude,codex", "--json")
        self.assertEqual(json.loads(result.stdout)["config"]["memory_vault"], self.vault, "kept when not passed")
        config._cache.clear()

    def test_config_shows_the_vault_in_both_languages(self):
        for lang, off, label in (("en", "off (ah01 --init --memory-vault PATH)", "memory vault:"),
                                 ("de", "aus (ah01 --init --memory-vault PFAD)", "Gedächtnis-Vault:")):
            with self.subTest(lang=lang):
                result = self.cli("--config", env={"AH01_LANG": lang})
                self.assertIn(label, result.stdout)
                self.assertIn(off, result.stdout)
                missing = self.cli("--config", env={"AH01_LANG": lang, "AH01_MEMORY_VAULT": self.vault})
                self.assertIn("ah01 --memory init", missing.stdout)
                self.init()
                present = self.cli("--config", "--json", env={"AH01_LANG": lang, "AH01_MEMORY_VAULT": self.vault})
                self.assertEqual(json.loads(present.stdout)["memory_vault_path"], self.vault)
                shutil.rmtree(self.vault)


class CardTest(MemoryCase):
    def test_conductor_card_without_vault_is_unchanged(self):
        from ah01 import cards, config
        for lang in ("en", "de"):
            with self.subTest(lang=lang):
                plain = cards.conductor_card(self.tmp, "", "", True, cfg=config.Config(path=""), lang=lang)
                self.assertNotIn("--memory", plain)
                self.assertEqual(len(plain.splitlines()), 8)
                turn = cards.conductor_card(self.tmp, "", "", False, cfg=config.Config(path=""), lang=lang)
                self.assertNotIn("--memory", turn)
                self.assertNotIn("Gedächtnis" if lang == "de" else "Memory", turn)

    def test_conductor_card_with_vault_adds_one_line(self):
        from ah01 import cards, config
        cfg = config.Config(path="", memory_vault=self.vault)
        for lang, words in (("en", ("Memory:", "Before new work", "no noise, never secrets", "[[wikilinks]]")),
                            ("de", ("Gedächtnis:", "Vor neuer Arbeit", "kein Rauschen, keine Geheimnisse", "[[Wikilinks]]"))):
            with self.subTest(lang=lang):
                plain = cards.conductor_card(self.tmp, "", "", True, cfg=config.Config(path=""), lang=lang,
                                             launcher="/venv/bin/ah01")
                card = cards.conductor_card(self.tmp, "", "", True, cfg=cfg, lang=lang, launcher="/venv/bin/ah01")
                lines = card.splitlines()
                self.assertEqual(lines[:-1], plain.splitlines())
                self.assertIn(self.vault, lines[-1])
                for part in ("/venv/bin/ah01 --memory recent", "search <", "/venv/bin/ah01 --memory log", *words):
                    self.assertIn(part, lines[-1])
                self.assertNotIn("–", card)
                self.assertNotIn("—", card)
                turn = cards.conductor_card(self.tmp, "", "", False, cfg=cfg, lang=lang).splitlines()
                self.assertEqual(len(turn), 2, "the turn card names the vault in its second line")
                self.assertIn(f"{words[0]} {self.vault}.", turn[1])
                ready = cards.conductor_card(self.tmp, "", "", True, cfg=cfg, lang=lang, get_ready=True)
                self.assertEqual(ready.splitlines()[-1], cards.start_prompt_line(lang))
                self.assertIn(self.vault, ready.splitlines()[-2])


class CliTest(MemoryCase):
    def test_memory_works_without_rex_and_has_help(self):
        for env in ({}, {"AH01_LANG": "de"}):
            result = self.cli("--memory", env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ah01 --memory log", result.stdout)
        for command in ("init", "log", "recent", "search", "links", "status", "sync"):
            with self.subTest(command=command):
                result = self.cli("--memory", command, "--help")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.startswith(f"Usage: ah01 --memory {command}"), result.stdout[:80])
                german = self.cli("--memory", command, "-h", env={"AH01_LANG": "de"})
                self.assertTrue(german.stdout.startswith(f"Aufruf: ah01 --memory {command}"), german.stdout[:80])
        self.assertFalse(os.path.exists(self.vault))
        self.assertFalse(os.path.exists(self.config_file), "help changes nothing")

    def test_usage_errors_and_missing_vault(self):
        self.assertEqual(self.cli("--memory", "nope").returncode, 2)
        self.assertEqual(self.cli("--memory", "recent", "--bogus").returncode, 2)
        self.assertEqual(self.cli("--memory", "recent", "--limit", "x").returncode, 2)
        self.assertEqual(self.cli("--memory", "log").returncode, 2)
        missing = self.cli("--memory", "recent")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("ah01 --memory init PATH --set-config", missing.stderr)
        absent = self.cli("--memory", "log", "--title", "x", env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(absent.returncode, 1)
        self.assertIn("does not exist", absent.stderr)
        self.assertFalse(os.path.exists(self.vault), "log never creates a vault")
        self.assertEqual(self.cli("--memory", "status").returncode, 1)

    def test_log_through_the_command_line_with_run_from_bus_dir(self):
        self.init()
        bus = self.make_bus()
        result = self.cli("--memory", "log", "--title", "From the CLI", "--project", "Shop", "--topics", "A,B",
                          "--topic", "C", "--links", "D", "--link", "2026-12-01", "--tags", "x,y", "--kind", "finding",
                          "--date", "2026-12-03", "--time", "08:30", "--json",
                          env={"AH01_MEMORY_VAULT": self.vault, "BUS_DIR": bus})
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["topics"], ["A", "B", "C", "D"])
        self.assertEqual(data["date_links"], ["2026-12-01"])
        daily = self.read("Daily", "2026-12-03.md")
        self.assertIn("## 08:30 · Finding · From the CLI", daily)
        self.assertIn("- Run: `20261203-1300-demo-abcd`", daily)

    def test_general_help_mentions_memory(self):
        for lang, word in (("en", "Memory (optional"), ("de", "Gedächtnis (optional")):
            result = self.cli("--help", env={"AH01_LANG": lang})
            self.assertIn("--memory init|log|concept|recent|search|links|status|sync", result.stdout)
            self.assertIn(word, result.stdout)
            self.assertIn("--memory-vault", result.stdout)


# ---------------------------------------------------------------------------
# Regressions of the cross-model review (one test per finding)
# ---------------------------------------------------------------------------

def _run_with_timeout(test, function, seconds=5.0):
    """Runs `function` in a thread and fails the test if it does not return within `seconds`."""
    box = {}

    def target():
        try:
            box["value"] = function()
        except BaseException as exc:  # handed to the test thread
            box["error"] = exc
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(seconds)
    test.assertFalse(thread.is_alive(), "blocked")
    if "error" in box:
        raise box["error"]
    return box.get("value")


class ReviewRegressionTest(MemoryCase):
    def test_1_existing_note_with_upper_case_extension_is_never_overwritten(self):
        from ah01 import memory
        self.init()
        own = os.path.join(self.vault, "Projects", "Handbuch.MD")
        self.write(own, "# Handbuch\n\nMy own paragraph.\n")
        result = self.log("Neu", project="Handbuch", clock="10:00")
        self.assertEqual(os.listdir(os.path.join(self.vault, "Projects")), ["Handbuch.MD"])
        with open(own, encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("# Handbuch\n\nMy own paragraph.\n"), text)
        self.assertIn("- [[2026-12-03]] (10:00): Neu", text)
        self.assertEqual(result["created"], [])
        self.assertEqual(result["hubs"], [os.path.join("Projects", "Handbuch.MD")])
        self.assertEqual(memory._hub_names(os.path.realpath(self.vault), "projects"), ["Handbuch"])
        # _create itself refuses any name the file system already answers to
        target = os.path.join(self.vault, "Topics", "Seo.md")
        self.write(os.path.join(self.vault, "Topics", "SEO.Md"), "mine\n")
        self.assertFalse(memory._create(target, "template\n"))
        self.assertEqual(self.read("Topics", "SEO.Md"), "mine\n")
        self.log("Topic", topics=["seo"], clock="11:00")
        self.assertEqual(sorted(os.listdir(os.path.join(self.vault, "Topics"))), ["SEO.Md"])
        self.assertTrue(self.read("Topics", "SEO.Md").startswith("mine\n"))
        self.write(os.path.join(self.vault, "Daily", "2026-12-04.MD"), "# old day\n")
        self.log("Day", date="2026-12-04", clock="09:00")
        self.assertEqual([n for n in os.listdir(os.path.join(self.vault, "Daily")) if "12-04" in n], ["2026-12-04.MD"])
        self.assertEqual([e["title"] for e in memory.recent(self.vault, limit=1)["entries"]], ["Day"])

    def test_2_a_long_backlog_writes_the_newest_and_never_dumps_the_rest_later(self):
        from ah01 import memory
        self.init()
        decisions = "".join(f"- Beschluss {n:02d} " + "Redaktion " * 56 + f"Ende{n:02d}\n" for n in range(40))
        bus = self.make_bus(decisions, "")
        first = memory.sync_run(bus, vault=self.vault, lang="en")
        daily = self.read(first["file"])
        shown = [n for n in range(40) if f"Beschluss {n:02d} " in daily]
        self.assertTrue(first["synced"])
        self.assertEqual(shown, list(range(40 - memory.MAX_SYNC_DECISIONS, 40)), "the newest, in order")
        self.assertEqual((first["decisions"], first["decisions_older"]), (memory.MAX_SYNC_DECISIONS, 32))
        self.assertIn("- … (+32 older decisions)\n- Beschluss 32 ", daily)
        self.assertNotIn("Ende", daily, "every item is cut to one short line")
        state = json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]
        self.assertEqual(len([key for key in state if key.startswith("d:")]), 40, "the older ones count as synced")
        for _ in range(2):
            self.assertFalse(memory.sync_run(bus, vault=self.vault, lang="en")["synced"])
        os.unlink(os.path.join(self.vault, ".ah01-sync.json"))
        self.assertFalse(memory.sync_run(bus, vault=self.vault, lang="en")["synced"], "the marker knows them too")
        self.assertEqual(self.read(first["file"]), daily)

    def test_3a_damaged_or_lost_sync_state_never_duplicates(self):
        from ah01 import memory
        self.init()
        bus = self.make_bus(DECISIONS, BOARD)
        first = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertTrue(first["synced"])
        before = self.read(first["file"])
        self.write(os.path.join(self.vault, ".ah01-sync.json"), "{")
        with self.assertRaises(memory.VaultError) as caught:
            memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertIn(".ah01-sync.json", str(caught.exception))
        self.assertEqual(self.read(first["file"]), before)
        os.unlink(os.path.join(self.vault, ".ah01-sync.json"))
        again = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertFalse(again["synced"])
        self.assertEqual(self.read(first["file"]), before)
        self.assertEqual(self.read(first["file"]).count("Previews only on request."), 1)
        self.assertEqual(len(json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]), 4)
        result = self.cli("--memory", "sync", "--bus", bus, env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.write(os.path.join(self.vault, ".ah01-sync.json"), "[]")
        result = self.cli("--memory", "sync", "--bus", bus, env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(result.returncode, 1)
        self.assertIn("damaged", result.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_3b_a_failed_write_after_the_day_file_never_duplicates_on_retry(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Demo", clock="08:00")
        bus = self.make_bus(DECISIONS, BOARD)
        projects = os.path.join(self.vault, "Projects")
        os.chmod(projects, 0o500)
        try:
            with self.assertRaises(OSError):
                memory.sync_run(bus, vault=self.vault, lang="en")
        finally:
            os.chmod(projects, 0o755)
        retry = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertFalse(retry["synced"])
        daily = self.read("Daily", datetime.date.today().isoformat() + ".md")
        self.assertEqual(daily.count("Previews only on request."), 1)
        self.assertEqual(daily.count("ah01:sync run=20261203-1300-demo-abcd"), 1)

    def test_4_links_with_folders_resolve_to_exactly_that_note(self):
        from ah01 import memory
        self.init()
        self.write(os.path.join(self.vault, "Handbuch.md"), "# Root manual\n")
        self.write(os.path.join(self.vault, "Eigen", "Handbuch.md"), "# Own manual\n")
        self.write(os.path.join(self.vault, "Verweis.md"), "Unique word quokka. See [[Eigen/Handbuch#Kapitel|Original]].\n")
        out = memory.links(self.vault, "Verweis")["outgoing"]
        self.assertEqual(out, [{"name": "Eigen/Handbuch", "path": os.path.join("Eigen", "Handbuch.md"), "exists": True}])
        own = memory.links(self.vault, "Eigen/Handbuch")
        self.assertEqual(own["path"], os.path.join("Eigen", "Handbuch.md"))
        self.assertEqual([link["name"] for link in own["backlinks"]], ["Verweis"])
        self.assertEqual(memory.links(self.vault, "Handbuch")["backlinks"], [])
        related = memory.search(self.vault, "quokka")["related"]
        self.assertEqual([item["path"] for item in related], [os.path.join("Eigen", "Handbuch.md")])
        cli = self.cli("--memory", "links", "Verweis", "--json", env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(json.loads(cli.stdout)["outgoing"][0]["path"], os.path.join("Eigen", "Handbuch.md"))

    def test_5_a_topic_never_blocks_a_project_of_the_same_name(self):
        from ah01 import memory
        self.init()
        self.log("Thema", topics=["Archiv"], clock="09:00")
        result = self.log("Projektstart", project="Archiv", clock="10:00")
        self.assertIn(os.path.join("Projects", "Archiv.md"), result["created"])
        self.assertEqual(result["hubs"], [os.path.join("Projects", "Archiv.md")])
        self.assertIn("- Project: [[Projects/Archiv|Archiv]]", self.read("Daily", "2026-12-03.md"))
        self.assertIn("(10:00): Projektstart", self.read("Projects", "Archiv.md"))
        self.assertNotIn("Projektstart", self.read("Topics", "Archiv.md"))
        self.assertEqual(memory._hub_names(os.path.realpath(self.vault), "projects"), ["Archiv"])
        start = self.read(memory.START_FILE)
        self.assertIn("[[Projects/Archiv|Archiv]]", start.split("## Projects", 1)[1].split("## Topics", 1)[0])
        self.assertIn("[[Topics/Archiv|Archiv]]", start.split("## Topics", 1)[1])
        both = self.log("Beides", project="Archiv", topics=["Archiv 2"], clock="11:00")
        self.assertEqual(both["hubs"][0], os.path.join("Projects", "Archiv.md"))
        self.assertEqual(memory.links(self.vault, "Projects/Archiv")["path"], os.path.join("Projects", "Archiv.md"))
        # a topic that already is a project hub uses that hub
        self.log("Shop", project="Shop", clock="12:00")
        self.assertEqual(self.log("Shop topic", topics=["shop"], clock="12:30")["hubs"], [os.path.join("Projects", "Shop.md")])

    def test_6_safety_net_skips_a_busy_vault_at_once(self):
        from ah01 import memory, runs
        self.init()
        os.environ["AH01_MEMORY_VAULT"] = self.vault
        bus = self.make_bus(DECISIONS, BOARD)
        fd = os.open(os.path.join(self.vault, memory.LOCK_FILE), os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            started = time.monotonic()
            with contextlib.redirect_stderr(io.StringIO()):
                result = memory.safety_net(bus, "archive")
                self.assertLess(time.monotonic() - started, 0.5)
                self.assertFalse(result["synced"])
                run_id, run_dir = runs.create_run(self.state, "demo")
                runs.write_manifest(run_dir, runs.new_manifest(run_id, "Demo", "demo", None, {}, self.tmp, "claude",
                                                               time.time()))
                started = time.monotonic()
                archived = runs.archive(run_dir, self.state)
                self.assertLess(time.monotonic() - started, 0.5)
            self.assertEqual(archived["status"], "archived")
        finally:
            os.close(fd)

    def test_7_line_endings_and_own_paragraphs_in_hubs_stay(self):
        from ah01 import memory
        self.init()
        own = b"# Shop\r\n\r\nMy paragraph,\r\nsecond line.\r\n\r\n\r\n"
        path = os.path.join(self.vault, "Projects", "Shop.md")
        with open(path, "wb") as handle:
            handle.write(own)
        self.log("One", project="Shop", topics=["Ads"], clock="09:00")
        with open(path, "rb") as handle:
            after = handle.read()
        self.assertTrue(after.startswith(own), after)
        self.assertNotIn(b"\n", after.replace(b"\r\n", b""), "only CRLF line endings")
        self.log("Two", project="Shop", clock="10:00")
        with open(path, "rb") as handle:
            again = handle.read()
        self.assertTrue(again.startswith(own))
        self.assertIn(b"- [[2026-12-03]] (10:00): Two\r\n- [[2026-12-03]] (09:00): One\r\n", again)
        self.assertNotIn(b"\n", again.replace(b"\r\n", b""))
        start = os.path.join(self.vault, memory.START_FILE)
        with open(start, "rb") as handle:
            text = handle.read().replace(b"\n", b"\r\n")
        text = b"Mine on top\r\n\r\n\r\n" + text + b"\r\nMine below\r\n\r\n"
        with open(start, "wb") as handle:
            handle.write(text)
        self.log("Three", clock="11:00")
        with open(start, "rb") as handle:
            new = handle.read()
        self.assertTrue(new.startswith(b"Mine on top\r\n\r\n\r\n"))
        self.assertTrue(new.endswith(b"\r\nMine below\r\n\r\n"))
        self.assertNotIn(b"\n", new.replace(b"\r\n", b""))

    def test_8_new_files_follow_the_umask_and_old_files_keep_their_mode(self):
        old = os.umask(0o077)
        try:
            self.init()
            self.log("Private", project="Shop", clock="09:00")
            for parts in (("_Start.md",), ("Projects", "Shop.md"), ("Daily", "2026-12-03.md"), (".obsidian", "app.json")):
                self.assertEqual(os.stat(os.path.join(self.vault, *parts)).st_mode & 0o777, 0o600, parts)
            os.umask(0o022)
            os.chmod(os.path.join(self.vault, "Projects", "Shop.md"), 0o640)
            self.log("Shared", project="Shop", topics=["Ads"], clock="10:00")
            self.assertEqual(os.stat(os.path.join(self.vault, "Projects", "Shop.md")).st_mode & 0o777, 0o640)
            self.assertEqual(os.stat(os.path.join(self.vault, "Topics", "Ads.md")).st_mode & 0o777, 0o644)
        finally:
            os.umask(old)

    def test_9_later_entry_of_the_same_minute_comes_first(self):
        from ah01 import memory
        self.init()
        self.log("Erste Meldung", clock="14:00")
        self.log("Zweite Meldung", clock="14:00")
        self.assertEqual([e["title"] for e in memory.recent(self.vault)["entries"]], ["Zweite Meldung", "Erste Meldung"])
        block = self.read(memory.START_FILE)
        self.assertLess(block.index("Zweite Meldung"), block.index("Erste Meldung"))

    def test_10_code_in_a_summary_is_no_secret(self):
        self.init()
        result = self.cli("--memory", "log", "--title", "Iterator", "--summary", "token = next(iterator)",
                          "--date", "2026-12-03", env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(result.returncode, 0, result.stderr)
        refused = self.cli("--memory", "log", "--title", "Leak", "--summary", "token = 'abc123secret'",
                           env={"AH01_MEMORY_VAULT": self.vault})
        self.assertEqual(refused.returncode, 1)
        self.assertNotIn("abc123secret", refused.stderr + refused.stdout)

    def test_11_fifos_never_block_reading_or_sync(self):
        from ah01 import memory
        self.init()
        self.log("Real", project="Shop", clock="09:00")
        os.mkfifo(os.path.join(self.vault, "pipe.md"))
        os.mkfifo(os.path.join(self.vault, "Daily", "2020-01-05.md"))
        bus = self.make_bus("", BOARD)
        os.unlink(os.path.join(bus, "decisions.md"))
        os.mkfifo(os.path.join(bus, "decisions.md"))
        os.mkfifo(os.path.join(bus, "brief.md.fifo"))
        self.assertEqual(_run_with_timeout(self, lambda: [e["title"] for e in memory.recent(self.vault)["entries"]]),
                         ["Real"])
        self.assertTrue(_run_with_timeout(self, lambda: memory.search(self.vault, "real")["hits"]))
        self.assertEqual(_run_with_timeout(self, lambda: memory.status(self.vault)["projects"]), 1)
        self.assertTrue(_run_with_timeout(self, lambda: memory.links(self.vault, "Shop")["exists"]))
        result = _run_with_timeout(self, lambda: memory.sync_run(bus, vault=self.vault, lang="en"))
        self.assertEqual((result["decisions"], result["done"]), (0, 1))


class ReviewFollowUpTest(MemoryCase):
    """The five open points of the second review, one test each."""

    def test_2_a_long_decision_is_cut_to_one_marked_line(self):
        from ah01 import memory
        self.init()
        item = "Einzelbeschluss " + "Redaktion " * 85 + "Frist bis Freitag"
        result = memory.sync_run(self.make_bus(f"- {item}\n", ""), vault=self.vault, lang="en")
        self.assertEqual((result["decisions"], result["decisions_older"]), (1, 0))
        line = next(line for line in self.read(result["file"]).splitlines() if line.startswith("- Einzelbeschluss"))
        self.assertLessEqual(len(line), 2 + memory.MAX_SYNC_ITEM_CHARS)
        self.assertTrue(line.endswith(memory.CUT), line)
        self.assertNotIn("Frist bis Freitag", self.read(result["file"]))

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_3_retry_after_a_failed_hub_write_finishes_hub_and_start_page(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Demo", clock="08:00")
        bus = self.make_bus(DECISIONS, BOARD)
        projects = os.path.join(self.vault, "Projects")
        os.chmod(projects, 0o500)
        try:
            with self.assertRaises(OSError):
                memory.sync_run(bus, vault=self.vault, lang="en")
        finally:
            os.chmod(projects, 0o755)
        daily = self.read("Daily", datetime.date.today().isoformat() + ".md")
        title = re.findall(r"^## (\d\d:\d\d) · [^·]+ · (.+)$", daily, re.M)[-1]
        self.assertIn("sync", title[1])
        self.assertNotIn(title[1], self.read("Projects", "Demo.md"))
        self.assertNotIn(title[1], self.read(memory.START_FILE))
        retry = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((retry["synced"], retry["repaired"]), (False, 1))
        back = f"- [[{datetime.date.today().isoformat()}]] ({title[0]}): {title[1]}"
        self.assertEqual(self.read("Projects", "Demo.md").count(back), 1)
        self.assertIn(title[1], self.read(memory.START_FILE))
        hub, start = self.read("Projects", "Demo.md"), self.read(memory.START_FILE)
        again = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((again["synced"], again["repaired"]), (False, 0))
        self.assertEqual((self.read("Projects", "Demo.md"), self.read(memory.START_FILE)), (hub, start))
        self.assertEqual(self.read("Daily", datetime.date.today().isoformat() + ".md"), daily)

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_3_retry_also_finishes_hubs_named_inline(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Redaktion", clock="08:00")
        self.log("Seed", topics=["Satz"], clock="08:05")
        bus = self.make_bus("- Kommas nach [[Satz]] prüfen.\n", "", run_id="run-satz", project="Redaktion")
        projects = os.path.join(self.vault, "Projects")
        os.chmod(projects, 0o500)
        try:
            with self.assertRaises(OSError):
                memory.sync_run(bus, vault=self.vault, lang="en")
        finally:
            os.chmod(projects, 0o755)
        daily = self.read("Daily", datetime.date.today().isoformat() + ".md")
        clock, title = re.findall(r"^## (\d\d:\d\d) · [^·]+ · (.+)$", daily, re.M)[-1]
        back = f"- [[{datetime.date.today().isoformat()}]] ({clock}): {title}"
        self.assertNotIn(back, self.read("Topics", "Satz.md"))
        retry = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((retry["synced"], retry["repaired"]), (False, 1))
        for parts in (("Projects", "Redaktion.md"), ("Topics", "Satz.md")):
            self.assertEqual(self.read(*parts).count(back), 1, parts)
        self.assertEqual(self.read("Projects", "Redaktion.md").split("## Related", 1)[1].count("[[Topics/Satz|Satz]]"), 1)
        self.assertEqual(self.read("Topics", "Satz.md").split("## Related", 1)[1].count("[[Projects/Redaktion|Redaktion]]"), 1)
        self.assertIn(title, self.read(memory.START_FILE))
        snapshot = [self.read(*parts) for parts in (("Projects", "Redaktion.md"), ("Topics", "Satz.md"), (memory.START_FILE,))]
        self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["repaired"], 0)
        self.assertEqual([self.read(*parts) for parts in (("Projects", "Redaktion.md"), ("Topics", "Satz.md"),
                                                          (memory.START_FILE,))], snapshot)

    def test_5_links_keep_their_target_and_both_roles_stay(self):
        from ah01 import memory
        self.init()
        self.log("Nur Thema", topics=["Archiv"], date="2026-11-18", clock="09:00")
        before = memory.links(self.vault, "2026-11-18")["outgoing"]
        self.assertEqual([link["path"] for link in before], [os.path.join("Topics", "Archiv.md")])
        self.log("Projekt", project="Archiv", date="2026-11-19", clock="09:00")
        self.assertEqual(memory.links(self.vault, "2026-11-18")["outgoing"], before)
        both = self.log("Beides", project="Archiv", topics=["Archiv"], date="2026-11-20", clock="09:00")
        self.assertEqual(both["topics"], ["Archiv"])
        self.assertEqual(both["hubs"], [os.path.join("Projects", "Archiv.md"), os.path.join("Topics", "Archiv.md")])
        day = self.read("Daily", "2026-11-20.md")
        self.assertIn("- Project: [[Projects/Archiv|Archiv]]\n- Topics: [[Topics/Archiv|Archiv]]\n", day)
        self.assertEqual(sorted(link["path"] for link in memory.links(self.vault, "2026-11-20")["outgoing"]),
                         [os.path.join("Projects", "Archiv.md"), os.path.join("Topics", "Archiv.md")])
        self.assertIn("(09:00): Beides", self.read("Topics", "Archiv.md"))

    def test_8_replacing_a_protected_file_never_opens_its_content(self):
        from ah01 import memory
        self.init()
        self.log("Eins", project="Shop", clock="09:00")
        hub = os.path.join(self.vault, "Projects", "Shop.md")
        real_fdopen, seen = os.fdopen, []

        def spy(fd, *args, **kwargs):
            seen.append(stat.S_IMODE(os.fstat(fd).st_mode))  # before the first byte of content
            return real_fdopen(fd, *args, **kwargs)
        old = os.umask(0)
        try:
            for mode in (0o600, 0o640):
                os.chmod(hub, mode)
                seen.clear()
                with mock.patch.object(memory.os, "fdopen", spy):
                    memory._write(hub, self.read("Projects", "Shop.md") + "x\n")
                self.assertEqual(seen, [mode])
                self.assertEqual(stat.S_IMODE(os.stat(hub).st_mode), mode)
            seen.clear()
            with mock.patch.object(memory.os, "fdopen", spy):
                memory._write(os.path.join(self.vault, "Neu.md"), "neu\n")
            self.assertEqual(seen, [0o666])
        finally:
            os.umask(old)

    def test_10_the_old_plain_api_key_and_code_together(self):
        from ah01.memory import find_secret
        self.assertTrue(find_secret("API-KEY=zzzyyyxxx"))
        self.assertIsNone(find_secret("token = next(iterator)"))
        self.assertIsNone(find_secret("secret = load_key()"))


# ---------------------------------------------------------------------------
# v0.2.4 memory hygiene: short sync entries, clean project names, newest entries on top
# ---------------------------------------------------------------------------

class SyncHygieneTest(MemoryCase):
    def daily(self, result):
        return self.read(result["file"])

    def test_items_are_cut_to_one_line_and_the_hash_of_the_whole_item_stays(self):
        from ah01 import memory
        self.init()
        decision = "[2026-12-03 10:00] Beschluss " + "Redaktion " * 60 + "ENDE-DER-ENTSCHEIDUNG"
        done = "Erledigt " + "Schritt " * 60 + "ENDE-DES-PUNKTS"
        bus = self.make_bus(f"- {decision}\n", f"# Board\n- [x] {done}\n")
        first = memory.sync_run(bus, vault=self.vault, lang="en")
        daily = self.daily(first)
        lines = [line for line in daily.splitlines() if line.startswith(("- [[2026-12-03]] 10:00: Beschluss",
                                                                         "- Erledigt"))]
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertLessEqual(len(line), 2 + memory.MAX_SYNC_ITEM_CHARS)
            self.assertTrue(line.endswith(memory.CUT), line)
        self.assertNotIn("ENDE-DER-ENTSCHEIDUNG", daily)
        self.assertNotIn("ENDE-DES-PUNKTS", daily)
        state = json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]
        self.assertIn("d:" + memory._hash(decision), state, "the key is the hash of the whole item")
        self.assertIn("x:" + memory._hash(done), state)
        self.assertFalse(memory.sync_run(bus, vault=self.vault, lang="en")["synced"])
        self.assertEqual(self.daily(first), daily)

    def test_a_state_of_the_old_version_writes_nothing_twice(self):
        from ah01 import memory
        self.init()
        items = ["Previews only on request. " + "Detail " * 40, "The vault is its own repository."]
        keys = sorted(["d:" + memory._hash(item) for item in items] + ["x:" + memory._hash("Module built"),
                                                                       "brief:" + memory._hash("Demo shop")])
        self.write(os.path.join(self.vault, ".ah01-sync.json"),
                   json.dumps({"version": 1, "runs": {"20261203-1300-demo-abcd": {"items": keys}}}))
        bus = self.make_bus("".join(f"- {item}\n" for item in items), BOARD)
        self.assertFalse(memory.sync_run(bus, vault=self.vault, lang="en")["synced"])
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Daily", datetime.date.today().isoformat() + ".md")))

    def test_a_secret_behind_the_cut_is_still_found(self):
        from ah01 import memory
        self.init()
        hidden = "Harmloser Anfang " + "Füllwort " * 30 + "token=abc123secretvalue"
        self.assertGreater(hidden.index("token="), memory.MAX_SYNC_ITEM_CHARS)
        bus = self.make_bus(f"- {hidden}\n- Sichtbarer Beschluss\n", "")
        result = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((result["decisions"], result["secrets_skipped"]), (1, 1))
        daily = self.daily(result)
        self.assertIn("- Sichtbarer Beschluss", daily)
        self.assertNotIn("Harmloser Anfang", daily)
        self.assertNotIn("abc123secretvalue", daily)

    def test_a_cut_never_splits_a_wikilink(self):
        from ah01 import memory
        text = "a" * 160 + " see [[Some long note name]] and more text after it"
        short = memory._shorten(text, memory.MAX_SYNC_ITEM_CHARS)
        self.assertTrue(short.endswith(memory.CUT))
        self.assertEqual(short.count("[["), short.count("]]"))
        self.assertEqual(memory._shorten("short", 180), "short")
        code = memory._shorten("b" * 165 + " uses `a long code span` here", memory.MAX_SYNC_ITEM_CHARS)
        self.assertEqual(code.count("`") % 2, 0, code)

    def test_newest_done_items_follow_the_sections_of_the_board(self):
        from ah01 import memory
        board = ("# Board\n## Aktiv (v3)\n- [x] A1\n- [ ] offen\n- [x] A2\n- [x] A3\n"
                 "## Erledigt (v2)\n- [x] B1\n- [x] B2\n## Done (v1)\n- [x] C1\n- [x] C2\n")
        self.assertEqual(memory._done_items(board), ["C1", "C2", "B1", "B2", "A1", "A2", "A3"])
        rounds = "# Board\n## Runde 1\n- [x] R1\n## Runde 2 (abgeschlossen)\n- [x] R2\n## Runde 3\n- [x] R3\n"
        self.assertEqual(memory._done_items(rounds), ["R1", "R2", "R3"], "a plain board grows downwards")
        self.init()
        result = memory.sync_run(self.make_bus("", board.replace("v1)\n", "v1)\n" + "".join(
            f"- [x] Alt {n:02d}\n" for n in range(10)))), vault=self.vault, lang="en")
        daily = self.read(result["file"])
        self.assertEqual((result["done"], result["done_older"]), (8, 9))
        self.assertIn("**Done:**\n- … (+9 older done items)\n- Alt 09\n- C1\n- C2\n- B1\n- B2\n- A1\n- A2\n- A3\n",
                      daily)

    def test_many_new_items_keep_the_newest_and_count_the_rest_once(self):
        from ah01 import memory
        self.init()
        decisions = "".join(f"- Beschluss {n:02d}\n" for n in range(20))
        board = "# Board\n" + "".join(f"- [x] Punkt {n:02d}\n" for n in range(12)) + "- [ ] Offen\n"
        bus = self.make_bus(decisions, board)
        first = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((first["decisions"], first["decisions_older"], first["done"], first["done_older"]),
                         (8, 12, 8, 4))
        daily = self.daily(first)
        self.assertEqual([n for n in range(20) if f"Beschluss {n:02d}" in daily], list(range(12, 20)))
        self.assertEqual([n for n in range(12) if f"Punkt {n:02d}" in daily], list(range(4, 12)))
        self.assertIn("**New decisions:**\n- … (+12 older decisions)\n- Beschluss 12\n", daily)
        self.assertIn("**Done:**\n- … (+4 older done items)\n- Punkt 04\n", daily)
        state = json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]
        self.assertEqual(len(state), 20 + 12 + 1)
        marker = re.search(r"<!-- ah01:sync run=\S+ items=(\S*) -->", daily).group(1).split(",")
        self.assertEqual(sorted(marker), sorted(state))
        again = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertFalse(again["synced"], "no late dump of the older items")
        self.assertEqual(self.daily(first), daily)
        self.write(os.path.join(bus, "decisions.md"), decisions + "- Beschluss 20\n")
        third = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((third["decisions"], third["decisions_older"], third["done"]), (1, 0, 0))
        block = self.daily(third).rsplit("\n## ", 1)[1]
        self.assertEqual(re.findall(r"Beschluss \d\d", block), ["Beschluss 20"])
        self.assertNotIn("older", block)

    def test_the_older_line_in_german(self):
        from ah01 import memory
        self.init(lang="de")
        bus = self.make_bus("".join(f"- Beschluss {n:02d}\n" for n in range(10)),
                            "# Board\n" + "".join(f"- [x] Punkt {n:02d}\n" for n in range(9)))
        daily = self.daily(memory.sync_run(bus, vault=self.vault, lang="de"))
        self.assertIn("**Neue Entscheidungen:**\n- … (+2 weitere ältere Entscheidungen)\n- Beschluss 02\n", daily)
        self.assertIn("**Erledigt:**\n- … (+1 weiterer erledigter Punkt)\n- Punkt 01\n", daily)
        bus = self.make_bus("".join(f"- Wahl {n:02d}\n" for n in range(9)),
                            "# Board\n" + "".join(f"- [x] Schritt {n:02d}\n" for n in range(10)), run_id="r-de-one")
        daily = self.daily(memory.sync_run(bus, vault=self.vault, lang="de"))
        self.assertIn("- … (+1 weitere ältere Entscheidung)\n- Wahl 01\n", daily)
        self.assertIn("- … (+2 weitere erledigte Punkte)\n- Schritt 02\n", daily)

    def test_the_older_line_has_a_singular_in_english(self):
        from ah01 import memory
        self.init()
        bus = self.make_bus("".join(f"- Choice {n:02d}\n" for n in range(9)),
                            "# Board\n" + "".join(f"- [x] Step {n:02d}\n" for n in range(9)))
        daily = self.daily(memory.sync_run(bus, vault=self.vault, lang="en"))
        self.assertIn("**New decisions:**\n- … (+1 older decision)\n- Choice 01\n", daily)
        self.assertIn("**Done:**\n- … (+1 older done item)\n- Step 01\n", daily)

    def test_the_whole_entry_stays_within_its_budget(self):
        from ah01 import memory
        self.init()
        decisions = "".join(f"- Entscheidung {n:02d} " + "lang " * 60 + "\n" for n in range(8))
        board = "# Board\n" + "".join(f"- [x] Erledigt {n:02d} " + "lang " * 60 + "\n" for n in range(8))
        result = memory.sync_run(self.make_bus(decisions, board), vault=self.vault, lang="en")
        daily = self.daily(result)
        summary = daily[daily.index("Brief: Demo shop"):daily.index("<!-- ah01:sync")].strip()
        self.assertLessEqual(len(summary), memory.MAX_SYNC_TEXT)
        self.assertEqual(result["decisions"] + result["decisions_older"], 8)
        self.assertEqual(result["done"] + result["done_older"], 8)
        self.assertLess(result["decisions"] + result["done"], 16)
        self.assertGreaterEqual(result["decisions"], result["done"], "done items give way first")
        self.assertIn("Entscheidung 07", summary)
        self.assertIn("Erledigt 07", summary)
        self.assertEqual(len(json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]),
                         17)


class ProjectNameTest(MemoryCase):
    def test_derived_names(self):
        from ah01 import memory
        cases = (
            ({"project": "Projects"}, "# Steckbrief: Kiosk Schlange — Runde 6 (12 Vorschläge)\n", "Kiosk Schlange"),
            ({"project": "Desktop"}, "# Brief: Vorfall-Prüfung `example.org` / `ops@example.org` (Hinweis)\n",
             "Vorfall-Prüfung example.org / ops@example.org"),
            ({"project": "tmp"}, "", None),
            ({"project": "project"}, "# Projekte\n", None),
            ({"project": "project"}, "# Steckbrief: ah01 (Open-Source-Release)\n"
                                     "- **Projekt & Repo:** `ah01` (pronounced \"ahoy\"), Zero-Dependency\n", "ah01"),
            ({"project": "project"}, "# Steckbrief: Kiosk Hero-Schlange (Runde 5)\n"
                                     "- **Projekt & Kunde:** Kiosk (Bäckerei am Deich), Startseite des Kunden\n",
             "Kiosk"),
            ({"project": "Projects"}, "# Steckbrief: Küsten Hero (WebGL2)\n"
                                      "- **Projekt:** Eigenständige, leicht stürmische Küste als Hintergrund\n",
             "Küsten Hero"),
            ({"project": "Projects"}, "# Steckbrief — Neue Website (Astro-Prototyp)\n"
                                      "- **Projekt & Ziel:** Das Astro-Projekt `/srv/site-neu` (Richtung B)\n",
             "Neue Website"),
            ({"project": "Projects"}, "# Steckbrief: Analyse\n- **Projekt:** Vollständige Analyse des aktuellen "
                                      "Antragsstands für die Förderung (Spiel)\n", "Analyse"),
            ({"project": "ah01-site"}, "# Steckbrief: ah01.m01n.com — Runde 6\n"
                                       "- **Projekt:** Öffentliche, englischsprachige Produktseite\n", "ah01-site"),
            ({"project": "shop", "memory_project": "Laden"}, "- **Projekt:** Kiosk\n", "Laden"),
            ({"project": "Projects"}, "# Formular-Audit Server-1 (01.12.2026)\n", "Formular-Audit Server-1"),
            ({"project": "Projects"}, "# Steckbrief: Release | intern\n", "Release"),
            ({"project": "project"}, "# Steckbrief: Härtungsplan & Bewertung\n"
                                     "- **Projekt:** Absicherung der Infrastruktur (Server)\n", "Härtungsplan & Bewertung"),
            ({"project": "project"}, "# Steckbrief: Winterspiel & Versand\n"
                                     "- **Projekt:** Kiosk Winterspiel („Winterlauf“) auf der Website\n",
             "Kiosk Winterspiel"),
        )
        for manifest, brief, expected in cases:
            heading = next((line[2:].strip() for line in brief.splitlines() if line.startswith("# ")), "")
            with self.subTest(brief=brief[:40]):
                name, explicit = memory._derive_project(manifest, brief, heading)
                self.assertEqual(name, expected)
                self.assertEqual(explicit, "memory_project" in manifest)

    def test_backticks_never_reach_a_file_name(self):
        from ah01 import memory
        self.assertEqual(memory.note_name("Vorfall-Prüfung `example.org`"), "Vorfall-Prüfung example.org")
        self.assertEqual(memory.note_name("`ah01`"), "ah01")
        with self.assertRaises(memory.VaultError):
            memory.note_name("``")

    def test_sync_joins_an_existing_hub_instead_of_a_splinter(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Kiosk", clock="08:00")
        bus = self.make_bus("- Neue Farben.\n", "", brief="# Steckbrief: Kiosk Schlange — Runde 6 (12 Vorschläge)\n",
                            project="Projects")
        result = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual(result["project"], "Kiosk")
        self.assertEqual(sorted(os.listdir(os.path.join(self.vault, "Projects"))), ["Kiosk.md"])
        self.assertIn("Run sync", self.read("Projects", "Kiosk.md").split("## Entries", 1)[1].splitlines()[1])
        self.assertIn("- Project: [[Projects/Kiosk|Kiosk]]", self.read(result["file"]))

    def test_exact_match_keeps_the_spelling_of_the_hub(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Shop", clock="08:00")
        result = memory.sync_run(self.make_bus("- Eins.\n", "", project="shop"), vault=self.vault, lang="en")
        self.assertEqual(result["project"], "Shop")
        self.assertEqual(os.listdir(os.path.join(self.vault, "Projects")), ["Shop.md"])

    def test_no_guess_on_two_hubs_on_a_dash_or_with_an_explicit_project(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Kiosk", clock="08:00")
        self.log("Seed", project="Kiosk Schlange", clock="08:05")
        self.log("Seed", project="ah01", clock="08:10")
        two = memory.sync_run(self.make_bus("- Eins.\n", "", brief="# Kiosk Schlange Runde 7 (neu)\n", run_id="r-two",
                                            project="Projects"), vault=self.vault, lang="en")
        self.assertEqual(two["project"], "Kiosk Schlange Runde 7")
        dash = memory.sync_run(self.make_bus("- Eins.\n", "", run_id="r-dash", project="ah01-site"),
                               vault=self.vault, lang="en")
        self.assertEqual(dash["project"], "ah01-site", "ah01-site is a project of its own, not ah01")
        explicit = memory.sync_run(self.make_bus("- Eins.\n", "", run_id="r-explicit"), vault=self.vault,
                                   project="Kiosk Neu", lang="en")
        self.assertEqual(explicit["project"], "Kiosk Neu")
        manifest = memory.sync_run(self.make_bus("- Eins.\n", "", run_id="r-manifest", project="Projects"),
                                   vault=self.vault, lang="en")
        self.assertEqual(manifest["project"], "Demo shop", "the heading of the brief, not the folder Projects")
        self.assertEqual(sorted(name[:-3] for name in os.listdir(os.path.join(self.vault, "Projects"))),
                         ["Demo shop", "Kiosk", "Kiosk Neu", "Kiosk Schlange", "Kiosk Schlange Runde 7", "ah01",
                          "ah01-site"])

    def test_memory_project_in_the_manifest_is_taken_as_it_is(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="Kiosk", clock="08:00")
        bus = self.make_bus("- Eins.\n", "", run_id="r-mp")
        self.write(os.path.join(bus, ".session.json"),
                   json.dumps({"run_id": "r-mp", "project": "Projects", "memory_project": "Kiosk Archiv"}))
        self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["project"], "Kiosk Archiv")


class NewestFirstTest(MemoryCase):
    def test_entries_newest_first_related_in_order_and_own_text_kept(self):
        self.init()
        own = "---\ntype: project\n---\n\n# Shop\n\nMy own intro,\nkept byte for byte.\n\n## Entries\n"
        self.write(os.path.join(self.vault, "Projects", "Shop.md"), own)
        self.log("First", project="Shop", topics=["SEO"], clock="08:00")
        path = os.path.join(self.vault, "Projects", "Shop.md")
        self.write(path, self.read("Projects", "Shop.md").replace("## Entries\n", "## Entries\nA line of mine above the list.\n"))
        self.log("Second", project="Shop", topics=["Ads"], clock="09:00")
        self.log("Third", project="Shop", topics=["SEO"], clock="10:00")
        hub = self.read("Projects", "Shop.md")
        self.assertTrue(hub.startswith(own), hub)
        self.assertIn("A line of mine above the list.\n- [[2026-12-03]] (10:00): Third\n"
                      "- [[2026-12-03]] (09:00): Second\n- [[2026-12-03]] (08:00): First\n", hub)
        self.assertIn("## Related\n- [[Topics/SEO|SEO]]\n- [[Topics/Ads|Ads]]\n", hub)
        topic = self.read("Topics", "SEO.md")
        self.assertIn("## Entries\n- [[2026-12-03]] (10:00): Third\n- [[2026-12-03]] (08:00): First\n", topic)
        self.assertIn("## Related\n- [[Projects/Shop|Shop]]\n", topic)
        self.log("Third", project="Shop", topics=["SEO"], clock="10:00")
        self.assertEqual(self.read("Projects", "Shop.md").count("(10:00): Third"), 1, "still no duplicates")

    def test_german_hubs(self):
        self.init(lang="de")
        for clock, title, topic in (("08:00", "Eins", "Satz"), ("09:00", "Zwei", "Bild")):
            self.log(title, project="Laden", topics=[topic], clock=clock, lang="de")
        hub = self.read("Projekte", "Laden.md")
        self.assertIn("## Einträge\n- [[2026-12-03]] (09:00): Zwei\n- [[2026-12-03]] (08:00): Eins\n", hub)
        self.assertIn("## Verwandt\n- [[Themen/Satz|Satz]]\n- [[Themen/Bild|Bild]]\n", hub)


class ReviewHygieneTest(MemoryCase):
    """The seven points of the cross-model review of the v0.2.4 hygiene, one test each."""

    def test_1_a_secret_beyond_any_length_limit_is_found_in_the_whole_item(self):
        from ah01 import memory
        self.init()
        long = "Harmlos " + "x" * (memory.MAX_NOTE_BYTES + 50) + " token=abc123secretvalue"
        bus = self.make_bus(f"- {long}\n- Sichtbar\n", f"# Board\n- [x] {long}\n- [x] Auch sichtbar\n")
        result = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((result["decisions"], result["done"], result["secrets_skipped"]), (1, 1, 2))
        daily = self.read(result["file"])
        self.assertIn("- Sichtbar\n", daily)
        self.assertIn("- Auch sichtbar\n", daily)
        self.assertNotIn("Harmlos", daily)
        self.assertNotIn("abc123secretvalue", daily)

    def test_2_a_cut_keeps_links_and_code_spans_whole_and_never_leaves_an_empty_line(self):
        from ah01 import memory
        limit, cut = memory.MAX_SYNC_ITEM_CHARS, memory.CUT
        # the cut falls between the two opening brackets of a link: no lone '[' stays
        self.assertEqual(memory._shorten("a" * 174 + " [[Note name]] more text " * 3, limit), "a" * 174 + cut)
        # a code span with two backticks (``a ` b``) goes as a whole
        short = memory._shorten("b" * 165 + " ``a ` long code span here`` end", limit)
        self.assertEqual(short, "b" * 165 + cut)
        # an overlong link or code span at the start keeps its content as plain text
        self.assertEqual(memory._shorten("[[" + "N" * 300 + "|Alias text]] and more", limit), "Alias text and more")
        for text, char in (("`" + "c" * 300 + "` tail", "c"), ("[[" + "N" * 300 + "]]", "N"),
                           ("``" + "d" * 300 + "``", "d")):
            with self.subTest(text=text[:4]):
                short = memory._shorten(text, limit)
                self.assertTrue(short.startswith(char * 100), short[:20])
                self.assertTrue(short.endswith(cut))
                self.assertLessEqual(len(short), limit)
                self.assertNotIn("`", short)
                self.assertNotIn("[", short[:-len(cut)])
        self.init()
        result = memory.sync_run(self.make_bus("- [[" + "N" * 300 + "|Langer Link]] am Anfang\n", ""),
                                 vault=self.vault, lang="en")
        self.assertIn("- Langer Link am Anfang\n", self.read(result["file"]))

    def test_3_a_sub_heading_stays_part_of_its_archive_section(self):
        from ah01 import memory
        board = ("# Board\n## Active\n- [x] Current\n## Done (v1)\n### Documentation\n"
                 + "".join(f"- [x] Old {n}\n" for n in range(8)) + "### Tests\n- [x] Old 8\n")
        self.assertEqual(memory._done_items(board), [f"Old {n}" for n in range(9)] + ["Current"])
        active = "# Board\n## Active\n### Part\n- [x] A\n## Later\n- [x] B\n"
        self.assertEqual(memory._done_items(active), ["A", "B"], "a sub heading of a plain section stays plain")
        self.init()
        result = memory.sync_run(self.make_bus("", board), vault=self.vault, lang="en")
        self.assertEqual((result["done"], result["done_older"]), (8, 2))
        self.assertIn("- Current\n", self.read(result["file"]))

    def test_4_a_project_field_names_an_existing_hub_by_link_or_by_its_full_name(self):
        from ah01 import memory
        self.init()
        self.log("Seed", project="North Sea Atlas", clock="08:00")
        self.log("Seed", project="Atlas", clock="08:05")
        bus = self.make_bus("- Eins.\n", "", brief="# Brief: Maps\n- **Project:** North Sea Atlas (maps)\n",
                            run_id="r-full", project="repo")
        self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["project"], "North Sea Atlas")
        bus = self.make_bus("- Eins.\n", "", brief="# Brief: Maps\n- **Projekt:** [[Atlas|Map]] (Karte)\n",
                            run_id="r-link", project="repo")
        self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["project"], "Atlas")
        self.assertEqual(sorted(os.listdir(os.path.join(self.vault, "Projects"))), ["Atlas.md", "North Sea Atlas.md"])
        self.assertEqual(memory._field_project("- **Projekt:** [[Projects/Globus|Erde]], die Karte\n"), "Globus")
        self.assertEqual(memory._field_project("- **Project:** north sea atlas, the big map\n", ["North Sea Atlas"]),
                         "North Sea Atlas")
        self.assertEqual(memory._field_project("- **Project:** North Sea Atlas\n"), "", "no hub: three words are no name")

    def test_5_fenced_examples_in_a_hub_are_never_the_list(self):
        self.init()
        path = os.path.join(self.vault, "Projects", "Shop.md")
        own = ("# Shop\r\n\r\n## Entries\r\n```markdown\r\n- [[2026-12-03]] (09:00): Example\r\n## Related\r\n```\r\n"
               "- [[2026-12-02]] (08:00): Real\r\n\r\n## Related\r\n")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(own)
        self.log("Example", project="Shop", topics=["Ads"], clock="09:00")
        with open(path, encoding="utf-8", newline="") as handle:
            after = handle.read()
        self.assertEqual(after, own.replace("- [[2026-12-02]] (08:00): Real\r\n",
                                            "- [[2026-12-03]] (09:00): Example\r\n- [[2026-12-02]] (08:00): Real\r\n")
                         + "- [[Topics/Ads|Ads]]\r\n")
        fenced_only = "# Note\n\n## Entries\n~~~\n- sample\n~~~\n\n## Related\n"
        self.write(os.path.join(self.vault, "Projects", "Fenced.md"), fenced_only)
        self.log("First", project="Fenced", clock="10:00")
        self.assertIn("## Entries\n- [[2026-12-03]] (10:00): First\n~~~\n- sample\n~~~\n",
                      self.read("Projects", "Fenced.md"))

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_6_a_late_repair_puts_the_back_link_below_newer_entries(self):
        from ah01 import memory
        self.init()
        today = datetime.date.today().isoformat()
        self.log("Seed", project="Demo", date=today, clock="00:00")
        bus = self.make_bus(DECISIONS, BOARD)
        projects = os.path.join(self.vault, "Projects")
        os.chmod(projects, 0o500)
        try:
            with self.assertRaises(OSError):
                memory.sync_run(bus, vault=self.vault, lang="en")
        finally:
            os.chmod(projects, 0o755)
        self.log("Later manual note", project="Demo", date=today)  # the minute of now, after the sync
        self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["repaired"], 1)
        listed = [line for line in self.read("Projects", "Demo.md").split("## Entries", 1)[1].split("## Related")[0]
                  .splitlines() if line.startswith("- ")]
        self.assertEqual(len(listed), 3)
        self.assertIn("Later manual note", listed[0])
        self.assertIn("Run sync", listed[1])
        self.assertIn("Seed", listed[2])
        from ah01.memory import entries
        diary = [e["title"] for e in entries(os.path.realpath(self.vault))]
        self.assertEqual(diary[0], "Later manual note")


class ReReviewHygieneTest(MemoryCase):
    """The two edges left by the re-review of the v0.2.4 hygiene."""

    def test_a1_plain_fallback_keeps_brackets_inside_code(self):
        from ah01 import memory
        limit, cut = memory.MAX_SYNC_ITEM_CHARS, memory.CUT
        code = " + ".join(f"rows[{n}]" for n in range(35))
        short = memory._shorten(f"``{code}``", limit)
        self.assertTrue(short.startswith("rows[0] + rows[1] + rows[2] + "), short[:40])
        self.assertTrue(code.startswith(short[:-len(cut)]), "the content stays as it was, only shorter")
        self.assertTrue(short.endswith(cut))
        self.assertLessEqual(len(short), limit)
        self.assertNotIn("`", short)
        self.assertEqual(memory._plain("`` a[1] `` and [[Note|the [x] alias]]"), "a[1] and the [x] alias")
        self.assertEqual(memory._plain("``a ` b`` [[Projects/Shop]]"), "a ` b Projects/Shop")
        self.init()
        result = memory.sync_run(self.make_bus(f"- ``{code}``\n", ""), vault=self.vault, lang="en")
        self.assertIn("\n- rows[0] + rows[1] + rows[2] + ", self.read(result["file"]))

    def test_a2_an_escaped_backtick_or_bracket_opens_nothing(self):
        from ah01 import memory
        spans = memory._markup_spans
        self.assertEqual(spans(r"\`a` b"), [(0, 2, "escape")], r"\` opens no code span")
        self.assertEqual(spans(r"\\`a`"), [(0, 2, "escape"), (2, 5, "code")], r"\\ is one backslash")
        self.assertEqual(spans(r"\[[x]]"), [(0, 2, "escape")], r"\[ opens no link")
        self.assertEqual(spans(r"`a\`"), [(0, 4, "code")], "inside code a backslash is literal")
        limit, cut = memory.MAX_SYNC_ITEM_CHARS, memory.CUT
        text = "Literal \\`; " + "see " * 37 + "use `exampleMethod(argumentName)` now"
        self.assertEqual(memory._shorten(text, limit), "Literal \\`; " + "see " * 37 + "use" + cut)
        text = "Root " + "x " * 78 + "\\\\`" + "c" * 40 + "` end"
        short = memory._shorten(text, limit)
        self.assertEqual(short, "Root " + "x " * 78 + "\\\\" + cut)
        self.assertNotIn("`", short)
        text = "y" * 175 + "\\`z and more text after the escaped backtick"
        self.assertEqual(memory._shorten(text, limit), "y" * 175 + cut, "an escape is never split")
        self.init()
        bus = self.make_bus("- Literal \\`; " + "see " * 37 + "use `exampleMethod(argumentName)` now\n", "")
        daily = self.read(memory.sync_run(bus, vault=self.vault, lang="en")["file"])
        line = next(line for line in daily.splitlines() if line.startswith("- Literal"))
        self.assertTrue(line.endswith("see use" + cut), line[-30:])

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_b_a_late_repair_ranks_only_entries_of_its_own_hub(self):
        from ah01 import memory
        self.init()
        today = datetime.date.today().isoformat()
        with mock.patch.object(memory, "_when", lambda date, clock: (date or today, clock or "12:00")):
            self.log("Update", project="Other", date=today, clock="12:00")
            self.log("Seed", project="Example", date=today, clock="12:00")
            bus = self.make_bus(DECISIONS, BOARD, project="Example")
            projects = os.path.join(self.vault, "Projects")
            os.chmod(projects, 0o500)
            try:
                with self.assertRaises(OSError):
                    memory.sync_run(bus, vault=self.vault, lang="en")
            finally:
                os.chmod(projects, 0o755)
            self.log("Update", project="Example", date=today, clock="12:00")
            self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["repaired"], 1)
        hub = self.read("Projects", "Example.md").split("## Entries", 1)[1].split("## Related")[0]
        listed = [line for line in hub.splitlines() if line.startswith("- ")]
        self.assertEqual([line.split("): ", 1)[1].split(" · ")[0] for line in listed],
                         ["Update", "Release", "Seed"], listed)
        self.assertIn("Run sync", listed[1])

    def test_b_the_rank_follows_project_topic_and_inline_links_of_one_hub(self):
        from ah01 import memory
        self.init()
        self.log("Update", project="Other", clock="12:00")
        self.log("Update", topics=["Ads"], clock="12:00")
        self.log("Note", project="Other", clock="12:00")
        self.log("Update", summary="About [[Ads]] inline.", clock="12:00")
        root = os.path.realpath(self.vault)
        line = "- [[2026-12-03]] (12:00): Update"
        minute = ("2026-12-03", "12:00")
        other = memory._diary_rank(root, "en", os.path.join(root, "Projects", "Other.md"), minute)
        ads = memory._diary_rank(root, "en", os.path.join(root, "Topics", "Ads.md"), minute)
        self.assertEqual(other(line), ("2026-12-03", "12:00", 0))
        self.assertEqual(ads(line), ("2026-12-03", "12:00", 3), "the newer of the two Ads entries")
        self.assertEqual(ads("- [[2026-12-03]] (12:00): Note"), ("2026-12-03", "12:00", -1), "not an Ads entry")


class FinalCheckHygieneTest(MemoryCase):
    """The three edges left by the final check of the v0.2.4 hygiene."""

    def test_1_the_module_imports_without_escape_warnings(self):
        import ah01.memory
        import warnings
        with open(ah01.memory.__file__, encoding="utf-8") as handle:
            source = handle.read()
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            compile(source, ah01.memory.__file__, "exec")

    def test_2_an_escaped_bracket_at_the_cut_stays_whole(self):
        from ah01 import memory
        limit, cut = memory.MAX_SYNC_ITEM_CHARS, memory.CUT
        tail = " continuation text"
        self.assertEqual(memory._shorten("x" * 174 + "\\[" + tail, limit), "x" * 174 + "\\[" + cut)
        self.assertEqual(memory._shorten("x" * 175 + "\\[" + tail, limit), "x" * 175 + cut, "a split pair goes whole")
        self.assertEqual(memory._shorten("x" * 173 + "\\[[" + tail, limit), "x" * 173 + "\\[" + cut,
                         "the second, unescaped [ goes, \\[ stays")
        self.assertEqual(memory._shorten("x" * 173 + "\\\\[" + tail, limit), "x" * 173 + "\\\\" + cut,
                         "after \\\\ the [ is not escaped and goes")
        self.assertEqual(memory._shorten("x" * 172 + " [ [" + tail, limit), "x" * 172 + cut, "no lone [ is left")
        self.init()
        bus = self.make_bus("- " + "x" * 174 + "\\[" + tail + "\n", "")
        daily = self.read(memory.sync_run(bus, vault=self.vault, lang="en")["file"])
        self.assertIn("\n- " + "x" * 174 + "\\[" + cut + "\n", daily)

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_3_a_bare_inline_link_ranks_only_in_the_hub_it_was_written_to(self):
        from ah01 import memory
        self.init()
        today = datetime.date.today().isoformat()
        with mock.patch.object(memory, "_when", lambda date, clock: (date or today, clock or "12:00")):
            self.log("Seed", project="Atlas", topics=["Atlas"], date=today, clock="12:00")
            self.log("Update", topics=["Atlas"], date=today, clock="12:00")
            bus = self.make_bus("- Map the coast, see [[Topics/Atlas]]\n", "", project="Atlas")
            folders = [os.path.join(self.vault, name) for name in ("Projects", "Topics")]
            for folder in folders:
                os.chmod(folder, 0o500)
            try:
                with self.assertRaises(OSError):
                    memory.sync_run(bus, vault=self.vault, lang="en")
            finally:
                for folder in folders:
                    os.chmod(folder, 0o755)
            written = self.log("Update", summary="More on [[Atlas]].", date=today, clock="12:00")
            self.assertEqual([os.path.basename(os.path.dirname(hub)) for hub in written["hubs"]], ["Projects"])
            self.assertEqual(memory.sync_run(bus, vault=self.vault, lang="en")["repaired"], 1)

        def order(*parts):
            hub = self.read(*parts).split("## Entries", 1)[1].split("## Related")[0]
            return ["Run sync" if "Run sync" in line else line.split("): ", 1)[1]
                    for line in hub.splitlines() if line.startswith("- ")]
        self.assertEqual(order("Projects", "Atlas.md"), ["Update", "Run sync", "Seed"])
        self.assertEqual(order("Topics", "Atlas.md"), ["Run sync", "Update", "Seed"])


# ---------------------------------------------------------------------------
# Concepts: ideas worked out in full (ah01 --memory concept)
# ---------------------------------------------------------------------------

IDEA = ("The board keeps one line per item, but this idea has parts.\n\n## Parts\n\n- first part with [[Payments]]\n"
        "- second part\n\n```\ntoken = next(iterator)\n```\n\nLast paragraph with #tagged words.")


class ConceptTest(MemoryCase):
    def concept(self, title="Offline mode", body=IDEA, **options):
        from ah01 import memory
        options.setdefault("lang", "en")
        options.setdefault("date", "2026-12-03")
        options.setdefault("clock", "09:15")
        return memory.save_concept(self.vault, title, body, **options)

    def env(self, **extra):
        return dict({"AH01_MEMORY_VAULT": self.vault}, **extra)

    def test_init_creates_the_concepts_folder_in_both_languages(self):
        from ah01 import memory
        for lang, folder in (("en", "Concepts"), ("de", "Konzepte")):
            with self.subTest(lang=lang):
                shutil.rmtree(self.vault, ignore_errors=True)
                result = self.init(lang=lang)
                self.assertTrue(os.path.isdir(os.path.join(self.vault, folder)))
                self.assertIn(folder + "/", result["created"])
                self.assertEqual(memory.FOLDERS["concepts"], {"de": "Konzepte", "en": "Concepts"})
                self.assertEqual(memory.status(self.vault)["folders"]["concepts"], folder)

    def test_init_leaves_an_existing_concepts_folder_and_its_files_alone(self):
        self.write(os.path.join(self.vault, "Konzepte", "Mein Entwurf.md"), "# Mein Entwurf\nText\n")
        result = self.init(lang="en")
        self.assertNotIn("Concepts/", result["created"])
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Concepts")), "never both folders")
        self.assertEqual(self.read("Konzepte", "Mein Entwurf.md"), "# Mein Entwurf\nText\n")
        saved = self.concept("Another", "Body text.")
        self.assertEqual(saved["file"], os.path.join("Konzepte", "Another.md"))
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Concepts")))
        os.makedirs(os.path.join(self.tmp, "second", "Concepts"))
        from ah01 import memory
        self.assertEqual(memory.init_vault(os.path.join(self.tmp, "second"), lang="de")["created"].count("Konzepte/"), 0)

    def test_concept_is_a_known_kind(self):
        from ah01 import memory
        self.assertIn("concept", memory.KINDS)
        self.assertEqual(memory.KIND_LABELS["concept"], ("Concept", "Konzept"))
        self.init()
        self.log("A parked design", kind="concept", clock="09:00")
        self.assertIn("## 09:00 · Concept · A parked design", self.read("Daily", "2026-12-03.md"))
        self.assertEqual(memory.recent(self.vault)["entries"][0]["kind"], "concept")

    def test_created_note_has_front_matter_title_full_text_and_links(self):
        self.init()
        result = self.concept(project="Shop", topics=["Offline", "UX"], links=["Payments", "2026-12-01"],
                              tags=["idea", "mobile"], status="parked")
        self.assertEqual((result["mode"], result["file"], result["link"], result["name"]),
                         ("created", os.path.join("Concepts", "Offline mode.md"), "[[Offline mode]]", "Offline mode"))
        text = self.read("Concepts", "Offline mode.md")
        self.assertTrue(text.startswith(
            "---\ntype: concept\nstatus: parked\nproject: Shop\ncreated: 2026-12-03\nupdated: 2026-12-03\n"
            "topics:\n  - Offline\n  - UX\ntags:\n  - idea\n  - mobile\n---\n\n# Offline mode\n\n"), text)
        self.assertIn(IDEA + "\n", text, "the whole text, unchanged")
        tail = text.split(IDEA, 1)[1]
        self.assertIn("## Linked", tail)
        self.assertIn("- Project: [[Projects/Shop|Shop]]", tail)
        self.assertIn("- Topics: [[Topics/Offline|Offline]], [[Topics/UX|UX]], [[Topics/Payments|Payments]]\n", tail)
        self.assertTrue(tail.lstrip().startswith("<!-- ah01:links:start -->\n## Linked"), "inside ah01's markers")
        self.assertTrue(tail.rstrip().endswith("<!-- ah01:links:end -->"))
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Topics", "Payments.md")))
        self.assertIn("- Links: [[2026-12-01]]", tail)

    def test_default_status_is_draft_and_a_link_to_the_same_note_is_not_repeated(self):
        self.init()
        self.concept(body="See [[Projects/Shop|Shop]] and [[Topics/Offline]].", project="Shop", topics=["Offline"])
        text = self.read("Concepts", "Offline mode.md")
        self.assertIn("status: draft\n", text)
        self.assertNotIn("- Project:", text)
        self.assertNotIn("- Topics:", text)
        self.assertNotIn("ah01:links", text, "nothing to add, no block")

    def test_front_matter_values_are_valid_yaml(self):
        self.init()
        self.concept("Weird", "Body.", topics=["yes", "2026", "A, B"], tags=["x/y", "ok-1"], project="Q&A (new)")
        text = self.read("Concepts", "Weird.md")
        self.assertIn('topics:\n  - "yes"\n  - "2026"\n  - "A, B"\n', text)
        self.assertIn("project: Q&A (new)\n", text)
        self.assertIn("tags:\n  - x/y\n  - ok-1\n", text)

    def test_diary_gets_a_short_linked_entry_and_not_the_whole_text(self):
        self.init()
        result = self.concept(project="Shop", topics=["Offline"])
        daily = self.read("Daily", "2026-12-03.md")
        self.assertIn("## 09:15 · Concept · Offline mode", daily)
        self.assertIn("Concept saved: [[Offline mode]]", daily)
        self.assertIn("The board keeps one line per item, but this idea has parts.", daily)
        self.assertNotIn("second part", daily)
        self.assertNotIn("Last paragraph", daily)
        self.assertEqual(result["diary"], os.path.join("Daily", "2026-12-03.md"))
        self.assertEqual(result["hubs"][:2], [os.path.join("Projects", "Shop.md"), os.path.join("Topics", "Offline.md")])

    def test_both_ways_hubs_start_page_search_links_and_status(self):
        from ah01 import memory
        self.init()
        self.concept(project="Shop", topics=["Offline"])
        for hub in (("Projects", "Shop.md"), ("Topics", "Offline.md")):
            text = self.read(*hub)
            self.assertIn("- [[Concepts/Offline mode|Offline mode]]", text.split("## Related", 1)[1])
            self.assertIn("- [[2026-12-03]] (09:15): Offline mode · Concept", text.split("## Entries", 1)[1])
        start = self.read(memory.START_FILE)
        self.assertIn("## Concepts\n[[Concepts/Offline mode|Offline mode]]", start)
        self.assertIn("Concept · Offline mode", start)
        found = memory.search(self.vault, "second part")
        self.assertEqual([hit["path"] for hit in found["hits"]], [os.path.join("Concepts", "Offline mode.md")])
        links = memory.links(self.vault, "Offline mode")
        self.assertEqual({item["name"] for item in links["backlinks"]}, {"2026-12-03", "Shop", "Offline"})
        self.assertIn("Projects/Shop", {item["name"] for item in links["outgoing"]})
        status = memory.status(self.vault)
        self.assertEqual((status["concepts"], status["folders"]["concepts"]), (1, "Concepts"))

    def test_start_page_without_concepts_is_unchanged_and_user_text_outside_the_markers_stays(self):
        from ah01 import memory
        self.init()
        self.log("Plain entry", project="Shop")
        self.assertNotIn("Concepts", self.read(memory.START_FILE))
        start = self.read(memory.START_FILE)
        self.write(os.path.join(self.vault, memory.START_FILE), "My own intro\n\n" + start.split("---\n", 2)[2]
                   + "\nMy own outro\n")
        self.concept()
        text = self.read(memory.START_FILE)
        self.assertTrue(text.startswith("My own intro\n"))
        self.assertTrue(text.endswith("\nMy own outro\n"))
        self.assertIn("[[Concepts/Offline mode|Offline mode]]", text)

    def test_long_text_is_kept_complete_and_a_longer_one_is_refused(self):
        from ah01 import memory
        self.init()
        long = "\n".join(f"Line {number} of a long concept, with words." for number in range(2000))
        self.assertGreater(len(long), 50_000)
        self.concept("Long one", long)
        self.assertIn(long, self.read("Concepts", "Long one.md"))
        daily = self.read("Daily", "2026-12-03.md")
        self.assertNotIn("Line 1999", daily)
        before = self.files()
        exact = "x" * memory.MAX_CONCEPT_TEXT
        self.concept("Exact", exact)
        self.assertIn(exact, self.read("Concepts", "Exact.md"))
        before = self.files()
        with self.assertRaises(memory.VaultError) as raised:
            self.concept("Too long", "x" * (memory.MAX_CONCEPT_TEXT + 1))
        self.assertIn("Nothing was written and nothing was cut", str(raised.exception))
        self.assertEqual(self.files(), before)

    def test_text_keeps_its_headings_and_line_endings_are_normalised(self):
        self.init()
        self.concept("Heads", "# Own heading\r\n\r\n## Sub\r\ntext  \r\n")
        text = self.read("Concepts", "Heads.md")
        self.assertIn("# Heads\n\n# Own heading\n\n## Sub\ntext  \n", text)
        self.assertNotIn("\r", text)

    def test_empty_text_and_bad_options_are_usage_errors(self):
        from ah01 import memory
        self.init()
        for kwargs in ({"body": "  \n"}, {"title": " "}, {"status": "Not Valid!"}, {"append": True, "overwrite": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(memory.MemoryUsage):
                self.concept(kwargs.get("title", "T"), kwargs.get("body", "B"),
                             **{key: value for key, value in kwargs.items() if key not in ("title", "body")})
        self.assertEqual(os.listdir(os.path.join(self.vault, "Concepts")), [])

    def test_existing_concept_is_never_overwritten_silently(self):
        from ah01 import memory
        self.init()
        self.concept(body="First version.")
        before, diary = self.read("Concepts", "Offline mode.md"), self.read("Daily", "2026-12-03.md")
        with self.assertRaises(memory.VaultError) as raised:
            self.concept(body="Second version.")
        self.assertIn("--append", str(raised.exception))
        self.assertIn("--overwrite", str(raised.exception))
        self.assertEqual(self.read("Concepts", "Offline mode.md"), before)
        self.assertEqual(self.read("Daily", "2026-12-03.md"), diary)
        with self.assertRaises(memory.VaultError):          # the same name in another case is the same note
            self.concept("offline MODE", "Third.")
        self.assertEqual(self.files().count(os.path.join("Concepts", "Offline mode.md")), 1)

    def test_append_adds_a_dated_section_and_keeps_the_text_of_the_user(self):
        self.init()
        self.concept(body="First version.", project="Shop")
        path = os.path.join(self.vault, "Concepts", "Offline mode.md")
        mine = self.read("Concepts", "Offline mode.md").replace("First version.", "First version.\n\nMy own note.")
        self.write(path, mine)
        result = self.concept(body="More thoughts.\n\n- point", append=True, date="2026-12-05", clock="18:40",
                              topics=["Sync"], status="active")
        self.assertEqual(result["mode"], "appended")
        text = self.read("Concepts", "Offline mode.md")
        head, tail = text.split("## Update 2026-12-05 18:40", 1)
        self.assertTrue(tail.startswith("\n\nMore thoughts.\n\n- point\n"))
        self.assertIn("My own note.", head)
        self.assertIn("created: 2026-12-03\nupdated: 2026-12-05\n", head)
        self.assertIn("status: active\n", head)
        self.assertEqual(head.count("# Offline mode"), 1)
        self.assertIn("- Topics: [[Topics/Sync|Sync]]", text)
        self.assertLess(text.index("## Linked"), text.index("## Update"), "new links go into the existing block")
        self.assertIn("Concept extended: [[Offline mode]]", self.read("Daily", "2026-12-05.md"))
        self.assertIn("- [[Concepts/Offline mode|Offline mode]]", self.read("Topics", "Sync.md").split("## Related")[1])
        self.concept(body="Again.", append=True, date="2026-12-05", clock="18:41", topics=["Sync"])
        again = self.read("Topics", "Sync.md").split("## Related")[1]
        self.assertEqual(again.count("Concepts/Offline mode"), 1, "a hub lists the concept once")
        self.assertEqual(self.read("Concepts", "Offline mode.md").count("- Topics: [[Topics/Sync|Sync]]"), 1)

    def test_append_to_a_note_without_front_matter_changes_nothing_else(self):
        self.init()
        self.write(os.path.join(self.vault, "Concepts", "Own.md"), "# Own\r\nMy text\r\n")
        self.concept("Own", "Addition.", append=True)
        with open(os.path.join(self.vault, "Concepts", "Own.md"), "rb") as handle:
            text = handle.read().decode("utf-8")
        self.assertTrue(text.startswith("# Own\r\nMy text\r\n"))
        self.assertIn("## Update 2026-12-03 09:15", text)
        self.assertNotIn("---", text)

    def test_overwrite_replaces_the_note_and_keeps_created_and_status(self):
        self.init()
        self.concept(body="First version.", status="parked", date="2026-12-01")
        result = self.concept(body="Completely new.", overwrite=True, date="2026-12-04", clock="07:00")
        self.assertEqual(result["mode"], "overwritten")
        text = self.read("Concepts", "Offline mode.md")
        self.assertIn("status: parked\ncreated: 2026-12-01\nupdated: 2026-12-04\n", text)
        self.assertIn("Completely new.", text)
        self.assertNotIn("First version.", text)
        self.assertIn("Concept rewritten: [[Offline mode]]", self.read("Daily", "2026-12-04.md"))
        self.concept(body="With status.", overwrite=True, status="active")
        self.assertIn("status: active\n", self.read("Concepts", "Offline mode.md"))

    def test_append_and_overwrite_create_a_missing_note(self):
        self.init()
        for flag, title in (("append", "New A"), ("overwrite", "New B")):
            result = self.concept(title, "Text.", **{flag: True})
            self.assertEqual(result["mode"], "created")
            self.assertTrue(os.path.isfile(os.path.join(self.vault, "Concepts", title + ".md")))

    def test_name_option_and_unsafe_names(self):
        self.init()
        self.concept("A very long and descriptive title", "Text.", name="short-name")
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Concepts", "short-name.md")))
        for number, bad in enumerate(("../../outside", "..\\..\\outside-b", "a/b/../../../escape", "/etc/passwd")):
            with self.subTest(name=bad):
                result = self.concept(f"T{number}", "Text.", name=bad)
                self.assertTrue(os.path.realpath(os.path.join(self.vault, result["file"])).startswith(
                    os.path.realpath(os.path.join(self.vault, "Concepts")) + os.sep))
        for name in ("outside.md", "outside-b.md", "escape.md"):
            self.assertFalse(os.path.exists(os.path.join(self.tmp, name)))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "etc")))
        self.assertEqual(self.concept("Größe & Übersicht", "Text.")["name"], "Größe & Übersicht")

    def test_a_note_of_the_same_name_makes_the_link_unambiguous(self):
        self.init()
        self.concept("Shop", "Text about the shop.", project="Shop")
        self.assertEqual(self.concept("Shop", "More.", append=True)["link"], "[[Concepts/Shop|Shop]]")
        self.assertEqual(self.concept("Unique", "Text.")["link"], "[[Unique]]")

    def test_secrets_are_refused_without_showing_them_and_nothing_is_written(self):
        from ah01 import memory
        self.init()
        before = self.files()
        secret = "ghp_" + "a1B2c3D4" * 4
        for field, kwargs in (("body", {"body": f"Use {secret} for deploys."}),
                              ("title", {"title": f"Key {secret}"}),
                              ("topic", {"topics": [secret]}), ("tag", {"tags": [secret]}),
                              ("link", {"links": [secret]}), ("project", {"project": secret}),
                              ("assignment", {"body": 'password = "hunter2hunter2"'})):
            with self.subTest(field=field), self.assertRaises(memory.VaultError) as raised:
                self.concept(**kwargs)
            message = str(raised.exception)
            self.assertIn("looks like it contains a secret", message)
            self.assertNotIn(secret, message)
            self.assertNotIn("hunter2", message)
        self.assertEqual(self.files(), before)
        result = self.cli("--memory", "concept", "--title", "Leak", "--body", f"x {secret}", env=self.env())
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)

    def test_code_that_only_looks_like_a_secret_is_fine(self):
        self.init()
        self.concept("Code", "```\ntoken = next(iterator)\nsecret = load_key()\n```")
        self.assertIn("load_key()", self.read("Concepts", "Code.md"))

    def test_symlinks_are_never_followed(self):
        from ah01 import memory
        self.init()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        target = os.path.join(outside, "secret.md")
        self.write(target, "mine\n")
        os.symlink(target, os.path.join(self.vault, "Concepts", "Linked.md"))
        for flags in ({}, {"append": True}, {"overwrite": True}):
            with self.subTest(flags=flags), self.assertRaises(memory.VaultError) as raised:
                self.concept("Linked", "Text.", **flags)
            self.assertIn("symlink", str(raised.exception))
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        # the folder itself is a symlink
        shutil.rmtree(os.path.join(self.vault, "Concepts"))
        os.symlink(outside, os.path.join(self.vault, "Concepts"))
        with self.assertRaises(memory.VaultError):
            self.concept("In outside", "Text.")
        self.assertEqual(sorted(os.listdir(outside)), ["secret.md"])

    def test_no_partial_result_when_the_diary_step_fails(self):
        from ah01 import memory
        self.init()
        with mock.patch.object(memory, "log_entry", side_effect=memory.VaultError("diary broke")):
            with self.assertRaises(memory.VaultError):
                self.concept(body="Text.")
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Concepts", "Offline mode.md")))
        self.concept(body="Original.")
        original = self.read("Concepts", "Offline mode.md")
        with mock.patch.object(memory, "log_entry", side_effect=memory.VaultError("diary broke")):
            for flags in ({"append": True}, {"overwrite": True}):
                with self.assertRaises(memory.VaultError):
                    self.concept(body="Changed.", **flags)
                self.assertEqual(self.read("Concepts", "Offline mode.md"), original)

    def test_german_vault_uses_german_folders_and_words(self):
        self.init(lang="de")
        result = self.concept("Offline-Modus", "Ein ausgearbeiteter Gedanke.", lang="de", project="Shop",
                              topics=["Sync"])
        self.assertEqual(result["file"], os.path.join("Konzepte", "Offline-Modus.md"))
        text = self.read("Konzepte", "Offline-Modus.md")
        self.assertIn("## Verknüpft", text)
        self.assertIn("- Projekt: [[Projekte/Shop|Shop]]", text)
        self.assertIn("- Themen: [[Themen/Sync|Sync]]", text)
        daily = self.read("Tagebuch", "2026-12-03.md")
        self.assertIn("## 09:15 · Konzept · Offline-Modus", daily)
        self.assertIn("Konzept gespeichert: [[Offline-Modus]]", daily)
        self.assertIn("## Konzepte\n[[Konzepte/Offline-Modus|Offline-Modus]]", self.read("_Start.md"))
        self.assertIn("- [[Konzepte/Offline-Modus|Offline-Modus]]", self.read("Projekte", "Shop.md").split("## Verwandt")[1])
        self.concept("Offline-Modus", "Mehr.", lang="de", append=True)
        self.assertIn("Konzept ergänzt: [[Offline-Modus]]", self.read("Tagebuch", "2026-12-03.md"))

    def test_command_line_body_file_and_stdin(self):
        self.init()
        base = ["--memory", "concept", "--date", "2026-12-03", "--time", "10:00"]
        body = self.cli(*base, "--title", "By body", "--body", "Text via body.", "--project", "Shop", "--topics", "A,B",
                        "--topic", "C", "--links", "D", "--link", "2026-12-01", "--tags", "x,y", "--tag", "z",
                        "--status", "parked", "--json", env=self.env())
        self.assertEqual(body.returncode, 0, body.stderr)
        data = json.loads(body.stdout)
        self.assertEqual((data["ok"], data["mode"], data["file"], data["link"], data["status"]),
                         (True, "created", os.path.join("Concepts", "By body.md"), "[[By body]]", "parked"))
        self.assertEqual(data["topics"], ["A", "B", "C"])
        self.assertEqual(data["diary"], os.path.join("Daily", "2026-12-03.md"))
        self.assertIn(os.path.join("Projects", "Shop.md"), data["hubs"])
        source = os.path.join(self.tmp, "idea.md")
        self.write(source, "Zeile mit Umlauten: äöü ß\n\nZweiter Absatz.\n")
        by_file = self.cli(*base, "--title", "By file", "--file", source, env=self.env())
        self.assertEqual(by_file.returncode, 0, by_file.stderr)
        self.assertIn("✓ Concept saved in " + os.path.join("Concepts", "By file.md"), by_file.stdout)
        self.assertIn("  link [[By file]]", by_file.stdout)
        self.assertIn("  diary entry in " + os.path.join("Daily", "2026-12-03.md"), by_file.stdout)
        self.assertIn("Zeile mit Umlauten: äöü ß\n\nZweiter Absatz.\n", self.read("Concepts", "By file.md"))
        piped = self.cli(*base, "--title", "By stdin", "--stdin", env=self.env(), stdin="From stdin.\nSecond line.\n")
        self.assertEqual(piped.returncode, 0, piped.stderr)
        self.assertIn("From stdin.\nSecond line.\n", self.read("Concepts", "By stdin.md"))
        again = self.cli(*base, "--title", "By stdin", "--stdin", "--append", env=self.env(), stdin="Appended.")
        self.assertIn("✓ Concept extended in", again.stdout)

    def test_command_line_german_output(self):
        self.init(lang="de")
        env = self.env(AH01_LANG="de")
        result = self.cli("--memory", "concept", "--title", "Ein Konzept", "--body", "Text.", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("✓ Konzept gespeichert in " + os.path.join("Konzepte", "Ein Konzept.md"), result.stdout)
        self.assertIn("  Link [[Ein Konzept]]", result.stdout)
        self.assertIn("  Tagebuch-Eintrag in ", result.stdout)
        again = self.cli("--memory", "concept", "--title", "Ein Konzept", "--body", "Neu.", env=env)
        self.assertEqual(again.returncode, 1)
        self.assertIn("Das Konzept " + os.path.join("Konzepte", "Ein Konzept.md") + " existiert schon", again.stderr)
        self.assertIn("--append", again.stderr)
        extended = self.cli("--memory", "concept", "--title", "Ein Konzept", "--body", "Mehr.", "--append", env=env)
        self.assertIn("✓ Konzept ergänzt in ", extended.stdout)
        rewritten = self.cli("--memory", "concept", "--title", "Ein Konzept", "--body", "Neu.", "--overwrite", env=env)
        self.assertIn("✓ Konzept neu geschrieben in ", rewritten.stdout)
        both = self.cli("--memory", "concept", "--title", "x", "--body", "y", "--append", "--overwrite", env=env)
        self.assertEqual(both.returncode, 2)
        self.assertIn("--append und --overwrite schließen sich aus.", both.stderr)
        none = self.cli("--memory", "concept", "--title", "x", env=env)
        self.assertEqual(none.returncode, 2)
        self.assertIn("genau eins von --body, --file oder --stdin", none.stderr)
        status = self.cli("--memory", "status", env=env)
        self.assertIn("Konzepte 1", status.stdout)

    def test_command_line_exit_codes_for_sources_and_flags(self):
        self.init()
        before = self.files()
        for args, code in ((["--title", "x"], 2),
                           (["--body", "y"], 2),
                           (["--title", "x", "--body", "y", "--stdin"], 2),
                           (["--title", "x", "--body", "y", "--file", "z"], 2),
                           (["--title", "x", "--body", "y", "--append", "--overwrite"], 2),
                           (["--title", "x", "--body", "y", "--status", "Bad Status"], 2),
                           (["--title", "x", "--body", ""], 2),
                           (["--title", "x", "--body", "y", "--bogus"], 2),
                           (["--title", "x", "--file", os.path.join(self.tmp, "missing.md")], 1)):
            with self.subTest(args=args):
                result = self.cli("--memory", "concept", *args, env=self.env(), stdin="")
                self.assertEqual(result.returncode, code, result.stderr)
        missing = self.cli("--memory", "concept", "--title", "x", "--file", os.path.join(self.tmp, "missing.md"),
                           env=self.env())
        self.assertIn("cannot be read", missing.stderr)
        self.write(os.path.join(self.tmp, "binary.bin"), "")
        with open(os.path.join(self.tmp, "binary.bin"), "wb") as handle:
            handle.write(b"\xff\xfe\x00bad")
        binary = self.cli("--memory", "concept", "--title", "x", "--file", os.path.join(self.tmp, "binary.bin"),
                          env=self.env())
        self.assertEqual(binary.returncode, 1)
        self.assertIn("not a UTF-8 text file", binary.stderr)
        self.assertEqual(self.files(), before, "no failed call writes anything")
        absent = self.cli("--memory", "concept", "--title", "x", "--body", "y",
                          env={"AH01_MEMORY_VAULT": os.path.join(self.tmp, "no-vault")})
        self.assertEqual(absent.returncode, 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "no-vault")), "concept never creates a vault")

    def test_file_over_the_limit_is_refused_not_cut(self):
        from ah01 import memory
        self.init()
        source = os.path.join(self.tmp, "huge.md")
        self.write(source, "y" * (memory.MAX_CONCEPT_TEXT + 500))
        result = self.cli("--memory", "concept", "--title", "Huge", "--file", source, env=self.env())
        self.assertEqual(result.returncode, 1)
        self.assertIn("nothing was cut", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Concepts", "Huge.md")))

    def test_run_of_the_bus_dir_is_noted_in_the_diary(self):
        self.init()
        bus = self.make_bus()
        self.cli("--memory", "concept", "--title", "With run", "--body", "Text.", "--date", "2026-12-03",
                 env=self.env(BUS_DIR=bus))
        self.assertIn("- Run: `20261203-1300-demo-abcd`", self.read("Daily", "2026-12-03.md"))

    def test_help_and_main_help_name_concept(self):
        from ah01 import memory
        for lang, usage in (("en", "Usage: ah01 --memory concept"), ("de", "Aufruf: ah01 --memory concept")):
            with self.subTest(lang=lang):
                env = {"AH01_LANG": lang}
                result = self.cli("--memory", "concept", "--help", env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.startswith(usage), result.stdout[:80])
                self.assertIn(str(memory.MAX_CONCEPT_TEXT), result.stdout)
                self.assertNotRegex(result.stdout, "[–—]")
                self.assertIn("ah01 --memory concept", self.cli("--memory", env=env).stdout)
                self.assertIn("concept", self.cli("--memory", "log", "--help", env=env).stdout)
                self.assertIn("Konzepte/" if lang == "de" else "Concepts/",
                              self.cli("--memory", "init", "--help", env=env).stdout)
                self.assertIn("Konzepte" if lang == "de" else "concepts",
                              self.cli("--memory", "status", "--help", env=env).stdout)
                self.assertIn("--memory init|log|concept|recent|search|links|status|sync",
                              self.cli("--help", env=env).stdout)

    def test_german_catalog_has_no_typographic_dashes_for_the_concept_texts(self):
        from ah01 import i18n
        for key, value in i18n.catalog("de").items():
            if "concept" in key.casefold() or "Concept" in key:
                with self.subTest(key=key[:50]):
                    self.assertNotRegex(value, "[–—]")
                    self.assertNotEqual(value, key)

    def test_log_with_kind_concept_through_the_command_line(self):
        self.init()
        result = self.cli("--memory", "log", "--title", "Short pointer", "--kind", "concept", "--project", "Shop",
                          "--summary", "See [[Offline mode]].", "--json", env=self.env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["kind"], "concept")
        bad = self.cli("--memory", "log", "--title", "x", "--kind", "idea", env=self.env())
        self.assertEqual(bad.returncode, 2)
        self.assertIn("concept", bad.stderr)

    def test_status_command_line_counts_concepts(self):
        self.init()
        self.concept("One", "Text.")
        self.concept("Two", "Text.")
        data = json.loads(self.cli("--memory", "status", "--json", env=self.env()).stdout)
        self.assertEqual((data["concepts"], data["folders"]["concepts"]), (2, "Concepts"))
        self.assertIn("concepts 2", self.cli("--memory", "status", env=self.env()).stdout)

    def test_concurrent_saves_of_the_same_name_create_it_once(self):
        from ah01 import memory
        self.init()
        results = []

        def save(number):
            try:
                self.concept(body=f"Writer {number}.")
                results.append("ok")
            except memory.VaultError:
                results.append("exists")
        threads = [threading.Thread(target=save, args=(number,)) for number in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertEqual(sorted(results), ["exists", "exists", "exists", "ok"])
        self.assertEqual(self.read("Concepts", "Offline mode.md").count("# Offline mode"), 1)


class ConceptHardeningTest(MemoryCase):
    """The findings of the cross-model review of the concepts: one test per finding."""

    SECRET = "ghp_" + "a1B2c3D4" * 4

    def concept(self, title="Offline mode", body="First version.", **options):
        from ah01 import memory
        options.setdefault("lang", "en")
        options.setdefault("date", "2026-12-03")
        options.setdefault("clock", "09:15")
        return memory.save_concept(self.vault, title, body, **options)

    def env(self, **extra):
        return dict({"AH01_MEMORY_VAULT": self.vault}, **extra)

    def snapshot(self):
        """Every file of the vault with its exact bytes (the lock file aside), and every folder."""
        files, folders = {}, []
        for folder, dirs, names in os.walk(self.vault):
            folders += [os.path.relpath(os.path.join(folder, name), self.vault) for name in dirs]
            for name in names:
                if name != ".ah01-memory.lock":
                    path = os.path.join(folder, name)
                    with open(path, "rb") as handle:
                        files[os.path.relpath(path, self.vault)] = handle.read()
        return files, sorted(folders)

    def raw(self, *parts):
        with open(os.path.join(self.vault, *parts), "rb") as handle:
            return handle.read()

    # 1. the limit is checked on everything that was read -----------------------------------------------

    def test_a_source_over_the_limit_with_a_trailing_line_break_is_refused_not_cut(self):
        from ah01 import memory
        self.init()
        before = self.snapshot()
        over = "x" * memory.MAX_CONCEPT_TEXT + "\nthe line that must not get lost\n"
        source = os.path.join(self.tmp, "over.md")
        self.write(source, over)
        for args, stdin in ((["--file", source], None), (["--stdin"], over)):
            with self.subTest(args=args):
                result = self.cli("--memory", "concept", "--title", "Over", *args, env=self.env(), stdin=stdin)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("nothing was cut", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(self.snapshot(), before)

    def test_exactly_the_limit_with_a_final_line_break_is_kept_complete(self):
        from ah01 import memory
        self.init()
        exact = "y" * memory.MAX_CONCEPT_TEXT
        source = os.path.join(self.tmp, "exact.md")
        self.write(source, exact + "\n")
        for title, args, stdin in (("From file", ["--file", source], None), ("From stdin", ["--stdin"], exact + "\n")):
            with self.subTest(title=title):
                result = self.cli("--memory", "concept", "--title", title, *args, env=self.env(), stdin=stdin)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(exact + "\n", self.read("Concepts", title + ".md"))

    def test_an_input_beyond_any_possible_concept_is_refused_without_reading_it_all(self):
        from ah01 import memory
        self.init()
        source = os.path.join(self.tmp, "huge.md")
        with open(source, "wb") as handle:
            handle.write(b"z" * (memory.MAX_CONCEPT_BYTES + 10))
        for args, stdin in ((["--file", source], None), (["--stdin"], "z" * (memory.MAX_CONCEPT_BYTES + 10))):
            result = self.cli("--memory", "concept", "--title", "Huge", *args, env=self.env(), stdin=stdin)
            self.assertEqual(result.returncode, 1)
            self.assertIn("nothing was cut", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.vault, "Concepts", "Huge.md")))

    # 2. a failure takes everything back ----------------------------------------------------------------

    def test_a_blocked_start_page_leaves_nothing_behind_and_the_retry_has_no_duplicates(self):
        from ah01 import memory
        self.init()
        start = os.path.join(self.vault, memory.START_FILE)
        os.remove(start)
        os.mkdir(start)
        before = self.snapshot()
        with self.assertRaises(memory.VaultError):
            self.concept(project="Shop", topics=["Offline"])
        self.assertEqual(self.snapshot(), before, "diary, hubs and concept are all gone again")
        cli = self.cli("--memory", "concept", "--title", "Offline mode", "--body", "x", "--project", "Shop",
                       env=self.env())
        self.assertEqual(cli.returncode, 1)
        self.assertEqual(self.snapshot(), before)
        os.rmdir(start)
        self.init()
        result = self.concept(project="Shop", topics=["Offline"])
        self.assertEqual(result["mode"], "created")
        self.assertEqual(self.read("Daily", "2026-12-03.md").count("Concept saved"), 1)
        for text in (self.read("Projects", "Shop.md"), self.read(memory.START_FILE)):
            self.assertEqual(len([line for line in text.splitlines() if "Offline mode" in line and "Concept" in line
                                  and "Concepts/Offline mode" not in line]), 1, "one diary line")
        self.assertEqual(self.read("Projects", "Shop.md").count("- [[Concepts/Offline mode|Offline mode]]"), 1)
        self.assertEqual(self.read(memory.START_FILE).count("[[Concepts/Offline mode|Offline mode]]"), 1)

    def test_a_late_failure_restores_every_changed_file_byte_for_byte(self):
        from ah01 import memory
        self.init()
        self.concept(project="Shop", topics=["Offline"], body="Original text.")
        self.write(os.path.join(self.vault, "Concepts", "Offline mode.md"),
                   self.read("Concepts", "Offline mode.md").replace("Original text.", "Original text.\n\nMine."))
        before = self.snapshot()
        for flags in ({"append": True}, {"overwrite": True}):
            with self.subTest(flags=flags):
                with mock.patch.object(memory, "_update_start", side_effect=memory.VaultError("blocked")):
                    with self.assertRaises(memory.VaultError):
                        self.concept(project="Shop", topics=["Offline", "More"], body="Changed.", clock="10:00",
                                     **flags)
                self.assertEqual(self.snapshot(), before)

    def test_a_note_with_invalid_utf8_is_refused_before_any_change_and_keeps_its_bytes(self):
        from ah01 import memory
        self.init()
        path = os.path.join(self.vault, "Concepts", "Raw.md")
        with open(path, "wb") as handle:
            handle.write(b"# Raw\r\nbad \xff byte\r\n")
        before = self.snapshot()
        for flags in ({"append": True}, {"overwrite": True}):
            with self.subTest(flags=flags):
                with self.assertRaises(memory.VaultError) as raised:
                    self.concept("Raw", "More.", **flags)
                self.assertIn("not valid UTF-8", str(raised.exception))
                self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.raw("Concepts", "Raw.md"), b"# Raw\r\nbad \xff byte\r\n")

    def test_the_folders_a_failed_call_made_are_removed_again(self):
        from ah01 import memory
        os.makedirs(self.vault)
        self.write(os.path.join(self.vault, memory.START_FILE), "")
        os.remove(os.path.join(self.vault, memory.START_FILE))
        os.mkdir(os.path.join(self.vault, memory.START_FILE))
        with self.assertRaises(memory.VaultError):
            self.concept(project="Shop")
        self.assertEqual(sorted(os.listdir(self.vault)), [".ah01-memory.lock", memory.START_FILE])

    # 3. secrets are looked for in what was given, and never repeated -----------------------------------

    def test_secrets_in_every_raw_value_are_refused_without_a_trace(self):
        from ah01 import memory
        self.init()
        before = self.snapshot()
        long_title = "x" * (memory.MAX_TITLE + 50) + " " + self.SECRET
        for field, kwargs in (("name", {"name": "key-" + self.SECRET}), ("status", {"status": self.SECRET}),
                              ("long status", {"status": "a" * 80 + " " + self.SECRET}), ("run", {"run": self.SECRET}),
                              ("date", {"date": self.SECRET}), ("time", {"clock": self.SECRET}),
                              ("title behind the cut", {"title": long_title})):
            with self.subTest(field=field), self.assertRaises(memory.VaultError) as raised:
                self.concept(**kwargs)
            self.assertNotIn(self.SECRET, str(raised.exception))
            self.assertIn("looks like it contains a secret", str(raised.exception))
        for args in (["--name", self.SECRET], ["--status", self.SECRET], ["--date", self.SECRET],
                     ["--time", self.SECRET], ["--run", self.SECRET]):
            with self.subTest(args=args):
                result = self.cli("--memory", "concept", "--title", "T", "--body", "x", *args, env=self.env())
                self.assertEqual(result.returncode, 1)
                self.assertNotIn(self.SECRET, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_secrets_in_a_file_and_in_stdin_are_refused(self):
        self.init()
        before = self.snapshot()
        source = os.path.join(self.tmp, "idea.md")
        text = "intro\n" * 5000 + f"deploy with {self.SECRET}\n"
        self.write(source, text)
        for args, stdin in ((["--file", source], None), (["--stdin"], text)):
            result = self.cli("--memory", "concept", "--title", "T", *args, env=self.env(), stdin=stdin)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn(self.SECRET, result.stdout + result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_a_bad_status_date_or_time_is_named_briefly_and_never_in_full(self):
        from ah01 import memory
        self.init()
        for kwargs in ({"status": "Not valid!" + "z" * 100}, {"date": "d" * 100}, {"clock": "c" * 100}):
            with self.subTest(kwargs=kwargs), self.assertRaises(memory.MemoryUsage) as raised:
                self.concept(**kwargs)
            self.assertLess(len(str(raised.exception)), 120)
        for good in ("parked", "Draft", "on-hold", "v2_ok", "a" * 32):
            self.concept(good, "Text.", status=good)
        for bad in ("-x", "a" * 33, "x y", "ü", "x!"):
            with self.assertRaises(memory.MemoryUsage):
                self.concept("Bad", "Text.", status=bad)

    # 4. paths, symlinks and special files --------------------------------------------------------------

    def test_a_vault_that_is_a_symlink_is_refused(self):
        from ah01 import memory
        real = os.path.join(self.tmp, "real-vault")
        link = os.path.join(self.tmp, "linked-vault")
        memory.init_vault(real, lang="en")
        os.symlink(real, link)
        before = self.snapshot_of(real)
        for args in (("concept", "--title", "T", "--body", "x"), ("log", "--title", "T"), ("status",), ("recent",)):
            with self.subTest(command=args[0]):
                result = self.cli("--memory", *args, env={"AH01_MEMORY_VAULT": link})
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("is a symlink", result.stderr)
        init = self.cli("--memory", "init", link)
        self.assertEqual(init.returncode, 1)
        self.assertIn("is a symlink", init.stderr)
        self.assertEqual(self.snapshot_of(real), before)
        # a symlink higher up (as /tmp is on macOS) is fine: only the folder itself counts
        parent = os.path.join(self.tmp, "parent-link")
        os.symlink(self.tmp, parent)
        self.assertEqual(self.cli("--memory", "status", env={"AH01_MEMORY_VAULT": os.path.join(parent, "real-vault")}
                                  ).returncode, 0)

    def snapshot_of(self, root):
        out = {}
        for folder, _, names in os.walk(root):
            for name in names:
                if name != ".ah01-memory.lock":
                    with open(os.path.join(folder, name), "rb") as handle:
                        out[os.path.relpath(os.path.join(folder, name), root)] = handle.read()
        return out

    def test_init_refuses_a_vault_folder_that_is_a_symlink(self):
        from ah01 import memory
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        for name in ("Daily", "Tagebuch", "Projects", "Projekte", "Topics", "Themen", "Concepts", "Konzepte"):
            with self.subTest(name=name):
                shutil.rmtree(self.vault, ignore_errors=True)
                os.makedirs(self.vault)
                os.symlink(outside, os.path.join(self.vault, name))
                with self.assertRaises(memory.VaultError) as raised:
                    memory.init_vault(self.vault, lang="en")
                self.assertIn("symlink", str(raised.exception))
                self.assertEqual(os.listdir(outside), [])

    def test_a_file_source_must_be_a_regular_file_and_never_blocks(self):
        self.init()
        before = self.snapshot()
        real = os.path.join(self.tmp, "real.md")
        self.write(real, "Text.\n")
        link = os.path.join(self.tmp, "link.md")
        os.symlink(real, link)
        fifo = os.path.join(self.tmp, "pipe")
        os.mkfifo(fifo)
        for label, path, message in (("symlink", link, "is a symlink"), ("fifo", fifo, "not a regular file"),
                                     ("folder", self.tmp, "not a regular file"),
                                     ("device", "/dev/null", "not a regular file")):
            with self.subTest(label=label):
                result = self.cli("--memory", "concept", "--title", "T", "--file", path, env=self.env())
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(message, result.stderr)
        self.assertEqual(self.snapshot(), before)
        ok = self.cli("--memory", "concept", "--title", "T", "--file", real, env=self.env())
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_the_fallback_of_create_writes_only_exclusively_without_following_symlinks(self):
        from ah01 import memory
        self.init()
        opened = []
        real_open = os.open

        def spy(path, flags, *args, **kwargs):
            opened.append((path, flags))
            return real_open(path, flags, *args, **kwargs)
        with mock.patch.object(os, "link", side_effect=OSError("no hard links")), mock.patch.object(os, "open", spy):
            self.assertTrue(memory._create(os.path.join(self.vault, "Concepts", "Fallback.md"), "text\n"))
        flags = [flag for path, flag in opened if path.endswith("Fallback.md")]
        self.assertEqual(len(flags), 1)
        for needed in (os.O_CREAT, os.O_EXCL, os.O_NOFOLLOW):
            self.assertTrue(flags[0] & needed)
        self.assertEqual(self.read("Concepts", "Fallback.md"), "text\n")
        target = os.path.join(self.tmp, "victim.md")
        self.write(target, "mine\n")
        os.symlink(target, os.path.join(self.vault, "Concepts", "Dangling.md"))
        with mock.patch.object(os, "link", side_effect=OSError("no hard links")):
            self.assertFalse(memory._create(os.path.join(self.vault, "Concepts", "Dangling.md"), "evil\n"))
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "mine\n")
        with mock.patch.object(os, "link", side_effect=OSError("no hard links")), \
                mock.patch.object(os, "fdopen", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                memory._create(os.path.join(self.vault, "Concepts", "Half.md"), "text\n")
        self.assertFalse(os.path.lexists(os.path.join(self.vault, "Concepts", "Half.md")), "no half file stays")

    # 5. front matter and the text of the user ----------------------------------------------------------

    def crlf_note(self, front):
        text = "---\r\n" + front.replace("\n", "\r\n") + "---\r\n\r\n# Offline mode\r\n\r\nMy own text.\r\n"
        with open(os.path.join(self.vault, "Concepts", "Offline mode.md"), "wb") as handle:
            handle.write(text.encode("utf-8"))

    def test_append_updates_status_and_updated_in_a_crlf_note(self):
        self.init()
        self.crlf_note("type: concept\nstatus: parked\nproject: Shop\ncreated: 2026-11-01\nupdated: 2026-11-02\n"
                       "tags:\n  - x\n")
        result = self.concept(body="More.", append=True, status="active", date="2026-12-05")
        self.assertEqual(result["status"], "active")
        text = self.raw("Concepts", "Offline mode.md").decode("utf-8")
        self.assertIn("status: active\r\n", text)
        self.assertIn("updated: 2026-12-05\r\n", text)
        self.assertIn("created: 2026-11-01\r\n", text)
        self.assertIn("tags:\r\n  - x\r\n---\r\n", text)
        self.assertNotRegex(text, r"(?<!\r)\n", "every line ending stays CRLF")
        self.assertIn("My own text.\r\n", text)

    def test_overwrite_keeps_created_and_status_of_a_crlf_note_and_its_line_endings(self):
        self.init()
        self.crlf_note("type: concept\nstatus: parked\ncreated: 2026-11-01\nupdated: 2026-11-02\n")
        result = self.concept(body="New text.", overwrite=True, date="2026-12-05")
        self.assertEqual(result["status"], "parked")
        text = self.raw("Concepts", "Offline mode.md").decode("utf-8")
        self.assertIn("status: parked\r\ncreated: 2026-11-01\r\nupdated: 2026-12-05\r\n", text)
        self.assertNotRegex(text, r"(?<!\r)\n")

    def test_comments_and_unknown_structures_of_the_front_matter_survive_an_append(self):
        self.init()
        self.write(os.path.join(self.vault, "Concepts", "Offline mode.md"),
                   "---\ntype: concept\nstatus: parked   # keep me\nowner: Alex\nupdated: 2026-11-02 # last\n"
                   "aliases:\n  - A\n---\n\n# Offline mode\n\nMine.\n")
        self.concept(body="More.", append=True, status="active", date="2026-12-05")
        text = self.read("Concepts", "Offline mode.md")
        self.assertTrue(text.startswith("---\ntype: concept\nstatus: active # keep me\nowner: Alex\n"
                                        "updated: 2026-12-05 # last\naliases:\n  - A\n---\n"), text)

    def test_a_block_scalar_status_is_replaced_whole(self):
        self.init()
        self.write(os.path.join(self.vault, "Concepts", "Offline mode.md"),
                   "---\ntype: concept\nstatus: |\n  parked\n  for now\nowner: Alex\n---\n\n# Offline mode\n")
        self.concept(body="More.", append=True, status="active")
        text = self.read("Concepts", "Offline mode.md")
        self.assertTrue(text.startswith("---\ntype: concept\nstatus: active\nowner: Alex\n---\n"), text)
        self.assertNotIn("for now", text.split("---")[1])

    def test_yaml_keywords_and_numbers_are_quoted(self):
        self.init()
        for status in ("on", "off", "yes", "No", "true", "null", "Y", "123", "2026"):
            with self.subTest(status=status):
                result = self.concept("S " + status, "Text.", status=status)
                self.assertIn(f'status: "{status}"\n', self.read("Concepts", f"S {status}.md"))
                self.assertEqual(result["status"], status)
        self.concept("Plain", "Text.", status="parked")
        self.assertIn("status: parked\n", self.read("Concepts", "Plain.md"))

    def test_a_section_of_the_user_named_linked_is_never_written_into(self):
        self.init()
        mine = "# Offline mode\n\nText.\n\n## Linked\n\n- my own thing\n\n## Verknüpft\n\n- noch eins\n\n## Later\n\nEnd.\n"
        self.write(os.path.join(self.vault, "Concepts", "Offline mode.md"), mine)
        for lang in ("en", "de"):
            self.concept(body="More.", append=True, project="Shop", topics=["A"], lang=lang)
        text = self.read("Concepts", "Offline mode.md")
        self.assertTrue(text.startswith(mine), "the text of the user stays byte for byte")
        head = text[:len(mine)]
        self.assertNotIn("[[", head)
        self.assertEqual(text.count("ah01:links:start"), 1)
        self.assertEqual(text.count("ah01:links:end"), 1)
        block = text.split("<!-- ah01:links:start -->")[1].split("<!-- ah01:links:end -->")[0]
        self.assertIn("[[Projects/Shop|Shop]]", block)
        self.assertIn("[[Topics/A|A]]", block)

    def test_links_are_added_inside_the_marked_block_only(self):
        self.init()
        self.concept(project="Shop")
        self.concept(body="More.", append=True, topics=["B"], date="2026-12-04")
        self.concept(body="Even more.", append=True, topics=["B", "C"], date="2026-12-05")
        text = self.read("Concepts", "Offline mode.md")
        block = text.split("<!-- ah01:links:start -->")[1].split("<!-- ah01:links:end -->")[0]
        self.assertIn("- Topics: [[Topics/B|B]]\n- Topics: [[Topics/C|C]]\n", block)
        self.assertLess(text.index("ah01:links:end"), text.index("## Update 2026-12-04"))
        broken = text.replace("<!-- ah01:links:end -->", "")
        self.write(os.path.join(self.vault, "Concepts", "Offline mode.md"), broken)
        self.concept(body="Again.", append=True, topics=["D"], date="2026-12-06")
        self.assertNotIn("Topics/D", self.read("Concepts", "Offline mode.md"), "broken markers: no guess")

    # 6. both ways -----------------------------------------------------------------------------------------

    def test_overwrite_with_the_same_options_keeps_the_links(self):
        self.init()
        self.concept(project="Shop", topics=["Offline"], links=["Payments"])
        self.concept(body="Second text.", overwrite=True, project="Shop", topics=["Offline"], links=["Payments"])
        text = self.read("Concepts", "Offline mode.md")
        for link in ("[[Projects/Shop|Shop]]", "[[Topics/Offline|Offline]]", "[[Topics/Payments|Payments]]"):
            self.assertIn(link, text)
        self.assertNotIn("First version.", text)

    def test_a_qualified_project_link_does_not_stand_in_for_the_topic_of_the_same_name(self):
        self.init()
        self.log("Seed", project="Foo")
        self.concept(body="Text with [[Projects/Foo|Foo]].", project="Foo", topics=["Foo"])
        text = self.read("Concepts", "Offline mode.md")
        self.assertIn("- Topics: [[Topics/Foo|Foo]]", text)
        self.assertNotIn("- Project:", text, "the project is linked in the text already")
        self.assertTrue(os.path.isfile(os.path.join(self.vault, "Topics", "Foo.md")))

    def test_a_concept_named_like_the_day_gets_a_qualified_link_everywhere(self):
        self.init()
        shutil.rmtree(os.path.join(self.vault, "Daily"))
        os.mkdir(os.path.join(self.vault, "Daily"))
        result = self.concept("2026-12-03", "A concept that is named like the day.", project="Shop")
        self.assertEqual(result["link"], "[[Concepts/2026-12-03|2026-12-03]]")
        self.assertIn("Concept saved: [[Concepts/2026-12-03|2026-12-03]]", self.read("Daily", "2026-12-03.md"))
        self.assertIn("- [[Concepts/2026-12-03|2026-12-03]]", self.read("Projects", "Shop.md").split("## Related")[1])
        from ah01 import memory
        links = memory.links(self.vault, "Concepts/2026-12-03")
        self.assertEqual({item["path"] for item in links["backlinks"]},
                         {os.path.join("Daily", "2026-12-03.md"), os.path.join("Projects", "Shop.md")})

    def test_a_concept_named_like_a_project_does_not_link_itself_to_that_project(self):
        self.init()
        self.log("Seed", project="Shop")
        shop = self.read("Projects", "Shop.md")
        result = self.concept("Shop", "An idea that is called like the project.")
        self.assertEqual(result["link"], "[[Concepts/Shop|Shop]]")
        self.assertEqual(result["hubs"], [])
        self.assertEqual(self.read("Projects", "Shop.md"), shop, "the project hub is not touched")
        self.assertNotIn("- Project:", self.read("Concepts", "Shop.md"))
        self.assertNotIn("project:", self.read("Concepts", "Shop.md").split("---")[1])

    def test_a_concept_named_like_its_own_project_or_topic_is_qualified_and_linked_once(self):
        self.init()
        result = self.concept("Shop", "Text.", project="Shop", topics=["Offline"])
        self.assertEqual(result["link"], "[[Concepts/Shop|Shop]]")
        self.assertEqual(self.read("Projects", "Shop.md").count("Concepts/Shop"), 1)

    def test_overwrite_with_another_project_removes_the_link_from_the_old_project_hub(self):
        self.init()
        self.concept(project="Old", topics=["Keep"])
        self.concept(body="Moved.", overwrite=True, project="New", topics=["Keep"], date="2026-12-04")
        old = self.read("Projects", "Old.md")
        self.assertNotIn("Concepts/Offline mode", old.split("## Related")[1])
        self.assertIn("Offline mode · Concept", old.split("## Entries")[1], "its diary entry stays")
        self.assertIn("- [[Concepts/Offline mode|Offline mode]]", self.read("Projects", "New.md").split("## Related")[1])
        self.assertIn("- [[Concepts/Offline mode|Offline mode]]", self.read("Topics", "Keep.md").split("## Related")[1])
        self.concept(body="Without.", overwrite=True, date="2026-12-05")
        self.assertNotIn("Concepts/Offline mode", self.read("Projects", "New.md").split("## Related")[1])

    # 7. command line edge cases --------------------------------------------------------------------------

    def test_stdin_that_is_not_utf8_is_a_clean_error(self):
        self.init()
        before = self.snapshot()
        import subprocess
        import sys
        result = subprocess.run([sys.executable, "-m", "ah01", "--memory", "concept", "--title", "T", "--stdin"],
                                input=b"caf\xe9 \xff\xfe", capture_output=True, env=self.clean_env(**self.env()),
                                cwd=self.tmp, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertIn(b"not valid UTF-8", result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_only_regular_markdown_files_count_as_concepts(self):
        from ah01 import memory
        self.init()
        self.concept("One", "Text.")
        self.concept("Two", "Text.")
        self.concept("Three", "Text.")
        os.mkdir(os.path.join(self.vault, "Concepts", "Folder.md"))
        outside = os.path.join(self.tmp, "outside.md")
        self.write(outside, "# Outside\n")
        os.symlink(outside, os.path.join(self.vault, "Concepts", "Link.md"))
        os.mkfifo(os.path.join(self.vault, "Concepts", "Pipe.md"))
        data = json.loads(self.cli("--memory", "status", "--json", env=self.env()).stdout)
        self.assertEqual(data["concepts"], 3)
        self.concept("Four", "Text.")
        start = self.read(memory.START_FILE)
        for name in ("One", "Two", "Three", "Four"):
            self.assertIn(f"[[Concepts/{name}|{name}]]", start)
        for name in ("Folder", "Link", "Pipe"):
            self.assertNotIn(name, start)


if __name__ == "__main__":
    unittest.main()
