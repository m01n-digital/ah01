"""The worker verbs through the real command line, against a fake `rex` executable.

The fake answers the read-only Rex calls from canned JSON and logs every call. Everything runs with
AH01_DRY_RUN=1 or read only, so no block is ever created, prompted or closed, and no agent starts.
"""
import json
import os
import sys
import time
import unittest

from tests.helpers import IsolatedCase

from ah01 import protocol, runs

SESSION, WINDOW, CONDUCTOR, WORKER = "session:s1", "window:w1", "block:c1", "block:b2"

FAKE_REX = r'''#!/bin/sh
# Fake rex for the ah01 test suite: canned answers, every call logged.
echo "$*" >> "$FAKE_REX_LOG"
case "$*" in
  *"whoami"*) cat "$FAKE_REX_DIR/whoami.json" ;;
  *"session inspect"*) cat "$FAKE_REX_DIR/inspect.json" ;;
  *"block call"*"program_status"*) cat "$FAKE_REX_DIR/program_status.json" ;;
  *"block call"*"process"*) cat "$FAKE_REX_DIR/process.json" ;;
  *"capture"*) cat "$FAKE_REX_DIR/capture.txt" ;;
  *"block ls"*) cat "$FAKE_REX_DIR/blocks.txt" ;;
  *"ls"*) echo '{"sessions": [{"session_id": "session:s1"}]}' ;;
  *) echo "fake rex: unexpected call: $*" >&2; exit 64 ;;
esac
'''


def layout(block_id, rect):
    return {"block_id": block_id, "rect": rect}


class FlowCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.tmp, "fake-rex")
        os.makedirs(self.fake)
        self.log = os.path.join(self.fake, "calls.log")
        self.fake_bin("rex", FAKE_REX)
        for name in ("claude", "codex"):
            self.fake_bin(name)
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n[quota]\nfetch_claude_usage = false\n')
        self.set_blocks([{"block_id": CONDUCTOR, "label": "ah01 · demo"}],
                        layout(CONDUCTOR, [0, 0, 1, 1]))
        self.write(os.path.join(self.fake, "program_status.json"), json.dumps(
            {"records": [{"state": "idle", "app": "codex", "updated_at": "2026-01-01T10:00:00Z"}]}))
        self.write(os.path.join(self.fake, "process.json"), json.dumps(
            {"foreground": {"pid": 4242, "name": "codex"}}))
        self.write(os.path.join(self.fake, "capture.txt"), "line one\nline two\n› \n")
        self.set_whoami(CONDUCTOR)

    def set_whoami(self, block_id, session_id=SESSION, window_id=WINDOW):
        """Where the fake Rex says the calling block is. An empty block id: Rex does not know it."""
        place = {"session_id": session_id, "window_id": window_id, "block_id": block_id} if block_id else {}
        self.write(os.path.join(self.fake, "whoami.json"), json.dumps(dict(place, rex_version="test")))

    def set_blocks(self, blocks, tree, label="demo"):
        self.write(os.path.join(self.fake, "inspect.json"), json.dumps({
            "session_id": SESSION, "active_window_id": WINDOW,
            "windows": [{"window_id": WINDOW, "label": label, "focused_block_id": CONDUCTOR,
                         "layers": [{"blocks": blocks, "layout": tree}]}]}))

    def rex_env(self, **extra):
        env = {"REX_SESSION": SESSION, "REX_WINDOW_ID": WINDOW, "REX_BLOCK": CONDUCTOR,
               "FAKE_REX_DIR": self.fake, "FAKE_REX_LOG": self.log}
        env.update(extra)
        return env

    def calls(self):
        try:
            with open(self.log, encoding="utf-8") as handle:
                return handle.read().splitlines()
        except OSError:
            return []

    def make_run(self):
        run_id, run_dir = runs.create_run(self.state, "demo")
        ctx = {"session_id": SESSION, "window_id": WINDOW, "block_id": CONDUCTOR}
        runs.write_manifest(run_dir, runs.new_manifest(run_id, "demo", "demo", None, ctx, self.tmp, "claude",
                                                       time.time()))
        runs.write_binding(self.state, WINDOW, run_id, run_dir, SESSION)
        return run_dir


