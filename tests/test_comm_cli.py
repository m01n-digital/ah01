"""The communication layer on the run journal: role locks, the input-field guard of --prompt, the fixed
task binding, --report, --ask, --answer, --ack, --correction, --verdict, --events, the journal-aware
watch and the handover snapshot.

Rex is never called: every test passes the FakeAdapter of test_core or uses the hook directly.
"""
import io
import json
import os
import unittest
import subprocess
import sys
import threading
import time
from unittest import mock

from tests.test_core import CoreCase, FakeAdapter, worker
from tests.test_hook import HookCase, context

from ah01 import cards, core, events, hook, i18n, protocol, runs


class JournalCase(CoreCase):
    """A real run whose bus is $BUS_DIR, a conductor adapter and two registered workers."""

    def setUp(self):
        super().setUp()
        os.environ["AH01_WATCH_INTERVAL"] = "0.05"
        os.environ["AH01_ASK_INTERVAL"] = "0.02"
        _, self.bus = self.make_run()
        os.environ["BUS_DIR"] = self.bus
        self.adapter = FakeAdapter(self.bus, [worker("builder"), worker("api-check")])
        now = time.time()
        core.registry_update(self.bus, lambda reg: reg.update({
            "block:builder": {"name": "builder", "block_id": "block:builder", "created_at": now - 20},
            "block:api-check": {"name": "api-check", "block_id": "block:api-check", "created_at": now - 10}}))

    def main(self, *argv, worker_name=None, stdin=None):
        """core.main with an optional worker role. Returns (exit code, stdout, stderr)."""
        env = {"AH01_WORKER": worker_name} if worker_name else {}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch("sys.stdout", out), mock.patch("sys.stderr", err), \
                mock.patch("sys.stdin", io.StringIO(stdin or "")):
            try:
                code = core.main(list(argv), "ah01", self.adapter)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def main_json(self, *argv, **kwargs):
        code, out, err = self.main(*argv, **kwargs)
        return code, (json.loads(out) if out.strip() else None), err

    def task(self, name, text="# Task\nROLE: builder\nREVIEW PROFILE: text\n", file=None):
        return self.write(os.path.join(self.bus, file or f"task-{name}.md"), text)

    def journal(self, kind=None):
        return events.read_events(self.bus, types=kind)

    def result_path(self, name):
        return os.path.join(self.bus, f"result-{name}.md")


class RoleLock(JournalCase):
    VERBS = (("--spawn", "x"), ("--close", "builder"), ("--successor",), ("--archive",),
             ("--correction", "stop"), ("--answer", "Q1", "yes"), ("--prompt", "builder", "go"))

    def test_every_conductor_verb_is_locked_for_a_worker(self):
        for argv in self.VERBS:
            with self.subTest(argv=argv):
                code, out, err = self.main(*argv, worker_name="builder")
                self.assertEqual(code, 2)
                self.assertIn(f"ah01 {argv[0]}", err)
                self.assertIn("builder", err)
                self.assertIn("Only the conductor", err)
        self.assertEqual((self.adapter.spawned, self.adapter.closed, self.adapter.prompts,
                          self.adapter.successors), ([], [], [], []))
        self.assertEqual(self.journal(), [])

    def test_german_message_and_helper(self):
        i18n.set_language("de")
        with self.assertRaises(core.UsageError) as caught:
            core.require_conductor_role("ah01 --spawn", {"AH01_WORKER": "api"})
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("Abgelehnt: ah01 --spawn ist für einen ah01-Worker (api) gesperrt", str(caught.exception))
        core.require_conductor_role("ah01 --spawn", {"AH01_WORKER": "  "})
        core.require_conductor_role("ah01 --spawn", {"AH01_CONDUCTOR": "1"})

    def test_help_stays_open_and_the_conductor_is_not_locked(self):
        code, out, _ = self.main("--spawn", "--help", worker_name="builder")
        self.assertEqual(code, 0)
        self.assertIn("--report", out)
        code, out, _ = self.main("--answer", "--help", worker_name="builder")
        self.assertEqual((code, out.startswith("Usage: ah01 --answer")), (0, True))
        code, _, err = self.main("--prompt", "builder", "go")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.adapter.prompts, [("block:builder", "go")])

    def test_worker_verbs_stay_open_for_a_worker(self):
        code, _, err = self.main("--events", "--json", worker_name="builder")
        self.assertEqual(code, 0, err)
        code, _, err = self.main("--ack", worker_name="builder")
        self.assertEqual(code, 0, err)


class NumberedWorkers(JournalCase):
    """--spawn refuses a number as the name of a new worker. A worker that already runs as `1` stays usable."""

    def setUp(self):
        super().setUp()
        self.adapter.workers = [worker("1", status="idle")]
        self.adapter.tails["block:1"] = ["still here"]
        core.registry_update(self.bus, lambda reg: reg.update({
            "block:1": {"name": "1", "block_id": "block:1", "created_at": time.time() - 20}}))

    def test_a_running_worker_with_a_number_stays_usable(self):
        self.task("1")
        code, out, err = self.main("--list")
        self.assertEqual((code, json.loads(out)["result"]["agents"][0]["name"]), (0, "1"), err)
        code, out, err = self.main("--read", "1")
        self.assertEqual((code, out.strip()), (0, "still here"), err)
        code, _, err = self.main("--prompt", "1", "go on")
        self.assertEqual((code, self.adapter.prompts), (0, [("block:1", "go on")]), err)
        code, _, err = self.main("--send-key", "1", "esc")
        self.assertEqual((code, len(self.adapter.keys)), (0, 1), err)
        code, _, err = self.main("--ack", "--name", "1", worker_name="1")
        self.assertEqual(code, 0, err)
        code, _, err = self.main("--report", "--name", "1", "--status", "done", "--summary", "Finished", worker_name="1")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.isfile(self.result_path("1")))
        self.adapter.workers[0]["agent_status"] = "blocked"
        code, out, err = self.main("--watch", "1", "--timeout", "5")
        self.assertEqual(code, 0, err)
        self.assertIn('"name": "1"', out)
        code, out, err = self.main("--close", "1")
        self.assertEqual((code, json.loads(out)["closed"]), (0, ["block:1"]), err)

    def test_a_second_worker_with_a_number_is_refused(self):
        code, out, err = self.main("--spawn", "2", "--kind", "claude")
        self.assertEqual((code, out, self.adapter.spawned), (2, "", []))
        self.assertIn("is just a number", err)


class PromptGuard(JournalCase):
    def busy(self):
        from ah01.host_rex import ComposerBusyError
        return ComposerBusyError("block:builder", "half typed")

    def test_busy_composer_sends_nothing_and_keeps_last_prompt_at(self):
        self.adapter.busy = self.busy()
        code, out, err = self.main_json("--prompt", "builder", "next step")
        self.assertEqual(code, 3)
        self.assertEqual(out, {"ok": False, "sent": 0, "reason": "composer_busy", "block_id": "block:builder",
                               "pending_input": "half typed"})
        self.assertIn("--force", err)
        self.assertEqual(self.adapter.prompts, [])
        self.assertNotIn("last_prompt_at", core.registry_load(self.bus)["block:builder"])

    def test_force_sends_anyway(self):
        self.adapter.busy = self.busy()
        code, out, _ = self.main_json("--prompt", "--force", "builder", "next step")
        self.assertEqual((code, out["ok"]), (0, True))
        self.assertEqual((self.adapter.prompts, self.adapter.forced), ([("block:builder", "next step")], [True]))
        self.assertIn("last_prompt_at", core.registry_load(self.bus)["block:builder"])

    def test_other_host_errors_still_fail(self):
        self.adapter.busy = core.HostError("rex down")
        code, _, err = self.main("--prompt", "builder", "x")
        self.assertEqual(code, 1)
        self.assertIn("rex down", err)

    def test_prompt_naming_a_task_file_rebinds_the_worker(self):
        self.task("builder")
        second = self.task("builder", file="task-builder-2.md")
        self.assertEqual(self.main("--prompt", "builder", f"▶ Work on {second}")[0], 0)
        binding = cards.task_binding(self.bus, "builder")
        self.assertEqual((binding["task"], binding["task_file"]), ("builder@1", "task-builder-2.md"))
        # The same file again is no new version.
        self.assertEqual(self.main("--prompt", "builder", "▶ Work on $BUS_DIR/task-builder-2.md")[0], 0)
        self.assertEqual(len(self.journal("task")), 1)
        entry = core.registry_load(self.bus)["block:builder"]
        self.assertEqual((entry["task_file"], entry["task_id"], entry["task_rev"]), ("task-builder-2.md", "builder", 1))
        # A path outside the bus never binds.
        outside = self.write(os.path.join(self.tmp, "task-builder-9.md"), "x")
        self.assertEqual(core.task_file_in_text(self.bus, f"do {outside}", "builder"), "")

    def test_prompt_naming_another_workers_task_binds_nothing(self):
        builder = self.task("builder")
        own = self.task("api-check")
        self.task("builder", file="task-builder-check.md")
        text = f"▶ Review {builder} against the brief, your task: {own}"
        self.assertEqual(core.task_file_in_text(self.bus, text, "api-check"), "task-api-check.md")
        self.assertEqual(core.task_file_in_text(self.bus, f"▶ Check {builder}", "api-check"), "")
        self.assertEqual(core.task_file_in_text(self.bus, "see task-builder-check.md", "builder"), "")
        self.assertEqual(self.main("--prompt", "api-check", f"▶ Check {builder}")[0], 0)
        self.assertEqual(self.journal("task"), [])


class SpawnAndClose(JournalCase):
    def setUp(self):
        super().setUp()
        self.fake_bin("claude")

    def test_spawn_binds_the_task_and_writes_spawn_and_task_events(self):
        task = self.task("new", "# T\nROLE: builder\nREVIEW PROFILE: code\n")
        self.adapter.workers = []
        code, out, err = self.main_json("--spawn", "new", "--kind", "claude", "--prompt", f"▶ Work on {task}")
        self.assertEqual(code, 0, err)
        self.assertEqual(out["result"]["worker"]["task"], "new@1")
        spawn, bound = self.journal()
        self.assertEqual((spawn["type"], spawn["target"], spawn["data"]["agent"]), ("spawn", "new", "claude"))
        self.assertEqual((bound["type"], bound["task"], bound["data"]["task_file"], bound["data"]["profile"]),
                         ("task", "new@1", "task-new.md", "code"))
        entry = core.registry_load(self.bus)["block:new"]
        self.assertEqual((entry["task_file"], entry["task_id"], entry["task_rev"]), ("task-new.md", "new", 1))
        self.assertEqual([e["task"] for e in events.pending_acks(self.bus)], ["new@1"])

    def test_spawn_without_task_and_dry_run(self):
        self.adapter.workers = []
        self.assertEqual(self.main("--spawn", "solo-worker", "--kind", "claude")[0], 0)
        self.assertEqual([e["type"] for e in self.journal()], ["spawn"])
        os.environ["AH01_DRY_RUN"] = "1"
        self.task("dry")
        self.assertEqual(self.main("--spawn", "dry", "--kind", "claude", "--prompt", "▶ task-dry.md")[0], 0)
        self.assertEqual(len(self.journal()), 1, "a dry run writes no event")

    def test_close_writes_close_and_retires_the_binding(self):
        self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        code, out, err = self.main_json("--close", "builder")
        self.assertEqual(code, 0, err)
        close = self.journal("close")[0]
        self.assertEqual((close["target"], close["data"]["block_id"]), ("builder", "block:builder"))
        self.assertIsNone(cards.task_binding(self.bus, "builder"))
        self.assertNotIn("builder", events.handover_snapshot(self.bus)["active_bindings"])


