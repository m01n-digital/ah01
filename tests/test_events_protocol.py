"""Report compatibility, journal behaviour and a real Git merge preview."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from tests.helpers import IsolatedCase
from tests.test_worktree import GitCase
from ah01 import events, protocol as p, runs, worktree


class Reports(IsolatedCase):
    def test_task_references_and_research(self):
        self.assertEqual(p.parse_task_ref("api-x.1_2@3"), ("api-x.1_2", 3))
        self.assertEqual(p.parse_task_ref("api"), ("api", None))
        for bad in ("api@", "@2", "api@-1", "x/y", "x@1@2", "x\n", None):
            with self.assertRaises(ValueError):
                p.parse_task_ref(bad)
        self.assertTrue(p.PROFILE_LINE.match("PRÜFPROFIL: research"))
        self.assertFalse(p.PROFILE_LINE.match("REVIEW PROFILE: research-1"))

    def test_check_command_line(self):
        for line, cmd in (("PRÜFBEFEHL: make test", "make test"), ("CHECK_CMD: pytest -q", "pytest -q"),
                          ("- **Check Command:** npm test", "npm test"), ("check cmd:x", "x"),
                          ("   CHECK_CMD: make", "make")):
            with self.subTest(line=line):
                self.assertEqual(p.CHECK_LINE.match(line).group(1).strip(), cmd)
        for line in ("CHECKCMD: make", "PRÜFPROFIL: code", "the CHECK_CMD: make", "CHECK_CMDS: make",
                     "> **Check Command:** npm test", "> CHECK_CMD: touch x", "- > CHECK_CMD: x",
                     "    CHECK_CMD: make", "\tCHECK_CMD: make", "  \tCHECK_CMD: make"):
            with self.subTest(line=line):
                self.assertIsNone(p.CHECK_LINE.match(line))

    def test_legacy_markers_and_body(self):
        for key, forms in p.STATUS_MARKERS.items():
            for first in forms:
                body = "More\n---\nsummary: still Markdown\n---\n"
                parsed = p.parse_report(first + "\n" + body)
                self.assertEqual((parsed["first_line"], parsed["status_key"]), (first, key))
                self.assertFalse(parsed["has_header"])
                self.assertEqual(parsed["body"], body)
                self.assertEqual(p.validate_report_header(parsed), [])
                self.assertTrue(p.validate_report_header(parsed, strict=True))
        self.assertTrue(p.validate_report_header(p.parse_report("")))
        self.assertEqual(p.parse_report("RÜCKFRAGE: Was?")["status_key"], "question")

    def test_roundtrip(self):
        checks = [dict(cmd='echo "ok"', exit=0, note="done"), dict(cmd="manual", exit=None, note="")]
        fields = dict(task="api@2", summary="Zeile 1\n---\nZeile 3", files=["a: b", "'"], checks=checks,
                      gaps=["offen"], assumptions=["yes"], questions=["a\nb?"])
        for lang in ("de", "en"):
            formatted = p.format_report("done", lang=lang, body="\n## Details\n", **fields)
            self.assertTrue(formatted.startswith(p.marker("done", lang) + "\n---\n"))
            parsed = p.parse_report(formatted)
            self.assertTrue(parsed["has_header"])
            self.assertEqual(parsed["header"], dict(fields, task_name="api", task_rev=2))
            self.assertEqual(parsed["body"], "\n## Details\n")
            self.assertEqual(p.validate_report_header(parsed, strict=True, profile="code"), [])

    def test_aliases_and_yaml_subset(self):
        for checks, gaps, questions in (("geprüft", "lücken", "offen"), ("geprueft", "luecken", "fragen")):
            text = f"""STATUS: ABGENOMMEN
---
Auftrag: abc@12
Kern: |
  eins
  zwei
dateien:
  - abc.md
{checks}:
  - cmd: make check
    exit: 1
    note: 'it''s broken'
{gaps}: ["not deployed"]
annahmen: []
{questions}:
  - when?