class ConductorStartTest(FlowCase):
    def test_dry_run_plans_a_new_run_and_writes_nothing(self):
        result = self.cli("--claude", "Plan the release", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["new_run"])
        self.assertEqual((plan["agent"], plan["worker_mode"]), ("claude", False))
        self.assertTrue(plan["bus_dir"].startswith(os.path.join(self.state, "runs") + os.sep))
        self.assertEqual(plan["role_env"]["AH01_CONDUCTOR"], "1")
        self.assertIsNone(plan["role_env"]["AH01_WORKER"])
        self.assertEqual(plan["board_file"], os.path.join(plan["bus_dir"], "board.md"))
        self.assertTrue(plan["agent_argv"][0].endswith("claude.cmd" if os.name == "nt" else "claude"))
        # No hook is registered in this HOME: the launcher hands Claude Code the role card out of sight,
        # as an appended system prompt, and the first prompt stays as short as it was typed.
        self.assertEqual((plan["card_delivery"], plan["card_inlined"]), ("system_prompt", False))
        self.assertEqual(plan["initial_prompt"], "Plan the release")
        flag, card, boundary, prompt = plan["agent_argv"][-4:]
        self.assertEqual((flag, boundary, prompt), ("--append-system-prompt", "--", "Plan the release"))
        self.assertTrue(card.startswith("[AH01 | Bus: " + plan["bus_dir"]))
        self.assertIn("You are the conductor", card)
        self.assertFalse(os.path.exists(self.state))

    def plan_run_id(self, *args, cwd=None, label="demo"):
        self.set_blocks([{"block_id": CONDUCTOR, "label": "ah01 · demo"}], layout(CONDUCTOR, [0, 0, 1, 1]), label)
        result = self.cli("--claude", *args, env=self.rex_env(AH01_DRY_RUN="1"), cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["run_id"]

    def test_name_names_the_run_and_the_dry_run_still_writes_nothing(self):
        for argv, slug in ((("--name", "Mein Finder-Projekt"), "mein-finder-projekt"),
                           (("--name=Umzug Mailserver",), "umzug-mailserver"),
                           (("--name", "Ein sehr langer Projektname für den Finder",), "ein-sehr-langer-projektname")):
            with self.subTest(argv=argv):
                self.assertRegex(self.plan_run_id(*argv), rf"^\d{{8}}-\d{{4}}-{slug}-[0-9a-f]{{4}}$")
        self.assertFalse(os.path.exists(self.state))

    def test_name_needs_a_real_name_and_belongs_to_the_conductor(self):
        for argv in (("--name", "zsh"), ("--name", ""), ("--name",), ("--worker", "builder", "--name", "Shop")):
            with self.subTest(argv=argv):
                result = self.cli("--claude", *argv, env=self.rex_env(AH01_DRY_RUN="1"))
                self.assertIn(result.returncode, (1, 2), result.stdout)
                self.assertTrue(result.stderr.strip())
        german = self.cli("--lang", "de", "--claude", "--name", "zsh", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertIn("braucht einen echten Namen", german.stderr)

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_a_home_or_projects_start_takes_the_tab_name_a_repo_start_the_repo_name(self):
        projects = os.path.join(self.home, "Projects")
        repo = os.path.join(projects, "my-repo")
        os.makedirs(os.path.join(repo, ".git"))
        self.assertRegex(self.plan_run_id(cwd=self.home, label="Server / Backup Plan"),
                         r"-server-backup-plan-[0-9a-f]{4}$")
        self.assertRegex(self.plan_run_id(cwd=projects, label="Mein Finder-Projekt"),
                         r"-mein-finder-projekt-[0-9a-f]{4}$")
        for label in ("zsh", "Terminal", "Window 1", "default"):
            with self.subTest(label=label):
                self.assertRegex(self.plan_run_id(cwd=self.home, label=label), r"-project-[0-9a-f]{4}$")
                self.assertRegex(self.plan_run_id(cwd=projects, label=label), r"-projects-[0-9a-f]{4}$")
        self.assertRegex(self.plan_run_id(cwd=repo, label="Server / Backup Plan"), r"-my-repo-[0-9a-f]{4}$")
        self.assertRegex(self.plan_run_id("--name", "Eigener Name", cwd=repo, label="Server"),
                         r"-eigener-name-[0-9a-f]{4}$")

    def test_help_documents_name_in_both_languages(self):
        for lang, fragment in (("en", "Names a new run (conductor start only)"),
                               ("de", "Benennt einen neuen Lauf (nur beim Dirigenten-Start)")):
            with self.subTest(lang=lang):
                result = self.cli("--lang", lang, "--help", env=self.rex_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("[--name TEXT]", result.stdout)
                self.assertIn("--name <TEXT>", result.stdout)
                self.assertIn(fragment, result.stdout)
                self.assertIn("projects/", result.stdout)

    def test_codex_conductor_without_a_hook_still_gets_the_card_in_front_of_the_prompt(self):
        result = self.cli("--codex", "Plan the release", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual((plan["card_delivery"], plan["card_inlined"]), ("inlined", True))
        self.assertIn("You are the conductor", plan["initial_prompt"])
        self.assertTrue(plan["initial_prompt"].endswith("\n\nPlan the release"))
        self.assertEqual(plan["agent_argv"][-1], plan["initial_prompt"])
        self.assertNotIn("--append-system-prompt", plan["agent_argv"])

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_start_takes_its_place_from_the_block_when_the_tab_has_moved(self):
        # The tab moved to another session after the shell got its environment: REX_SESSION and
        # REX_WINDOW_ID are left over, REX_BLOCK still names the block. The start asks Rex once.
        env = self.rex_env(AH01_DRY_RUN="1", REX_SESSION="session:before", REX_WINDOW_ID="window:before")
        plan = json.loads(self.cli("--claude", env=env).stdout)
        self.assertEqual((plan["rex_session"], plan["rex_window_id"], plan["rex_block"]),
                         (SESSION, WINDOW, CONDUCTOR))
        self.assertIn("--autostart=false whoami --json", self.calls())
        # Rex names another block (or nothing): the inherited values stay.
        self.set_whoami("block:other", session_id="session:x", window_id="window:x")
        plan = json.loads(self.cli("--claude", env=env).stdout)
        self.assertEqual((plan["rex_session"], plan["rex_window_id"]), ("session:before", "window:before"))

    def test_default_conductor_and_start_prompt_follow_config_and_language(self):
        result = self.cli("--lang", "de", env=self.rex_env(AH01_DRY_RUN="1"))
        plan = json.loads(result.stdout)
        self.assertEqual(plan["agent"], "claude")  # auto: agy is disabled, claude before codex
        self.assertEqual(plan["card_delivery"], "system_prompt")
        self.assertEqual(plan["initial_prompt"], protocol.START_PROMPTS["de"])
        self.assertEqual(plan["agent_argv"][-4], "--append-system-prompt")
        self.assertIn("Du bist der Dirigent", plan["agent_argv"][-3])
        self.assertEqual(plan["agent_argv"][-2:], ["--", protocol.START_PROMPTS["de"]])
        self.assertEqual(plan["role_env"]["AH01_LANG"], "de")

    def test_disabled_agent_is_refused(self):
        result = self.cli("--agy", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("enabled_agents", result.stderr)

    def test_registered_hook_keeps_the_prompt_short(self):
        from ah01 import installer
        installer.install_hooks_for("claude", launcher="/opt/tools/bin/ah01")
        plan = json.loads(self.cli("--claude", env=self.rex_env(AH01_DRY_RUN="1")).stdout)
        self.assertFalse(plan["card_inlined"])
        self.assertEqual(plan["card_delivery"], "hook")
        self.assertEqual(plan["initial_prompt"], protocol.START_PROMPTS["en"])
        self.assertNotIn("--append-system-prompt", plan["agent_argv"])

    def test_dry_run_never_opens_the_board_block(self):
        result = self.cli("--claude", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call.startswith("split") for call in self.calls()))
        self.assertFalse(os.path.exists(os.path.join(self.state, "boards")))


class BoardCommandTest(FlowCase):
    """`ah01 --board ...` in a Rex window that belongs to a run: the board is the run's board.md."""

    def test_board_commands_use_the_board_of_the_run_in_this_window(self):
        bus = self.make_run()
        board_file = self.write(os.path.join(bus, "board.md"), "# Board\n\n## Today\n- [ ] Build the cart ⟳\n")
        env = self.rex_env()
        self.assertEqual(self.cli("--board", "--path", env=env).stdout.strip(), board_file)
        added = self.cli("--board", "add", "-s", "Today", "Review", "the", "cart", env=env)
        self.assertEqual(added.returncode, 0, added.stderr)
        self.cli("--board", "add", "-s", "Questions", "Which currency?", env=env)
        with open(board_file, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text, "# Board\n\n## Today\n- [ ] Build the cart ⟳\n- [ ] Review the cart\n\n"
                               "## Questions\n- [ ] Which currency?\n")
        self.assertEqual(self.cli("--board", "check", "build", env=env).returncode, 0)
        listed = self.cli("--board", "list", env=env).stdout
        self.assertNotIn("Build the cart", listed)
        self.assertIn("- [ ] Review the cart", listed)
        self.assertEqual(self.calls(), [])   # the window is known from the environment: Rex is never asked

    def test_worker_and_conductor_reach_the_same_board_through_the_bus(self):
        bus = self.make_run()
        board_file = self.write(os.path.join(bus, "board.md"), "# Board\n")
        # A worker in the worker tab sits in another window and inherits the bus of its run.
        result = self.cli("--board", "--path", env={"BUS_DIR": bus, "REX_WINDOW_ID": "window:other"})
        self.assertEqual(result.stdout.strip(), board_file)

    def test_config_shows_the_board_settings(self):
        data = json.loads(self.cli("--config", "--json").stdout)
        self.assertEqual((data["board_auto_open"], data["board_editor_command"], data["board_viewer_command"]),
                         (True, [], []))
        text = self.cli("--config").stdout
        self.assertIn("live board:              built in, opens when a conductor starts", text)
        self.assertIn("board editor:            $VISUAL or $EDITOR, otherwise the system default", text)
        self.write(self.config_file, 'enabled_agents = ["claude"]\n[board]\nauto_open = false\n'
                                     'editor_command = ["code", "{file}"]\n')
        text = self.cli("--lang", "de", "--config").stdout
        self.assertIn("Live-Board:              eingebaut, von Hand zu öffnen (ah01 --board --open-pane)", text)
        self.assertIn("Board-Editor:            code {file}", text)
        self.write(self.config_file, '[board]\nviewer_command = ["glow", "{file}"]\n')
        self.assertIn("live board:              own viewer: glow {file}", self.cli("--config").stdout)

    def test_doctor_is_not_bothered_by_the_board_settings(self):
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n[quota]\nfetch_claude_usage = false\n'
                                     '[board]\nauto_open = false\neditor_command = ["nvim"]\n')
        result = self.cli("--doctor", "--json", env=self.rex_env())
        data = json.loads(result.stdout)
        self.assertEqual((result.returncode, data["failed"]), (0, []), result.stdout)
        self.assertEqual((data["config"]["board_auto_open"], data["config"]["board_editor_command"]),
                         (False, ["nvim"]))

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_doctor_knows_a_rex_terminal_by_its_block_and_never_starts_a_server(self):
        def rex_session(**env):
            result = self.cli("--doctor", "--json", env=dict({"FAKE_REX_DIR": self.fake, "FAKE_REX_LOG": self.log},
                                                             **env))
            data = json.loads(result.stdout)
            check = next(entry for entry in data["checks"] if entry["name"] == "rex_session")
            return data["rex"], check

        rex, check = rex_session(REX_BLOCK=CONDUCTOR)  # no REX_SESSION at all
        self.assertEqual((rex["in_session"], rex["verified"]), (True, True))
        self.assertEqual((check["status"], check["detail"]), ("ok", "Running inside a Rex session."))
        self.assertEqual(self.calls(), ["--autostart=false whoami --json"], "one question, and it starts no server")
        rex, check = rex_session(REX_SESSION=SESSION)
        self.assertEqual((rex["in_session"], rex["verified"], check["status"]), (True, True, "ok"))
        # The variables are left over, the running server does not know the block.
        self.set_whoami("")
        rex, check = rex_session(REX_BLOCK="block:gone")
        self.assertEqual((rex["in_session"], rex["verified"], check["status"]), (True, False, "info"))
        self.assertIn("does not know its block", check["detail"])
        # Outside of Rex the server is not asked at all.
        os.unlink(self.log)
        rex, check = rex_session()
        self.assertEqual((rex["in_session"], rex["verified"], check["status"]), (False, None, "info"))
        self.assertEqual(self.calls(), [])


class WorkerVerbTest(FlowCase):
    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_spawn_dry_run_builds_the_split_and_the_worker_command(self):
        bus = self.make_run()
        result = self.cli("--spawn", "builder", "--kind", "codex", "--effort", "high", "--prompt", "▶ Build the cart",
                          env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        pane = json.loads(result.stdout)["result"]["worker"]
        argv = pane["host_argv"]
        self.assertTrue(pane["dry_run"])
        self.assertEqual(argv[:2], ["rex", "split"])
        for word in ("--focus=false", "--keep-open", "--label", "builder", "--split=right"):
            self.assertIn(word, argv)
        command = argv[argv.index("--") + 1:]
        self.assertEqual(command[1:5], ["--worker", "builder", "--kind", "codex"])
        self.assertEqual(command[command.index("--bus") + 1], bus)
        self.assertEqual(command[-1], "▶ Build the cart")
        self.assertEqual(runs.read_registry(bus), {})  # a dry run registers nothing
        self.assertFalse(any(call.startswith("split") for call in self.calls()))

    def test_codex_reviewer_dry_run_with_hooks_off_inlines_the_review_card(self):
        # The hook is registered, but Codex will not run it: the launcher has to deliver the whole
        # reviewer card, with both acceptance markers, in front of the first prompt.
        from ah01 import installer
        bus = self.make_run()
        installer.install_hooks_for("codex", launcher="/opt/tools/bin/ah01")
        toml = os.path.join(installer.codex_home(), "config.toml")
        self.write(os.path.join(bus, "task-check.md"), "# Review\nROLE: reviewer\nAgainst task-builder.md\n")
        argv = ("--worker", "check", "--kind", "codex", "--bus", bus, "--", "▶ Review the cart")
        for text in ("[features]\nhooks = false\n", "[other]\nx = 1\n"):
            self.write(toml, text)
            result = self.cli(*argv, env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=WORKER))
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            self.assertIs(plan["card_inlined"], True, text)
            self.assertEqual(plan["card_delivery"], "inlined", text)
            self.assertEqual((plan["agent"], plan["worker_name"]), ("codex", "check"))
            prompt = plan["initial_prompt"]
            self.assertTrue(prompt.startswith("[WORKER check | Task: "), text)
            self.assertIn("[REVIEW MODE]", prompt, text)
            self.assertIn("against the user's verbatim task, brief.md, task-builder.md and decisions.md", prompt, text)
            self.assertIn("line 1 reads exactly STATUS: APPROVED or STATUS: REVISION NEEDED,", prompt, text)
            self.assertEqual(plan["agent_argv"][-1], prompt, "the card really is what Codex is started with")
        german = json.loads(self.cli("--lang", "de", *argv, env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=WORKER)).stdout)
        self.assertIn("Zeile 1 lautet exakt STATUS: ABGENOMMEN oder STATUS: NACHBESSERUNG NÖTIG,", german["initial_prompt"])
        self.write(toml, "[features]\nhooks = true\n")
        plan = json.loads(self.cli(*argv, env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=WORKER)).stdout)
        self.assertIs(plan["card_inlined"], False)
        self.assertEqual(plan["card_delivery"], "hook")
        self.assertEqual(plan["initial_prompt"], "▶ Review the cart")

    def test_claude_worker_dry_run_without_a_hook_keeps_the_prompt_short(self):
        bus = self.make_run()
        self.write(os.path.join(bus, "task-check.md"), "# Review\nROLE: reviewer\nAgainst task-builder.md\n")
        self.set_whoami(WORKER)
        result = self.cli("--worker", "check", "--kind", "claude", "--bus", bus, "--", "▶ Review the cart",
                          env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=WORKER))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertEqual((plan["card_delivery"], plan["card_inlined"], plan["initial_prompt"]),
                         ("system_prompt", False, "▶ Review the cart"))
        flag, card, boundary, prompt = plan["agent_argv"][-4:]
        self.assertEqual((flag, boundary, prompt), ("--append-system-prompt", "--", "▶ Review the cart"))
        self.assertTrue(card.startswith("[WORKER check | Task: "))
        self.assertIn("line 1 reads exactly STATUS: APPROVED or STATUS: REVISION NEEDED,", card)

    def test_spawn_needs_a_run_and_refuses_reserved_names(self):
        without_run = self.cli("--spawn", "builder", "--kind", "codex", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(without_run.returncode, 1)
        self.assertTrue(without_run.stderr.startswith("Error: There is no run for this window"), without_run.stderr)
        self.assertNotIn("Traceback", without_run.stderr, "a host error is a message, never a traceback")
        self.assertEqual(len(without_run.stderr.splitlines()), 1)
        self.make_run()
        reserved = self.cli("--spawn", "board", "--kind", "codex", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(reserved.returncode, 2)

    def test_spawn_refuses_a_number_as_name_before_it_asks_rex_for_a_split(self):
        self.make_run()
        for lang, name, extra, dry, phrase in (
                ("en", "1", (), {}, "is just a number"),
                ("en", "42", ("--worktree",), {"AH01_DRY_RUN": "1"}, "is just a number"),
                ("de", "007", ("--worktree",), {}, "ist nur eine Nummer"),
                ("de", "2", ("--prompt", "▶ Build the cart"), {"AH01_DRY_RUN": "1"}, "ist nur eine Nummer")):
            with self.subTest(lang=lang, name=name, extra=extra, dry=dry):
                result = self.cli("--lang", lang, "--spawn", name, "--kind", "codex", *extra, env=self.rex_env(**dry))
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertIn(phrase, result.stderr)
                self.assertIn("audit-web", result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual([call for call in self.calls() if "split" in call], [])

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_list_read_and_watch_see_a_registered_worker(self):
        bus = self.make_run()
        self.set_blocks([{"block_id": CONDUCTOR, "label": "ah01 · demo"}, {"block_id": WORKER, "label": "builder"}],
                        {"split": {"before": layout(CONDUCTOR, [0, 0, 0.65, 1]),
                                   "after": layout(WORKER, [0.65, 0, 0.35, 1])}})
        self.write(runs.runtime_path(bus, "workers.json"), json.dumps(
            {WORKER: {"name": "builder", "agent": "codex", "block_id": WORKER, "window_id": WINDOW}}))
        listed = json.loads(self.cli("--list", env=self.rex_env()).stdout)["result"]
        self.assertEqual(listed["bus_dir"], bus)
        self.assertEqual([(w["name"], w["agent"], w["agent_status"]) for w in listed["agents"]],
                         [("builder", "codex", "idle")])
        self.assertEqual(listed["agents"][0]["context_status"], "unknown")  # never an estimate

        read = self.cli("--read", "builder", "--lines", "2", env=self.rex_env())
        self.assertEqual(read.stdout.splitlines(), ["line two", "›"])

        # A result file whose first line is a German question wakes the watch at once.
        self.write(os.path.join(bus, "result-builder.md"), "RÜCKFRAGE\nWelcher Port?\n")
        os.utime(os.path.join(bus, "result-builder.md"), (time.time() - 60, time.time() - 60))
        watch = self.cli("--watch", "--timeout", "5", env=self.rex_env(AH01_WATCH_INTERVAL="0.05", AH01_WATCH_DIRECT="1"))
        self.assertEqual(watch.returncode, 0, watch.stderr)
        event = json.loads(watch.stdout)
        self.assertEqual(event["outcome"], "event")
        self.assertEqual([(tr["name"], tr["type"]) for tr in event["triggers"]], [("builder", "question")])

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_old_handover_record_of_a_closed_block_is_cleared_by_one_command(self):
        # A run from before the fix: previous-conductor.json still names a conductor block the user closed
        # long ago. One --handover-check, --close or --watch clears it without an error; a Rex that does
        # not answer the block list keeps it.
        bus = self.make_run()
        record = runs.runtime_path(bus, runs.PREVIOUS_CONDUCTOR_FILE)
        old = "block:0ld"

        def legacy():
            runs.write_atomic(record, json.dumps({"conductor_block_id": old, "session_id": SESSION,
                                                  "handover_file": os.path.join(bus, "handover.md")}))

        legacy()
        kept = self.cli("--handover-check", "--json", env=self.rex_env())   # no block list: a Rex hiccup
        self.assertEqual(kept.returncode, 1, kept.stderr)
        self.assertFalse(json.loads(kept.stdout)["already_closed"])
        self.assertTrue(os.path.exists(record))
        self.write(os.path.join(self.fake, "blocks.txt"), CONDUCTOR + "\n" + WORKER + "\n")
        check = self.cli("--handover-check", "--json", env=self.rex_env())
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertTrue(json.loads(check.stdout)["already_closed"])
        self.assertFalse(os.path.exists(record))
        legacy()
        close = self.cli("--close", old, env=self.rex_env())
        self.assertEqual(close.returncode, 0, close.stderr)
        self.assertEqual(json.loads(close.stdout)["already_closed"], [old])
        self.assertFalse(any("block close" in call for call in self.calls()))
        self.assertFalse(os.path.exists(record))
        legacy()
        watch = self.cli("--watch", "--timeout", "1", env=self.rex_env(AH01_WATCH_INTERVAL="0.05",
                                                                       AH01_WATCH_DIRECT="1"))
        self.assertEqual(watch.returncode, 2, watch.stderr)
        out = json.loads(watch.stdout)
        self.assertEqual((out["outcome"], out["triggers"]), ("no_workers", []))
        self.assertNotIn("old_conductor_open", out)
        self.assertFalse(os.path.exists(record))

    def test_close_never_touches_the_conductor(self):
        self.make_run()
        result = self.cli("--close", CONDUCTOR, env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 1)
        self.assertFalse(any("block close" in call for call in self.calls()))

    def test_quota_honours_the_config(self):
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n[quota_limits]\nclaude = 55\n'
                                     '[quota]\nfetch_claude_usage = false\n')
        quota = json.loads(self.cli("--quota", env=self.rex_env()).stdout)
        self.assertEqual(quota["agy"], {"enabled": False})
        self.assertEqual((quota["claude"]["enabled"], quota["claude"]["threshold_percent"]), (True, 55))
        self.assertEqual(quota["codex"]["threshold_percent"], 85)
        # The 5 hour window: its default limit, and nothing measured in this empty HOME.
        for kind in ("claude", "codex"):
            self.assertEqual((quota[kind]["session_percent"], quota[kind]["session_reset_at"],
                              quota[kind]["session_threshold_percent"], quota[kind]["rate_limit_reached"]),
                             (None, None, 90, False), kind)
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n[session_limits]\nclaude = 80\n'
                                     'codex = "none"\n[quota]\nfetch_claude_usage = false\n')
        quota = json.loads(self.cli("--quota", env=self.rex_env()).stdout)
        self.assertEqual((quota["claude"]["session_threshold_percent"], quota["codex"]["session_threshold_percent"]),
                         (80, None))

    def test_successor_rejects_invalid_options_even_without_rex(self):
        for args, error in ((["--bad"], "Unknown option"), (["--agent", "bad"], "Invalid agent"),
                            (["--agy"], "not enabled"), (["--effort", "bad"], "Invalid --effort")):
            with self.subTest(args=args):
                result = self.cli("--successor", *args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(error, result.stderr)

    def test_successor_dry_run(self):
        bus = self.make_run()
        self.write(os.path.join(bus, "handover.md"), "# handover\n")
        runs.update_manifest(bus, agent="codex", model="test-model", effort="high")
        result = self.cli("--successor", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)["result"]
        command = plan["host_argv"][plan["host_argv"].index("--") + 1:]
        self.assertEqual(command[command.index("--handover") + 1], os.path.join(bus, "handover.md"))
        self.assertEqual(command[1:7], ["--agent", "codex", "--model", "test-model", "--effort", "high"])
        self.assertIn("--focus=true", plan["host_argv"])
        german_alias = self.cli("--nachfolger", "--agent", "claude", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(german_alias.returncode, 0, german_alias.stderr)

    def test_solo_successor_and_team_commands(self):
        bus = self.make_run()
        runs.update_manifest(bus, mode="solo", agent="codex", model="custom", effort="high", memory_disabled=True)
        path = self.write(os.path.join(bus, "handover.md"), "Focus")
        self.write(os.path.join(bus, "decisions.md"), "Switch to a team")
        env = self.rex_env(AH01_DRY_RUN="1", AH01_SOLO="1", AH01_AGENT="codex")
        for options, expected in (([], ["codex", "--solo", "--model", "custom", "--effort", "high"]),
                                  (["--team"], ["claude"]),
                                  (["--team", "--codex"], ["codex", "--model", "custom", "--effort", "high"])):
            result = self.cli("--successor", *options, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            argv = json.loads(result.stdout)["result"]["host_argv"]
            self.assertEqual(argv[argv.index("--agent") + 1:], expected + ["--no-memory", "--bus", bus,
                                                                         "--handover", path])
        self.assertEqual(runs.read_manifest(bus)["mode"], "solo")
        self.assertFalse(os.path.exists(runs.runtime_path(bus, "previous-conductor.json")))

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_successor_after_a_tab_move_splits_in_the_session_and_run_of_today(self):
        # The case of the review: the tab moved, REX_SESSION and REX_WINDOW_ID are left over, the old
        # and the new window each have a binding of their own, and no BUS_DIR is inherited. The
        # successor used to be planned for the old session and with the handover of the old run.
        today = self.make_run()                                           # bound to WINDOW
        old_id, old = runs.create_run(self.state, "before")
        runs.write_manifest(old, {"run_id": old_id})
        runs.write_binding(self.state, "window:before", old_id, old, "session:before")
        for bus in (today, old):
            self.write(os.path.join(bus, "handover.md"), "# handover\n")
        env = self.rex_env(AH01_DRY_RUN="1", REX_SESSION="session:before", REX_WINDOW_ID="window:before")
        self.assertNotIn("BUS_DIR", env)
        result = self.cli("--successor", "--claude", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)["result"]
        argv = plan["host_argv"]
        self.assertEqual(argv[argv.index("-s") + 1], SESSION, "the split goes to the session the block is in today")
        self.assertEqual(argv[argv.index("-b") + 1], CONDUCTOR)
        self.assertNotIn("session:before", argv)
        command = argv[argv.index("--") + 1:]
        self.assertEqual(command[command.index("--bus") + 1], today)
        self.assertEqual(command[command.index("--handover") + 1], os.path.join(today, "handover.md"))
        self.assertEqual(plan["handover_file"], os.path.join(today, "handover.md"))
        self.assertIn("--autostart=false whoami --json", self.calls())
        # An inherited BUS_DIR names the run explicitly: it stays, whatever window the block is in.
        result = self.cli("--successor", "--claude", env=dict(env, BUS_DIR=old))
        argv = json.loads(result.stdout)["result"]["host_argv"]
        command = argv[argv.index("--") + 1:]
        self.assertEqual((argv[argv.index("-s") + 1], command[command.index("--bus") + 1]), (SESSION, old))
        # Rex does not know the block (or names another one): nothing of the inherited place is replaced.
        self.set_whoami("block:other", session_id="session:x", window_id="window:x")
        argv = json.loads(self.cli("--successor", "--claude", env=env).stdout)["result"]["host_argv"]
        command = argv[argv.index("--") + 1:]
        self.assertEqual((argv[argv.index("-s") + 1], command[command.index("--bus") + 1]), ("session:before", old))

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_list_after_a_tab_move_names_the_window_and_the_run_of_today(self):
        # The case of the recheck: two bindings, left-over REX_SESSION and REX_WINDOW_ID, no BUS_DIR.
        # `--list` answered with exit 0 and named the old window and the old run.
        today = self.make_run()                                           # bound to WINDOW
        old_id, old = runs.create_run(self.state, "before")
        runs.write_manifest(old, {"run_id": old_id})
        runs.write_binding(self.state, "window:before", old_id, old, "session:before")
        self.write(runs.runtime_path(today, "workers.json"), json.dumps(
            {WORKER: {"name": "builder", "agent": "codex", "block_id": WORKER, "window_id": WINDOW}}))
        self.set_blocks([{"block_id": CONDUCTOR, "label": "ah01 · demo"}, {"block_id": WORKER, "label": "builder"}],
                        {"split": {"before": layout(CONDUCTOR, [0, 0, 0.6, 1]), "after": layout(WORKER, [0.6, 0, 0.4, 1])}})
        env = self.rex_env(REX_SESSION="session:before", REX_WINDOW_ID="window:before")
        result = self.cli("--list", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        listed = json.loads(result.stdout)["result"]
        self.assertEqual((listed["window_id"], listed["bus_dir"]), (WINDOW, today))
        self.assertEqual([(agent["name"], agent["block_id"], agent["window_id"]) for agent in listed["agents"]],
                         [("builder", WORKER, WINDOW)])
        self.assertNotIn("before", result.stdout)
        # With an inherited BUS_DIR the run stays the one that was named, the window is still corrected.
        listed = json.loads(self.cli("--list", env=dict(env, BUS_DIR=old)).stdout)["result"]
        self.assertEqual((listed["window_id"], listed["bus_dir"]), (WINDOW, old))
        # Without a move nothing changes: the place of the environment, the run of its window.
        listed = json.loads(self.cli("--list", env=self.rex_env()).stdout)["result"]
        self.assertEqual((listed["window_id"], listed["bus_dir"]), (WINDOW, today))

    def test_handover_check_aliases_answer_without_a_predecessor(self):
        self.make_run()
        for verb in ("--handover-check", "--handoff-check"):
            result = self.cli(verb, "--json", env=self.rex_env())
            self.assertEqual(result.returncode, 1, verb)
            check = json.loads(result.stdout)
            self.assertFalse(check["ready_to_close"])
            self.assertFalse(check["needs_takeover"])
            self.assertEqual(check["takeover_note"], "")

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_park_and_resume_dry_run_never_stop_or_send(self):
        self.make_run()
        self.fake_bin("ps", "#!/bin/sh\nexit 0\n")
        park = self.cli("--park", "--dry-run", "--json", env=self.rex_env())
        calls = self.calls()
        self.assertFalse(any("server stop" in call for call in calls), calls)
        self.assertFalse(os.path.exists(os.path.join(self.state, "park")))
        if park.returncode == 0:
            self.assertTrue(json.loads(park.stdout)["dry_run"])
        self.set_blocks([{"block_id": CONDUCTOR, "flavor": "com.superlogical.terminal"}],
                        layout(CONDUCTOR, [0, 0, 1, 1]))
        resume = self.cli("--resume-all", "--dry-run", "--json", env=self.rex_env())
        self.assertEqual(resume.returncode, 0, resume.stderr)
        report = json.loads(resume.stdout)
        self.assertEqual((report["source"], report["blocks"][0]["status"]), ("live", "already_running"))
        self.assertTrue(all("--autostart=false" in call for call in self.calls()))
        self.assertFalse(any(" send" in call for call in self.calls()))
        self.assertFalse(os.path.exists(os.path.join(self.state, "park")))


class ConductorModelLockTest(FlowCase):
    """The incident through the real command line: a conductor that ran gemini-4-neon-xhigh, started
    without --model, must never hand over to a successor on the client's changing default model."""

    def setUp(self):
        super().setUp()
        self.fake_bin("agy")
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "codex"]\n[quota]\nfetch_claude_usage = false\n')

    def bind_transcript(self, bus, agent, *objs):
        path = self.write(os.path.join(self.tmp, f"{agent}-transcript.jsonl"),
                          "".join(json.dumps(obj) + "\n" for obj in objs))
        entry = runs.ctx_entry(agent, "conductor", "", CONDUCTOR, "s1", transcript_path=path)
        runs.write_atomic(runs.ctx_path(bus, runs.ctx_key("conductor", "", CONDUCTOR)), json.dumps(entry))
        return path

    def successor_command(self, *args, **env):
        result = self.cli("--successor", *args, env=self.rex_env(AH01_DRY_RUN="1", **env))
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)["result"]
        return plan, plan["host_argv"][plan["host_argv"].index("--") + 1:]

    def test_successor_passes_the_model_the_agy_predecessor_really_ran(self):
        bus = self.make_run()
        self.write(os.path.join(bus, "handover.md"), "# handover\n")
        runs.update_manifest(bus, agent="agy", model=None, effort=None)
        self.bind_transcript(bus, "agy", {"type": "USER_INPUT", "content": "go"},
                             {"type": "PLANNER_RESPONSE", "model": "gemini-helium-medium"},
                             {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-xhigh"})
        plan, command = self.successor_command(AH01_AGENT="agy", AH01_EFFORT="medium")
        self.assertEqual(command[1:5], ["--agent", "agy", "--model", "gemini-4-neon-xhigh"])
        self.assertNotIn("--effort", command, "the full agy name carries the level, no stale effort on top")
        self.assertEqual((plan["model"], plan["model_source"]), ("gemini-4-neon-xhigh", "transcript"))
        self.assertFalse(os.path.exists(runs.runtime_path(bus, "previous-conductor.json")))

    def test_solo_handover_keeps_xhigh_through_both_stages_up_to_the_client_command(self):
        # The case of the review: a Solo run started with gemini-helium and effort medium, switched by hand
        # to gemini-4-neon-xhigh. --successor plans --model gemini-4-neon-xhigh without --effort; the start
        # of the successor (the planned launcher command, with its handover permission) used to put the
        # old medium back on top and start gemini-4-neon-medium.
        target = "block:new"
        for team in (False, True):
            with self.subTest(team=team):
                bus = self.make_run()
                handover = self.write(os.path.join(bus, "handover.md"), "# handover\n")
                self.write(os.path.join(bus, "decisions.md"), "Switch to a team\n")
                manifest = runs.update_manifest(bus, mode="solo", agent="agy", model="gemini-helium",
                                                effort="medium", conductor_block_id=CONDUCTOR)
                self.bind_transcript(bus, "agy", {"type": "USER_INPUT", "content": "go"},
                                     {"type": "PLANNER_RESPONSE", "model": "gemini-helium-medium"},
                                     {"type": "USER_INPUT", "content": "more"},
                                     {"type": "PLANNER_RESPONSE", "model": "gemini-4-neon-xhigh"})
                plan, command = self.successor_command(*(["--team"] if team else []), AH01_SOLO="1",
                                                       AH01_AGENT="agy", AH01_MODEL="gemini-helium",
                                                       AH01_EFFORT="medium")
                self.assertEqual(command[command.index("--model") + 1], "gemini-4-neon-xhigh")
                self.assertNotIn("--effort", command)
                self.assertEqual(("--solo" in command), not team)
                # Stage 2: the successor block runs exactly the planned launcher command.
                runs.write_atomic(runs.runtime_path(bus, "previous-conductor.json"), json.dumps({
                    "conductor_block_id": CONDUCTOR, "session_id": SESSION, "handover_file": handover,
                    "source_mode": "solo", "target_mode": "team" if team else "solo", "target_agent": "agy",
                    "conductor_pid": manifest.get("conductor_pid"), "target_block_id": target}))
                self.set_whoami(target)
                result = self.cli(*command[1:], env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=target))
                self.set_whoami(CONDUCTOR)
                self.assertEqual(result.returncode, 0, result.stderr)
                start = json.loads(result.stdout)
                argv = start["agent_argv"]
                self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-xhigh")
                self.assertNotIn("--effort", argv)
                self.assertNotIn("gemini-4-neon-medium", argv)
                self.assertEqual((start["model"], start["effort"]), ("gemini-4-neon-xhigh", None))
                self.assertEqual(start["mode"], "team" if team else "solo")

    def test_successor_of_a_claude_conductor_and_a_switch_to_agy(self):
        bus = self.make_run()
        self.write(os.path.join(bus, "handover.md"), "# handover\n")
        self.bind_transcript(bus, "claude", {"type": "assistant", "effort": "high",
                                             "message": {"role": "assistant", "model": "claude-opus-5-5"}})
        _, command = self.successor_command()
        self.assertEqual(command[1:7], ["--agent", "claude", "--model", "claude-opus-5-5", "--effort", "high"])
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "codex"]\n[quota]\nfetch_claude_usage = false\n'
                                     '[conductor_models]\nagy = "gemini-4-neon-xhigh"\n')
        _, command = self.successor_command("--agy")
        self.assertEqual(command[1:5], ["--agent", "agy", "--model", "gemini-4-neon-xhigh"])
        self.assertNotIn("--effort", command)

    def test_a_blocked_model_never_starts_by_name_or_alias(self):
        bus = self.make_run()
        self.write(os.path.join(bus, "handover.md"), "# handover\n")
        self.write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "cache", "model-catalog", "a-cc.json"), json.dumps(
            {"fetchedAt": 1, "catalog": {"config": {"models": [{"id": "alpha-1-0"}, {"id": "beta-2-0"}],
             "provider_alias_targets": {"opus": {"default": "alpha-1-0"}, "sonnet": {"default": "beta-2-0"}}}}}))
        self.write(self.config_file, '[quota]\nfetch_claude_usage = false\n[blocked_models]\nclaude = "alpha-1-0"\n')
        for args in (["--spawn", "scout", "--claude"], ["--successor", "--claude"], ["--claude"], ["--solo", "--claude"]):
            for model, code in (("alpha-1-0", 2), ("opus", 2), ("sonnet", 0), ("alpha-1-1", 0)):
                with self.subTest(args=args, model=model):
                    if sys.platform == "win32" and args[0] == "--spawn" and code == 0:
                        self.skipTest("requires the executable /bin/sh Rex stub and its process output")
                    result = self.cli(*args, "--model", model, env=self.rex_env(AH01_DRY_RUN="1"))
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual("[blocked_models]" in result.stderr, code == 2, result.stderr)

    @unittest.skipIf(sys.platform == "win32", "requires the executable /bin/sh Rex stub and its process output")
    def test_fresh_conductor_gets_the_configured_model_and_a_worker_does_not(self):
        self.write(self.config_file, 'enabled_agents = ["agy", "claude", "codex"]\n[quota]\nfetch_claude_usage = false\n'
                                     '[conductor_models]\nagy = "gemini-4-neon-xhigh"\nclaude = "opus"\n'
                                     '[conductor_efforts]\nclaude = "xhigh"\n')
        for args, flags in ((["--agy"], ["--model", "gemini-4-neon-xhigh"]),
                            (["--claude"], ["--model", "opus", "--effort", "xhigh"]),
                            (["--solo", "--claude", "go"], ["--model", "opus", "--effort", "xhigh"]),
                            (["--claude", "--model", "sonnet"], ["--model", "sonnet", "--effort", "xhigh"])):
            with self.subTest(args=args):
                result = self.cli(*args, env=self.rex_env(AH01_DRY_RUN="1"))
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertEqual(plan["agent_argv"][1:1 + len(flags)], flags)
        bus = self.make_run()
        self.write(os.path.join(bus, "task-scout.md"), "# Look around\nROLE: scout\n")
        for kind in ("agy", "claude"):
            with self.subTest(worker=kind):
                result = self.cli("--worker", "scout", "--kind", kind, "--bus", bus, "--", "▶ go",
                                  env=self.rex_env(AH01_DRY_RUN="1", REX_BLOCK=WORKER))
                self.assertEqual(result.returncode, 0, result.stderr)
                plan = json.loads(result.stdout)
                self.assertEqual((plan["worker_mode"], plan["model"], plan["effort"]), (True, None, None))
                self.assertNotIn("--model", plan["agent_argv"])
        spawn = self.cli("--spawn", "scout", "--kind", "claude", "--prompt", "▶ go", env=self.rex_env(AH01_DRY_RUN="1"))
        self.assertEqual(spawn.returncode, 0, spawn.stderr)
        argv = json.loads(spawn.stdout)["result"]["worker"]["host_argv"]
        self.assertNotIn("--model", argv[argv.index("--") + 1:])


if __name__ == "__main__":
    unittest.main()
