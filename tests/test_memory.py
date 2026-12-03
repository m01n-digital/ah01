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
        self.assertIn("- [[2026-12-03]] (08:00): First\n- [[2026-12-03]] (09:00): Second\n", after)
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
        self.assertEqual(result["folders"], {"daily": "Daily", "projects": "Projects", "topics": "Topics"})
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
            self.assertIn("--memory init|log|recent|search|links|status|sync", result.stdout)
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

    def test_2_sync_counts_only_items_written_in_full(self):
        from ah01 import memory
        self.init()
        decisions = "".join(f"- Beschluss {n:02d} " + "Redaktion " * 56 + f"Ende{n:02d}\n" for n in range(40))
        bus = self.make_bus(decisions, "")
        first = memory.sync_run(bus, vault=self.vault, lang="en")
        daily_path = os.path.join(self.vault, first["file"])
        with open(daily_path, encoding="utf-8") as handle:
            daily = handle.read()
        written = [n for n in range(40) if f"Ende{n:02d}" in daily]
        self.assertTrue(first["synced"])
        self.assertTrue(first["pending"])
        self.assertEqual(first["decisions"], len(written))
        self.assertLess(len(written), 40)
        self.assertEqual(written, list(range(len(written))), "in order, nothing in between dropped")
        for n in written:
            self.assertIn(f"Beschluss {n:02d} " + "Redaktion " * 56 + f"Ende{n:02d}", daily)
        state = json.loads(self.read(".ah01-sync.json"))["runs"]["20261203-1300-demo-abcd"]["items"]
        self.assertEqual(len([key for key in state if key.startswith("d:")]), len(written))
        second = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertTrue(second["synced"])
        self.assertEqual(first["decisions"] + second["decisions"], 40)
        with open(daily_path, encoding="utf-8") as handle:
            daily = handle.read()
        for n in range(40):
            self.assertEqual(daily.count(f"Ende{n:02d}"), 1, n)
        self.assertFalse(memory.sync_run(bus, vault=self.vault, lang="en")["synced"])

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
        self.assertIn(b"- [[2026-12-03]] (09:00): One\r\n- [[2026-12-03]] (10:00): Two\r\n", again)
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
        os.mkfifo(os.path.join(self.vault, "Daily", "2026-12-05.md"))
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

    def test_2_a_long_single_decision_stays_whole_when_it_fits(self):
        from ah01 import memory
        self.init()
        item = "Einzelbeschluss " + "Redaktion " * 85 + "Frist bis Freitag"
        bus = self.make_bus(f"- {item}\n", "")
        result = memory.sync_run(bus, vault=self.vault, lang="en")
        self.assertEqual((result["decisions"], result["pending"]), (1, False))
        daily = self.read(result["file"])
        self.assertIn(f"- {item}\n", daily)
        self.assertNotIn(memory.CUT, daily)
        # only an item larger than a whole entry is shortened, and then marked
        huge = "y" * (memory.MAX_TEXT + 500)
        result = memory.sync_run(self.make_bus(f"- {huge}\n", "", run_id="run-huge"), vault=self.vault, lang="en")
        daily = self.read(result["file"])
        self.assertIn("y" + memory.CUT + "\n", daily)
        self.assertNotIn(huge, daily)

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


if __name__ == "__main__":
    unittest.main()