class Binding(JournalCase):
    def test_bound_file_wins_in_hook_card_and_initial_card(self):
        self.task("builder")
        fix = self.task("builder", file="task-builder-fix-r1.md")
        newer = self.task("builder", file="task-builder-zz.md")
        os.utime(fix, (time.time() - 100, time.time() - 100))
        self.assertEqual(cards.active_task_file(self.bus, "builder"), newer)
        core.bind_task(self.bus, "builder", "task-builder-fix-r1.md", "test")
        self.assertEqual(cards.bound_task_file(self.bus, "builder"), "task-builder-fix-r1.md")
        card = cards.initial_card("worker", "builder", self.bus)
        self.assertIn("task-builder-fix-r1.md", card.splitlines()[0])

    def test_registry_fallback_without_journal(self):
        self.task("builder")
        core.registry_update(self.bus, lambda reg: reg["block:builder"].update(
            task_file="task-builder.md", task_id="builder", task_rev=3))
        self.assertEqual(cards.task_binding(self.bus, "builder"),
                         {"task": "builder@3", "task_file": "task-builder.md", "rev": 3})
        self.assertIsNone(cards.task_binding(self.bus, "nobody"))

    def test_report_version_decides_delivery(self):
        task = self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("builder", file="task-builder-fix-r1.md")
        core.bind_task(self.bus, "builder", "task-builder-fix-r1.md", "test")   # builder@2
        self.write(self.result_path("builder"), protocol.format_report("done", task="builder@1", summary="x"))
        os.utime(task, (time.time() - 500, time.time() - 500))
        info = core.result_info(self.bus, "builder")
        self.assertEqual((info["has_header"], info["task"]), (True, "builder@1"))
        self.assertFalse(core.result_delivered(self.bus, "builder", info), "an older revision never closes @2")
        path = self.write(self.result_path("builder"), protocol.format_report("done", task="builder@2", summary="x"))
        os.utime(path, (time.time() - 900, time.time() - 900))   # older than the fix task file
        self.assertTrue(core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder")))

    def test_report_without_head_keeps_the_mtime_rule(self):
        task = self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        path = self.write(self.result_path("builder"), "STATUS: DONE\n\nall good\n")
        os.utime(path, (time.time() - 60, time.time() - 60))
        info = core.result_info(self.bus, "builder")
        self.assertNotIn("has_header", info)
        self.assertFalse(core.result_delivered(self.bus, "builder", info))
        os.utime(task, (time.time() - 600, time.time() - 600))
        self.assertTrue(core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder")))


class HookBinding(HookCase):
    def test_worker_hook_card_names_the_bound_file(self):
        self.worker("api", task="# Base\nROLE: builder\n")
        self.write(os.path.join(self.bus, "task-api-zz.md"), "# Newer\nROLE: builder\n")
        bound = self.write(os.path.join(self.bus, "task-api-fix-r1.md"), "# Fix\nROLE: builder\n")
        os.utime(bound, (time.time() - 100, time.time() - 100))
        events.append_event(self.bus, "task", actor="conductor", target="api", task="api@2",
                            data={"task_file": "task-api-fix-r1.md"})
        out = hook.run_client(self.prompt(), "claude")
        self.assertIn(f"Task: {bound}", context(out))


class Report(JournalCase):
    def test_report_writes_head_and_event(self):
        self.task("builder", "# T\nROLE: builder\nREVIEW PROFILE: code\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        code, out, err = self.main_json(
            "--report", "--summary", "Cart done", "--file", "src/cart.py", "--check", "pytest -q::0::12 passed",
            "--gap", "no live run", "--assumption", "EUR only", "--body", "Details here", "--json",
            worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertEqual((out["status"], out["task"], out["first_line"]), ("done", "builder@1", "STATUS: DONE"))
        parsed = protocol.read_report(self.result_path("builder"))
        self.assertEqual(protocol.validate_report_header(parsed, profile="code", strict=True), [])
        header = parsed["header"]
        self.assertEqual((header["task"], header["summary"], header["files"], header["gaps"], header["assumptions"]),
                         ("builder@1", "Cart done", ["src/cart.py"], ["no live run"], ["EUR only"]))
        self.assertEqual(header["checks"], [{"cmd": "pytest -q", "exit": 0, "note": "12 passed"}])
        self.assertEqual(parsed["body"], "Details here\n")
        report, = self.journal("report")
        self.assertEqual((report["actor"], report["task"], report["data"]["status"], report["data"]["checks"]),
                         ("builder", "builder@1", "done", 1))

    LONG_BODY = "# Findings\n\n" + "".join("- finding %d with details\n" % n for n in range(800))

    def report_text(self, name="builder"):
        with open(self.result_path(name), encoding="utf-8") as handle:
            return handle.read()

    def test_report_without_body_option_keeps_the_existing_text(self):
        head = protocol.format_report("done", task="", summary="old summary", gaps=["old gap"], body="")
        cases = {
            "status line, no head": "STATUS: DONE\n" + self.LONG_BODY,
            "status line and head": head + self.LONG_BODY,
            "plain text": self.LONG_BODY,
            "german marker": "STATUS: FERTIG\n---\nsummary: \"alt\"\n---\n" + self.LONG_BODY,
        }
        for label, existing in cases.items():
            with self.subTest(label):
                self.write(self.result_path("builder"), existing)
                code, out, err = self.main_json("--report", "--status", "done", "--summary", "New summary", "--json",
                                                worker_name="builder")
                self.assertEqual(code, 0, err)
                self.assertIs(out["preserved_body"], True)
                text = self.report_text()
                parsed = protocol.parse_report(text)
                self.assertEqual(parsed["body"], self.LONG_BODY)
                self.assertEqual(parsed["header"]["summary"], "New summary")
                self.assertEqual(parsed["header"]["gaps"], [], "the old head is replaced, not kept")
                self.assertEqual(text.count("STATUS:"), 1, "no second status line")
                self.assertEqual(text.count("\n---\n"), 2, "exactly one head block")
                self.assertTrue(text.startswith("STATUS: DONE\n---\n"))

    def test_report_without_body_option_text_output_names_the_kept_text(self):
        self.write(self.result_path("builder"), "STATUS: DONE\n\nhand written\n")
        code, out, err = self.main("--report", "--summary", "x", worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertIn("existing report text was kept", out)
        self.assertEqual(protocol.parse_report(self.report_text())["body"], "\nhand written\n")

    def test_explicit_body_still_replaces_the_text(self):
        for argv, body in ((("--body", "Neu"), "Neu\n"), (("--body", ""), "")):
            with self.subTest(argv=argv):
                self.write(self.result_path("builder"), "STATUS: DONE\n" + self.LONG_BODY)
                code, out, err = self.main_json("--report", "--summary", "x", *argv, "--json", worker_name="builder")
                self.assertEqual(code, 0, err)
                self.assertNotIn("preserved_body", out)
                self.assertEqual(protocol.parse_report(self.report_text())["body"], body)
        body_file = self.write(os.path.join(self.tmp, "body.md"), "From file\n")
        self.write(self.result_path("builder"), "STATUS: DONE\n" + self.LONG_BODY)
        self.assertEqual(self.main("--report", "--summary", "x", "--body-file", body_file, worker_name="builder")[0], 0)
        self.assertEqual(protocol.parse_report(self.report_text())["body"], "From file\n")

    def test_report_without_existing_file_or_with_empty_body_writes_no_body(self):
        code, out, err = self.main_json("--report", "--summary", "x", "--json", worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertNotIn("preserved_body", out)
        self.assertEqual(protocol.parse_report(self.report_text())["body"], "")
        code, out, err = self.main_json("--report", "--summary", "again", "--json", worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertNotIn("preserved_body", out, "an empty body is nothing to keep")
        self.assertEqual(self.report_text().count("STATUS:"), 1)

    def test_report_never_follows_a_symlinked_result_file(self):
        target = self.write(os.path.join(self.tmp, "outside.md"), "STATUS: DONE\n\nsecret plan outside the run\n")
        os.symlink(target, self.result_path("builder"))
        code, out, err = self.main_json("--report", "--summary", "x", "--json", worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertNotIn("preserved_body", out)
        self.assertFalse(os.path.islink(self.result_path("builder")))
        self.assertNotIn("outside the run", self.report_text())
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "STATUS: DONE\n\nsecret plan outside the run\n")

    def test_report_with_unclosed_head_or_secret_in_kept_text_writes_nothing(self):
        for existing, needle in (("STATUS: DONE\n---\nsummary: \"x\"\nbody without end\n", "closing ---"),
                                 ("STATUS: DONE\n\ntoken ghp_" + "a" * 36 + "\n", "secret")):
            with self.subTest(needle=needle):
                self.write(self.result_path("builder"), existing)
                code, _, err = self.main("--report", "--summary", "x", worker_name="builder")
                self.assertEqual(code, 2, err)
                self.assertIn(needle, err.lower() if needle == "secret" else err)
                self.assertEqual(self.report_text(), existing)
        self.assertEqual(self.journal(), [])

    def test_report_without_body_option_keeps_an_inline_question(self):
        for existing, question in (("RÜCKFRAGE: Welche Variante soll ich nehmen?\n",
                                    "Welche Variante soll ich nehmen?"),
                                   ("QUESTION: Which tax rate?", "Which tax rate?"),
                                   ("**RÜCKFRAGE:** Port 80 oder 443?\nDetails darunter\n",
                                    "Port 80 oder 443?\nDetails darunter")):
            with self.subTest(existing=existing):
                self.write(self.result_path("builder"), existing)
                code, out, err = self.main_json("--report", "--status", "question", "--summary", "Aktueller Stand",
                                                "--json", worker_name="builder")
                self.assertEqual(code, 0, err)
                self.assertIs(out["preserved_body"], True)
                parsed = protocol.parse_report(self.report_text())
                self.assertEqual(parsed["status_key"], "question")
                self.assertEqual(parsed["body"].strip(), question)
                code, out, err = self.main_json("--report", "--status", "question", "--summary", "Noch offen",
                                                "--json", worker_name="builder")
                self.assertEqual(code, 0, err)
                self.assertEqual(protocol.parse_report(self.report_text())["body"].strip(), question,
                                 "a second update neither loses nor doubles the question")

    def test_report_keeps_leading_markdown_characters_of_an_inline_question(self):
        for existing, question in (("QUESTION: _redirects or redirects?", "_redirects or redirects?"),
                                   ("RÜCKFRAGE: *.log löschen oder nur debug.log?",
                                    "*.log löschen oder nur debug.log?"),
                                   ("RÜCKFRAGE: __init__.py übernehmen?", "__init__.py übernehmen?"),
                                   ("**RÜCKFRAGE:** *.log löschen oder nur debug.log?",
                                    "*.log löschen oder nur debug.log?"),
                                   ("**RÜCKFRAGE**: *.log löschen oder nur debug.log?",
                                    "*.log löschen oder nur debug.log?"),
                                   ("**RÜCKFRAGE:**", ""), ("RÜCKFRAGE:", ""), ("QUESTION:", ""),
                                   ("Question about tax", "Question about tax")):
            with self.subTest(existing=existing):
                self.write(self.result_path("builder"), existing + "\n")
                for summary in ("Aktueller Stand", "Noch offen"):
                    code, _, err = self.main_json("--report", "--status", "question", "--summary", summary,
                                                  "--json", worker_name="builder")
                    self.assertEqual(code, 0, err)
                    self.assertEqual(protocol.parse_report(self.report_text())["body"].strip(), question)

    def test_report_with_markdown_rules_after_the_status_loses_no_text(self):
        rest = "---\n## Ergebnis\nDie drei Tests sind fehlgeschlagen.\n\n---\n## Belege\nTestprotokoll\n"
        self.write(self.result_path("builder"), "STATUS: FERTIG\n" + rest)
        code, out, err = self.main_json("--report", "--status", "done", "--summary", "Neu", "--json",
                                        worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertIs(out["preserved_body"], True)
        parsed = protocol.parse_report(self.report_text())
        self.assertEqual((parsed["errors"], parsed["header"]["summary"], parsed["body"]), ([], "Neu", rest))
        code, out, err = self.main_json("--report", "--summary", "Wieder neu", "--json", worker_name="builder")
        self.assertEqual(code, 0, err)
        self.assertEqual(protocol.parse_report(self.report_text())["body"], rest, "stable over further updates")

    def test_report_with_a_broken_head_writes_nothing(self):
        for existing in ("STATUS: DONE\n---\nsummary: \"x\"\n## Ergebnis\n---\nbody\n",
                         "STATUS: DONE\n---\nsummary: \"x\"\nsummary: \"y\"\n---\nbody\n",
                         "STATUS: FERTIG\n---\nKern: \"x\"\nchecks: [nope\n---\nbody\n"):
            with self.subTest(existing=existing):
                self.write(self.result_path("builder"), existing)
                code, _, err = self.main("--report", "--summary", "x", worker_name="builder")
                self.assertEqual(code, 2, err)
                self.assertIn("not valid", err)
                self.assertEqual(self.report_text(), existing)
        self.assertEqual(self.journal(), [])

    def test_german_marker_and_body_sources(self):
        os.environ["AH01_LANG"] = "de"
        body = self.write(os.path.join(self.tmp, "body.md"), "Aus Datei\n")
        self.assertEqual(self.main("--report", "--summary", "Fertig", "--body-file", body, worker_name="builder")[0], 0)
        with open(self.result_path("builder"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("STATUS: FERTIG\n---\n"))
        self.assertTrue(text.endswith("---\nAus Datei\n"))
        self.assertEqual(self.main("--report", "--status", "question", "--summary", "Port?", "--stdin",
                                   worker_name="builder", stdin="Welcher Port?")[0], 0)
        self.assertEqual(protocol.read_report(self.result_path("builder"))["status_key"], "question")
        code, _, err = self.main("--report", "--summary", "x", "--body", "a", "--stdin", worker_name="builder")
        self.assertEqual(code, 2)

    def test_invalid_reports_leave_the_file_untouched(self):
        self.task("builder", "# T\nROLE: builder\nREVIEW PROFILE: code\n")
        old = self.write(self.result_path("builder"), "STATUS: DONE\n\nold\n")
        cases = (
            ("--summary", "x"),                                              # code profile without checks
            ("--check", "make::0",),                                         # no summary
            ("--summary", "x", "--check", "make::0", "--status", "bogus"),
            ("--summary", "x", "--check", "make::0", "--task", "bad task!"),
            ("--summary", "x", "--check", "make::0", "--body", "token ghp_" + "a" * 36),
        )
        for argv in cases:
            with self.subTest(argv=argv):
                code, _, err = self.main("--report", *argv, worker_name="builder")
                self.assertEqual(code, 2, err)
                with open(old, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), "STATUS: DONE\n\nold\n")
        self.assertEqual(self.journal(), [])
        self.assertIn("secret", self.main("--report", *cases[-1], worker_name="builder")[2].lower())

    def test_profile_question_needs_no_check_and_name_is_required(self):
        code, _, err = self.main("--report", "--summary", "x", "--profile", "code", "--status", "question",
                                 worker_name="builder")
        self.assertEqual(code, 0, err)
        code, _, err = self.main("--report", "--summary", "x")
        self.assertEqual(code, 2)
        self.assertIn("--name", err)

    def test_dry_run_writes_nothing(self):
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, _ = self.main_json("--report", "--summary", "x", "--json", worker_name="builder")
        self.assertEqual((code, out["dry_run"]), (0, True))
        self.assertFalse(os.path.exists(self.result_path("builder")))
        self.assertFalse(os.path.exists(events.events_path(self.bus)))

    def test_check_parsing(self):
        self.assertEqual(core.parse_check("a::b::1::ok"), {"cmd": "a::b", "exit": 1, "note": "ok"})
        self.assertEqual(core.parse_check("make::2"), {"cmd": "make", "exit": 2, "note": ""})
        self.assertEqual(core.parse_check("make"), {"cmd": "make", "exit": None, "note": ""})
        self.assertEqual(core.parse_check("rg a::b"), {"cmd": "rg a::b", "exit": None, "note": ""})
        self.assertEqual(core.parse_check("make::-::skipped"), {"cmd": "make", "exit": None, "note": "skipped"})

    def test_archived_run_and_solo_refuse(self):
        runs.update_manifest(self.bus, status="archived")
        code, _, err = self.main("--report", "--summary", "x", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("archived", err)
        runs.update_manifest(self.bus, status="active", mode="solo")
        code, _, err = self.main("--ask", "q", "--no-wait", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("Solo", err)


class AskAnswer(JournalCase):
    def test_no_wait_records_and_returns_pending(self):
        code, out, err = self.main_json("--ask", "Which", "port?", "--option", "8080", "--option", "9090",
                                        "--no-wait", "--json", worker_name="builder")
        self.assertEqual(code, 3)
        self.assertEqual((out["state"], out["id"], out["options"]), ("pending", "Q1", ["8080", "9090"]))
        self.assertIn("--answer Q1", err)
        ask, = events.open_questions(self.bus)
        self.assertEqual((ask["actor"], ask["target"], ask["data"]["question"]), ("builder", "conductor", "Which port?"))

    def test_waiting_ask_wakes_up_on_the_answer(self):
        def answer_later():
            for _ in range(200):
                if events.open_questions(self.bus):
                    break
                time.sleep(0.01)
            # The conductor's side, written directly: both threads share sys.stdout.
            events.append_event(self.bus, "answer", actor="conductor", target="builder", event_id="Q1",
                                data={"answer": "Use 8080"})

        helper = threading.Thread(target=answer_later)
        helper.start()
        code, out, _ = self.main_json("--ask", "Which port?", "--timeout", "10", "--json", worker_name="builder")
        helper.join()
        self.assertEqual(code, 0)
        self.assertEqual((out["state"], out["id"], out["answer"], out["by"]), ("answered", "Q1", "Use 8080", "conductor"))
        self.assertEqual(events.open_questions(self.bus), [])

    def test_timeout_and_plain_answer_output(self):
        start = time.monotonic()
        code, out, _ = self.main_json("--ask", "Still there?", "--timeout", "0.2", "--json", worker_name="builder")
        self.assertEqual((code, out["state"]), (3, "pending"))
        self.assertLess(time.monotonic() - start, 5)
        events.append_event(self.bus, "answer", actor="conductor", target="builder", event_id="Q1",
                            data={"answer": "yes"})
        code, out, _ = self.main("--ask", "Again?", "--timeout", "0", worker_name="builder")
        self.assertEqual((code, out.strip()), (3, "Question Q2 is recorded and still open."))

    def test_answer_errors(self):
        self.assertEqual(self.main("--answer", "Q9", "x")[0], 2)
        self.assertEqual(self.main("--answer", "nope", "x")[0], 2)
        self.assertEqual(self.main("--answer", "Q1")[0], 2)
        self.main("--ask", "q", "--no-wait", worker_name="builder")
        self.assertEqual(self.main("--answer", "Q1", "a")[0], 0)
        code, _, err = self.main("--answer", "Q1", "again")
        self.assertEqual(code, 2)
        self.assertIn("already answered", err)
        self.assertEqual(self.main("--answer", "Q1", "x", worker_name="builder")[0], 2)

    def test_conductor_may_ask_the_user_and_bad_options(self):
        code, out, _ = self.main_json("--ask", "Ship?", "--to", "user", "--no-wait", "--json")
        self.assertEqual((code, out["to"]), (3, "user"))
        self.assertEqual(events.open_questions(self.bus)[0]["actor"], "conductor")
        for argv in (("--ask",), ("--ask", "q", "--to", "boss"), ("--ask", "q", "--timeout", "-1"),
                     ("--ask", "q", "--bogus")):
            self.assertEqual(self.main(*argv, worker_name="builder")[0], 2, argv)


class Ack(JournalCase):
    def setUp(self):
        super().setUp()
        self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        events.append_event(self.bus, "correction", actor="conductor", target="builder", data={"text": "use EUR"})

    def test_ack_without_reference_takes_the_latest_open(self):
        code, out, _ = self.main_json("--ack", "--note", "got it", "--json", worker_name="builder")
        self.assertEqual((code, out["acked"], out["kind"]), (0, "C1", "correction"))
        code, out, _ = self.main_json("--ack", "--json", worker_name="builder")
        self.assertEqual((code, out["acked"], out["kind"]), (0, "builder@1", "task"))
        self.assertEqual(events.pending_acks(self.bus), [])
        code, out, _ = self.main_json("--ack", "--json", worker_name="builder")
        self.assertEqual((code, out["acked"]), (0, None))

    def test_explicit_references(self):
        self.assertEqual(self.main("--ack", "builder@1", worker_name="builder")[0], 0)
        self.assertEqual(self.main("--ack", "C1", worker_name="builder")[0], 0)
        self.assertEqual(events.pending_acks(self.bus), [])
        for ref in ("C7", "builder@5", "other", "bad ref!"):
            self.assertEqual(self.main("--ack", ref, worker_name="builder")[0], 2, ref)
        self.assertEqual(self.main("--ack", "C1", worker_name="api-check")[0], 2, "not open for another worker")

    def test_task_name_without_revision(self):
        self.assertEqual(self.main("--ack", "builder", worker_name="builder")[0], 0)
        ack = self.journal("ack")[-1]
        self.assertEqual((ack["actor"], ack["task"], ack["id"]), ("builder", "builder@1", ""))


class Correction(JournalCase):
    def test_default_targets_are_the_workers_of_the_run(self):
        code, out, _ = self.main_json("--correction", "Use EUR", "--json")
        self.assertEqual(code, 0)
        self.assertEqual([(c["target"], c["id"]) for c in out["corrections"]], [("builder", "C1"), ("api-check", "C2")])
        self.assertEqual([c["delivered"] for c in out["corrections"]], [True, True])
        self.assertEqual([block for block, _ in self.adapter.prompts], ["block:builder", "block:api-check"])
        self.assertEqual(self.adapter.forced, [False, False])
        self.assertEqual({e["data"]["text"] for e in self.journal("correction")}, {"Use EUR"})

    def test_positional_worker_and_explicit_targets(self):
        code, out, err = self.main("--correction", "builder", "Use", "EUR")
        self.assertEqual((code, out.strip(), err), (0, "Correction C1 delivered to builder.", ""))
        block, prompt = self.adapter.prompts[0]
        self.assertEqual(block, "block:builder")
        self.assertIn("C1: Use EUR", prompt)
        i18n.set_language("de")
        code, out, err = self.main("--correction", "builder", "Use EUR", "--targets", "api-check")
        self.assertEqual((code, out.strip(), err), (0, "Korrektur C2 an api-check zugestellt.", ""))
        self.assertEqual([(e["target"], e["data"]["text"]) for e in self.journal("correction")],
                         [("builder", "Use EUR"), ("api-check", "builder Use EUR")])

    def test_first_of_several_arguments_must_be_a_running_worker(self):
        phrases = {"en": ("not a running worker", "nothing was recorded or sent", "in quotes as one argument"),
                   "de": ("kein laufender Worker", "nichts protokolliert oder zugestellt", "in Anführungszeichen")}
        for lang, parts in phrases.items():
            i18n.set_language(lang)
            for args in (("biulder", "Use EUR"), ("Use", "EUR"), ("biulder", "Use EUR", "--no-deliver"),
                         ("biulder", "Use EUR", "--dry-run"), ("biulder", "Use EUR", "--json")):
                with self.subTest(lang=lang, args=args):
                    code, out, err = self.main("--correction", *args)
                    self.assertEqual((code, out), (2, ""))
                    for part in (args[0], "builder, api-check", *parts):
                        self.assertIn(part, err)
        self.assertEqual(self.journal("correction"), [])
        self.assertEqual(self.adapter.prompts, [])

    def test_worker_name_without_text_is_refused(self):
        for lang, parts in {"en": ("text for builder is missing", "nothing was recorded or sent"),
                            "de": ("Text für builder fehlt", "nichts protokolliert oder zugestellt")}.items():
            i18n.set_language(lang)
            for args in (("builder",), (" builder ",), ("builder", "--no-deliver"), ("builder", "--dry-run"),
                         ("builder", "--json")):
                with self.subTest(lang=lang, args=args):
                    code, out, err = self.main("--correction", *args)
                    self.assertEqual((code, out), (2, ""))
                    for part in parts:
                        self.assertIn(part, err)
        self.assertEqual(self.journal("correction"), [])
        self.assertEqual(self.adapter.prompts, [])
        self.assertEqual(self.main("--correction", "builder", "--targets", "api-check")[0], 0, "plain text here")

    def test_closed_worker_does_not_turn_into_text_for_the_others(self):
        core.registry_update(self.bus, lambda reg: [reg.pop(k) for k, e in list(reg.items()) if e["name"] == "builder"])
        code, _, err = self.main("--correction", "builder", "Use EUR")
        self.assertEqual(code, 2)
        self.assertIn("Running workers: api-check.", err)
        self.assertEqual(self.journal("correction"), [])
        self.assertEqual(self.adapter.prompts, [])

    def test_record_only(self):
        code, out, err = self.main_json("--correction", "builder", "x", "--no-deliver", "--json")
        self.assertEqual(code, 0, err)
        item, = out["corrections"]
        self.assertIs(item["delivered"], False)
        for lang, phrase in (("en", "recorded only, not delivered"), ("de", "nur protokolliert, nicht zugestellt")):
            i18n.set_language(lang)
            code, out, err = self.main("--correction", "builder", "x", "--no-deliver")
            self.assertEqual((code, err), (0, ""))
            self.assertIn(phrase, out)
        self.assertEqual(len(self.journal("correction")), 3)
        self.assertEqual(self.adapter.prompts, [])

    def test_invalid_or_empty_input_has_no_effect(self):
        for args in (("builder", ""), ("x", "--deliver", "--no-deliver"), ("x", "--targets", "")):
            self.assertEqual(self.main("--correction", *args)[0], 2, args)
        self.assertEqual(self.journal(), [])
        self.assertEqual(self.adapter.prompts, [])

    def test_dry_run_shows_targets_and_delivery_plan(self):
        for args in ((), ("--no-deliver",)):
            code, out, err = self.main_json("--correction", "builder", "x", "--dry-run", "--json", *args)
            self.assertEqual(code, 0, err)
            self.assertEqual((out["dry_run"], out["targets"], out["would_deliver"]), (True, ["builder"], not args))
        self.assertEqual(self.journal(), [])
        self.assertEqual(self.adapter.prompts, [])

    def test_deliver_uses_the_input_field_guard(self):
        code, out, _ = self.main_json("--correction", "Stop the refactor", "--targets", "builder", "--deliver", "--json")
        self.assertEqual(code, 0)
        item, = out["corrections"]
        self.assertEqual((item["delivered"], item["block_id"]), (True, "block:builder"))
        block, text = self.adapter.prompts[0]
        self.assertEqual(block, "block:builder")
        self.assertIn("C1", text)
        self.assertIn("--ack C1", text)
        self.assertEqual(self.adapter.forced, [False])

    def test_busy_pane_keeps_the_record(self):
        from ah01.host_rex import ComposerBusyError
        self.adapter.busy = ComposerBusyError("block:builder", "typing")
        code, out, err = self.main_json("--correction", "builder", "Check tax", "--json")
        self.assertEqual(code, 3)
        self.assertFalse(out["ok"])
        self.assertIs(out["corrections"][0]["delivered"], False)
        self.assertEqual((out["corrections"][0]["reason"], out["corrections"][0]["pending_input"]),
                         ("composer_busy", "typing"))
        self.assertEqual(len(self.journal("correction")), 1)
        self.assertIn("not delivered", err)
        self.assertIn("journal", err)
        code, _, err = self.main("--report", "--summary", "Done", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("C1: Check tax", err)
        self.assertFalse(os.path.exists(self.result_path("builder")))
        self.assertEqual(self.journal("report"), [])
        self.assertEqual(self.main("--ack", "C1", worker_name="builder")[0], 0)
        self.assertEqual(self.main("--report", "--summary", "Done", worker_name="builder")[0], 0)

    def test_partial_delivery(self):
        i18n.set_language("de")
        code, out, err = self.main_json("--correction", "x", "--targets", "missing,builder", "--json")
        self.assertEqual(code, 3)
        self.assertEqual([c["delivered"] for c in out["corrections"]], [False, True])
        for part in ("C1", "Journal", "nicht zugestellt", "missing", "no_block"):
            self.assertIn(part, err)

    def test_unavailable_host_after_recording(self):
        with mock.patch.object(self.adapter, "context", side_effect=core.HostError("Offline")):
            code, out, err = self.main_json("--correction", "Use EUR", "--json")
        self.assertEqual(code, 3)
        self.assertEqual([c["delivered"] for c in out["corrections"]], [False, False])
        self.assertEqual([e["id"] for e in self.journal("correction")], ["C1", "C2"])
        for part in ("C1", "C2", "Offline", "not delivered"):
            self.assertIn(part, err)

    def test_errors(self):
        core.registry_update(self.bus, lambda reg: reg.clear())
        self.assertEqual(self.main("--correction", "x")[0], 2)
        self.assertEqual(self.main("--correction", "x", "--targets", "a b")[0], 2)
        self.assertEqual(self.main("--correction")[0], 2)
        self.assertEqual(self.main("--correction", "x", "--targets", "a", worker_name="a")[0], 2)


class CorrectionReport(JournalCase):
    def test_cli_record_only_still_requires_ack(self):
        env = {"BUS_DIR": self.bus, "AH01_ISOLATED": "1"}
        result = self.cli("--correction", "builder", "Use EUR", "--no-deliver", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("recorded only, not delivered", result.stdout)
        env["AH01_WORKER"] = "builder"
        report = ("--report", "--status", "done", "--summary", "Updated")
        refused = self.cli(*report, env=env)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("C1: Use EUR", refused.stderr)
        self.assertFalse(os.path.exists(self.result_path("builder")))
        self.assertEqual(self.journal("report"), [])
        self.assertEqual(self.cli("--ack", "C1", env=env).returncode, 0)
        self.assertEqual(self.cli(*report, env=env).returncode, 0)
        self.assertEqual(protocol.read_report(self.result_path("builder"))["status_key"], "done")
        self.assertEqual([e["type"] for e in self.journal()], ["correction", "ack", "report"])

    def test_every_final_status_lists_all_open_corrections_without_replacing_report(self):
        long_text = "read this " * 60 + "to the end"
        for text in ("First", "Second", long_text):
            events.append_event(self.bus, "correction", target="builder", data={"text": text})
        self.assertEqual(self.main("--ack", "C2", worker_name="builder")[0], 0)
        path = self.write(self.result_path("builder"), "old report")
        before = self.journal()
        for lang, phrase in (("de", "Offene Korrekturen"), ("en", "Pending corrections")):
            i18n.set_language(lang)
            for status in ("done", "approved", "revision"):
                with self.subTest(lang=lang, status=status):
                    code, out, err = self.main("--report", "--status", status, "--summary", "New", "--json",
                                               worker_name="builder")
                    self.assertEqual((code, out), (2, ""))
                    for part in (phrase, "C1: First", long_text, "ah01 --ack C1", "ah01 --ack C3", "--report"):
                        self.assertIn(part, err)
                    self.assertNotIn("C2", err)
                    self.assertLess(err.index("First"), err.index(long_text))
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "old report")
        self.assertEqual(self.journal(), before)

    def test_questions_and_splits_allowed_other_worker_and_task_ack_do_not_block(self):
        self.task("api-check")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")
        self.assertEqual(self.main("--correction", "builder", "x", "--no-deliver")[0], 0)
        for name, status in (("builder", "question"), ("builder", "split"), ("api-check", "done")):
            code, _, err = self.main("--report", "--status", status, "--summary", "Update", worker_name=name)
            self.assertEqual(code, 0, err)
        self.assertEqual([e["data"]["status"] for e in self.journal("report")], ["question", "split", "done"])
        self.assertEqual(self.main("--report", "--summary", "Done", worker_name="builder")[0], 2)

    def test_dry_run_refuses_open_correction_without_writing(self):
        events.append_event(self.bus, "correction", target="builder", data={"text": "Read me"})
        for args in (("--dry-run",), ()):
            with mock.patch.dict(os.environ, {"AH01_DRY_RUN": "0" if args else "1"}):
                code, _, err = self.main("--report", "--summary", "Done", *args, worker_name="builder")
                self.assertEqual(code, 2)
                self.assertIn("C1: Read me", err)
        self.assertFalse(os.path.exists(self.result_path("builder")))
        self.assertEqual(self.journal("report"), [])


class Verdict(JournalCase):
    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: code\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")

    def verdict(self, *argv):
        return self.main_json("--verdict", "builder", *argv, "--json", worker_name="api-check")

    def test_approved_writes_report_and_verdict(self):
        code, out, err = self.verdict("--status", "approved")
        self.assertEqual(code, 0, err)
        parsed = protocol.read_report(self.result_path("api-check"))
        self.assertEqual((parsed["status_key"], parsed["header"]["task"]), ("approved", "api-check@1"))
        verdict, = self.journal("verdict")
        self.assertEqual((verdict["id"], verdict["actor"], verdict["target"], verdict["task"],
                          verdict["data"]["status"]), ("V1", "api-check", "builder", "builder@1", "approved"))
        self.assertNotIn("delivered", out)

    def test_round_one_revision_is_delivered_as_a_bound_fix_task(self):
        code, out, err = self.verdict("--status", "revision", "--finding", "Total ignores tax",
                                      "--finding", "No test for empty cart", "--deliver")
        self.assertEqual(code, 0, err)
        fix = os.path.join(self.bus, "task-builder-fix-r1.md")
        self.assertEqual((out["fix_task"], out["task"], out["delivered"], out["escalate_to_conductor"]),
                         (fix, "builder@2", True, False))
        with open(fix, encoding="utf-8") as handle:
            text = handle.read()
        for part in ("task: builder@2", "B1. Total ignores tax", "B2. No test for empty cart", "brief.md",
                     "REVIEW PROFILE: code", "--report --task builder@2"):
            self.assertIn(part, text)
        self.assertEqual(cards.task_binding(self.bus, "builder")["task_file"], "task-builder-fix-r1.md")
        self.assertEqual(self.adapter.prompts, [("block:builder", f"▶ Work on {fix}")])
        self.assertEqual(self.adapter.forced, [False])
        report = protocol.read_report(self.result_path("api-check"))
        self.assertEqual(report["status_key"], "revision")
        self.assertIn("B1. Total ignores tax", report["body"])
        self.assertEqual(events.review_round(self.bus, "builder"), 1)

    def test_round_two_and_open_questions_escalate(self):
        self.verdict("--status", "revision", "--finding", "a")       # round 1 without --deliver
        code, out, err = self.verdict("--status", "revision", "--finding", "b", "--deliver")
        self.assertEqual((code, out["delivered"], out["escalate_to_conductor"]), (0, False, True))
        self.assertIn("round 2", out["reason"])
        self.assertIn("conductor decides", err)
        self.assertFalse(os.path.exists(os.path.join(self.bus, "task-builder-fix-r1.md")))
        self.assertEqual(self.adapter.prompts, [])

    def test_open_question_blocks_direct_delivery(self):
        events.append_event(self.bus, "ask", actor="builder", target="conductor", data={"question": "tax?"})
        code, out, _ = self.verdict("--status", "revision", "--finding", "a", "--deliver")
        self.assertEqual((code, out["escalate_to_conductor"], out["reason"]), (0, True, "open questions"))

    def test_busy_builder_pane_escalates(self):
        from ah01.host_rex import ComposerBusyError
        self.adapter.busy = ComposerBusyError("block:builder", "typing")
        code, out, _ = self.verdict("--status", "revision", "--finding", "a", "--deliver")
        self.assertEqual((code, out["reason"], out["escalate_to_conductor"]), (3, "composer_busy", True))
        self.assertTrue(os.path.exists(out["fix_task"]), "the bound fix task stays for the conductor")

    def test_invalid_verdicts(self):
        for argv in (("--status", "done"), ("--status", "revision"), ()):
            self.assertEqual(self.verdict(*argv)[0], 2, argv)
        self.assertEqual(self.main("--verdict", "builder", "--status", "approved", worker_name="builder")[0], 2)
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: code\n")
        code, _, err = self.verdict("--status", "approved")
        self.assertEqual(code, 2, "a code profile needs a check")
        self.assertEqual(self.journal("verdict"), [])


class EventsView(JournalCase):
    def test_json_and_text(self):
        self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        events.append_event(self.bus, "ask", actor="builder", target="conductor", data={"question": "port?"})
        code, out, _ = self.main_json("--events", "--json")
        self.assertEqual(code, 0)
        self.assertEqual((out["last_seq"], out["events_total"]), (2, 2))
        self.assertEqual([q["id"] for q in out["open_questions"]], ["Q1"])
        self.assertEqual(out["open_questions"][0]["question"], "port?")
        self.assertEqual([a["task"] for a in out["pending_acks"]], ["builder@1"])
        code, out, _ = self.main_json("--events", "--since", "1", "--open", "--json")
        self.assertNotIn("events", out)
        code, text, _ = self.main("--events")
        self.assertIn("#2 ask builder -> conductor Q1: port?", text)
        self.assertEqual(self.main("--events", "--since", "x")[0], 2)

    def test_empty_journal(self):
        code, out, _ = self.main_json("--events", "--json")
        self.assertEqual((code, out["last_seq"], out["events"]), (0, 0, []))


class SoloAndHelp(JournalCase):
    def test_solo_option_is_refused_like_for_spawn(self):
        for verb in ("--report", "--ask", "--answer", "--ack", "--correction", "--verdict", "--events"):
            code, _, err = self.main(verb, "--solo")
            self.assertEqual(code, 2, verb)
            self.assertIn("--solo is a start option", err)
        os.environ["AH01_SOLO"] = "1"
        self.assertEqual(self.main("--events")[0], 2)

    def test_help_lists_the_new_commands(self):
        for lang in ("en", "de"):
            i18n.set_language(lang)
            text = core.usage_text("ah01")
            for part in ("--report", "--ask", "--answer <QID>", "--ack", "--correction", "--verdict <BUILDER>",
                         "--events", "--worktree list|check", "[--force]", "composer_busy"):
                self.assertIn(part, text, (lang, part))
        i18n.set_language("en")
        for verb in ("--report", "--ask", "--ack", "--correction", "--verdict", "--events"):
            code, out, _ = self.main(verb, "--help")
            self.assertEqual((code, out.startswith(f"Usage: ah01 {verb}")), (0, True), verb)

    def test_cli_entry_point(self):
        result = self.cli("--events", "--json", env={"BUS_DIR": self.bus})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["last_seq"], 0)
        result = self.cli("--report", "--summary", "x", env={"BUS_DIR": self.bus, "AH01_WORKER": "cli-worker"})
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.cli("--spawn", "x", env={"BUS_DIR": self.bus, "AH01_WORKER": "cli-worker"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("Only the conductor", result.stderr)
        result = self.cli("--ask", "q", "--solo", env={"BUS_DIR": self.bus})
        self.assertEqual(result.returncode, 2)
        self.assertIn("--solo is a start option", result.stderr)


class JournalWatch(JournalCase):
    def watch(self, *argv):
        return self.run_json(core.cmd_watch, self.adapter, "ah01", list(argv))

    def test_ask_event_is_a_question_trigger(self):
        self.watch("--timeout", "0.05")   # the baseline of the run
        self.adapter.observed = 0

        def ask(call):
            if call == 2:
                events.append_event(self.bus, "ask", actor="builder", target="conductor",
                                    data={"question": "Which port?", "options": ["8080", "9090"]})
        self.adapter.on_observe = ask
        code, out, _ = self.watch("--timeout", "3")
        self.assertEqual((code, out["outcome"]), (0, "event"))
        trigger, = out["triggers"]
        self.assertEqual((trigger["type"], trigger["name"], trigger["block_id"], trigger["id"], trigger["question"],
                          trigger["options"]), ("question", "builder", "block:builder", "Q1", "Which port?",
                                                ["8080", "9090"]))
        self.assertIn("--answer <ID>", out["hint"])
        self.assertEqual([q["id"] for q in out["open_questions"]], ["Q1"])
        code, out, _ = self.watch("--timeout", "0.1")
        self.assertEqual((code, out["triggers"]), (124, []), "reported once")
        self.assertEqual(out["open_questions"][0]["question"], "Which port?")

    def test_first_watch_reports_still_open_questions_only(self):
        events.append_event(self.bus, "ask", actor="builder", target="conductor", data={"question": "a"})
        events.append_event(self.bus, "ask", actor="builder", target="conductor", data={"question": "b"})
        events.append_event(self.bus, "answer", actor="conductor", target="builder", event_id="Q1",
                            data={"answer": "x"})
        events.append_event(self.bus, "report", actor="builder", target="conductor", data={"status": "done"})
        code, out, _ = self.watch("--timeout", "2")
        self.assertEqual([(t["type"], t.get("id")) for t in out["triggers"]], [("question", "Q2")])

    def test_report_event_shows_the_head_instead_of_terminal_lines(self):
        self.adapter.tails["block:builder"] = [f"line {i}" for i in range(40)]
        self.watch("--timeout", "0.05")
        self.adapter.observed = 0

        def report(call):
            if call == 2:
                with mock.patch.dict(os.environ, {"AH01_WORKER": "builder"}), \
                        mock.patch("sys.stdout", io.StringIO()):
                    core.main(["--report", "--summary", "Cart done", "--check", "pytest::0::ok"], "ah01")
        self.adapter.on_observe = report
        code, out, _ = self.watch("builder", "--timeout", "3")
        self.assertEqual(code, 0)
        self.assertEqual([t["type"] for t in out["triggers"]], ["result"], "the file does not trigger a second time")
        entry = out["workers"][0]
        self.assertNotIn("visible_tail", entry)
        self.assertEqual((entry["report_header"]["summary"], entry["report_header"]["status_key"]), ("Cart done", "done"))
        self.assertEqual(entry["report_header"]["checks"], [{"cmd": "pytest", "exit": 0, "note": "ok"}])
        self.assertEqual(self.watch("builder", "--timeout", "2.5")[0], 124, "nor in the next watch")

    def test_legacy_report_keeps_the_visible_tail(self):
        self.adapter.tails["block:builder"] = ["done here"]

        def write(call):
            if call == 2:
                path = self.write(self.result_path("builder"), "STATUS: DONE\n\nall good\n")
                os.utime(path, (time.time() - 3, time.time() - 3))
        self.adapter.on_observe = write
        code, out, _ = self.watch("builder", "--timeout", "3")
        self.assertEqual((code, out["triggers"][0]["type"]), (0, "result"))
        self.assertEqual(out["workers"][0]["visible_tail"], ["done here"])
        self.assertNotIn("report_header", out["workers"][0])

    def test_quiet_timeout_hides_terminal_lines_of_working_workers(self):
        self.adapter.workers = [worker("builder"), worker("api-check", status="blocked", blocked_kind="other")]
        self.adapter.tails = {"block:builder": ["busy"], "block:api-check": ["stuck"]}
        self.watch("--timeout", "0.05")
        events.append_event(self.bus, "task", actor="conductor", target="builder", task="builder@1",
                            data={"task_file": "task-builder.md"})
        code, out, _ = self.watch("--timeout", "0.2")
        self.assertEqual(code, 124)
        by_name = {w["name"]: w for w in out["workers"]}
        self.assertNotIn("visible_tail", by_name["builder"])
        self.assertEqual(by_name["api-check"]["visible_tail"], ["stuck"])
        self.assertEqual([a["task"] for a in out["pending_acks"]], ["builder@1"])
        self.assertNotIn("open_questions", out)

    def test_long_silence_and_undelivered_idle_show_lines(self):
        self.adapter.tails["block:builder"] = ["same screen"]
        self.watch("--timeout", "0.05")
        state_path = core.runtime(self.bus, ".watch-state.json")
        state = core.load_state(state_path)
        state["block:builder"]["screen_since"] = time.time() - core.WATCH_STALL_S - 5
        core.save_state(state_path, state)
        code, out, _ = self.watch("--timeout", "0.2")
        self.assertEqual(out["workers"][0]["visible_tail"], ["same screen"])
        self.adapter.workers = [worker("builder", status="idle")]
        self.assertEqual(self.watch("--timeout", "0.2")[1]["workers"][0]["visible_tail"], ["same screen"])
        self.write(self.result_path("builder"), "STATUS: DONE\n")
        self.assertNotIn("visible_tail", self.watch("--timeout", "0.2")[1]["workers"][0])

    def test_capture_is_throttled_for_a_freshly_working_worker(self):
        reads = []
        original = self.adapter.read

        def counting(ctx, block, lines=40):
            reads.append(block)
            return original(ctx, block, lines)
        self.adapter.read = counting
        self.adapter.workers = [worker("builder")]
        os.environ["AH01_WATCH_CAPTURE_INTERVAL"] = "60"
        self.watch("--timeout", "0.5")
        observed = self.adapter.observed
        self.assertGreater(observed, 3)
        self.assertEqual(len(reads), 1, "only the first poll reads the screen")
        # A state change reads again at once.
        reads.clear()
        self.adapter.observed = 0

        def change(call):
            if call == 3:
                self.adapter.workers = [worker("builder", state_change_seq=2)]
        self.adapter.on_observe = change
        self.watch("--timeout", "0.5")
        self.assertEqual(len(reads), 2)
        # Without the override the interval scales down with short test intervals.
        del os.environ["AH01_WATCH_CAPTURE_INTERVAL"]
        reads.clear()
        self.adapter.on_observe = None
        self.watch("--timeout", "0.5")
        self.assertGreater(len(reads), 1)


class Handover(JournalCase):
    def test_handover_check_carries_the_journal(self):
        self.task("builder")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["journal"]["last_seq"], 1)
        self.assertEqual(set(out["journal"]["active_bindings"]), {"builder"})
        self.assertFalse(out["ready_to_close"], "no predecessor stored")
        os.unlink(events.events_path(self.bus))
        self.assertIsNone(core.handover_check(self.adapter, self.adapter.context())["journal"])

    def test_successor_writes_the_handover_state(self):
        self.fake_bin("claude")
        self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        events.append_event(self.bus, "ask", actor="builder", target="conductor", data={"question": "q"})
        self.adapter.handover = {"status": "working", "pending_input": ["half"], "working_visible": True}
        code, out, err = self.run_json(core.cmd_successor, self.adapter, "ah01", ["--agent", "claude"])
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.bus, protocol.HANDOVER_STATE_FILE), encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual((state["version"], state["old_block_id"], state["pending_input"]),
                         (1, "block:conductor", ["half"]))
        self.assertEqual([q["id"] for q in state["journal"]["open_questions"]], ["Q1"])
        self.assertIn("late_messages", state)
        self.assertIn("last_exchange", state)
        handover, = self.journal("handover")
        self.assertEqual((handover["data"]["file"], handover["data"]["last_seq"]), ("handover-state.json", 1))


# ---------------------------------------------------------------------------
# Regressions of the cross-model review (C-B1, B1-B10)
# ---------------------------------------------------------------------------

class ReviewHelpBypass(JournalCase):
    """B1: help passes the role lock only when it stands alone."""

    def test_mixed_help_is_a_locked_call(self):
        self.fake_bin("claude")
        for argv in (("--close", "--help", "nobody"), ("--close", "nobody", "--help"), ("--close", "-h", "builder"),
                     ("--close", "--force", "--help", "builder"), ("--spawn", "--help", "x"),
                     ("--correction", "-h", "stop"), ("--prompt", "--help", "builder", "go")):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, worker_name="api-check")
                self.assertEqual(code, 2, err)
                self.assertIn("Only the conductor", err)
        self.assertEqual((self.adapter.closed, self.adapter.spawned, self.adapter.prompts), ([], [], []))
        self.assertEqual(self.journal(), [])
        for argv in (("--close", "--help"), ("--close", "-h"), ("--spawn", "--help")):
            self.assertEqual(self.main(*argv, worker_name="api-check")[0], 0, argv)


class ReviewActorBinding(JournalCase):
    """B2: inside a worker every journal verb acts in its own name; a verdict needs a reviewer role."""

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")

    def test_foreign_name_is_refused_before_anything_is_written(self):
        before = self.journal()
        for argv, worker_name in (
                (("--verdict", "builder", "--status", "approved", "--name", "api-check"), "builder"),
                (("--report", "--summary", "x", "--name", "api-check"), "builder"),
                (("--ack", "api-check@1", "--name", "api-check"), "builder"),
                (("--ask", "q", "--no-wait", "--name", "api-check"), "builder"),
                (("--report", "--summary", "x", "--name", "db"), "api-check")):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, worker_name=worker_name)
                self.assertEqual(code, 2, err)
                self.assertIn("acts only in its own name", err)
        self.assertEqual(self.journal(), before)
        self.assertFalse(os.path.exists(self.result_path("api-check")))
        self.assertFalse(os.path.exists(self.result_path("db")))
        # The own name given explicitly is fine, and the conductor still names a worker with --name.
        self.assertEqual(self.main("--report", "--summary", "x", "--name", "builder", worker_name="builder")[0], 0)
        self.assertEqual(self.main("--report", "--summary", "y", "--name", "api-check")[0], 0)

    def test_verdict_needs_a_reviewer_role(self):
        code, _, err = self.main("--verdict", "api-check", "--status", "approved", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("no reviewer role", err)
        self.assertEqual(self.journal("verdict"), [])
        self.assertFalse(os.path.exists(self.result_path("builder")))
        # An old task without a role line: the reviewer name decides (cards.is_reviewer).
        self.task("api-check", "# Check without role line\n")
        self.assertEqual(self.main("--verdict", "builder", "--status", "approved", worker_name="api-check")[0], 0)
        self.task("builder", "# Build without role line\n")
        self.assertEqual(self.main("--verdict", "api-check", "--status", "approved", worker_name="builder")[0], 2)
        self.assertEqual(len(self.journal("verdict")), 1)


class ReviewExclusiveRound(JournalCase):
    """B3: the first fix round is exclusive and counted against the builder, not a chosen --task."""

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")
        self.fix = os.path.join(self.bus, "task-builder-fix-r1.md")

    def verdict(self, *argv, name="api-check"):
        return self.main_json("--verdict", "builder", "--status", "revision", *argv, "--json", worker_name=name)

    def test_a_free_task_reference_does_not_reset_the_round(self):
        events.append_event(self.bus, "verdict", actor="api-check", target="builder", task="other@1",
                            data={"status": "revision"})
        code, out, _ = self.verdict("--finding", "b", "--deliver")
        self.assertEqual((code, out["escalate_to_conductor"], out["round"]), (0, True, 2))
        self.assertIn("round 2", out["reason"])
        self.assertFalse(os.path.exists(self.fix))
        self.assertEqual(self.verdict("--finding", "c", "--deliver", "--task", "other@1")[0], 2)

    def test_the_round_is_decided_under_the_journal_lock(self):
        # Another reviewer wins between this call's first read and its lock: the stale read must not count.
        events.append_event(self.bus, "verdict", actor="ui-check", target="builder", task="builder@1",
                            data={"status": "revision"})
        real = events.read_events

        def stale(bus_dir, **kwargs):
            return [e for e in real(bus_dir, **kwargs) if e["type"] != "verdict"]

        with mock.patch.object(events, "read_events", stale):
            code, out, _ = self.verdict("--finding", "a", "--deliver")
        self.assertEqual((code, out["escalate_to_conductor"], out["round"]), (0, True, 2))
        self.assertFalse(os.path.exists(self.fix))
        self.assertEqual([e["data"]["source"] for e in self.journal("task") if e["target"] == "builder"], ["test"])

    def test_an_existing_fix_file_is_never_replaced(self):
        self.write(self.fix, "someone else's fix\n")
        code, out, _ = self.verdict("--finding", "a", "--deliver")
        self.assertEqual((code, out["escalate_to_conductor"]), (0, True))
        self.assertIn("already exists", out["reason"])
        with open(self.fix, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "someone else's fix\n")
        self.assertEqual(cards.task_binding(self.bus, "builder")["task"], "builder@1")

    def test_two_concurrent_reviewers_bind_exactly_one_fix(self):
        script = ("import sys, time\n"
                  "time.sleep(max(0.0, float(sys.argv[1]) - time.time()))\n"
                  "from ah01 import core\n"
                  "sys.exit(core.main(sys.argv[2:], 'ah01'))\n")
        start = str(time.time() + 1.5)
        procs = []
        for name in ("api-check", "ui-check"):
            env = self.clean_env(AH01_ISOLATED="1", BUS_DIR=self.bus, AH01_WORKER=name)
            procs.append(subprocess.Popen(
                [sys.executable, "-B", "-c", script, start, "--verdict", "builder", "--status", "revision",
                 "--finding", f"from {name}", "--deliver", "--json"],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
        results = [proc.communicate(timeout=60) for proc in procs]
        outs = [json.loads(out) for out, _ in results]
        verdicts = self.journal("verdict")
        fixes = [e for e in self.journal("task") if e["target"] == "builder" and e["data"].get("source") == "verdict"]
        self.assertEqual(len(verdicts), 2)
        self.assertEqual(len(fixes), 1, "exactly one fix is bound")
        winner = next(o for o in outs if o.get("fix_task"))
        loser = next(o for o in outs if not o.get("fix_task"))
        self.assertEqual(fixes[0]["data"]["verdict"], winner["id"])
        self.assertTrue(loser["escalate_to_conductor"])
        self.assertIn("round 2", loser["reason"])
        with open(self.fix, encoding="utf-8") as handle:
            self.assertIn(winner["id"], handle.read())


class ReviewOpenQuestions(JournalCase):
    """B4: any open question of the run or in the builder's report blocks direct delivery."""

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")

    def assert_escalates(self):
        code, out, _ = self.main_json("--verdict", "builder", "--status", "revision", "--finding", "a",
                                      "--deliver", "--json", worker_name="api-check")
        self.assertEqual((code, out["escalate_to_conductor"], out["reason"]), (0, True, "open questions"))
        self.assertFalse(os.path.exists(os.path.join(self.bus, "task-builder-fix-r1.md")))
        self.assertEqual(cards.task_binding(self.bus, "builder")["task"], "builder@1", "no rebinding")
        self.assertEqual(self.adapter.prompts, [])

    def test_question_status_of_the_builder_report(self):
        self.assertEqual(self.main("--report", "--status", "question", "--summary", "which",
                                   worker_name="builder")[0], 0)
        self.assert_escalates()

    def test_questions_in_the_head_of_a_done_report(self):
        self.assertEqual(self.main("--report", "--summary", "done", "--question", "Release?",
                                   worker_name="builder")[0], 0)
        self.assert_escalates()

    def test_legacy_question_report(self):
        self.write(self.result_path("builder"), "QUESTION: Which tax rate?\n")
        self.assert_escalates()

    def test_open_question_of_another_worker(self):
        events.append_event(self.bus, "ask", actor="db", target="conductor", data={"question": "schema?"})
        self.assert_escalates()


class ReviewTaskReferences(JournalCase):
    """B5: an explicit task reference must match exactly; profile and references are checked before writing."""

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: code\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")

    def delivered(self, ref):
        path = self.write(self.result_path("builder"), protocol.format_report("done", task=ref, summary="x"))
        os.utime(path, (time.time() + 60, time.time() + 60))   # newer than every task file
        return core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder"))

    def test_only_the_exact_bound_version_is_a_delivery(self):
        self.assertTrue(self.delivered("builder@1"))
        for ref in ("api-check@1", "builder-check@1", "builder@2"):
            self.assertFalse(self.delivered(ref), ref)
        self.task("builder", file="task-builder-2.md")
        core.bind_task(self.bus, "builder", "task-builder-2.md", "test")   # builder@2
        for ref, expected in (("builder@1", False), ("builder@3", False), ("builder@2", True)):
            self.assertEqual(self.delivered(ref), expected, ref)

    def test_invalid_profile_and_references_leave_reports_untouched(self):
        old_builder = self.write(self.result_path("builder"), "STATUS: DONE\n\nold\n")
        old_review = self.write(self.result_path("api-check"), "STATUS: APPROVED\n\nold review\n")
        before = self.journal()
        cases = (
            (("--report", "--summary", "x", "--profile", "typo"), "builder"),
            (("--report", "--summary", "x", "--check", "make::0", "--task", "builder@9"), "builder"),
            (("--report", "--summary", "x", "--check", "make::0", "--task", "api-check@1"), "builder"),
            (("--verdict", "builder", "--status", "approved", "--profile", "typo"), "api-check"),
            (("--verdict", "builder", "--status", "revision", "--finding", "a", "--task", "../invalid"), "api-check"),
            (("--verdict", "builder", "--status", "approved", "--task", "builder@5"), "api-check"),
            (("--verdict", "../x", "--status", "approved"), "api-check"),
        )
        for argv, name in cases:
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, worker_name=name)
                self.assertEqual(code, 2, err)
        with open(old_builder, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "STATUS: DONE\n\nold\n")
        with open(old_review, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "STATUS: APPROVED\n\nold review\n")
        self.assertEqual(self.journal(), before)
        # Valid forms still pass: a known profile and the bound version.
        code, _, err = self.main("--report", "--summary", "x", "--profile", "TEXT", "--task", "builder@1",
                                 worker_name="builder")
        self.assertEqual(code, 0, err)


class ReviewHandoverSecrets(JournalCase):
    """B6: handover-state.json never holds a recognisable secret in plain."""

    SECRET = "ghp_" + "a" * 36

    def test_redact_secrets_is_recursive(self):
        state = {"last_exchange": {"question": f"token {self.SECRET}", "answer": "fine"},
                 "late_messages": [{"text": "ok", "answered": True}, {"text": f"use {self.SECRET}"}],
                 "pending_input": [f"key {self.SECRET}"], "version": 1}
        clean, redacted = core.redact_secrets(state)
        self.assertTrue(redacted)
        self.assertNotIn(self.SECRET, json.dumps(clean))
        self.assertEqual(clean["last_exchange"], {"question": core.HANDOVER_REDACTED, "answer": "fine"})
        self.assertEqual(clean["late_messages"][0], {"text": "ok", "answered": True})
        self.assertEqual(clean["pending_input"], [core.HANDOVER_REDACTED])
        self.assertEqual(core.redact_secrets({"a": ["x", 1, None]}), ({"a": ["x", 1, None]}, False))

    def test_successor_redacts_and_the_close_lock_still_holds(self):
        self.fake_bin("claude")
        self.write(os.path.join(self.bus, "handover.md"), "# Handover\n")
        self.adapter.handover = {"status": "idle", "pending_input": [f"half {self.SECRET}"]}
        code, _, err = self.run_json(core.cmd_successor, self.adapter, "ah01", ["--agent", "claude"])
        self.assertEqual(code, 0, err)
        path = os.path.join(self.bus, protocol.HANDOVER_STATE_FILE)
        with open(path, encoding="utf-8") as handle:
            raw = handle.read()
        self.assertNotIn(self.SECRET, raw)
        state = json.loads(raw)
        self.assertEqual((state["pending_input"], state["secrets_redacted"]), ([core.HANDOVER_REDACTED], True))
        check = core.handover_check(self.adapter, self.adapter.context())
        self.assertTrue(check["pending_input"])
        self.assertFalse(check["ready_to_close"])


class ReviewTargetedWatch(JournalCase):
    """B8: a watch for some workers never consumes the events of others."""

    def watch(self, *argv):
        return self.run_json(core.cmd_watch, self.adapter, "ah01", list(argv))

    def test_questions_and_reports_of_others_stay_new(self):
        self.watch("--timeout", "0.05")   # the baseline of the run
        events.append_event(self.bus, "ask", actor="api-check", target="conductor", data={"question": "schema?"})
        events.append_event(self.bus, "report", actor="api-check", target="conductor", data={"status": "done"})
        code, out, _ = self.watch("builder", "--timeout", "0.2")
        self.assertEqual((code, out["triggers"]), (124, []))
        code, out, _ = self.watch("api-check", "--timeout", "2")
        self.assertEqual(code, 0)
        self.assertEqual(sorted((t["type"], t["name"]) for t in out["triggers"]),
                         [("question", "api-check"), ("result", "api-check")])
        code, out, _ = self.watch("--timeout", "0.2")
        self.assertEqual((code, out["triggers"]), (124, []), "reported once, also for the whole run")

    def test_switch_between_targeted_and_whole_run(self):
        self.watch("--timeout", "0.05")
        events.append_event(self.bus, "ask", actor="api-check", target="conductor", data={"question": "Q?"})
        self.assertEqual(self.watch("builder", "--timeout", "0.2")[0], 124)
        code, out, _ = self.watch("--timeout", "2")
        self.assertEqual([(t["type"], t.get("id")) for t in out["triggers"]], [("question", "Q1")])
        events.append_event(self.bus, "report", actor="builder", target="conductor", data={"status": "done"})
        self.assertEqual(self.watch("api-check", "--timeout", "0.2")[1]["triggers"], [])
        code, out, _ = self.watch("--timeout", "2")
        self.assertEqual([(t["type"], t["name"]) for t in out["triggers"]], [("result", "builder")])
        self.assertEqual(self.watch("builder", "--timeout", "0.2")[1]["triggers"], [])


class ReviewAnswerRace(JournalCase):
    """B9: --answer checks the question again under the append lock."""

    def test_a_concurrent_second_answer_fails_with_exit_2(self):
        self.main("--ask", "q", "--no-wait", worker_name="builder")
        question = events.open_questions(self.bus)
        events.append_event(self.bus, "answer", actor="conductor", target="builder", event_id="Q1",
                            data={"answer": "first"})
        with mock.patch.object(events, "open_questions", lambda bus: question):   # the stale pre-check
            code, _, err = self.main("--answer", "Q1", "second")
        self.assertEqual(code, 2)
        self.assertIn("already answered", err)
        self.assertEqual([a["data"]["answer"] for a in self.journal("answer")], ["first"])


class ReviewPrefixNames(JournalCase):
    """B10: a shorter registered name never blocks the task variants of a longer one."""

    def test_api_does_not_block_api_check_variants(self):
        core.registry_update(self.bus, lambda reg: reg.update(
            {"block:api": {"name": "api", "block_id": "block:api", "created_at": time.time()}}))
        self.task("api-check")
        variant = self.task("api-check", file="task-api-check-2.md")
        self.assertEqual(core.task_file_in_text(self.bus, f"▶ Work on {variant}", "api-check"), "task-api-check-2.md")
        self.assertEqual(core.task_file_in_text(self.bus, f"▶ Work on {variant}", "api"), "")
        os.utime(variant, (time.time() + 60, time.time() + 60))
        self.assertEqual(cards.active_task_file(self.bus, "api-check"), variant)
        self.assertEqual(cards.active_task_file(self.bus, "api"), "")
        self.assertEqual(cards.longer_names(["api", "api-check", "apix", "api-check-2", None], "api"),
                         {"api-check", "api-check-2"})
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")
        self.assertEqual(self.main("--prompt", "api-check", f"▶ Work on {variant}")[0], 0)
        self.assertEqual(cards.task_binding(self.bus, "api-check")["task_file"], "task-api-check-2.md")


class WorkerStaysInItsRun(JournalCase):
    """Follow-up B2: a worker never switches to another run with --bus, whatever its role there."""

    def setUp(self):
        super().setUp()
        # Run A ($BUS_DIR): qa builds. Run B: qa reviews api.
        self.task("qa", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "qa", "task-qa.md", "test")
        _, self.other = self.make_run("other")
        for name, role in (("qa", "reviewer"), ("api", "builder")):
            self.write(os.path.join(self.other, f"task-{name}.md"), f"# T\nROLE: {role}\nREVIEW PROFILE: text\n")
            core.bind_task(self.other, name, f"task-{name}.md", "test")
        self.reviewer_report = self.write(os.path.join(self.other, "result-qa.md"), "STATUS: APPROVED\n\nreal\n")

    def test_a_foreign_bus_is_refused_before_any_role_check(self):
        before = events.read_events(self.other)
        for argv in (("--verdict", "api", "--status", "approved"),
                     ("--verdict", "api", "--status", "revision", "--finding", "x", "--deliver"),
                     ("--report", "--summary", "foreign"),
                     ("--ask", "q", "--no-wait"),
                     ("--ack",),
                     ("--events",)):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, "--bus", self.other, worker_name="qa")
                self.assertEqual(code, 2, err)
                self.assertIn("works only in its own run", err)
        self.assertEqual(events.read_events(self.other), before)
        with open(self.reviewer_report, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "STATUS: APPROVED\n\nreal\n")
        self.assertFalse(os.path.exists(os.path.join(self.other, "task-api-fix-r1.md")))
        # Without --bus the worker's own role in its own run still decides (builder: no verdict).
        self.assertEqual(self.main("--verdict", "api", "--status", "approved", worker_name="qa")[0], 2)

    def test_the_own_run_by_another_path_and_the_conductor_stay_allowed(self):
        detour = os.path.join(self.bus, "..", os.path.basename(self.bus), ".")
        for bus in (self.bus, detour):
            with self.subTest(bus=bus):
                self.assertEqual(self.main("--report", "--summary", "own", "--bus", bus, worker_name="qa")[0], 0)
        # The conductor (no AH01_WORKER) may address any run explicitly.
        code, _, err = self.main("--report", "--summary", "by conductor", "--name", "api", "--bus", self.other)
        self.assertEqual(code, 0, err)

    def test_a_worker_without_a_known_run_cannot_pick_one(self):
        with mock.patch.dict(os.environ, {"BUS_DIR": ""}):
            code, _, err = self.main("--report", "--summary", "x", "--bus", self.other, worker_name="qa")
        self.assertEqual(code, 2, err)
        self.assertEqual([e["type"] for e in events.read_events(self.other)], ["task", "task"])

    def test_the_real_cli_refuses_the_switch(self):
        env = {"AH01_ISOLATED": "1", "BUS_DIR": self.bus, "AH01_WORKER": "qa"}
        result = self.cli("--verdict", "api", "--status", "approved", "--bus", self.other, env=env)
        self.assertEqual(result.returncode, 2, result.stderr)
        result = self.cli("--report", "--summary", "foreign", "--bus", self.other, env=env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual([e["type"] for e in events.read_events(self.other)], ["task", "task"])


class VerdictAndBuilderQuestionShareTheRunLock(JournalCase):
    """Follow-up B4: the builder's report and the reviewer's fix decision are serialised by the run lock."""

    QUESTION = ("--report", "--status", "question", "--summary", "Which?", "--question", "Release?")

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")
        self.fix = os.path.join(self.bus, "task-builder-fix-r1.md")

    def builder_question(self):
        env = self.clean_env(AH01_ISOLATED="1", BUS_DIR=self.bus, AH01_WORKER="builder")
        return subprocess.Popen([sys.executable, "-B", "-m", "ah01", *self.QUESTION], env=env, cwd=self.tmp,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def verdict(self):
        return self.main_json("--verdict", "builder", "--status", "revision", "--finding", "review", "--deliver",
                              "--json", worker_name="api-check")

    def test_a_question_finished_just_before_the_lock_is_seen(self):
        real = runs.locked_run
        done = []

        def question_first(run_dir):
            if not done:
                proc = self.builder_question()
                done.append(proc.communicate(timeout=60))
                self.assertEqual(proc.returncode, 0, done[0][1])
            return real(run_dir)

        with mock.patch.object(runs, "locked_run", question_first):
            code, out, err = self.verdict()
        self.assertEqual(code, 0, err)
        self.assertTrue(out["escalate_to_conductor"])
        self.assertIn("open questions", out["reason"])
        self.assertFalse(os.path.exists(self.fix))
        self.assertEqual([e["data"]["source"] for e in self.journal("task") if e["target"] == "builder"], ["test"])

    def test_a_question_during_the_decision_waits_for_it(self):
        # The builder hands in its question while the reviewer is about to write its report (the moment of
        # the reproduced race): the builder now waits for the run lock and its question lands after the fix.
        real = core.write_atomic
        procs = []

        def paused(path, text):
            if path == self.result_path("api-check") and not procs:
                procs.append(self.builder_question())
                with self.assertRaises(subprocess.TimeoutExpired):
                    procs[0].wait(timeout=2.0)
            return real(path, text)

        with mock.patch.object(core, "write_atomic", paused):
            code, out, err = self.verdict()
        _, builder_err = procs[0].communicate(timeout=60)
        self.assertEqual(procs[0].returncode, 0, builder_err)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["task"], "builder@2")
        order = [(e["type"], e["actor"]) for e in self.journal() if e["type"] in ("verdict", "task", "report")]
        self.assertEqual(order[-3:], [("verdict", "api-check"), ("task", "api-check"), ("report", "builder")])


class OnlyTheBoundVersionIsWritten(JournalCase):
    """Follow-up B5: with api@2 bound, an explicit older version never replaces the report nor binds a fix."""

    def setUp(self):
        super().setUp()
        self.task("builder", "# Build\nROLE: builder\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        self.task("builder", "# Build 2\nROLE: builder\nREVIEW PROFILE: text\n", file="task-builder-2.md")
        core.bind_task(self.bus, "builder", "task-builder-2.md", "test")   # builder@2
        self.task("api-check", "# Check\nROLE: reviewer\nREVIEW PROFILE: text\n")
        core.bind_task(self.bus, "api-check", "task-api-check.md", "test")
        self.assertEqual(self.main("--report", "--summary", "current", "--task", "builder@2",
                                   worker_name="builder")[0], 0)
        with open(self.result_path("builder"), "rb") as handle:
            self.current = handle.read()
        self.fix = os.path.join(self.bus, "task-builder-fix-r1.md")

    def assert_untouched(self, before):
        with open(self.result_path("builder"), "rb") as handle:
            self.assertEqual(handle.read(), self.current)
        self.assertEqual(self.journal(), before)
        self.assertTrue(core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder")))
        self.assertFalse(os.path.exists(self.fix))
        self.assertFalse(os.path.exists(self.result_path("api-check")))

    def test_an_older_or_newer_reference_is_refused(self):
        before = self.journal()
        for argv, name in ((("--report", "--summary", "late", "--task", "builder@1"), "builder"),
                           (("--report", "--summary", "early", "--task", "builder@3"), "builder"),
                           (("--verdict", "builder", "--status", "revision", "--finding", "a", "--task",
                             "builder@1", "--deliver"), "api-check"),
                           (("--verdict", "builder", "--status", "approved", "--task", "builder@1"), "api-check")):
            with self.subTest(argv=argv):
                code, _, err = self.main(*argv, worker_name=name)
                self.assertEqual(code, 2, err)
                self.assertIn("does not match the bound task builder@2", err)
        self.assert_untouched(before)

    def rebound_meanwhile(self, *argv, name):
        """Runs argv while the conductor binds builder@3 right after the reference was read and before the
        decision under the run lock: nothing may be written."""
        real_build = core.build_report
        before = self.journal()

        def rebind(*args, **kwargs):
            if not os.path.exists(os.path.join(self.bus, "task-builder-3.md")):
                self.task("builder", "# Build 3\nROLE: builder\n", file="task-builder-3.md")
                core.bind_task(self.bus, "builder", "task-builder-3.md", "test")
            return real_build(*args, **kwargs)

        with mock.patch.object(core, "build_report", rebind):
            code, _, err = self.main(*argv, worker_name=name)
        self.assertEqual(code, 2, err)
        self.assertIn("does not match the bound task builder@3", err)
        self.assertEqual([(e["type"], e["task"]) for e in self.journal() if e not in before],
                         [("task", "builder@3")])
        with open(self.result_path("builder"), "rb") as handle:
            self.assertEqual(handle.read(), self.current)
        self.assertFalse(os.path.exists(self.fix))
        self.assertFalse(os.path.exists(self.result_path("api-check")))
        self.assertEqual(self.journal("verdict"), [])

    def test_a_verdict_checks_the_binding_again_under_the_lock(self):
        self.rebound_meanwhile("--verdict", "builder", "--status", "revision", "--finding", "a", "--task",
                               "builder@2", "--deliver", name="api-check")

    def test_a_report_checks_the_binding_again_under_the_lock(self):
        self.rebound_meanwhile("--report", "--summary", "late", "--task", "builder@2", name="builder")

    def test_a_bare_name_and_the_exact_version_name_the_bound_version(self):
        code, out, err = self.main_json("--report", "--summary", "bare", "--task", "builder", "--json",
                                        worker_name="builder")
        self.assertEqual((code, out["task"]), (0, "builder@2"), err)
        code, out, err = self.main_json("--verdict", "builder", "--status", "revision", "--finding", "a",
                                        "--task", "builder@2", "--deliver", "--json", worker_name="api-check")
        self.assertEqual((code, out["task"]), (0, "builder@3"), err)
        self.assertEqual(self.journal("verdict")[-1]["task"], "builder@2")

    def test_a_report_without_head_keeps_its_time_rule(self):
        path = self.write(self.result_path("builder"), "STATUS: DONE\n\nold format\n")
        os.utime(path, (time.time() + 60, time.time() + 60))
        self.assertTrue(core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder")))
        os.utime(path, (time.time() - 3600, time.time() - 3600))
        self.assertFalse(core.result_delivered(self.bus, "builder", core.result_info(self.bus, "builder")))


class CheckGate(JournalCase):
    """The optional check gate of --report --status done: CHECK_CMD / PRÜFBEFEHL in the bound task file."""

    def setUp(self):
        super().setUp()
        self.marker = os.path.join(self.tmp, "gate-runs.txt")
        self.state_file = runs.runtime_path(self.bus, core.CHECK_GATE_FILE)

    def bind(self, cmd, key="CHECK_CMD", file="task-builder.md", profile="code"):
        self.task("builder", f"# Build\nROLE: builder\nREVIEW PROFILE: {profile}\n{key}: {cmd}\n", file=file)
        core.bind_task(self.bus, "builder", file, "test")

    def counting(self, exit_code):
        """A shell command that appends one line to the marker file per run and exits with exit_code."""
        if sys.platform == "win32":
            return f'echo run >> "{self.marker}" & echo make: *** [test] Error & exit {exit_code}'
        return f"echo run >> '{self.marker}'; echo 'make: *** [test] Error'; exit {exit_code}"

    def runs_seen(self):
        if not os.path.exists(self.marker):
            return 0
        with open(self.marker, encoding="utf-8") as handle:
            return len(handle.read().splitlines())

    def done(self, *extra):
        return self.main_json("--report", "--summary", "Built", *extra, "--json", worker_name="builder")

    def gate_state(self):
        return core.load_state(self.state_file)

    def assert_nothing_written(self):
        self.assertFalse(os.path.exists(self.result_path("builder")))
        self.assertEqual(self.journal("report"), [])

    def test_without_a_check_line_report_is_unchanged(self):
        self.task("builder", "# T\nROLE: builder\nREVIEW PROFILE: code\n")
        core.bind_task(self.bus, "builder", "task-builder.md", "test")
        code, out, err = self.done("--check", "make::0")
        self.assertEqual(code, 0, err)
        self.assertNotIn("check_gate", out)
        self.assertEqual(protocol.read_report(self.result_path("builder"))["header"]["checks"],
                         [{"cmd": "make", "exit": 0, "note": ""}])
        self.assertFalse(os.path.exists(self.state_file))

    def test_a_missing_task_file_means_no_gate(self):
        self.bind(self.counting(1))
        os.unlink(os.path.join(self.bus, "task-builder.md"))
        code, _, err = self.done("--check", "make::0")
        self.assertEqual((code, self.runs_seen()), (0, 0), err)

    def test_a_passing_check_writes_the_report_with_the_verified_check(self):
        self.bind(self.counting(0))
        self.write(self.state_file, json.dumps({"builder": dict(core.check_gate_key("builder@1", "old"), attempts=2),
                                                "other": {"task": "other@1", "attempts": 1}}))
        code, out, err = self.done()
        self.assertEqual(code, 0, err)
        self.assertEqual((out["check_gate"], out["check_gate_ran"], self.runs_seen()), (self.counting(0), True, 1))
        parsed = protocol.read_report(self.result_path("builder"))
        self.assertEqual(parsed["first_line"], "STATUS: DONE")
        self.assertEqual(parsed["header"]["checks"], [{"cmd": self.counting(0), "exit": 0, "note": "check gate passed"}])
        self.assertEqual(protocol.validate_report_header(parsed, profile="code", strict=True), [])
        report, = self.journal("report")
        self.assertEqual(report["data"]["checks"], 1)
        self.assertEqual(self.gate_state(), {"other": {"task": "other@1", "attempts": 1}})

    def test_the_same_check_given_by_the_worker_is_not_doubled(self):
        self.bind("exit 0")
        code, _, err = self.done("--check", "exit 0::0::ran it", "--check", "make lint::0")
        self.assertEqual(code, 0, err)
        checks = protocol.read_report(self.result_path("builder"))["header"]["checks"]
        self.assertEqual([c["cmd"] for c in checks], ["exit 0", "make lint"])
        self.assertEqual(self.journal("report")[0]["data"]["checks"], 2)

    def test_three_failures_then_a_question_goes_through(self):
        self.bind(self.counting(3))
        for attempt in (1, 2, 3):
            with self.subTest(attempt=attempt):
                code, out, err = self.done("--check", "make::0")
                self.assertEqual(code, 2, err)
                self.assertEqual((out["ok"], out["gate_failed"], out["gate_exhausted"], out["attempt"],
                                  out["max_attempts"], out["exit_code"], out["timed_out"]),
                                 (False, True, attempt == 3, attempt, 3, 3, False))
                self.assertIn("Error", out["output"])
                self.assert_nothing_written()
                self.assertEqual(self.gate_state()["builder"]["attempts"], attempt)
        self.assertIn("--ask", out["hint"])
        self.assertIn("--status question", out["hint"])
        code, _, err = self.main("--report", "--summary", "x", "--check", "make::0", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("attempt 4/3", err)
        self.assertIn("--status question", err)
        code, out, err = self.main_json("--report", "--status", "question", "--summary", "Blocked",
                                        "--question", "Release?", "--json", worker_name="builder")
        self.assertEqual((code, out["status"]), (0, "question"), err)
        self.assertNotIn("check_gate", out)
        self.assertEqual(self.runs_seen(), 4, "a question never runs the check")
        self.assertEqual(protocol.read_report(self.result_path("builder"))["status_key"], "question")

    def test_other_statuses_never_run_the_gate(self):
        self.bind(self.counting(1))
        for status in ("question", "split", "revision", "approved"):
            with self.subTest(status=status):
                code, _, err = self.main("--report", "--status", status, "--summary", "x", "--check", "make::0",
                                         "--question", "q?", worker_name="builder")
                self.assertEqual(code, 0, err)
        self.assertEqual(self.runs_seen(), 0)
        self.assertFalse(os.path.exists(self.state_file))

    def test_a_new_task_version_or_command_starts_the_count_again(self):
        self.bind(self.counting(1))
        self.assertEqual([self.done("--check", "m::0")[1]["attempt"] for _ in range(2)], [1, 2])
        self.bind(self.counting(1), file="task-builder-2.md")                  # builder@2
        self.assertEqual(self.done("--check", "m::0")[1]["attempt"], 1)
        self.bind(self.counting(1) + " ", file="task-builder-2.md")             # same text after strip
        self.assertEqual(self.done("--check", "m::0")[1]["attempt"], 2)
        self.bind(self.counting(4), file="task-builder-2.md", key="PRÜFBEFEHL")  # builder@3, new command
        code, out, _ = self.done("--check", "m::0")
        self.assertEqual((code, out["attempt"], out["exit_code"]), (2, 1, 4))

    def test_a_timeout_is_a_failure(self):
        self.bind(f'"{sys.executable}" -c "import time; time.sleep(30)"')
        started = time.monotonic()
        with mock.patch.object(core, "CHECK_GATE_TIMEOUT_S", 0.5):
            code, out, err = self.done("--check", "m::0")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((code, out["timed_out"], out["exit_code"], out["attempt"]), (2, True, None, 1), err)
        self.assert_nothing_written()

    @unittest.skipIf(sys.platform == "win32", "tests POSIX shell jobs and process groups")
    def test_a_timeout_kills_the_whole_process_group(self):
        late = os.path.join(self.tmp, "late.txt")
        self.bind(f"(sleep 1; touch '{late}') & sleep 30")
        with mock.patch.object(core, "CHECK_GATE_TIMEOUT_S", 0.3):
            self.assertEqual(self.done("--check", "m::0")[0], 2)
        time.sleep(1.5)
        self.assertFalse(os.path.exists(late), "no child of the check outlives the gate")

    def test_secrets_of_the_output_are_redacted(self):
        secret = "ghp_" + "a" * 36
        leak = self.write(os.path.join(self.tmp, "leak.txt"), f"token {secret}\n")
        self.bind(f'echo all fine & type "{leak}" >&2 & exit 1' if sys.platform == "win32" else
                  f"echo 'all fine'; cat '{leak}' >&2; exit 1")
        code, out, err = self.main("--report", "--summary", "x", "--check", "m::0", "--json", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertNotIn(secret, out + err)
        data = json.loads(out)
        self.assertIn("all fine", data["output"])
        self.assertIn(core.HANDOVER_REDACTED, data["output"])
        code, out, err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertNotIn(secret, out + err)
        self.assertIn("all fine", err)

    def test_long_output_is_cut_to_its_end(self):
        self.bind("(for /l %i in (0,1,399) do @echo line-%i) & exit 1" if sys.platform == "win32" else
                  "i=0; while [ $i -lt 400 ]; do echo line-$i; i=$((i+1)); done; exit 1")
        _, out, _ = self.done("--check", "m::0")
        self.assertLessEqual(len(out["output"]), core.CHECK_GATE_OUTPUT_LIMIT + 1)
        self.assertIn("line-399", out["output"])
        self.assertNotIn("line-0\n", out["output"])

    def test_a_secret_at_the_cut_is_redacted_whole(self):
        secret = "ghp_" + "c" * 36
        leak = self.write(os.path.join(self.tmp, "leak.txt"), f"x token {secret} " + "y" * 1490 + "\n")
        self.bind(f'type "{leak}" & exit 1' if sys.platform == "win32" else
                  f"cat '{leak}'; exit 1")
        _, out, _ = self.done("--check", "m::0")
        self.assertNotIn("c" * 20, out["output"])
        self.assertIn("redacted", out["output"])

    def test_dry_run_never_runs_the_check(self):
        self.bind(self.counting(0))
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, err = self.done()
        self.assertEqual((code, out["dry_run"], out["check_gate"], out["check_gate_ran"]),
                         (0, True, self.counting(0), False), err)
        code, text, _ = self.main("--report", "--summary", "x", worker_name="builder")
        self.assertIn("check gate would first run", text)
        self.assertEqual(self.runs_seen(), 0)
        self.assertFalse(os.path.exists(self.state_file))
        self.assert_nothing_written()

    def test_an_invalid_report_fails_before_the_check_runs(self):
        self.bind(self.counting(0))
        for argv in (("--check", "m::0"), ("--summary", "x", "--body", "key ghp_" + "b" * 36),
                     ("--summary", "x", "--task", "builder@7")):
            with self.subTest(argv=argv):
                code, _, err = self.main("--report", *argv, worker_name="builder")
                self.assertEqual(code, 2, err)
        self.assertEqual(self.runs_seen(), 0)

    def test_the_worker_cannot_replace_the_command(self):
        self.bind(self.counting(1))
        self.write(os.path.join(self.bus, "task-builder-zz.md"), "# mine\nROLE: builder\nCHECK_CMD: true\n")
        code, out, _ = self.done("--check", "true::0", "--profile", "text")
        self.assertEqual((code, out["gate_failed"], self.runs_seen()), (2, True, 1))
        code, _, err = self.main("--report", "--summary", "x", "--check-cmd", "true", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("Unknown option --check-cmd", err)

    @unittest.skipIf(sys.platform == "win32", "uses a POSIX flock probe")
    def test_the_check_runs_outside_the_run_lock(self):
        probe = ("import fcntl, os, sys\nfd = os.open(sys.argv[1], os.O_RDONLY)\n"
                 "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n")
        script = self.write(os.path.join(self.tmp, "probe.py"), probe)
        self.bind(f"'{sys.executable}' -I '{script}' '{self.bus}'")
        code, out, err = self.done()
        self.assertEqual((code, out.get("check_gate_ran")), (0, True), err)

    def test_a_changed_command_during_the_check_writes_nothing(self):
        task = os.path.join(self.bus, "task-builder.md")
        self.bind(f'echo CHECK_CMD: exit 0 > "{task}"' if sys.platform == "win32" else
                  f"printf '# Build\\nROLE: builder\\nCHECK_CMD: true\\n' > '{task}'")
        code, _, err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("changed while the check gate ran", err)
        self.assert_nothing_written()
        self.assertFalse(os.path.exists(self.state_file))

    def test_correction_during_check_blocks_write_and_retry_skips_check(self):
        self.bind(self.counting(0))
        real = core.run_check_gate

        def correct(cmd):
            result = real(cmd)
            events.append_event(self.bus, "correction", target="builder", data={"text": "Use EUR"})
            return result

        with mock.patch.object(core, "run_check_gate", correct):
            code, _, err = self.done()
        self.assertEqual(code, 2)
        self.assertIn("C1: Use EUR", err)
        self.assertEqual(self.done()[0], 2)
        self.assertEqual(self.runs_seen(), 1)
        self.assertFalse(os.path.exists(self.state_file))
        self.assert_nothing_written()

    def test_a_new_binding_during_the_check_writes_nothing(self):
        self.bind("exit 0")
        real = core.run_check_gate

        def rebind(cmd):
            result = real(cmd)
            self.bind("exit 0", file="task-builder-2.md")
            return result

        with mock.patch.object(core, "run_check_gate", rebind):
            code, _, err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("changed while the check gate ran (builder@2)", err)
        self.assert_nothing_written()

    def test_german_messages(self):
        os.environ["AH01_LANG"] = "de"
        self.bind(self.counting(1), key="PRÜFBEFEHL")
        code, _, err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertEqual(code, 2)
        self.assertIn("Prüf-Gate fehlgeschlagen (Versuch 1/3, Exit 1)", err)
        self.assertIn("Behebe den Fehler", err)
        for _ in range(2):
            code, _, err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertIn("Melde die Blockade mit ah01 --ask oder ah01 --report --status question", err)
        self.bind("exit 0", key="PRÜFBEFEHL", file="task-builder-2.md")
        self.assertEqual(self.main("--report", "--summary", "x", worker_name="builder")[0], 0)
        with open(self.result_path("builder"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.startswith("STATUS: FERTIG\n"))
        self.assertIn("Prüf-Gate bestanden", text)

    def test_help_names_the_gate(self):
        code, out, _ = self.main("--report", "--help")
        self.assertEqual(code, 0)
        self.assertIn("CHECK_CMD:", out)
        self.assertIn("PRÜFBEFEHL:", out)

    def bind_text(self, text, file="task-builder.md"):
        self.task("builder", text, file=file)
        core.bind_task(self.bus, "builder", file, "test")

    def test_an_example_in_fenced_code_never_runs_and_never_hides_the_gate(self):
        example = os.path.join(self.tmp, "example-ran")
        for fence in ("```", "~~~"):
            with self.subTest(fence=fence):
                self.bind_text(f"# Build\nROLE: builder\n{fence}text\nCHECK_CMD: touch '{example}'\n{fence}\n"
                               "CHECK_CMD: exit 7\n")
                code, out, err = self.done("--check", "m::0")
                self.assertEqual((code, out.get("gate_failed"), out.get("exit_code")), (2, True, 7), err)
                self.assertFalse(os.path.exists(example), "the example in the code block ran")
                self.assert_nothing_written()

    def test_an_example_in_an_unclosed_fence_or_indented_code_never_runs(self):
        example = os.path.join(self.tmp, "example-ran")
        for text in (f"# Build\nROLE: builder\n```\nCHECK_CMD: touch '{example}'\n",
                     f"# Build\nROLE: builder\n    CHECK_CMD: touch '{example}'\n",
                     f"# Build\nROLE: builder\n\tCHECK_CMD: touch '{example}'\n"):
            with self.subTest(text=text):
                self.bind_text(text)
                code, out, err = self.done("--check", "m::0")
                self.assertEqual(code, 0, err)
                self.assertNotIn("check_gate", out)
                self.assertFalse(os.path.exists(example))

    def test_an_example_in_a_block_quote_never_runs(self):
        example = os.path.join(self.tmp, "example-ran")
        self.bind_text(f"# Build\nROLE: builder\n> CHECK_CMD: touch '{example}'\n")
        code, out, err = self.done("--check", "m::0")
        self.assertEqual(code, 0, err)
        self.assertNotIn("check_gate", out)
        self.assertFalse(os.path.exists(example), "the quoted example ran")
        os.unlink(self.result_path("builder"))
        self.bind_text(f"# Build\nROLE: builder\n> **CHECK_CMD:** touch '{example}'\nCHECK_CMD: exit 7\n",
                       file="task-builder-2.md")
        code, out, err = self.done("--check", "m::0")
        self.assertEqual((code, out.get("exit_code")), (2, 7), err)
        self.assertFalse(os.path.exists(example), "the quoted example ran")

    def test_a_check_line_after_the_first_section_is_ignored(self):
        example = os.path.join(self.tmp, "example-ran")
        self.bind_text(f"# Build\nROLE: builder\n\n## 1. Ziel\nCHECK_CMD: touch '{example}'\n")
        code, out, err = self.done("--check", "m::0")
        self.assertEqual(code, 0, err)
        self.assertNotIn("check_gate", out)
        self.assertFalse(os.path.exists(example))

    PEM_BODY = ("TESTMARKERAAAAbase64lineONEqwertzuiop0123456789abcdefABCDEF==",
                "TESTMARKERBBBBbase64lineTWOasdfghjkl9876543210ZYXWVUzyxwvu+/",
                "TESTMARKERCCCCbase64lineTHREEyxcvbnm5647382910QWERTYqwerty==")

    def assert_pem_hidden(self, fixture_text):
        fixture = self.write(os.path.join(self.tmp, "pem.txt"), fixture_text)
        self.bind(f'echo before key & type "{fixture}" >&2 & exit 1' if sys.platform == "win32" else
                  f"echo 'before key'; cat '{fixture}' >&2; exit 1")
        code, out, err = self.main("--report", "--summary", "x", "--check", "m::0", "--json", worker_name="builder")
        self.assertEqual(code, 2, err)
        data = json.loads(out)
        code, text_out, text_err = self.main("--report", "--summary", "x", "--check", "m::0", worker_name="builder")
        self.assertEqual(code, 2)
        for stream in (out, err, data["output"], text_out, text_err):
            self.assertNotIn("TESTMARKER", stream)
        self.assertIn("before key", data["output"])
        self.assertIn(core.HANDOVER_REDACTED, data["output"])
        self.assertIn("before key", text_err)
        return data["output"]

    def test_a_whole_private_key_block_is_redacted(self):
        output = self.assert_pem_hidden("-----BEGIN PRIVATE KEY-----\n" + "\n".join(self.PEM_BODY) +
                                        "\n-----END PRIVATE KEY-----\nafter key\n")
        self.assertIn("after key", output, "the lines after the block stay")

    def test_a_cut_private_key_block_is_redacted_to_the_end(self):
        self.assert_pem_hidden("-----BEGIN OPENSSH PRIVATE KEY-----\n" + "\n".join(self.PEM_BODY) + "\n")

    def test_task_refs_with_leading_zeros_share_one_counter(self):
        self.bind("exit 7")
        attempts = [self.done("--task", ref, "--check", "m::0")[1]["attempt"]
                    for ref in ("builder@1", "builder@1", "builder@01", "builder@1")]
        self.assertEqual(attempts, [1, 2, 3, 4])
        self.assertEqual(core.check_gate_key("demo@01", "x"), core.check_gate_key("demo@1", "x"))
        self.assertEqual(core.check_gate_key("demo", "x")["task"], "demo")
        self.assertEqual(core.check_gate_key("not a ref", "x")["task"], "not a ref")
