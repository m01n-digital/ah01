"""Wiki contracts on private on-disk vaults, including real CLI and transaction failures."""
import contextlib
import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import unicodedata
from unittest import mock

from tests.helpers import IsolatedCase
from ah01 import memory, memory_store as store
from ah01.memory_model import MAX_NOTE_BYTES, FOLDERS, VaultError, parse_page

BODY = ("Compare the noise on both streets at the same time of day and note the weather. "
        "Check whether the quieter route remains accessible in winter and how much time it adds. "
        "A short detour may be worthwhile when traffic is heavy, especially on the way home.")


def page(title="Quiet routes", kind="idea", body=BODY, extra="", status="draft",
         summary=None, updated="2026-01-02"):
    summary = summary or f"{title} explains the reasoning and the limits of the approach."
    return (f"---\ntype: {kind}\nstatus: {status}\nsummary: {json.dumps(summary, ensure_ascii=False)}\n"
            f"updated: {updated}\n{extra}---\n# {title}\n\n{body}\n")


class MemoryCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.vault = os.path.join(self.tmp, "vault")
        self.root = Path(self.vault)
        os.environ["AH01_ISOLATED"] = "1"

    def init(self, lang="en", **options):
        with mock.patch.dict(os.environ, AH01_LANG=lang):
            return memory.init_vault(self.vault, **options)

    def invoke(self, *args, text="", code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch("sys.stdin", io.StringIO(text)):
            rc = memory.main([*args, "--vault", self.vault, "--json"])
        self.assertEqual(rc, code, (args, out.getvalue(), err.getvalue()))
        data = json.loads(out.getvalue())
        self.assertEqual(data["format"], 1)
        self.assertEqual(data["ok"], code == 0)
        return data

    def add(self, name="Quiet routes", **kwargs):
        return self.invoke("save", name, "--stdin", "--new", "--force-new", text=page(name, **kwargs))

    def files(self):
        return {p.relative_to(self.root): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
                for p in self.root.rglob("*") if p.is_file()}

    def real(self, *args, data=b"", lang="en"):
        return subprocess.run([sys.executable, "-B", "-m", "ah01", "--memory", *args],
                              env=self.clean_env(AH01_ISOLATED="1", AH01_MEMORY_VAULT=self.vault, AH01_LANG=lang),
                              cwd=self.tmp, input=data, capture_output=True, timeout=10)


class LayoutTest(MemoryCase):
    def test_languages_and_all_four_types(self):
        for lang, folders in FOLDERS.items():
            self.assertEqual(self.real("init", "--set-config", lang=lang).returncode, 0)
            self.assertEqual({p.name for p in self.root.iterdir() if p.is_dir()}, set(folders.values()))
            schema = self.invoke("schema")["text"]
            self.assertTrue(schema.startswith(f"<!-- ah01:wiki v=1 lang={lang} -->"))
            self.assertIn("Persönliches" if lang == "de" else "personal", schema)
            self.assertIn("Datum, Quelle und Geltungsbereich" if lang == "de" else "date, source and scope", schema)
            for kind, folder in folders.items():
                self.assertEqual(self.add(folder, kind=kind)["path"], f"{folder}/{folder}.md")
            self.assertEqual(self.invoke("status")["pages"], dict.fromkeys(folders, 1))
            self.assertIn(json.dumps(self.vault), Path(self.config_file).read_text(encoding="utf-8"))
            self.assertEqual(self.init()["created"], [])
            shutil.rmtree(self.root)

    def test_git(self):
        self.init(git=True)
        self.assertTrue((self.root / ".git").is_dir())
        self.assertIn(store.LOCK, (self.root / ".gitignore").read_text(encoding="utf-8"))

    def test_foreign_vault_never_claimed(self):
        self.root.mkdir()
        (self.root / "_Start.md").write_text("private", encoding="utf-8")
        before = self.files()
        self.invoke("init", code=1)
        self.invoke("save", "Quiet routes", "--new", "--stdin", text=page(), code=1)
        self.assertEqual(before, self.files())

    def test_retired_commands(self):
        for command in ("log", "concept", "sync"):
            result = self.real(command, "--title", "test")
            self.assertEqual(result.returncode, 2)
            self.assertIn(b"save", result.stderr)
        self.assertFalse(self.root.exists())

    def test_invalid_args_and_no_memory(self):
        for command in (["save", "Test", "--stdin"], ["save", "Test", "--stdin", "--base", "a"],
                        ["read", "Title", "--raw"], ["search", "word", "--depth", "3"],
                        ["search", "word", "--since", "2024-02-31"], ["recent", "--limit", "0"],
                        ["save", "Page", "--file", "x", "--new", "--base", "0"*64]):
            self.invoke(*command, code=2)
        with mock.patch.dict(os.environ, AH01_NO_MEMORY="1"):
            self.invoke("init", code=1)
        self.assertFalse(self.root.exists())


class ObsidianTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.add("Signal")
        self.add("Walk", body=BODY+" [[Signal]]")

    def check_skipped(self, path):
        before = self.files()
        for args in (("search", "weather"), ("read", "Signal"), ("index",), ("recent",), ("links", "Signal")):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertIn(path, "\n".join(result["warnings"]))
                self.assertNotIn("unpublished", json.dumps(result))
                if "results" in result:
                    self.assertCountEqual([row["name"] for row in result["results"]], ["Walk", "Signal"])
                else:
                    self.assertEqual(result["backlinks"][0]["name"], "Walk")
                if args[0] == "read":
                    self.assertEqual(result["text"], page("Signal"))
                cli = self.real(*args, lang="de")
                self.assertEqual(cli.returncode, 0, cli.stderr)
                self.assertIn(b"Warnung", cli.stderr)
                self.assertIn(path.encode(), cli.stderr)
                self.assertNotIn(b"unpublished", cli.stdout + cli.stderr)
        for command, code in (("status", 0), ("lint", 1)):
            with self.subTest(command=command):
                result = self.invoke(command, code=code)
                self.assertEqual(result["pages"]["idea"], 2)
                self.assertIn(path, "\n".join(result["errors"]))
                cli = self.real(command)
                self.assertEqual(cli.returncode, code)
                self.assertIn(path.encode(), cli.stdout)
        for args in (("save", "Route", "--new", "--stdin"), ("move", "Walk", "Route"), ("reindex",)):
            with self.subTest(args=args):
                error = self.invoke(*args, text=page("Route"), code=1)
                self.assertIn(path, error["message"])
                self.assertNotIn("unpublished", error["message"])
        self.assertEqual(before, self.files())

    def test_root_note(self):
        (self.root / "Unbenannt.md").write_text("unpublished", encoding="utf-8")
        self.check_skipped("Unbenannt.md")
        self.assertIn("Unbenannt.md", self.invoke("read", "Unbenannt", code=1)["message"])

    def test_root_folder(self):
        (self.root / "Bilder").mkdir()
        (self.root / "Bilder/unpublished.md").write_text(page("Private"), encoding="utf-8")
        self.check_skipped("Bilder/")

    def test_missing_front_matter(self):
        (self.root / "Ideas/Untitled.md").write_bytes(b"unpublished\r\n")
        self.check_skipped("Ideas/Untitled.md")
        for name in ("Untitled", "Ideas/Untitled.md"):
            error = self.invoke("read", name, code=1)["message"]
            self.assertIn("Ideas/Untitled.md", error)
            self.assertIn("YAML", error)
            raw = self.real("read", name, "--raw")
            self.assertEqual(raw.returncode, 0, raw.stderr)
            self.assertEqual(raw.stdout, b"unpublished\r\n")
            self.assertNotIn(b"unpublished", raw.stderr)

    def test_marker_required_even_with_wiki_folders(self):
        (self.root / "Bilder").mkdir()
        (self.root / store.SCHEMA).unlink()
        for marker in (None, "<!-- ah01:wiki v=1 lang=xx -->"):
            if marker:
                (self.root / store.SCHEMA).write_text(marker, encoding="utf-8")
            before = self.files()
            for args in (("init",), ("status",), ("index",), ("search", "Signal"), ("reindex",)):
                self.invoke(*args, code=1)
            self.assertEqual(before, self.files())

    def test_multiple_errors_and_redaction(self):
        token = "ghp_" + "abcd" * 7
        for path, content in (("_Start.md", b"unpublished"), ("Ideas/Empty.md", b""),
                              ("Ideas/Bad.md", b"---\ntype: [unpublished\n---\n"),
                              ("Ideas/Binary.md", b"\xff"), ("Ideas/Secret.md", token.encode()),
                              (token+".md", b""), ("Ideas/"+token+".md", b"")):
            (self.root / path).write_bytes(content)
        for args, field, code in ((("index",), "warnings", 0), (("status",), "errors", 0),
                                  (("lint",), "errors", 1), (("reindex",), "message", 1)):
            data = self.invoke(*args, code=code)
            self.assertNotIn(token, json.dumps(data))
            self.assertNotIn("unpublished", json.dumps(data))
            for path in ("_Start.md", "Ideas/Empty.md", "Ideas/Bad.md", "Ideas/Binary.md", "Ideas/Secret.md"):
                self.assertIn(path, str(data[field]))
        raw = self.real("read", "Secret", "--raw")
        self.assertEqual(raw.returncode, 1)
        self.assertNotIn(token.encode(), raw.stdout + raw.stderr)

    def test_raw_cannot_bypass_decoded_secret_check(self):
        value = "abc1" * 8
        (self.root / "Ideas/Hidden.md").write_text(page("Hidden", extra='aliases: ["\\u0067hp_'+value+'"]\n'), encoding="utf-8")
        raw = self.real("read", "Hidden", "--raw")
        self.assertEqual(raw.returncode, 1)
        self.assertIn(b"Ideas/Hidden.md", raw.stderr)
        self.assertNotIn(value.encode(), raw.stdout + raw.stderr)

    def test_incomplete_graph_never_resolves_an_ambiguous_link(self):
        (self.root / "Ideas/Signal.md").write_text("unpublished", encoding="utf-8")
        walk = self.invoke("read", "Walk")
        self.assertEqual(walk["outgoing"], [])
        self.assertIn("Ideas/Signal.md", str(walk["warnings"]))
        (self.root / "Ideas/Signal.md").write_bytes(page("Signal").encode())
        (self.root / "Projects/Other.md").write_text(page("Signal", kind="project"), encoding="utf-8")
        self.invoke("read", "Signal", code=1)
        self.assertEqual(self.invoke("read", "Ideas/Signal.md")["text"], page("Signal"))
        self.assertEqual(self.invoke("links", "Walk")["outgoing"], [])

    def test_bad_pages_still_count_towards_limits(self):
        path = self.root / "Ideas/Binary.md"
        path.write_bytes(b"\xff" * 4096)
        for field, limit in (("MAX_NOTES", 2), ("MAX_TOTAL", 4096)):
            with mock.patch.object(store, field, limit):
                self.assertIn("128 MiB", self.invoke("index", code=1)["message"])
        path.write_bytes(b"x" * (MAX_NOTE_BYTES + 1))
        self.assertIn("Ideas/Binary.md", str(self.invoke("index")["warnings"]))
        self.assertIn("Ideas/Binary.md", self.invoke("reindex", code=1)["message"])

    def test_unsafe_root_entries_still_stop_reads(self):
        path = self.root / "Other.md"
        path.symlink_to(self.root / "Ideas/Signal.md")
        self.invoke("index", code=1)
        path.unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(path)
            self.invoke("status", code=1)


class PageTest(MemoryCase):
    def test_summary_dates_ordinals_and_placeholders(self):
        summary = ("Am 12. Dezember ersetzt v0.3.0 vertrauliche Angaben durch Platzhalter. "
                   "Das gilt z. B. für den 2. Versuch vom 04.12.2026.")
        parse_page("Ideas/Test.md", page(summary=summary), "en")
        for marker in ("TBD", "todo", "FIXME", "lorem ipsum", "placeholder text",
                       "insert placeholder", "add placeholder",
                       "Platzhalter einfügen", "hier ergänzen"):
            with self.subTest(marker=marker), self.assertRaisesRegex(VaultError, "placeholder"):
                parse_page("Ideas/Test.md", page(summary=summary + " " + marker), "en")
        for text, reason in (("Short", "5 characters"), (summary + " Weitere Angabe.", "two sentences"),
                             ("password=private-value", "secret")):
            with self.assertRaisesRegex(VaultError, reason) as error:
                parse_page("Ideas/Test.md", page(summary=text), "en")
            self.assertNotIn(text, str(error.exception))

    def test_summary_technical_placeholder_and_abbreviations(self):
        parse_page("Ideas/Test.md", page(summary="Replace each name with a placeholder in every export file."), "en")
        for phrase in ("Namen bzw. Kürzel", "ca. Mitte Mai", "Route Nr. Vier", "Karten usw. Montag abholen"):
            with self.subTest(phrase=phrase):
                summary = f"Die Notiz lautet: {phrase}. Ab dem 3. Mai gilt das."
                parse_page("Ideas/Test.md", page(summary=summary), "en")
                with self.assertRaisesRegex(VaultError, "two sentences"):
                    parse_page("Ideas/Test.md", page(summary=summary + " Noch ein Satz."), "en")

    def test_thresholds(self):
        for kind, folder in FOLDERS["en"].items():
            limit = 100 if kind == "idea" else 200
            path = folder + "/Quiet routes.md"
            parse_page(path, page(kind=kind, body="x"*limit), "en")
            for body in ("x"*(limit-1), "- [[Some really long name]]\n"*30, "## A heading\n"*30,
                         "```python\n" + BODY + "\n```", "<!-- " + BODY + " -->",
                         "`" + BODY + "`", "## 10:45 · Note · Log\n" + BODY):
                with self.assertRaises(VaultError):
                    parse_page(path, page(kind=kind, body=body), "en")

    def test_schema_validation(self):
        for invalid in (page(kind="knowledge"), page(status="ready"), page(updated="2026-02-29"),
                        page(summary="TODO"), page(summary="!"*45), page(summary="x"*241),
                        page(summary="First longer sentence. Second sentence. Third sentence."),
                        page(title=BODY[:45], summary=BODY[:45]), page(extra="type: idea\n"),
                        page(extra="aliases: [42]\n"), page(extra="aliases: wrong\n"),
                        page(extra="created: 01/01/2025\n"), page(extra="superseded_by: Other\n"),
                        page().replace("# Quiet", "## Quiet"), page()+ "\n# Again\n"):
            with self.assertRaises(VaultError):
                parse_page("Ideas/Test.md", invalid, "en")

    def test_unsafe_stems(self):
        self.init()
        for name in ("git", "3d", "ux", "../outside", "2026-01-01", ".hidden", "a#b", "A"*300):
            self.invoke("save", name, "--new", "--stdin", text=page(), code=1)
        self.add("git", kind="project")
        self.assertFalse((self.root / "outside.md").exists())

    def test_crlf_yaml_bytes_and_base(self):
        self.init()
        text = page(extra="custom:\n  area: 'X # Y'\n# keep this\naliases:\n  - 'Pilot''s walk'\n")
        raw = text.replace("type: idea", "type: idea # fixed").replace("\n", "\r\n").encode()
        created = self.real("save", "Routes", "--stdin", "--new", "--json", data=raw)
        self.assertEqual(created.returncode, 0, created.stderr)
        sha = json.loads(created.stdout)["revision"]
        self.assertEqual(sha, hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.real("read", "Pilot's walk", "--raw").stdout, raw)
        path = self.root / "Ideas/Routes.md"
        path.chmod(0o640)
        self.assertEqual(self.invoke("save", "Routes", "--stdin", "--base", sha, text=raw.decode())["changed"], [])
        self.invoke("save", "Routes", "--base", sha, "--stdin", text=page(body=BODY+" New."))
        updated = path.read_bytes()
        self.assertIn(b"custom:\r\n  area: 'X # Y'\r\n", updated)
        self.assertIn(b"# keep this\r\n", updated)
        self.assertIn(b"# fixed", updated)
        self.assertNotIn(b"\n", updated.replace(b"\r\n", b""))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.invoke("save", "Routes", "--base", sha, "--stdin", text=text, code=3)
        self.assertEqual(updated, path.read_bytes())

    def test_update_does_not_hide_invalid_dates_or_drop_custom_blocks(self):
        self.init()
        block = 'notes: |\n  first line\n  # literal\n\n  last line\nempty: ""\n'
        base = self.add(extra=block)["revision"]
        args = ("save", "Quiet routes", "--base", base, "--stdin")
        self.invoke(*args, text=page(updated="2026-02-31"), code=1)
        self.invoke(*args, text=page(extra="notes: overwritten\n"), code=3)
        self.invoke(*args, text=page(body=BODY+" New observation."))
        self.assertIn(block, self.invoke("read", "Quiet routes")["text"])

    def test_duplicate_and_force(self):
        self.init()
        self.invoke("save", "First", "--stdin", "--new", text=page(extra='aliases: ["Side streets"]\n'))
        for data in (page("Quiet route"), page("Differences", extra='aliases: ["Side street"]\n'),
                     page("Other", summary="Quiet routes explains the reasoning and the limits of the approach.")):
            self.invoke("save", "Second", "--stdin", "--new", text=data, code=3)
        self.add("Quiet route")
        self.invoke("save", "Side streets", "--new", "--force-new", "--stdin", text=page("Other"), code=3)

    def test_case_and_unicode_collisions(self):
        self.init()
        self.add("Straße am Föhr")
        for name in ("STRASSE AM FÖHR", unicodedata.normalize("NFD", "Straße am Föhr")):
            self.invoke("save", name, "--new", "--force-new", "--stdin", text=page("Different"), code=3)
        self.invoke("move", "Straße am Föhr", "STRASSE AM FÖHR", code=3)
        self.assertEqual(self.invoke("index")["total"], 1)

    def test_real_file_and_dry_run(self):
        self.init()
        source = Path(self.tmp) / "in.md"
        source.write_text(page(), encoding="utf-8")
        before = self.files()
        cmd = ("save", "Routes", "--new", "--file", str(source))
        self.assertIn(b"+# Quiet routes", self.real(*cmd, "--dry-run").stdout)
        self.assertEqual(before, self.files())
        self.assertEqual(self.real(*cmd).returncode, 0)
        self.assertEqual(self.real("read", "Routes", "--raw").stdout, source.read_bytes())
        self.assertIn(b"Revision:", self.real("links", "Routes").stdout)

    def test_stdin_too_large_or_invalid(self):
        self.init()
        for data in (page().encode()+b"\xff", page().encode()+b"a"*MAX_NOTE_BYTES):
            self.assertEqual(self.real("save", "Routes", "--new", "--stdin", data=data).returncode, 1)
        self.assertEqual(self.invoke("index")["total"], 0)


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


class GraphTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.init()
        self.add("Signal", body=BODY+"\n## North\nDetails\n### Subsection\nText\n## South\nOther")

    def test_only_successor_cycles_are_errors(self):
        def write(name, target=None, link=None):
            text = page(name, status="superseded" if target else "active",
                        extra=f"superseded_by: {target}\n" if target else "",
                        body=BODY + (f" [[{link}]]" if link else ""))
            (self.root / "Ideas" / (name + ".md")).write_text(text, encoding="utf-8")

        write("Alpha", link="Bravo")
        write("Bravo", link="Alpha")
        self.assertEqual(self.invoke("lint")["errors"], [])
        for name, target in (("Alpha", "Bravo"), ("Bravo", "Alpha"), ("Charlie", "Delta"),
                             ("Delta", "Echo"), ("Echo", "Charlie"), ("Foxtrot", "Foxtrot"),
                             ("Approach", "Alpha")):
            write(name, target)
        errors = self.invoke("lint", code=1)["errors"]
        self.assertEqual(self.invoke("status")["errors"], errors)
        self.assertEqual(len(errors), 3)
        for name in ("Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot"):
            self.assertTrue(any("superseded_by" in e and name in e for e in errors))
        self.assertNotIn("successor", self.invoke("read", "Approach"))
        self.assertNotIn("successor", self.invoke("search", "Alpha")["results"][0])

    def test_active_successor_chain_filters_and_raw(self):
        self.add("New route", status="active", extra="aliases: [Final route]\n")
        self.add("Revision", status="superseded", extra='superseded_by: "[[Final route]]"\n')
        self.add("Original", status="superseded", extra="superseded_by: Revision\n")
        info = self.invoke("read", "Original")
        self.assertEqual(info["successor"]["name"], "New route")
        self.assertEqual(info["successor"]["summary"], self.invoke("read", "New route")["summary"])
        self.assertEqual(self.real("read", "Original", "--raw").stdout, info["text"].encode())
        self.assertEqual(self.invoke("search", "Original", "--limit", "1")["results"][0]["name"], "New route")
        old = self.invoke("search", "Original", "--status", "superseded")["results"]
        self.assertEqual([r["name"] for r in old], ["Original"])
        self.assertEqual(old[0]["successor"], info["successor"])
        for command in ("read", "search"):
            output = self.real(command, "Original", lang="de")
            self.assertEqual(output.returncode, 0)
            self.assertIn("Aktiver Nachfolger: New route · " + info["successor"]["summary"], output.stdout.decode())
        self.add("Draft link", status="superseded", extra="superseded_by: Signal\n")
        self.assertNotIn("successor", self.invoke("read", "Draft link"))

    def test_read_sections_outline_and_alias(self):
        self.assertEqual(self.invoke("read", "Signal", "--section", "North")["text"],
                         "## North\nDetails\n### Subsection\nText\n")
        self.assertEqual(self.invoke("read", "Signal", "--outline")["text"],
                         "# Signal\n## North\n### Subsection\n## South")
        self.invoke("read", "Signal", "--section", "Missing", code=1)

    def test_ignored_regions_and_context(self):
        body = (BODY + "\n```md\n[[Missing]]\n```\n~~~\n[[Missing]]\n~~~\n"
                "`[[Missing]]` and ``[[Missing]]``. <!-- [[Missing]]\n[[Missing]] -->\n"
                r"\[[Missing]]" + "\nBefore. See [[Signal#North|route]] for details. After.")
        self.add("Walk", body=body, extra='notes: "[[Missing]]"\n')
        hit = self.invoke("links", "Signal")
        self.assertEqual(len(hit["backlinks"]), 1)
        self.assertEqual(hit["backlinks"][0]["context"], "See [[Signal#North|route]] for details.")
        self.assertEqual(hit["backlinks"][0]["anchor"], "North")

    def test_bad_targets_do_not_create_stubs(self):
        before = self.files()
        for link in ("[[Broken]]", "[[Signal#Unknown]]", "[[Wrong/Signal]]", "[[Signal|]]", "[[Missing",
                     "[[Signal#]]", "[[]]", "## Connections\n- invented: [[Signal]] - an actual reason",
                     "## Verknüpfungen\n- nutzt: [[Signal]] - xx"):
            self.invoke("save", "Walk", "--new", "--stdin", text=page("Walk", body=BODY+"\n"+link), code=1)
        self.assertEqual(before, self.files())

    def test_all_relations_and_separators(self):
        for heading, relations in (
                ("Verknüpfungen", ["löst Problem", "baut auf", "entstanden aus", "genutzt in",
                                  "nutzt", "grenzt ab gegen", "ersetzt"]),
                ("Connections", ["solves", "builds on", "originated in", "used in", "uses",
                                 "contrasts with", "supersedes"])):
            rows = [f"- {r}: [[Signal]]" + (" - " if i % 2 else ": ") + "reason for this relation"
                    for i, r in enumerate(relations)]
            self.add(heading, body=BODY+f"\n## {heading}\n"+"\n".join(rows))
            links = self.invoke("read", heading)["outgoing"]
            self.assertEqual([e["relation"] for e in links], relations)
            self.assertEqual({e["context"] for e in links}, {"reason for this relation"})
        self.assertEqual(len(self.invoke("links", "Signal")["backlinks"]), 14)

    def test_cycle_and_two_hops(self):
        self.add("Bridge", body=BODY+"\n## Connections\n- uses: [[Signal]] - actual measurement method")
        self.add("Valley", body=BODY+"\nSee [[Bridge]].")
        info = self.invoke("read", "Bridge")
        self.invoke("save", "Bridge", "--base", info["revision"], "--stdin",
                    text=info["text"].replace("## Connections", "Also [[Valley]].\n## Connections"))
        found = self.invoke("search", "Signal", "--depth", "2")
        self.assertEqual([(e["name"], e["depth"]) for e in found["related"]], [("Bridge", 1), ("Valley", 2)])
        self.assertEqual(found["related"][0]["relation"], "uses")
        self.assertEqual(found["related"][0]["context"], "actual measurement method")
        self.assertEqual(len(self.invoke("search", "Signal", "--depth", "1")["related"]), 1)

    def test_move_rewrites_only_actual_links_and_keeps_old_alias(self):
        source = self.root / "Ideas/Signal.md"
        source.write_bytes(source.read_text(encoding="utf-8").replace("type: idea", "type: idea # retain").replace(
            "status:", "aliases:\n  - 'Beacon'\ncustom: 17\nstatus:").replace("\n", "\r\n").encode())
        source.chmod(0o640)
        body = (BODY + "\nUse [[Signal#North|north]] or [[Ideas/Signal.md]].\n"
                "`[[Signal]]` <!-- [[Signal]] -->\n```\n[[Signal]]\n```\n"
                "## Connections\n- uses: [[Signal]] - method for measuring traffic")
        self.add("Walk", body=body, extra='note: "[[Signal]]"\n')
        self.add("Retired", status="superseded", extra='superseded_by: "[[Signal]]"\n')
        before = self.files()
        args = ("move", "Signal", "Measurement", "--type", "knowledge")
        self.invoke(*args, "--dry-run")
        self.assertEqual(before, self.files())
        self.invoke(*args)
        self.assertFalse(source.exists())
        path = self.root / "Knowledge/Measurement.md"
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.assertIn(b"type: knowledge # retain\r\n", path.read_bytes())
        self.assertIn(b"custom: 17\r\n", path.read_bytes())
        self.assertEqual(set(self.invoke("read", "Beacon")["aliases"]), {"Signal", "Beacon"})
        self.assertEqual(self.invoke("read", "Signal")["path"], "Knowledge/Measurement.md")
        self.assertEqual(self.invoke("read", "Retired")["superseded_by"], "[[Measurement]]")
        updated = self.invoke("read", "Walk")["text"]
        self.assertIn("[[Measurement#North|north]] or [[Knowledge/Measurement.md]]", updated)
        self.assertIn("uses: [[Measurement]]", updated)
        self.assertEqual(updated.count("[[Signal]]"), 4)
        self.assertEqual(self.invoke("status")["index"], "current")

    def test_move_type_only_and_minimum(self):
        self.add("Short", body=BODY[:110])
        before = self.files()
        self.invoke("move", "Short", "Short", "--type", "concept", code=1)
        self.assertEqual(before, self.files())
        self.invoke("move", "Signal", "Signal", "--type", "concept")
        self.assertTrue((self.root / "Concepts/Signal.md").exists())

    def test_alias_list_on_rename_and_self_reference(self):
        self.add("Pathway", extra='aliases: ["Way", "Lane",] # user\n',
                 body=BODY+" [[Pathway]] and [[#Slope]].\n## Slope\nSteep.")
        self.invoke("move", "Pathway", "Trail")
        info = self.invoke("read", "Lane")
        self.assertEqual(info["aliases"], ["Way", "Lane", "Pathway"])
        self.assertIn("[[Trail]] and [[#Slope]]", info["text"])
        self.assertIn("# user", info["text"])

    def test_move_rolls_back_after_index_failure(self):
        self.add("Linked", body=BODY+" [[Signal]]")
        before = self.files()
        replace = os.replace

        def fail_index(src, dst, **kw):
            if os.path.basename(dst) == store.INDEX:
                self.assertFalse((self.root / "Ideas/Signal.md").exists())
                self.assertIn("[[Change]]", (self.root / "Ideas/Linked.md").read_text(encoding="utf-8"))
                raise OSError("index failure")
            return replace(src, dst, **kw)

        with mock.patch.object(os, "replace", side_effect=fail_index):
            self.invoke("move", "Signal", "Change", code=1)
        self.assertEqual(before, self.files())

    def test_ambiguous_names_and_wrong_type(self):
        (self.root / "Projects/Other.md").write_text(page("Signal", kind="project"), encoding="utf-8")
        self.invoke("lint", code=1)
        self.invoke("save", "Broken", "--stdin", "--new", text=page("Broken", body=BODY+" [[Signal]]"), code=1)
        (self.root / "Projects/Other.md").write_text(page("Elsewhere", kind="concept"), encoding="utf-8")
        self.invoke("lint", code=1)

    def test_lint_index_hashes_and_hand_edits(self):
        self.invoke("lint")
        self.invoke("lint", "--strict", code=1)
        self.add("Walk", body=BODY+" [[Signal]]")
        self.invoke("lint", "--strict")
        path = self.root / store.INDEX
        marker, body = path.read_text(encoding="utf-8").split("\n", 1)
        self.assertIn("body="+hashlib.sha256(body.encode()).hexdigest(), marker)
        self.assertRegex(marker, r"source=[0-9a-f]{64}")
        self.assertNotIn("[[", body)
        self.assertIn("→ `Signal`", body)
        schema = self.root / store.SCHEMA
        schema.write_text(schema.read_text(encoding="utf-8")+"Custom section\n", encoding="utf-8")
        (self.root / "Ideas/Walk.md").write_text(page("Walk", body=BODY+" [[Signal]] Manualedit"), encoding="utf-8")
        self.assertEqual(self.invoke("search", "Manualedit")["index"], "stale")
        self.invoke("reindex")
        self.assertTrue(schema.read_text(encoding="utf-8").endswith("Custom section\n"))
        self.assertFalse(self.invoke("reindex")["index"])
        path.write_text(path.read_text(encoding="utf-8")+"manual notes", encoding="utf-8")
        error = self.invoke("reindex", code=3)["message"]
        self.assertIn("_Index.md", error)
        self.assertIn("ah01 --memory reindex", error)
        self.assertTrue(path.read_text(encoding="utf-8").endswith("manual notes"))


class SearchTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.init()

    def names(self, *args):
        return [r["name"] for r in self.invoke("search", *args)["results"]]

    def test_natural_questions_and_partial_matches(self):
        self.add("Local search", body=BODY + " We agreed on a schedule.")
        self.add("Schedule", body=BODY + " The agenda is ready.")
        self.assertEqual(self.names("What is the schedule for local search?")[0], "Local search")
        self.assertEqual(self.names("agenda unknown absent"), ["Schedule"])
        self.assertCountEqual(self.names("the"), ["Schedule", "Local search"])
        self.assertEqual(self.names("What have we agreed?"), ["Local search"])
        self.invoke("search", "What have we agreed for Easter?", code=1)

    def test_decision_verbs_do_not_match_missing_topics(self):
        self.add("Rundgang", body=BODY + " Mit den anderen besprochen, geplant und beschlossen. "
                 "Die Zeiten sind vereinbart, entschieden, abgemacht und festgelegt. "
                 "We discussed, planned, decided and agreed.")
        self.add("Other notes", body=BODY + " What have we done?")
        for query in ("Was hatten wir für Ostern vereinbart?", "Was hatten wir für Ostern beschlossen?",
                      "Was hatten wir für Ostern geplant?", "Was haben wir zu Ostern besprochen?",
                      "Was ist mit den anderen Feiertagen?", "Ostern entschieden", "Ostern abgemacht",
                      "Ostern festgelegt", "Easter agreed", "Easter decided", "Easter planned", "Easter discussed"):
            with self.subTest(query=query):
                self.assertEqual(self.invoke("search", query, code=1)["results"], [])
        self.assertEqual(self.names("What have we agreed or decided?"), ["Rundgang"])

    def test_winter_walk_queries(self):
        # Five small, independent notes. The indoor project has a different permit.
        walk, gallery = "Lichterpfad", "Lichterpfad in der Galerie"
        current, former, permit = "Uferweg im Winter", "Lichterpfad Abendbetrieb", "Freigabe der Faltkarte"
        self.add(current, kind="knowledge", status="active", body=BODY + " Kürzere Zeiten sind vereinbart.")
        self.add(former, kind="knowledge", status="superseded", extra=f'superseded_by: "[[{current}]]"\n',
                 summary="Frühe Plakatskizzen zeigen noch die längeren Öffnungszeiten.")
        self.add(permit, kind="knowledge", status="active",
                 body=BODY + " Die Druckerei wartet für die Plakate auf den Lageplan.")
        self.add(walk, kind="project", status="active",
                 body=BODY + " Die Sonntage sind offen.\n## Verknüpfungen\n"
                 f"- nutzt [[{current}]] - Zeiten für den Rundgang im Freien.\n"
                 f"- nutzt [[{permit}]] - Die Druckvoraussetzung gilt für das Plakat.")
        self.add(gallery, kind="project", status="active",
                 body=BODY + " Die Plakate für den Abendbetrieb dürfen jetzt auch sonntags hängen.")
        for query, first in (("Was hatten wir beim Lichterpfad für den Abendbetrieb vereinbart?", current),
                             ("Lichterpfad Abendbetrieb", current), ("Lichterpfad", walk),
                             ("Uferweg im Winter", current), ("Was ist mit den Sonntagen?", walk),
                             ("Darf ich das Plakat jetzt drucken lassen?", walk), ("Lageplan Freigabe", permit)):
            with self.subTest(query=query):
                hits = self.names(query)
                self.assertEqual(hits[0], first)
                if "Abendbetrieb" in query:
                    self.assertIn(former, hits)
                    historical = self.invoke("search", query, "--status", "superseded")["results"][0]
                    self.assertNotIn(former + " " + former, historical["snippet"])
                if "Plakat" in query:
                    self.assertEqual(hits[1], permit)
        self.assertEqual(self.invoke("search", "Was hatten wir für Ostern vereinbart?", code=1)["results"], [])

    def test_field_weights_exact_alias_and_compounds(self):
        self.add("Body", body=BODY+" Captcha")
        self.add("Heading", body=BODY+"\n## Captcha\nReview")
        self.add("Overview", summary="Compare Captcha methods in a controlled user study.")
        self.add("Alias", extra="aliases: [Local Captcha]\n")
        self.add("Captcha tool")
        self.assertEqual(self.names("Captcha"), ["Captcha tool", "Alias", "Overview", "Heading", "Body"])
        self.add("Noise", body=BODY+" Local Captcha "*200)
        self.assertEqual(self.names("Local", "Captcha")[0], "Alias")
        self.add("Kontaktformular", body=BODY+" Blind-Review")
        self.assertEqual(self.names("Formular"), ["Kontaktformular"])
        self.assertEqual(self.names("Blind", "Review", "missing"), ["Kontaktformular"])
        self.invoke("search", "zzzzzz", code=1)

    def test_filters_index_and_recent(self):
        self.add("Archive", status="archived")
        self.add("Retired", status="superseded", extra="superseded_by: Archive\n")
        self.add("Pilot", kind="project", status="active", body=BODY+" [[Retired]]")
        self.add("Method", kind="knowledge", status="done", updated="2026-03-01")
        self.add("Sketch", kind="concept", status="parked")
        self.assertEqual(self.invoke("index")["total"], 3)
        self.assertEqual(self.invoke("index", "--all")["total"], 5)
        self.assertNotIn("summary", self.invoke("index", "--compact")["results"][0])
        self.assertEqual(self.invoke("index", "--type", "knowledge", "--limit", "1")["total"], 1)
        self.assertEqual(self.names("weather", "--project", "Pilot"), ["Pilot", "Retired"])
        self.assertEqual(self.names("weather", "--since", "2026-02-01"), ["Method"])
        self.assertEqual(self.names("weather", "--all", "--status", "archived"), ["Archive"])
        self.assertEqual(self.names("weather", "--type", "concept"), ["Sketch"])
        self.assertEqual(self.invoke("recent", "--limit", "1")["results"][0]["name"], "Method")
        self.assertEqual(self.invoke("recent", "--type", "concept")["total"], 1)
        self.assertIn(b"superseded", self.real("search", "Retired").stdout)

    def test_today(self):
        self.add("Current", updated=datetime.date.today().isoformat())
        self.assertEqual(self.invoke("recent", "--days", "0")["total"], 1)


class SafetyTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.init()

    def test_plain_and_decoded_secrets_never_echo(self):
        value = "ghp_"+"abc1"*8
        before = self.files()
        for data in (page(body=BODY+value), page(extra='aliases: ["\\u0067'+value[1:]+'"]\n'),
                     page(extra="password: private123\n")):
            result = self.real("save", "Danger", "--new", "--stdin", "--dry-run", data=data.encode())
            self.assertEqual(result.returncode, 1)
            self.assertNotIn(value[1:].encode(), result.stdout+result.stderr)
            self.assertNotIn(b"private123", result.stdout+result.stderr)
        self.assertEqual(before, self.files())
        (self.root / "Ideas/Test.md").write_text(page(body=BODY+value), encoding="utf-8")
        for cmd in (("lint",), ("read", "Test", "--raw"), ("search", "weather"), ("index",)):
            result = self.real(*cmd)
            self.assertEqual(result.returncode, 0 if cmd == ("index",) else 1)
            self.assertIn(b"Ideas/Test.md", result.stdout+result.stderr)
            self.assertNotIn(value.encode(), result.stdout+result.stderr)

    def test_file_symlinks_and_fifos(self):
        victim = Path(self.tmp) / "outside"
        victim.write_text(page(), encoding="utf-8")
        for path in (self.root / "Ideas/Other.md", self.root / store.INDEX, self.root / store.LOCK,
                     self.root / store.SCHEMA, Path(self.tmp) / "input"):
            original = path.read_bytes() if path.exists() else None
            path.unlink(missing_ok=True)
            for fifo in ((True, False) if hasattr(os, "mkfifo") else (False,)):
                if fifo:
                    os.mkfifo(path)
                else:
                    path.symlink_to(victim)
                source = path if path.name == "input" else victim
                self.assertEqual(self.real("save", "Test", "--new", "--file", str(source)).returncode, 1)
                path.unlink()
                self.assertEqual(victim.read_text(encoding="utf-8"), page())
            if original is not None:
                path.write_bytes(original)

    def test_folder_and_root_symlinks(self):
        other = Path(self.tmp) / "outside"
        folder = self.root / "Ideas"
        folder.rename(other)
        folder.symlink_to(other, target_is_directory=True)
        self.invoke("save", "Walk", "--new", "--stdin", text=page(), code=1)
        self.assertEqual(list(other.iterdir()), [])
        alias = Path(self.tmp) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.real("init", str(alias)).returncode, 1)

    def test_flock_timeout(self):
        with store.opened(self.root, write=True), mock.patch.object(store, "LOCK_TIMEOUT_S", .01):
            with self.assertRaises(VaultError):
                with store.opened(self.root, write=True):
                    self.fail("unexpected second writer")

    def test_save_rollback(self):
        before = self.files()
        with mock.patch("os.replace", side_effect=OSError("cannot publish index")):
            self.invoke("save", "Walk", "--new", "--stdin", text=page(), code=1)
        self.assertEqual(before, self.files())

    def test_editor_changes_survive_rollback_and_stale_base(self):
        base = self.add()["revision"]
        path = self.root / "Ideas/Quiet routes.md"
        manual = page(body=BODY+" Manual edit.")
        with store.opened(self.root, write=True) as vault:
            path.write_text(manual, encoding="utf-8")
            with self.assertRaises(VaultError):
                vault.save("Quiet routes", page(body=BODY+" Changed."), base)
        self.assertEqual(path.read_text(encoding="utf-8"), manual)
        base = self.invoke("read", "Quiet routes")["revision"]
        replace = os.replace

        def intervene(src, dst, **kw):
            if os.path.basename(dst) == store.INDEX:
                path.write_text(manual+" Further changes.", encoding="utf-8")
                raise OSError("index failure")
            return replace(src, dst, **kw)

        with mock.patch.object(os, "replace", side_effect=intervene):
            result = self.invoke("save", "Quiet routes", "--base", base, "--stdin", text=page(), code=1)
        self.assertIn("Rollback incomplete", result["message"])
        self.assertEqual(path.read_text(encoding="utf-8"), manual+" Further changes.")

    def test_invalid_existing_utf8_and_limits(self):
        corrupt = self.root / "Ideas/Other.md"
        corrupt.write_bytes(b"\xff")
        before = self.files()
        self.invoke("save", "New page", "--new", "--stdin", text=page(), code=1)
        self.assertEqual(before, self.files())
        corrupt.write_text(page(), encoding="utf-8")
        for field in ("MAX_NOTES", "MAX_TOTAL"):
            with mock.patch.object(store, field, 0):
                self.invoke("index", code=1)

    def test_two_writers_one_revision(self):
        base = self.add()["revision"]
        cmd = [sys.executable, "-B", "-m", "ah01", "--memory", "save", "Quiet routes", "--stdin", "--base", base]
        env = self.clean_env(AH01_ISOLATED="1", AH01_MEMORY_VAULT=self.vault)
        with contextlib.ExitStack() as stack:
            writers = [stack.enter_context(subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                           stderr=subprocess.PIPE, env=env)) for _ in range(2)]
            for i, writer in enumerate(writers):
                writer.stdin.write(page(body=BODY+str(i)).encode())
                writer.stdin.close()
            self.assertEqual(sorted(p.wait(timeout=10) for p in writers), [0, 3])
        self.assertEqual(self.invoke("status")["index"], "current")