---
Details"""
            parsed = p.parse_report(text.replace("\n", "\r\n"))
            self.assertEqual(parsed["errors"], [])
            self.assertEqual(parsed["header"], dict(task="abc@12", task_name="abc", task_rev=12,
                             summary="eins\nzwei", files=["abc.md"], gaps=["not deployed"],
                             checks=[dict(cmd="make check", exit=1, note="it's broken")],
                             assumptions=[], questions=["when?"]))

    def test_validation(self):
        for profile in ("code", "server-live", "web-ui", "app-build", "text", "research"):
            for status in ("done", "approved", "revision", "split", "question"):
                parsed = p.parse_report(p.format_report(status, summary="OK"))
                needs_check = profile not in ("text", "research") and status not in ("split", "question")
                self.assertEqual(bool(p.validate_report_header(parsed, profile=profile, strict=True)), needs_check)
        for block in ("checks:\n  - cmd: x\n    exit: false", "checks: [{}]", "files: bad", "task: x@y",
                      'summary: "broken', "summary: x\nkern: y", "other: x", "summary: " + "x" * 66000,
                      "checks:\n  - cmd: ''", "files: [" + "[" * 2000, "task: a@" + "2" * 5000):
            parsed = p.parse_report(f"STATUS: DONE\n---\n{block}\n---\n")
            self.assertTrue(p.validate_report_header(parsed), block[:30])
        unfinished = p.parse_report("STATUS: DONE\n---\nsummary: x")
        self.assertTrue(unfinished["errors"])
        self.assertIn("summary: x", unfinished["body"])

    def test_bounded_regular_file(self):
        path = Path(self.tmp, "report")
        self.assertIsNone(p.read_report(path))
        path.write_text("STATUS: DONE", encoding="utf-8")
        self.assertIsNone(p.read_report(path, max_bytes=11))
        self.assertEqual(p.read_report(path, max_bytes=12)["status_key"], "done")
        link = Path(self.tmp, "link")
        link.symlink_to(path)
        self.assertIsNone(p.read_report(link))
        fifo = Path(self.tmp, "fifo")
        if hasattr(os, "mkfifo"):
            os.mkfifo(fifo)
            self.assertIsNone(p.read_report(fifo))
        self.assertIsNone(p.read_report(self.tmp))


class Journal(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.bus = Path(self.tmp)
        self.path = Path(events.events_path(self.bus))

    def add(self, kind, **kwargs):
        return events.append_event(self.bus, kind, **kwargs)

    def test_parallel_sequence_and_questions(self):
        self.assertEqual(events.last_seq(self.bus), 0)
        self.assertFalse(self.path.exists())
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i: self.add("ask", actor=str(i)), range(40)))
        records = events.read_events(self.bus)
        self.assertEqual([e["seq"] for e in records], list(range(1, 41)))
        self.assertEqual([e["id"] for e in records], [f"Q{i}" for i in range(1, 41)])
        self.assertEqual(len({e["actor"] for e in records}), 40)
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(events.read_events(self.bus, since_seq=3, limit=2), records[3:5])
        self.assertEqual(events.read_events(self.bus, limit=0), [])
        self.assertIsNone(events.find_answer(self.bus, "Q4"))
        answer = self.add("answer", event_id="Q4", data={"text": "OK"})
        self.assertEqual(events.find_answer(self.bus, "Q4"), answer)
        self.assertEqual(events.open_questions(self.bus), records[:3] + records[4:])
        self.assertEqual(events.read_events(self.bus, types=["answer"]), [answer])
        self.assertEqual(events.last_seq(self.bus), 41)

    def test_separate_writer_processes(self):
        script = ("from ah01 import events; import sys; "
                  "[events.append_event(sys.argv[1], 'correction', actor=sys.argv[2]) for _ in range(5)]")
        writers = [subprocess.Popen([sys.executable, "-B", "-c", script, str(self.bus), str(i)],
                                    env=self.clean_env(AH01_ISOLATED="1")) for i in range(4)]
        self.assertEqual([writer.wait(timeout=20) for writer in writers], [0] * 4)
        records = events.read_events(self.bus)
        self.assertEqual([(e["seq"], e["id"]) for e in records], [(i, f"C{i}") for i in range(1, 21)])

    def test_torn_line_and_explicit_ids(self):
        first = self.add("ask", event_id="Q7")
        with self.path.open("ab") as stream:
            stream.write(b'{"seq":2,"text":"\xc3')
        prefix = self.path.read_bytes()
        self.assertEqual(events.read_events(self.bus), [first])
        second = self.add("ask")
        self.assertEqual((second["seq"], second["id"]), (2, "Q8"))
        self.assertEqual(events.read_events(self.bus), [first, second])
        self.assertTrue(self.path.read_bytes().startswith(prefix))

    def test_refuse_secrets_and_oversized_input_before_append(self):
        self.add("spawn")
        before = self.path.read_bytes()
        for data in ({"nested": [{"password": "example123"}]}, {"text": "ghp_" + "x" * 25},
                     {"text": "x" * (1024 * 1024 + 1)}):
            with self.assertRaises(ValueError) as error:
                self.add("prompt", data=data)
            self.assertNotIn("example123", str(error.exception))
        self.assertEqual(self.path.read_bytes(), before)
        self.add("prompt", data={"password": "example123"}, check_secrets=False)
        self.assertEqual(events.last_seq(self.bus), 2)
        with self.path.open("ab") as stream:
            stream.write(b"x" * (1024 * 1024 + 1))
        with self.assertRaises(ValueError):
            events.read_events(self.bus)

    def test_refuse_unsafe_files(self):
        other = Path(self.tmp, "other")
        other.write_bytes(b"untouched")
        cases = [lambda: self.path.symlink_to(other), lambda: os.link(other, self.path)]
        if hasattr(os, "mkfifo"):
            cases.append(lambda: os.mkfifo(self.path))
        for create in cases:
            create()
            with self.assertRaises((ValueError, OSError)):
                self.add("spawn")
            with self.assertRaises((ValueError, OSError)):
                events.read_events(self.bus)
            self.path.unlink()
        self.assertEqual(other.read_bytes(), b"untouched")

    def test_ack_and_binding(self):
        self.add("task", target="api", task="app@1")
        self.add("ack", actor="api", target="conductor", task="app@1")
        task = self.add("task", target="api", task="app@2",
                        data=dict(task_file="task-api.md", profile="code", attempt=2))
        self.add("ack", actor="other", task="app@2")
        correction = self.add("correction", target="api", task="app@2")
        self.assertEqual(correction["id"], "C1")
        self.add("ack", actor="other", event_id="C1")
        self.assertEqual(events.pending_acks(self.bus), [task, correction])
        self.add("ack", actor="api", task="app@2")
        self.assertEqual(events.pending_acks(self.bus), [correction])
        self.add("ack", actor="api", event_id="C1")
        self.assertEqual(events.pending_acks(self.bus), [])
        self.assertEqual(events.latest_binding(self.bus, "api"), dict(task="app@2", rev=2,
                         task_file="task-api.md", attempt=2, profile="code", ts=task["ts"]))
        self.assertIsNone(events.latest_binding(self.bus, "other"))

    def test_close_newer_version_and_report_settle_pending_acks(self):
        # C-B1: two versions, one ack (for the newest), then close: nothing stays open.
        self.add("task", target="api", task="api@1")
        self.add("report", actor="api", target="conductor", data={"status": "done"})
        self.add("task", target="api", task="api@2")
        self.add("ack", actor="api", target="conductor", task="api@2")
        self.add("report", actor="api", target="conductor", task="api@2", data={"status": "done"})
        correction = self.add("correction", target="api")
        self.assertEqual(events.pending_acks(self.bus), [correction], "api@1 is replaced by api@2")
        self.add("close", actor="conductor", target="api")
        self.assertEqual(events.pending_acks(self.bus), [])
        self.assertEqual(events.handover_snapshot(self.bus)["pending_acks"], [])
        # A report with exactly that version takes it over; another version does not.
        task = self.add("task", target="db", task="db@1")
        self.add("report", actor="db", target="conductor", task="db@2", data={"status": "done"})
        self.add("report", actor="other", target="conductor", task="db@1", data={"status": "done"})
        self.assertEqual(events.pending_acks(self.bus), [task])
        self.add("report", actor="db", target="conductor", task="db@1", data={"status": "done"})
        self.assertEqual(events.pending_acks(self.bus), [])
        # A worker spawned again under the same name after its close has a new open version.
        again = self.add("task", target="api", task="api@3")
        self.assertEqual(events.pending_acks(self.bus), [again])

    def test_answer_is_checked_under_the_append_lock(self):
        # B9: of several concurrent answers to one question exactly one is written.
        question = self.add("ask", actor="api", task="api@1")
        script = ("from ah01 import events; import sys, time\n"
                  "time.sleep(max(0.0, float(sys.argv[3]) - time.time()))\n"
                  "try:\n    events.append_answer(sys.argv[1], 'Q1', sys.argv[2])\nexcept ValueError:\n"
                  "    sys.exit(2)\n")
        start = str(__import__("time").time() + 1.0)
        answers = [subprocess.Popen([sys.executable, "-B", "-c", script, str(self.bus), f"answer {i}", start],
                                    env=self.clean_env(AH01_ISOLATED="1")) for i in range(6)]
        codes = sorted(answer.wait(timeout=30) for answer in answers)
        self.assertEqual(codes, [0] + [2] * 5)
        written = events.read_events(self.bus, types="answer")
        self.assertEqual(len(written), 1)
        self.assertEqual((written[0]["id"], written[0]["target"], written[0]["task"]), ("Q1", "api", "api@1"))
        self.assertEqual(events.open_questions(self.bus), [])
        with self.assertRaisesRegex(ValueError, "already answered"):
            events.append_answer(self.bus, question["id"], "late")
        with self.assertRaisesRegex(ValueError, "No open question"):
            events.append_answer(self.bus, "Q9", "none")
        self.assertEqual(len(events.read_events(self.bus, types="answer")), 1)

    def test_transaction_checks_and_appends_atomically(self):
        self.add("task", target="api", task="api@1")
        with events.transaction(self.bus) as journal:
            self.assertEqual(events.active_task(journal.records, "api")["task"], "api@1")
            verdict = journal.append("verdict", actor="api-check", target="api", data={"status": "revision"})
            self.assertEqual(events.revision_rounds(journal.records, "api"), 1)
        self.assertEqual((verdict["seq"], verdict["id"]), (2, "V1"))
        self.assertEqual(events.read_events(self.bus)[-1], verdict)
        self.add("verdict", actor="x", target="api", task="other@1", data={"status": "revision"})
        self.assertEqual(events.revision_rounds(events.read_events(self.bus), "api"), 2, "a free reference counts")
        self.add("close", target="api")
        self.assertIsNone(events.active_task(events.read_events(self.bus), "api"))

    def test_archive_preserves_only_exact_protocol_names(self):
        run_id, bus = runs.create_run(self.state, "archive")
        runs.write_manifest(bus, {"run_id": run_id, "mode": "team", "status": "active"})
        event = events.append_event(bus, "handover")
        snapshot = events.handover_snapshot(bus)
        Path(bus, p.HANDOVER_STATE_FILE).write_text(json.dumps(snapshot), encoding="utf-8")
        Path(bus, "events.jsonl.bak").write_bytes(b"other")
        result = runs.archive(bus, self.state)
        self.assertIn("events.jsonl", result["kept"])
        self.assertIn("handover-state.json", result["kept"])
        self.assertNotIn("events.jsonl.bak", result["kept"])
        self.assertEqual(events.read_events(bus), [event])
        self.assertEqual(json.loads(Path(bus, p.HANDOVER_STATE_FILE).read_bytes()), snapshot)

    def test_rounds_and_handover(self):
        task = self.add("task", target="api", task="app@1")
        ask = self.add("ask", actor="api")
        report = self.add("report", actor="api")
        for target, ref, status in (("api", "app@1", "revision"), ("api", "app@2", "approved"),
                                    ("other", "app@1", "revision"), ("api", "apple@1", "revision")):
            verdict = self.add("verdict", target=target, task=ref, data={"status": status})
        self.assertEqual(verdict["id"], "V4")
        self.assertEqual(events.review_round(self.bus, "api", "app"), 1)
        self.assertEqual(events.review_round(self.bus, "api"), 2)
        correction = self.add("correction", target="api")
        snapshot = events.handover_snapshot(self.bus)
        self.assertEqual(snapshot, events.handover_snapshot(self.bus, workers=["api"]))
        self.assertEqual(snapshot, dict(last_seq=8, open_questions=[ask], pending_acks=[task, correction],
                         active_bindings={"api": events.latest_binding(self.bus, "api")},
                         recent_reports=[report], recent_corrections=[correction]))
        self.assertEqual(events.handover_snapshot(self.bus, workers=[])["active_bindings"], {})
        self.add("close", target="api")
        self.assertEqual(events.handover_snapshot(self.bus)["active_bindings"], {})


class MergePreview(GitCase):
    def preview(self, *args):
        return self.cli("--worktree", "check", *args, env={"AH01_ISOLATED": "1", "BUS_DIR": self.bus})

    def test_clean_conflict_and_dirty(self):
        runs.write_manifest(self.bus, {"mode": "team"})
        tree = worktree.create(self.bus, "api", self.repo)["path"]
        self.commit_in(tree, "README.txt", "worker\n")
        result = self.preview("api", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), dict(clean=True, branch="ah01/api", base="HEAD",
                         commits_ahead=1, conflicts=[], dirty_files=[], test_changes=[]))
        self.commit_in(self.repo, "README.txt", "local\n")
        self.assertTrue(worktree.check_merge(self.bus, "api", base="HEAD~1")["clean"])
        self.write(os.path.join(tree, "pending file"), "still here")
        self.sh("add", "pending file", cwd=tree)
        self.write(os.path.join(tree, "untracked"), "new")

        def state():
            return (self.head(), self.head(tree), self.sh("count-objects"),
                    [Path(self.sh("rev-parse", "--path-format=absolute", "--git-path", "index", cwd=root)).read_bytes()
                     for root in (tree, self.repo)], self.sh("status", "--porcelain", cwd=tree),
                    Path(tree, "README.txt").read_bytes(), Path(self.repo, "README.txt").read_bytes())

        before = state()
        conflict = self.preview("api", "--base", "main", "--json")
        self.assertEqual(conflict.returncode, 1, conflict.stderr)
        self.assertEqual(json.loads(conflict.stdout), dict(clean=False, branch="ah01/api", base="main",
                         commits_ahead=1, conflicts=["README.txt"], dirty_files=["pending file", "untracked"],
                         test_changes=[]))
        dirty = self.preview("api", "--base", "HEAD~1")
        self.assertEqual(dirty.returncode, 1)
        self.assertIn("Uncommitted: pending file", dirty.stdout)
        self.assertEqual(before, state())

    def test_unknown_missing_detached_and_usage(self):
        runs.write_manifest(self.bus, {"mode": "team"})
        self.assertEqual(self.preview("unknown", "--json").returncode, 1)
        self.assertEqual(self.preview("api", "--base").returncode, 2)
        tree = worktree.create(self.bus, "api", self.repo)["path"]
        with self.assertRaises(worktree.WorktreeError):
            worktree.check_merge(self.bus, "api", base="--help")
        self.sh("switch", "--detach", cwd=tree)
        with self.assertRaises(worktree.WorktreeError):
            worktree.check_merge(self.bus, "api")
        self.sh("worktree", "remove", tree)
        with self.assertRaises(worktree.WorktreeError):
            worktree.check_merge(self.bus, "api")
