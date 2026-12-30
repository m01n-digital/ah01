"""Tests of core.py: bus resolution, registry, question detection, layout plan, option parsing, watch
loop, worker verbs, handover check, quota, start (dry run) and archiving.

Rex is never called: every test passes a FakeAdapter that implements the RexHost methods it needs.
"""
import contextlib
import io
import json
import os
import shutil
import signal
import sys
import sqlite3
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

from tests.helpers import IsolatedCase, worker_grid

from ah01 import config, core, i18n, protocol, runs
from ah01.host_rex import RexHost


# Intercept the last handoff before the agent starts. Windows keeps the current process.
LAUNCH = "ah01.core.pty_main" if sys.platform == "win32" else "os.execv"


class FakeAdapter:
    """The part of RexHost that core.py uses, answered from plain attributes."""

    NAME = "rex"
    TARGET_ID = "BLOCK_ID"

    def __init__(self, bus_dir=None, workers=None, session="session:1", window="window:1",
                 block="block:conductor"):
        self.ctx = {"host": "rex", "session_id": session, "window_id": window, "block_id": block,
                    "bus_dir": bus_dir}
        self.workers = list(workers or [])
        self.tails = {}          # block -> visible lines
        self.states = []         # successive answers of prompt_state, the last one repeats
        self.handover = {"status": "idle", "pending_input": [], "working_visible": False}
        self.protected = {}      # block -> reason
        self.live = None         # None: every listed worker is alive
        self.session_ids = set()  # answer of all_ids, or an Exception to raise
        self.closed, self.prompts, self.keys, self.spawned, self.successors = [], [], [], [], []
        self.observed = 0
        self.on_observe = None
        self.fresh = []          # the fresh flag of every context() call
        self.tab = ""            # name of the Rex tab as the sidebar shows it
        self.on_list = None      # called with the context of a list_workers() call
        self.busy = None         # an exception prompt() raises unless forced (input field holds text)
        self.forced = []         # the force flag of every sent prompt
        self.gone = set()        # blocks Rex proves are gone (block_gone)
        self.gone_error = None   # an exception block_gone raises (a Rex hiccup)
        self.gone_checks = 0

    def no_context(self):
        return "No active Rex session found."

    def context(self, fresh=False):
        self.fresh.append(fresh)
        return dict(self.ctx)

    def start_context(self):
        return dict(self.ctx)

    def tab_name(self, ctx):
        return self.tab

    def list_workers(self, ctx):
        if self.on_list:
            self.on_list(ctx)  # what RexHost.session does after a tab move: it corrects the context
        return [dict(w) for w in self.workers]

    def observe(self, ctx):
        self.observed += 1
        if self.on_observe:
            self.on_observe(self.observed)
        return self.list_workers(ctx)

    def watch_precondition(self, ctx, targets):
        return None

    def read(self, ctx, block_id, lines=40):
        rows = list(self.tails.get(block_id, []))
        return rows[-lines:] if lines else rows

    @staticmethod
    def is_raw_id(target):
        return target.startswith("block:")

    def live_ids(self, ctx):
        return set(self.live) if self.live is not None else {w["block_id"] for w in self.workers}

    def all_ids(self, session_id):
        if isinstance(self.session_ids, Exception):
            raise self.session_ids
        return set(self.session_ids)

    def protection_reason(self, ctx, block_id, previous_conductor=False):
        return self.protected.get(block_id)

    def close(self, ctx, block_id):
        self.closed.append(block_id)

    def send_keys(self, ctx, block_id, keys):
        self.keys.append((block_id, list(keys)))

    def prompt(self, ctx, block_id, text, force=False):
        if self.busy is not None and not force:
            raise self.busy
        self.prompts.append((block_id, text))
        self.forced.append(force)

    def prompt_state(self, ctx, block_id, text=""):
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if isinstance(state, Exception):
            raise state
        return dict(state)

    @staticmethod
    def prompt_transition(before, after):
        if after.get("status") == "working" and before.get("status") != "working":
            return "status record changed to working"
        return None

    def handover_state(self, ctx, block_id):
        if block_id in self.gone:
            raise core.HostError(f"block {block_id} not found")
        return dict(self.handover)

    def block_gone(self, own_block, old_block):
        self.gone_checks += 1
        if self.gone_error is not None:
            raise self.gone_error
        return old_block in self.gone

    def spawn(self, ctx, **kwargs):
        self.spawned.append(kwargs)
        if kwargs["dry"]:
            return {"block_id": None, "dry_run": True, "host_argv": ["rex", "split"]}
        return {"block_id": "block:new", "prompt_sent": bool(kwargs["prompt"])}

    def successor(self, ctx, **kwargs):
        self.successors.append(kwargs)
        if kwargs["dry"]:
            return {"block_id": None, "dry_run": True, "host_argv": ["rex", "split"]}
        return {"block_id": "block:next"}

    def start_environment(self, ctx, launcher, worker):
        os.environ.update(REX_SESSION=ctx["session_id"], REX_WINDOW_ID=ctx["window_id"],
                          REX_BLOCK=ctx["block_id"], AH01_ENV="1")
        core.set_role(os.environ, worker, ctx.get("mode", "team"))

    def start_mark(self, ctx, worker, folder):
        pass

    def status_sync(self, worker_mode):
        return None


def worker(name, block=None, status="working", **extra):
    info = {"block_id": block or f"block:{name}", "window_id": "window:1", "name": name, "label": name,
            "agent": "claude", "agent_status": status, "blocked_kind": "", "state_change_seq": 1,
            "completion_seq": 1, "revision": 1}
    info.update(extra)
    return info


class CoreCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self._handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}

    def tearDown(self):
        for sig, handler in self._handlers.items():
            signal.signal(sig, handler)
        super().tearDown()

    def make_run(self, slug="demo", **fields):
        """A real run directory with manifest. Returns (run_id, bus_dir)."""
        run_id, bus_dir = runs.create_run(self.state, slug)
        ctx = {"session_id": "session:1", "window_id": "window:1", "block_id": "block:conductor"}
        manifest = runs.new_manifest(run_id, slug, slug, None, ctx, self.tmp, "claude", time.time())
        manifest.update(conductor_pid=None)
        manifest.update(fields)
        runs.write_manifest(bus_dir, manifest)
        return run_id, bus_dir

    def configure(self, text):
        self.write(self.config_file, text)

    def run_json(self, func, *args, **kwargs):
        """Calls func, returns (exit code or return value, parsed stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = func(*args, **kwargs)
            except SystemExit as exc:
                code = exc.code
        text = out.getvalue()
        return code, (json.loads(text) if text.strip() else None), err.getvalue()


class BusAndRegistry(CoreCase):
    def test_explicit_bus_wins(self):
        os.environ["BUS_DIR"] = "/somewhere/inherited"
        self.assertEqual(core.resolve_bus_dir(explicit="/explicit"), "/explicit")

    def test_inherited_bus(self):
        os.environ["BUS_DIR"] = "/somewhere/inherited"
        self.assertEqual(core.resolve_bus_dir(window_id="window:1"), "/somewhere/inherited")

    def test_binding_of_the_window(self):
        run_id, bus_dir = self.make_run()
        runs.write_binding(self.state, "window:1", run_id, bus_dir, "session:1")
        self.assertEqual(core.resolve_bus_dir(window_id="window:1"), bus_dir)
        self.assertIsNone(core.resolve_bus_dir(window_id="window:2"))

    def test_no_run(self):
        self.assertIsNone(core.resolve_bus_dir())
        self.assertIsNone(core.resolve_bus_dir(window_id="window:9"))
        self.assertFalse(os.path.exists(self.state), "resolving a bus creates nothing")

    def test_registry_update_and_dry_run(self):
        _, bus_dir = self.make_run()
        self.assertTrue(core.registry_update(bus_dir, lambda reg: reg.update({"block:a": {"name": "a"}})))
        self.assertEqual(core.registry_load(bus_dir), {"block:a": {"name": "a"}})
        self.assertTrue(os.path.isfile(os.path.join(bus_dir, ".runtime", "workers.json")))
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertFalse(core.registry_update(bus_dir, lambda reg: reg.clear()))
        self.assertEqual(core.registry_load(bus_dir), {"block:a": {"name": "a"}})

    def test_run_open(self):
        _, bus_dir = self.make_run()
        self.assertTrue(core.run_open(bus_dir))
        runs.update_manifest(bus_dir, status="archived")
        self.assertFalse(core.run_open(bus_dir))
        self.assertFalse(core.run_open(None))

    def test_roles_and_labels(self):
        env = {"AH01_CONDUCTOR": "1", "AH01_WORKER": "old"}
        core.set_role(env, "", "solo")
        self.assertEqual(env, {"AH01_SOLO": "1"})
        core.set_role(env, "builder")
        self.assertEqual(env, {"AH01_WORKER": "builder"})
        env["AH01_SOLO"] = "1"
        core.set_role(env, "")
        self.assertEqual(env, {"AH01_CONDUCTOR": "1"})
        for label in ("board", "Board", "Gallery", "ah01", "ah01 · release", "conductor", "Dirigent"):
            self.assertTrue(core.is_reserved(label), label)
        for label in ("", "builder", "ah01-reviewer", "boarding"):
            self.assertFalse(core.is_reserved(label), label)
        self.assertTrue(core.is_conductor_label("ah01 · topic · ●builder"))
        self.assertFalse(core.is_conductor_label("ah01x"))

    def test_belongs_to_run(self):
        _, bus_dir = self.make_run()
        self.write(os.path.join(bus_dir, "task-scout.md"), "# task\n")
        self.assertTrue(core.belongs_to_run({"block_id": "block:a"}, {"block:a": {}}, bus_dir))
        self.assertTrue(core.belongs_to_run({"block_id": "block:x", "name": "scout"}, {}, bus_dir))
        self.assertFalse(core.belongs_to_run({"block_id": "block:x", "name": "other"}, {}, bus_dir))


class Questions(CoreCase):
    def test_protocol_word_in_both_languages(self):
        for word in protocol.QUESTION_WORDS:
            digest, labels = core.find_question(["some output", f"{word}: which database?"])
            self.assertIsNotNone(digest, word)
            self.assertIn("QUESTION", labels)
            self.assertIsNotNone(core.find_question(["text", f"## {word}"])[0], word)

    def test_codex_trust_dialog(self):
        option = "› 1. Trust and continue"
        for title in ("Trust this folder?", "Trust this directory?"):
            self.assertTrue(core.find_question([title])[0])
            self.assertIn("Trust this folder", core.find_question(["```", title, option])[1])
            for sample in ([f"The dialog asks {title}"], [f'"{title}"'], [f"`{option}`"],
                           ["```", title, option, "```"], ["```", title]):
                self.assertEqual(core.find_question(sample), (None, []), sample)
        for marker in ("›", "❯", "●", "▸", "▶"):
            row = f"{marker} 1. Trust and continue"
            self.assertTrue(core.find_question([row])[0])
            self.assertTrue(core.find_question(["```", row])[0])

    def test_codex_update_dialog(self):
        screen = ["✨ Update available! 0.172.0 -> 0.177.1", "",
                  "› 1. Update now (runs `brew upgrade --cask codex`)", "  2. Skip", "  3. Skip until next version",
                  "", "Press enter to continue"]
        digest, labels = core.find_question(screen)
        self.assertIsNotNone(digest)
        self.assertIn("Update available!", labels)
        self.assertIn("Skip until next version", labels)
        for sample in (["The new release notes say Update available! for codex."],
                       ["Choose `Skip until next version` in the dialog."],
                       ['He wrote "Update available!" in the README.']):
            self.assertEqual(core.find_question(sample), (None, []), sample)

    def test_codex_update_dialog_needs_its_whole_context(self):
        """Quoted or explaining lines are no dialog, and head or option alone are none either."""
        for sample in (["> Update available! is the English heading."],
                       ["- Skip until next version is the third option."],
                       ["> Update available! is the English heading.", "- Skip until next version is the third option."],
                       ["* Update available! means a newer Codex exists.", "> 1. Update now", "> 3. Skip until next version"],
                       ["✨ Update available! 0.172.0 -> 0.177.1", "", "Press enter to continue"],
                       ["  3. Skip until next version"],
                       ["› 1. Update now", "  3. Skip until next version", "✨ Update available! 0.172.0 -> 0.177.1"]):
            self.assertEqual(core.find_question(sample), (None, []), sample)
        dialog = ["✨ Update available! 0.172.0 -> 0.177.1", "",
                  "› 1. Update now (runs `brew upgrade --cask codex`)", "  2. Skip", "  3. Skip until next version"]
        digest, labels = core.find_question(["Earlier: > Update available! was quoted."] + dialog)
        self.assertIsNotNone(digest)
        self.assertIn("Update available!", labels)
        self.assertIn("Update now", labels)
        self.assertIn("Skip until next version", labels)
        # Below a code fence that is still open the real dialog counts, quoted dialog text does not.
        self.assertIsNotNone(core.find_question(["```", "> Update available! (quoted)"] + dialog)[0])
        self.assertEqual(core.find_question(["```", "Update available!", "Skip until next version"]), (None, []))

    def test_codex_update_dialog_rejects_english_explanations(self):
        """Prose behind head or option words is no dialog; real head and option shapes stay one."""
        explanation = ["Update available! is the heading Codex displays.", "",
                       "1. Update now starts the package-manager command.",
                       "2. Skip dismisses the prompt for this session.",
                       "3. Skip until next version hides the prompt until a newer release."]
        self.assertEqual(core.find_question(explanation), (None, []))
        self.assertEqual(core.find_question(["```"] + explanation), (None, []))
        options = ["› 1. Update now (runs `brew upgrade --cask codex`)", "  2. Skip", "  3. Skip until next version"]
        real_head = "✨ Update available! 0.172.0 -> 0.177.1"
        # Explaining head + real options, real head + explaining options: no match.
        self.assertEqual(core.find_question([explanation[0], ""] + options), (None, []))
        self.assertEqual(core.find_question([real_head, "", explanation[2], explanation[4]]), (None, []))
        self.assertEqual(core.find_question([real_head, "", "  1. Update now (see the docs) first", "  3. Skip until next version (x)"]),
                         (None, []))
        # Real shapes: head alone or with versions (-> or →), option with and without "(runs ...)", frames.
        for head in ("Update available!", "✨ Update available! 0.172.0 -> 0.177.1", "Update available! 0.172.0 → 0.177.1",
                     "│ ✨ Update available! v0.172.0 -> v0.177.1 │"):
            for dialog in (options, ["  1. Update now", "  3. Skip until next version"],
                           ["│ › 1. Update now │", "│   3. Skip until next version │"]):
                digest, labels = core.find_question([head, ""] + dialog)
                self.assertIsNotNone(digest, (head, dialog))
                self.assertIn("Update available!", labels)
                self.assertIn("Update now" if "Update now" in dialog[0] else "Skip until next version", labels)
                if "›" in dialog[0]:  # below an open fence the dialog needs its selection marker
                    self.assertIsNotNone(core.find_question(["```", "> quoted", head, ""] + dialog)[0], (head, dialog))

    def test_codex_0172_modal_head_without_exclamation(self):
        """The real 0.172.0 modal head has no "!"; bare heads and loose option brackets stay no dialog."""
        modal = ["Update available · 0.0.0 → 9.9.9", "",
                 "› 1. Update now (runs `brew upgrade --cask codex`)", "  2. Skip", "  3. Skip until next version", "",
                 "Press enter to continue"]
        for tail in (modal, ["```"] + modal, ["```", "> quoted"] + modal):
            digest, labels = core.find_question(tail)
            self.assertIsNotNone(digest, tail)
            self.assertIn("Update available!", labels)
        for head in ("Update available · 0.0.0 -> 9.9.9", "✨ Update available! · 0.0.0 => 9.9.9", "✨ Update available!"):
            self.assertIsNotNone(core.find_question([head, ""] + modal[2:5])[0], head)
        review = ["Update available!", "", "1. Update now (recommended)", "2. Skip (for this session)",
                  "3. Skip until next version (dismiss reminders)"]
        self.assertEqual(core.find_question(review), (None, []))
        self.assertEqual(core.find_question(["```"] + review), (None, []))
        self.assertEqual(core.find_question(["Update available", ""] + modal[2:5]), (None, []))
        self.assertEqual(core.find_question(["Update available", "", "  1. Update now", "  3. Skip until next version"]),
                         (None, []))

    def test_quoted_word_is_no_question(self):
        self.assertEqual(core.find_question(["Put `QUESTION: ...` at the top of the report."]), (None, []))
        self.assertEqual(core.find_question(['The rule says "Do you want to proceed" is a prompt.']), (None, []))

    def test_closed_code_fence_masks_the_dialog_text(self):
        tail = ["Here is the script:", "```", "read -p 'Do you want to continue? [y/N]'", "```", "Done."]
        self.assertEqual(core.find_question(tail), (None, []))

    def test_open_fence_ends_at_a_real_dialog(self):
        quoted = ["```", "echo 'Do you want to continue?'", "still streaming"]
        self.assertIsNone(core.find_question(quoted)[0])
        dialog = quoted + ["Do you want to run this command?", "❯ 1. Yes", "  2. No"]
        digest, labels = core.find_question(dialog)
        self.assertIsNotNone(digest)
        self.assertIn("Do you want to", labels)

    def test_ticking_status_line_does_not_change_the_fingerprint(self):
        def screen(seconds, target):
            return [f"• Working ({seconds}s • esc to interrupt)", "", f"Do you want to deploy {target}?",
                    "❯ 1. Yes", "  2. No"]

        first = core.find_question(screen(12, "release-1"))[0]
        self.assertEqual(first, core.find_question(screen(47, "release-1"))[0])
        self.assertNotEqual(first, core.find_question(screen(12, "release-2"))[0])

    def test_result_info_reads_markers_of_both_languages(self):
        _, bus_dir = self.make_run()
        cases = {"STATUS: DONE": "done", "STATUS: FERTIG": "done", "**STATUS: APPROVED**": "approved",
                 "STATUS: ABGENOMMEN": "approved", "STATUS: REVISION NEEDED": "revision",
                 "STATUS: NACHBESSERUNG NÖTIG": "revision", "STATUS: SPLIT RECOMMENDED": "split",
                 "QUESTION: which one?": "question", "# RÜCKFRAGE": "question"}
        for line, key in cases.items():
            self.write(os.path.join(bus_dir, "result-w.md"), f"\n{line}\n\nbody\n")
            info = core.result_info(bus_dir, "w")
            self.assertEqual(info["status_key"], key, line)
            self.assertEqual(info["question"], key == "question", line)
            self.assertEqual(info["first_line"], line)
        self.assertEqual(core.result_info(bus_dir, "missing")["exists"], False)
        self.assertIsNone(core.result_info(bus_dir, ""))


class ClaudeCatalog(CoreCase):
    def setUp(self):
        super().setUp()
        self.config_dir = os.environ["CLAUDE_CONFIG_DIR"]
        self.folder = os.path.join(self.config_dir, "cache", "model-catalog")
        self.write(os.path.join(self.config_dir, "settings.json"), json.dumps({
            "model": "opus", "effortLevel": "xhigh",
            "modelSettings": {"claude-opus-5-5": {"effortLevel": "medium"},
                              "claude-opus-5-6": {"effortLevel": "high"},
                              "opus": {"effortLevel": "max"}},
        }))

    def catalog(self, name, models, fetched=1, targets=None, surface="cc"):
        config = {"models": models, "provider_alias_targets": targets or {}}
        data = {"version": 2, "fetchedAt": fetched, "catalog": {"surface": surface, "config": config}}
        return self.write(os.path.join(self.folder, name), json.dumps(data))

    def test_only_active_models_then_aliases_with_settings_overrides(self):
        self.catalog("account-cc.json", [
            {"id": "claude-opus-5-6", "name": " Opus 5.6 ", "section": "main", "disabled": None,
             "description": " x" * 100, "runtime": {"family": "opus", "default_effort": "medium",
                                                    "effort_levels": ["xhigh", "high", "max", "high"]}},
            {"id": "claude-fable-5-2", "section": "main", "runtime": {"default_effort": "medium"}},
            {"id": "claude-opus-5-5", "section": "overflow", "runtime": {"family": "opus"}},
            {"id": "old", "section": "deprecated"}, {"id": "off", "section": "main", "disabled": True},
        ], targets={"fable": {"default": "claude-fable-5-2"}})
        report = core.models_report()["claude"]
        models = report["models"]
        self.assertEqual([m["slug"] for m in models], ["claude-opus-5-6", "claude-fable-5-2",
                                                      "fable", "opus", "sonnet", "haiku"])
        self.assertEqual(report["source"], "model-catalog")
        self.assertEqual(report["aliases"], {"opus": "claude-opus-5-6", "fable": "claude-fable-5-2"})
        self.assertEqual(models[0]["display_name"], "Opus 5.6")
        self.assertEqual(models[0]["description"], (" x" * 100).strip()[:core.MODEL_DESCRIPTION_MAX].rstrip())
        self.assertEqual(models[0]["family"], "opus")
        self.assertEqual(models[0]["default_effort"], "high")
        self.assertEqual(models[0]["efforts"], ["high", "xhigh", "max", "ultra"])
        self.assertEqual(models[1]["default_effort"], "medium")
        self.assertEqual(models[2]["resolves_to"], "claude-fable-5-2")
        self.assertEqual(models[3]["resolves_to"], "claude-opus-5-6")
        self.assertEqual(models[3]["efforts"], models[0]["efforts"])
        self.assertEqual(models[3]["default_effort"], "max")
        self.assertNotIn("resolves_to", models[4])

    def test_no_catalog_lists_only_aliases_even_with_versioned_settings(self):
        report = core.models_report()["claude"]
        self.assertEqual([m["slug"] for m in report["models"]], ["fable", "opus", "sonnet", "haiku"])
        self.assertEqual(report["source"], "aliases")
        self.assertEqual(report["default_model"], "opus")
        self.assertEqual(report["default_effort"], "xhigh")
        self.assertEqual(report["models"][1]["default_effort"], "max")

    def test_latest_valid_catalog_by_fetch_then_mtime(self):
        for name, fetched, modified in (("old", 1, 300), ("same", 2, 100), ("latest", 2, 200)):
            path = self.catalog(name + "-cc.json", [{"id": name}], fetched)
            os.utime(path, (modified, modified))
        for name in ("other.badges.json", "published-floor.json", "ignore.txt"):
            self.catalog(name, [{"id": "ignored"}], 9)
        self.catalog("web.json", [{"id": "other"}], 9, surface="web")
        self.catalog("inactive.json", [{"id": "off", "disabled": True}], 9)
        self.write(os.path.join(self.folder, "broken.json"), "{")
        self.catalog("large.json", [{"id": "large", "name": "x" * core.MODELS_CACHE_MAX_BYTES}], 9)
        target = self.catalog("target.txt", [{"id": "linked"}], 9)
        os.symlink(target, os.path.join(self.folder, "linked-cc.json"))
        if hasattr(os, "mkfifo"):
            os.mkfifo(os.path.join(self.folder, "fifo.json"))
        self.assertEqual(core.claude_catalog()[0][0]["slug"], "latest")

    def test_invalid_fetch_times_and_unusable_catalogs_fall_back_to_aliases(self):
        for index, value in enumerate((True, float("inf"), float("nan"), "123", None)):
            self.catalog(f"{index}-cc.json", [{"id": "bad"}], value)
        self.catalog("empty.json", [{"id": "old", "section": "overflow"}])
        self.write(os.path.join(self.folder, "malformed.json"), '{"catalog": {"config": []}}')
        self.assertIsNone(core.claude_catalog())
        self.assertEqual(core.models_report()["claude"]["source"], "aliases")

    def test_renamed_catalog_deduplication_and_provider_precedence(self):
        config = {"models": [None, {"id": " "}, {"id": 5}, {"id": "old", "section": "overflow"},
                             {"id": "first", "runtime": {"family": "opus", "effort_levels": ["high", "bad"]}},
                             {"id": "next", "runtime": {"family": "opus", "effort_levels": ["low"]}},
                             {"id": "next"}, {"id": "opus", "runtime": []}],
                  "provider_alias_targets": {"opus": {"default": "next"}}}
        self.write(os.path.join(self.folder, "renamed.json"), json.dumps({"catalog": {"config": config}}))
        report = core.models_report()["claude"]
        self.assertEqual([m["slug"] for m in report["models"]], ["first", "next", "opus", "fable", "sonnet", "haiku"])
        self.assertEqual(report["aliases"], {"opus": "next"})
        self.assertEqual(report["models"][0]["efforts"], ["high"])
        self.assertEqual(report["models"][1]["efforts"], ["low"])

    def test_unknown_effort_levels_only_fall_back_when_none_are_known(self):
        self.catalog("account-cc.json", [
            {"id": "mixed", "runtime": {"effort_levels": ["xhigh", "new", "low"]}},
            {"id": "unknown", "runtime": {"effort_levels": ["new"]}},
        ])
        models, _ = core.claude_catalog()
        self.assertEqual(models[0]["efforts"], ["low", "xhigh", "ultra"])
        self.assertEqual(models[1]["efforts"], list(core.EFFORTS))

    def test_settings_symlink_preserves_defaults_and_model_effort(self):
        self.catalog("account-cc.json", [{"id": "claude-opus-5-6", "runtime": {"default_effort": "medium"}}])
        settings = os.path.join(self.config_dir, "settings.json")
        target = os.path.join(self.tmp, "dotfiles", "settings.json")
        os.makedirs(os.path.dirname(target))
        os.rename(settings, target)
        os.symlink(target, settings)
        report = core.models_report()["claude"]
        self.assertEqual(report["default_model"], "opus")
        self.assertEqual(report["default_effort"], "xhigh")
        self.assertEqual(report["models"][0]["default_effort"], "high")

    def test_config_dir_symlink_preserves_catalog_and_settings(self):
        self.catalog("account-cc.json", [{"id": "claude-opus-5-6", "runtime": {"family": "opus"}}])
        link = os.path.join(self.tmp, "linked-config")
        os.symlink(self.config_dir, link)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": link}):
            report = core.models_report()["claude"]
        self.assertEqual(report["source"], "model-catalog")
        self.assertEqual(report["aliases"]["opus"], "claude-opus-5-6")
        self.assertEqual(report["models"][0]["default_effort"], "high")
        self.assertEqual(report["default_model"], "opus")

    def test_catalog_directory_links_are_not_followed(self):
        self.catalog("real.json", [{"id": "linked"}])
        for subdir in ("cache", "cache/model-catalog"):
            root = os.path.join(self.tmp, "linked-" + os.path.basename(subdir))
            os.makedirs(os.path.join(root, os.path.dirname(subdir)), exist_ok=True)
            os.symlink(os.path.join(self.config_dir, subdir), os.path.join(root, subdir))
            self.assertIsNone(core.claude_catalog(root))


class ModelDescriptions(CoreCase):
    def models(self, entries):
        folder = os.environ["CODEX_HOME"]
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "models_cache.json"), "w", encoding="utf-8") as handle:
            json.dump({"models": entries}, handle)
        report = core.models_report()
        return {m["slug"]: m for m in report["codex"]["models"]}

    def test_description_of_models_cache_is_passed_through_and_trimmed(self):
        models = self.models([
            {"slug": "a", "display_name": "A", "description": "  Fast and cheap.  ",
             "supported_reasoning_levels": [{"effort": "low"}], "visibility": "list"},
            {"slug": "long", "description": "x" * 500},
        ])
        self.assertEqual(models["a"], {"slug": "a", "display_name": "A", "efforts": ["low"],
                                       "description": "Fast and cheap."})
        self.assertEqual(len(models["long"]["description"]), core.MODEL_DESCRIPTION_MAX)

    def test_description_cut_at_a_space_has_no_trailing_space(self):
        text = "a" * (core.MODEL_DESCRIPTION_MAX - 1) + " wort"
        models = self.models([{"slug": "cut", "description": text}])
        self.assertEqual(models["cut"]["description"], "a" * (core.MODEL_DESCRIPTION_MAX - 1))

    def test_empty_or_missing_description_is_left_out(self):
        models = self.models([{"slug": "none"}, {"slug": "empty", "description": "  "},
                              {"slug": "number", "description": 5}, {"slug": "null", "description": None}])
        for slug, model in models.items():
            with self.subTest(slug=slug):
                self.assertNotIn("description", model)
                self.assertEqual(set(model), {"slug", "display_name", "efforts"})


class Layout(CoreCase):
    @staticmethod
    def rect(x, y, w, h):
        return {"x": x, "y": y, "w": w, "h": h}

    def test_worker_sequence_with_and_without_board(self):
        for board in (True, False):
            first = ("b", "below", 0.75) if board else ("c", "right", 0.35)
            expected = (first, ("w1", "below", 0.5), ("w2", "below", 0.5),
                        ("w1", "right", 0.5), ("w2", "right", 0.5), ("w3", "right", 0.5),
                        ("w3", "below", 0.5), ("w6", "below", 0.5))
            for count, split in enumerate(expected):
                with self.subTest(board=board, existing=count):
                    plan = core.plan_split(worker_grid(count, board), "c", "b" if board else None)
                    self.assertEqual((plan["anchor"], plan["direction"], plan["new_share"]), split)
                    self.assertEqual(plan["kind"], "standard")
                    self.assertEqual(plan["equalize"], [("w1", "w2", 0.6667)] if count == 2 else [])

    def test_inserting_gallery_before_or_after_workers_keeps_worker_rows(self):
        self.assertEqual(core.plan_split(worker_grid(0, False), "c", what="gallery")["new_share"], 0.35)
        for count in range(7):
            rects = worker_grid(count)
            plan = core.plan_split(rects, "c", "b", what="gallery")
            if 1 <= count <= 3:
                self.assertEqual((plan["anchor"], plan["direction"]), ("w1", "above"))
                remaining = 0.75
                for i, (upper, lower, share) in enumerate(plan["equalize"], 1):
                    self.assertEqual((upper, lower), (f"w{i}", f"w{i + 1}"))
                    rects[upper]["h"] = remaining * (1 - share)
                    remaining *= share
                rects[f"w{count}"]["h"] = remaining
                height = rects["w1"]["h"] * plan["new_share"]
                self.assertAlmostEqual(height, 0.28, places=3)
                rects["g"] = dict(rects["w1"], h=height)
                rects["w1"]["h"] -= height
                y = 0.25 + height
                for i in range(1, count + 1):
                    worker = rects[f"w{i}"]
                    worker["y"] = y
                    self.assertAlmostEqual(worker["h"], 0.47 / count, places=3)
                    y += worker["h"]
                self.assertEqual(rects["b"]["h"], 0.25)
            else:
                self.assertEqual((plan["anchor"], plan["direction"]), ("b", "below"))
                share = plan["new_share"]
                self.assertEqual(share, 0.5 if count else 0.75)
                height = rects["b"]["h"]
                rects["b"]["h"] = height * (1 - share)
                rects["g"] = dict(rects["b"], y=rects["b"]["h"], h=height * share)
            next_worker = core.plan_split(rects, "c", "b", gallery="g")
            if not count:
                self.assertAlmostEqual(rects["g"]["h"] * (1 - next_worker["new_share"]), 0.28, places=3)
            ordinary = core.plan_split(worker_grid(count), "c", "b")
            self.assertEqual(next_worker["anchor"], ordinary["anchor"] if count else "g")
            self.assertEqual(next_worker["direction"], ordinary["direction"])
            self.assertEqual(next_worker["kind"], "standard")
            self.assertGreaterEqual(rects["c"]["w"], 0.60)

    def test_refill_after_closing_a_tile_or_a_whole_row(self):
        rects = worker_grid(6)
        del rects["w4"]
        rects["w1"]["w"] = 0.35
        refill = core.plan_split(rects, "c", "b")
        self.assertEqual((refill["anchor"], refill["direction"], refill["kind"]), ("w1", "right", "standard"))
        del rects["w1"]
        for b in ("w2", "w5", "w3", "w6"):
            rects[b].update(y=0.25 if b in ("w2", "w5") else 0.625, h=0.375)
        grow = core.plan_split(rects, "c", "b")
        self.assertEqual((grow["anchor"], grow["direction"], grow["kind"]), ("w3", "below", "standard"))

    def test_custom_geometry_is_only_appended_to(self):
        for block, changes in (("b", {"w": 0.175}), ("w1", {"w": 0.1}),
                               ("w5", {"x": 0.75, "w": 0.25}), ("w4", {"y": 0.35})):
            rects = worker_grid(6)
            rects[block].update(changes)
            self.assertEqual(core.plan_split(rects, "c", "b")["kind"], "manual", block)
        rects = worker_grid(6)
        rects["w1"]["w"] /= 2
        rects["extra"] = dict(rects["w1"], x=0.65 + rects["w1"]["w"])
        self.assertEqual(core.plan_split(rects, "c", "b")["kind"], "manual")
        self.assertEqual(self.board_plan(worker_grid(4, board=False)), ("w4", "above", 0.5, "manual"))

    def test_first_worker_goes_right_of_the_conductor(self):
        plan = core.plan_split({"c": self.rect(0, 0, 1, 1)}, "c")
        self.assertEqual((plan["anchor"], plan["direction"], plan["new_share"], plan["kind"]),
                         ("c", "right", 0.35, "standard"))

    def test_first_worker_below_the_board(self):
        rects = {"c": self.rect(0, 0, 0.65, 1), "b": self.rect(0.65, 0, 0.35, 1)}
        plan = core.plan_split(rects, "c", board="b")
        self.assertEqual((plan["anchor"], plan["direction"], plan["new_share"]), ("b", "below", 0.75))

    def test_equal_stack_is_equalized(self):
        rects = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 0.5),
                 "w2": self.rect(0.65, 0.5, 0.35, 0.5)}
        plan = core.plan_split(rects, "c")
        self.assertEqual((plan["anchor"], plan["direction"], plan["new_share"], plan["kind"]),
                         ("w2", "below", 0.5, "standard"))
        self.assertEqual(plan["equalize"], [("w1", "w2", 0.6667)])

    def test_unequal_stack_is_left_alone(self):
        rects = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 0.7),
                 "w2": self.rect(0.65, 0.7, 0.35, 0.3)}
        self.assertEqual(core.plan_split(rects, "c")["equalize"], [])

    def test_manual_layout_only_appends(self):
        # Conductor on the right: rearranged by hand, the worker goes below the rightmost column's last block.
        rects = {"c": self.rect(0.5, 0, 0.5, 1), "x": self.rect(0, 0, 0.5, 1)}
        plan = core.plan_split(rects, "c")
        self.assertEqual((plan["anchor"], plan["direction"], plan["kind"]), ("x", "below", "manual"))
        # Narrow conductor with blocks only to its left: a split to the right would push it below 60 %.
        rects = {"c": self.rect(0.4, 0, 0.6, 1), "x": self.rect(0, 0, 0.4, 1)}
        self.assertEqual(core.plan_split(rects, "c")["kind"], "manual")

    def board_plan(self, rects, **kwargs):
        plan = core.plan_split(rects, "c", what="board", **kwargs)
        self.assertEqual(plan["equalize"], [])   # the board never rearranges the workers
        return plan["anchor"], plan["direction"], plan["new_share"], plan["kind"]

    def test_board_next_to_a_lone_conductor_takes_the_right_column(self):
        self.assertEqual(self.board_plan({"c": self.rect(0, 0, 1, 1)}), ("c", "right", 0.35, "standard"))
        self.assertEqual(self.board_plan({}), ("c", "right", 0.35, "standard"))

    def test_board_goes_on_top_of_the_right_column_with_a_quarter_of_its_height(self):
        one = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 1)}
        self.assertEqual(self.board_plan(one), ("w1", "above", 0.25, "standard"))
        two = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 0.5),
               "w2": self.rect(0.65, 0.5, 0.35, 0.5)}
        self.assertEqual(self.board_plan(two), ("w1", "above", 0.5, "standard"))   # 25 % of the column
        uneven = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 0.8),
                  "w2": self.rect(0.65, 0.8, 0.35, 0.2)}
        self.assertEqual(self.board_plan(uneven), ("w1", "above", 0.3125, "standard"))
        three = {"c": self.rect(0, 0, 0.65, 1), "w1": self.rect(0.65, 0, 0.35, 0.34),
                 "w2": self.rect(0.65, 0.34, 0.35, 0.33), "w3": self.rect(0.65, 0.67, 0.35, 0.33)}
        self.assertEqual(self.board_plan(three), ("w1", "above", 0.5, "standard"))  # never more than half a block

    def test_board_in_a_layout_rearranged_by_hand_is_only_appended_on_top(self):
        # Conductor on the right: the board goes on top of the rightmost column of the other blocks.
        moved = {"c": self.rect(0.5, 0, 0.5, 1), "x": self.rect(0, 0, 0.5, 0.5), "y": self.rect(0, 0.5, 0.5, 0.5)}
        self.assertEqual(self.board_plan(moved), ("x", "above", 0.5, "manual"))
        # Two columns right of the conductor: the rightmost one, its topmost block.
        columns = {"c": self.rect(0, 0, 0.5, 1), "m": self.rect(0.5, 0, 0.25, 1), "r": self.rect(0.75, 0, 0.25, 1)}
        self.assertEqual(self.board_plan(columns), ("r", "above", 0.25, "manual"))
        # A narrow conductor with blocks only to its left: it is never split below 60 %.
        narrow = {"c": self.rect(0.4, 0, 0.6, 1), "x": self.rect(0, 0, 0.4, 1)}
        self.assertEqual(self.board_plan(narrow), ("x", "above", 0.25, "manual"))

    def test_worker_plan_is_unchanged_by_the_new_parameter(self):
        rects = {"c": self.rect(0, 0, 0.65, 1), "b": self.rect(0.65, 0, 0.35, 0.25),
                 "w1": self.rect(0.65, 0.25, 0.35, 0.75)}
        self.assertEqual(core.plan_split(rects, "c", "b"), core.plan_split(rects, "c", board="b", what="worker"))
        plan = core.plan_split(rects, "c", "b")
        self.assertEqual((plan["anchor"], plan["direction"], plan["new_share"]), ("w1", "below", 0.5))
        # Board first, then the first worker: together they give the layout of the README.
        board = core.plan_split({"c": self.rect(0, 0, 1, 1)}, "c", what="board")
        self.assertEqual((board["direction"], board["new_share"]), ("right", 0.35))
        first = core.plan_split({"c": self.rect(0, 0, 0.65, 1), "b": self.rect(0.65, 0, 0.35, 1)}, "c", board="b")
        self.assertEqual((first["anchor"], first["direction"], first["new_share"]), ("b", "below", 0.75))

    def test_conductor_stays_wide(self):
        rects = {"c": self.rect(0, 0, 1, 1)}
        self.assertTrue(core.conductor_stays_wide(rects, "c", "c", "right", 0.35))
        self.assertFalse(core.conductor_stays_wide(rects, "c", "c", "right", 0.5))
        self.assertTrue(core.conductor_stays_wide(rects, "c", "other", "right", 0.9))


class Parsing(CoreCase):
    def test_start_options(self):
        self.configure('default_conductor = "claude"\n')
        kind, opts = core.parse_start(["--model", "opus", "--effort=high", "Coordinate", "the", "release"], "ah01")
        self.assertEqual(kind, "start")
        self.assertEqual((opts["kind"], opts["model"], opts["effort"]), ("claude", "opus", "high"))
        self.assertEqual(opts["prompt"], ["Coordinate", "the", "release"])
        self.assertEqual(core.parse_start(["--codex"], "ah01")[1]["kind"], "codex")
        self.assertEqual(core.parse_start(["--agent=agy", "--", "--not-an-option"], "ah01")[1]["prompt"],
                         ["--not-an-option"])

    def test_inherited_agent_wins_over_the_config(self):
        self.configure('default_conductor = "claude"\n')
        os.environ["AH01_AGENT"] = "codex"
        self.assertEqual(core.parse_start([], "ah01")[1]["kind"], "codex")

    def test_name_option(self):
        self.configure('default_conductor = "claude"\n')
        self.assertIsNone(core.parse_start([], "ah01")[1]["name"])
        self.assertEqual(core.parse_start(["--name", "  Mein   Shop "], "ah01")[1]["name"], "Mein Shop")
        self.assertEqual(core.parse_start(["--name=Umzug: Mail/Server", "Go"], "ah01")[1]["name"],
                         "Umzug: Mail/Server")
        self.assertEqual(core.parse_start(["--name", "Shop", "--", "--name"], "ah01")[1]["prompt"], ["--name"])
        for bad in ("", "  ", "zsh", "projects", "Terminal", "...", "---", "日本語", "window:01a245ed-ebac-7ec5",
                    "window:abc12345"):
            with self.subTest(bad=bad), self.assertRaises(core.UsageError):
                core.parse_start(["--name", bad], "ah01")
        with self.assertRaises(core.UsageError):
            core.parse_start(["--name"], "ah01")
        with self.assertRaises(core.UsageError):
            core.parse_start(["--worker", "builder", "--name", "Shop"], "ah01")

    def test_aliases(self):
        self.configure('default_conductor = "claude"\n')
        for flag in ("--handover", "--handoff"):
            opts = core.parse_start([flag, "/bus/handover.md"], "ah01")[1]
            self.assertTrue(opts["handover"])
            self.assertEqual(opts["handover_arg"], "/bus/handover.md")
        self.assertEqual(core.parse_start(["--handoff=/x.md"], "ah01")[1]["handover_arg"], "/x.md")
        for flag in ("--continue", "--weiter"):
            self.assertTrue(core.parse_start([flag], "ah01")[1]["continue"])
        for flag, verb in (("--successor", "successor"), ("--nachfolger", "successor"),
                           ("--handover-check", "handover-check"), ("--handoff-check", "handover-check")):
            self.assertEqual(core.VERBS[flag], verb)

    def test_other_kinds_and_errors(self):
        self.configure('default_conductor = "claude"\n')
        self.assertEqual(core.parse_start(["--help"], "ah01"), ("help", None))
        self.assertEqual(core.parse_start(["--status"], "ah01"), ("quota", None))
        self.assertEqual(core.parse_start(["--claude", "--watch", "a", "--timeout", "5"], "ah01"),
                         ("watch", ["a", "--timeout", "5"]))
        for argv in (["--bogus"], ["--agent", "gpt"], ["--resume-session", "-bad id"], ["--worker"],
                     ["--effort", "extreme"]):
            with self.assertRaises(core.UsageError, msg=argv):
                core.parse_start(argv, "ah01")
        with self.assertRaises(core.UsageError) as caught:
            core.parse_start(["--domaene", "b"], "ah01")
        self.assertEqual(caught.exception.code, 1)

    def test_prompt_options(self):
        self.assertEqual(core.parse_prompt(["scout", "do", "this"], "ah01", "BLOCK_ID"),
                         ("scout", "do this", False, core.PROMPT_WAIT_S))
        self.assertEqual(core.parse_prompt(["--wait", "scout", "--timeout=15", "--", "--force", "it"], "ah01",
                                           "BLOCK_ID"), ("scout", "--force it", True, 15.0))
        self.assertEqual(core.parse_prompt(["scout", "keep", "--wait", "as text"], "ah01", "BLOCK_ID")[1],
                         "keep --wait as text")
        self.assertEqual(core.parse_prompt(["--force", "scout", "go"], "ah01", "BLOCK_ID", with_force=True),
                         ("scout", "go", False, core.PROMPT_WAIT_S, True))
        self.assertEqual(core.parse_prompt(["scout", "--", "--force"], "ah01", "BLOCK_ID", with_force=True),
                         ("scout", "--force", False, core.PROMPT_WAIT_S, False))
        for argv in (["scout"], ["--bogus", "scout", "x"], ["scout", "--timeout", "0", "x"],
                     ["scout", "--timeout", "abc", "x"]):
            with self.assertRaises(core.UsageError, msg=argv):
                core.parse_prompt(argv, "ah01", "BLOCK_ID")

    def test_option_helpers(self):
        self.assertEqual(core.option_value(["--model", "opus"], 0, "--model"), ("opus", 2))
        self.assertEqual(core.option_value(["--model=opus"], 0, "--model"), ("opus", 1))
        with self.assertRaises(core.UsageError):
            core.option_value(["--model"], 0, "--model")
        self.assertTrue(core.is_option("--kind=codex", "--kind", "--agent"))
        self.assertFalse(core.is_option("--kindness", "--kind"))


class AgentCommand(CoreCase):
    def test_resume_forms(self):
        self.assertEqual(core.build_agent_argv("claude", "", resume_id="abc")[1:], ["--resume", "abc"])
        self.assertEqual(core.build_agent_argv("agy", "", resume_id="abc")[1:], ["--conversation", "abc"])
        self.assertEqual(core.build_agent_argv("codex", "", resume_id="abc")[1:], ["resume", "--no-daemon", "abc"])

    def test_prompt_and_flags(self):
        self.assertEqual(core.build_agent_argv("agy", "go", model="gemini-4-carbon", effort="xhigh")[1:],
                         ["--model", "gemini-4-carbon-high", "--effort", "xhigh", "-i", "go"])
        self.assertEqual(core.build_agent_argv("claude", "go", model="opus", effort="ultra")[1:],
                         ["--model", "opus", "--effort", "xhigh", "--settings", '{"ultracode":true}', "--", "go"])
        self.assertEqual(core.effective_effort("claude", "ultra"), "xhigh")
        self.assertEqual(core.agent_flags("claude", None, "ultra"),
                         ["--effort", "xhigh", "--settings", '{"ultracode":true}'])
        self.assertEqual(core.agent_flags("codex", "some-model", "high"),
                         ["--no-daemon", "-m", "some-model", "-c", 'model_reasoning_effort="high"'])
        self.assertEqual(core.effective_effort("agy", "ultra"), "max")

    def test_agy_families_from_models(self):
        models = [{"slug": f"gemini-4-neon-{e}"} for e in ("xhigh", "low", "high", "medium")]
        models += [{"slug": "gemini-pro-orchestrator-neon"}, {"slug": "gemini-pro-orchestrator-high"},
                   {"slug": "gemini-9-zinc-low"}, {"slug": "gemini-9-zinc-medium"}, {"slug": "plain"}, {}]
        self.assertEqual(core.agy_families(models), {
            "gemini-4-neon": ("low", "medium", "high", "xhigh"), "gemini-pro-orchestrator": ("high",),
            "gemini-9-zinc": ("low", "medium")})
        self.assertEqual(core.agy_families(["x-max", "x-low"]), {"x": ("low", "max")})
        for empty in (None, []):
            self.assertEqual(core.agy_families(empty), core.AGY_FAMILIES)
        for no_variants in (["no-level-here"], [{"slug": "gemini-pro-orchestrator-neon"}]):
            self.assertEqual(core.agy_families(no_variants), {})
        self.assertIn("gemini-4-neon", core.AGY_FAMILIES)
        self.assertEqual(core.agy_families([])["gemini-helium"], ("low", "medium", "high", "xhigh"))
        self.assertEqual(core.agy_model_slug("gemini-helium", "high", []), "gemini-helium-high")
        self.assertEqual(core.agy_model_slug("gemini-helium", "ultra", []), "gemini-helium-xhigh")
        self.assertNotIn("gemini-4-argon", core.AGY_FAMILIES)
        self.assertNotIn("gemini-3.8-flash", core.AGY_FAMILIES)

    def test_agy_nonempty_catalog_without_variants_skips_fallback(self):
        only_orch = [{"slug": "gemini-pro-orchestrator-neon", "display_name": "Orchestrator"}]
        self.assertEqual(core.agy_families(only_orch), {})
        self.assertEqual(core.agy_model_slug("gemini-4-neon", "high", only_orch), "gemini-4-neon")
        with tempfile.TemporaryDirectory() as bus:
            cache_path = core.runtime(bus, "models-cache.json")
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as handle:
                json.dump({"fetched_at": time.time(), "models": only_orch}, handle)
            with mock.patch.dict(os.environ, {"BUS_DIR": bus}):
                self.assertEqual(core.agy_model_slug("gemini-4-neon", "high"), "gemini-4-neon")
            report = core.models_report(bus)
            self.assertEqual(report["agy"]["source"], "cache")
            self.assertEqual(report["agy"]["families"], {})

    def test_agy_cache_validation_consistent_between_flags_and_models(self):
        zinc = [{"slug": "gemini-9-zinc-medium"}]
        bad_payloads = [
            json.dumps({"fetched_at": "defekt", "models": zinc}),
            json.dumps({"fetched_at": True, "models": zinc}),
            '{"fetched_at": NaN, "models": [{"slug": "gemini-9-zinc-medium"}]}',
            '{"fetched_at": Infinity, "models": [{"slug": "gemini-9-zinc-medium"}]}',
            json.dumps({"fetched_at": time.time(), "models": []}),
            json.dumps({"fetched_at": time.time(), "models": ["gemini-9-zinc-medium"]}),
            json.dumps({"fetched_at": time.time(), "models": [{"slug": ""}]}),
            json.dumps({"fetched_at": time.time(), "models": [{"slug": "   "}]}),
            json.dumps({"fetched_at": time.time(), "models": [{"slug": 123}]}),
            json.dumps({"fetched_at": time.time(), "models": [{}]}),
            json.dumps([{"slug": "gemini-9-zinc-medium"}]),
            "{broken json",
        ]
        with tempfile.TemporaryDirectory() as bus:
            cache_path = core.runtime(bus, "models-cache.json")
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            for payload in bad_payloads:
                with open(cache_path, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                self.assertIsNone(core.agy_cached_models(bus), payload)
                models, source = core.agy_models(bus, live=False)
                self.assertEqual(source, "fallback", payload)
                self.assertFalse(any(m["slug"] == "gemini-9-zinc-medium" for m in models), payload)
                with mock.patch.dict(os.environ, {"BUS_DIR": bus}):
                    self.assertEqual(core.agy_model_slug("gemini-9-zinc", "high"), "gemini-9-zinc", payload)

    def test_agy_cache_symlink_and_fifo_never_block(self):
        with tempfile.TemporaryDirectory() as bus:
            cache_path = core.runtime(bus, "models-cache.json")
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            # Symlink to an otherwise valid cache file is rejected (O_NOFOLLOW).
            real_file = os.path.join(bus, "real-cache.json")
            with open(real_file, "w", encoding="utf-8") as handle:
                json.dump({"fetched_at": time.time(), "models": [{"slug": "gemini-9-zinc-medium"}]}, handle)
            os.symlink(real_file, cache_path)
            self.assertIsNone(core.agy_cached_models(bus))
            self.assertEqual(core.agy_models(bus, live=False)[1], "fallback")
            os.unlink(cache_path)
            # Symlink to a FIFO and a direct FIFO must neither follow nor block.
            if hasattr(os, "mkfifo"):
                fifo = os.path.join(bus, "cache.fifo")
                os.mkfifo(fifo)
                os.symlink(fifo, cache_path)
                self.assertIsNone(core.agy_cached_models(bus))
                self.assertEqual(core.agy_models(bus, live=False)[1], "fallback")
                os.unlink(cache_path)
                os.mkfifo(cache_path)
                self.assertIsNone(core.agy_cached_models(bus))
                self.assertEqual(core.agy_models(bus, live=False)[1], "fallback")

    def test_agy_model_slug_uses_models_and_cache_never_agy(self):
        with mock.patch.object(core.subprocess, "run", side_effect=AssertionError("no subprocess")):
            self.assertEqual(core.agy_model_slug("gemini-4-neon", "xhigh"), "gemini-4-neon-xhigh")
            self.assertEqual(core.agy_model_slug("gemini-4-neon", "ultra"), "gemini-4-neon-xhigh")
            self.assertEqual(core.agy_model_slug("gemini-9-zinc", "high"), "gemini-9-zinc")
            live = [{"slug": "gemini-9-zinc-low"}, {"slug": "gemini-9-zinc-medium"}]
            self.assertEqual(core.agy_model_slug("gemini-9-zinc", "high", live), "gemini-9-zinc-medium")
            with tempfile.TemporaryDirectory() as bus:
                self.assertIsNone(core.agy_cached_models(bus))
                os.makedirs(os.path.dirname(core.runtime(bus, "models-cache.json")), exist_ok=True)
                with open(core.runtime(bus, "models-cache.json"), "w", encoding="utf-8") as handle:
                    json.dump({"fetched_at": 1, "models": live}, handle)
                self.assertEqual(core.agy_cached_models(bus), live)
                with mock.patch.dict(os.environ, {"BUS_DIR": bus}):
                    self.assertEqual(core.agy_model_slug("gemini-9-zinc", "low"), "gemini-9-zinc-low")

    def test_models_report_ultra_text_and_families(self):
        report = core.models_report()
        self.assertEqual(report["claude"]["ultra"], "--effort xhigh plus ultracode")
        self.assertIn("gemini-4-neon", report["agy"]["families"])
        self.assertIn("ultra means xhigh plus ultracode for", core.usage_text("ah01"))
        self.assertNotIn("max plus ultracode", core.usage_text("ah01"))
        with mock.patch.dict(os.environ, {"AH01_LANG": "de"}):
            self.assertIn("ultra heißt bei claude xhigh plus", core.usage_text("ah01"))
            self.assertEqual(core.models_report()["claude"]["ultra"], "--effort xhigh plus ultracode")

    def test_system_prompt_is_a_claude_flag_in_front_of_the_prompt(self):
        self.assertEqual(core.build_agent_argv("claude", "go", model="opus", system_prompt="CARD\nline 2")[1:],
                         ["--model", "opus", "--append-system-prompt", "CARD\nline 2", "--", "go"])
        self.assertEqual(core.build_agent_argv("claude", "", system_prompt="CARD")[1:],
                         ["--append-system-prompt", "CARD"])
        self.assertEqual(core.build_agent_argv("claude", "go")[1:], ["--", "go"])
        # The other clients have no such flag: nothing of the text reaches their command line.
        self.assertEqual(core.build_agent_argv("codex", "go", system_prompt="CARD")[1:], ["--no-daemon", "go"])
        self.assertEqual(core.build_agent_argv("agy", "go", system_prompt="CARD")[1:], ["-i", "go"])

    def test_second_stage_of_the_start_passes_the_system_prompt_on(self):
        payload = json.dumps({"kind": "claude", "prompt": "▶ Get ready", "worker": "", "model": None,
                              "effort": None, "prog": "ah01", "resume": None, "system_prompt": "CARD"})
        adapter = mock.Mock()
        with mock.patch.object(core, "run_pty", return_value=0) as run:
            self.assertEqual(core.pty_main(payload, adapter), 0)
        self.assertEqual(run.call_args.kwargs["child_argv"][1:],
                         ["--append-system-prompt", "CARD", "--", "▶ Get ready"])
        # A payload from before the field existed (a parked block, an older launcher) still starts.
        old = json.dumps({"kind": "claude", "prompt": "go", "worker": "", "prog": "ah01", "resume": None})
        with mock.patch.object(core, "run_pty", return_value=0) as run:
            core.pty_main(old, adapter)
        self.assertEqual(run.call_args.kwargs["child_argv"][1:], ["--", "go"])

    def test_claude_prompt_with_a_leading_dash_stays_behind_the_end_of_options(self):
        # `ah01 --claude -- --version` hands "--version" on as text. Claude Code reads everything in
        # front of `--` as its options and what follows as the prompt, so the boundary has to be in the
        # command line that is really executed, in both stages of the start.
        for prompt in ("--version", "-p print this", "--help me with the release", "- a list item"):
            for extra in ({}, {"system_prompt": "CARD"}, {"model": "opus", "effort": "high"},
                          {"resume_id": "conv-1"}, {"resume_id": "conv-1", "system_prompt": "CARD"}):
                argv = core.build_agent_argv("claude", prompt, **extra)
                self.assertEqual(argv[-2:], ["--", prompt], (prompt, extra))
                self.assertEqual(argv.count("--"), 1, (prompt, extra))
                boundary = argv.index("--")
                self.assertNotIn(prompt, argv[:boundary], "nothing of the prompt among the options")
                if "system_prompt" in extra:
                    card = argv.index("--append-system-prompt")
                    self.assertLess(card, boundary)
                    self.assertEqual(argv[card + 1], "CARD", "the card stays one argument of its flag")
            payload = json.dumps({"kind": "claude", "prompt": prompt, "worker": "", "model": None, "effort": None,
                                  "prog": "ah01", "resume": None, "system_prompt": "CARD"})
            with mock.patch.object(core, "run_pty", return_value=0) as run:
                core.pty_main(payload, mock.Mock())
            self.assertEqual(run.call_args.kwargs["child_argv"][1:], ["--append-system-prompt", "CARD", "--", prompt])
        # Without a prompt there is nothing to protect: no bare `--` at the end of a pure resume.
        self.assertNotIn("--", core.build_agent_argv("claude", "", resume_id="conv-1"))
        self.assertNotIn("--", core.build_agent_argv("claude", ""))
        # The launcher itself takes the text behind its own `--` as the prompt and nothing else.
        verb, opts = core.parse_start(["--claude", "--", "--version"], "ah01")
        self.assertEqual((verb, opts["kind"], opts["prompt"]), ("start", "claude", ["--version"]))

    def test_binary_is_taken_from_path(self):
        path = self.fake_bin("claude")
        self.assertEqual(core.build_agent_argv("claude")[0], path)

    def test_conversation_ids(self):
        self.assertEqual(core.valid_conversation_id(" 019a-bc "), "019a-bc")
        for bad in ("", None, "-x", "a b", "unknown", "x" * 300):
            self.assertIsNone(core.valid_conversation_id(bad), bad)

    def test_timestamp(self):
        self.assertAlmostEqual(core.timestamp("2026-01-02T03:04:05.12345Z"), 1767323045.12345, places=4)
        self.assertIsNone(core.timestamp("yesterday"))
        self.assertIsNone(core.timestamp(None))


class Quota(CoreCase):
    @staticmethod
    def claude_week(percent):
        """An answer of claude_usage with a weekly value alone."""
        return {"weekly_percent": percent, "weekly_reset_at": None, "session_percent": None,
                "session_reset_at": None}

    def test_limits_and_enabled_agents_come_from_the_config(self):
        self.configure('enabled_agents = ["claude", "agy"]\n[quota_limits]\nclaude = 75\n')
        with mock.patch.object(core, "claude_usage", return_value=self.claude_week(80)), \
                mock.patch.object(core, "codex_rate_limits", side_effect=AssertionError("codex is disabled")):
            report = core.quota_report()
        self.assertEqual(report["codex"], {"enabled": False})
        self.assertEqual(report["claude"]["threshold_percent"], 75)
        self.assertIs(report["claude"]["allow_normal_use"], False)
        self.assertEqual(report["claude"]["recommendation"], "SPARE (week 80% >= 75%)")
        self.assertEqual(report["agy"], {"enabled": True, "weekly_percent": None, "weekly_reset_at": None,
                                         "threshold_percent": None,
                                         "session_percent": None, "session_reset_at": None,
                                         "session_threshold_percent": None, "rate_limit_reached": False,
                                         "rate_limit_scope": None, "rate_limit_until": None,
                                         "allow_normal_use": True,
                                         "recommendation": "FREE (no limit configured)"})
        self.assertEqual((report["claude"]["session_percent"], report["claude"]["session_threshold_percent"],
                          report["claude"]["rate_limit_reached"]), (None, 90, False))

    def test_below_limit_unknown_and_german(self):
        self.configure('[quota_limits]\nagy = 50\n')
        with mock.patch.object(core, "claude_usage", return_value=self.claude_week(12.5)), \
                mock.patch.object(core, "codex_rate_limits", return_value=(None, None)):
            report = core.quota_report()
            os.environ["AH01_LANG"] = "de"
            german = core.quota_report()
        self.assertIs(report["claude"]["allow_normal_use"], True)
        self.assertEqual(report["claude"]["recommendation"], "FREE (below 70%)")
        self.assertIsNone(report["codex"]["allow_normal_use"])
        self.assertEqual(report["codex"]["recommendation"], "UNKNOWN (no current usage data)")
        self.assertIsNone(report["agy"]["allow_normal_use"], "a limit without a measurement is unknown")
        self.assertEqual(german["claude"]["recommendation"], "FREI (unter 70%)")

    def test_claude_weekly_reads_local_cache_without_a_request(self):
        self.configure("[quota]\nfetch_claude_usage = false\n")
        reset = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400))
        self.write(os.path.join(self.home, ".cache", "ccstatusline", "usage.json"),
                   json.dumps({"weeklyUsage": 42, "weeklyResetAt": reset}))
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no request")), \
                mock.patch("subprocess.run", side_effect=AssertionError("no keychain")):
            self.assertEqual(core.claude_weekly(), 42)
            os.utime(os.path.join(self.home, ".cache", "ccstatusline", "usage.json"),
                     (time.time() - 600, time.time() - 600))
            self.assertEqual(core.claude_weekly(), 42, "an older sample still counts, nothing is fetched")

    def test_publish_refreshes_every_measured_agent_and_keeps_other_keys(self):
        _, bus_dir = self.make_run()
        target = core.runtime(bus_dir, "quota.json")
        self.write(target, '{\n  "claude": {"weekly_percent": 1},\n  "codex": {"weekly_percent": 7},\n'
                           '  "note": "kept"\n}\n')
        core.publish_quota(bus_dir, {"claude": {"weekly_percent": 30}, "codex": {"weekly_percent": 94}})
        with open(target, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual(data, {"claude": {"weekly_percent": 30}, "codex": {"weekly_percent": 94}, "note": "kept"})
        self.write(target, "not json")
        core.publish_quota(bus_dir, {"claude": {"weekly_percent": 50}})
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "not json", "a snapshot that cannot be read is left alone")

    def test_codex_weekly_window_is_chosen_by_its_duration(self):
        short, week = {"used_percent": 12, "window_minutes": 300}, {"used_percent": 94, "window_minutes": 10080}
        self.assertEqual(core.codex_weekly_window({"primary": short, "secondary": week}), 94)
        self.assertEqual(core.codex_weekly_window({"primary": week, "secondary": short}), 94)
        self.assertEqual(core.codex_weekly_window({"primary": week, "secondary": None}), 94)
        day = {"used_percent": 40, "window_minutes": 1440}
        self.assertEqual(core.codex_weekly_window({"primary": day, "secondary": week}), 94)
        self.assertIsNone(core.codex_weekly_window({"primary": short, "secondary": None}),
                          "a 5 hour window is never reported as the week")
        self.assertIsNone(core.codex_weekly_window({"primary": {"used_percent": 12}}), "no duration, no claim")
        for nothing in (None, {}, [], "x"):
            self.assertIsNone(core.codex_weekly_window(nothing))

    def codex_rollout(self, limits):
        """A Codex home whose newest thread points to a rollout file with this rate_limits record."""
        home = os.environ["CODEX_HOME"]
        rollout = self.write(os.path.join(home, "sessions", "rollout-1.jsonl"), "\n".join([
            json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
                "primary": {"used_percent": 1, "window_minutes": 10080}}}}),
            json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": limits}}),
        ]) + "\n")
        con = sqlite3.connect(os.path.join(home, "state_5.sqlite"))
        con.execute("CREATE TABLE threads (rollout_path TEXT, updated_at INTEGER)")
        con.execute("INSERT INTO threads VALUES (?, ?)", (rollout, 1))
        con.commit()
        con.close()

    def test_quota_judges_codex_by_the_weekly_window(self):
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = 85\n')
        week_reset = int(time.time() + 2 * 86400)
        self.codex_rollout({"primary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": 1},
                            "secondary": {"used_percent": 94.0, "window_minutes": 10080, "resets_at": week_reset}})
        self.assertEqual(core.codex_weekly(), 94.0)
        report = core.quota_report()["codex"]
        self.assertEqual((report["weekly_percent"], report["allow_normal_use"]), (94.0, False))
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(week_reset))
        self.assertEqual(report["recommendation"], f"SPARE (week 94% >= 85%, resets {stamp})")
        self.assertEqual(report["weekly_reset_at"], runs.iso(week_reset))
        self.assertEqual((report["session_percent"], report["session_reset_at"]), (None, None),
                         "the 5 hour window of this old record ended long ago")

    def test_quota_command_updates_codex_in_the_snapshot_of_the_card(self):
        from ah01 import cards
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = 85\n')
        _, bus_dir = self.make_run()
        self.write(core.runtime(bus_dir, "quota.json"), json.dumps({"codex": {"weekly_percent": 12}}))
        self.assertEqual(cards.quota_line(bus_dir), "codex 12% (limit 85)")
        self.codex_rollout({"primary": {"used_percent": 12.0, "window_minutes": 300},
                            "secondary": {"used_percent": 94.0, "window_minutes": 10080}})
        os.environ["BUS_DIR"] = bus_dir
        code, out, _ = self.run_json(core.cmd_quota)
        self.assertEqual((code, out["codex"]["weekly_percent"]), (0, 94.0))
        self.assertEqual(cards.quota_line(bus_dir), "codex 94% (limit 85)")


class SessionQuota(CoreCase):
    """The rolling 5 hour window next to the week: measured from the same sources, judged on its own."""

    def setUp(self):
        super().setUp()
        self.now = time.time()

    def codex_rollout(self, limits):
        """Like Quota.codex_rollout, and a test may replace the record it wrote before."""
        database = os.path.join(os.environ["CODEX_HOME"], "state_5.sqlite")
        if os.path.exists(database):
            os.unlink(database)
        Quota.codex_rollout(self, limits)

    @staticmethod
    def stamp(moment):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(moment))

    def clock(self, moment):
        return time.strftime("%H:%M", time.localtime(moment))

    @staticmethod
    def day_clock(moment):
        """A moment more than a day away, as the recommendation prints it."""
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))

    def cc_usage(self, age=0.0, **fields):
        """The usage cache of the ccstatusline status line, written `age` seconds ago."""
        path = os.path.join(self.home, ".cache", "ccstatusline", "usage.json")
        data = dict({"weeklyUsage": 37, "weeklyResetAt": self.stamp(self.now + 3 * 86400)}, **fields)
        self.write(path, json.dumps(data))
        os.utime(path, (self.now - age, self.now - age))

    def local_only(self, extra=""):
        self.configure('enabled_agents = ["claude"]\n[quota]\nfetch_claude_usage = false\n' + extra)

    def no_request(self):
        return mock.patch("urllib.request.urlopen", side_effect=AssertionError("no request"))

    def test_claude_five_hour_window_blocks_and_names_its_reset(self):
        from ah01 import cards
        self.local_only()
        reset = self.now + 3600
        self.cc_usage(sessionUsage=94, sessionResetAt=self.stamp(reset))
        with self.no_request():
            self.assertEqual(core.claude_usage(), {"weekly_percent": 37, "session_percent": 94,
                                                   "weekly_reset_at": float(int(self.now + 3 * 86400)),
                                                   "session_reset_at": float(int(reset))})
            self.assertEqual(core.claude_weekly(), 37)
            self.assertEqual(core.claude_session(), (94, float(int(reset))))
            report = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "de"
            german = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "en"
        self.assertEqual((report["weekly_percent"], report["threshold_percent"]), (37, 70))
        self.assertEqual((report["session_percent"], report["session_threshold_percent"]), (94, 90))
        self.assertEqual(report["session_reset_at"], runs.iso(int(reset)))
        self.assertIs(report["rate_limit_reached"], False)
        self.assertIs(report["allow_normal_use"], False, "the week is fine, the 5 hour window is not")
        self.assertEqual(report["recommendation"], f"SPARE (5h 94% >= 90%, resets {self.clock(reset)})")
        self.assertEqual(german["recommendation"], f"SCHONEN (5h 94% >= 90%, Reset {self.clock(reset)})")
        # The card stays short: the week as before, the 5 hour window as a note behind it.
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"claude": report})
        self.assertEqual(cards.quota_line(bus_dir), f"claude 37% (limit 70, 5h 94% resets {self.clock(reset)})")
        self.assertEqual(cards.quota_line(bus_dir, lang="de"),
                         f"claude 37% (Grenze 70, 5h 94% Reset {self.clock(reset)})")

    def test_both_windows_at_their_limit_are_both_named(self):
        self.local_only("[quota_limits]\nclaude = 30\n")
        reset = self.now + 1800
        self.cc_usage(sessionUsage=97.5, sessionResetAt=self.stamp(reset))
        with self.no_request():
            report = core.quota_report()["claude"]
        self.assertEqual(report["recommendation"],
                         f"SPARE (week 37% >= 30%, resets {self.day_clock(self.now + 3 * 86400)}; "
                         f"5h 97.5% >= 90%, resets {self.clock(reset)})")

    def test_claude_window_whose_reset_has_passed_no_longer_blocks(self):
        from ah01 import cards
        self.local_only()
        # Seen an hour ago at 99 percent, the window ended ten minutes ago: nobody measured the new one.
        self.cc_usage(age=3600, sessionUsage=99, sessionResetAt=self.stamp(self.now - 600))
        with self.no_request():
            self.assertEqual(core.claude_session(), (None, None))
            report = core.quota_report()["claude"]
        self.assertEqual((report["session_percent"], report["session_reset_at"]), (None, None))
        self.assertEqual((report["allow_normal_use"], report["recommendation"]), (True, "FREE (below 70%)"))
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"claude": report})
        self.assertEqual(cards.quota_line(bus_dir), "claude 37% (limit 70)")

    def test_claude_zero_percent_has_no_reset_and_counts_while_fresh(self):
        self.local_only()
        self.cc_usage(sessionUsage=0)  # Claude names no reset while nothing of the window is used
        with self.no_request():
            self.assertEqual(core.claude_session(), (0, None))
            report = core.quota_report()["claude"]
            self.assertEqual((report["session_percent"], report["session_reset_at"], report["allow_normal_use"]),
                             (0, None, True))
            self.cc_usage(sessionUsage=0, sessionResetAt="")
            self.assertEqual(core.claude_session(), (0, None))
            self.cc_usage(age=core.SESSION_WINDOW_S + 60, sessionUsage=0)
            self.assertEqual(core.claude_session(), (None, None), "an old 0 says nothing about the window of now")
            self.assertEqual(core.claude_weekly(), 37, "the weekly value of that sample is still current")
            self.cc_usage(sessionUsage=40)
            self.assertEqual(core.claude_session(), (None, None), "usage without a reset is no measurement")

    def test_claude_window_must_have_begun_when_the_value_was_seen(self):
        self.local_only()
        # Seen two hours ago, but that window only began half an hour ago: the value belongs to an older one.
        self.cc_usage(age=7200, sessionUsage=88, sessionResetAt=self.stamp(self.now + 4.5 * 3600))
        with self.no_request():
            self.assertEqual(core.claude_session(), (None, None))
            for nonsense in ("soon", "2026-01-01T00:00:00", 12345, ["x"]):
                self.cc_usage(sessionUsage=88, sessionResetAt=nonsense)
                self.assertEqual(core.claude_session(), (None, None), nonsense)
            for value in (-1, 101, "94", True, None):
                self.cc_usage(sessionUsage=value, sessionResetAt=self.stamp(self.now + 600))
                self.assertEqual(core.claude_session(), (None, None), value)

    def test_session_limit_none_and_missing_measurement_never_block(self):
        self.local_only('[session_limits]\nclaude = "none"\n')
        self.cc_usage(sessionUsage=99, sessionResetAt=self.stamp(self.now + 600))
        with self.no_request():
            report = core.quota_report()["claude"]
        self.assertEqual((report["session_percent"], report["session_threshold_percent"]), (99, None))
        self.assertEqual((report["allow_normal_use"], report["recommendation"]), (True, "FREE (below 70%)"))
        self.local_only()
        self.cc_usage()  # an older status line that writes no 5 hour fields
        with self.no_request():
            report = core.quota_report()["claude"]
        self.assertEqual((report["session_percent"], report["allow_normal_use"]), (None, True))

    def test_without_a_weekly_limit_the_five_hour_window_still_decides(self):
        self.local_only('[quota_limits]\nclaude = "none"\n')
        reset = self.now + 900
        self.cc_usage(sessionUsage=12, sessionResetAt=self.stamp(reset))
        with self.no_request():
            self.assertEqual(core.quota_report()["claude"]["recommendation"], "FREE (5h below 90%)")
            self.cc_usage(sessionUsage=90, sessionResetAt=self.stamp(reset))
            report = core.quota_report()["claude"]
        self.assertEqual((report["allow_normal_use"], report["recommendation"]),
                         (False, f"SPARE (5h 90% >= 90%, resets {self.clock(reset)})"))

    def test_report_takes_both_claude_windows_from_one_reading(self):
        # One call of claude_usage per report: week and 5 hour window can never come from two readings.
        self.local_only()
        self.cc_usage(sessionUsage=95, sessionResetAt=self.stamp(self.now + 600))
        real = core.claude_usage
        with mock.patch.object(core, "claude_usage", side_effect=real) as read, self.no_request():
            report = core.quota_report()["claude"]
        self.assertEqual(read.call_count, 1)
        self.assertEqual((report["weekly_percent"], report["session_percent"], report["allow_normal_use"]),
                         (37, 95, False))
        # The thin wrappers of earlier callers still answer from the same measurement.
        with self.no_request():
            self.assertEqual((core.claude_weekly(), core.claude_session()[0]), (37, 95))
        # An answer in the format from before weekly_reset_at existed is still understood.
        old = {"weekly_percent": 80, "session_percent": None, "session_reset_at": None}
        with mock.patch.object(core, "claude_usage", return_value=old):
            report = core.quota_report()["claude"]
        self.assertEqual((report["recommendation"], report["weekly_reset_at"]), ("SPARE (week 80% >= 70%)", None))

    def test_both_claude_windows_come_from_one_request(self):
        self.configure('enabled_agents = ["claude"]\n')
        self.write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".credentials.json"),
                   json.dumps({"claudeAiOauth": {"accessToken": "test-token"}}))
        reset = self.now + 7200
        answer = json.dumps({"five_hour": {"utilization": 91.0, "resets_at": self.stamp(reset)},
                             "seven_day": {"utilization": 20.0, "resets_at": self.stamp(self.now + 86400)}})
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(answer.encode())) as sent, \
                mock.patch("subprocess.run", side_effect=AssertionError("no keychain")):
            report = core.quota_report()["claude"]
            self.assertEqual(sent.call_count, 1, "week and 5 hour window are one answer of the endpoint")
            self.assertEqual(sent.call_args[0][0].full_url, "https://api.anthropic.com/api/oauth/usage")
            again = core.quota_report()["claude"]
            self.assertEqual(sent.call_count, 1, "the fresh sample in the own cache answers")
        self.assertEqual((report["weekly_percent"], report["session_percent"]), (20.0, 91.0))
        self.assertEqual(report["recommendation"], f"SPARE (5h 91% >= 90%, resets {self.clock(reset)})")
        self.assertEqual(again, report)
        with open(os.path.join(os.environ["XDG_CACHE_HOME"], "ah01", "claude-usage.json"),
                  encoding="utf-8") as handle:
            cached = json.load(handle)
        self.assertEqual((cached["weeklyUsage"], cached["sessionUsage"], cached["sessionResetAt"]),
                         (20.0, 91.0, self.stamp(reset)))

    def test_endpoint_without_a_running_window_reports_zero(self):
        self.configure('enabled_agents = ["claude"]\n')
        self.write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".credentials.json"),
                   json.dumps({"claudeAiOauth": {"accessToken": "test-token"}}))
        answer = json.dumps({"five_hour": {"utilization": 0, "resets_at": None},
                             "seven_day": {"utilization": 20.0, "resets_at": self.stamp(self.now + 86400)}})
        with mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(answer.encode())):
            self.assertEqual(core.claude_usage(), {"weekly_percent": 20.0, "session_percent": 0,
                                                   "weekly_reset_at": float(int(self.now + 86400)),
                                                   "session_reset_at": None})

    def test_codex_short_window_is_chosen_by_its_duration_and_must_still_be_open(self):
        later, earlier = self.now + 3600, self.now - 60
        short = {"used_percent": 96.0, "window_minutes": 300, "resets_at": later}
        week = {"used_percent": 40.0, "window_minutes": 10080, "resets_at": self.now + 86400}
        for limits in ({"primary": short, "secondary": week}, {"primary": week, "secondary": short}):
            self.assertEqual(core.codex_session_window(limits, self.now), (96.0, later))
            self.assertEqual(core.codex_weekly_window(limits), 40.0)
        self.assertEqual(core.codex_session_window({"primary": week, "secondary": None}, self.now), (None, None),
                         "a plan without a short-term window has no 5 hour value")
        self.assertEqual(core.codex_session_window({"primary": dict(short, resets_at=earlier)}, self.now),
                         (None, None), "an hours-old record whose window is over no longer counts")
        self.assertEqual(core.codex_session_window({"primary": dict(short, resets_at=self.now)}, self.now),
                         (None, None), "the reset itself is already the new window")
        self.assertEqual(core.codex_session_window({"primary": dict(short, resets_at=self.stamp(later))}, self.now),
                         (96.0, float(int(later))), "an ISO timestamp is read as well")
        for unreadable in (None, "soon", True, 0):
            self.assertEqual(core.codex_session_window({"primary": dict(short, resets_at=unreadable)}, self.now),
                             (None, None), unreadable)
        hour = {"used_percent": 5.0, "window_minutes": 60, "resets_at": later}
        self.assertEqual(core.codex_session_window({"primary": hour, "secondary": short}, self.now)[0], 96.0,
                         "of two short windows the one nearest to five hours")
        for nothing in (None, {}, [], "x", {"primary": {"used_percent": 96.0}}):
            self.assertEqual(core.codex_session_window(nothing, self.now), (None, None))

    def codex_only(self, extra=""):
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = 85\n' + extra)

    def test_quota_spares_codex_at_its_five_hour_limit_until_the_reset(self):
        from ah01 import cards
        self.codex_only()
        reset = int(self.now + 5400)
        self.codex_rollout({"primary": {"used_percent": 96.0, "window_minutes": 300, "resets_at": reset},
                            "secondary": {"used_percent": 40.0, "window_minutes": 10080,
                                          "resets_at": int(self.now + 86400)},
                            "rate_limit_reached_type": None})
        self.assertEqual(core.codex_weekly(), 40.0)
        report = core.quota_report()["codex"]
        self.assertEqual((report["weekly_percent"], report["session_percent"], report["session_threshold_percent"]),
                         (40.0, 96.0, 90))
        self.assertEqual(report["session_reset_at"], runs.iso(reset))
        self.assertEqual((report["allow_normal_use"], report["rate_limit_reached"]), (False, False))
        self.assertEqual(report["recommendation"], f"SPARE (5h 96% >= 90%, resets {self.clock(reset)})")
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"codex": report})
        self.assertEqual(cards.quota_line(bus_dir), f"codex 40% (limit 85, 5h 96% resets {self.clock(reset)})")

    def test_old_codex_rollout_no_longer_blocks_after_its_window(self):
        self.codex_only()
        # The newest rollout file is hours old: its 5 hour window and the limit it reported are over.
        self.codex_rollout({"primary": {"used_percent": 100.0, "window_minutes": 300,
                                        "resets_at": int(self.now - 1800)},
                            "secondary": {"used_percent": 40.0, "window_minutes": 10080,
                                          "resets_at": int(self.now + 86400)},
                            "rate_limit_reached_type": "rate_limit_reached"})
        report = core.quota_report()["codex"]
        self.assertEqual((report["session_percent"], report["session_reset_at"], report["rate_limit_reached"]),
                         (None, None, False))
        self.assertEqual((report["allow_normal_use"], report["recommendation"]), (True, "FREE (below 85%)"))

    def test_codex_plan_without_a_short_window_is_judged_by_the_week_alone(self):
        self.codex_only()
        self.codex_rollout({"primary": {"used_percent": 3.0, "window_minutes": 10080,
                                        "resets_at": int(self.now + 86400)},
                            "secondary": None, "plan_type": "pro", "rate_limit_reached_type": None})
        report = core.quota_report()["codex"]
        self.assertEqual((report["weekly_percent"], report["session_percent"], report["allow_normal_use"]),
                         (3.0, None, True))

    def test_reported_codex_limit_blocks_while_its_window_is_open(self):
        from ah01 import cards
        reset = int(self.now + 2400)
        limits = {"primary": {"used_percent": 100.0, "window_minutes": 300, "resets_at": reset},
                  "secondary": {"used_percent": 40.0, "window_minutes": 10080, "resets_at": int(self.now + 86400)},
                  "rate_limit_reached_type": "rate_limit_reached"}
        self.assertEqual(core.codex_limit_reached(limits, self.now, self.now), (True, reset))
        self.assertEqual(core.codex_limit_reached(limits, self.now, reset + 1), (False, None))
        self.codex_only()
        self.codex_rollout(limits)
        report = core.quota_report()["codex"]
        self.assertEqual((report["rate_limit_reached"], report["allow_normal_use"]), (True, False))
        self.assertEqual(report["recommendation"],
                         f"SPARE (5h 100% >= 90%, resets {self.clock(reset)}; rate limit reached)")
        self.assertEqual((report["rate_limit_scope"], report["rate_limit_until"]), ("5h", runs.iso(reset)))
        # Without a 5 hour limit the reported limit alone spares the agent: it names the window that
        # is full and the reset of that window.
        self.codex_only('[session_limits]\ncodex = "none"\n')
        report = core.quota_report()["codex"]
        self.assertEqual((report["allow_normal_use"], report["recommendation"]),
                         (False, f"SPARE (5h limit reached, resets {self.clock(reset)})"))
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(core.quota_report()["codex"]["recommendation"],
                         f"SCHONEN (5h-Limit erreicht, Reset {self.clock(reset)})")
        os.environ["AH01_LANG"] = "en"
        # The weekly window is the one that is full: the reset in the line is the one of the week, and
        # the card says so without a 5 hour value.
        week_reset = int(self.now + 3 * 86400)
        self.codex_only()
        self.codex_rollout({"primary": {"used_percent": 100.0, "window_minutes": 10080, "resets_at": week_reset},
                            "secondary": None, "rate_limit_reached_type": "rate_limit_reached"})
        report = core.quota_report()["codex"]
        stamp = self.day_clock(week_reset)
        self.assertEqual(report["recommendation"], f"SPARE (week 100% >= 85%, resets {stamp}; rate limit reached)")
        self.assertEqual((report["rate_limit_scope"], report["weekly_reset_at"]), ("week", runs.iso(week_reset)))
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"codex": report})
        self.assertEqual(cards.quota_line(bus_dir), f"codex 100% (limit 85, weekly limit resets {stamp})")
        self.assertEqual(cards.quota_line(bus_dir, lang="de"), f"codex 100% (Grenze 85, Wochenlimit Reset {stamp})")
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = "none"\n')
        self.assertEqual(core.quota_report()["codex"]["recommendation"],
                         f"SPARE (weekly limit reached, resets {stamp})")

    def test_codex_limit_without_a_window_counts_for_five_hours_after_its_record(self):
        workspace = {"primary": {"used_percent": 3.0, "window_minutes": 10080, "resets_at": self.now + 86400},
                     "rate_limit_reached_type": "workspace_owner_credits_depleted"}
        self.assertEqual(core.codex_limit_reached(workspace, self.now - 600, self.now), (True, None))
        self.assertEqual(core.codex_limit_reached(workspace, self.now - core.SESSION_WINDOW_S - 1, self.now),
                         (False, None), "an old record never keeps Codex blocked for good")
        self.assertEqual(core.codex_limit_reached(workspace, None, self.now), (False, None))
        undated = {"primary": {"used_percent": 100.0, "window_minutes": 300},
                   "rate_limit_reached_type": "rate_limit_reached"}
        self.assertEqual(core.codex_limit_reached(undated, self.now - 60, self.now), (True, None))
        for nothing in (None, {}, [], {"rate_limit_reached_type": None}, {"rate_limit_reached_type": ""},
                        {"rate_limit_reached_type": 1}):
            self.assertEqual(core.codex_limit_reached(nothing, self.now, self.now), (False, None))
        # What the limit belongs to: the window that is full where the record shows it, nothing made up.
        self.assertEqual(core.codex_limit(undated, self.now - 60, self.now)["scope"], "5h")
        self.assertEqual(core.codex_limit({"rate_limit_reached_type": "rate_limit_reached"}, self.now - 60,
                                          self.now)["scope"], "", "a record without windows names none")
        self.assertEqual(core.codex_limit({"rate_limit_reached_type": "something_new"}, self.now - 60,
                                          self.now), {"reached": True, "scope": "", "reset_at": None,
                                                      "until": self.now - 60 + core.SESSION_WINDOW_S})
        self.codex_only()
        self.codex_rollout(workspace)  # written just now: the line carries no timestamp, the file time counts
        report = core.quota_report()["codex"]
        self.assertEqual((report["rate_limit_reached"], report["allow_normal_use"], report["recommendation"]),
                         (True, False, "SPARE (workspace limit reached)"))
        self.assertEqual(report["rate_limit_scope"], "workspace")

    # -- Review findings on the Codex record (one reading, expired week, tie of two full windows) --

    def test_codex_report_opens_the_rollout_file_once(self):
        self.codex_only()
        self.codex_rollout({"primary": {"used_percent": 96.0, "window_minutes": 300,
                                        "resets_at": int(self.now + 3600)},
                            "secondary": {"used_percent": 40.0, "window_minutes": 10080,
                                          "resets_at": int(self.now + 86400)},
                            "rate_limit_reached_type": "rate_limit_reached"})
        rollout = os.path.join(os.environ["CODEX_HOME"], "sessions", "rollout-1.jsonl")
        real_open, opened = open, []

        def counting(path, *args, **kwargs):
            if path == rollout:
                opened.append(path)
            return real_open(path, *args, **kwargs)

        real_read = core.codex_rate_limits
        with mock.patch("builtins.open", side_effect=counting), \
                mock.patch.object(core, "codex_rate_limits", side_effect=real_read) as read:
            report = core.quota_report()["codex"]
        self.assertEqual((read.call_count, len(opened)), (1, 1), "week, 5 hour window and limit type: one reading")
        self.assertEqual((report["weekly_percent"], report["session_percent"], report["rate_limit_reached"]),
                         (40.0, 96.0, True))
        # A record that is replaced while a report is built can no longer split the answer: the three
        # parts are judged from the one record that was read.
        first = {"primary": {"used_percent": 10.0, "window_minutes": 300, "resets_at": int(self.now + 3600)},
                 "secondary": {"used_percent": 11.0, "window_minutes": 10080, "resets_at": int(self.now + 86400)}}
        second = {"primary": {"used_percent": 99.0, "window_minutes": 300, "resets_at": int(self.now + 3600)},
                  "secondary": {"used_percent": 98.0, "window_minutes": 10080, "resets_at": int(self.now + 86400)},
                  "rate_limit_reached_type": "rate_limit_reached"}
        with mock.patch.object(core, "codex_rate_limits", side_effect=[(first, self.now), (second, self.now)]):
            report = core.quota_report()["codex"]
        self.assertEqual((report["weekly_percent"], report["session_percent"], report["rate_limit_reached"]),
                         (11.0, 10.0, False))

    def test_codex_week_whose_reset_has_passed_is_no_longer_reported(self):
        # The case of the review: 97 percent in a rollout file whose week ended an hour ago, the 5 hour
        # window still open at 20 percent. Nobody measured the new week.
        self.codex_only()
        limits = {"primary": {"used_percent": 20.0, "window_minutes": 300, "resets_at": int(self.now + 3600)},
                  "secondary": {"used_percent": 97.0, "window_minutes": 10080, "resets_at": int(self.now - 3600)},
                  "rate_limit_reached_type": None}
        self.assertEqual(core.codex_week(limits, self.now), (None, None))
        self.assertIsNone(core.codex_weekly_window(limits, self.now))
        self.assertEqual(core.codex_week(dict(limits, secondary=dict(limits["secondary"], resets_at=self.now)),
                                         self.now), (None, None), "the reset itself is already the new week")
        self.codex_rollout(limits)
        self.assertIsNone(core.codex_weekly())
        report = core.quota_report()["codex"]
        self.assertEqual((report["weekly_percent"], report["weekly_reset_at"], report["session_percent"]),
                         (None, None, 20.0))
        self.assertEqual((report["allow_normal_use"], report["recommendation"]),
                         (None, "UNKNOWN (no current usage data)"), "never SPARE from a week that is over")
        # A week that is still open counts with its reset, one without a readable reset keeps its value.
        later = int(self.now + 86400)
        open_week = dict(limits, secondary={"used_percent": 97.0, "window_minutes": 10080, "resets_at": later})
        self.assertEqual(core.codex_week(open_week, self.now), (97.0, later))
        self.assertEqual(core.codex_week({"primary": {"used_percent": 97.0, "window_minutes": 10080}}, self.now),
                         (97.0, None))
        self.assertEqual(core.codex_weekly_window({"primary": {"used_percent": 97.0, "window_minutes": 10080}}), 97.0)

    def test_full_week_keeps_the_reported_limit_when_the_five_hour_window_has_reset(self):
        # The case of the review: both windows at 100 percent, the 5 hour window reset an hour ago, the
        # week is open for two more days. The window that is over must not win the tie.
        week_reset = int(self.now + 2 * 86400)
        short = {"used_percent": 100.0, "window_minutes": 300, "resets_at": int(self.now - 3600)}
        week = {"used_percent": 100.0, "window_minutes": 10080, "resets_at": week_reset}
        for limits in ({"primary": short, "secondary": week}, {"primary": week, "secondary": short}):
            limits = dict(limits, rate_limit_reached_type="rate_limit_reached")
            self.assertEqual(core.codex_limit_reached(limits, self.now - 5400, self.now), (True, week_reset))
            self.assertEqual(core.codex_limit(limits, self.now - 5400, self.now),
                             {"reached": True, "scope": "week", "reset_at": week_reset, "until": week_reset})
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = "none"\n')
        self.codex_rollout(dict({"primary": short, "secondary": week}, rate_limit_reached_type="rate_limit_reached"))
        report = core.quota_report()["codex"]
        self.assertEqual((report["rate_limit_reached"], report["allow_normal_use"]), (True, False))
        self.assertEqual((report["session_percent"], report["rate_limit_scope"]), (None, "week"))
        self.assertEqual(report["recommendation"], f"SPARE (weekly limit reached, resets {self.day_clock(week_reset)})")
        # Both full and both open: the limit holds until the last of them resets.
        both = {"primary": dict(short, resets_at=int(self.now + 1800)), "secondary": week,
                "rate_limit_reached_type": "rate_limit_reached"}
        self.assertEqual(core.codex_limit_reached(both, self.now, self.now), (True, week_reset))
        # The full window is over and the open one is far from full: the limit is over with it.
        over = {"primary": short, "secondary": dict(week, used_percent=40.0),
                "rate_limit_reached_type": "rate_limit_reached"}
        self.assertEqual(core.codex_limit_reached(over, self.now - 5400, self.now), (False, None))
        # After the week has reset as well, nothing of the old record blocks any more.
        self.assertEqual(core.codex_limit_reached(both, self.now, week_reset + 1), (False, None))

    # -- Review finding on the Claude cache at the change of the week --------------------------------

    def own_cache(self, **fields):
        path = os.path.join(os.environ["XDG_CACHE_HOME"], "ah01", "claude-usage.json")
        self.write(path, json.dumps(fields))
        return path

    def cached(self):
        with open(os.path.join(os.environ["XDG_CACHE_HOME"], "ah01", "claude-usage.json"), encoding="utf-8") as handle:
            return json.load(handle)

    def credentials(self):
        self.write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".credentials.json"),
                   json.dumps({"claudeAiOauth": {"accessToken": "test-token"}}))

    def test_open_five_hour_value_survives_the_change_of_the_week(self):
        # The case of the review: seen ten minutes ago at 96 percent, the 5 hour window is open for
        # another hour, the week reset two minutes ago. fetch_claude_usage is on, the request cannot be
        # sent (no login in the explicit config directory).
        self.configure('enabled_agents = ["claude"]\n')
        reset = self.now + 3600
        self.own_cache(weeklyUsage=55, weeklyResetAt=self.stamp(self.now - 120), observedAt=self.now - 600,
                       sessionUsage=96, sessionResetAt=self.stamp(reset))
        with self.no_request(), mock.patch("subprocess.run", side_effect=AssertionError("no keychain")):
            report = core.quota_report()["claude"]
            again = core.quota_report()["claude"]
        for result in (report, again):
            self.assertEqual((result["weekly_percent"], result["session_percent"]), (None, 96))
            self.assertEqual(result["session_reset_at"], runs.iso(int(reset)))
            self.assertEqual((result["allow_normal_use"], result["recommendation"]),
                             (False, f"SPARE (5h 96% >= 90%, resets {self.clock(reset)})"))
        state = self.cached()
        self.assertEqual((state["sessionUsage"], state["sessionResetAt"]), (96, self.stamp(reset)))
        self.assertAlmostEqual(state["sessionObservedAt"], self.now - 600, places=3)
        self.assertEqual((state["weeklyUsage"], state["observedAt"]), (None, None), "the old week is not kept")

    def test_reader_that_finds_the_cache_locked_still_reads_what_is_in_it(self):
        # The case of the recheck: two `--quota` at the same moment. The second one found the cache
        # locked and answered without it: session_percent None, although 96 percent stood in the file.
        reset = self.now + 3600
        path = self.own_cache(weeklyUsage=55, weeklyResetAt=self.stamp(self.now - 120), observedAt=self.now - 600,
                              sessionUsage=96, sessionResetAt=self.stamp(reset))
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        spare = f"SPARE (5h 96% >= 90%, resets {self.clock(reset)})"
        for limits in ('[quota_limits]\nclaude = "none"\n', ""):          # no weekly limit, and the default one
            self.configure('enabled_agents = ["claude"]\n' + limits)
            with self.no_request(), mock.patch("subprocess.run", side_effect=AssertionError("no keychain")):
                with open(path, "r+", encoding="utf-8") as holder:        # the other poller, mid-request
                    core._platform.lock_fd(holder.fileno(), blocking=False)
                    busy = core.quota_report()["claude"]
                    self.assertEqual(core.claude_usage()["session_percent"], 96)
                    self.assertEqual(core.claude_session(), (96, float(int(reset))))
                    with open(path, encoding="utf-8") as handle:
                        self.assertEqual(handle.read(), before, "a reader without the lock never writes")
                free = core.quota_report()["claude"]                      # the same reader once the lock is free
            for report in (busy, free):
                self.assertEqual((report["weekly_percent"], report["session_percent"]), (None, 96), limits)
                self.assertEqual((report["allow_normal_use"], report["recommendation"]), (False, spare), limits)
            self.assertEqual(busy, free, "both readers come to the same decision")
            self.own_cache(weeklyUsage=55, weeklyResetAt=self.stamp(self.now - 120), observedAt=self.now - 600,
                           sessionUsage=96, sessionResetAt=self.stamp(reset))
        # A locked cache that holds nothing readable (the holder is just writing it) is no error.
        self.write(path, '{"sessionUsage": 9')
        with self.no_request(), open(path, "r+", encoding="utf-8") as holder:
            core._platform.lock_fd(holder.fileno(), blocking=False)
            self.assertEqual(core.claude_usage(), {"weekly_percent": None, "weekly_reset_at": None,
                                                   "session_percent": None, "session_reset_at": None})
        # The status line cache still counts next to it, and the newer of the two wins per window.
        self.local_only()
        self.cc_usage(age=30)
        self.own_cache(weeklyUsage=10, weeklyResetAt=self.stamp(self.now + 3 * 86400), observedAt=self.now - 900,
                       sessionUsage=92, sessionResetAt=self.stamp(reset), sessionObservedAt=self.now - 300)
        with self.no_request(), open(path, "r+", encoding="utf-8") as holder:
            core._platform.lock_fd(holder.fileno(), blocking=False)
            usage = core.claude_usage()
        self.assertEqual((usage["weekly_percent"], usage["session_percent"]), (37, 92))

    def test_request_that_fails_never_empties_the_five_hour_value(self):
        self.configure('enabled_agents = ["claude"]\n')
        self.credentials()
        reset = self.now + 1800
        import urllib.error
        failures = (OSError("network down"), ValueError("not json"),
                    urllib.error.HTTPError("https://api.anthropic.com/api/oauth/usage", 500, "boom", {}, None),
                    urllib.error.HTTPError("https://api.anthropic.com/api/oauth/usage", 429, "slow down",
                                           {"Retry-After": "30"}, None))
        for failure in failures:
            self.own_cache(weeklyUsage=55, weeklyResetAt=self.stamp(self.now - 120), observedAt=self.now - 600,
                           sessionUsage=96, sessionResetAt=self.stamp(reset))
            with mock.patch("urllib.request.urlopen", side_effect=failure) as sent, \
                    mock.patch("subprocess.run", side_effect=AssertionError("no keychain")):
                usage = core.claude_usage()
            self.assertEqual(sent.call_count, 1, failure)
            self.assertEqual((usage["weekly_percent"], usage["session_percent"], usage["session_reset_at"]),
                             (None, 96, float(int(reset))), failure)
            self.assertEqual(self.cached()["sessionUsage"], 96, failure)

    def test_answer_that_is_usable_for_one_window_renews_that_window(self):
        self.configure('enabled_agents = ["claude"]\n')
        self.credentials()
        reset, week_reset = self.now + 7200, self.now + 86400

        def answer(body):
            return mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(json.dumps(body).encode()))

        # five_hour is fine, seven_day is missing or useless: the 5 hour value is taken anyway.
        for week in (None, {}, {"utilization": None, "resets_at": None}, {"utilization": 40, "resets_at": "soon"},
                     "broken", ["x"]):
            self.own_cache()
            body = {"five_hour": {"utilization": 91.0, "resets_at": self.stamp(reset)}}
            if week is not None:
                body["seven_day"] = week
            with answer(body):
                usage = core.claude_usage()
            self.assertEqual((usage["weekly_percent"], usage["session_percent"], usage["session_reset_at"]),
                             (None, 91.0, float(int(reset))), week)
            self.assertEqual((self.cached()["sessionUsage"], self.cached()["weeklyUsage"]), (91.0, None), week)
        # And the other way round: the week is fine, five_hour is useless. A 5 hour value that is still
        # open in the cache stays until its reset.
        for five in (None, {}, {"utilization": 50, "resets_at": 17}, "broken"):
            self.own_cache(sessionUsage=96, sessionResetAt=self.stamp(reset), observedAt=self.now - 600)
            body = {"seven_day": {"utilization": 20.0, "resets_at": self.stamp(week_reset)}}
            if five is not None:
                body["five_hour"] = five
            with answer(body):
                usage = core.claude_usage()
            self.assertEqual(usage, {"weekly_percent": 20.0, "weekly_reset_at": float(int(week_reset)),
                                     "session_percent": 96, "session_reset_at": float(int(reset))}, five)
            state = self.cached()
            self.assertEqual((state["weeklyUsage"], state["sessionUsage"]), (20.0, 96), five)
            self.assertAlmostEqual(state["sessionObservedAt"], self.now - 600, places=3)
            self.assertGreaterEqual(state["observedAt"], self.now)
        # A newer answer of the endpoint replaces the cached 5 hour value: the newest measurement counts.
        self.own_cache(sessionUsage=96, sessionResetAt=self.stamp(reset), observedAt=self.now - 600)
        with answer({"five_hour": {"utilization": 3.0, "resets_at": self.stamp(self.now + 4 * 3600)},
                     "seven_day": {"utilization": 20.0, "resets_at": self.stamp(week_reset)}}):
            self.assertEqual(core.claude_usage()["session_percent"], 3.0)

    def test_weekly_value_and_five_hour_value_may_come_from_different_sources(self):
        # The status line saw the week just now but writes no 5 hour fields, the own cache still holds
        # an open 5 hour window: each window from the newest source that has it.
        self.local_only()
        reset = self.now + 2400
        self.cc_usage(age=30)
        self.own_cache(weeklyUsage=10, weeklyResetAt=self.stamp(self.now + 3 * 86400), observedAt=self.now - 900,
                       sessionUsage=92, sessionResetAt=self.stamp(reset), sessionObservedAt=self.now - 300)
        with self.no_request():
            usage = core.claude_usage()
        self.assertEqual((usage["weekly_percent"], usage["session_percent"], usage["session_reset_at"]),
                         (37, 92, float(int(reset))))
        # A 5 hour value that was seen before its window began is from an older window, whatever the week says.
        self.own_cache(weeklyUsage=10, weeklyResetAt=self.stamp(self.now + 3 * 86400), observedAt=self.now - 900,
                       sessionUsage=92, sessionResetAt=self.stamp(self.now + 4.5 * 3600),
                       sessionObservedAt=self.now - 7200)
        with self.no_request():
            self.assertEqual(core.claude_usage()["session_percent"], None)

    # -- Review finding on the recommendation: week with its reset, workspace limit, unseen 5 hours ----

    def test_weekly_limit_names_the_reset_of_the_week(self):
        from ah01 import cards
        self.local_only()
        week_reset = self.now + 2 * 86400
        self.cc_usage(weeklyUsage=96, weeklyResetAt=self.stamp(week_reset),
                      sessionUsage=5, sessionResetAt=self.stamp(self.now + 3600))
        with self.no_request():
            report = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "de"
            german = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "en"
        stamp = self.day_clock(week_reset)
        self.assertEqual(report["recommendation"], f"SPARE (week 96% >= 70%, resets {stamp})")
        self.assertEqual(german["recommendation"], f"SCHONEN (Woche 96% >= 70%, Reset {stamp})")
        self.assertEqual(report["weekly_reset_at"], runs.iso(int(week_reset)))
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"claude": report})
        self.assertEqual(cards.quota_line(bus_dir), "claude 96% (limit 70)", "a low 5 hour window is no note")
        # Codex: the reset of the week comes from the same record as its usage.
        self.codex_only()
        self.codex_rollout({"primary": {"used_percent": 5.0, "window_minutes": 300, "resets_at": int(self.now + 3600)},
                            "secondary": {"used_percent": 96.0, "window_minutes": 10080,
                                          "resets_at": int(week_reset)}})
        report = core.quota_report()["codex"]
        self.assertEqual(report["recommendation"], f"SPARE (week 96% >= 85%, resets {stamp})")
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(core.quota_report()["codex"]["recommendation"],
                         f"SCHONEN (Woche 96% >= 85%, Reset {stamp})")

    def test_workspace_limit_is_named_as_such_and_never_with_the_five_hour_reset(self):
        # The case of the review: week 96 percent, 5 hour window 5 percent, and the workspace is out of credits.
        from ah01 import cards
        week_reset, short_reset = int(self.now + 2 * 86400), int(self.now + 3600)
        for kind in ("workspace_owner_credits_depleted", "workspace_member_credits_depleted",
                     "workspace_owner_usage_limit_reached", "workspace_member_usage_limit_reached"):
            limits = {"primary": {"used_percent": 5.0, "window_minutes": 300, "resets_at": short_reset},
                      "secondary": {"used_percent": 96.0, "window_minutes": 10080, "resets_at": week_reset},
                      "rate_limit_reached_type": kind}
            self.assertEqual(core.codex_limit(limits, self.now - 600, self.now),
                             {"reached": True, "scope": "workspace", "reset_at": None,
                              "until": self.now - 600 + core.SESSION_WINDOW_S}, kind)
        self.codex_only()
        self.codex_rollout(limits)
        report = core.quota_report()["codex"]
        stamp = self.day_clock(week_reset)
        self.assertEqual(report["recommendation"], f"SPARE (week 96% >= 85%, resets {stamp}; workspace limit reached)")
        self.assertNotIn(self.clock(short_reset), report["recommendation"].replace(stamp, ""))
        self.assertEqual((report["rate_limit_reached"], report["rate_limit_scope"]), (True, "workspace"))
        # Without a record timestamp, the window starts at the file write, not at setUp.
        rollout = os.path.join(os.environ["CODEX_HOME"], "sessions", "rollout-1.jsonl")
        until = int(os.path.getmtime(rollout) + core.SESSION_WINDOW_S)
        self.assertEqual(report["rate_limit_until"], runs.iso(until))
        os.environ["AH01_LANG"] = "de"
        self.assertEqual(core.quota_report()["codex"]["recommendation"],
                         f"SCHONEN (Woche 96% >= 85%, Reset {stamp}; Workspace-Limit erreicht)")
        os.environ["AH01_LANG"] = "en"
        _, bus_dir = self.make_run()
        core.publish_quota(bus_dir, {"codex": report})
        self.assertEqual(cards.quota_line(bus_dir), "codex 96% (limit 85, workspace limit)")
        self.assertEqual(cards.quota_line(bus_dir, lang="de"), "codex 96% (Grenze 85, Workspace-Limit)")
        # The end of the 5 hour window does not end the workspace limit: the card keeps naming it.
        info = dict(report)
        self.assertEqual(cards.session_hint(info, 90, now=short_reset + 60), "workspace limit")
        self.assertEqual(cards.session_hint(info, 90, german=True, now=short_reset + 60), "Workspace-Limit")
        # Next to a 5 hour window that is itself high, both are named, each with what belongs to it.
        high = dict(report, session_percent=93.0)
        self.assertEqual(cards.session_hint(high, 90, now=self.now),
                         f"5h 93% resets {self.clock(short_reset)}, workspace limit")
        # A snapshot nobody refreshed stops naming the limit once the record no longer counts.
        self.assertEqual(cards.session_hint(info, 90, now=until - 1), "workspace limit")
        self.assertEqual(cards.session_hint(info, 90, now=until), "")
        # Without a weekly limit the workspace limit alone spares the agent, again without a time.
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = "none"\n')
        self.assertEqual(core.quota_report()["codex"]["recommendation"], "SPARE (workspace limit reached)")

    def test_configured_five_hour_limit_without_a_measurement_is_said_as_it_is(self):
        # quota_limits "none", session_limits 90, and no 5 hour value: not "no limit configured".
        self.local_only('[quota_limits]\nclaude = "none"\n[session_limits]\nclaude = 90\n')
        self.cc_usage()  # a status line that writes no 5 hour fields
        with self.no_request():
            report = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "de"
            german = core.quota_report()["claude"]
            os.environ["AH01_LANG"] = "en"
        self.assertEqual((report["session_percent"], report["session_threshold_percent"]), (None, 90))
        self.assertEqual((report["allow_normal_use"], report["recommendation"]),
                         (True, "FREE (5h limit 90%, no current 5h value)"))
        self.assertEqual(german["recommendation"], "FREI (5h-Grenze 90%, kein aktueller 5h-Messwert)")
        # Codex on a plan without a short-term window, and agy with a 5 hour limit of its own.
        self.configure('enabled_agents = ["codex", "agy"]\n[quota_limits]\ncodex = "none"\n'
                       '[session_limits]\ncodex = 80\nagy = 75\n')
        self.codex_rollout({"primary": {"used_percent": 3.0, "window_minutes": 10080,
                                        "resets_at": int(self.now + 86400)}, "secondary": None})
        report = core.quota_report()
        self.assertEqual(report["codex"]["recommendation"], "FREE (5h limit 80%, no current 5h value)")
        self.assertEqual(report["agy"]["recommendation"], "FREE (5h limit 75%, no current 5h value)")
        # With neither limit the old sentence is still the true one.
        self.configure('enabled_agents = ["codex"]\n[quota_limits]\ncodex = "none"\n[session_limits]\ncodex = "none"\n')
        self.assertEqual(core.quota_report()["codex"]["recommendation"], "FREE (no limit configured)")

    def test_codex_record_is_found_below_lines_that_only_mention_the_word(self):
        self.codex_only()
        self.codex_rollout({"primary": {"used_percent": 94.0, "window_minutes": 10080}})
        with open(os.path.join(os.environ["CODEX_HOME"], "sessions", "rollout-1.jsonl"), "a",
                  encoding="utf-8") as handle:
            handle.write(json.dumps({"type": "response_item", "payload": {"text": "handle rate_limit errors"}}) + "\n")
            handle.write("not json at all: rate_limit\n")
        self.assertEqual(core.codex_weekly(), 94.0)

    def test_quota_line_mentions_the_five_hour_window_only_when_it_matters(self):
        from ah01 import cards
        self.configure('enabled_agents = ["claude", "codex", "agy"]\n[session_limits]\ncodex = 60\n')
        _, bus_dir = self.make_run()
        reset = self.now + 3000
        at = self.clock(reset)

        def line(**codex):
            snapshot = {"claude": {"weekly_percent": 37, "session_percent": 79.4,
                                   "session_reset_at": runs.iso(reset)},
                        "codex": dict({"weekly_percent": 12}, **codex), "agy": {}}
            self.write(core.runtime(bus_dir, "quota.json"), json.dumps(snapshot))
            return cards.quota_line(bus_dir)

        self.assertEqual(line(), "agy no limit · claude 37% (limit 70) · codex 12% (limit 85)")
        self.assertEqual(line(session_percent=59.4, session_reset_at=runs.iso(reset)),
                         "agy no limit · claude 37% (limit 70) · codex 12% (limit 85)")
        self.assertEqual(line(session_percent=60, session_reset_at=runs.iso(reset)),
                         f"agy no limit · claude 37% (limit 70) · codex 12% (limit 85, 5h 60% resets {at})",
                         "at its own limit, also below 80 percent")
        self.assertEqual(line(session_percent=100, session_reset_at=runs.iso(reset), rate_limit_reached=True),
                         f"agy no limit · claude 37% (limit 70) · codex 12% (limit 85, 5h 100% resets {at})")
        self.assertEqual(line(session_percent=100, session_reset_at=runs.iso(self.now - 5)),
                         "agy no limit · claude 37% (limit 70) · codex 12% (limit 85)",
                         "a snapshot from before the reset says nothing about the window of now")
        self.assertEqual(line(session_percent="much", rate_limit_reached="yes"),
                         "agy no limit · claude 37% (limit 70) · codex 12% (limit 85)")
        self.configure('enabled_agents = ["claude"]\n[quota_limits]\nclaude = "none"\n')
        self.write(core.runtime(bus_dir, "quota.json"), json.dumps(
            {"claude": {"session_percent": 88, "session_reset_at": runs.iso(reset)}}))
        self.assertEqual(cards.quota_line(bus_dir), f"claude no limit (5h 88% resets {at})")
        self.assertEqual(cards.quota_line(bus_dir, lang="de"), f"claude ohne Grenze (5h 88% Reset {at})")


class Watch(CoreCase):
    def setUp(self):
        super().setUp()
        os.environ["AH01_WATCH_INTERVAL"] = "0.05"
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus, [worker("builder")])

    def result(self, text, age=5.0):
        path = self.write(os.path.join(self.bus, "result-builder.md"), text)
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))

    def test_targeted_watch_reports_window_capacity_and_current_board_on_event_and_timeout(self):
        self.configure("[layout]\nmax_workers_in_window = 5\n")
        self.adapter.workers += [worker("idle", status="idle"), worker("closed", status="closed"),
                                 worker("overflow", window_id="window:2")]
        self.result("QUESTION: Which format?\n")
        board = self.write(os.path.join(self.bus, "board.md"), "- Design\n- [ ] Implement ⟳\n")
        for code, outcome, items in [(0, "event", ["Design"]), (124, "timeout", ["Test", "Review"]),
                                     (124, "timeout", [])]:
            with self.subTest(outcome=outcome, items=items):
                if outcome == "timeout":
                    self.write(board, "".join(f"- [ ] {item}\n" for item in items))
                actual, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["builder", "--timeout", "0.05"])
                self.assertEqual((actual, out["outcome"], out["free_slots"]), (code, outcome, 3))
                self.assertEqual((out["parked_board_count"], out["parked_board_items"]), (len(items), items))
                self.assertEqual("parallel" in out["hint"], bool(items))
                self.assertEqual("Never queue them behind a running worker" in out["hint"], bool(items))
                self.assertEqual([w["name"] for w in out["workers"]], ["builder"])

    def test_observation_failure_preserves_capacity_for_unwatched_workers(self):
        self.adapter.workers.append(worker("other"))
        def hiccup(call):
            if call > 1:
                raise core.HostError("offline")
        self.adapter.on_observe = hiccup
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["builder", "--timeout", "0.05"])
        self.assertEqual((code, out["free_slots"]), (124, core.config.load().max_workers_in_window - 2))

    def test_missing_window_counts_all_workers_and_free_slots_cannot_be_negative(self):
        self.configure("[layout]\nmax_workers_in_window = 1\n")
        self.adapter.ctx.update(window_id=None, bus_dir=None)
        self.adapter.workers.append(worker("overflow", window_id="window:2"))
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.05"])
        self.assertEqual((code, out["free_slots"], out["parked_board_count"], out["parked_board_items"]),
                         (124, 0, 0, []))

    def test_gallery_event_during_poll_and_deduplication_across_watches(self):
        from ah01 import gallery
        path = os.path.join(self.bus, "gallery.json")
        gallery.update_manifest(path, {"/draft.png": "image"})
        def finish_review(call):
            if call == 2:
                gallery.complete_review(path)
        self.adapter.on_observe = finish_review
        def watch():
            return self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])
        code, event, _ = watch()
        self.assertEqual((code, event["outcome"]), (0, "event"))
        trigger, = event["triggers"]
        self.assertEqual((trigger["block_id"], trigger["name"], trigger["type"]), ("", "gallery", "gallery_review"))
        summary = event["gallery_review"]
        self.assertTrue(summary["completed"])
        self.assertEqual((summary["neutral"], summary["up"]), (1, 0))
        self.assertIn("--gallery list --json", event["hint"])
        saved = core.load_state(core.runtime(self.bus, ".watch-state.json"))["gallery_review"]
        self.assertEqual(saved, {k: summary[k] for k in ("review_revision", "completed_at")})
        self.assertEqual(watch()[0], 124)
        self.adapter.workers.clear()
        gallery.complete_review(path)
        self.assertEqual(watch()[0], 0)
        self.assertEqual(watch()[1]["outcome"], "no_workers")

    def test_empty_window_reports_parked_legacy_board(self):
        self.adapter.workers.clear()
        self.write(os.path.join(self.bus, "offen.md"), "- Ready\n")
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", [])
        self.assertEqual((code, out["outcome"], out["free_slots"]), (2, "no_workers", core.config.load().max_workers_in_window))
        self.assertEqual(out["parked_board_items"], ["Ready"])
        self.assertIn("parallel", out["hint"])

    def test_question_as_first_line_of_an_existing_result(self):
        for word in protocol.QUESTION_WORDS:
            self.result(f"{word}: which port?\n")
            try:
                os.unlink(core.runtime(self.bus, ".watch-state.json"))
            except OSError:
                pass
            code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "2"])
            self.assertEqual(code, 0, word)
            self.assertEqual(out["outcome"], "event")
            self.assertEqual([(trig["type"], trig["name"], trig["block_id"]) for trig in out["triggers"]],
                             [("question", "builder", "block:builder")])
            self.assertIn("--send-key", out["hint"])
            self.assertEqual(out["workers"][0]["result"]["status_key"], "question")

    def test_reported_question_is_not_reported_twice(self):
        self.result("QUESTION: which port?\n")
        self.assertEqual(self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "2"])[0], 0)
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual((code, out["outcome"]), (124, "timeout"))
        self.assertEqual(out["workers"][0]["open_question"], "result-builder.md: QUESTION: which port?")

    def test_new_result_file(self):
        def write_result(call):
            if call == 2:
                self.result("STATUS: DONE\n\nall good\n", age=3.0)

        self.adapter.on_observe = write_result
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["builder", "--timeout", "3"])
        self.assertEqual(code, 0)
        self.assertEqual(out["triggers"][0]["type"], "result")
        self.assertIn("STATUS: DONE", out["triggers"][0]["detail"])
        self.assertEqual((out["workers"][0]["result"]["first_line"], out["workers"][0]["result"]["status_key"]),
                         ("STATUS: DONE", "done"))

    def test_question_in_the_visible_text_needs_a_second_look(self):
        self.adapter.tails["block:builder"] = ["working on it", "Do you want to overwrite config.toml?",
                                                "❯ 1. Yes", "  2. No"]
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual(code, 0)
        self.assertGreaterEqual(self.adapter.observed, 2, "a question is confirmed in the next tick")
        self.assertEqual(out["triggers"][0]["type"], "question")
        self.assertEqual(out["workers"][0]["visible_tail"][-1], "  2. No")

    def test_status_events_and_gone_block(self):
        self.adapter.workers = [worker("builder", status="done")]
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "2"])
        self.assertEqual((code, out["triggers"][0]["type"], out["triggers"][0]["detail"]),
                         (0, "status", "agent_status done"))
        self.adapter.workers = [worker("builder")]
        self.adapter.observed = 0

        def vanish(call):
            if call == 2:
                self.adapter.workers = []

        self.adapter.on_observe = vanish
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "2"])
        self.assertEqual((code, out["triggers"][0]["type"], out["workers"][0]["status"]),
                         (0, "block_gone", "closed"))

    def test_query_error_is_never_an_event(self):
        self.adapter.workers = [worker("builder", status="done", query_error="process: timeout")]
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual((code, out["outcome"]), (124, "timeout"))
        self.assertEqual(out["workers"][0]["status"], "error")

    def test_context_at_the_rotation_threshold_from_the_config(self):
        self.configure("[context]\nworker_rotation_percent = 40\n")
        entry = runs.ctx_entry("claude", "worker", "builder", "block:builder", "sess-1", percent=41,
                               source="claude_statusline")
        self.assertTrue(runs.write_ctx(self.bus, runs.ctx_key("worker", "builder", "block:builder"), entry))
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "2"])
        self.assertEqual(code, 0)
        self.assertEqual(out["triggers"][0]["type"], "context")
        self.assertEqual(out["triggers"][0]["detail"]["threshold_percent"], 40)
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual(code, 124, "reported once per session")

    LIMIT_SCREEN = ["⏺ I will now run the test suite.", "", "You've hit your limit · resets 3pm (Europe/Berlin)",
                    "", "╭──────────╮", "│ ❯        │", "╰──────────╯", "  ? for shortcuts"]

    def stopped(self, tail, status="idle", prompted=True, **extra):
        """A worker that stands still with this screen. prompted: the registry of the run records the
        prompt it was given, the proof that it had work to do (core.work_proven)."""
        self.adapter.workers = [worker("builder", status=status, **extra)]
        self.adapter.tails["block:builder"] = list(tail)
        entry = {"name": "builder", "last_prompt_at": time.time() - 60} if prompted else {"name": "builder"}
        core.registry_update(self.bus, lambda reg: reg.update({"block:builder": entry}))

    def forget_watch(self):
        """Drops what earlier watch runs of the test remembered about the worker."""
        try:
            os.unlink(core.runtime(self.bus, ".watch-state.json"))
        except OSError:
            pass

    def watch_types(self, timeout="0.3"):
        """Trigger types of one watch run and the entry of the worker."""
        _, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", timeout])
        return [trig["type"] for trig in out["triggers"]], out["workers"][0]

    def test_rate_limit_wall_of_a_stopped_worker_is_reported_once(self):
        self.stopped(self.LIMIT_SCREEN)
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual((code, out["outcome"]), (0, "event"))
        self.assertGreaterEqual(self.adapter.observed, 2, "the message is confirmed in the next tick")
        self.assertEqual([(trig["type"], trig["name"], trig["detail"]) for trig in out["triggers"]],
                         [("rate_limit", "builder", "You've hit your limit · resets 3pm (Europe/Berlin)")])
        for word in ("ah01 --quota", "ah01 --spawn", "another free client", "ah01 --watch"):
            self.assertIn(word, out["hint"])
        self.assertIn("You've hit your limit · resets 3pm (Europe/Berlin)", out["workers"][0]["visible_tail"])
        # The same message is still on the screen: the next watch does not report it a second time.
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.3"])
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
        self.assertEqual(out["workers"][0]["rate_limit"], "You've hit your limit · resets 3pm (Europe/Berlin)")
        # After it is gone, a new wall counts again.
        self.adapter.tails["block:builder"] = ["working again"]
        self.assertEqual(self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])[0], 124)
        self.stopped(["■ You've hit your usage limit. Upgrade to Pro or try again in 3 hours 12 minutes.", "› "])
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual((code, out["triggers"][0]["type"]), (0, "rate_limit"))

    def test_rate_limit_hint_in_german(self):
        os.environ["AH01_LANG"] = "de"
        self.stopped(["✕ [API Error: You have exhausted your capacity on this model.]", "> "])
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual((code, out["triggers"][0]["type"]), (0, "rate_limit"))
        for word in ("Rate-Limit", "ah01 --quota", "ah01 --spawn", "anderen freien Client"):
            self.assertIn(word, out["hint"])
        self.assertNotIn("\u2013", out["hint"])
        self.assertNotIn("\u2014", out["hint"])

    def test_running_turn_is_never_a_rate_limit_wall(self):
        # The client retries by itself while the turn runs, whatever the status record says.
        self.stopped(self.LIMIT_SCREEN, status="working")
        self.assertEqual(self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.3"])[0], 124)
        # A status record that already says idle while the screen still shows the running turn.
        for spinner in ("✻ Percolating… (12s · esc to interrupt)", "• Working (14s • esc to interrupt)",
                        "esc to cancel  Gemini 3 Pro"):
            self.stopped(self.LIMIT_SCREEN[:3] + [spinner])
            types, entry = self.watch_types()
            self.assertNotIn("rate_limit", types + list(entry), spinner)
        self.stopped(["API Error (429 Too Many Requests) · Retrying in 5 seconds… (attempt 3/10)", "❯ "])
        types, entry = self.watch_types()
        self.assertNotIn("rate_limit", types + list(entry), "an announced retry is no wall")

    def test_delivered_report_means_no_rate_limit_event(self):
        task = self.write(os.path.join(self.bus, "task-builder.md"), "# Build the cart\n")
        os.utime(task, (time.time() - 600, time.time() - 600))
        for first_line in ("STATUS: DONE", "STATUS: FERTIG", "STATUS: APPROVED", "STATUS: SPLIT RECOMMENDED"):
            self.result(first_line + "\n\nall good\n", age=60)
            self.stopped(self.LIMIT_SCREEN)
            types, entry = self.watch_types()
            self.assertNotIn("rate_limit", types + list(entry), first_line)
        # A report from an earlier task is no delivery of the task the worker is on now.
        os.utime(task, (time.time() - 5, time.time() - 5))
        types, entry = self.watch_types("3")
        self.assertEqual(types, ["rate_limit"])
        self.assertEqual(entry["rate_limit"], "You've hit your limit · resets 3pm (Europe/Berlin)")

    def test_open_question_report_does_not_hide_the_rate_limit(self):
        self.result("QUESTION: which port?\n", age=60)
        self.stopped(self.LIMIT_SCREEN)
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual(code, 0)
        self.assertIn("rate_limit", {trig["type"] for trig in out["triggers"]} | set(out["workers"][0]))

    def test_rate_limit_words_in_ordinary_text_never_trigger(self):
        for tail in (
                ["⏺ The API returns 429 Too Many Requests when the rate limit is exceeded, so I added a retry."],
                ["⏺ Done. Summary:", "- Rate limit reached: now handled by the watch loop",
                 "- quota exceeded: covered by a test"],
                ["I added `You've hit your limit` and `rate limit exceeded` to the patterns."],
                ['The CLI prints "You\'ve hit your usage limit" in that case.'],
                ["⏺ Rate limit reached handling is done and tested."],
                ["Status 429 is now retried three times.", "Error: expected 429 but got 200"],
                ["If you see You've hit your limit, wait for the reset."],
                ["```", "You've hit your limit · resets 3pm", "Rate limit exceeded", "```"],
                ["```text", "API Error: 429 Too Many Requests"],          # a code block that is still open
                ["1234:    \"rate limit exceeded\",", "error: retries exhausted"]):
            self.assertEqual(core.find_rate_limit(tail), (None, ""), tail)
            self.stopped(tail + ["❯ "])
            code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.25"])
            self.assertEqual((code, out["triggers"]), (124, []), tail)
        # Above the lower part of the screen the message is history, not the state of the worker.
        old = ["You've hit your limit · resets 3pm"] + [f"line {n}" for n in range(core.PROMPT_LINES)]
        self.assertEqual(core.find_rate_limit(old), (None, ""))

    def test_real_limit_messages_of_the_three_clients_are_recognised(self):
        for line in (
                "You've hit your limit · resets 3pm (Europe/Berlin)",
                "  ⎿  You’ve hit your session limit · resets 4pm",
                "Claude usage limit reached. Your limit will reset at 3pm.",
                "5-hour limit reached ∙ resets 4pm",
                "Weekly limit reached · resets Nov 28, 9am",
                '  ⎿  API Error: 429 {"type":"error","error":{"type":"rate_limit_error","message":"Too much."}}',
                "■ You've hit your usage limit. Upgrade to Pro or try again in 3 hours 12 minutes.",
                "stream error: exceeded retry limit, last status: 429 Too Many Requests",
                "■ Rate limit reached for the model in your organization. Please try again in 20s.",
                "Rate limit exceeded, please try again in 20s.", "Too many requests (retry after 30s)",
                "⏺ You've hit your limit · resets 3pm (Europe/Berlin)",
                '⏺ API Error: 429 {"type":"error","error":{"type":"rate_limit_error","message":"Too much."}}',
                "● Claude usage limit reached. Your limit will reset at 3pm.",
                "Rate limit exceeded", "429 Too Many Requests", "HTTP 429: Too Many Requests", "Error: status 429",
                "Too many requests.", "error: usage limit reached",
                "Quota exceeded for quota metric 'Generate Content API requests per minute'",
                "✕ [API Error: You have exhausted your capacity on this model. Your quota will reset after 2h30m.]",
                '[API Error: {"error":{"code":429,"message":"Resource has been exhausted.","status":"RESOURCE_EXHAUSTED"}}]'):
            digest, shown = core.find_rate_limit(["some output", line, "", "❯ "])
            self.assertIsNotNone(digest, line)
            self.assertEqual(shown, " ".join(line.split())[:160])

    # -- Review findings on the rate limit detection ------------------------------------------------

    def test_announced_retry_belongs_to_the_error_above_it(self):
        # The case of the review: the error line and the retry announcement are two lines. As long as
        # the retry is the newest word of the client on the request, the request is still running.
        retrying = ["⏺ I will now run the test suite.", "", "API Error: 429 Too Many Requests",
                    "Retrying in 5 seconds (attempt 3/10)"]
        for tail in (retrying, retrying + ["", "❯ "], retrying[2:],
                     ["  ⎿  API Error: 429 Too Many Requests", "     Retrying in 5 seconds… (attempt 3/10)", "", "❯ "],
                     ["You've hit your limit · resets 3pm", "Retrying in 9 seconds (attempt 4/10)"],
                     ["Rate limit exceeded", "", "Retrying in 9 seconds (attempt 4/10)"]):
            self.assertEqual(core.find_rate_limit(tail), (None, ""), tail)
            self.forget_watch()
            self.stopped(tail)
            types, entry = self.watch_types("0.4")  # the screen stays as it is over several ticks
            self.assertEqual((types, "rate_limit" in entry), ([], False), tail)
        # After the last retry the client gives up: the message below it is final.
        final = retrying + ["API Error: 429 Too Many Requests", "", "❯ "]
        self.assertEqual(core.find_rate_limit(final)[1], "API Error: 429 Too Many Requests")
        self.forget_watch()
        self.stopped(final)
        self.assertEqual(self.watch_types("3")[0], ["rate_limit"])

    def test_answer_of_the_agent_about_a_limit_is_no_wall(self):
        # The case of the review: the agent reports that a 429 test passed. Such sentences begin with
        # the same words as a client message, behind the marker of an answer.
        for tail in (
                ["⏺ HTTP 429: the upstream test passed after the retry."],
                ["● HTTP 429: the upstream test passed after the retry."],
                ["⏺ Rate limit reached: the client now backs off and the test is green."],
                ["⏺ Rate limit exceeded, so I added a backoff of two seconds."],
                ["⏺ Too many requests; I reduced the concurrency to four."],
                ["⏺ 429 Too Many Requests is now retried three times."],
                ["⏺ Quota exceeded: covered by the new test."],
                ["⏺ Error: status 429 was the cause, it is fixed now."],
                ["⏺ API Error 429 is now handled by the retry."],
                # The case of the recheck: the status line of the error, and a sentence that goes on.
                ["⏺ API Error: 429 Too Many Requests is now covered by the passing retry test."],
                ["● API Error: 429 Too Many Requests, which the new retry test covers."],
                ["⏺ API Error: 429 rate_limit_error was the cause of the red run."],
                ["⏺ API Error (429) is what the mock answers in the test."],
                ["⏺ Fixed it:", "  API Error: 429 Too Many Requests is now covered by the passing retry test."],
                ["⏺ You've hit your limit is the sentence the watch looks for."],
                ["• HTTP 429: the upstream test passed after the retry."],        # Codex
                ["✦ Rate limit exceeded, so I added a backoff."],                  # Antigravity
                # The lines that continue an answer belong to it.
                ["⏺ The run is green. Details:", "  HTTP 429: the upstream test passed after the retry.",
                 "  Rate limit exceeded", "  Too many requests."],
                ["⏺ Summary:", "", "  HTTP 429", "", "  That status is retried now."],
                # Without a marker the sentence still has to be the whole message.
                ["HTTP 429: the upstream test passed after the retry."],
                ["Rate limit reached: now handled by the watch loop."],
                ["Too many requests, which is why the batch is smaller now."],
                ["429 Too Many Requests is what the mock returns."],
                # A tool result that names a limit, and the agent carried on below it.
                ["⏺ Bash(curl -s https://example.invalid)", "  ⎿  Error: status 429", "",
                 "⏺ The endpoint throttles, I added a retry."],
                ["■ stream error: 429 Too Many Requests", "• I will wait and try a smaller batch."]):
            self.assertEqual(core.find_rate_limit(tail), (None, ""), tail)
            self.assertEqual(core.find_rate_limit(tail + ["", "❯ "]), (None, ""), tail)
            self.forget_watch()
            self.stopped(tail + ["", "❯ "], status="done")
            code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.3"])
            self.assertNotIn("rate_limit", [trig["type"] for trig in out["triggers"]], tail)
            self.assertNotIn("rate_limit", out["workers"][0], tail)
        # The sentences only a client says about itself still count below an answer of the agent.
        for line in ("You've hit your limit · resets 3pm (Europe/Berlin)", "5-hour limit reached ∙ resets 4pm",
                     '  ⎿  API Error: 429 {"type":"error","error":{"type":"rate_limit_error"}}',
                     "■ Rate limit reached for the model in your organization. Please try again in 20s.",
                     "✕ [API Error: You have exhausted your capacity on this model.]"):
            tail = ["⏺ I will now run the test suite.", "", line, "", "❯ "]
            self.assertEqual(core.find_rate_limit(tail)[1], " ".join(line.split()), line)

    def test_code_block_with_tildes_is_masked_like_one_with_backticks(self):
        for tail in (["~~~", "HTTP 429", "You've hit your limit · resets 3pm", "~~~"],
                     ["~~~text", "API Error: 429 Too Many Requests", "~~~", "", "❯ "],
                     ["~~~~", "Rate limit exceeded", "~~~~"],
                     ["~~~", "Rate limit exceeded"],                          # a block that is still open
                     ["```", "~~~", "Rate limit exceeded", "```"],            # tildes inside backticks are code
                     ["~~~", "```", "Rate limit exceeded", "~~~"]):
            self.assertEqual(core.find_rate_limit(tail), (None, ""), tail)
        self.assertEqual(core.code_block_rows(["a", "~~~", "b", "~~~", "c"]), {1, 2, 3})
        self.assertEqual(core.code_block_rows(["~~~", "```", "b", "~~~", "c", "```", "d"]), {0, 1, 2, 3, 5, 6},
                         "a fence only ends a block of its own kind")
        # A question inside such a block is quoted code as well (find_question shares the masking).
        self.assertEqual(core.find_question(["~~~", "Do you want to overwrite config.toml?", "~~~"]), (None, []))
        # Below a closed block the screen counts again.
        tail = ["~~~", "HTTP 429", "~~~", "", "You've hit your limit · resets 3pm", "❯ "]
        self.assertEqual(core.find_rate_limit(tail)[1], "You've hit your limit · resets 3pm")
        # Tildes inside other text open no block: a compiler underlines code that way.
        tail = ["src/main.c:4:5: error: expected ';'", "    foo(bar", "    ~~~~^~~", "~~~ and more text", "",
                "You've hit your limit · resets 3pm", "❯ "]
        self.assertEqual(core.code_block_rows(tail), set())
        self.assertEqual(core.find_rate_limit(tail)[1], "You've hit your limit · resets 3pm")
        self.assertEqual(core.code_block_rows(["  ~~~python", "x = 1", "  ~~~  "]), {0, 1, 2})

    def test_api_error_of_the_client_is_still_recognised_in_every_real_form(self):
        # The counterpart to the prose above: the error as the client prints it, also behind the
        # marker Claude Code puts in front of it.
        for line in ("API Error: 429 Too Many Requests", "⏺ API Error: 429 Too Many Requests",
                     "● API Error: 429 Too Many Requests.", "  ⎿  API Error: 429 Too Many Requests",
                     "⏺ API Error: 429", "API Error (429 Too Many Requests)",
                     '⏺ API Error: 429 {"type":"error","error":{"type":"rate_limit_error","message":"Too much."}}',
                     "⏺ API Error: 429 rate_limit_error", "⏺ API Error: 429 Too Many Requests · try again later",
                     '⏺ [API Error: {"error":{"code":429,"message":"Resource has been exhausted."}}]'):
            for tail in ([line], ["⏺ I will now run the test suite.", "", line, "", "❯ "]):
                self.assertEqual(core.find_rate_limit(tail)[1], " ".join(line.split()), tail)
        self.forget_watch()
        self.stopped(["⏺ I will now run the test suite.", "", "⏺ API Error: 429 Too Many Requests", "", "❯ "])
        self.assertEqual(self.watch_types("3")[0], ["rate_limit"])

    def test_code_block_only_ends_at_a_fence_as_long_as_the_one_that_opened_it(self):
        # The case of the recheck: a ~~~ block inside a ~~~~markdown block. The inner fences are code.
        review = ["~~~~markdown", "~~~", "HTTP 429", "~~~", "~~~~"]
        self.assertEqual(core.code_block_rows(review), {0, 1, 2, 3, 4})
        self.assertEqual(core.find_rate_limit(review), (None, ""))
        self.assertEqual(core.find_rate_limit(review + ["", "❯ "]), (None, ""))
        for tail in (["````markdown", "```", "HTTP 429", "```", "````"],                  # the same with backticks
                     ["`````", "````", "```", "Rate limit exceeded", "```", "````", "`````"],
                     ["~~~~", "~~~", "You've hit your limit · resets 3pm", "~~~"],        # the outer one still open
                     ["```", "```python", "HTTP 429", "```"]):                            # text behind it: no end
            self.assertEqual(core.code_block_rows(tail), set(range(len(tail))), tail)
            self.assertEqual(core.find_rate_limit(tail), (None, ""), tail)
        self.assertEqual(core.code_block_rows(["~~~", "~~~ ", "HTTP 429"]), {0, 1}, "blanks behind a fence are fine")
        self.assertEqual(core.code_block_rows(["```", "x", "`````", "HTTP 429"]), {0, 1, 2}, "a longer fence closes")
        self.assertEqual(core.code_block_rows(["````", "x", "```", "y", "````", "z"]), {0, 1, 2, 3, 4})
        self.forget_watch()
        self.stopped(review + ["", "❯ "], status="done")
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.3"])
        self.assertNotIn("rate_limit", [trig["type"] for trig in out["triggers"]])
        self.assertNotIn("rate_limit", out["workers"][0])
        # Below the block that is really closed the screen counts again.
        wall = "You've hit your limit · resets 3pm"
        self.assertEqual(core.find_rate_limit(review + ["", wall, "❯ "])[1], wall)
        # The same masking keeps a quoted question quiet.
        self.assertEqual(core.find_question(["~~~~", "~~~", "Do you want to overwrite config.toml?", "~~~", "~~~~"]),
                         (None, []))

    def test_quoted_spinner_text_does_not_hide_a_real_message(self):
        # The case of the review: "esc to interrupt" inside a closed code block, a real message below it.
        wall = "You've hit your limit · resets 3pm (Europe/Berlin)"
        for quoted in (["```", "✻ Percolating… (12s · esc to interrupt)", "```"],
                       ["~~~", "• Working (14s • esc to interrupt)", "~~~"],
                       ["⏺ The spinner line says `esc to interrupt` while a turn runs."],
                       ['⏺ I searched the screen for "Working (" and found nothing.']):
            tail = quoted + ["", wall, "", "❯ "]
            self.assertEqual(core.find_rate_limit(tail)[1], wall, quoted)
            self.forget_watch()
            self.stopped(tail)
            self.assertEqual(self.watch_types("3")[0], ["rate_limit"], quoted)
        # The spinner itself, outside of quotes and code, still means a running turn.
        self.assertEqual(core.find_rate_limit([wall, "✻ Percolating… (12s · esc to interrupt)"]), (None, ""))

    def test_worker_without_proof_of_work_never_triggers(self):
        # The case of the review: "unknown" and an idle that was never seen working used to be enough.
        self.stopped(self.LIMIT_SCREEN, status="idle", prompted=False)
        types, entry = self.watch_types("0.4")
        self.assertEqual((types, "rate_limit" in entry), ([], False), "idle from the first look on, no prompt")
        for status in ("unknown", "idle", "error"):
            self.forget_watch()
            extra = {"query_error": "program_status: timeout"} if status == "error" else {}
            self.stopped(self.LIMIT_SCREEN, status="idle" if status == "error" else status, prompted=False, **extra)
            types, entry = self.watch_types("0.4")
            self.assertEqual((types, "rate_limit" in entry), ([], False), status)
        # "unknown" stays silent even for a worker that was given a prompt: there is no agent to stop.
        self.forget_watch()
        self.stopped(self.LIMIT_SCREEN, status="unknown")
        self.assertEqual(self.watch_types("0.4")[0], [])
        # A prompt on record is proof (the wall at the very first prompt, typical for agy).
        self.forget_watch()
        self.stopped(self.LIMIT_SCREEN, status="idle")
        self.assertEqual(self.watch_types("3")[0], ["rate_limit"])
        self.assertTrue(core.work_proven(self.bus, "block:builder", {}))
        self.assertFalse(core.work_proven(self.bus, "block:other", {}))
        self.assertTrue(core.work_proven(self.bus, "block:other", {"seen_working": True}))

    def test_idle_after_a_working_phase_the_watch_saw_is_proof(self):
        self.stopped([], status="working", prompted=False)

        def stop(call):
            if call == 2:
                self.adapter.workers = [worker("builder", status="idle", state_change_seq=2)]
                self.adapter.tails["block:builder"] = list(self.LIMIT_SCREEN)

        self.adapter.on_observe = stop
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual(code, 0)
        self.assertEqual([(trig["type"], trig["detail"]) for trig in out["triggers"]],
                         [("status", "agent_status working -> idle"),
                          ("rate_limit", "You've hit your limit · resets 3pm (Europe/Berlin)")],
                         "the status event waits for the confirmation of the message")
        self.assertIn("ah01 --quota", out["hint"])
        # The working phase is remembered: a later watch still knows that this worker had work.
        self.adapter.on_observe = None
        self.adapter.tails["block:builder"] = ["working again"]
        self.assertEqual(self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])[0], 124)
        self.adapter.tails["block:builder"] = ["■ You've hit your usage limit. Try again in 3 hours.", "› "]
        self.assertEqual(self.watch_types("3")[0], ["rate_limit"])

    def test_status_event_does_not_run_ahead_of_an_unconfirmed_rate_limit(self):
        # The case of the review: a fresh "done" or "blocked" returned in the first tick, before the
        # message on the screen could be confirmed in the second.
        for status in ("done", "blocked"):
            self.forget_watch()
            self.adapter.observed = 0
            self.stopped(self.LIMIT_SCREEN, status=status)
            code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
            self.assertEqual(code, 0, status)
            self.assertEqual([trig["type"] for trig in out["triggers"]], ["status", "rate_limit"], status)
            self.assertEqual(out["triggers"][0]["detail"], f"agent_status {status}")
            self.assertGreaterEqual(self.adapter.observed, 2, "one confirmation tick")
            for word in ("ah01 --quota", "another free client"):
                self.assertIn(word, out["hint"])
            # Both are reported once: the next watch has nothing new.
            code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.3"])
            self.assertEqual((code, out["triggers"]), (124, []), status)
        # The status event waits exactly one tick. A message that is gone by then is not reported, the
        # status is.
        self.forget_watch()
        self.adapter.observed = 0
        self.stopped(self.LIMIT_SCREEN, status="done")

        def clear(call):
            if call == 2:
                self.adapter.tails["block:builder"] = ["⏺ All done.", "❯ "]

        self.adapter.on_observe = clear
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual((code, [trig["type"] for trig in out["triggers"]]), (0, ["status"]))
        self.assertEqual(self.adapter.observed, 2)
        self.adapter.on_observe = None
        # A status event without any message on the screen returns in the first tick, as before.
        self.forget_watch()
        self.adapter.observed = 0
        self.stopped(["⏺ All done.", "❯ "], status="done")
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual(([trig["type"] for trig in out["triggers"]], self.adapter.observed), (["status"], 1))
        # An event of another worker is not held back by the unconfirmed message of this one.
        self.forget_watch()
        self.adapter.observed = 0
        self.stopped(self.LIMIT_SCREEN, status="idle")
        self.adapter.workers.append(worker("reviewer", status="done"))
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual(([(trig["type"], trig["name"]) for trig in out["triggers"]], self.adapter.observed),
                         ([("status", "reviewer")], 1))

    def test_query_error_with_a_rate_limit_on_the_screen_is_reported(self):
        # The status query failed, the screen could still be read: the message is evidence of its own.
        self.stopped(self.LIMIT_SCREEN, status="idle", query_error="program_status: timeout")
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "3"])
        self.assertEqual((code, [trig["type"] for trig in out["triggers"]]), (0, ["rate_limit"]))
        self.assertEqual(out["workers"][0]["status"], "error")

    def test_timeout_and_usage_errors(self):
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
        self.assertEqual(out["workers"][0]["result"], {"state": "missing"})
        code, out, err = self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", "9999"])
        self.assertEqual((code, out["outcome"]), (2, "error"))
        self.assertIn("ah01 --watch:", err)
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", ["nobody"])
        self.assertEqual((code, out["outcome"]), (2, "error"))
        self.adapter.workers = []
        code, out, _ = self.run_json(core.cmd_watch, self.adapter, "ah01", [])
        self.assertEqual((code, out["outcome"], out["window_id"]), (2, "no_workers", "window:1"))


class Acceptance(CoreCase):
    IDLE = {"status": "idle", "idle": True}
    WORKING = {"status": "working", "idle": False}

    def clock(self):
        ticks = iter(x * 0.25 for x in range(1000))
        return lambda: next(ticks)

    def test_fresh_transition_is_accepted(self):
        adapter = FakeAdapter()
        adapter.states = [dict(self.IDLE), dict(self.WORKING)]
        accepted, reason, after, _ = core.wait_for_acceptance(adapter, {}, "block:w", "go", dict(self.IDLE), 5,
                                                              sleep=lambda s: None, now=self.clock())
        self.assertTrue(accepted)
        self.assertEqual(reason, "status record changed to working")
        self.assertEqual(after["status"], "working")

    def test_working_before_the_send_never_counts(self):
        adapter = FakeAdapter()
        adapter.states = [dict(self.WORKING)]
        accepted, reason, _, _ = core.wait_for_acceptance(adapter, {}, "block:w", "go", dict(self.WORKING), 2,
                                                          sleep=lambda s: None, now=self.clock())
        self.assertFalse(accepted)
        self.assertIn("already working before the send", reason)
        self.assertIn("sent exactly once", reason)

    def test_rest_after_the_send_becomes_the_reference(self):
        adapter = FakeAdapter()
        adapter.states = [dict(self.WORKING), dict(self.IDLE), dict(self.WORKING)]
        accepted, _, _, _ = core.wait_for_acceptance(adapter, {}, "block:w", "go", dict(self.WORKING), 5,
                                                     sleep=lambda s: None, now=self.clock())
        self.assertTrue(accepted)

    def test_unreadable_state(self):
        adapter = FakeAdapter()
        adapter.states = [core.HostError("capture: timeout")]
        accepted, reason, after, _ = core.wait_for_acceptance(adapter, {}, "block:w", "go", dict(self.IDLE), 1,
                                                              sleep=lambda s: None, now=self.clock())
        self.assertFalse(accepted)
        self.assertEqual(after["status"], "error")
        self.assertIn("capture: timeout", reason)

    def test_cmd_prompt_sends_once_and_marks_the_registry(self):
        _, bus = self.make_run()
        core.registry_update(bus, lambda reg: reg.update({"block:builder": {"name": "builder"}}))
        adapter = FakeAdapter(bus, [worker("builder", status="idle")])
        adapter.states = [dict(self.IDLE), dict(self.WORKING)]
        code, out, _ = self.run_json(core.cmd_prompt, adapter, "ah01", ["builder", "--wait", "▶ add item 2"])
        self.assertEqual(code, 0)
        self.assertEqual(adapter.prompts, [("block:builder", "▶ add item 2")])
        self.assertEqual((out["accepted"], out["sent"], out["block_id"]), (True, 1, "block:builder"))
        self.assertIn("last_prompt_at", core.registry_load(bus)["block:builder"])
        adapter.states = [dict(self.WORKING)]
        code, out, err = self.run_json(core.cmd_prompt, adapter, "ah01",
                                       ["builder", "--timeout", "0.3", "again"])
        self.assertEqual((code, out["accepted"]), (1, False))
        self.assertEqual(len(adapter.prompts), 2, "never sent a second time")
        self.assertIn("acceptance not confirmed", err)

    def test_cmd_prompt_counts_as_work_in_the_run(self):
        _, bus = self.make_run()
        core.registry_update(bus, lambda reg: reg.update({"block:builder": {"name": "builder"}}))
        adapter = FakeAdapter(bus, [worker("builder", status="idle")])
        self.run_json(core.cmd_prompt, adapter, "ah01", ["builder", "go on"])
        with open(runs.runtime_path(bus, runs.ACTIVITY_FILE), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["active_seconds"], 0.0)          # the first sign starts at zero

    def test_read_and_send_key(self):
        adapter = FakeAdapter(None, [worker("builder")])
        adapter.tails["block:builder"] = [f"line {n}" for n in range(50)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(core.cmd_read(adapter, "ah01", ["builder", "--lines", "2"]), 0)
        self.assertEqual(out.getvalue(), "line 48\nline 49\n")
        code, result, _ = self.run_json(core.cmd_send_key, adapter, "ah01", ["block:raw", "esc"])
        self.assertEqual((code, adapter.keys), (0, [("block:raw", ["esc"])]))
        with self.assertRaises(core.HostError):
            core.cmd_read(adapter, "ah01", ["nobody"])
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(core.main(["--read"], adapter=adapter), 2)
        self.assertIn("Usage: ah01 --read", err.getvalue())


class HandoverSetup(CoreCase):
    """A run whose previous conductor block:old handed over to block:new."""

    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus, block="block:new")
        self.transcript = os.path.join(self.tmp, "session.jsonl")
        self.handover_time = time.time() - 100
        entry = runs.ctx_entry("claude", "conductor", "", "block:old", "sess-old", percent=66,
                               source="claude_statusline", transcript_path=self.transcript)
        runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"), entry)
        self.previous = {"conductor_block_id": "block:old", "session_id": "session:1",
                         "handover_file": os.path.join(self.bus, "handover.md"),
                         "handover_mtime": self.handover_time, "context": entry}
        self.write(core.runtime(self.bus, "previous-conductor.json"), json.dumps(self.previous))

    def lines(self, *objects):
        self.write(self.transcript, "".join(json.dumps(obj) + "\n" for obj in objects))

    @staticmethod
    def user(text, ts):
        return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}

    @staticmethod
    def final():
        return {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                 "content": [{"type": "text", "text": "ok"}]}}

    def iso(self, offset):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.handover_time + offset)) + ".000Z"


class Handover(HandoverSetup):
    def test_ready_when_idle_and_late_message_answered(self):
        self.lines(self.user("before the handover", self.iso(-50)), self.final(),
                   self.user("one more thing", self.iso(20)), self.final())
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["errors"], [])
        self.assertEqual([(m["text"], m["answered"]) for m in out["late_messages"]], [("one more thing", True)])
        self.assertIs(out["working"], False)
        self.assertTrue(out["ready_to_close"])
        code, result, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, result["old_block_id"]), (0, "block:old"))
        self.assertTrue(result["needs_takeover"])
        for term in ("late_messages", "answered", "pending_input", "decisions.md"):
            self.assertIn(term, result["takeover_note"])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(core.cmd_handover_check(self.adapter, "ah01", []), 0)
        self.assertIn("needs_takeover: true", text.getvalue())
        self.assertIn("takeover_note: " + result["takeover_note"], text.getvalue())

    def test_ready_without_any_takeover(self):
        self.lines(self.user("earlier", self.iso(-10)), self.final())
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertTrue(out["ready_to_close"])
        self.assertIs(out["needs_takeover"], False)
        self.assertEqual(out["takeover_note"], "")
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(core.cmd_handover_check(self.adapter, "ah01", []), 0)
        self.assertIn("needs_takeover: false", text.getvalue())
        self.assertNotIn("takeover_note:", text.getvalue())

    def test_blocked_by_unanswered_late_message(self):
        self.lines(self.final(), self.user("are you still there?", self.iso(30)))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(out["late_messages"][0]["answered"], False)
        self.assertTrue(out["needs_takeover"])
        self.assertIn("decisions.md", out["takeover_note"])

    def test_blocked_by_pending_input_working_and_errors(self):
        self.lines(self.final())
        self.adapter.handover = {"status": "idle", "pending_input": ["half a sentence"], "working_visible": False}
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertFalse(out["ready_to_close"])
        self.assertTrue(out["needs_takeover"])
        self.assertIn("pending_input", out["takeover_note"])
        self.adapter.handover = {"status": "working", "pending_input": [], "working_visible": True}
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertIs(out["working"], True)
        self.assertFalse(out["ready_to_close"])
        self.adapter.handover = {"status": "unknown", "pending_input": [], "error": "composer not recognised"}
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["errors"], ["composer not recognised"])
        os.unlink(self.transcript)
        self.adapter.handover = {"status": "idle", "pending_input": []}
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(len(out["errors"]), 1)

    def test_no_predecessor(self):
        os.unlink(core.runtime(self.bus, "previous-conductor.json"))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(out["errors"], ["No stored predecessor for this run"])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(core.cmd_handover_check(self.adapter, "ah01", []), 1)
        self.assertIn("ready_to_close: false", text.getvalue())

    def test_transcript_formats_of_codex_and_agy(self):
        self.write(self.transcript, "\n".join(json.dumps(obj) for obj in [
            {"type": "event_msg", "timestamp": self.iso(10), "payload": {"type": "user_message", "message": "hi"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final",
                                                  "content": [{"type": "output_text", "text": "hello"}]}},
        ]) + "\n")
        late, errors = core.transcript_messages(self.transcript, "codex", self.handover_time)
        self.assertEqual(([m["answered"] for m in late], errors), ([True], []))
        self.write(self.transcript, json.dumps({"type": "USER_INPUT", "content": "hi",
                                                "timestamp": (self.handover_time + 5) * 1000}) + "\n{broken\n")
        late, errors = core.transcript_messages(self.transcript, "agy", self.handover_time)
        self.assertEqual([m["answered"] for m in late], [False])
        self.assertEqual(len(errors), 1)

    def test_agy_second_precision_does_not_mark_ambiguous_input_as_late(self):
        second = "2026-01-01T10:00:00"
        cutoff = core.timestamp(second + ".500Z")
        self.lines(*({"type": "USER_INPUT", "timestamp": stamp, "content": label} for stamp, label in (
            (second + "Z", "same second"), (second + ".750Z", "later in the second"),
            ("2026-01-01T10:00:01Z", "next second"))))
        late, errors = core.transcript_messages(self.transcript, "agy", cutoff)
        self.assertEqual(errors, [])
        self.assertEqual([m["text"] for m in late], ["later in the second", "next second"])

    def codex_transcript(self, phase):
        self.write(self.transcript, "\n".join(json.dumps(obj) for obj in [
            {"type": "event_msg", "timestamp": self.iso(10), "payload": {"type": "user_message", "message": "hi"}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": phase,
                                                  "content": [{"type": "output_text", "text": "done"}]}},
        ]) + "\n")
        return core.transcript_messages(self.transcript, "codex", self.handover_time)

    def test_codex_final_answer_phase_closes_a_late_message(self):
        late, errors = self.codex_transcript("final_answer")  # the name in Codex's own schema
        self.assertEqual(([m["answered"] for m in late], errors), ([True], []))
        late, _ = self.codex_transcript("commentary")
        self.assertEqual([m["answered"] for m in late], [False], "an interim message is no answer")

    def test_handover_check_is_ready_after_a_codex_final_answer(self):
        entry = runs.ctx_entry("codex", "conductor", "", "block:old", "sess-old", percent=66,
                               source="codex_rollout", rollout_path=self.transcript)
        runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"), entry)
        self.write(core.runtime(self.bus, "previous-conductor.json"), json.dumps(dict(self.previous, context=entry)))
        self.codex_transcript("final_answer")
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["errors"], [])
        self.assertEqual([m["answered"] for m in out["late_messages"]], [True])
        self.assertTrue(out["ready_to_close"])

    def exchange_of(self, agent, rows, since=None):
        self.write(self.transcript, "".join(json.dumps(row) + "\n" for row in rows))
        late, errors, exchange = core.transcript_scan(self.transcript, agent, since or self.handover_time)
        self.assertEqual(errors, [])
        return late, exchange

    def test_last_exchange_of_all_three_clients(self):
        cases = {
            "claude": [
                {"type": "user", "timestamp": self.iso(10), "message": {"role": "user", "content": [
                    {"type": "text", "text": "What is next?"}]}},
                {"type": "assistant", "message": {"role": "assistant", "stop_reason": "tool_use", "content": [
                    {"type": "text", "text": "interim"}, {"type": "tool_use", "name": "Bash"}]}},
                {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn", "content": [
                    {"type": "thinking", "thinking": "secret"}, {"type": "text", "text": "Ship it."}]}}],
            "codex": [
                {"type": "event_msg", "timestamp": self.iso(10), "payload": {"type": "user_message",
                                                                              "message": "What is next?"}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary",
                                                      "content": [{"type": "output_text", "text": "interim"}]}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "final_answer",
                                                      "content": [{"type": "output_text", "text": "Ship it."}]}}],
            "agy": [
                {"type": "USER_INPUT", "timestamp": self.iso(10), "content": "What is next?"},
                {"type": "PLANNER_RESPONSE", "content": "interim", "tool_calls": [{"name": "run"}]},
                {"type": "PLANNER_RESPONSE", "content": "Ship it."}],
        }
        for agent, rows in cases.items():
            with self.subTest(agent=agent):
                late, exchange = self.exchange_of(agent, rows)
                self.assertEqual(exchange, {"question": "What is next?", "answer": "Ship it.", "answered": True})
                self.assertEqual([(m["answered"], m["answer"]) for m in late], [(True, "Ship it.")])

    def test_last_exchange_without_final_answer_is_unanswered(self):
        late, exchange = self.exchange_of("claude", [self.user("Still there?", self.iso(10))])
        self.assertEqual(exchange, {"question": "Still there?", "answer": "", "answered": False})
        self.assertEqual([(m["answered"], m["answer"]) for m in late], [(False, "")])
        self.lines(self.user("Still there?", self.iso(10)))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(out["last_exchange"]["answered"], False)

    def test_last_exchange_ignores_launcher_prompts_but_not_real_questions(self):
        rows = [self.user("What is the plan?", self.iso(-50)), self.final(),
                self.user("▶ Handover übernehmen", self.iso(-40)), self.final(),
                self.user("▶ Dirigent bereitmachen", self.iso(-30)), self.final()]
        _, exchange = self.exchange_of("claude", rows)
        self.assertEqual((exchange["question"], exchange["answered"]), ("What is the plan?", True))
        for real in ("Please explain: Dirigent bereitmachen", "▶ Take over the handover now, then list workers"):
            _, exchange = self.exchange_of("claude", [self.user(real, self.iso(-30)), self.final()])
            self.assertEqual(exchange["question"], real)
        _, exchange = self.exchange_of("claude", [self.user("▶ Conductor: get ready", self.iso(-30)), self.final()])
        self.assertIsNone(exchange)
        late, exchange = self.exchange_of("claude", [])
        self.assertEqual((late, exchange), ([], None))

    def test_last_exchange_is_clipped_and_late_message_fields_stay(self):
        long_q, long_a = "q" * 1500, "a" * 5000
        late, exchange = self.exchange_of("agy", [
            {"type": "USER_INPUT", "timestamp": self.iso(10), "content": long_q},
            {"type": "PLANNER_RESPONSE", "content": long_a}])
        self.assertEqual((len(exchange["question"]), len(exchange["answer"])), (core.QUESTION_LIMIT, core.ANSWER_LIMIT))
        self.assertTrue(exchange["question"].endswith("...") and exchange["answer"].endswith("..."))
        self.assertEqual((exchange["question_truncated"], exchange["question_chars"]), (True, 1500))
        self.assertEqual((exchange["answer_truncated"], exchange["answer_chars"]), (True, 5000))
        self.assertEqual(sorted(late[0]), ["answer", "answer_chars", "answer_truncated", "answered", "line", "text",
                                           "timestamp"])
        self.assertEqual((late[0]["text"], late[0]["line"]), (long_q, 1))     # the old fields are not clipped
        self.assertEqual(len(late[0]["answer"]), core.ANSWER_LIMIT)

    def test_limits_keep_normal_answers_whole_without_marks(self):
        self.assertEqual((core.QUESTION_LIMIT, core.ANSWER_LIMIT), (1000, 4000))
        question, answer = "q" * core.QUESTION_LIMIT, "a" * core.ANSWER_LIMIT
        late, exchange = self.exchange_of("agy", [
            {"type": "USER_INPUT", "timestamp": self.iso(10), "content": question},
            {"type": "PLANNER_RESPONSE", "content": answer}])
        self.assertEqual(exchange, {"question": question, "answer": answer, "answered": True})
        self.assertEqual(sorted(late[0]), ["answer", "answered", "line", "text", "timestamp"])

    def test_a_later_short_answer_removes_the_truncation_marks(self):
        full = {}
        self.write(self.transcript, "".join(json.dumps(row) + "\n" for row in [
            {"type": "USER_INPUT", "timestamp": self.iso(10), "content": "Status?"},
            {"type": "PLANNER_RESPONSE", "content": "x" * 4785},
            {"type": "PLANNER_RESPONSE", "content": "Short."}]))
        late, _, exchange = core.transcript_scan(self.transcript, "agy", self.handover_time, full=full)
        self.assertEqual(exchange, {"question": "Status?", "answer": "Short.", "answered": True})
        self.assertEqual(sorted(late[0]), ["answer", "answered", "line", "text", "timestamp"])
        self.assertEqual(full, {"question": "Status?", "answer": "Short."})

    def long_final(self, text):
        return {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                 "content": [{"type": "text", "text": text}]}}

    def test_clipped_last_answer_is_kept_whole_in_a_redacted_answer_file(self):
        secret = "ghp_" + "a" * 36
        answer = "\n".join(["Plan line %d: keep the link https://example.org/%d" % (n, n) for n in range(120)]
                           + ["token " + secret, "-----BEGIN RSA PRIVATE KEY-----", "QUJD", "-----END RSA PRIVATE KEY-----",
                              "Last line."])
        self.assertGreater(len(answer), core.ANSWER_LIMIT)
        self.lines(self.user("What is the final plan?", self.iso(-50)), self.long_final(answer))
        out = core.handover_check(self.adapter, self.adapter.context())
        exchange = out["last_exchange"]
        self.assertEqual((exchange["answer_truncated"], exchange["answer_chars"]), (True, len(answer)))
        path = core.runtime(self.bus, core.HANDOVER_ANSWER_FILE)
        self.assertEqual(exchange["answer_file"], os.path.abspath(path))
        with open(path, encoding="utf-8") as handle:
            saved = handle.read()
        self.assertIn("What is the final plan?", saved)
        self.assertIn("Plan line 119: keep the link https://example.org/119", saved)
        self.assertIn("Last line.", saved)
        self.assertNotIn(secret, saved)
        self.assertNotIn("QUJD", saved)
        self.assertIn(core.HANDOVER_REDACTED, saved)
        self.assertIn(exchange["answer_file"], out["takeover_note"])
        self.assertIn(str(len(answer)), out["takeover_note"])
        self.assertTrue(out["ready_to_close"], "a clipped answer alone blocks nothing")
        code, result, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, result["last_exchange"]["answer_file"]), (0, exchange["answer_file"]))

    def test_handover_check_output_never_shows_a_secret_in_plain(self):
        token = "ghp_" + "c" * 36
        key_body = ["TUlJRXBRSUJBQUtDQVFFQXNlY3JldGtleWJvZHk%02d" % n for n in range(4)]
        head = "\n".join("Plan line %02d: keep this visible text" % n for n in range(60))
        self.assertGreater(len(head), 2100)
        answer = "\n".join([head, "token " + token, "-----BEGIN RSA PRIVATE KEY-----", *key_body,
                            "-----END RSA PRIVATE KEY-----", "x" * 1000, "Tail before the cut",
                            # a second key block across the 4,000-character cut: no part of it may stay
                            "-----BEGIN RSA PRIVATE KEY-----", *key_body * 20, "-----END RSA PRIVATE KEY-----",
                            "Last line."])
        self.assertGreater(answer.index("BEGIN RSA"), 2100)
        self.assertLess(answer.rindex("BEGIN RSA"), core.ANSWER_LIMIT)
        self.assertGreater(len(answer), core.ANSWER_LIMIT)
        question = "Please use " + token + " for the push\nand tell me the plan"
        self.lines(self.user(question, self.iso(10)), self.long_final(answer))
        code, result, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual(code, 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            core.cmd_handover_check(self.adapter, "ah01", [])
        exchange, late = result["last_exchange"], result["late_messages"]
        for label, shown in (("json", json.dumps(result, ensure_ascii=False)), ("text", out.getvalue())):
            with self.subTest(label):
                self.assertNotIn(token, shown)
                self.assertNotIn("TUlJRXBRSUJBQUtDQVFF", shown)
                self.assertIn("Plan line 59: keep this visible text", shown)
                self.assertIn("and tell me the plan", shown)
        self.assertEqual((exchange["answer_truncated"], exchange["answer_chars"]), (True, len(answer)))
        self.assertEqual((exchange["answer_redacted"], exchange["question_redacted"]), (True, True))
        self.assertIn("Tail before the cut", exchange["answer"])
        self.assertIn(core.HANDOVER_REDACTED, exchange["answer"])
        self.assertEqual(late[0]["text"], core.HANDOVER_REDACTED + "\nand tell me the plan")
        self.assertTrue(late[0]["text_redacted"] and late[0]["answer_redacted"])
        self.assertEqual((late[0]["answer_truncated"], late[0]["answer_chars"]), (True, len(answer)))
        with open(exchange["answer_file"], encoding="utf-8") as handle:
            saved = handle.read()
        self.assertIn("Last line.", saved)
        self.assertNotIn(token, saved)
        self.assertNotIn("TUlJRXBRSUJBQUtDQVFF", saved)

    def test_short_last_answer_writes_no_answer_file(self):
        self.lines(self.user("Short?", self.iso(-50)), self.final())
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertNotIn("answer_file", out["last_exchange"])
        self.assertEqual(out["takeover_note"], "")
        self.assertFalse(os.path.exists(core.runtime(self.bus, core.HANDOVER_ANSWER_FILE)))

    def test_clipped_answer_in_dry_run_or_read_only_run_never_breaks_the_check(self):
        answer = "b" * (core.ANSWER_LIMIT + 10)
        self.lines(self.user("Plan?", self.iso(-50)), self.long_final(answer))
        os.environ["AH01_DRY_RUN"] = "1"
        try:
            out = core.handover_check(self.adapter, self.adapter.context())
        finally:
            del os.environ["AH01_DRY_RUN"]
        self.assertNotIn("answer_file", out["last_exchange"])
        self.assertIn(self.transcript, out["takeover_note"], "without the file the note names the session file")
        self.assertFalse(os.path.exists(core.runtime(self.bus, core.HANDOVER_ANSWER_FILE)))
        failing = mock.patch.object(core, "write_atomic", side_effect=PermissionError("read-only"))
        with failing:
            out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["last_exchange"]["answer_file_error"], "read-only")
        self.assertNotIn("answer_file", out["last_exchange"])
        self.assertTrue(out["ready_to_close"])

    def handover_state(self, **fields):
        state = dict({"version": 1, "old_block_id": "block:old", "last_exchange": {
            "question": "Plan?", "answer": "77 % interim", "answered": True}, "late_messages": []}, **fields)
        path = os.path.join(self.bus, protocol.HANDOVER_STATE_FILE)
        self.write(path, json.dumps(state))
        return path, state

    def test_fresh_check_refreshes_a_stale_handover_state(self):
        path, _ = self.handover_state()
        secret = "ghp_" + "b" * 36
        self.lines(self.user("Plan?", self.iso(-50)), self.long_final("Final answer."),
                   self.user("and the token " + secret, self.iso(20)), self.long_final("Done."))
        core.handover_check(self.adapter, self.adapter.context())
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
        self.assertEqual(state["last_exchange"]["answer"], "Done.")
        self.assertEqual(state["last_exchange"]["question"], core.HANDOVER_REDACTED)
        self.assertEqual([m["answer"] for m in state["late_messages"]], ["Done."])
        self.assertNotIn(secret, json.dumps(state))
        self.assertTrue(state["secrets_redacted"])
        self.assertIn("refreshed_at", state)
        mtime = os.stat(path).st_mtime_ns
        core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(os.stat(path).st_mtime_ns, mtime, "nothing changed: no rewrite")

    def test_handover_state_of_another_block_symlink_or_dry_run_stays(self):
        self.lines(self.user("Plan?", self.iso(-50)), self.long_final("Final answer."))
        path, state = self.handover_state(old_block_id="block:other")
        core.handover_check(self.adapter, self.adapter.context())
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), state)
        path, state = self.handover_state()
        os.environ["AH01_DRY_RUN"] = "1"
        try:
            core.handover_check(self.adapter, self.adapter.context())
        finally:
            del os.environ["AH01_DRY_RUN"]
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), state)
        target = os.path.join(self.tmp, "elsewhere.json")
        self.write(target, json.dumps(state))
        os.unlink(path)
        os.symlink(target, path)
        core.handover_check(self.adapter, self.adapter.context())
        self.assertTrue(os.path.islink(path))
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), state)
        os.unlink(path)
        self.write(path, "{broken")
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["errors"], [])

    def test_handover_check_reports_last_exchange_of_an_old_answer_too(self):
        self.lines(self.user("Before the handover", self.iso(-50)), self.final())
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual((out["late_messages"], out["ready_to_close"]), ([], True))
        self.assertEqual(out["last_exchange"], {"question": "Before the handover", "answer": "ok", "answered": True})
        code, result, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual(result["last_exchange"], out["last_exchange"])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            core.cmd_handover_check(self.adapter, "ah01", [])
        self.assertIn("last_exchange: " + json.dumps(out["last_exchange"], ensure_ascii=False), text.getvalue())
        os.unlink(core.runtime(self.bus, "previous-conductor.json"))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertIsNone(out["last_exchange"])
        code, result, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertIsNone(result["last_exchange"])
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            core.cmd_handover_check(self.adapter, "ah01", [])
        self.assertNotIn("last_exchange", text.getvalue())

    @staticmethod
    def agy_answer(text, **extra):
        return dict({"type": "PLANNER_RESPONSE", "content": text}, **extra)

    @staticmethod
    def codex_answer(text, phase="final_answer"):
        return {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": phase,
                                                     "content": [{"type": "output_text", "text": text}]}}

    @staticmethod
    def claude_answer(*blocks):
        return {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                 "content": list(blocks)}}

    def codex_item(self, text, offset, item_id="item-1"):
        return {"type": "event_msg", "timestamp": self.iso(offset), "payload": {
            "type": "item_completed", "item": {"type": "UserMessage", "id": item_id,
                                               "content": [{"type": "text", "text": text}]}}}

    def test_the_latest_visible_final_answer_of_a_turn_wins(self):
        text = lambda value: {"type": "text", "text": value}      # noqa: E731
        cases = {
            "agy": (lambda q, offset: {"type": "USER_INPUT", "timestamp": self.iso(offset), "content": q},
                    lambda a: self.agy_answer(a)),
            "claude": (lambda q, offset: self.user(q, self.iso(offset)), lambda a: self.claude_answer(text(a))),
            "codex": (lambda q, offset: {"type": "event_msg", "timestamp": self.iso(offset),
                                         "payload": {"type": "user_message", "message": q}},
                      lambda a: self.codex_answer(a)),
        }
        for agent, (ask, answer) in cases.items():
            with self.subTest(agent=agent):
                late, exchange = self.exchange_of(agent, [ask("Q1", 10), answer("A1"), answer("A2")])
                self.assertEqual((late[0]["answer"], exchange["answer"]), ("A2", "A2"))
                late, exchange = self.exchange_of(agent, [ask("Q1", 10), answer("A1"), ask("Q2", 20), answer("A2")])
                self.assertEqual([(m["text"], m["answer"]) for m in late], [("Q1", "A1"), ("Q2", "A2")])
                self.assertEqual(exchange, {"question": "Q2", "answer": "A2", "answered": True})
                late, exchange = self.exchange_of(agent, [ask("Q1", 10), ask("Q2", 12), answer("A1"), answer("A2")])
                self.assertEqual([m["answer"] for m in late], ["A2", "A2"])    # both queued inputs, one turn

    def test_a_final_answer_without_visible_text_answers_nothing(self):
        thinking = {"type": "thinking", "thinking": "hidden"}
        # Claude writes the blocks of one end_turn message as separate records
        late, exchange = self.exchange_of("claude", [self.user("Q", self.iso(10)), self.claude_answer(thinking)])
        self.assertEqual(([m["answered"] for m in late], exchange["answered"]), ([False], False))
        late, exchange = self.exchange_of("claude", [self.user("Q", self.iso(10)), self.claude_answer(thinking),
                                                     self.claude_answer({"type": "text", "text": "Visible"})])
        self.assertEqual(([(m["answered"], m["answer"]) for m in late], exchange),
                         ([(True, "Visible")], {"question": "Q", "answer": "Visible", "answered": True}))
        late, exchange = self.exchange_of("agy", [{"type": "USER_INPUT", "timestamp": self.iso(10), "content": "Q"},
                                                  self.agy_answer("   \n")])
        self.assertEqual(([m["answered"] for m in late], exchange["answered"]), ([False], False))
        late, _ = self.exchange_of("codex", [self.codex_item("Q", 10), self.codex_answer(" ")])
        self.assertEqual([m["answered"] for m in late], [False])

    def codex_conductor(self):
        entry = runs.ctx_entry("codex", "conductor", "", "block:old", "sess-old", percent=66,
                               source="codex_rollout", rollout_path=self.transcript)
        runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"), entry)
        self.write(core.runtime(self.bus, "previous-conductor.json"), json.dumps(dict(self.previous, context=entry)))

    def test_codex_item_completed_user_message_is_a_late_message(self):
        context = {"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "<environment_context>auto</environment_context>"}]}}
        self.codex_conductor()
        self.lines(context, self.codex_item("Before", -50), self.codex_answer("Old answer"),
                   self.codex_item("Open question", 20), self.codex_item("Open question", 20))   # event written twice
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual(out["errors"], [])
        self.assertEqual([(m["text"], m["answered"]) for m in out["late_messages"]], [("Open question", False)])
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(out["last_exchange"], {"question": "Open question", "answer": "", "answered": False})
        self.lines(context, self.codex_item("Before", -50), self.codex_answer("Old answer"),
                   self.codex_item("Open question", 20), self.codex_answer("Interim", "commentary"),
                   self.codex_answer("The answer"))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual([(m["answered"], m["answer"]) for m in out["late_messages"]], [(True, "The answer")])
        self.assertTrue(out["ready_to_close"])
        self.assertEqual(out["last_exchange"], {"question": "Open question", "answer": "The answer",
                                                "answered": True})
        # both writing styles in one file are one input
        self.lines({"type": "event_msg", "timestamp": self.iso(20),
                    "payload": {"type": "user_message", "message": "Same"}}, self.codex_item("Same", 20))
        late, _ = core.transcript_messages(self.transcript, "codex", self.handover_time)
        self.assertEqual(len(late), 1)

    def test_agy_question_is_the_user_request_without_metadata(self):
        wrap = lambda text: ("<USER_REQUEST>\n%s\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\nThe time is now."  # noqa: E731
                             "\n</ADDITIONAL_METADATA>\n<USER_SETTINGS_CHANGE>x</USER_SETTINGS_CHANGE>" % text)
        row = lambda text, offset: {"type": "USER_INPUT", "timestamp": self.iso(offset), "content": wrap(text)}  # noqa
        late, exchange = self.exchange_of("agy", [row("▶ Dirigent bereitmachen", -50), self.agy_answer("Ready")])
        self.assertIsNone(exchange)
        late, exchange = self.exchange_of("agy", [row("▶ Dirigent bereitmachen", -50), self.agy_answer("Ready"),
                                                  row("What is next?", 10), self.agy_answer("Ship it")])
        self.assertEqual(exchange, {"question": "What is next?", "answer": "Ship it", "answered": True})
        self.assertIn("<ADDITIONAL_METADATA>", late[0]["text"])          # the raw field is untouched
        _, exchange = self.exchange_of("agy", [{"type": "USER_INPUT", "timestamp": self.iso(10),
                                                "content": "plain text without wrapper"}])
        self.assertEqual(exchange["question"], "plain text without wrapper")

    def test_answer_to_an_automatic_prompt_never_answers_an_open_question(self):
        for prompt in ("▶ Handover übernehmen", "▶ Take over the handover"):
            with self.subTest(prompt=prompt):
                late, exchange = self.exchange_of("claude", [self.user("Open question", self.iso(10)),
                                                             self.user(prompt, self.iso(12)), self.final()])
                self.assertEqual(exchange, {"question": "Open question", "answer": "", "answered": False})
                self.assertEqual([m["answered"] for m in late], [False, True])
                _, exchange = self.exchange_of("claude", [self.user("Q1", self.iso(10)), self.final(),
                                                          self.user(prompt, self.iso(12)), self.claude_answer(
                                                              {"type": "text", "text": "Taken over"})])
                self.assertEqual(exchange, {"question": "Q1", "answer": "ok", "answered": True})
                _, exchange = self.exchange_of("claude", [self.user(prompt, self.iso(12)), self.final(),
                                                          self.user("Real", self.iso(14)), self.final()])
                self.assertEqual(exchange["question"], "Real")                 # a real question ends it

    def test_open_question_stays_open_after_an_automatic_turn(self):
        self.lines(self.user("Q1", self.iso(10)), self.user("▶ Handover übernehmen", self.iso(12)), self.final(),
                   self.user("Q2", self.iso(20)), self.claude_answer({"type": "text", "text": "A2"}))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual([(m["text"], m["answered"], m["answer"]) for m in out["late_messages"]],
                         [("Q1", False, ""), ("▶ Handover übernehmen", True, "ok"), ("Q2", True, "A2")])
        self.assertFalse(out["ready_to_close"])
        self.assertEqual(out["last_exchange"], {"question": "Q2", "answer": "A2", "answered": True})

    def test_queued_questions_of_one_turn_share_the_answer(self):
        self.lines(self.user("Q1", self.iso(10)), self.user("Q2", self.iso(12)),
                   self.claude_answer({"type": "text", "text": "A2"}))
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual([(m["text"], m["answered"], m["answer"]) for m in out["late_messages"]],
                         [("Q1", True, "A2"), ("Q2", True, "A2")])
        self.assertTrue(out["ready_to_close"])
        self.assertEqual(out["last_exchange"], {"question": "Q2", "answer": "A2", "answered": True})

    def test_close_of_the_old_conductor_is_locked_until_ready(self):
        self.lines(self.final(), self.user("late and unanswered", self.iso(30)))
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["closed"], self.adapter.closed), (1, [], []))
        self.assertIn("--handover-check", out["failed"][0]["error"])
        self.assertFalse(out["failed"][0]["handover_check"]["ready_to_close"])
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old", "--force"])
        self.assertEqual((code, out["closed"], self.adapter.closed), (0, ["block:old"], ["block:old"]))

    def test_own_block_and_foreign_session_stay_protected(self):
        self.lines(self.final())
        own = FakeAdapter(self.bus, block="block:old")
        code, out, _ = self.run_json(core.cmd_close, own, "ah01", ["block:old", "--force"])
        self.assertEqual((code, own.closed), (1, []))
        foreign = FakeAdapter(self.bus, session="session:2", block="block:new")
        code, out, _ = self.run_json(core.cmd_close, foreign, "ah01", ["block:old", "--force"])
        self.assertEqual((code, foreign.closed), (1, []))

    def test_successor_records_the_predecessor(self):
        os.unlink(core.runtime(self.bus, "previous-conductor.json"))
        self.fake_bin("claude")
        runs.update_manifest(self.bus, conductor_block_id="block:new")
        with self.assertRaises(core.HostError):
            core.cmd_successor(self.adapter, "ah01", ["--agent", "claude"])  # no handover file yet
        handover = self.write(os.path.join(self.bus, "handover.md"), "# handover\n")
        code, out, _ = self.run_json(core.cmd_successor, self.adapter, "ah01", ["--agent", "claude",
                                                                               "--effort", "high"])
        self.assertEqual(code, 0)
        self.assertEqual((out["result"]["block_id"], out["result"]["old_block_id"], out["result"]["agent"]),
                         ("block:next", "block:new", "claude"))
        sent = self.adapter.successors[0]
        self.assertEqual((sent["kind"], sent["handover_file"], sent["effort"]), ("claude", handover, "high"))
        self.assertEqual(self.adapter.fresh, [True, True], "the own place is asked fresh before every succession")
        stored = core.load_state(core.runtime(self.bus, "previous-conductor.json"))
        self.assertEqual((stored["conductor_block_id"], stored["handover_file"]), ("block:new", handover))
        other = FakeAdapter(self.bus, block="block:someone-else")
        with self.assertRaises(core.HostError):
            core.cmd_successor(other, "ah01", ["--agent", "claude", "--handoff", handover])


class HandoverClose(HandoverSetup):
    """The record of the previous conductor (previous-conductor.json) ends with its block: a successful
    --close removes it, and --close, --handover-check and --watch remove it once Rex proves the block is
    gone. A Rex hiccup and a dry run keep it."""

    def record(self):
        return core.runtime(self.bus, "previous-conductor.json")

    def test_successful_close_clears_the_record(self):
        self.lines(self.final())
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["closed"], out["already_closed"]), (0, ["block:old"], []))
        self.assertFalse(os.path.exists(self.record()))

    def test_failed_close_keeps_the_record(self):
        self.lines(self.final())
        with mock.patch.object(self.adapter, "close", side_effect=core.HostError("rex down")):
            code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["closed"]), (1, []))
        self.assertTrue(os.path.exists(self.record()))

    def test_close_of_a_block_closed_by_hand_is_already_closed_and_clears_the_record(self):
        self.adapter.gone.add("block:old")
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["ok"], out["closed"], out["already_closed"], out["failed"]),
                         (0, True, [], ["block:old"], []), err)
        self.assertEqual(self.adapter.closed, [])
        self.assertFalse(os.path.exists(self.record()))

    def test_handover_check_clears_the_record_of_a_gone_block(self):
        self.adapter.gone.add("block:old")
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, out["already_closed"], out["ready_to_close"], out["working"]), (0, True, False, None))
        self.assertEqual(out["errors"][0], "The previous conductor block no longer exists: nothing left to close")
        self.assertEqual(out["errors"][1:], ["Session file not readable: " + out["errors"][1].split(": ", 1)[1]],
                         "an unread transcript stays visible: late messages could not be checked")
        self.assertFalse(out["old_block_open"])
        self.assertFalse(os.path.exists(self.record()))
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            self.assertEqual(core.cmd_handover_check(self.adapter, "ah01", []), 1, "nothing stored any more")

    def test_rex_hiccup_dry_run_and_live_block_keep_the_record(self):
        self.lines(self.final())
        self.adapter.gone.add("block:old")
        self.adapter.gone_error = core.HostError("rex server busy")
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual((out["already_closed"], out["ready_to_close"]), (False, False))
        self.assertTrue(os.path.exists(self.record()))
        self.adapter.gone_error = None
        os.environ["AH01_DRY_RUN"] = "1"
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertTrue(out["already_closed"])
        self.assertTrue(os.path.exists(self.record()), "a dry run removes nothing")
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["already_closed"]), (0, ["block:old"]))
        self.assertTrue(os.path.exists(self.record()))
        del os.environ["AH01_DRY_RUN"]
        self.adapter.gone.clear()
        self.adapter.handover = {"status": "unknown", "pending_input": [], "error": "composer not recognised"}
        out = core.handover_check(self.adapter, self.adapter.context())
        self.assertEqual((out["already_closed"], out["errors"]), (False, ["composer not recognised"]))
        self.assertTrue(os.path.exists(self.record()))
        checks = self.adapter.gone_checks
        self.adapter.handover = {"status": "idle", "pending_input": [], "working_visible": False}
        self.assertTrue(core.handover_check(self.adapter, self.adapter.context())["ready_to_close"])
        self.assertEqual(self.adapter.gone_checks, checks, "a block that answers needs no extra Rex query")

    def successor(self, **extra):
        return dict({"block_id": "block:new", "session_id": "session:1", "worker": False}, **extra)

    def test_record_of_a_newer_handover_is_never_removed_for_an_old_block(self):
        self.assertFalse(runs.clear_previous_conductor(self.bus, "block:older", self.successor()))
        self.assertTrue(os.path.exists(self.record()))
        newer = dict(self.previous, handover_mtime=self.handover_time + 50)
        self.assertFalse(runs.clear_previous_conductor(self.bus, "block:old", self.successor(), expected=newer),
                         "a record that is not the handover the decision was made on stays")
        self.assertTrue(os.path.exists(self.record()))
        self.assertTrue(runs.clear_previous_conductor(self.bus, "block:old", self.successor(),
                                                      expected=self.previous))
        self.assertFalse(runs.clear_previous_conductor(self.bus, "block:old", self.successor()))

    def test_cleanup_and_a_concurrent_new_handover_never_lose_the_new_record(self):
        # Finding 1: an older cleanup has read and matched block:old when the current conductor writes the
        # next handover (cmd_successor, team). The writer waits for the run lock, the cleanup removes only
        # the old record, the new one stays.
        self.fake_bin("claude")
        runs.update_manifest(self.bus, conductor_block_id="block:new")
        self.write(os.path.join(self.bus, "handover.md"), "# handover\n")
        matched, go_on, result = threading.Event(), threading.Event(), {}
        real_read = runs.read_previous_conductor

        def read_then_pause(bus_dir):
            record = real_read(bus_dir)
            matched.set()
            go_on.wait(10)
            return record

        def cleanup():
            result["cleared"] = runs.clear_previous_conductor(self.bus, "block:old", self.successor(),
                                                              expected=self.previous)

        def successor():
            result["successor"] = core.cmd_successor(self.adapter, "ah01", ["--agent", "claude"])

        out = io.StringIO()
        with mock.patch.object(runs, "read_previous_conductor", side_effect=read_then_pause), \
                contextlib.redirect_stdout(out):
            first = threading.Thread(target=cleanup)
            first.start()
            self.assertTrue(matched.wait(10))
            second = threading.Thread(target=successor)
            second.start()
            second.join(0.4)
            self.assertTrue(second.is_alive(), "the writer waits for the run lock of the cleanup")
            self.assertTrue(os.path.exists(self.record()))
            go_on.set()
            first.join(10)
            second.join(10)
        self.assertEqual((result["cleared"], result["successor"]), (True, 0))
        stored = core.load_state(self.record())
        self.assertEqual(stored["conductor_block_id"], "block:new", "the newer handover survives")
        # The same race the other way round: the writer holds the lock first, the cleanup then sees the
        # newer record and leaves it alone.
        self.assertFalse(runs.clear_previous_conductor(self.bus, "block:old", self.successor()))
        self.assertEqual(core.load_state(self.record())["conductor_block_id"], "block:new")

    def test_without_the_run_lock_nothing_is_removed(self):
        self.adapter.gone.add("block:old")
        with mock.patch.object(runs, "PREVIOUS_LOCK_TIMEOUT_S", 0.1), runs.locked_run(self.bus) as locked:
            self.assertTrue(locked)
            started = time.monotonic()
            self.assertFalse(runs.clear_previous_conductor(self.bus, "block:old", self.successor()))
            self.assertLess(time.monotonic() - started, 2.0, "a short timeout, no endless wait")
            code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
            self.assertEqual((code, out["already_closed"]), (0, True))
            self.assertTrue(os.path.exists(self.record()))
        self.assertTrue(runs.clear_previous_conductor(self.bus, "block:old", self.successor()))

    def test_only_the_successor_may_clear_a_team_record(self):
        manifest = runs.read_manifest(self.bus)
        for caller, reason in ((self.successor(worker=True), "worker"),
                               (self.successor(block_id="block:old"), "own block"),
                               (self.successor(block_id=None), "own block"),
                               (self.successor(session_id="session:2"), "other session"),
                               (self.successor(session_id=None), "other session")):
            self.assertEqual(runs.previous_conductor_denial(self.previous, manifest, caller), reason)
            self.assertFalse(runs.clear_previous_conductor(self.bus, "block:old", caller))
            self.assertTrue(os.path.exists(self.record()))
        self.assertIsNone(runs.previous_conductor_denial(self.previous, manifest, self.successor()))
        self.adapter.gone.add("block:old")
        for adapter, env in ((FakeAdapter(self.bus, session="session:2", block="block:x"), {}),
                             (FakeAdapter(self.bus, block="block:x"), {"AH01_WORKER": "builder"})):
            adapter.gone.add("block:old")
            with mock.patch.dict(os.environ, env):
                code, out, _ = self.run_json(core.cmd_handover_check, adapter, "ah01", ["--json"])
            self.assertEqual((code, out["already_closed"]), (0, True))
            self.assertTrue(os.path.exists(self.record()))

    def late_case(self, answered):
        self.lines(self.user("before", self.iso(-50)), self.final(), self.user("also fix the footer", self.iso(20)),
                   *([self.final()] if answered else []))
        self.adapter.gone.add("block:old")

    def test_handover_check_of_a_block_closed_by_hand_keeps_the_late_messages(self):
        # Finding 2: the window is gone, the late user instruction is not.
        for answered in (False, True):
            with self.subTest(answered=answered):
                self.write(self.record(), json.dumps(self.previous))
                self.late_case(answered)
                out = core.handover_check(self.adapter, self.adapter.context())
                self.assertEqual((out["already_closed"], out["ready_to_close"], out["needs_takeover"]),
                                 (True, False, True))
                self.assertEqual([(m["text"], m["answered"]) for m in out["late_messages"]],
                                 [("also fix the footer", answered)])
                self.assertEqual(out["last_exchange"]["question"], "also fix the footer")
                for term in ("already closed", "late_messages", "decisions.md"):
                    self.assertIn(term, out["takeover_note"])
                self.assertTrue(os.path.exists(self.record()), "the check alone removes nothing")
                code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
                self.assertEqual((code, out["already_closed"], out["needs_takeover"]), (0, True, True))
                self.assertEqual(out["late_messages"][0]["text"], "also fix the footer")
                self.assertFalse(os.path.exists(self.record()), "delivered: now the record goes")

    def test_close_of_a_block_closed_by_hand_with_late_messages_keeps_them_for_the_successor(self):
        for answered in (False, True):
            with self.subTest(answered=answered):
                self.write(self.record(), json.dumps(self.previous))
                self.late_case(answered)
                code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
                self.assertEqual((code, out["already_closed"], out["closed"], out["failed"]),
                                 (0, ["block:old"], [], []), err)
                takeover, = out["handover_takeover"]
                self.assertEqual(takeover["late_messages"][0]["text"], "also fix the footer")
                self.assertIn("ah01 --handover-check --json", takeover["hint"])
                self.assertEqual(self.adapter.closed, [])
                stored = core.load_state(self.record())
                self.assertTrue(stored["closed_at"], "marked closed, still there for --handover-check")
                self.assertIsNone(runs.open_previous_conductor(self.bus, "block:new", "session:1"),
                                  "nothing reminds of the closed window any more")
                code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
                self.assertEqual((code, out["late_messages"][0]["text"]), (0, "also fix the footer"))
                self.assertFalse(os.path.exists(self.record()))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_team_successor_without_the_run_lock_stops_before_anything_changes(self):
        # Rest finding 1: the run lock cannot be opened (no read right on the run directory, the runtime
        # directory stays writable). The team writer must neither swap the record unlocked nor start a
        # successor: --successor ends with HostError.
        if os.geteuid() == 0:
            self.skipTest("root ignores directory rights")
        self.fake_bin("claude")
        runs.update_manifest(self.bus, conductor_block_id="block:new")
        self.write(os.path.join(self.bus, "handover.md"), "# handover\n")
        before = self.read_record()
        state = os.path.join(self.bus, protocol.HANDOVER_STATE_FILE)
        mode = os.stat(self.bus).st_mode
        os.chmod(self.bus, 0o300)
        try:
            with runs.locked_run(self.bus) as locked:
                self.assertFalse(locked, "the run lock cannot be opened")
            with self.assertRaises(core.HostError) as caught, contextlib.redirect_stdout(io.StringIO()):
                core.cmd_successor(self.adapter, "ah01", ["--agent", "claude"])
        finally:
            os.chmod(self.bus, mode)
        self.assertIn("run lock", str(caught.exception))
        self.assertEqual(self.adapter.successors, [], "no successor started")
        self.assertEqual(self.read_record(), before, "the record stays untouched")
        self.assertFalse(os.path.exists(state), "no handover state written")
        with mock.patch.object(runs, "locked_run", side_effect=lambda *a, **k: contextlib.nullcontext(False)):
            self.assertFalse(runs.write_previous_conductor(self.bus, {"conductor_block_id": "block:new"}))
        self.assertEqual(self.read_record(), before)
        self.assertTrue(runs.write_previous_conductor(self.bus, dict(self.previous)), "with the lock it writes")

    def read_record(self):
        with open(self.record(), encoding="utf-8") as handle:
            return handle.read()

    def unreadable(self):
        """The stored transcript cannot be read for a while (no read right)."""
        if os.geteuid() == 0:
            self.skipTest("root ignores file rights")
        os.chmod(self.transcript, 0)
        self.addCleanup(lambda: os.path.exists(self.transcript) and os.chmod(self.transcript, 0o600))

    def readable(self):
        os.chmod(self.transcript, 0o600)

    def two_late_messages(self):
        self.lines(self.user("before", self.iso(-50)), self.final(), self.user("also fix the footer", self.iso(20)),
                   self.final(), self.user("and the header", self.iso(40)))
        self.adapter.gone.add("block:old")

    def assert_delivered_then_cleared(self):
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, out["already_closed"], out["needs_takeover"], out["transcript_unread"]),
                         (0, True, True, False))
        self.assertEqual([(m["text"], m["answered"]) for m in out["late_messages"]],
                         [("also fix the footer", True), ("and the header", False)])
        self.assertEqual(out["last_exchange"], {"question": "and the header", "answer": "", "answered": False})
        self.assertFalse(out["ready_to_close"], "never a close trigger for a closed window")
        self.assertFalse(os.path.exists(self.record()), "delivered completely: now the record goes")

    def assert_kept_marked(self, out, code):
        self.assertEqual((code, out["already_closed"], out["transcript_unread"], out["ready_to_close"]),
                         (1, True, True, False))
        self.assertTrue(any(e.startswith("Session file not readable") for e in out["errors"]), out["errors"])
        self.assertIn("--handover-check again later", out["takeover_note"])
        stored = core.load_state(self.record())
        self.assertEqual(stored["conductor_block_id"], "block:old", "a read error never removes the record")
        self.assertTrue(stored["closed_at"], "marked closed: nothing reminds of the window")
        self.assertIsNone(runs.open_previous_conductor(self.bus, "block:new", "session:1"))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_first_direct_check_with_an_unreadable_transcript_keeps_the_record(self):
        # Rest finding 2, direct first call: --handover-check while the transcript is unreadable.
        self.two_late_messages()
        self.unreadable()
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assert_kept_marked(out, code)
        self.assertEqual((out["late_messages"], out["needs_takeover"]), ([], False))
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assert_kept_marked(out, code)   # still unreadable: still kept, closed_at stays
        self.readable()
        self.assert_delivered_then_cleared()

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_close_with_an_unreadable_transcript_keeps_the_record(self):
        self.two_late_messages()
        self.unreadable()
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])
        self.assertEqual((code, out["already_closed"], out["closed"], out["failed"]), (0, ["block:old"], [], []), err)
        takeover, = out["handover_takeover"]
        self.assertEqual(takeover["late_messages"], [])
        self.assertIn("ah01 --handover-check --json", takeover["hint"])
        self.assertIn("--handover-check again later", takeover["takeover_note"])
        self.assertEqual(self.adapter.closed, [])
        self.assertTrue(core.load_state(self.record())["closed_at"])
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assert_kept_marked(out, code)
        self.readable()
        self.assert_delivered_then_cleared()

    def test_invalid_lines_another_session_and_a_vanished_reported_file_keep_the_record(self):
        # An incomplete scan (invalid line), a block that now belongs to another session and a stored file
        # that vanished after late messages were already reported (closed_at) are no proof that nothing
        # waits: the record stays.
        self.adapter.gone.add("block:old")
        self.write(self.transcript, "{broken\n")
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, out["transcript_unread"]), (1, True))
        self.assertTrue(os.path.exists(self.record()))
        runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"),
                       dict(self.previous["context"], session_id="sess-other"))
        self.lines(self.final())
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, out["transcript_unread"]), (1, True))
        self.assertTrue(os.path.exists(self.record()))
        runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"), self.previous["context"])
        os.unlink(self.transcript)
        code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, out["transcript_unread"]), (1, True), "reported before: the file may come back")
        self.assertTrue(core.load_state(self.record())["closed_at"])

    def test_old_record_without_transcript_or_handover_time_is_still_cleared(self):
        # The old case without a stored transcript stays as before: nothing to deliver, the record goes.
        for record in (dict(self.previous, context={}), {k: v for k, v in self.previous.items()
                                                         if k != "handover_mtime"}):
            with self.subTest(keys=sorted(record)):
                runs.write_ctx(self.bus, runs.ctx_key("conductor", "", "block:old"),
                               dict(self.previous["context"], transcript_path=None)
                               if not record.get("context") else self.previous["context"])
                self.write(self.record(), json.dumps(record))
                self.adapter.gone.add("block:old")
                code, out, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
                self.assertEqual((code, out["already_closed"], out["transcript_unread"]), (0, True, False))
                self.assertIn("Session file or handover time is missing", out["errors"])
                self.assertFalse(os.path.exists(self.record()))

    def test_own_block_is_never_taken_for_gone(self):
        own = FakeAdapter(self.bus, block="block:old")
        own.gone.add("block:old")
        self.assertFalse(core.predecessor_gone(own, own.context(), "block:old"))
        self.assertFalse(core.predecessor_gone(object(), self.adapter.context(), "block:old"))


class HandoverWatch(HandoverSetup):
    """--watch keeps an eye on the old conductor block of a handover, with or without running workers."""

    def setUp(self):
        super().setUp()
        os.environ["AH01_WATCH_INTERVAL"] = "0.05"
        self.lines(self.final())
        self.calls = 0

    def turns_idle_after(self, polls):
        """handover_state answers working for the first `polls` queries, then idle."""
        def state(ctx, block_id):
            self.calls += 1
            if block_id in self.adapter.gone:
                raise core.HostError("block not found")
            status = "working" if self.calls <= polls else "idle"
            return {"status": status, "pending_input": [], "working_visible": status == "working"}
        self.adapter.handover_state = state

    def watch(self, timeout="3"):
        return self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", timeout])

    def handover_triggers(self, out):
        return [trig for trig in out["triggers"] if trig["type"] == "handover_ready_to_close"]

    def test_case_a_working_predecessor_wakes_the_watch_once_it_is_ready(self):
        self.adapter.workers = [worker("builder")]           # a worker keeps working, as in the real case
        self.turns_idle_after(1)
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"]), (0, "event"))
        self.assertGreaterEqual(self.calls, 2, "working in the first poll, ready in a later one")
        trig, = self.handover_triggers(out)
        self.assertEqual((trig["block_id"], trig["name"]), ("block:old", "previous-conductor"))
        self.assertIn("`ah01 --close block:old`", trig["detail"])
        self.assertTrue(out["hint"].startswith("The previous conductor block block:old is ready to close"))
        self.assertIn("`ah01 --close block:old`", out["hint"])
        self.assertIn("ah01 --watch", out["hint"])
        self.assertEqual(out["old_conductor_open"], "block:old")
        saved = core.load_state(core.runtime(self.bus, ".watch-state.json"))
        self.assertEqual(saved["reported_handover_close"], "block:old")
        # The next watch does not wake again for the same block (no loop), but still names it.
        code, out, _ = self.watch("0.3")
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
        self.assertEqual(out["old_conductor_open"], "block:old")
        self.assertIn("`ah01 --close block:old`", out["hint"])
        # Closed: the record is gone, the watch is as before.
        self.assertEqual(self.run_json(core.cmd_close, self.adapter, "ah01", ["block:old"])[0], 0)
        code, out, _ = self.watch("0.2")
        self.assertEqual(code, 124)
        self.assertNotIn("old_conductor_open", out)
        self.assertNotIn("--close", out["hint"])

    def test_case_a_without_workers_the_watch_waits_for_the_predecessor(self):
        self.adapter.workers = []
        self.turns_idle_after(2)
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"]), (0, "event"))
        self.assertEqual(len(self.handover_triggers(out)), 1)
        self.assertNotIn("running workers", out["hint"])
        self.assertIn("`ah01 --close block:old`", out["hint"])
        code, out, _ = self.watch("0.3")
        self.assertEqual((code, out["outcome"]), (124, "timeout"), "still open: it waits instead of no_workers")
        self.assertEqual(out["old_conductor_open"], "block:old")
        self.adapter.gone.add("block:old")                 # now closed by hand
        code, out, _ = self.watch("0.3")
        self.assertEqual((code, out["outcome"]), (2, "no_workers"))
        self.assertFalse(os.path.exists(core.runtime(self.bus, "previous-conductor.json")))

    def test_wake_up_after_a_long_final_answer_asks_for_one_more_check_first(self):
        # Review finding 3: working with an interim answer first, the long final answer arrives only with the
        # switch to idle. The wake-up must not send the successor straight to --close.
        interim = {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                    "content": [{"type": "text", "text": "77 % interim"}]}}
        answer = "\n".join("Final plan line %03d with details" % n for n in range(150))
        self.assertGreater(len(answer), core.ANSWER_LIMIT)
        final = {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn",
                                                  "content": [{"type": "text", "text": answer}]}}
        self.lines(self.user("What is the final plan?", self.iso(-50)), interim)
        self.adapter.workers = []

        def state(ctx, block_id):
            self.calls += 1
            if self.calls == 2:
                self.lines(self.user("What is the final plan?", self.iso(-50)), interim, final)
            status = "working" if self.calls < 2 else "idle"
            return {"status": status, "pending_input": [], "working_visible": status == "working"}
        self.adapter.handover_state = state
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"]), (0, "event"))
        trig, = self.handover_triggers(out)
        path = os.path.abspath(core.runtime(self.bus, core.HANDOVER_ANSWER_FILE))
        self.assertEqual((trig["answer_truncated"], trig["answer_file"]), (True, path))
        self.assertIn(path, trig["takeover_note"])
        self.assertIn(str(len(answer)), trig["takeover_note"])
        for text in (trig["detail"], out["hint"]):
            self.assertIn("`ah01 --handover-check --json` once more", text)
            self.assertIn(path, text)
            self.assertIn("`ah01 --close block:old`", text)
            self.assertLess(text.index("--handover-check --json"), text.index("--close block:old"))
        self.assertIn("answer_truncated: true read answer_file first", out["hint"])
        self.assertIn("takeover_note", out["hint"])
        with open(path, encoding="utf-8") as handle:
            self.assertIn("Final plan line 149 with details", handle.read())
        code, check, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, check["last_exchange"]["answer_file"]), (0, path))

    def test_wake_up_hint_for_a_cut_answer_without_file_points_to_takeover_note(self):
        hint = core.handover_watch_hint("ah01", "block:old", True, {"answer_truncated": True})
        self.assertIn("takeover_note names its source", hint)
        hint = core.handover_watch_hint("ah01", "block:old", True)
        self.assertNotIn("The last answer is cut", hint)
        self.assertIn("`ah01 --handover-check --json` once more", hint)

    def test_same_poll_as_a_finished_worker_keeps_the_close_hint_first(self):
        self.adapter.workers = [worker("builder", status="done")]
        code, out, _ = self.watch()
        self.assertEqual(code, 0)
        self.assertEqual({trig["type"] for trig in out["triggers"]}, {"status", "handover_ready_to_close"})
        self.assertTrue(out["hint"].startswith("The previous conductor block block:old is ready to close"))
        self.assertIn("Read result-<name>.md", out["hint"])

    def test_case_b_closed_by_hand_is_cleared_silently(self):
        self.adapter.workers = [worker("builder")]
        self.adapter.gone.add("block:old")
        code, out, _ = self.watch("0.2")
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
        self.assertNotIn("old_conductor_open", out)
        self.assertFalse(os.path.exists(core.runtime(self.bus, "previous-conductor.json")))
        self.assertEqual(self.adapter.gone_checks, 1, "a cleared record is not looked at again")

    def test_rex_hiccup_keeps_the_record_and_never_fires(self):
        # Display note: with the state query and the block list both failing, the block is neither proven
        # open nor closed: no old_conductor_open, no trigger, no cleanup, but the watch keeps looking.
        for workers in ([worker("builder")], []):
            with self.subTest(workers=bool(workers)):
                self.adapter.workers = workers
                self.adapter.gone.add("block:old")
                self.adapter.gone_error = core.HostError("busy")
                checks = self.adapter.gone_checks
                code, out, _ = self.watch("0.4")
                self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
                self.assertNotIn("old_conductor_open", out)
                self.assertIn("block:old is unclear", out["hint"])
                self.assertNotIn("is still open", out["hint"])
                self.assertGreater(self.adapter.gone_checks - checks, 1, "looked at again, not given up")
                self.assertTrue(os.path.exists(core.runtime(self.bus, "previous-conductor.json")))

    def test_closed_by_hand_with_late_messages_wakes_once_and_keeps_them(self):
        # Finding 2 in --watch: no close trigger, but one wake-up that names --handover-check; the record
        # stays (closed_at) until --handover-check has delivered the late messages.
        record = core.runtime(self.bus, "previous-conductor.json")
        for answered, workers in ((False, []), (True, [worker("builder")])):
            with self.subTest(answered=answered, workers=bool(workers)):
                self.write(record, json.dumps(self.previous))
                core.save_state(core.runtime(self.bus, ".watch-state.json"), {})
                self.lines(self.final(), self.user("use the blue logo", self.iso(30)),
                           *([self.final()] if answered else []))
                self.adapter.workers = workers
                self.adapter.gone.add("block:old")
                code, out, _ = self.watch()
                self.assertEqual((code, out["outcome"]), (0, "event"))
                self.assertEqual([trig["type"] for trig in out["triggers"]], ["handover_late_messages"])
                self.assertEqual(self.handover_triggers(out), [], "no close trigger for a closed window")
                self.assertIn("ah01 --handover-check --json", out["triggers"][0]["detail"])
                self.assertTrue(out["hint"].startswith("The previous conductor block block:old is already closed"))
                self.assertNotIn("old_conductor_open", out)
                self.assertTrue(core.load_state(record)["closed_at"])
                code, out, _ = self.watch("0.2")
                self.assertEqual(out["triggers"], [], "reported once")
                self.assertEqual(code, 124 if workers else 2)
                code, check, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
                self.assertEqual((code, check["needs_takeover"]), (0, True))
                self.assertEqual([(m["text"], m["answered"]) for m in check["late_messages"]],
                                 [("use the blue logo", answered)])
                self.assertFalse(os.path.exists(record))
                self.adapter.gone.clear()

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_a_read_error_after_the_late_wake_up_keeps_the_record_until_delivery(self):
        # Rest finding 2: watch reports handover_late_messages and marks closed_at; the direct check then
        # cannot read the transcript for a moment. The record stays, the read error is visible; once the file
        # is readable again the next check delivers both late messages and only then clears the record.
        if os.geteuid() == 0:
            self.skipTest("root ignores file rights")
        record = core.runtime(self.bus, "previous-conductor.json")
        self.lines(self.final(), self.user("use the blue logo", self.iso(20)), self.final(),
                   self.user("and a bigger font", self.iso(40)))
        self.adapter.workers = [worker("builder")]
        self.adapter.gone.add("block:old")
        code, out, _ = self.watch()
        self.assertEqual([trig["type"] for trig in out["triggers"]], ["handover_late_messages"])
        self.assertTrue(core.load_state(record)["closed_at"])
        os.chmod(self.transcript, 0)
        try:
            code, check, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
            self.assertEqual((code, check["transcript_unread"], check["late_messages"]), (1, True, []))
            self.assertTrue(any(e.startswith("Session file not readable") for e in check["errors"]))
            self.assertTrue(os.path.exists(record), "a read error never removes the record")
            code, out, _ = self.watch("0.2")
            self.assertEqual((code, out["triggers"]), (124, []), "no new wake-up, no close trigger")
        finally:
            os.chmod(self.transcript, 0o600)
        code, check, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, check["needs_takeover"], check["transcript_unread"], check["ready_to_close"]),
                         (0, True, False, False))
        self.assertEqual([(m["text"], m["answered"]) for m in check["late_messages"]],
                         [("use the blue logo", True), ("and a bigger font", False)])
        self.assertEqual(check["last_exchange"]["question"], "and a bigger font")
        self.assertFalse(os.path.exists(record))

    @unittest.skipIf(sys.platform == "win32", "requires POSIX read permissions")
    def test_a_read_error_in_the_watch_marks_but_never_wakes(self):
        # The watch itself meets the read error first: the record is marked closed (no reminder of the
        # window), but neither a misleading handover_late_messages nor a close trigger fires.
        if os.geteuid() == 0:
            self.skipTest("root ignores file rights")
        record = core.runtime(self.bus, "previous-conductor.json")
        self.lines(self.final(), self.user("use the blue logo", self.iso(20)))
        self.adapter.workers = [worker("builder")]
        self.adapter.gone.add("block:old")
        os.chmod(self.transcript, 0)
        try:
            code, out, _ = self.watch("0.3")
            self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
            self.assertNotIn("old_conductor_open", out)
            self.assertTrue(core.load_state(record)["closed_at"], "kept and marked closed")
        finally:
            os.chmod(self.transcript, 0o600)
        code, check, _ = self.run_json(core.cmd_handover_check, self.adapter, "ah01", ["--json"])
        self.assertEqual((code, check["needs_takeover"], [m["text"] for m in check["late_messages"]]),
                         (0, True, ["use the blue logo"]))
        self.assertFalse(os.path.exists(record))

    def test_a_worker_never_looks_at_the_predecessor(self):
        os.environ["AH01_WORKER"] = "builder"
        self.adapter.workers = [worker("builder")]
        with mock.patch.object(core, "handover_check", side_effect=AssertionError("checked")):
            code, out, _ = self.watch("0.2")
        self.assertEqual(code, 124)
        self.assertNotIn("old_conductor_open", out)


class SuccessorSettings(CoreCase):
    def setUp(self):
        super().setUp()
        self.configure('default_conductor = "agy"\n')
        _, self.bus = self.make_run(model="fable", effort="high")
        self.adapter = FakeAdapter(self.bus)
        os.environ["AH01_DRY_RUN"] = "1"

    def successor(self, *args):
        code, _, _ = self.run_json(core.cmd_successor, self.adapter, "ah01", list(args))
        self.assertEqual(code, 0)
        sent = self.adapter.successors[-1]
        return sent["kind"], sent["model"], sent["effort"]

    def test_environment_agent_owns_its_settings(self):
        os.environ.update(AH01_AGENT=" CODEX ", AH01_MODEL=" local ", AH01_EFFORT=" LOW ")
        self.assertEqual(self.successor(), ("codex", "local", "low"))
        del os.environ["AH01_MODEL"]
        os.environ["AH01_EFFORT"] = "invalid"
        self.assertEqual(self.successor(), ("codex", None, None))

    def test_matching_manifest_fills_missing_settings_independently(self):
        os.environ.update(AH01_AGENT="claude", AH01_MODEL="sonnet")
        self.assertEqual(self.successor("--kind=claude"), ("claude", "sonnet", "high"))
        del os.environ["AH01_MODEL"]
        os.environ["AH01_EFFORT"] = "low"
        self.assertEqual(self.successor(), ("claude", "fable", "low"))
        self.assertEqual(self.successor("--model", "opus", "--effort", "medium"), ("claude", "opus", "medium"))

    def test_manifest_agent_ignores_orphaned_environment_settings(self):
        os.environ.update(AH01_MODEL="orphan", AH01_EFFORT="low")
        self.assertEqual(self.successor(), ("claude", "fable", "high"))
        os.environ["AH01_AGENT"] = "unknown"
        runs.update_manifest(self.bus, agent=" CLAUDE ", model=" fable ", effort=" HIGH ")
        self.assertEqual(self.successor(), ("claude", "fable", "high"))

    def test_old_or_corrupt_manifest(self):
        manifest = runs.read_manifest(self.bus)
        del manifest["model"], manifest["effort"]
        runs.write_manifest(self.bus, manifest)
        self.assertEqual(self.successor(), ("claude", None, None))
        runs.update_manifest(self.bus, model=12, effort="unknown")
        self.assertEqual(self.successor(), ("claude", None, None))
        runs.update_manifest(self.bus, model="  ", effort=["bad"])
        self.assertEqual(self.successor(), ("claude", None, None))

    def test_configured_default_when_no_source_identifies_the_conductor(self):
        os.environ.update(AH01_MODEL="orphan", AH01_EFFORT="high")
        runs.write_manifest(self.bus, {})
        self.assertEqual(self.successor(), ("agy", None, None))

    def test_switch_uses_only_explicit_settings(self):
        os.environ.update(AH01_AGENT="claude", AH01_MODEL="fable", AH01_EFFORT="high")
        self.assertEqual(self.successor("--agy"), ("agy", None, None))
        self.assertEqual(self.successor("--agent", "agy", "--model", "new-model"), ("agy", "new-model", None))
        self.assertEqual(self.successor("--codex", "--model", "new-model", "--effort", "low"),
                         ("codex", "new-model", "low"))


class ConductorModelLock(CoreCase):
    """The model of a conductor never slips unseen: a successor takes over what its predecessor really ran
    (its transcript), a fresh conductor without --model gets [conductor_models], a worker never does."""

    def setUp(self):
        super().setUp()
        self.configure('default_conductor = "agy"\n')
        # The incident: a conductor started normally, with neither AH01_MODEL nor a model in the run.
        _, self.bus = self.make_run(agent="agy", model=None, effort=None)
        self.adapter = FakeAdapter(self.bus)
        os.environ["AH01_DRY_RUN"] = "1"
        self.transcript = os.path.join(self.tmp, "brain", "conv", "transcript.jsonl")

    def bind(self, agent, path, block="block:conductor", **extra):
        """The context entry the hook writes for the conductor's block (a dry run writes none itself)."""
        key = "rollout_path" if agent == "codex" else "transcript_path"
        entry = runs.ctx_entry(agent, "conductor", "", block, "s1", **{key: path}, **extra)
        runs.write_atomic(runs.ctx_path(self.bus, runs.ctx_key("conductor", "", block)), json.dumps(entry))

    def lines(self, path, *objs, tail=""):
        self.write(path, "".join(json.dumps(obj) + "\n" for obj in objs) + tail)
        return path

    @staticmethod
    def agy_step(model, tokens=1000):
        return {"type": "PLANNER_RESPONSE", "model": model, "input_tokens": tokens, "content": "ok"}

    def successor(self, *args):
        code, out, err = self.run_json(core.cmd_successor, self.adapter, "ah01", list(args))
        self.assertEqual(code, 0, err)
        sent = self.adapter.successors[-1]
        self.assertEqual((out["result"]["model"], out["result"]["effort"]), (sent["model"], sent["effort"]))
        self.sources = (out["result"]["model_source"], out["result"]["effort_source"])
        return sent["kind"], sent["model"], sent["effort"]

    def test_incident_successor_reads_the_agy_model_from_the_transcript(self):
        self.assertEqual(self.successor(), ("agy", None, None), "nothing known: the client's own default")
        self.bind("agy", self.lines(self.transcript, {"type": "USER_INPUT", "content": "go"},
                                    self.agy_step("gemini-4-neon-xhigh"), {"type": "GENERIC", "content": "x"}))
        before = sorted(os.listdir(self.bus))
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon-xhigh", None))
        self.assertEqual(self.sources, ("transcript", None))
        self.assertEqual(sorted(os.listdir(self.bus)), before, "the dry run only reads")
        self.assertFalse(os.path.exists(core.runtime(self.bus, "previous-conductor.json")))
        # The successor's own start then passes it on explicitly.
        argv = core.build_agent_argv("agy", "go", model="gemini-4-neon-xhigh")
        self.assertEqual(argv[1:3], ["--model", "gemini-4-neon-xhigh"])

    def test_manual_switch_during_the_session_is_what_is_kept(self):
        os.environ.update(AH01_AGENT="agy", AH01_MODEL="gemini-helium", AH01_EFFORT="medium")
        runs.update_manifest(self.bus, model="gemini-helium", effort="medium")
        self.bind("agy", self.lines(self.transcript, self.agy_step("gemini-helium-medium"),
                                    self.agy_step("gemini-helium-medium"), {"type": "USER_INPUT", "content": "/model"},
                                    self.agy_step("gemini-4-neon-xhigh"), tail='{"type": "PLANNER_RESP'))
        # The full name carries the level: no stale AH01_EFFORT or manifest effort is put on top of it.
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon-xhigh", None))
        self.assertEqual(self.sources, ("transcript", None))
        # agy keeps the same steps in transcript_full.jsonl: a transcript.jsonl without a model reads it.
        full = os.path.join(os.path.dirname(self.transcript), "transcript_full.jsonl")
        self.lines(full, self.agy_step("gemini-4-neon-high"))
        self.lines(self.transcript, {"type": "USER_INPUT", "content": "go"})
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon-high", None))
        # An explicit --effort is applied to the full name: the level of the name follows it.
        self.assertEqual(self.successor("--effort", "high"), ("agy", "gemini-4-neon-high", "high"))
        self.assertEqual(core.build_agent_argv("agy", "go", model="gemini-4-neon-xhigh", effort="high")[1:5],
                         ["--model", "gemini-4-neon-high", "--effort", "high"])
        # An explicit --model always wins over the transcript. The effort of AH01_EFFORT and of the run
        # belonged to the Helium start, not to the model the predecessor ran last: it is not carried on.
        self.assertEqual(self.successor("--model", "gemini-4-carbon"), ("agy", "gemini-4-carbon", None))
        self.assertEqual(self.sources, ("option", None))

    def test_only_a_model_agy_offers_is_handed_over(self):
        # The orchestrator delegates steps to a helper (gemini-flash-worker-agy) that no one can select, and
        # the transcript names variants (-tiered-) of the selectable models.
        self.bind("agy", self.lines(self.transcript, self.agy_step("gemini-4-neon-xhigh"),
                                    self.agy_step("gemini-pro-orchestrator-neon"),
                                    self.agy_step("gemini-flash-worker-agy")))
        # Without the model cache of the run the known families and standalone models count: the
        # orchestrator is one, never the older gemini-4-neon-xhigh behind it.
        self.assertEqual(self.successor(), ("agy", "gemini-pro-orchestrator-neon", None))
        self.assertEqual(self.sources, ("transcript", None))
        runs.write_atomic(runs.runtime_path(self.bus, "models-cache.json"), json.dumps(
            {"fetched_at": time.time(), "models": [{"slug": slug} for slug in (
                "gemini-4-neon-xhigh", "gemini-4-hydrogen-high", "gemini-pro-orchestrator-neon")]}))
        self.assertEqual(self.successor(), ("agy", "gemini-pro-orchestrator-neon", None))
        self.lines(self.transcript, self.agy_step("gemini-4-neon-xhigh"), self.agy_step("gemini-4-hydrogen-tiered-high"))
        self.assertEqual(self.successor(), ("agy", "gemini-4-hydrogen-high", None))
        self.assertEqual(core.agy_selectable("gemini-4-hydrogen-tiered-high"), "gemini-4-hydrogen-high")
        for name in ("gemini-flash-worker-agy", "gemini-3.8-flash-tiered", "", None):
            self.assertIsNone(core.agy_selectable(name), name)

    def test_without_the_model_cache_the_orchestrators_count_and_nothing_older_is_handed_over(self):
        # The case of the review: without models-cache.json the orchestrators were dropped and the search
        # went back to the older gemini-4-neon-high, reported as the model that ran last.
        orchestrated = (self.agy_step("gemini-4-neon-high"), self.agy_step("gemini-pro-orchestrator-neon"),
                        self.agy_step("gemini-flash-worker-agy"))
        catalog = runs.runtime_path(self.bus, "models-cache.json")
        for cached in (False, True):
            with self.subTest(cached=cached):
                if cached:
                    runs.write_atomic(catalog, json.dumps({"fetched_at": time.time(), "models": [
                        {"slug": slug} for slug in ("gemini-4-neon-high", "gemini-pro-orchestrator-neon",
                                                    "gemini-pro-orchestrator")]}))
                path = self.lines(self.transcript, *orchestrated)
                self.bind("agy", path)
                self.assertEqual(core.transcript_model_state(path, "agy", core.agy_cached_models(self.bus)),
                                 ("gemini-pro-orchestrator-neon", None))
                self.assertEqual(self.successor(), ("agy", "gemini-pro-orchestrator-neon", None))
                entry = runs.read_ctx(self.bus, runs.ctx_key("conductor", "", "block:conductor"))
                self.assertEqual(core.session_model_state(entry, "agy", self.bus)[0], "gemini-pro-orchestrator-neon")
                self.lines(self.transcript, self.agy_step("gemini-4-neon-high"), self.agy_step("gemini-pro-orchestrator"))
                self.assertEqual(self.successor(), ("agy", "gemini-pro-orchestrator", None))
                # An unknown model that is no helper is the end of the search: never the older one behind
                # it. A successor passes no unknown name; the comparison of the hook sees it as it is.
                path = self.lines(self.transcript, self.agy_step("gemini-4-neon-high"), self.agy_step("gemini-5-argon-high"),
                                  self.agy_step("gemini-flash-worker-agy"))
                models = core.agy_cached_models(self.bus)
                self.assertEqual(core.transcript_model_state(path, "agy", models), (None, None))
                self.assertEqual(core.transcript_model_state(path, "agy", models, strict=False),
                                 ("gemini-5-argon-high", None))
                kind, model, _ = self.successor()
                self.assertNotEqual(model, "gemini-4-neon-high")
                self.assertNotEqual(self.sources[0], "transcript")
                # The same steps in transcript_full.jsonl are not read past it either.
                self.lines(os.path.join(os.path.dirname(self.transcript), "transcript_full.jsonl"),
                           self.agy_step("gemini-4-neon-high"))
                self.assertEqual(core.transcript_model_state(path, "agy", models), (None, None))
                os.unlink(os.path.join(os.path.dirname(self.transcript), "transcript_full.jsonl"))
        self.assertTrue(core.agy_helper("gemini-flash-worker-agy"))
        for name in ("gemini-pro-orchestrator-neon", "gemini-4-neon-xhigh", "gemini-5-argon-high", None):
            self.assertFalse(core.agy_helper(name), name)
        self.assertEqual(core.agy_selectable("gemini-pro-orchestrator"), "gemini-pro-orchestrator")

    def test_missing_broken_or_foreign_transcript_falls_back(self):
        os.environ.update(AH01_AGENT="agy", AH01_MODEL="gemini-4-neon", AH01_EFFORT="xhigh")
        for path in (os.path.join(self.tmp, "missing.jsonl"),
                     self.lines(self.transcript, tail="not json\n{\"type\": \"PLANNER_RESPONSE\", \"model\": 5}\n"),
                     self.tmp):
            with self.subTest(path=path):
                self.bind("agy", path)
                self.assertEqual(self.successor(), ("agy", "gemini-4-neon", "xhigh"))
                self.assertEqual(self.sources, ("environment", "environment"))
        # An entry of another client or of another block is not this conductor's transcript.
        self.lines(self.transcript, self.agy_step("gemini-helium-medium"))
        self.bind("claude", self.transcript)
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon", "xhigh"))
        self.bind("agy", self.transcript, block="block:other")
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon", "xhigh"))

    def test_claude_transcript_model_and_effort(self):
        runs.update_manifest(self.bus, agent="claude", model="fable", effort="high")
        os.environ["AH01_AGENT"] = "claude"
        path = os.path.join(self.tmp, "claude.jsonl")
        assistant = {"type": "assistant", "effort": "xhigh",
                     "message": {"role": "assistant", "model": "claude-opus-5-5", "content": []}}
        self.bind("claude", self.lines(
            path, assistant, {"type": "user", "message": {"role": "user", "content": "go"}},
            {"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "model": "claude-haiku-5-5"}},
            {"type": "assistant", "message": {"role": "assistant", "model": "<synthetic>"}}))
        self.assertEqual(self.successor(), ("claude", "claude-opus-5-5", "xhigh"))
        self.assertEqual(self.sources, ("transcript", "transcript"))
        # Without an effort in the transcript, the effort of the run belonged to another model (fable).
        del assistant["effort"]
        self.lines(path, assistant)
        self.assertEqual(self.successor(), ("claude", "claude-opus-5-5", None))
        # ... and is taken where the run names the same model (opus is an alias of it).
        runs.update_manifest(self.bus, model="opus")
        self.assertEqual(self.successor(), ("claude", "claude-opus-5-5", "high"))
        self.assertEqual(self.sources, ("transcript", "manifest"))

    def test_codex_rollout_model_and_effort(self):
        runs.update_manifest(self.bus, agent="codex", model="gpt-old", effort="low")
        os.environ.update(AH01_AGENT="codex", AH01_MODEL="gpt-old", AH01_EFFORT="low")
        path = os.path.join(self.tmp, "rollout.jsonl")
        self.bind("codex", self.lines(
            path, {"type": "turn_context", "payload": {"model": "gpt-old", "effort": "low"}},
            {"type": "turn_context", "payload": {"model": "gpt-6.3-astra", "effort": "XHIGH"}},
            {"type": "event_msg", "payload": {"type": "token_count", "model": "ignored"}}))
        self.assertEqual(self.successor(), ("codex", "gpt-6.3-astra", "xhigh"))
        self.lines(path, {"type": "turn_context", "payload": {"model": "gpt-6.3-astra", "reasoning_effort": "high"}})
        self.assertEqual(self.successor(), ("codex", "gpt-6.3-astra", "high"))
        self.lines(path, {"type": "turn_context", "payload": {"model": "gpt-6.3-astra", "effort": "none"}})
        self.assertEqual(self.successor(), ("codex", "gpt-6.3-astra", None),
                         "the effort of AH01_EFFORT and the run belonged to gpt-old")

    def test_config_fills_in_and_a_client_switch_takes_the_config_of_the_target(self):
        self.configure('default_conductor = "agy"\n[conductor_models]\nagy = "gemini-4-neon-xhigh"\n'
                       'claude = "opus"\n[conductor_efforts]\nagy = "high"\nclaude = "max"\n')
        self.assertEqual(self.successor(), ("agy", "gemini-4-neon-xhigh", None))
        self.assertEqual(self.sources, ("config", None), "a full agy name takes no configured effort")
        os.environ.update(AH01_AGENT="claude", AH01_MODEL="fable", AH01_EFFORT="low")
        self.assertEqual(self.successor("--agy"), ("agy", "gemini-4-neon-xhigh", None))
        self.assertEqual(self.sources, ("config", None))
        self.assertEqual(self.successor("--agy", "--model", "gemini-4-neon"), ("agy", "gemini-4-neon", "high"))
        os.environ.update(AH01_AGENT="agy")
        os.environ.pop("AH01_MODEL"), os.environ.pop("AH01_EFFORT")
        self.assertEqual(self.successor("--claude"), ("claude", "opus", "max"))
        self.assertEqual(self.sources, ("config", "config"))
        # The transcript of the predecessor beats the configuration.
        self.bind("agy", self.lines(self.transcript, self.agy_step("gemini-helium-medium")))
        self.assertEqual(self.successor(), ("agy", "gemini-helium-medium", None))


class ConductorModelStart(CoreCase):
    def setUp(self):
        super().setUp()
        os.environ["AH01_DRY_RUN"] = "1"
        self.project = os.path.join(self.tmp, "work", "demo-project")
        os.makedirs(os.path.join(self.project, ".git"))
        os.chdir(self.project)
        self.adapter = FakeAdapter()
        self.configure('[conductor_models]\nagy = "gemini-4-neon-xhigh"\nclaude = "opus"\ncodex = "gpt-6.3-astra"\n'
                       '[conductor_efforts]\nclaude = "xhigh"\ncodex = "high"\nagy = "low"\n')

    def plan(self, *argv):
        kind, opts = core.parse_start(list(argv), "ah01")
        with mock.patch.dict(os.environ):
            os.environ.pop("BUS_DIR", None)
            code, out, err = self.run_json(core.start, self.adapter, "ah01", opts)
        self.assertEqual(code, 0, err)
        return out

    def test_fresh_conductors_get_the_configured_model(self):
        for args, model, effort, flags in (
                (["--agy"], "gemini-4-neon-xhigh", None, ["--model", "gemini-4-neon-xhigh"]),
                (["--claude"], "opus", "xhigh", ["--model", "opus", "--effort", "xhigh"]),
                (["--codex"], "gpt-6.3-astra", "high", ["--no-daemon", "-m", "gpt-6.3-astra"]),
                (["--solo", "--agy", "go"], "gemini-4-neon-xhigh", None, ["--model", "gemini-4-neon-xhigh"])):
            with self.subTest(args=args):
                out = self.plan(*args)
                self.assertEqual((out["model"], out["effort"]), (model, effort))
                self.assertEqual(out["agent_argv"][1:1 + len(flags)], flags)

    def test_explicit_options_win(self):
        out = self.plan("--agy", "--model", "gemini-4-carbon")
        self.assertEqual((out["model"], out["effort"]), ("gemini-4-carbon", "low"))
        self.assertEqual(out["agent_argv"][1:5], ["--model", "gemini-4-carbon-low", "--effort", "low"])
        out = self.plan("--claude", "--model", "sonnet", "--effort", "medium")
        self.assertEqual((out["model"], out["effort"]), ("sonnet", "medium"))
        out = self.plan("--agy", "--effort", "high")
        self.assertEqual(out["agent_argv"][1:5], ["--model", "gemini-4-neon-high", "--effort", "high"])

    def test_workers_never_get_the_conductor_model(self):
        bus = os.path.join(self.tmp, "bus")
        for kind in ("agy", "claude", "codex"):
            with self.subTest(kind=kind):
                out = self.plan("--worker", "scout", "--kind", kind, "--bus", bus, "--", "▶ go")
                self.assertEqual((out["worker_mode"], out["model"], out["effort"]), (True, None, None))
                self.assertNotIn("--model", out["agent_argv"])
                self.assertNotIn("-m", out["agent_argv"])

    def test_without_configuration_nothing_changes(self):
        self.configure("")
        out = self.plan("--agy")
        self.assertEqual((out["model"], out["effort"]), (None, None))
        self.assertNotIn("--model", out["agent_argv"])


class Close(CoreCase):
    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        core.registry_update(self.bus, lambda reg: reg.update({
            "block:builder": {"name": "builder"}, "block:gone": {"name": "gone"}}))
        self.adapter = FakeAdapter(self.bus, [worker("builder"), worker("stranger")])

    def test_closes_a_registered_worker_and_cleans_the_registry(self):
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder", "gone"])
        self.assertEqual(code, 0)
        self.assertEqual(out, {"ok": True, "closed": ["block:builder"], "already_closed": ["block:gone"],
                               "failed": []})
        self.assertEqual(core.registry_load(self.bus), {})

    def test_a_close_counts_as_work_in_the_run_and_a_refused_one_does_not(self):
        activity = runs.runtime_path(self.bus, runs.ACTIVITY_FILE)
        self.run_json(core.cmd_close, self.adapter, "ah01", ["stranger"])
        self.assertFalse(os.path.exists(activity))
        self.run_json(core.cmd_close, self.adapter, "ah01", ["builder"])
        self.assertTrue(os.path.exists(activity))

    def test_refuses_blocks_that_do_not_belong_to_the_run(self):
        code, out, err = self.run_json(core.cmd_close, self.adapter, "ah01", ["stranger", "nobody"])
        self.assertEqual((code, self.adapter.closed), (1, []))
        self.assertEqual(len(out["failed"]), 2)
        self.assertIn("--close stranger", err)

    def test_task_file_makes_a_block_part_of_the_run(self):
        self.write(os.path.join(self.bus, "task-stranger.md"), "# task\n")
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["stranger"])
        self.assertEqual((code, out["closed"]), (0, ["block:stranger"]))

    def test_protection_reason_and_dry_run(self):
        self.adapter.protected["block:builder"] = "the block carries a board or conductor label"
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder"])
        self.assertEqual((code, self.adapter.closed), (1, []))
        self.assertEqual(out["failed"][0]["block_id"], "block:builder")
        self.adapter.protected.clear()
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, _ = self.run_json(core.cmd_close, self.adapter, "ah01", ["builder"])
        self.assertEqual((code, self.adapter.closed), (1, []))
        self.assertIn("block:builder", core.registry_load(self.bus))


class Spawn(CoreCase):
    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus)

    def test_dry_run_writes_nothing(self):
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01",
                                     ["scout", "--kind", "codex", "--effort", "ultra", "--prompt", "▶ look"])
        self.assertEqual(code, 0)
        info = out["result"]["worker"]
        self.assertEqual((info["name"], info["agent"], info["dry_run"], info["block_id"]),
                         ("scout", "codex", True, None))
        self.assertEqual(core.registry_load(self.bus), {})
        self.assertFalse(os.path.exists(os.path.join(self.bus, ".runtime")))
        sent = self.adapter.spawned[0]
        self.assertEqual((sent["name"], sent["kind"], sent["prompt"], sent["dry"]),
                         ("scout", "codex", "▶ look", True))

    def test_real_spawn_registers_the_worker(self):
        self.fake_bin("claude")
        code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01",
                                     ["builder", "--claude", "--model=opus", "--prompt", "▶ build"])
        self.assertEqual(code, 0)
        entry = core.registry_load(self.bus)["block:new"]
        self.assertEqual((entry["name"], entry["agent"], entry["model"], entry["window_id"]),
                         ("builder", "claude", "opus", "window:1"))
        self.assertIn("last_prompt_at", entry)

    def test_adopted_block_is_registered_only_with_its_record_in_this_run(self):
        self.fake_bin("claude")
        self.adapter.spawn = lambda ctx, **kwargs: {"block_id": "block:found", "adopted": True, "prompt_sent": False}
        with self.assertRaises(core.HostError) as caught:
            core.cmd_spawn(self.adapter, "ah01", ["builder", "--claude", "--prompt", "▶ build"])
        self.assertIn("block:found", str(caught.exception))
        self.assertIn("no record in this run's registry", str(caught.exception))
        self.assertEqual(core.registry_load(self.bus), {}, "an unconfirmed block id never becomes a worker")
        # With the record its own launcher left (only a PID), the same block is registered.
        core.registry_update(self.bus, lambda reg: reg.update({"block:found": {"pid": 4711}}))
        code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01", ["builder", "--claude"])
        self.assertEqual(code, 0)
        entry = core.registry_load(self.bus)["block:found"]
        self.assertEqual((entry["name"], entry["agent"], entry["pid"]), ("builder", "claude", 4711))
        self.assertTrue(out["result"]["worker"]["adopted"])

    def test_refusals(self):
        self.configure('enabled_agents = ["claude"]\n')
        for argv in (["board", "--kind", "claude"], ["ah01", "--kind", "claude"], ["--kind", "claude"],
                     ["scout", "--kind", "gpt"], ["scout", "--bogus"]):
            with self.assertRaises(core.UsageError, msg=argv):
                core.cmd_spawn(self.adapter, "ah01", argv)
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_spawn(self.adapter, "ah01", ["scout", "--kind", "codex"])
        self.assertIn(self.config_file, str(caught.exception))
        with self.assertRaises(core.HostError) as caught:
            core.cmd_spawn(self.adapter, "ah01", ["scout", "--kind", "claude"])
        self.assertIn("ah01 --doctor", str(caught.exception))
        self.assertEqual(self.adapter.spawned, [], "nothing is split when the CLI is missing")
        with self.assertRaises(core.HostError):
            core.cmd_spawn(FakeAdapter(None), "ah01", ["scout", "--kind", "claude"])

    def test_a_number_is_no_name_for_a_new_worker(self):
        self.fake_bin("claude")
        previous = i18n.language()
        self.addCleanup(i18n.set_language, previous)
        for dry in ("", "1"):
            os.environ["AH01_DRY_RUN"] = dry
            for name in ("1", "2", "007", "42", " 3 ", "1.", "1-2", "#4", "\u0663", "\uff12"):
                with self.subTest(name=name, dry=dry), self.assertRaises(core.UsageError) as caught:
                    core.cmd_spawn(self.adapter, "ah01", [name, "--claude", "--prompt", "▶ build"])
                self.assertEqual(caught.exception.code, 2)
                self.assertIn(repr(name), str(caught.exception))
                self.assertIn("audit-web", str(caught.exception))
        i18n.set_language("de")
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_spawn(self.adapter, "ah01", ["1", "--claude"])
        self.assertIn("ist nur eine Nummer", str(caught.exception))
        self.assertIn("audit-web", str(caught.exception))
        self.assertEqual((self.adapter.spawned, core.registry_load(self.bus)), ([], {}))

    def test_a_name_with_digits_in_it_is_fine(self):
        os.environ["AH01_DRY_RUN"] = "1"
        names = ["audit-web", "fix-v2", "review-r2", "step1-check", "2fa-login", "prüfung-1"]
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(self.run_json(core.cmd_spawn, self.adapter, "ah01", [name, "--claude"])[0], 0)
        self.assertEqual([sent["name"] for sent in self.adapter.spawned], names)

    def test_registry_notes_the_worker_folder_and_worktree_options_need_worktree(self):
        self.fake_bin("claude")
        folder = os.path.join(self.tmp, "project")
        os.makedirs(folder)
        code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01", ["builder", "--claude", "--cwd", folder])
        self.assertEqual(code, 0)
        self.assertEqual(core.registry_load(self.bus)["block:new"]["cwd"], folder)
        self.assertNotIn("worktree", out["result"]["worker"])
        for extra in (["--base", "HEAD"], ["--branch", "topic"], ["--base=main"]):
            with self.assertRaises(core.UsageError, msg=extra):
                core.cmd_spawn(self.adapter, "ah01", ["scout", "--claude", *extra])
        self.assertEqual(len(self.adapter.spawned), 1)

    def spawned_cwd(self, *argv):
        """Spawns a claude worker and returns the folder the host was asked to start it in."""
        self.fake_bin("claude")
        self.adapter.spawned.clear()
        code, _, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01", ["builder", "--claude", *argv])
        self.assertEqual(code, 0)
        return self.adapter.spawned[0]["cwd"]

    def test_implicit_home_start_moves_the_worker_into_the_work_dir(self):
        work = runs.work_dir(self.bus)
        os.chdir(self.home)
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertEqual(self.spawned_cwd(), work, "the dry run shows the planned folder")
        self.assertFalse(os.path.exists(work), "a dry run creates nothing")
        del os.environ["AH01_DRY_RUN"]
        self.assertEqual(self.spawned_cwd(), work)
        self.assertTrue(os.path.isdir(work))
        if sys.platform != "win32":
            self.assertEqual(os.stat(work).st_mode & 0o777, 0o700)
        # Home reached through a symlink is still home.
        link = os.path.join(self.tmp, "home-link")
        os.symlink(self.home, link)
        os.chdir(link)
        self.assertEqual(self.spawned_cwd(), work)

    def test_explicit_cwd_and_project_folders_stay_as_they_are(self):
        os.chdir(self.home)
        self.assertEqual(self.spawned_cwd("--cwd", self.home), self.home, "an explicit --cwd home is respected")
        self.assertEqual(self.spawned_cwd("-c", self.home), self.home)
        project = os.path.join(self.home, "Projects", "foo")
        sub = os.path.join(project, "src")
        os.makedirs(sub)
        self.assertEqual(self.spawned_cwd("--cwd", project), project)
        for folder in (project, sub, self.tmp):
            os.chdir(folder)
            self.assertEqual(os.path.realpath(self.spawned_cwd()), os.path.realpath(folder), folder)
        self.assertFalse(os.path.exists(runs.work_dir(self.bus)), "no work folder for a start outside home")

    def test_unusable_work_dir_falls_back_to_home_without_crashing(self):
        os.chdir(self.home)
        home = os.path.realpath(self.home)
        root = os.path.join(self.tmp, "work-root")
        os.environ["AH01_WORK_ROOT"] = root
        work = runs.work_dir(self.bus)
        # The work folder is a regular file, in a dry run and in a real one.
        self.write(work, "not a folder\n")
        os.environ["AH01_DRY_RUN"] = "1"
        self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
        del os.environ["AH01_DRY_RUN"]
        self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
        # The work root is a regular file.
        os.environ["AH01_WORK_ROOT"] = work
        self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
        os.environ["AH01_WORK_ROOT"] = root
        os.unlink(work)
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            # The work root cannot be written to, and an existing work folder cannot be entered.
            os.chmod(root, 0o500)
            try:
                self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
                self.assertFalse(os.path.exists(work))
            finally:
                os.chmod(root, 0o700)
            # An existing work folder of this user with the wrong mode is made private (0700) and used.
            os.makedirs(work)
            os.chmod(work, 0o600)
            try:
                self.assertEqual(self.spawned_cwd(), work)
                if sys.platform != "win32":
                    self.assertEqual(stat.S_IMODE(os.stat(work).st_mode), 0o700)
            finally:
                os.chmod(work, 0o700)
        self.assertEqual(self.spawned_cwd(), work, "a usable folder is taken again")

    def test_dry_run_shows_the_fallback_the_real_start_would_take(self):
        os.chdir(self.home)
        home = os.path.realpath(self.home)
        os.environ["AH01_DRY_RUN"] = "1"
        root = os.path.join(self.tmp, "work-root")
        os.environ["AH01_WORK_ROOT"] = root
        work = runs.work_dir(self.bus)
        self.assertEqual(self.spawned_cwd(), work, "a creatable folder is planned")
        self.assertFalse(os.path.exists(root), "and nothing is created")
        # The work root is a regular file: the folder below it can never be created.
        self.write(root, "not a folder\n")
        self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
        os.unlink(root)
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            # The nearest existing ancestor cannot be written to.
            os.makedirs(root, mode=0o500)
            try:
                self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
            finally:
                os.chmod(root, 0o700)
            self.assertEqual(self.spawned_cwd(), work)
            # The folder exists with a wrong mode: the real start makes it private (0700), the dry run
            # plans the same folder and changes nothing.
            os.makedirs(work, mode=0o600)
            try:
                self.assertEqual(self.spawned_cwd(), work)
                if sys.platform != "win32":
                    self.assertEqual(stat.S_IMODE(os.stat(work).st_mode), 0o600)
            finally:
                os.chmod(work, 0o700)
        self.assertEqual(self.spawned_cwd(), work)

    def test_symlink_on_the_way_to_the_work_dir_is_refused_in_dry_run_and_real_start(self):
        # The parent of the run folder is a symlink into another folder: neither start may create or
        # choose the run folder behind it (the same check as the worktree creation).
        os.chdir(self.home)
        home = os.path.realpath(self.home)
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        root = os.path.join(self.tmp, "linked-root")
        os.symlink(elsewhere, root)
        os.environ["AH01_WORK_ROOT"] = root
        for dry in (True, False):
            with self.subTest(dry=dry):
                if dry:
                    os.environ["AH01_DRY_RUN"] = "1"
                else:
                    os.environ.pop("AH01_DRY_RUN", None)
                self.assertEqual(os.path.realpath(self.spawned_cwd()), home)
                self.assertEqual(core.implicit_worker_cwd(self.home, self.bus), self.home)
                self.assertEqual(os.listdir(elsewhere), [], "nothing is created behind the symlink")

    def test_relative_work_root_gives_spawn_and_worker_the_same_folder(self):
        # The case of the review: AH01_WORK_ROOT=work, spawn from home, the worker starts in its folder.
        os.environ["AH01_WORK_ROOT"] = "work"
        os.chdir(self.home)
        cwd = self.spawned_cwd()
        self.assertEqual(cwd, os.path.join(self.home, "work", os.path.basename(self.bus)))
        self.assertTrue(os.path.isdir(cwd))
        os.chdir(cwd)
        self.configure('[quota]\nfetch_claude_usage = false\n')
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build\n")
        kind, opts = core.parse_start(["--worker", "builder", "--kind", "claude", "--bus", self.bus, "--", "▶ go"],
                                      "ah01")
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            self.assertEqual(self.run_json(core.start, self.adapter, "ah01", opts)[0], 0)
        self.assertEqual(os.environ["WORK_DIR"], cwd)
        self.assertEqual(os.listdir(cwd), [], "no nested work/<run> inside the work folder")

    def test_start_updates_the_agent_once_right_before_it_starts(self):
        from ah01 import updater
        self.configure('[quota]\nfetch_claude_usage = false\n')
        self.fake_bin("claude")
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build\n")
        order = []

        def execv(*args, **kwargs):
            order.append(("execv",))
            raise SystemExit(0)

        kind, opts = core.parse_start(["--worker", "builder", "--kind", "claude", "--bus", self.bus, "--", "▶ go"],
                                      "ah01")
        with mock.patch.object(updater, "maybe_auto_update",
                               side_effect=lambda kind, cfg=None, env=None: order.append(("update", kind, cfg))) as auto, \
                mock.patch(LAUNCH, side_effect=execv):
            self.assertEqual(self.run_json(core.start, self.adapter, "ah01", opts)[0], 0)
            self.assertEqual(auto.call_count, 1)
        self.assertEqual([step[0] for step in order], ["update", "execv"])
        self.assertEqual(order[0][1], "claude")
        self.assertIsInstance(order[0][2], config.Config)
        # A dry run never updates.
        os.environ["AH01_DRY_RUN"] = "1"
        with mock.patch.object(updater, "maybe_auto_update") as auto:
            self.assertEqual(self.run_json(core.start, self.adapter, "ah01", opts)[0], 0)
            auto.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "automatic updates require the POSIX process table")
    def test_a_failing_update_never_stops_the_start(self):
        from ah01 import updater
        self.configure('[quota]\nfetch_claude_usage = false\n[updates]\nauto_update = true\n')
        self.fake_bin("claude")
        self.write(os.path.join(self.bus, "task-builder.md"), "# Build\n")
        kind, opts = core.parse_start(["--worker", "builder", "--kind", "claude", "--bus", self.bus, "--", "▶ go"],
                                      "ah01")
        with mock.patch.object(updater, "_auto_update", side_effect=OSError("disk full")), \
                mock.patch(LAUNCH, side_effect=SystemExit(0)) as execv:
            code, _, err = self.run_json(core.start, self.adapter, "ah01", opts)
        self.assertEqual(code, 0)
        execv.assert_called_once()
        self.assertIn("update of claude skipped (OSError: disk full)", err)

    def test_list_reports_context_and_query_errors(self):
        self.adapter.workers = [worker("builder", status="idle")]
        code, out, _ = self.run_json(core.cmd_list, self.adapter)
        self.assertEqual(code, 0)
        agent = out["result"]["agents"][0]
        self.assertEqual((agent["name"], agent["context_status"], agent["context_percent"]),
                         ("builder", "unknown", None))
        self.assertEqual((out["result"]["window_id"], out["result"]["bus_dir"]), ("window:1", self.bus))
        core.registry_update(self.bus, lambda reg: reg.update({"block:builder": {"name": "builder",
                                                                                  "agent": "claude"}}))
        self.adapter.list_workers = mock.Mock(side_effect=core.HostError("rex is down"))
        code, out, err = self.run_json(core.cmd_list, self.adapter)
        self.assertEqual(code, 1)
        self.assertEqual(out["result"]["agents"][0]["agent_status"], "error")
        self.assertIn("rex is down", err)


    def moved(self):
        """The run of the window of today, and an adapter whose context still names the old window and
        its run until the first look at the window corrects it (RexHost.relocate after a tab move)."""
        _, today = self.make_run("today")
        adapter = FakeAdapter(self.bus, [worker("builder", status="idle")], window="window:before")
        adapter.on_list = lambda ctx: ctx.update(session_id="session:today", window_id="window:today",
                                                 bus_dir=today)
        return adapter, today

    def test_list_names_window_and_run_the_workers_were_read_from(self):
        # The case of the recheck: --list copied window id and bus before the query that corrects them.
        adapter, today = self.moved()
        core.registry_update(today, lambda reg: reg.update({"block:builder": {"name": "builder", "model": "opus"}}))
        entry = runs.ctx_entry("claude", "worker", "builder", "block:builder", "sess-1", percent=41,
                               source="claude_statusline")
        self.assertTrue(runs.write_ctx(today, runs.ctx_key("worker", "builder", "block:builder"), entry))
        code, out, _ = self.run_json(core.cmd_list, adapter)
        self.assertEqual(code, 0)
        self.assertEqual((out["result"]["window_id"], out["result"]["bus_dir"]), ("window:today", today))
        self.assertEqual(out["result"]["agents"][0]["context_percent"], 41.0,
                         "the context level is read from the run of today as well")
        # A query that fails before it could correct anything reports the place as it was known.
        adapter.list_workers = mock.Mock(side_effect=core.HostError("rex is down"))
        code, out, _ = self.run_json(core.cmd_list, adapter)
        self.assertEqual((code, out["result"]["window_id"], out["result"]["bus_dir"]), (1, "window:before", self.bus))

    def test_close_reads_the_registry_of_the_run_the_workers_were_read_from(self):
        adapter, today = self.moved()
        core.registry_update(self.bus, lambda reg: reg.update({"block:old": {"name": "builder"}}))
        core.registry_update(today, lambda reg: reg.update({"block:builder": {"name": "builder"}}))
        code, out, _ = self.run_json(core.cmd_close, adapter, "ah01", ["builder"])
        self.assertEqual((code, out["closed"]), (0, ["block:builder"]))
        self.assertEqual(core.registry_load(today), {}, "the registry of the run of today is cleaned")
        self.assertEqual(core.registry_load(self.bus), {"block:old": {"name": "builder"}}, "the old run is left alone")

    def test_verbs_that_need_the_run_before_any_query_ask_for_their_place_fresh(self):
        # No query follows in these that could correct a place that is out of date: they ask Rex first.
        self.fake_bin("claude")
        os.environ["AH01_DRY_RUN"] = "1"
        adapter = FakeAdapter(self.bus)
        self.run_json(core.cmd_spawn, adapter, "ah01", ["scout", "--kind", "claude"])
        self.assertEqual(adapter.fresh, [True])
        adapter = FakeAdapter(self.bus)
        self.run_json(core.cmd_handover_check, adapter, "ah01", ["--json"])
        self.assertEqual(adapter.fresh, [True])
        adapter = FakeAdapter(self.bus)
        self.run_json(core.cmd_archive, adapter, "ah01", [])
        self.assertEqual(adapter.fresh, [True])


class SoloHandover(CoreCase):
    def setUp(self):
        super().setUp()
        for kind in ("codex", "agy", "claude"):
            self.fake_bin(kind)
        self.configure('default_conductor = "claude"\n[board]\nauto_open = false\n'
                       '[quota]\nfetch_claude_usage = false\n')
        _, self.bus = self.make_run(mode="solo", conductor_pid=os.getpid(), agent="codex",
                                    model="custom", effort="high", memory_disabled=True)
        self.old = FakeAdapter(self.bus)
        self.next = FakeAdapter(self.bus, block="block:next")
        self.previous = core.runtime(self.bus, "previous-conductor.json")
        self.handover = self.write(os.path.join(self.bus, "handover.md"), "Focus")
        self.decisions = os.path.join(self.bus, "decisions.md")
        self.transcript = os.path.join(self.tmp, "rollout.jsonl")
        self.user("Switch to a team")
        entry = runs.ctx_entry("codex", "solo", "", "block:conductor", "s1", rollout_path=self.transcript)
        runs.write_ctx(self.bus, runs.ctx_key("solo", "", "block:conductor"), entry)
        os.environ.update(AH01_SOLO="1", AH01_AGENT="codex", AH01_MODEL="custom", AH01_EFFORT="high")

    def user(self, message, late=False, answered=False):
        lines = [dict(type="event_msg", timestamp=time.time() + (20 if late else -20),
                      payload=dict(type="user_message", message=message))]
        if answered:
            lines.append(dict(type="response_item", payload=dict(type="message", role="assistant",
                                                                 phase="final_answer", content="Yes")))
        self.write(self.transcript, "".join(json.dumps(line) + "\n" for line in lines))

    def invoke(self, adapter, *args):
        return self.run_json(core.main, list(args), "ah01", adapter)

    def launch(self, *args):
        with mock.patch(LAUNCH, side_effect=SystemExit(0)) as launch, \
                mock.patch.object(core, "hook_active", return_value=False):
            code, _, error = self.invoke(self.next, "--bus", self.bus, "--handover", self.handover, *args)
            self.assertEqual(code, 0, error)
            return json.loads(launch.call_args.args[0] if sys.platform == "win32" else launch.call_args.args[1][-1])

    def test_only_split_target_can_take_over_once(self):
        self.assertEqual(self.invoke(self.old, "--successor")[0], 0)
        sent = self.old.successors[0]
        self.assertEqual((sent["kind"], sent["model"], sent["effort"]), ("codex", "custom", "high"))
        previous = core.load_state(self.previous)
        self.assertEqual((previous["target_mode"], previous["target_block_id"]), ("solo", "block:next"))
        for adapter, args in ((self.next, []), (self.next, ["--handover", self.handover + ".other"]),
                              (self.next, ["--claude", "--handover", self.handover]),
                              (FakeAdapter(self.bus, block="block:other"), ["--handover", self.handover]),
                              (FakeAdapter(self.bus, block="block:next", session="s2"), ["--handover", self.handover])):
            self.assertEqual(self.invoke(adapter, "--solo", "--bus", self.bus, *args)[0], 2)
            self.assertEqual(runs.read_manifest(self.bus)["conductor_block_id"], "block:conductor")
        payload = self.launch("--solo", "--agent", "codex")
        self.assertIn("[HANDOVER ACTIVE]", payload["prompt"])
        self.assertNotIn("--list", payload["prompt"])
        self.assertEqual(os.environ["AH01_SOLO"], "1")
        self.assertNotIn("AH01_CONDUCTOR", os.environ)
        state = runs.read_manifest(self.bus)
        self.assertEqual((state["mode"], state["conductor_pid"], state["conductor_block_id"]),
                         ("solo", os.getpid(), "block:next"))
        self.assertEqual(self.invoke(self.next, "--solo", "--bus", self.bus, "--handover", self.handover)[0], 2)
        self.assertEqual(self.invoke(self.old, "--successor")[0], 2)

    def test_only_close_ready_predecessor_and_never_poll_workers(self):
        self.assertEqual(self.invoke(self.old, "--successor")[0], 0)
        self.launch("--solo")
        self.next.on_list = lambda ctx: self.fail("Solo queried workers")
        old = "block:conductor"
        for args in (["builder"], ["block:other"], ["block:next"], [old, "builder"], [old, "--remove-worktree"]):
            self.assertEqual(self.invoke(self.next, "--close", *args)[0], 2)
        self.next.handover.update(status="working", pending_input=["draft"])
        self.user("Late", late=True)
        code, check, _ = self.invoke(self.next, "--handover-check", "--json")
        self.assertEqual((code, check["working"], check["pending_input"]), (1, True, ["draft"]))
        self.assertEqual(self.invoke(self.next, "--close", old, "--force")[0], 1)
        self.next.handover.update(status="done", pending_input=[])
        self.assertEqual(self.invoke(self.next, "--close", old)[0], 1)
        self.assertEqual(self.next.closed, [])
        self.user("Late", late=True, answered=True)
        code, check, _ = self.invoke(self.next, "--handover-check", "--json")
        self.assertEqual((code, check["ready_to_close"], check["needs_takeover"]), (0, True, True))
        self.assertEqual(check["last_exchange"]["question"], "Late")
        self.assertTrue(check["late_messages"][0]["answered"])
        self.assertEqual(self.invoke(self.next, "--close", old)[0], 0)
        self.assertEqual(self.next.closed, [old])

    def test_foreign_checks_never_take_the_solo_record_before_the_claim(self):
        # Finding 3: after --successor and before block:next has claimed the run, no other caller may
        # remove the record, even though the old block is reported gone. The real Solo start of block:next
        # then succeeds, and only after the claim does block:next clear its predecessor closed by hand.
        self.assertEqual(self.invoke(self.old, "--successor")[0], 0)
        record = core.load_state(self.previous)
        self.assertEqual(record["target_block_id"], "block:next")
        callers = ((FakeAdapter(self.bus, block="block:x", session="s2"), {}),        # another Rex session
                   (FakeAdapter(self.bus, block="block:x"), {"AH01_WORKER": "builder"}),   # a worker
                   (FakeAdapter(self.bus, block="block:other"), {}),                   # another block, same session
                   (FakeAdapter(self.bus, block="block:next"), {}))                    # the target, not yet claimed
        for adapter, env in callers:
            adapter.gone.add("block:conductor")
            with self.subTest(block=adapter.ctx["block_id"], session=adapter.ctx["session_id"], env=env), \
                    mock.patch.dict(os.environ, env):
                code, out, err = self.invoke(adapter, "--handover-check", "--json")
                if out is not None:
                    self.assertTrue(out["already_closed"], err)
                self.assertEqual(core.load_state(self.previous), record, "the Solo record stays untouched")
        self.assertEqual(runs.read_manifest(self.bus)["conductor_block_id"], "block:conductor")
        # The owner PID is alive and a Rex check would be inconclusive: only the record lets block:next in.
        self.next.gone_error = core.HostError("rex busy")
        payload = self.launch("--solo", "--agent", "codex")
        self.assertIn("[HANDOVER ACTIVE]", payload["prompt"])
        self.assertEqual(runs.read_manifest(self.bus)["conductor_block_id"], "block:next")
        self.next.gone_error = None
        self.next.gone.add("block:conductor")
        code, out, _ = self.invoke(self.next, "--handover-check", "--json")
        self.assertEqual((code, out["already_closed"], out["needs_takeover"]), (0, True, False))
        self.assertFalse(os.path.exists(self.previous), "after the claim the successor clears it")

    def test_team_handover_keeps_run_and_uses_team_card(self):
        work = runs.work_dir(self.bus)
        files = [self.write(os.path.join(self.bus, name), "Keep " + name)
                 for name in ("decisions.md", "brief.md", "board.md", protocol.GALLERY_FILE)]
        files.append(self.write(os.path.join(work, "example"), "Keep example"))
        self.assertEqual(self.invoke(self.old, "--nachfolger", "--team")[0], 0)
        sent = self.old.successors[-1]
        self.assertEqual((sent["kind"], sent["model"], sent["effort"]), ("claude", None, None))
        self.assertEqual(runs.read_manifest(self.bus)["mode"], "solo")
        self.assertEqual(self.invoke(self.next, "--solo", "--bus", self.bus, "--handover", self.handover)[0], 2)
        payload = self.launch("--agent", "claude")
        self.assertIn("You are the conductor", payload["system_prompt"])
        self.assertIn("[HANDOVER ACTIVE]", payload["system_prompt"])
        self.assertIn("--list", payload["system_prompt"])
        state = runs.read_manifest(self.bus)
        self.assertEqual((state["mode"], state["agent"], state["model"], state["effort"],
                          state["conductor_block_id"]), ("team", "claude", None, None, "block:next"))
        self.assertEqual((os.environ["BUS_DIR"], os.environ["WORK_DIR"]), (self.bus, work))
        self.assertEqual((os.environ["AH01_CONDUCTOR"], os.environ["AH01_NO_MEMORY"]), ("1", "1"))
        for key in ("AH01_SOLO", "AH01_MODEL", "AH01_EFFORT"):
            self.assertNotIn(key, os.environ)
        for path in files:
            self.assertEqual(runs.read_regular(path, 1024), ("Keep " + os.path.basename(path)).encode())
        self.next.handover.update(status="working")
        self.assertEqual(self.invoke(self.next, "--close", "block:conductor", "--force")[0], 1)
        self.next.handover.update(status="idle")
        self.assertEqual(self.invoke(self.next, "--close", "block:conductor")[0], 0)
        for arg in ("--solo", "--team"):
            self.assertEqual(self.invoke(self.next, "--successor", arg)[0], 2)

    def test_team_guards_before_split(self):
        for text in (None, "  \n"):
            if text is not None:
                self.write(self.decisions, text)
            self.assertEqual(self.invoke(self.old, "--successor", "--team")[0], 2)
        self.write(self.decisions, "Existing notes")
        self.assertEqual(self.invoke(self.next, "--successor", "--team")[0], 2)
        for prompt in (*protocol.SOLO_START_PROMPTS.values(), *protocol.HANDOVER_PROMPTS.values()):
            self.user("[AH01 Solo | Bus: example]\nRules\n\n" + prompt)
            self.assertEqual(self.invoke(self.old, "--successor", "--team")[0], 2)
        self.assertFalse(self.old.successors or self.next.successors or os.path.exists(self.previous))
        os.unlink(self.transcript)
        self.assertEqual(self.invoke(self.old, "--successor", "--team")[0], 0)

    def test_team_preference_fallback_and_explicit_client(self):
        self.write(self.decisions, "Switch")
        os.environ["AH01_DRY_RUN"] = "1"

        def choice(*args):
            self.assertEqual(self.invoke(self.old, "--successor", "--team", *args)[0], 0)
            sent = self.old.successors[-1]
            return sent["kind"], sent["model"], sent["effort"]

        for flags in (["--codex"], ["--kind=codex"], ["--agent", "codex"]):
            self.assertEqual(choice(*flags), ("codex", "custom", "high"))
        self.assertEqual(choice("--agy"), ("agy", None, None))
        self.assertEqual(choice("--model", "new", "--effort", "low"), ("claude", "new", "low"))
        self.configure('default_conductor = "codex"\n')
        self.assertEqual(choice(), ("agy", None, None))
        self.configure('enabled_agents = ["codex", "claude"]\n')
        self.assertEqual(choice(), ("claude", None, None))
        with mock.patch.object(core.agents, "find_agent_binary", return_value=None):
            self.assertEqual(choice(), ("codex", "custom", "high"))
        self.assertFalse(os.path.exists(self.previous))

    def test_aborted_split_keeps_owner_and_previous_handover(self):
        before = runs.read_manifest(self.bus)
        saved = {"conductor_block_id": "block:older"}
        self.write(self.previous, json.dumps(saved))
        for error in (core.HostError("split"), KeyboardInterrupt()):
            def abort(ctx, **options):
                self.assertEqual(core.load_state(self.previous)["target_mode"], "solo")
                raise error
            with mock.patch.object(self.old, "successor", side_effect=abort), self.assertRaises(type(error)):
                core.cmd_successor(self.old, "ah01", [])
            self.assertEqual(runs.read_manifest(self.bus), before)
            self.assertEqual(core.load_state(self.previous), saved)

    def test_solo_successor_keeps_the_model_its_predecessor_ran_last(self):
        os.environ["AH01_DRY_RUN"] = "1"
        self.write(self.decisions, "Switch to a team")
        self.configure('default_conductor = "claude"\n[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n'
                       '[conductor_models]\nclaude = "opus"\ncodex = "gpt-configured"\n')
        with open(self.transcript, "a", encoding="utf-8") as handle:   # switched by hand during the session
            handle.write(json.dumps({"type": "turn_context", "payload": {"model": "gpt-6.3-astra", "effort": "xhigh"}})
                         + "\n")

        def successor(*args):
            self.assertEqual(self.invoke(self.old, "--successor", *args)[0], 0)
            sent = self.old.successors[-1]
            return sent["kind"], sent["model"], sent["effort"]

        self.assertEqual(successor(), ("codex", "gpt-6.3-astra", "xhigh"))
        self.assertEqual(successor("--team", "--codex"), ("codex", "gpt-6.3-astra", "xhigh"))
        # Codex Solo to a team goes to another client: its [conductor_models] applies.
        self.assertEqual(successor("--team"), ("claude", "opus", None))
        # The effort the predecessor really ran stays with an explicit model of the same client.
        self.assertEqual(successor("--model", "gpt-x"), ("codex", "gpt-x", "xhigh"))
        self.assertFalse(os.path.exists(self.previous), "a dry run writes nothing")


class Solo(CoreCase):
    def invoke(self, *args, adapter=None, **env):
        with mock.patch.dict(os.environ, self.clean_env(AH01_DRY_RUN="1", **env), clear=True):
            return self.run_json(core.main, list(args), "ah01", adapter or FakeAdapter())

    def test_solo_preflight_and_prompt_boundary(self):
        for bad in (["--worker", ""], ["--worker="], ["--pi"], ["--kind=Pi"], ["--agent", "pi"],
                    ["--agy", "--codex"], ["--agent", "claude", "--kind=agy"], ["--list"], ["--start"],
                    ["--spawn"], ["--watch"], ["--quota"], ["--worktree", "list"], ["--board"]):
            for args in (["--solo", *bad], [*bad, "--solo"]):
                with self.subTest(args=args):
                    self.assertEqual(self.invoke(*args)[0], 2)
        for word in ("AGY", "claude", "Codex", "pi"):
            for prefix in ([], ["--solo"]):
                code, _, error = self.invoke(*prefix, word, "text")
                self.assertEqual(code, 2)
                self.assertIn("-- " + word.lower(), error)
            for args in (["--", word], ["--agy", word], [word + " text"], ["explain", word]):
                self.assertEqual(core.parse_start(["--solo", *args], "ah01")[1]["prompt"][-1], args[-1])
        self.assertFalse(os.path.exists(self.state))

    def test_solo_delivery_and_options(self):
        for client, delivery in (("agy", "inlined"), ("codex", "inlined"), ("claude", "system_prompt")):
            for active in (True, False):
                with mock.patch.object(core, "hook_active", return_value=active):
                    code, out, err = self.invoke("--solo", "--kind", client, "--name", "Demo", "--effort", "high",
                                                 "--model", "custom", "--no-memory", "--", "agy")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual((out["mode"], out["model"], out["effort"]), ("solo", "custom", "high"))
                self.assertEqual(out["card_delivery"], "hook" if active else delivery)
                self.assertEqual(out["role_env"]["AH01_SOLO"], "1")
                self.assertFalse(out["role_env"]["AH01_CONDUCTOR"] or out["role_env"]["AH01_WORKER"])
                self.assertEqual(out["role_env"]["AH01_NO_MEMORY"], "1")
                self.assertEqual("[AH01 Solo |" in str(out["agent_argv"]), not active)

    def test_ownership_check_under_lock_and_pty_guard(self):
        _, bus = self.make_run(mode="solo")
        self.fake_bin("codex")
        opts = {"model": None, "effort": None}
        adapter = FakeAdapter()
        core.claim_solo(adapter, bus, {"block_id": "first"}, "codex", opts)
        with self.assertRaises(core.UsageError):
            core.claim_solo(adapter, bus, {"block_id": "second"}, "codex", opts)
        self.assertEqual(runs.read_manifest(bus)["conductor_block_id"], "first")
        for payload in ({"kind": "codex", "mode": "solo"}, {"kind": "claude", "worker": "worker"}):
            self.assertEqual(self.invoke("--pty-run", json.dumps(payload), BUS_DIR=bus, REX_BLOCK="other")[0], 2)

    def test_continue_solo_with_live_pid_requires_confirmed_missing_owner_block(self):
        self.fake_bin("claude")
        self.configure("[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n")
        adapter = FakeAdapter(block="block:next")
        host = RexHost()
        rid, bus = self.make_run(mode="solo", conductor_pid=os.getppid())
        runs.write_binding(self.state, adapter.ctx["window_id"], rid, bus)
        before = runs.read_manifest(bus)
        self.assertTrue(runs.pid_alive(before["conductor_pid"]))
        for listing, expected in (("block:next\nblock:conductor\n", 2),
                                  (core.HostTimeout("Rex unavailable"), 2),
                                  ("block:next\nunexpected output\n", 2),
                                  ("", 2), ("block:next\n", 0)):
            with self.subTest(listing=listing), mock.patch.dict(os.environ, self.clean_env(), clear=True), \
                    mock.patch.object(adapter, "block_gone", lambda *args: host.block_gone(*args), create=True), \
                    mock.patch.object(host, "call") as call, \
                    mock.patch(LAUNCH, side_effect=SystemExit(0)) as launch:
                if isinstance(listing, Exception):
                    call.side_effect = listing
                else:
                    call.return_value = listing
                code, _, error = self.run_json(core.main, ["--continue"], "ah01", adapter)
                self.assertEqual(code, expected, error)
                if expected == 2:
                    launch.assert_not_called()
                    self.assertEqual(runs.read_manifest(bus), before)
                else:
                    launch.assert_called_once()
                    claimed = runs.read_manifest(bus)
                    self.assertEqual((claimed["mode"], claimed["conductor_block_id"], claimed["conductor_pid"]),
                                     ("solo", "block:next", os.getpid()))

    def test_client_selection(self):
        cfg = config.Config(path="")
        with mock.patch.object(core.agents, "find_agent_binary", return_value=None):
            with self.assertRaises(core.UsageError):
                core.choose_solo_client(cfg, "agy")
        with mock.patch.object(core.agents, "find_agent_binary", side_effect=lambda a: a == "codex"):
            self.assertEqual(core.choose_solo_client(cfg, "agy"), "codex")
        with mock.patch.object(core.agents, "find_agent_binary", return_value=True):
            for answer, expected in (("", "claude"), ("3", "codex"), ("AGY", "agy")):
                with mock.patch("builtins.input", return_value=answer) as ask:
                    self.assertEqual(core.choose_solo_client(cfg, "claude"), expected)
                    self.assertIn("1 agy · 2 claude · 3 codex", ask.call_args.args[0])
            with mock.patch("builtins.input", side_effect=EOFError), self.assertRaises(core.UsageError):
                core.choose_solo_client(cfg, "agy")

    def test_interactive_real_start_until_exec_and_no_second_owner(self):
        self.fake_bin("claude")
        self.fake_bin("codex")
        self.configure("[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n")
        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("sys.stdout.isatty", return_value=True), \
                mock.patch("builtins.input", return_value="codex") as ask, \
                mock.patch(LAUNCH, side_effect=SystemExit(0)) as launch:
            self.assertEqual(self.invoke("--solo")[0], 0)
            ask.assert_not_called()
            with self.assertRaises(SystemExit) as launched:
                core.main(["--solo"], adapter=FakeAdapter())
            self.assertEqual(launched.exception.code, 0)
            ask.assert_called_once()
            payload = json.loads(launch.call_args.args[0] if sys.platform == "win32" else launch.call_args.args[1][-1])
            self.assertEqual((payload["mode"], payload["kind"]), ("solo", "codex"))
        bus = os.environ["BUS_DIR"]
        self.assertEqual(runs.read_manifest(bus)["mode"], "solo")
        for extra in ([], ["--fresh"], ["--resume-session", "abc"], ["--handover"]):
            self.assertEqual(self.invoke("--bus", bus, *extra)[0], 2)
        self.assertFalse(any(f.startswith(("task-", "result-")) for f in os.listdir(bus)))

    def test_persistence_across_main_starts_and_corrupt_state(self):
        rid, bus = self.make_run(mode="solo", agent="codex", model="m", effort="high")
        runs.write_binding(self.state, "window:1", rid, bus)
        key = runs.ctx_key("solo", "", "block:conductor")
        runs.write_ctx(bus, key, runs.ctx_entry("codex", "solo", "", "block:conductor", "abc"))
        for args in (["--continue"], ["--handover"], ["--bus", bus], ["--solo", "--continue", "--fresh"]):
            code, out, _ = self.invoke(*args)
            self.assertEqual((code, out["mode"], out["agent"], out["model"], out["effort"]),
                             (0, "solo", "codex", "m", "high"))
            if args == ["--continue"]:
                self.assertEqual((out["resume_session"], out["initial_prompt"]), ("abc", ""))
            if args == ["--handover"]:
                self.assertIn("--handover-check", out["initial_prompt"])
                self.assertNotIn("--list", out["initial_prompt"])
        other = self.invoke("--continue", "--claude")[1]
        self.assertEqual((other["model"], other["effort"]), (None, None))
        runs.write_manifest(bus, {})
        self.assertEqual(self.invoke("--continue")[1]["mode"], "team")
        self.assertEqual(self.invoke("--continue", "--solo")[0], 2)
        for text in ('{"mode":"future"}', '{', '[]'):
            self.write(os.path.join(bus, runs.MANIFEST), text)
            self.assertEqual(self.invoke("--continue")[0], 2)
            self.assertEqual(self.invoke("--list", adapter=FakeAdapter(bus))[0], 2)

    def test_no_worker_side_effects_for_target_or_inherited_solo(self):
        _, bus = self.make_run(mode="solo")
        for env, target in (({}, bus), ({"AH01_SOLO": "1"}, self.tmp)):
            adapter = FakeAdapter(target)
            with mock.patch.object(core, "spawn_lock", side_effect=AssertionError), \
                    mock.patch.object(adapter, "list_workers", side_effect=AssertionError):
                for args in (["--spawn", "dev", "--worktree"], ["--start", "dev", "--kind", "pi"],
                             ["--worker", "dev", "--bus", target], ["--list"], ["--workers"], ["--watch"],
                             ["--read", "dev"], ["--prompt", "dev", "go"], ["--send-key", "dev", "esc"],
                             ["--send-keys", "dev", "esc"], ["--close", "dev", "--force"], ["--worktree", "list"],
                             ["--successor"]):
                    code, _, err = self.invoke(*args, adapter=adapter, **env)
                    self.assertEqual(code, 2, args)
                    self.assertIn("Solo", err, args)
            self.assertTrue(all(adapter.fresh))
            self.assertFalse(adapter.spawned or adapter.successors or adapter.observed)
        self.assertEqual(self.invoke("--resume-all", AH01_SOLO="1")[0], 2)
        self.assertFalse(os.path.exists(os.path.join(bus, ".runtime")))


class Start(CoreCase):
    def setUp(self):
        super().setUp()
        os.environ["AH01_DRY_RUN"] = "1"
        self.project = os.path.join(self.tmp, "work", "demo-project")
        os.makedirs(os.path.join(self.project, ".git"))
        os.chdir(self.project)
        self.adapter = FakeAdapter()

    def start(self, *argv):
        kind, opts = core.parse_start(list(argv), "ah01")
        self.assertEqual(kind, "start")
        # Each CLI invocation starts with its caller's bus, never a previous dry-run plan.
        if os.environ.get("AH01_DRY_RUN") == "1" and not os.environ.get("BUS_DIR"):
            with mock.patch.dict(os.environ):
                return self.run_json(core.start, self.adapter, "ah01", opts)
        return self.run_json(core.start, self.adapter, "ah01", opts)

    def test_fresh_conductor_plans_a_run_and_writes_nothing(self):
        code, out, _ = self.start("--claude", "--model", "opus", "Coordinate the release")
        self.assertEqual(code, 0)
        self.assertTrue(out["new_run"])
        self.assertRegex(out["run_id"], r"^\d{8}-\d{4}-demo-project-[0-9a-f]{4}$")
        self.assertEqual(out["bus_dir"], os.path.join(self.state, "runs", out["run_id"]))
        self.assertEqual(out["board_file"], os.path.join(out["bus_dir"], "board.md"))
        self.assertEqual(out["work_dir"], os.path.join(self.tmp, "work", out["run_id"]))
        self.assertEqual(out["agent_argv"][1:3], ["--model", "opus"])
        self.assertEqual(out["role_env"]["AH01_CONDUCTOR"], "1")
        self.assertIsNone(out["role_env"]["AH01_WORKER"])
        self.assertEqual(out["role_env"]["AH01_AGENT"], "claude")
        self.assertFalse(os.path.exists(self.state), "a dry run creates no run")

    def real_start(self, *argv):
        """A real start up to the exec of the agent: runs and manifests are written, no agent starts."""
        os.environ.pop("AH01_DRY_RUN", None)
        os.environ.pop("BUS_DIR", None)
        self.fake_bin("claude")
        self.configure('[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n')
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            self.assertEqual(self.start(*argv)[0], 0)
        return os.environ["BUS_DIR"]

    def plan(self, *argv):
        """The dry-run plan of a fresh start (a start leaves its BUS_DIR in the environment)."""
        os.environ.pop("BUS_DIR", None)
        return self.start(*argv)[1]

    def projects(self):
        folder = runs.projects_dir(self.state)
        return {n: os.readlink(os.path.join(folder, n)) for n in sorted(os.listdir(folder))} \
            if os.path.isdir(folder) else {}

    def test_name_names_the_run_in_the_manifest_the_id_and_projects(self):
        out = self.plan("--claude", "--name", "Mein Finder-Projekt")
        self.assertRegex(out["run_id"], r"^\d{8}-\d{4}-mein-finder-projekt-[0-9a-f]{4}$")
        self.assertFalse(os.path.exists(self.state), "a dry run creates nothing, projects/ neither")
        bus = self.real_start("--claude", "--name", "Mein Finder-Projekt: Teil/1")
        manifest = runs.read_manifest(bus)
        self.assertEqual((manifest["project"], manifest["project_slug"]),
                         ("Mein Finder-Projekt: Teil/1", "mein-finder-projekt-teil-1"))
        self.assertIn("-mein-finder-projekt-teil-1-", os.path.basename(bus))
        day = manifest["created_at"][:10]
        self.assertEqual(self.projects(), {} if sys.platform == "win32" else
                         {f"Mein Finder-Projekt - Teil - 1 ({day})": "../runs/" + os.path.basename(bus)})

    def test_without_name_the_folder_name_of_a_project_stays_and_the_tab_is_ignored(self):
        self.adapter.tab = "Some tab"
        out = self.plan("--claude")
        self.assertRegex(out["run_id"], r"^\d{8}-\d{4}-demo-project-[0-9a-f]{4}$")

    def test_home_and_container_folders_take_the_name_of_the_tab(self):
        projects = os.path.join(self.home, "Projects")
        os.makedirs(os.path.join(projects, "one", ".git"))
        for folder in (self.home, projects):
            os.chdir(folder)
            fallback = "project" if folder == self.home else "projects"
            for tab, expected in (("Server / Backup Plan", "server-backup-plan"), ("zsh", fallback),
                                  ("Terminal", fallback), ("default", fallback), ("Window 3", fallback),
                                  ("window:01a245ed-ebac-7ec5-b5a3-09f03cca31a6", fallback), ("...", fallback),
                                  ("日本語", fallback),
                                  ("projects", fallback), ("", fallback), ("ah01 · Umzug", "umzug")):
                with self.subTest(folder=os.path.basename(folder), tab=tab):
                    self.adapter.tab = tab
                    out = self.plan("--claude")
                    self.assertRegex(out["run_id"], rf"^\d{{8}}-\d{{4}}-{expected}-[0-9a-f]{{4}}$")

    def test_a_name_wins_over_the_tab_and_a_host_without_tab_names_still_starts(self):
        os.chdir(self.home)
        self.adapter.tab = "Tab name"
        self.assertIn("-mein-name-", self.plan("--claude", "--name", "Mein Name")["run_id"])
        tab_name = FakeAdapter.tab_name
        del FakeAdapter.tab_name
        try:
            self.assertIn("-project-", self.plan("--claude")["run_id"])
        finally:
            FakeAdapter.tab_name = tab_name
        self.adapter.tab_name = lambda ctx: 1 / 0   # a failing host call never prevents the start
        self.assertIn("-project-", self.plan("--claude")["run_id"])

    def test_tab_name_of_a_home_start_reaches_the_manifest_without_a_template_root(self):
        os.chdir(self.home)
        self.adapter.tab = "Server / Backup Plan"
        bus = self.real_start("--claude")
        manifest = runs.read_manifest(bus)
        self.assertEqual((manifest["project"], manifest["project_slug"], manifest["project_root"]),
                         ("Server / Backup Plan", "server-backup-plan", None))
        self.assertEqual(list(self.projects()), [] if sys.platform == "win32" else [f"Server - Backup Plan ({manifest['created_at'][:10]})"])

    def test_name_is_only_for_a_new_run(self):
        bus = self.real_start("--claude")
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            code, _, err = self.start("--claude", "--handover", "--name", "Neuer Name")
        self.assertEqual(code, 0)
        self.assertEqual(os.environ["BUS_DIR"], bus)
        self.assertIn("--name only names a new run", err)
        self.assertEqual(runs.read_manifest(bus)["project"], "demo-project")

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_the_first_real_start_links_all_older_runs_and_later_starts_only_their_own(self):
        old = self.make_run("Alt", project="Altes Projekt")
        older_day = runs.read_manifest(old[1])["created_at"][:10]
        self.assertFalse(os.path.exists(runs.projects_dir(self.state)))
        bus = self.real_start("--claude")
        day = runs.read_manifest(bus)["created_at"][:10]
        self.assertEqual(self.projects(), {f"Altes Projekt ({older_day})": "../runs/" + old[0],
                                           f"demo-project ({day})": "../runs/" + os.path.basename(bus)})
        later = self.make_run("Spaeter", project="Spaeter")
        self.adapter.ctx["window_id"] = "window:2"
        os.environ.pop("BUS_DIR", None)
        bus_two = self.real_start("--claude", "--name", "Zweiter Lauf")
        self.assertIn(f"Zweiter Lauf ({day})", self.projects())
        self.assertNotIn(f"Spaeter ({day})", self.projects(), "projects/ exists: only the started run is linked")
        self.assertTrue(os.path.isdir(later[1]) and os.path.isdir(bus_two))

    @unittest.skipIf(sys.platform == "win32", "projects/ symlinks are POSIX only")
    def test_a_handover_start_updates_the_link_of_its_run(self):
        bus = self.real_start("--claude")
        day = runs.read_manifest(bus)["created_at"][:10]
        self.write(os.path.join(bus, "brief.md"), "# Der echte Titel\n")
        os.environ.pop("BUS_DIR", None)
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            self.assertEqual(self.start("--claude", "--handover")[0], 0)
        self.assertEqual(self.projects(), {f"Der echte Titel ({day})": "../runs/" + os.path.basename(bus)})

    def test_trouble_in_projects_never_stops_a_start(self):
        self.write(runs.projects_dir(self.state), "a file where the folder should be\n")
        bus = self.real_start("--claude")
        self.assertTrue(os.path.isfile(os.path.join(bus, ".session.json")))

    def test_new_home_run_neither_saves_nor_inherits_a_brief(self):
        del os.environ["AH01_DRY_RUN"]
        os.chdir(self.home)
        self.fake_bin("claude")
        self.configure('[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n')
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            self.assertEqual(self.start("--claude")[0], 0)
            first = os.environ["BUS_DIR"]
            self.assertIsNone(runs.read_manifest(first)["project_root"])
            self.write(os.path.join(first, "brief.md"), "# First assignment\n")
            self.assertIsNone(runs.archive(first, self.state)["brief_template"])
            legacy = runs.template_path(self.state, "project")
            self.assertFalse(os.path.exists(legacy))
            self.write(legacy, "# Unrelated assignment\n")
            self.write(os.path.splitext(legacy)[0] + ".json", '{"project_root": null}')

            del os.environ["BUS_DIR"]
            self.adapter.ctx["window_id"] = "window:2"
            self.assertEqual(self.start("--claude")[0], 0)
            second = os.environ["BUS_DIR"]
            self.assertNotEqual(first, second)
            self.assertFalse(os.path.exists(os.path.join(second, "brief.md")))
            self.assertEqual(runs.topic_of(second), "")

    def test_no_memory_is_sticky_for_this_run(self):
        del os.environ["AH01_DRY_RUN"]
        self.fake_bin("claude")
        self.configure('[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n')
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            self.assertEqual(self.start("--claude", "--no-memory")[0], 0)
            bus = os.environ["BUS_DIR"]
            self.assertTrue(runs.read_manifest(bus)["memory_disabled"])
            self.assertEqual(os.environ.pop("AH01_NO_MEMORY"), "1")
            self.assertEqual(self.start("--claude", "--handover")[0], 0)
            self.assertEqual(os.environ["AH01_NO_MEMORY"], "1")

    def test_conductor_start_sets_and_clears_manifest_and_process_settings(self):
        del os.environ["AH01_DRY_RUN"]
        self.fake_bin("claude")
        self.fake_bin("agy")
        self.configure('[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n')
        with mock.patch(LAUNCH, side_effect=SystemExit(0)):
            code, _, _ = self.start("--claude", "--model", "fable", "--effort", "high")
            self.assertEqual(code, 0)
            bus = os.environ["BUS_DIR"]
            manifest = runs.read_manifest(bus)
            self.assertEqual((manifest["agent"], manifest["model"], manifest["effort"]), ("claude", "fable", "high"))
            self.assertEqual((os.environ["AH01_MODEL"], os.environ["AH01_EFFORT"]), ("fable", "high"))

            from ah01 import __version__
            self.assertEqual(manifest["ah01_version"], __version__)
            # A run started by an older ah01 (or without the field) names the version that runs it now.
            runs.update_manifest(bus, ah01_version="0.0.1")

            code, _, _ = self.start("--agy", "--handover")
            self.assertEqual(code, 0)
            manifest = runs.read_manifest(bus)
            self.assertEqual((manifest["agent"], manifest["model"], manifest["effort"]), ("agy", None, None))
            self.assertEqual(manifest["ah01_version"], __version__)
            self.assertNotIn("AH01_MODEL", os.environ)
            self.assertNotIn("AH01_EFFORT", os.environ)

    def test_claude_without_a_hook_gets_the_card_as_system_prompt(self):
        from ah01 import cards
        code, out, _ = self.start("--claude", "Coordinate the release")
        self.assertEqual((out["card_delivery"], out["card_inlined"]), ("system_prompt", False))
        self.assertEqual(out["initial_prompt"], "Coordinate the release", "the prompt stays as it was written")
        flag, card, boundary, prompt = out["agent_argv"][-4:]
        self.assertEqual((flag, boundary, prompt), ("--append-system-prompt", "--", "Coordinate the release"))
        self.assertTrue(card.startswith("[AH01 | Bus: "))
        self.assertIn("You are the conductor", card)
        self.assertNotIn("2 lines only", card)
        self.assertEqual(card, cards.initial_card("conductor", "", out["bus_dir"]))
        # Without a prompt of the user the start prompt stays the short one.
        code, out, _ = self.start("--claude")
        self.assertEqual((out["card_delivery"], out["initial_prompt"]), ("system_prompt", protocol.START_PROMPTS["en"]))
        self.assertEqual(out["agent_argv"][-4], "--append-system-prompt")
        self.assertEqual(out["agent_argv"][-2:], ["--", protocol.START_PROMPTS["en"]])
        self.assertIn(cards.start_prompt_line("en"), out["agent_argv"][-3])
        handover_card = cards.initial_card("conductor", "", out["bus_dir"], handover_file="handover.md",
                                           get_ready=True)
        self.assertIn("[HANDOVER ACTIVE]", handover_card)
        self.assertNotIn("2 lines only", handover_card)
        # A prompt that looks like an option of Claude Code stays the prompt: behind the end of options.
        code, out, _ = self.start("--claude", "--", "--version")
        self.assertEqual((out["initial_prompt"], out["agent_argv"][-2:]), ("--version", ["--", "--version"]))
        self.assertEqual(out["agent_argv"][-4], "--append-system-prompt")
        self.assertNotIn("--version", out["agent_argv"][:-2])
        with mock.patch.object(core, "hook_active", return_value=True):
            code, out, _ = self.start("--claude")
        self.assertEqual((out["card_delivery"], out["card_inlined"]), ("hook", False))
        self.assertEqual(out["initial_prompt"], protocol.START_PROMPTS["en"])
        self.assertNotIn("--append-system-prompt", out["agent_argv"])

    def test_claude_worker_without_a_hook_gets_its_task_card_as_system_prompt(self):
        from ah01 import cards
        bus = os.path.join(self.tmp, "bus")
        self.write(os.path.join(bus, "task-check.md"), "# Review of the cart\nROLE: reviewer\nCheck task-cart.md\n")
        code, out, _ = self.start("--worker", "check", "--kind", "claude", "--bus", bus, "--", "▶ review it")
        self.assertEqual((out["card_delivery"], out["card_inlined"], out["initial_prompt"]),
                         ("system_prompt", False, "▶ review it"))
        self.assertEqual(out["agent_argv"][-4:],
                         ["--append-system-prompt",
                          cards.task_worker_card("check", bus, os.path.join(bus, "task-check.md")), "--",
                          "▶ review it"])
        self.assertIn("[REVIEW MODE]", out["agent_argv"][-3])
        os.environ["AH01_LANG"] = "de"
        code, out, _ = self.start("--worker", "check", "--kind", "claude", "--bus", bus, "--", "▶ prüfen")
        self.assertIn("[REVIEW-MODUS]", out["agent_argv"][-3])
        self.assertEqual(out["initial_prompt"], "▶ prüfen")

    def test_claude_workers_start_without_auto_memory(self):
        bus = os.path.join(self.tmp, "bus")
        self.write(os.path.join(bus, "task-scout.md"), "# Look around\n")
        code, out, _ = self.start("--worker", "scout", "--kind", "claude", "--bus", bus, "--", "▶ go")
        self.assertEqual((code, out["claude_auto_memory_off"]), (0, "1"))
        self.assertNotIn("CLAUDE_CODE_DISABLE_AUTO_MEMORY", os.environ, "a dry run changes no environment")
        # A value the caller set is kept.
        os.environ["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "0"
        code, out, _ = self.start("--worker", "scout", "--kind", "claude", "--bus", bus, "--", "▶ go")
        self.assertEqual((out["claude_auto_memory_off"], os.environ["CLAUDE_CODE_DISABLE_AUTO_MEMORY"]), ("0", "0"))

    def test_dry_runs_in_one_process_do_not_leak_the_switch(self):
        # The counter-check of the review: three dry starts in a row in the same process.
        bus = os.path.join(self.tmp, "bus")
        for name in ("review", "scout"):
            self.write(os.path.join(bus, f"task-{name}.md"), "# Task\n")
        seen = []
        for argv in (("--worker", "review", "--kind", "claude", "--bus", bus, "--", "▶ go"),
                     ("--claude", "--continue", "--bus", bus),
                     ("--worker", "scout", "--kind", "codex", "--bus", bus, "--", "▶ go")):
            code, out, _ = self.start(*argv)
            self.assertEqual(code, 0, argv)
            seen.append(out["claude_auto_memory_off"])
            self.assertNotIn("CLAUDE_CODE_DISABLE_AUTO_MEMORY", os.environ, argv)
        self.assertEqual(seen, ["1", None, None])

    def test_conductors_and_other_clients_keep_auto_memory(self):
        bus = os.path.join(self.tmp, "bus")
        self.write(os.path.join(bus, "task-scout.md"), "# Look around\n")
        for kind in ("codex", "agy"):
            code, out, _ = self.start("--worker", "scout", "--kind", kind, "--bus", bus, "--", "▶ go")
            self.assertEqual(code, 0, kind)
            self.assertIsNone(out["claude_auto_memory_off"], kind)
        for kind in ("claude", "codex", "agy"):
            code, out, _ = self.start(f"--{kind}", "Coordinate the release")
            self.assertEqual(code, 0, kind)
            self.assertIsNone(out["claude_auto_memory_off"], kind)
        self.assertNotIn("CLAUDE_CODE_DISABLE_AUTO_MEMORY", os.environ)

    def test_real_claude_worker_hands_the_switch_to_the_agent_process(self):
        del os.environ["AH01_DRY_RUN"]
        self.fake_bin("claude")
        self.configure('[quota]\nfetch_claude_usage = false\n')
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-scout.md"), "# Look around\n")
        seen = []

        def execv(path, argv=None, **kwargs):
            kind = json.loads(path)["kind"] if argv is None else argv[0]
            seen.append((kind, os.environ.get("CLAUDE_CODE_DISABLE_AUTO_MEMORY")))
            raise SystemExit(0)

        with mock.patch(LAUNCH, side_effect=execv):
            self.assertEqual(self.start("--worker", "scout", "--kind", "claude", "--bus", bus, "--", "▶ go")[0], 0)
            os.environ.pop("CLAUDE_CODE_DISABLE_AUTO_MEMORY")
            self.assertEqual(self.start("--claude", "--continue")[0], 0)
        self.assertEqual(seen, [("claude", "1"), ("claude", None)])

    def test_card_delivery_of_all_three_clients_with_and_without_a_hook(self):
        expected = {"claude": "system_prompt", "agy": "inlined", "codex": "inlined"}
        for kind, delivery in expected.items():
            code, out, _ = self.start(f"--{kind}", "Coordinate the release")
            self.assertEqual(code, 0, kind)
            self.assertEqual((out["card_delivery"], out["card_inlined"]), (delivery, delivery == "inlined"), kind)
            if delivery == "inlined":
                self.assertTrue(out["initial_prompt"].startswith("[AH01 | Bus: "), kind)
                self.assertTrue(out["initial_prompt"].endswith("\n\nCoordinate the release"), kind)
                self.assertEqual(out["agent_argv"][-1], out["initial_prompt"], kind)
                self.assertNotIn("--append-system-prompt", out["agent_argv"], kind)
            with mock.patch.object(core, "hook_active", return_value=True):
                code, out, _ = self.start(f"--{kind}", "Coordinate the release")
            self.assertEqual((out["card_delivery"], out["card_inlined"], out["initial_prompt"]),
                             ("hook", False, "Coordinate the release"), kind)
            self.assertNotIn("--append-system-prompt", out["agent_argv"], kind)
            self.assertEqual(out["agent_argv"][-1], "Coordinate the release", kind)

    def test_codex_with_a_registered_but_disabled_hook_still_gets_the_card(self):
        from ah01 import installer
        installer.install_hooks_for("codex", launcher="/opt/tools/bin/ah01")
        toml = os.path.join(installer.codex_home(), "config.toml")
        bus = os.path.join(self.tmp, "bus")
        argv = ("--worker", "scout", "--kind", "codex", "--bus", bus, "--", "▶ look around")
        for text in ("[features]\nhooks = false\n", "model = \"x\"\n", None):
            if text is None:
                os.unlink(toml)
            else:
                self.write(toml, text)
            code, out, _ = self.start(*argv)
            self.assertTrue(out["card_inlined"], repr(text))
            self.assertEqual(out["card_delivery"], "inlined", repr(text))
            self.assertTrue(out["initial_prompt"].startswith("[WORKER scout | Task: "), repr(text))
            self.assertTrue(out["initial_prompt"].endswith("\n\n▶ look around"), repr(text))
        self.write(toml, "[features]\nhooks = true\n")
        code, out, _ = self.start(*argv)
        self.assertFalse(out["card_inlined"], "registered and switched on: the hook delivers the card")
        self.assertEqual(out["card_delivery"], "hook")
        self.assertEqual(out["initial_prompt"], "▶ look around")

    def codex_reviewer(self, name, task, hooks_line):
        """Dry run of a Codex worker whose hook is registered but will not run (or is switched on)."""
        from ah01 import installer
        installer.install_hooks_for("codex", launcher="/opt/tools/bin/ah01")
        toml = os.path.join(installer.codex_home(), "config.toml")
        if hooks_line is None:
            if os.path.exists(toml):
                os.unlink(toml)
        else:
            self.write(toml, hooks_line)
        bus = os.path.join(self.tmp, "bus")
        self.write(os.path.join(bus, f"task-{name}.md"), task)
        code, out, _ = self.start("--worker", name, "--kind", "codex", "--bus", bus, "--", "▶ review it")
        self.assertEqual(code, 0)
        return bus, out

    def test_codex_reviewer_without_a_working_hook_gets_the_review_card_inlined(self):
        from ah01 import cards
        task = "# Review of the cart\nROLE: reviewer\nCheck against task-cart.md\n"
        for hooks_line in ("[features]\nhooks = false\n", "model = \"x\"\n", None):
            bus, out = self.codex_reviewer("check", task, hooks_line)
            prompt = out["initial_prompt"]
            self.assertIs(out["card_inlined"], True, repr(hooks_line))
            self.assertTrue(prompt.startswith(f"[WORKER check | Task: {bus}{os.sep}task-check.md | "), repr(hooks_line))
            self.assertIn("[REVIEW MODE]", prompt, repr(hooks_line))
            self.assertIn("against the user's verbatim task, brief.md, task-cart.md and decisions.md", prompt, repr(hooks_line))
            self.assertIn("line 1 reads exactly STATUS: APPROVED or STATUS: REVISION NEEDED,", prompt, repr(hooks_line))
            self.assertTrue(prompt.endswith("\n\n▶ review it"), repr(hooks_line))
            # Exactly the card the hook builds for this task, nothing of its own.
            self.assertEqual(prompt, cards.task_worker_card("check", bus, os.path.join(bus, "task-check.md"))
                             + "\n\n▶ review it")
        bus, out = self.codex_reviewer("check", task, "[features]\nhooks = true\n")
        self.assertIs(out["card_inlined"], False, "the working hook delivers the review card itself")
        self.assertEqual(out["initial_prompt"], "▶ review it")

    def test_inlined_reviewer_card_follows_the_german_role_line_and_language(self):
        os.environ["AH01_LANG"] = "de"
        bus, out = self.codex_reviewer("pruefer", "# Abnahme\n**ROLLE:** reviewer\n", "[features]\nhooks = false\n")
        prompt = out["initial_prompt"]
        self.assertIs(out["card_inlined"], True)
        self.assertIn("[REVIEW-MODUS]", prompt)
        self.assertIn("Zeile 1 lautet exakt STATUS: ABGENOMMEN oder STATUS: NACHBESSERUNG NÖTIG,", prompt)
        self.assertIn("gegen den wörtlichen Nutzerauftrag, brief.md, task-<builder>.md bzw. handover.md und decisions.md", prompt)

    def test_inlined_worker_card_reads_the_role_like_the_hook(self):
        # The role line decides, the name only counts without one, and the newest task variant is the task.
        bus, out = self.codex_reviewer("api-reviewer", "ROLE: builder\n", "[features]\nhooks = false\n")
        self.assertNotIn("[REVIEW MODE]", out["initial_prompt"])
        bus, out = self.codex_reviewer("api-check", "# no role line\n", "[features]\nhooks = false\n")
        self.assertIn("[REVIEW MODE]", out["initial_prompt"])
        bus, out = self.codex_reviewer("scout", "ROLE: scout\n", "[features]\nhooks = false\n")
        self.assertNotIn("[REVIEW MODE]", out["initial_prompt"])
        newer = self.write(os.path.join(bus, "task-scout-round2.md"), "ROLE: reviewer\nAgainst task-api.md\n")
        stamp = os.stat(os.path.join(bus, "task-scout.md")).st_mtime + 5
        os.utime(newer, (stamp, stamp))
        code, out, _ = self.start("--worker", "scout", "--kind", "codex", "--bus", bus, "--", "▶ go")
        self.assertTrue(out["initial_prompt"].startswith(f"[WORKER scout | Task: {newer} | "))
        self.assertIn("against the user's verbatim task, brief.md, task-api.md and decisions.md", out["initial_prompt"])

    def test_start_prompt_follows_the_language(self):
        os.environ["AH01_LANG"] = "de"
        with mock.patch.object(core, "hook_active", return_value=True):
            code, out, _ = self.start("--agy")
        self.assertEqual(out["initial_prompt"], protocol.START_PROMPTS["de"])
        self.assertEqual(out["role_env"]["AH01_LANG"], "de")
        self.assertEqual(out["agent_argv"][-2:], ["-i", protocol.START_PROMPTS["de"]])

    def test_disabled_agent_is_rejected(self):
        self.configure('enabled_agents = ["claude"]\n')
        kind, opts = core.parse_start(["--codex"], "ah01")
        with self.assertRaises(core.UsageError) as caught:
            core.start(self.adapter, "ah01", opts)
        self.assertEqual(caught.exception.code, 1)
        self.assertIn("enabled_agents", str(caught.exception))

    def test_missing_cli_stops_a_real_start_before_a_run_exists(self):
        del os.environ["AH01_DRY_RUN"]
        kind, opts = core.parse_start(["--agy"], "ah01")
        with mock.patch("ah01.agents.find_agent_binary", return_value=None):
            with self.assertRaises(core.HostError):
                core.start(self.adapter, "ah01", opts)
        self.assertFalse(os.path.exists(os.path.join(self.state, "runs")))

    def test_worker_uses_the_bus_it_is_given(self):
        bus = os.path.join(self.tmp, "bus")
        with mock.patch.object(core, "hook_active", return_value=True):
            code, out, _ = self.start("--worker", "scout", "--kind", "codex", "--bus", bus, "--", "▶ look around")
        self.assertEqual((out["bus_dir"], out["new_run"], out["worker_name"]), (bus, False, "scout"))
        self.assertEqual(out["role_env"]["AH01_WORKER"], "scout")
        self.assertIsNone(out["role_env"]["AH01_CONDUCTOR"])
        self.assertEqual(out["agent_argv"][1:], ["--no-daemon", "▶ look around"])
        code, out, _ = self.start("--worker", "scout", "--kind", "codex", "--bus", bus, "--", "▶ look around")
        self.assertIn("[WORKER scout | Task: " + os.path.join(bus, "task-scout.md"), out["initial_prompt"])

    def test_handover_and_continue_use_the_window_binding(self):
        del os.environ["AH01_DRY_RUN"]
        run_id, bus = self.make_run("demo-project")
        runs.write_binding(self.state, "window:1", run_id, bus, "session:1")
        os.environ["AH01_DRY_RUN"] = "1"
        with mock.patch.object(core, "hook_active", return_value=True):
            code, out, _ = self.start("--claude", "--handover")
        self.assertEqual((out["bus_dir"], out["new_run"]), (bus, False))
        self.assertEqual(out["handover_file"], os.path.join(bus, "handover.md"))
        self.assertEqual(out["initial_prompt"], protocol.HANDOVER_PROMPTS["en"])
        self.assertEqual(out["role_env"]["AH01_HANDOVER_FILE"], out["handover_file"])
        del os.environ["AH01_DRY_RUN"]
        entry = runs.ctx_entry("claude", "conductor", "", "block:conductor", "conv-123", percent=10,
                               source="claude_statusline")
        runs.write_ctx(bus, runs.ctx_key("conductor", "", "block:conductor"), entry)
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, err = self.start("--claude", "--continue")
        self.assertEqual((out["resume_session"], out["resume_source"]), ("conv-123", "continue"))
        self.assertEqual(out["initial_prompt"], "", "a pure resume sends nothing")
        self.assertEqual(out["agent_argv"][-2:], ["--resume", "conv-123"])
        self.assertEqual((out["card_delivery"], out["card_inlined"]), ("none", False),
                         "a resumed conversation already has its card")
        code, out, _ = self.start("--claude", "--resume-session", "conv-9", "go on")
        self.assertEqual((out["card_delivery"], out["initial_prompt"]), ("none", "go on"))
        self.assertNotIn("--append-system-prompt", out["agent_argv"])
        code, out, err = self.start("--claude", "--continue")
        self.assertIn("conv-123", err)
        code, out, _ = self.start("--claude", "--continue", "--fresh")
        self.assertIsNone(out["resume_session"])

    def test_continue_without_a_run_and_conflicting_options(self):
        kind, opts = core.parse_start(["--claude", "--continue"], "ah01")
        with self.assertRaises(core.UsageError):
            core.start(self.adapter, "ah01", opts)
        kind, opts = core.parse_start(["--claude", "--handover", "--resume-session", "abc"], "ah01")
        with self.assertRaises(core.UsageError):
            core.start(self.adapter, "ah01", opts)
        kind, opts = core.parse_start(["--worker", "scout", "--kind", "claude"], "ah01")
        with self.assertRaises(core.UsageError):
            core.start(self.adapter, "ah01", opts)

    def test_help_in_both_languages(self):
        text = core.usage_text("ah01")
        for word in ("Usage: ah01", "--successor", "--handover-check", "--install-skill", "--doctor",
                     "not recommended as a native conductor"):
            self.assertIn(word, text)
        os.environ["AH01_LANG"] = "de"
        german = core.usage_text("ah01")
        self.assertIn("Aufruf: ah01", german)
        self.assertIn("als nativer Dirigent nicht empfohlen", german)
        # --config is where the conductor finds the editable [roles] list.
        self.assertIn("Shows the active configuration, including the editable [roles] list", text)
        self.assertIn("einschließlich der editierbaren\n", german)
        self.assertIn("[roles]-Liste (welcher Agent für welche Aufgabenart bevorzugt wird)", german)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(core.main(["--help"]), 0)
        self.assertEqual(out.getvalue(), german)


class Archive(CoreCase):
    def test_dead_run_is_archived_with_the_allow_list(self):
        run_id, bus = self.make_run()
        self.write(os.path.join(bus, "board.md"), "# Import pipeline\n")
        self.write(os.path.join(bus, "brief.md"), "# Brief: demo\n")
        self.write(os.path.join(bus, "result-builder.md"), "STATUS: DONE\n")
        self.write(os.path.join(bus, "scratch.log"), "noise\n")
        core.registry_update(bus, lambda reg: reg.update({"block:builder": {"name": "builder"}}))
        adapter = FakeAdapter(None)
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [run_id])
        self.assertEqual(code, 0)
        self.assertEqual((out["ok"], out["status"], out["state"], out["run_id"]), (True, "archived", "dead", run_id))
        self.assertEqual(out["kept"], [".session.json", "board.md", "brief.md", "result-builder.md"])
        self.assertEqual(sorted(item["from"] for item in out["moved"]), [".runtime", "scratch.log"])
        self.assertTrue(os.path.isfile(os.path.join(out["work_dir"], "scratch.log")))
        self.assertEqual(runs.read_manifest(bus)["topic"], "Import pipeline")
        with open(os.path.join(self.state, "index.md"), encoding="utf-8") as handle:
            self.assertIn(run_id, handle.read())

    def test_living_run_is_refused_unless_forced(self):
        run_id, bus = self.make_run()
        adapter = FakeAdapter(None, block="block:elsewhere")
        adapter.session_ids = {"block:conductor"}
        code, out, err = self.run_json(core.cmd_archive, adapter, "ah01", [bus])
        self.assertEqual((code, out["ok"], out["state"]), (1, False, "alive"))
        self.assertEqual(runs.read_manifest(bus)["status"], "active")
        adapter.session_ids = core.HostError("rex ls: timeout")
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [bus])
        self.assertEqual((code, out["state"]), (1, "unknown"))
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [bus, "--force"])
        self.assertEqual((code, out["status"]), (0, "archived"))

    def test_rejects_directories_outside_runs_and_bad_usage(self):
        outside = os.path.join(self.tmp, "elsewhere")
        os.makedirs(outside)
        adapter = FakeAdapter(None)
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [outside])
        self.assertEqual((code, out["ok"]), (1, False))
        code, out, _ = self.run_json(core.cmd_archive, adapter, "ah01", [])
        self.assertEqual((code, out["ok"]), (1, False))
        with self.assertRaises(core.UsageError):
            core.cmd_archive(adapter, "ah01", ["a", "b"])

    def test_run_state_and_sweep(self):
        run_id, bus = self.make_run()
        adapter = FakeAdapter(None)
        ids = core.block_ids(adapter)
        manifest = runs.read_manifest(bus)
        self.assertEqual(core.run_state(bus, manifest, ids)[0], "dead")
        self.assertEqual(core.run_state(bus, dict(manifest, conductor_pid=os.getppid()), ids)[0], "alive")
        self.assertEqual(core.run_state(bus, dict(manifest, conductor_pid=os.getpid()), ids)[0], "dead",
                         "the own process does not keep a run alive")
        old = time.time() - 2 * 24 * 3600
        for path in (bus, os.path.join(bus, ".session.json")):
            os.utime(path, (old, old))
        self.assertEqual(core.sweep({"block_id": "block:x"}, self.state, ids), [run_id])
        self.assertEqual(runs.read_manifest(bus)["status"], "archived")

    def test_conductor_conversation_prefers_the_manifest_block(self):
        _, bus = self.make_run()
        for block, session, agent in (("block:conductor", "conv-a", "claude"), ("block:later", "conv-b", "claude"),
                                      ("block:other", "conv-c", "codex")):
            entry = runs.ctx_entry(agent, "conductor", "", block, session)
            runs.write_ctx(bus, runs.ctx_key("conductor", "", block), entry)
        self.assertEqual(core.conductor_conversation(bus, "claude"), "conv-a")
        self.assertEqual(core.conductor_conversation(bus, "codex"), "conv-c")
        self.assertIsNone(core.conductor_conversation(bus, "agy"))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Pi: an optional worker (off by default), never a conductor or successor
# ---------------------------------------------------------------------------

PI_SECRET = "sk-test-pi-secret"
PI_MODELS = {"providers": {
    "ollama": {"apiKey": PI_SECRET, "baseUrl": "http://user:" + PI_SECRET + "@127.0.0.1:11434/v1",
               "headers": {"Authorization": "Bearer " + PI_SECRET},
               "models": [{"id": "qwen3:32b", "name": "Qwen 3 32B", "contextWindow": 65536, "apiKey": PI_SECRET},
                          {"id": "shared", "contextWindow": 32768}]},
    "mlx": {"apiKey": PI_SECRET, "models": [{"id": "org/model", "contextWindow": 8192}, {"id": "shared"}]},
}}
PI_ENABLED = 'enabled_agents = ["agy", "claude", "codex", "pi"]\n'
PI_CONFIG = (PI_ENABLED + '[board]\nauto_open = false\n[quota]\nfetch_claude_usage = false\n'
             '[pi]\ndefault_model = "ollama/qwen3:32b"\ndefault_effort = "low"\noffline = true\n'
             'extra_args = ["--no-mcp"]\n')


class PiCase(CoreCase):
    """Pi enabled and installed (a fake binary), its models.json with keys and an auth.json next to it."""

    def setUp(self):
        super().setUp()
        self.agent_dir = os.path.join(self.home, ".pi", "agent")
        self.write(os.path.join(self.agent_dir, "models.json"), json.dumps(PI_MODELS))
        self.auth = self.write(os.path.join(self.agent_dir, "auth.json"), json.dumps({"ollama": PI_SECRET}))
        self.pi = self.fake_bin("pi")
        self.configure(PI_CONFIG)

    def configure(self, text):
        super().configure(text)
        core.config._cache.clear()

    @contextlib.contextmanager
    def auth_never_opened(self):
        """Fails the test as soon as anything opens auth.json (by open or os.open)."""
        opened = []
        real_open, real_os_open = open, os.open

        def spy_open(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        def spy_os_open(path, *args, **kwargs):
            opened.append(str(path))
            return real_os_open(path, *args, **kwargs)

        with mock.patch("builtins.open", spy_open), mock.patch("os.open", spy_os_open):
            yield opened
        self.assertFalse([p for p in opened if p.endswith("auth.json")], opened)


class PiCommandLine(PiCase):
    def test_exact_order_with_extra_args_offline_card_session_and_name(self):
        argv = core.build_agent_argv("pi", "▶ go", model="ollama/qwen3:32b", effort="high", system_prompt="CARD\nline",
                                     session_file="/bus/.runtime/pi-sessions/w-block_1.jsonl", name="w")
        self.assertEqual(argv, [self.pi, "--provider", "ollama", "--model", "qwen3:32b",
                                "--thinking", "high", "--tui-mode", "regular", "--offline",
                                "--append-system-prompt", "CARD\nline",
                                "--session", "/bus/.runtime/pi-sessions/w-block_1.jsonl", "--name", "w",
                                "--no-mcp", "--", "▶ go"])

    def test_without_offline_and_extra_args(self):
        self.configure(PI_ENABLED + '[pi]\noffline = false\n')
        argv = core.build_agent_argv("pi", "go", model="ollama/qwen3:32b")
        self.assertEqual(argv[1:], ["--provider", "ollama", "--model", "qwen3:32b", "--tui-mode", "regular", "--", "go"])
        self.assertNotIn("--offline", argv)

    def test_provider_split_at_the_first_slash_and_ultra_becomes_max(self):
        argv = core.build_agent_argv("pi", "go", model="mlx/org/model", effort="ultra")
        self.assertEqual(argv[argv.index("--provider"):argv.index("--tui-mode")],
                         ["--provider", "mlx", "--model", "org/model", "--thinking", "max"])
        self.assertEqual(core.effective_effort("pi", "ultra"), "max")
        self.assertEqual(core.effective_effort("pi", "medium"), "medium")
        self.assertEqual(core.agent_flags("pi", "ollama/qwen3:32b", "xhigh"),
                         ["--provider", "ollama", "--model", "qwen3:32b", "--thinking", "xhigh"])

    def test_no_resume_and_no_bare_end_of_options(self):
        with self.assertRaises(ValueError):
            core.build_agent_argv("pi", "go", model="ollama/qwen3:32b", resume_id="conv-1")
        argv = core.build_agent_argv("pi", "", model="ollama/qwen3:32b")
        self.assertNotIn("--", argv)
        # A prompt that starts with a dash stays behind the end of the options.
        argv = core.build_agent_argv("pi", "--version", model="ollama/qwen3:32b", system_prompt="CARD")
        self.assertEqual(argv[-2:], ["--", "--version"])
        self.assertEqual(argv.count("--"), 1)

    def test_second_stage_passes_session_file_and_name_on(self):
        payload = json.dumps({"kind": "pi", "prompt": "▶ go", "worker": "w", "model": "ollama/qwen3:32b",
                              "effort": "low", "prog": "ah01", "resume": None, "system_prompt": "CARD",
                              "session_file": "/s.jsonl", "name": "w"})
        with mock.patch.object(core, "run_pty", return_value=0) as run:
            self.assertEqual(core.pty_main(payload, mock.Mock()), 0)
        child = run.call_args.kwargs["child_argv"]
        self.assertEqual(child[child.index("--session"):],
                         ["--session", "/s.jsonl", "--name", "w", "--no-mcp", "--", "▶ go"])
        self.assertIn("--append-system-prompt", child)


class PiModel(PiCase):
    def test_without_model_and_without_default_is_a_usage_error(self):
        self.configure(PI_ENABLED)
        with self.assertRaises(core.UsageError) as caught:
            core.pi_model(None)
        self.assertIn("provider/model", str(caught.exception))
        self.assertIn(self.config_file, str(caught.exception))

    def test_default_from_the_pi_table_and_explicit_models(self):
        with self.auth_never_opened():
            self.assertEqual(core.pi_model(None), ("ollama", "qwen3:32b", 65536))
            self.assertEqual(core.pi_model("  "), ("ollama", "qwen3:32b", 65536))
            self.assertEqual(core.pi_model("qwen3:32b"), ("ollama", "qwen3:32b", 65536), "a unique bare id")
            self.assertEqual(core.pi_model("mlx/org/model"), ("mlx", "org/model", 8192))
            self.assertEqual(core.pi_model("anthropic/some-model"), ("anthropic", "some-model", None),
                             "a built-in provider of Pi is passed on without a context window")

    def test_ambiguous_or_unknown_bare_id_is_a_usage_error(self):
        with self.assertRaises(core.UsageError) as caught:
            core.pi_model("shared")
        self.assertIn("mlx, ollama", str(caught.exception))
        with self.assertRaises(core.UsageError) as caught:
            core.pi_model("nowhere")
        self.assertIn("provider/model", str(caught.exception))
        for bad in ("-x", "a b", "/x", "x/"):
            with self.assertRaises(core.UsageError, msg=bad):
                core.pi_model(bad)


class PiSpawn(PiCase):
    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus)
        os.environ["AH01_DRY_RUN"] = "1"

    def test_default_model_and_effort_of_the_pi_table(self):
        code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01", ["local", "--kind", "pi", "--prompt", "▶ go"])
        self.assertEqual(code, 0)
        sent = self.adapter.spawned[0]
        self.assertEqual((sent["kind"], sent["model"], sent["effort"]), ("pi", "ollama/qwen3:32b", "low"))
        self.assertEqual(out["result"]["worker"]["agent"], "pi")

    def test_short_form_with_a_bare_id_and_an_explicit_effort(self):
        code, _, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01",
                                   ["local", "--pi", "--model", "qwen3:32b", "--effort", "ultra"])
        self.assertEqual(code, 0)
        sent = self.adapter.spawned[0]
        self.assertEqual((sent["kind"], sent["model"], sent["effort"]), ("pi", "ollama/qwen3:32b", "ultra"))

    def test_refusals_split_nothing(self):
        with self.assertRaises(core.UsageError):
            core.cmd_spawn(self.adapter, "ah01", ["local", "--pi", "--model", "shared"])
        self.configure(PI_ENABLED)
        with self.assertRaises(core.UsageError):
            core.cmd_spawn(self.adapter, "ah01", ["local", "--pi"])
        self.configure('[pi]\ndefault_model = "ollama/qwen3:32b"\n')
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_spawn(self.adapter, "ah01", ["local", "--kind", "pi"])
        self.assertIn(self.config_file, str(caught.exception), "not enabled: the message names the config file")
        self.assertEqual(self.adapter.spawned, [])


class PiParallelLimit(PiCase):
    """[pi] max_parallel: a second active Pi worker is refused before anything is split."""

    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus)
        os.environ["AH01_DRY_RUN"] = "1"

    def worker(self, name, agent="pi", status="working", **extra):
        return dict({"block_id": f"block:{name}", "window_id": "window:1", "name": name, "agent": agent,
                     "agent_status": status}, **extra)

    def spawn(self, name="second", *extra):
        return self.run_json(core.cmd_spawn, self.adapter, "ah01", [name, *extra, "--kind", "pi", "--prompt", "▶ go"])

    def test_one_active_pi_worker_blocks_a_second_pi_spawn(self):
        for status in ("working", "blocked", "unknown"):
            with self.subTest(status=status):
                self.adapter.workers = [self.worker("first", status=status)]
                with self.assertRaises(core.UsageError) as caught:
                    self.spawn()
                text = str(caught.exception)
                self.assertIn("Pi already has 1 active worker(s) (limit [pi] max_parallel = 1): first.", text)
                self.assertIn("cloud worker", text)
                self.assertEqual(caught.exception.code, 2)
                self.assertEqual(self.adapter.spawned, [], "refused before the split")

    def test_german_message(self):
        os.environ["AH01_LANG"] = "de"
        self.adapter.workers = [self.worker("first")]
        with self.assertRaises(core.UsageError) as caught:
            self.spawn()
        self.assertIn("Pi hat bereits 1 aktive(n) Worker (Grenze [pi] max_parallel = 1): first.", str(caught.exception))
        self.assertIn("erhöhe [pi] max_parallel", str(caught.exception))
        self.assertEqual(self.adapter.spawned, [])

    def test_a_finished_pi_worker_does_not_block(self):
        for status in ("done", "idle", "error"):
            with self.subTest(status=status):
                self.adapter.workers = [self.worker("first", status=status, created_at=1.0, last_prompt_at=2.0)]
                code, _, _ = self.spawn()
                self.assertEqual(code, 0)
        self.assertEqual(len(self.adapter.spawned), 3)

    def test_a_fresh_idle_pi_worker_still_counts_until_its_status_arrives(self):
        self.adapter.workers = [self.worker("first", status="idle", created_at=time.time() - 2)]
        with self.assertRaises(core.UsageError):
            self.spawn()

    def test_cloud_workers_run_next_to_an_active_pi_worker(self):
        self.adapter.workers = [self.worker("first")]
        for kind in ("claude", "codex"):
            with self.subTest(kind=kind):
                code, out, _ = self.run_json(core.cmd_spawn, self.adapter, "ah01",
                                             [f"cloud-{kind}", "--kind", kind, "--prompt", "▶ go"])
                self.assertEqual((code, out["result"]["worker"]["agent"]), (0, kind))
        self.assertEqual(len(self.adapter.spawned), 2)

    def test_cloud_workers_do_not_count_against_the_pi_limit(self):
        self.adapter.workers = [self.worker("a", agent="claude"), self.worker("b", agent="codex"),
                                self.worker("c", agent="agy", status="blocked")]
        code, _, _ = self.spawn()
        self.assertEqual(code, 0)

    def test_max_parallel_two_allows_two_and_refuses_a_third(self):
        self.configure(PI_CONFIG + "max_parallel = 2\n")
        self.adapter.workers = [self.worker("first")]
        self.assertEqual(self.spawn()[0], 0)
        self.adapter.workers = [self.worker("first"), self.worker("second")]
        with self.assertRaises(core.UsageError) as caught:
            self.spawn("third")
        self.assertIn("2 active worker(s) (limit [pi] max_parallel = 2): first, second", str(caught.exception))

    def test_a_pi_worker_of_the_same_name_is_left_to_the_host(self):
        self.adapter.workers = [self.worker("first")]
        code, _, _ = self.spawn("first")
        self.assertEqual(code, 0, "the host reports 'already running'; the limit is not what stops it")

    def test_the_limit_is_checked_before_a_worktree_is_made(self):
        self.adapter.workers = [self.worker("first")]
        with mock.patch.object(core, "spawn_worktree") as made:
            with self.assertRaises(core.UsageError):
                self.spawn("second", "--worktree")
        made.assert_not_called()

    def test_a_failed_status_query_holds_the_place_but_an_error_of_pi_frees_it(self):
        # A Pi working while the process query times out comes back as error with query_error: still unclear.
        self.adapter.workers = [self.worker("first", status="error", query_error="process: timeout")]
        with mock.patch.object(core, "spawn_worktree") as made:
            with self.assertRaises(core.UsageError) as caught:
                self.spawn("second", "--worktree")
        made.assert_not_called()
        self.assertIn("Pi already has 1 active worker(s) (limit [pi] max_parallel = 1): first.", str(caught.exception))
        self.assertEqual(self.adapter.spawned, [], "refused before the split")
        # The same worker with an error Pi itself reported (no query_error) gives its place free.
        self.adapter.workers = [self.worker("first", status="error")]
        self.assertEqual(self.spawn()[0], 0)
        self.assertEqual(len(self.adapter.spawned), 1)

    def test_a_failed_worker_query_is_an_error_not_a_free_place(self):
        self.adapter.list_workers = mock.Mock(side_effect=core.HostError("rex is down"))
        with self.assertRaises(core.HostError):
            self.spawn()
        self.assertEqual(self.adapter.spawned, [])


class PiNeverConducts(PiCase):
    def test_parse_start_refuses_pi_without_worker(self):
        for argv in (["--pi"], ["--kind", "pi"], ["--agent=pi", "go"]):
            with self.assertRaises(core.UsageError, msg=argv) as caught:
                core.parse_start(argv, "ah01")
            self.assertIn("only works as a worker", str(caught.exception))
        os.environ["AH01_LANG"] = "de"
        with self.assertRaises(core.UsageError) as caught:
            core.parse_start(["--pi"], "ah01")
        self.assertIn("arbeitet nur als Worker", str(caught.exception))
        kind, opts = core.parse_start(["--worker", "w", "--pi"], "ah01")
        self.assertEqual((kind, opts["kind"], opts["worker"]), ("start", "pi", "w"))

    def test_successor_refuses_pi_and_ignores_it_as_the_current_agent(self):
        _, bus = self.make_run()
        adapter = FakeAdapter(bus)
        os.environ["AH01_DRY_RUN"] = "1"
        for argv in (["--pi"], ["--agent", "pi"], ["--kind=pi"]):
            with self.assertRaises(core.UsageError, msg=argv):
                core.cmd_successor(adapter, "ah01", argv)
        self.assertEqual(adapter.successors, [])
        # A Pi worker's environment never names the successor of the conductor: the manifest does.
        os.environ["AH01_AGENT"] = "pi"
        code, _, _ = self.run_json(core.cmd_successor, adapter, "ah01", [])
        self.assertEqual((code, adapter.successors[-1]["kind"]), (0, "claude"))

    def test_successor_names_only_conductors_and_keeps_the_message_for_pi(self):
        _, bus = self.make_run()
        adapter = FakeAdapter(bus)
        os.environ["AH01_DRY_RUN"] = "1"
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_successor(adapter, "ah01", ["--agent", "foo"])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("(allowed: agy, claude, codex)", str(caught.exception))
        self.assertNotIn("pi", str(caught.exception).split("allowed:")[1])
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_successor(adapter, "ah01", ["--agent", "pi"])
        self.assertIn("only works as a worker", str(caught.exception))
        os.environ["AH01_LANG"] = "de"
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_successor(adapter, "ah01", ["--agent", "foo"])
        self.assertIn("(erlaubt: agy, claude, codex)", str(caught.exception))
        self.assertEqual(adapter.successors, [])

    def test_start_refuses_a_conductor_and_a_resumed_pi(self):
        os.environ["AH01_DRY_RUN"] = "1"
        opts = core.parse_start(["--worker", "x", "--pi"], "ah01")[1]
        with self.assertRaises(core.UsageError):
            core.start(FakeAdapter(), "ah01", dict(opts, worker=""))
        opts = core.parse_start(["--worker", "x", "--pi", "--resume-session", "abc"], "ah01")[1]
        with self.assertRaises(core.UsageError) as caught:
            core.start(FakeAdapter(), "ah01", opts)
        self.assertIn("--resume-session", str(caught.exception))


class PiStart(PiCase):
    def setUp(self):
        super().setUp()
        self.project = os.path.join(self.tmp, "work", "demo-project")
        os.makedirs(os.path.join(self.project, ".git"))
        os.chdir(self.project)
        self.adapter = FakeAdapter(block="block:7")

    def start(self, *argv):
        kind, opts = core.parse_start(list(argv), "ah01")
        self.assertEqual(kind, "start")
        return self.run_json(core.start, self.adapter, "ah01", opts)

    def test_dry_run_takes_the_card_out_of_the_prompt_and_binds_a_session_file(self):
        from ah01 import cards
        os.environ["AH01_DRY_RUN"] = "1"
        bus = os.path.join(self.tmp, "bus")
        task = self.write(os.path.join(bus, "task-w.md"), "# Look around\nROLE: scout\n")
        code, out, _ = self.start("--worker", "w", "--pi", "--model", "ollama/x", "--bus", bus, "--", "▶ go")
        self.assertEqual(code, 0)
        session = os.path.join(bus, ".runtime", "pi-sessions", "w-block_7.jsonl")
        self.assertEqual((out["agent"], out["card_delivery"], out["card_inlined"], out["initial_prompt"]),
                         ("pi", "system_prompt", False, "▶ go"))
        self.assertEqual((out["session_file"], out["session_name"]), (session, "w"))
        self.assertEqual((out["model"], out["effort"], out["effective_effort"]), ("ollama/x", "low", "low"))
        argv = out["agent_argv"]
        card = cards.task_worker_card("w", bus, task)
        self.assertEqual(argv[argv.index("--tui-mode"):],
                         ["--tui-mode", "regular", "--offline", "--append-system-prompt", card,
                          "--session", session, "--name", "w", "--no-mcp", "--", "▶ go"])
        self.assertNotIn(card, out["initial_prompt"])
        self.assertFalse(os.path.exists(os.path.join(bus, ".runtime")), "a dry run creates nothing")

    def real_start(self, bus, env=None):
        os.environ.pop("AH01_DRY_RUN", None)
        os.environ.update(env or {})
        seen = {}

        def execv(path, argv=None, **kwargs):
            seen["status"] = os.environ.get("PI_PROGRAM_STATUS")
            raise SystemExit(0)

        with mock.patch(LAUNCH, side_effect=execv):
            code, _, err = self.start("--worker", "w", "--pi", "--bus", bus, "--", "▶ go")
        return code, seen, err

    def test_real_start_prepares_folder_status_and_context(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        code, seen, _ = self.real_start(bus)
        self.assertEqual((code, seen["status"]), (0, "1"))
        folder = os.path.join(bus, ".runtime", "pi-sessions")
        if sys.platform != "win32":
            self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        entry = runs.read_ctx(bus, runs.ctx_key("worker", "w", "block:7"))
        self.assertEqual((entry["agent"], entry["role"], entry["name"], entry["block_id"], entry["limit"]),
                         ("pi", "worker", "w", "block:7", 65536))
        self.assertEqual(entry["transcript_path"], os.path.join(folder, "w-block_7.jsonl"))
        self.assertEqual(entry["status"], "unknown", "nothing is measured before Pi answers")
        # An explicit value of the user stays.
        os.environ.pop("PI_PROGRAM_STATUS")
        code, seen, _ = self.real_start(bus, {"PI_PROGRAM_STATUS": "0"})
        self.assertEqual((code, seen["status"]), (0, "0"))

    def test_a_symlink_in_place_of_the_session_folder_stops_the_start(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        runs.private_runtime_dir(bus, "other")   # makes .runtime/ the safe way
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(bus, ".runtime", "pi-sessions"))
        os.environ.pop("AH01_DRY_RUN", None)
        with mock.patch(LAUNCH, side_effect=AssertionError("Pi must not start")):
            with self.assertRaises(core.HostError) as caught:
                core.start(self.adapter, "ah01", core.parse_start(["--worker", "w", "--pi", "--bus", bus], "ah01")[1])
        self.assertIn("Pi session", str(caught.exception))
        self.assertEqual(os.listdir(elsewhere), [], "nothing is written through the link")
        self.assertIsNone(runs.read_ctx(bus, runs.ctx_key("worker", "w", "block:7")))


def tree(folder):
    """Every path below folder (links not followed), as a sorted list."""
    found = []
    for root, dirs, files in os.walk(folder):
        found += [os.path.relpath(os.path.join(root, name), folder) for name in dirs + files]
    return sorted(found)


class PiStartGuards(PiStart):
    """Review of e264244: nothing is written and Pi never starts without its binding; the card also goes
    out without a first prompt; a prompt starting with @ is refused before anything happens."""

    def refused(self, bus, *argv):
        os.environ.pop("AH01_DRY_RUN", None)
        opts = core.parse_start(["--worker", "w", "--pi", "--bus", bus, *argv], "ah01")[1]
        with mock.patch(LAUNCH, side_effect=AssertionError("Pi must not start")) as execv:
            with self.assertRaises(core.HostError) as caught:
                core.start(self.adapter, "ah01", opts)
        execv.assert_not_called()
        return str(caught.exception)

    def test_an_archived_run_is_refused_before_anything_is_written(self):
        _, bus = self.make_run(status="archived")
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        before = tree(bus)
        self.assertIn("archived", self.refused(bus, "--", "▶ go"))
        self.assertEqual(tree(bus), before, "no .runtime/, no session folder, no .ctx, no registry")
        self.assertFalse(os.path.exists(os.path.join(bus, ".runtime", "workers.json")))
        with self.assertRaises(OSError):
            runs.private_runtime_dir(bus, "pi-sessions")
        self.assertEqual(tree(bus), before)

    def test_an_unusable_context_folder_stops_the_start_without_a_registry_entry(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        runs.private_runtime_dir(bus, "other")
        self.write(os.path.join(bus, ".runtime", ".ctx"), "not a folder")
        self.refused(bus, "--", "▶ go")
        self.assertFalse(os.path.exists(os.path.join(bus, ".runtime", "workers.json")))

    def test_a_failed_context_entry_stops_the_start(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        with mock.patch.object(runs, "write_ctx", return_value=False):
            self.assertIn("context entry", self.refused(bus, "--", "▶ go"))
        self.assertFalse(os.path.exists(os.path.join(bus, ".runtime", "workers.json")))

    def test_a_symlink_in_place_of_runtime_stops_the_start(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        if os.path.isdir(os.path.join(bus, ".runtime")):
            shutil.rmtree(os.path.join(bus, ".runtime"))
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(bus, ".runtime"))
        self.refused(bus, "--", "▶ go")
        self.assertEqual(os.listdir(elsewhere), [], "nothing is written through the link")

    def test_the_context_entry_keeps_the_start_model(self):
        _, bus = self.make_run()
        self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        code, _, _ = self.real_start(bus)
        self.assertEqual(code, 0)
        entry = runs.read_ctx(bus, runs.ctx_key("worker", "w", "block:7"))
        self.assertEqual((entry["model"], entry["limit"]), ("ollama/qwen3:32b", 65536))
        self.assertTrue(os.path.isfile(os.path.join(bus, ".runtime", "workers.json")), "registry after the binding")

    def test_the_card_goes_out_without_a_first_prompt(self):
        from ah01 import cards
        bus = os.path.join(self.tmp, "bus")
        task = self.write(os.path.join(bus, "task-w.md"), "# Look around\n")
        os.environ["AH01_DRY_RUN"] = "1"
        code, out, _ = self.start("--worker", "w", "--pi", "--bus", bus)
        self.assertEqual(code, 0)
        card = cards.task_worker_card("w", bus, task)
        self.assertEqual((out["card_delivery"], out["initial_prompt"]), ("system_prompt", ""))
        argv = out["agent_argv"]
        self.assertEqual(argv[argv.index("--append-system-prompt") + 1], card)
        self.assertNotIn("--", argv)
        # The real start passes the same card on to the second stage.
        _, real_bus = self.make_run()
        task = self.write(os.path.join(real_bus, "task-w.md"), "# Look around\n")
        os.environ.pop("AH01_DRY_RUN")
        seen = {}

        def execv(path, argv=None, **kwargs):
            seen["payload"] = json.loads(path if argv is None else argv[-1])
            raise SystemExit(0)

        with mock.patch(LAUNCH, side_effect=execv):
            code, _, _ = self.start("--worker", "w", "--pi", "--bus", real_bus)
        self.assertEqual(code, 0)
        self.assertEqual((seen["payload"]["prompt"], seen["payload"]["system_prompt"]),
                         ("", cards.task_worker_card("w", real_bus, task)))
        with mock.patch.object(core, "run_pty", return_value=0) as run:
            core.pty_main(json.dumps(seen["payload"]), mock.Mock())
        child = run.call_args.kwargs["child_argv"]
        self.assertIn("--append-system-prompt", child)
        self.assertNotIn("--", child)

    def test_a_prompt_that_starts_with_at_is_refused(self):
        os.environ["AH01_DRY_RUN"] = "1"
        bus = os.path.join(self.tmp, "bus")
        for prompt in ("@secret.txt", "  @secret.txt look"):
            with self.subTest(prompt=prompt), self.assertRaises(core.UsageError) as caught:
                self.start("--worker", "w", "--pi", "--bus", bus, "--", prompt)
            self.assertIn("▶ @", str(caught.exception))
        os.environ["AH01_LANG"] = "de"
        with self.assertRaises(core.UsageError) as caught:
            self.start("--worker", "w", "--pi", "--bus", bus, "--", "@secret.txt")
        self.assertIn("darf nicht mit @ beginnen", str(caught.exception))
        os.environ.pop("AH01_LANG")
        for prompt in ("▶ @secret.txt", "-dash", "--version"):
            with self.subTest(prompt=prompt):
                code, out, _ = self.start("--worker", "w", "--pi", "--bus", bus, "--", prompt)
                self.assertEqual(code, 0)
                self.assertEqual(out["agent_argv"][-2:], ["--", prompt])


class PiArgvGuards(PiCase):
    def test_never_without_provider_and_model(self):
        for model in (None, "", "qwen3:32b", "ollama/", "/x", "-x/y", "a b/c"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                core.build_agent_argv("pi", "go", model=model)

    def test_extra_args_come_after_every_option_of_ah01_and_before_the_prompt(self):
        self.configure(PI_ENABLED + '[pi]\noffline = false\nextra_args = ["--tools", "read,bash", "-e", "./x.ts"]\n')
        argv = core.build_agent_argv("pi", "go", model="ollama/qwen3:32b", system_prompt="CARD", session_file="/s",
                                     name="w")
        self.assertEqual(argv[1:], ["--provider", "ollama", "--model", "qwen3:32b", "--tui-mode", "regular",
                                    "--append-system-prompt", "CARD", "--session", "/s", "--name", "w",
                                    "--tools", "read,bash", "-e", "./x.ts", "--", "go"])

    def test_refused_extra_args_never_reach_the_command_line(self):
        for extra in ('["-e"]', '["@secret.txt"]', '[" --no-mcp"]', '["--provider", "x"]'):
            with self.subTest(extra=extra):
                self.configure(PI_ENABLED + f'[pi]\nextra_args = {extra}\n')
                argv = core.build_agent_argv("pi", "go", model="ollama/qwen3:32b")
                self.assertEqual(argv[1:], ["--provider", "ollama", "--model", "qwen3:32b", "--tui-mode", "regular",
                                            "--offline", "--", "go"])
        # A Config made by hand is checked again.
        cfg = config.Config(path="", enabled_agents=("claude", "pi"), pi_extra_args=("-e",))
        with self.assertRaises(ValueError):
            core.pi_argv("pi", "go", "ollama/x", None, "", "", "", cfg)

    def test_a_prompt_that_starts_with_at_never_reaches_pi(self):
        for prompt in ("@secret.txt", " @x"):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                core.build_agent_argv("pi", prompt, model="ollama/qwen3:32b")
        self.assertEqual(core.build_agent_argv("pi", "▶ @secret.txt", model="ollama/qwen3:32b")[-2:],
                         ["--", "▶ @secret.txt"])

    def test_spawn_refuses_a_prompt_that_starts_with_at_before_it_splits(self):
        _, bus = self.make_run()
        adapter = FakeAdapter(bus)
        os.environ["AH01_DRY_RUN"] = "1"
        with self.assertRaises(core.UsageError) as caught:
            core.cmd_spawn(adapter, "ah01", ["local", "--pi", "--prompt", "@secret.txt"])
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(adapter.spawned, [])


def pi_message(role, usage=None, at="2026-12-01T10:00:00.000Z"):
    message = {"role": role, "content": [{"type": "text", "text": "x"}]}
    if usage is not None:
        message["usage"] = usage
    return json.dumps({"type": "message", "timestamp": at, "message": message}) + "\n"


class PiContext(PiCase):
    def session(self, *lines, tail=""):
        return self.write(os.path.join(self.tmp, "pi.jsonl"), "".join(lines) + tail)

    def test_token_state_with_and_without_limit(self):
        path = self.session(json.dumps({"type": "session", "id": "s"}) + "\n", pi_message("user"),
                            pi_message("assistant", {"totalTokens": 16384}, at="2026-12-01T10:00:05.000Z"),
                            pi_message("assistant", {"totalTokens": 0}),
                            json.dumps({"type": "compaction", "tokensBefore": 9}) + "\n",
                            tail=pi_message("assistant", {"totalTokens": 50000}).rstrip("\n"))
        state = core.pi_token_state(path, 65536)
        self.assertEqual((state["used"], state["limit"], state["measured_at"]),
                         (16384, 65536, "2026-12-01T10:00:05.000Z"),
                         "0 measures nothing and an incomplete last line does not count")
        self.assertIsNone(core.pi_token_state(path)["limit"])
        self.assertIsNone(core.pi_token_state(path, 0)["limit"])
        self.assertIsNone(core.pi_token_state(os.path.join(self.tmp, "missing.jsonl"), 65536))

    def test_sum_of_the_parts_without_total(self):
        path = self.session(pi_message("assistant", {"input": 100, "output": 20, "cacheRead": 30, "cacheWrite": 0}))
        self.assertEqual(core.pi_token_state(path, 1000)["used"], 150)
        self.assertEqual(core.pi_usage({"usage": {"totalTokens": -1}}), None)
        self.assertEqual(core.pi_usage({"usage": "no"}), None)
        self.assertEqual(core.pi_usage(None), None)

    def test_after_a_model_change_the_window_of_the_new_model_counts(self):
        """Review of e264244: 32,000 at the start, a change to 128,000, 20,000 used: 15.6 %, not 62.5 %."""
        self.write(os.path.join(self.agent_dir, "models.json"), json.dumps({"providers": {"ollama": {"models": [
            {"id": "small", "contextWindow": 32000}, {"id": "big", "contextWindow": 128000}, {"id": "open"}]}}}))
        change = lambda model: json.dumps({"type": "model_change", "provider": "ollama", "modelId": model}) + "\n"
        path = self.session(change("small"), pi_message("user"), pi_message("assistant", {"totalTokens": 8000}),
                            change("big"), pi_message("user"), pi_message("assistant", {"totalTokens": 20000}))
        state = core.pi_token_state(path, 32000, "ollama/small")
        self.assertEqual((state["used"], state["limit"], state["model"]), (20000, 128000, "ollama/big"))
        _, bus = self.make_run()
        key = runs.ctx_key("worker", "w", "block:w")
        runs.write_ctx(bus, key, runs.ctx_entry("pi", "worker", "w", "block:w", "", limit=32000, transcript_path=path,
                                                model="ollama/small"))
        fields = core.context_fields(bus, {"name": "w", "block_id": "block:w"}, {})
        self.assertEqual((fields["context_percent"], fields["context_limit"]), (15.6, 128000))
        # Back on the start model, or no model named at all: the stored window.
        path = self.session(change("big"), change("small"), pi_message("assistant", {"totalTokens": 8000}))
        self.assertEqual(core.pi_token_state(path, 32000, "ollama/small")["limit"], 32000)
        path = self.session(pi_message("assistant", {"totalTokens": 8000}))
        self.assertEqual(core.pi_token_state(path, 32000, "ollama/small")["limit"], 32000)
        # A model without a known window, or one that names nothing plain: unknown, never the old window.
        for model in ("open", "-x"):
            with self.subTest(model=model):
                path = self.session(change(model), pi_message("assistant", {"totalTokens": 20000}))
                self.assertIsNone(core.pi_token_state(path, 32000, "ollama/small")["limit"])
        runs.write_ctx(bus, key, runs.ctx_entry("pi", "worker", "w", "block:w", "", limit=32000, transcript_path=path,
                                                model="ollama/small"))
        fields = core.context_fields(bus, {"name": "w", "block_id": "block:w"}, {})
        self.assertEqual((fields["context_percent"], fields["context_status"]), (None, "unknown"))

    def test_the_model_of_the_message_itself_wins(self):
        self.write(os.path.join(self.agent_dir, "models.json"), json.dumps({"providers": {"ollama": {"models": [
            {"id": "small", "contextWindow": 32000}, {"id": "big", "contextWindow": 128000}]}}}))
        message = json.loads(pi_message("assistant", {"totalTokens": 20000}))
        message["message"].update(provider="ollama", model="big")
        path = self.session(json.dumps({"type": "model_change", "provider": "ollama", "modelId": "small"}) + "\n",
                            json.dumps(message) + "\n")
        self.assertEqual(core.pi_token_state(path, 32000, "ollama/small")["limit"], 128000)

    def test_a_single_stray_counter_is_no_measurement(self):
        for usage in ({"cacheWrite": 500}, {"cacheRead": 9}, {"output": 7}, {"input": 0}, {"input": -1, "output": 9},
                      {"input": 1.5, "output": 2}, {"totalTokens": 0, "cacheWrite": 500}):
            with self.subTest(usage=usage):
                self.assertIsNone(core.pi_usage({"usage": usage}))
                path = self.session(pi_message("assistant", usage))
                self.assertIsNone(core.pi_token_state(path, 1000))
        self.assertEqual(core.pi_usage({"usage": {"input": 300}}), 300)
        self.assertEqual(core.pi_usage({"usage": {"input": 0, "output": 50, "cacheRead": 25}}), 75)
        self.assertEqual(core.pi_usage({"usage": {"totalTokens": 0, "input": 10, "output": 5}}), 15)

    def test_context_fields_of_a_pi_worker_follow_its_session_file(self):
        _, bus = self.make_run()
        path = self.session(pi_message("assistant", {"totalTokens": 16384}))
        key = runs.ctx_key("worker", "w", "block:w")
        runs.write_ctx(bus, key, runs.ctx_entry("pi", "worker", "w", "block:w", "", limit=65536, transcript_path=path))
        cache = {}
        fields = core.context_fields(bus, {"name": "w", "block_id": "block:w"}, cache)
        self.assertEqual((fields["context_percent"], fields["context_status"], fields["context_used"],
                          fields["context_limit"], fields["context_source"]), (25.0, "ok", 16384, 65536, "pi_session"))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(pi_message("assistant", {"totalTokens": 32768}))
        self.assertEqual(core.context_fields(bus, {"name": "w", "block_id": "block:w"}, cache)["context_percent"], 50.0)
        # Without a context window there is no percentage, never a guess.
        runs.write_ctx(bus, key, runs.ctx_entry("pi", "worker", "w", "block:w", "", transcript_path=path))
        fields = core.context_fields(bus, {"name": "w", "block_id": "block:w"}, {})
        self.assertEqual((fields["context_percent"], fields["context_status"], fields["context_used"]),
                         (None, "unknown", 32768))
        # A new block with the same name inherits nothing.
        self.assertEqual(core.context_fields(bus, {"name": "w", "block_id": "block:other"})["context_status"], "unknown")

    def test_compactions_count_only_in_a_pi_session(self):
        line = json.dumps({"type": "compaction", "summary": "s", "tokensBefore": 9}) + "\n"
        path = self.session(pi_message("user"), line, line, tail=line.rstrip("\n"))
        self.assertEqual(core.compaction_count({"agent": "pi", "transcript_path": path}, {}), 2)
        self.assertEqual(core.compaction_count({"agent": "claude", "transcript_path": path}, {}), 0)


class PiReports(PiCase):
    def test_quota_lists_pi_only_once_it_is_used(self):
        self.configure('[quota]\nfetch_claude_usage = false\n')
        self.assertNotIn("pi", core.quota_report())
        self.configure(PI_CONFIG)
        report = core.quota_report()
        self.assertIs(report["pi"]["enabled"], True)
        self.assertIs(report["pi"]["allow_normal_use"], True)
        self.assertEqual(report["pi"]["recommendation"], "FREE (no limit configured)")
        # Configured but not enabled: listed as disabled.
        self.configure('[quota]\nfetch_claude_usage = false\n[pi]\noffline = true\n')
        self.assertEqual(core.quota_report()["pi"], {"enabled": False})

    def test_models_report_reads_models_json_without_keys(self):
        self.configure('[quota]\nfetch_claude_usage = false\n')
        self.assertNotIn("pi", core.models_report())
        self.configure(PI_CONFIG)
        with self.auth_never_opened():
            report = core.models_report()
        pi = report["pi"]
        self.assertEqual((pi["enabled"], pi["default_model"], pi["default_effort"], pi["source"]),
                         (True, "ollama/qwen3:32b", "low", "models.json"))
        self.assertEqual(pi["efforts"], ["low", "medium", "high", "xhigh", "max"])
        self.assertEqual([m["slug"] for m in pi["models"]],
                         ["ollama/qwen3:32b", "ollama/shared", "mlx/org/model", "mlx/shared"])
        self.assertEqual(pi["models"][0], {"slug": "ollama/qwen3:32b", "display_name": "Qwen 3 32B",
                                           "context_window": 65536, "efforts": pi["efforts"]})
        text = json.dumps(report)
        for secret in (PI_SECRET, "apiKey", "baseUrl", "Authorization", "11434"):
            self.assertNotIn(secret, text)
        os.unlink(os.path.join(self.agent_dir, "models.json"))
        pi = core.models_report()["pi"]
        self.assertEqual((pi["models"], pi["source"].startswith("models.json ")), ([], True))


class WorkerModelWatch(CoreCase):
    """A worker started with a model that runs on another one: --list and --watch show actual_model and
    model_mismatch, --watch triggers model_mismatch once per pair (kept in .watch-state.json)."""

    def setUp(self):
        super().setUp()
        os.environ["AH01_WATCH_INTERVAL"] = "0.05"
        _, self.bus = self.make_run()
        self.adapter = FakeAdapter(self.bus, [worker("review", agent="agy", status="working",
                                                     model="gemini-4-neon-high", effort="medium")])

    def ctx(self, name="review", agent="agy", block=None, model=None, path=None):
        block = block or f"block:{name}"
        entry = runs.ctx_entry(agent, "worker", name, block, "s1", source="agy_transcript",
                               transcript_path=path, model=model)
        self.assertTrue(runs.write_ctx(self.bus, runs.ctx_key("worker", name, block), entry))

    def transcript(self, *models):
        lines = [json.dumps({"type": "PLANNER_RESPONSE", "model": m, "input_tokens": 10}) for m in models]
        return self.write(os.path.join(self.tmp, "transcript.jsonl"), "\n".join(lines) + "\n")

    def watch(self, timeout="0.2"):
        return self.run_json(core.cmd_watch, self.adapter, "ah01", ["--timeout", timeout])

    def test_list_shows_the_running_model_and_a_proven_mismatch_only(self):
        self.adapter.workers.append(worker("plain"))                         # no model: no new field
        self.adapter.workers.append(worker("other", agent="claude", model="opus"))   # no context entry yet
        self.ctx(model="gemini-helium-medium")
        code, out, _ = self.run_json(core.cmd_list, self.adapter)
        self.assertEqual(code, 0)
        review, plain, other = out["result"]["agents"]
        self.assertEqual((review["model"], review["actual_model"], review["model_mismatch"], review["expected_model"]),
                         ("gemini-4-neon-high", "gemini-helium-medium", True, "gemini-4-neon-medium"))
        for agent in (plain, other):
            self.assertFalse({"actual_model", "model_mismatch", "expected_model"} & set(agent), agent)
        # --model gemini-4-neon-high --effort medium starts gemini-4-neon-medium (agent_flags): that is
        # the expected model, and the name of the option alone is a difference.
        self.ctx(model="gemini-4-neon-medium")
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual(review["actual_model"], "gemini-4-neon-medium")
        self.assertNotIn("model_mismatch", review)
        self.ctx(model="gemini-4-neon-high")
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual((review["model_mismatch"], review["expected_model"]), (True, "gemini-4-neon-medium"))

    def test_list_reads_the_transcript_when_the_entry_names_no_model(self):
        self.ctx(path=self.transcript("gemini-helium-medium", "gemini-flash-worker-agy"))
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual((review["actual_model"], review["model_mismatch"]), ("gemini-helium-medium", True))
        self.ctx(path=self.transcript("gemini-flash-worker-agy"))
        self.assertNotIn("actual_model", self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0])
        # A foreign block of the same name never counts.
        self.ctx(block="block:old", model="gemini-helium-medium")
        os.unlink(runs.ctx_path(self.bus, runs.ctx_key("worker", "review", "block:review")))
        self.assertNotIn("actual_model", self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0])

    def test_the_expected_model_is_the_one_the_start_really_passes(self):
        # The case of the review: --model gemini-4-neon-high --effort medium starts gemini-4-neon-medium
        # (agent_flags), so that is what --list and --watch expect; gemini-4-neon-high and another family
        # are a difference.
        for model in ("gemini-4-neon-high", "gemini-4-neon-xhigh"):
            self.assertEqual(core.started_model("agy", model, "medium"), "gemini-4-neon-medium")
            self.assertEqual(core.agent_flags("agy", model, "medium"), ["--model", "gemini-4-neon-medium", "--effort", "medium"])
        self.assertEqual(core.started_model("agy", "gemini-4-neon-xhigh", None), "gemini-4-neon-xhigh")
        self.assertEqual(core.started_model("agy", "gemini-4-carbon", "xhigh"), "gemini-4-carbon-high")
        self.assertEqual(core.started_model("claude", "opus", "high"), "opus")
        self.assertEqual(core.started_model("agy", "", "high"), "")
        for model in ("gemini-4-neon-high", "gemini-4-neon-xhigh"):
            self.adapter.workers = [worker("review", agent="agy", status="working", model=model, effort="medium")]
            for running, mismatch in (("gemini-4-neon-medium", False), ("gemini-4-neon-high", True),
                                      ("gemini-helium-medium", True)):
                with self.subTest(model=model, running=running):
                    self.ctx(model=running)
                    review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
                    self.assertEqual(review.get("model_mismatch", False), mismatch)
                    if mismatch:
                        self.assertEqual(review["expected_model"], "gemini-4-neon-medium")
                    os.environ["AH01_LANG"] = "en"
                    try:
                        os.unlink(core.runtime(self.bus, ".watch-state.json"))
                    except OSError:
                        pass
                    code, out, _ = self.watch()
                    found = [trig for trig in out["triggers"] if trig["type"] == "model_mismatch"]
                    self.assertEqual(len(found), 1 if mismatch else 0, out["triggers"])
                    if mismatch:
                        self.assertEqual(found[0]["detail"],
                                         f"Model mismatch: {running} instead of gemini-4-neon-medium")
                        self.assertEqual(self.watch()[1]["triggers"], [], "exactly once")

    def test_a_claude_model_switch_in_the_same_session_is_seen_at_once(self):
        # The case of the review: the hook stored Opus; after a /model switch Sonnet answered and the status
        # line ran, but --list and --watch kept showing claude-opus-5-5 without a warning.
        from ah01 import statusline
        path = os.path.join(self.tmp, "claude.jsonl")
        env = {"AH01_WORKER": "review", "BUS_DIR": self.bus, "REX_BLOCK": "block:review"}
        key = runs.ctx_key("worker", "review", "block:review")
        base = {"session_id": "s1", "transcript_path": path,
                "context_window": {"context_window_size": 200000, "current_usage": {"input_tokens": 1000}}}
        self.adapter.workers = [worker("review", agent="claude", status="working", model="opus", effort="high")]

        def answer(model):
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "model": model}}) + "\n")

        for case in ("status line with model.id", "status line without model", "no status line call"):
            with self.subTest(case=case):
                self.write(path, json.dumps({"type": "user", "message": {"content": "go"}}) + "\n")
                answer("claude-opus-5-5")
                statusline.store(base, env)
                # What the hook does at UserPromptSubmit: the compared model into the context entry.
                runs.write_ctx(self.bus, key, dict(runs.read_ctx(self.bus, key), model="claude-opus-5-5"))
                review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
                self.assertEqual(review["actual_model"], "claude-opus-5-5")
                self.assertNotIn("model_mismatch", review)
                answer("claude-sonnet-5-5")
                if case == "status line with model.id":
                    statusline.store(dict(base, model={"id": "claude-sonnet-5-5", "display_name": "Sonnet"}), env)
                elif case == "status line without model":
                    statusline.store(base, env)
                review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
                self.assertEqual((review["actual_model"], review.get("model_mismatch"), review.get("expected_model")),
                                 ("claude-sonnet-5-5", True, "opus"))
                try:
                    os.unlink(core.runtime(self.bus, ".watch-state.json"))
                except OSError:
                    pass
                found = [trig for trig in self.watch()[1]["triggers"] if trig["type"] == "model_mismatch"]
                self.assertEqual([trig["detail"] for trig in found], ["Model mismatch: claude-sonnet-5-5 instead of opus"])
                os.unlink(path)
                os.unlink(runs.ctx_path(self.bus, key))

    def hook_only_claude_worker(self):
        """Finding 4 of the review: a Claude worker (should run opus) without any ah01 status line. The real
        hook stores Opus at UserPromptSubmit and --list shows it. Returns answer(model), which appends an
        answer of that model to the same transcript file."""
        from ah01 import hook
        path = os.path.join(self.tmp, "claude.jsonl")
        self.adapter.workers = [worker("review", agent="claude", status="working", model="opus", effort="high")]
        os.environ.update(AH01_WORKER="review", BUS_DIR=self.bus, REX_BLOCK="block:review", AH01_AGENT="claude",
                          AH01_MODEL="opus", AH01_EFFORT="high", AH01_LANG="en")
        os.environ.pop("AH01_CONDUCTOR", None)
        os.environ.pop("AH01_ISOLATED", None)

        def answer(model):
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "assistant", "message": {"role": "assistant", "model": model}}) + "\n")
            self.assertEqual(core.transcript_model_state(path, "claude")[0], model)

        self.write(path, json.dumps({"type": "user", "message": {"content": "go"}}) + "\n")
        answer("claude-opus-5-5")
        out = hook.run_client({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "prompt": "go",
                               "transcript_path": path}, "claude")
        self.assertNotIn("MODEL MISMATCH", json.dumps(out))
        entry = runs.read_ctx(self.bus, runs.ctx_key("worker", "review", "block:review"))
        self.assertEqual(entry["model"], "claude-opus-5-5", "the real hook stored Opus")
        self.assertNotIn("transcript_mtime_ns", entry, "no status line ever ran")
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual(review["actual_model"], "claude-opus-5-5")
        self.assertNotIn("model_mismatch", review)
        return answer

    def test_a_claude_switch_without_status_line_is_seen_by_list_and_watch(self):
        self.hook_only_claude_worker()("claude-sonnet-5-5")
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual((review["actual_model"], review.get("model_mismatch"), review.get("expected_model")),
                         ("claude-sonnet-5-5", True, "opus"))
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"]), (0, "event"))
        found = [trig for trig in out["triggers"] if trig["type"] == "model_mismatch"]
        self.assertEqual([trig["detail"] for trig in found], ["Model mismatch: claude-sonnet-5-5 instead of opus"])
        entry, = out["workers"]
        self.assertEqual((entry["actual_model"], entry["model_mismatch"]), ("claude-sonnet-5-5", True))

    def test_a_claude_switch_without_status_line_is_reported_with_the_finished_report(self):
        # The flow of the review: watch runs on Opus without an event; while it runs, Sonnet answers and the
        # worker finishes with a new report (no status line call in between). That watch reports done/new
        # and the mismatch together.
        answer = self.hook_only_claude_worker()
        code, out, _ = self.watch()
        self.assertEqual((code, out["triggers"]), (124, []))
        self.assertEqual(out["workers"][0]["actual_model"], "claude-opus-5-5")

        def finish(call):
            if call == 2:   # after the first tick of this watch run (still Opus, no event)
                answer("claude-sonnet-5-5")
                self.adapter.workers[0]["agent_status"] = "done"
                self.adapter.workers[0]["state_change_seq"] = 2
                self.write(os.path.join(self.bus, "result-review.md"), "STATUS: DONE\n\nok\n")

        self.adapter.on_observe, self.adapter.observed = finish, 0
        code, out, _ = self.watch("3")
        self.assertEqual((code, out["outcome"]), (0, "event"))
        self.assertEqual({trig["type"] for trig in out["triggers"]}, {"status", "model_mismatch"})
        found = [trig for trig in out["triggers"] if trig["type"] == "model_mismatch"]
        self.assertEqual([trig["detail"] for trig in found], ["Model mismatch: claude-sonnet-5-5 instead of opus"])
        self.assertIn("never accept its result silently", out["hint"])
        entry, = out["workers"]
        self.assertEqual((entry["status"], entry["result"]["state"]), ("done", "new"))
        self.assertEqual((entry["actual_model"], entry["model_mismatch"], entry["expected_model"]),
                         ("claude-sonnet-5-5", True, "opus"))

    def test_no_false_alarm_for_family_effort_case_and_claude_aliases(self):
        for agent, model, effort, running in (("agy", "gemini-4-neon", "high", "gemini-4-neon-high"),
                                              ("agy", "GEMINI-4-NEON-HIGH", "", "gemini-4-neon-high"),
                                              ("agy", "gemini-4-carbon", "xhigh", "gemini-4-carbon-high"),
                                              ("claude", "opus", "high", "claude-opus-5-5[1m]"),
                                              ("claude", "claude-opus-5-5", "", "claude-opus-5-5-20261101")):
            with self.subTest(model=model, running=running):
                self.adapter.workers = [worker("review", agent=agent, model=model, effort=effort or None)]
                self.ctx(agent=agent, model=running)
                review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
                self.assertEqual(review["actual_model"], running)
                self.assertNotIn("model_mismatch", review)
        self.adapter.workers = [worker("review", agent="agy", model="gemini-4-neon", effort="xhigh")]
        self.ctx(model="gemini-4-neon-high")
        review = self.run_json(core.cmd_list, self.adapter)[1]["result"]["agents"][0]
        self.assertEqual((review["model_mismatch"], review["expected_model"]), (True, "gemini-4-neon-xhigh"))

    def test_watch_triggers_once_per_pair_and_again_after_a_new_switch(self):
        self.ctx(model="gemini-helium-medium")
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"]), (0, "event"))
        trigger, = out["triggers"]
        self.assertEqual((trigger["type"], trigger["name"], trigger["detail"]),
                         ("model_mismatch", "review", "Model mismatch: gemini-helium-medium instead of gemini-4-neon-medium"))
        entry, = out["workers"]
        self.assertEqual((entry["actual_model"], entry["model_mismatch"]), ("gemini-helium-medium", True))
        self.assertIn("never accept its result silently", out["hint"])
        state = core.load_state(core.runtime(self.bus, ".watch-state.json"))
        self.assertEqual(state["block:review"]["reported_model_mismatch"], "gemini-helium-medium|gemini-4-neon-medium")
        code, out, _ = self.watch()
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []), "no repeat")
        self.assertEqual(out["workers"][0]["model_mismatch"], True, "the entry still shows it")
        self.ctx(model="gemini-4-neon-medium")
        code, out, _ = self.watch()
        self.assertEqual(code, 124)
        self.assertNotIn("model_mismatch", out["workers"][0])
        self.assertNotIn("reported_model_mismatch", core.load_state(core.runtime(self.bus, ".watch-state.json"))["block:review"])
        self.ctx(model="gemini-helium-medium")
        self.assertEqual(self.watch()[1]["triggers"][0]["type"], "model_mismatch")

    def test_finished_worker_shows_the_mismatch_next_to_its_new_report(self):
        self.ctx(model="gemini-helium-medium")
        self.assertEqual(self.watch()[0], 0)

        def finish(call):
            if call == 2:
                self.adapter.workers[0]["agent_status"] = "done"
                self.adapter.workers[0]["state_change_seq"] = 2
                self.write(os.path.join(self.bus, "result-review.md"), "STATUS: DONE\n\nok\n")

        self.adapter.on_observe, self.adapter.observed = finish, 0
        code, out, _ = self.watch("3")
        self.assertEqual(code, 0)
        self.assertNotIn("model_mismatch", {trig["type"] for trig in out["triggers"]})
        entry, = out["workers"]
        self.assertEqual((entry["status"], entry["result"]["state"]), ("done", "new"))
        self.assertEqual((entry["actual_model"], entry["model_mismatch"], entry["expected_model"]),
                         ("gemini-helium-medium", True, "gemini-4-neon-medium"))

    def test_german_trigger(self):
        os.environ["AH01_LANG"] = "de"
        self.ctx(model="gemini-helium-medium")
        out = self.watch()[1]
        self.assertEqual(out["triggers"][0]["detail"], "Modell-Abweichung: gemini-helium-medium statt gemini-4-neon-medium")
        self.assertIn("nie still abnehmen", out["hint"])


class PiWatch(CoreCase):
    def setUp(self):
        super().setUp()
        os.environ["AH01_WATCH_INTERVAL"] = "0.05"
        _, self.bus = self.make_run()

    def test_an_error_the_client_reports_is_an_event_once(self):
        adapter = FakeAdapter(self.bus, [worker("b", status="error", agent="pi", program_msg="ollama down")])
        code, out, _ = self.run_json(core.cmd_watch, adapter, "ah01", ["--timeout", "2"])
        self.assertEqual((code, out["outcome"]), (0, "event"))
        self.assertEqual([(trig["type"], trig["detail"]) for trig in out["triggers"]],
                         [("status", "agent_status error: ollama down")])
        code, out, _ = self.run_json(core.cmd_watch, adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual(code, 124, "reported once per status record")
        adapter.workers = [worker("b", status="error", agent="pi", state_change_seq=2)]
        code, out, _ = self.run_json(core.cmd_watch, adapter, "ah01", ["--timeout", "2"])
        self.assertEqual((code, out["triggers"][0]["detail"]), (0, "agent_status error"))

    def test_a_failed_query_stays_silent(self):
        adapter = FakeAdapter(self.bus, [worker("b", status="error", query_error="program_status: no answer",
                                                program_msg="ollama down")])
        code, out, _ = self.run_json(core.cmd_watch, adapter, "ah01", ["--timeout", "0.2"])
        self.assertEqual((code, out["outcome"], out["triggers"]), (124, "timeout", []))
