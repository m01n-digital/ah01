"""[blocked_models] where it counts (--models, --spawn, --successor, a start) and `ah01 --models --check`.

Every model name here is made up. Only the aliases (opus, sonnet) are the real ones of Claude Code, because
the code knows them by name.
"""
import contextlib
import io
import json
import os
import time
import unittest
from unittest import mock

from tests.test_core import CoreCase, FakeAdapter

from ah01 import config, core, models_check, runs


class ModelCase(CoreCase):
    """Catalogs of all agents in the private home, a run and helpers to call the real command line."""

    def setUp(self):
        super().setUp()
        _, self.bus = self.make_run()
        os.environ["BUS_DIR"] = self.bus
        self.snapshot = os.path.join(self.state, "models-snapshot.json")
        self.claude({"alpha-1-0": "", "beta-2-0": ""}, {"opus": "alpha-1-0", "sonnet": "beta-2-0"})
        self.codex({"gamma-6.2-pro": "", "delta-3": ""})
        self.agy("eps-1-0-low", "eps-1-0-high", "zeta-lead")

    def configure(self, text):
        super().configure(text)
        config._cache.clear()

    def claude(self, models, aliases=None, hidden=(), fetched=1_700_000_000_000):
        entries = [{"id": slug, "section": "main", "description": text} for slug, text in models.items()]
        entries += [{"id": slug, "section": "overflow"} for slug in hidden]
        self.write(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "cache", "model-catalog", "a-cc.json"), json.dumps(
            {"fetchedAt": fetched, "catalog": {"surface": "cc", "config": {"models": entries, "provider_alias_targets": {
                alias: {"default": target} for alias, target in (aliases or {}).items()}}}}))

    def codex(self, models, **hidden):
        entries = [{"slug": slug, "description": text, "visibility": "list"} for slug, text in models.items()]
        entries += [{"slug": slug.replace("_", "-"), "visibility": "hide"} for slug in hidden]
        self.write(os.path.join(os.environ["CODEX_HOME"], "models_cache.json"),
                   json.dumps({"fetched_at": "2026-01-02T03:04:05.123456Z", "models": entries}))

    def agy(self, *slugs, age=0):
        runs.write_atomic(core.runtime(self.bus, "models-cache.json"), json.dumps(
            {"fetched_at": time.time() - age, "models": [{"slug": slug, "display_name": slug} for slug in slugs]}))

    def main(self, *argv):
        """core.main in this process. Returns (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = core.main(list(argv), adapter=FakeAdapter(self.bus))
        return code, out.getvalue(), err.getvalue()

    def check(self, *argv, code=0):
        got, out, err = self.main("--models", "--check", "--json", *argv)
        self.assertEqual(got, code, err)
        return json.loads(out)


class BlockedModelsReport(ModelCase):
    def slugs(self, kind):
        return [model["slug"] for model in core.models_report(self.bus)[kind]["models"]]

    def test_without_blocks_the_report_is_the_plain_catalog(self):
        self.assertEqual(core.models_report(self.bus), core.model_catalogs(config.load(), self.bus))
        self.assertFalse(any("blocked" in block for block in core.models_report(self.bus).values()))

    def test_blocked_models_and_their_aliases_are_gone_until_the_alias_moves_on(self):
        self.configure('[blocked_models]\nclaude = "alpha-1-0"\n')
        report = core.models_report(self.bus)
        self.assertEqual([m["slug"] for m in report["claude"]["models"]], [
            "beta-2-0", *(alias for alias in core.CLAUDE_ALIASES if alias != "opus")])
        self.assertEqual(report["claude"]["aliases"], {"sonnet": "beta-2-0"})
        self.assertEqual(report["claude"]["blocked"], ["alpha-1-0"])
        self.assertNotIn("blocked", report["codex"])
        self.claude({"alpha-1-1": "", "alpha-1-0": ""}, {"opus": "alpha-1-1"})
        report = core.models_report(self.bus)["claude"]
        self.assertEqual(report["aliases"], {"opus": "alpha-1-1"})
        self.assertIn("opus", [m["slug"] for m in report["models"]])
        self.assertNotIn("alpha-1-0", [m["slug"] for m in report["models"]])

    def test_a_blocked_alias_name_hides_only_the_alias(self):
        self.configure('[blocked_models]\nclaude = "opus"\n')
        report = core.models_report(self.bus)["claude"]
        self.assertIn("alpha-1-0", [m["slug"] for m in report["models"]])
        self.assertNotIn("opus", [m["slug"] for m in report["models"]] + list(report["aliases"]))

    def test_agy_levels_codex_and_pi(self):
        self.write(os.path.join(self.home, ".pi", "agent", "models.json"), json.dumps(
            {"providers": {"local": {"models": [{"id": "eta:8b"}, {"id": "theta:8b"}]}}}))
        self.configure('[pi]\n[blocked_models]\nagy = "eps-1-0"\ncodex = "delta-3"\npi = "eta:8b"\n')
        report = core.models_report(self.bus)
        self.assertEqual([m["slug"] for m in report["agy"]["models"]], ["zeta-lead"])
        self.assertEqual(report["agy"]["families"], {})
        self.assertEqual(self.slugs("codex"), ["gamma-6.2-pro"])
        self.assertEqual(self.slugs("pi"), ["local/theta:8b"])
        self.configure('[blocked_models]\nagy = "eps-1-0-high"\n')
        self.assertEqual(core.models_report(self.bus)["agy"]["families"], {"eps-1-0": ["low"]})
        self.agy("eps-1-0-high")
        report = core.models_report(self.bus)["agy"]
        self.assertEqual((report["models"], report["families"]), ([], {}), "never the built-in families instead")


class BlockedStart(ModelCase):
    def setUp(self):
        super().setUp()
        os.environ["AH01_DRY_RUN"] = "1"
        self.adapter = FakeAdapter(self.bus)
        self.blocks = ('[blocked_models]\nclaude = "alpha-1-0"\nagy = "eps-1-0-high"\ncodex = "delta-3"\n'
                       'pi = "eta:8b"\n')
        self.configure(self.blocks)

    def refused(self, func, *args):
        with self.assertRaises(core.UsageError) as caught:
            self.run_json(func, *args)
        self.assertEqual(caught.exception.code, 2)
        for part in ("[blocked_models]", "config.toml", "ah01 --models", "--model "):
            self.assertIn(part, str(caught.exception))
        return str(caught.exception)

    def start(self, *argv):
        kind, opts = core.parse_start(list(argv), "ah01")
        with mock.patch.dict(os.environ):
            os.environ.pop("BUS_DIR", None)
            return core.start(FakeAdapter(), "ah01", opts)

    def test_spawn_refuses_before_anything_is_split(self):
        for args, shown in ((["--claude", "--model", "alpha-1-0"], "alpha-1-0"),
                            (["--claude", "--model", "opus"], "opus (alpha-1-0)"),
                            (["--claude", "--model", "opus[1m]"], "opus[1m] (alpha-1-0)"),
                            (["--codex", "--model", "DELTA-3"], "DELTA-3"),
                            (["--agy", "--model", "eps-1-0-high"], "eps-1-0-high"),
                            (["--agy", "--model", "eps-1-0", "--effort", "xhigh"], "eps-1-0 (eps-1-0-high)")):
            for dry in ("1", "0"):
                with self.subTest(args=args, dry=dry), mock.patch.dict(os.environ, AH01_DRY_RUN=dry):
                    self.assertIn(shown, self.refused(core.cmd_spawn, self.adapter, "ah01", ["w", *args]))
        self.assertEqual(self.adapter.spawned, [])

    def test_spawn_lets_everything_else_through(self):
        for args in (["--claude"], ["--claude", "--model", "alpha-1-1"], ["--claude", "--model", "sonnet"],
                     ["--agy", "--model", "eps-1-0", "--effort", "low"], ["--agy", "--model", "eps-1-1-high"],
                     ["--codex", "--model", "delta-3.1"], ["--codex", "--model", "alpha-1-0"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_json(core.cmd_spawn, self.adapter, "ah01", ["w", *args])[0], 0)
        self.claude({"alpha-1-1": ""}, {"opus": "alpha-1-1"})
        self.assertEqual(self.run_json(core.cmd_spawn, self.adapter, "ah01", ["w", "--claude", "--model", "opus"])[0], 0)

    def test_pi_with_and_without_provider_and_as_default_model(self):
        self.write(os.path.join(self.home, ".pi", "agent", "models.json"), json.dumps(
            {"providers": {"local": {"models": [{"id": "eta:8b"}, {"id": "theta:8b"}]}}}))
        self.configure('enabled_agents = ["claude", "pi"]\n[pi]\ndefault_model = "local/eta:8b"\n' + self.blocks)
        for args in ([], ["--model", "eta:8b"], ["--model", "local/eta:8b"]):
            with self.subTest(args=args):
                self.refused(core.cmd_spawn, self.adapter, "ah01", ["w", "--pi", *args])
                self.refused(self.start, "--worker", "w", "--pi", "--bus", self.bus, *args)
        args = ["w", "--pi", "--model", "theta:8b"]
        self.assertEqual(self.run_json(core.cmd_spawn, self.adapter, "ah01", args)[0], 0)

    def test_successor_given_configured_or_inherited(self):
        self.refused(core.cmd_successor, self.adapter, "ah01", ["--claude", "--model", "opus"])
        runs.update_manifest(self.bus, agent="claude", model="alpha-1-0")
        self.refused(core.cmd_successor, self.adapter, "ah01", [])
        self.assertEqual(self.adapter.successors, [])
        code, out, _ = self.run_json(core.cmd_successor, self.adapter, "ah01", ["--model", "sonnet"])
        self.assertEqual((code, out["result"]["model"]), (0, "sonnet"))

    def test_conductor_and_solo_start(self):
        before = sorted(os.listdir(os.path.join(self.state, "runs")))
        for args in (["--claude", "--model", "opus"], ["--solo", "--claude", "--model", "alpha-1-0", "go"]):
            for dry in ("1", "0"):
                with self.subTest(args=args, dry=dry), mock.patch.dict(os.environ, AH01_DRY_RUN=dry):
                    self.refused(self.start, *args)
        for args in (["--claude"], ["--claude", "--model", "alpha-1-1"], ["--solo", "--claude", "go"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_json(self.start, *args)[0], 0)
        self.configure(self.blocks + '[conductor_models]\nclaude = "opus"\n')
        self.refused(self.start, "--claude")
        self.assertEqual(self.run_json(self.start, "--claude", "--model", "sonnet")[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(self.state, "runs"))), before, "no run was created")

    def test_a_solo_run_that_goes_on_with_a_blocked_model_keeps_its_owner(self):
        runs.update_manifest(self.bus, mode="solo", agent="claude", model="alpha-1-0", conductor_pid=None)
        before = runs.read_manifest(self.bus)
        with mock.patch.dict(os.environ, AH01_DRY_RUN="0"):
            self.refused(self.start, "--solo", "--claude", "--bus", self.bus)
        self.assertEqual(runs.read_manifest(self.bus), before)

    def test_without_a_catalog_an_alias_is_not_guessed(self):
        os.unlink(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "cache", "model-catalog", "a-cc.json"))
        self.assertIsNone(core.blocked_model("claude", "opus"))
        self.assertIsNotNone(core.blocked_model("claude", "alpha-1-0"))

    def test_german_message(self):
        os.environ["AH01_LANG"] = "de"
        self.assertIn("Das Modell opus (alpha-1-0) ist für claude gesperrt",
                      self.refused(self.start, "--claude", "--model", "opus"))


class Versions(unittest.TestCase):
    def test_family_and_version(self):
        for kind, slug, family, version in (
                ("codex", "alpha-6.2-pro", "alpha-*-pro", (6, 2)), ("claude", "beta-x-5-6", "beta-x-*", (5, 6)),
                ("claude", "beta-5-5-20260101", "beta-*", (5, 5)), ("codex", "beta-5-2026-01-02", "beta-*", (5,)),
                ("claude", "beta-5-5[1m]", "beta-*", (5, 5)), ("codex", "beta-5.0", "beta-*", (5,)),
                ("agy", "beta-5-5-xhigh", "beta-*", (5, 5)), ("claude", "beta-5-5-high", "beta-*-high", (5, 5)),
                ("codex", "alpha-mini", "alpha-mini", ()), ("codex", "alpha-4o", "alpha-4o", ()),
                ("pi", "local/org/alpha3.1:8b", "local/org/alpha*:8b", (3, 1)), ("pi", "local/alpha-7b", "local/alpha-7b", ()),
                ("pi", "local/alpha-v2-q4", "local/alpha-*-q4", (2,))):
            with self.subTest(slug=slug):
                self.assertEqual(models_check.split_version(kind, slug), (family, version))

    def test_what_a_vendor_calls_old(self):
        for text, old in (("Previous generation model.", True), ("LEGACY fast model", True), ("Now deprecated.", True),
                          ("Better than the previous generation", False), ("", False), (None, False)):
            self.assertEqual(models_check.vendor_calls_it_old(text), old, text)


class ModelsCheck(ModelCase):
    def test_first_run_save_and_an_unchanged_second_run(self):
        first = self.check("--exit-on-changes")
        self.assertEqual((first["snapshot_exists"], first["snapshot_saved"], first["snapshot_saved_at"],
                          first["changes_detected"], first["snapshot_path"]), (False, False, None, False, self.snapshot))
        self.assertEqual([block["added"] for block in first["agents"].values()], [[], [], []])
        self.assertFalse(os.path.exists(self.snapshot), "nothing is written without --save")
        self.assertTrue(self.check("--save")["snapshot_saved"])
        with open(self.snapshot, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["agents"], {
                "agy": ["eps-1-0-high", "eps-1-0-low", "zeta-lead"], "claude": ["alpha-1-0", "beta-2-0"],
                "codex": ["delta-3", "gamma-6.2-pro"]})
        self.assertEqual(os.listdir(self.state).count("models-snapshot.json"), 1)
        self.assertFalse([name for name in os.listdir(self.state) if name.endswith(".tmp")])
        second = self.check("--exit-on-changes")
        self.assertEqual((second["snapshot_exists"], second["changes_detected"]), (True, False))
        self.assertTrue(second["snapshot_saved_at"])

    def test_new_and_removed_models(self):
        self.check("--save")
        self.codex({"gamma-6.2-pro": "", "iota-1": ""})
        report = self.check("--exit-on-changes", code=3)
        self.assertEqual((report["agents"]["codex"]["added"], report["agents"]["codex"]["removed"]), (["iota-1"], ["delta-3"]))
        self.assertTrue(self.check()["changes_detected"], "exit 0 without --exit-on-changes")
        self.check("--save", "--exit-on-changes", code=3)   # tells it once, and the next run is quiet
        self.check("--exit-on-changes")

    def test_a_catalog_that_cannot_be_read_is_no_removed_model(self):
        self.check("--save")
        os.unlink(os.path.join(os.environ["CODEX_HOME"], "models_cache.json"))
        os.unlink(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "cache", "model-catalog", "a-cc.json"))
        self.agy("eps-1-0-low", age=86400)   # an old cache while `agy models` fails
        self.configure('[blocked_models]\nclaude = "alpha-1-0"\n[conductor_models]\ncodex = "delta-3"\n')
        report = self.check("--save", "--exit-on-changes")
        for kind, block in report["agents"].items():
            self.assertEqual((block["available"], block["added"], block["removed"], block["blocked"]["stale_blocks"]),
                             (False, [], [], []), kind)
        with open(self.snapshot, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["agents"]["codex"], ["delta-3", "gamma-6.2-pro"], "the saved models stay")

    def test_an_agent_enabled_later_has_nothing_to_compare_with(self):
        self.configure('enabled_agents = ["claude"]\n')
        self.assertEqual(list(self.check("--save")["agents"]), ["claude"])
        self.configure("")
        report = self.check("--exit-on-changes")
        self.assertEqual((report["agents"]["codex"]["in_snapshot"], report["agents"]["codex"]["added"]), (False, []))

    def test_older_generations_and_current_models(self):
        self.codex({"gamma-6.3-pro": "", "gamma-6.2-pro": "", "gamma-6.2-mini": "", "kappa-1": "Legacy model.",
                    "lambda-2": "Previous generation model."})
        self.agy("eps-1-0-low", "eps-1-0-high", "eps-1-1-low", "zeta-lead")
        agents = self.check()["agents"]
        self.assertEqual(agents["codex"]["current_top"], ["gamma-6.3-pro", "gamma-6.2-mini"])
        self.assertEqual(agents["codex"]["legacy"], [
            {"model": "gamma-6.2-pro", "reason": "newer_version", "newer": ["gamma-6.3-pro"]},
            {"model": "kappa-1", "reason": "description", "newer": []},
            {"model": "lambda-2", "reason": "description", "newer": []}])
        self.assertEqual(agents["agy"]["current_top"], ["eps-1-1", "zeta-lead"])
        self.assertEqual([item["model"] for item in agents["agy"]["legacy"]], ["eps-1-0"])

    def test_successor_by_version_and_by_alias(self):
        self.configure('[blocked_models]\nclaude = ["alpha-1-0", "omega-opus-2"]\nagy = "eps-1-0"\n')
        for block in self.check("--exit-on-changes")["agents"].values():   # opus stands for a blocked model itself
            self.assertEqual(block["blocked"]["successors_available"], [])
        self.configure('[blocked_models]\nclaude = "alpha-1-0"\nagy = "eps-1-0"\n')
        report = self.check("--exit-on-changes")
        self.assertEqual(report["agents"]["claude"]["current_top"], ["beta-2-0"])
        self.claude({"alpha-1-0": "", "alpha-1-1": "", "alpha-1-2": "", "alpha-9-mini": ""})
        self.agy("eps-1-0-high", "eps-1-1-low", "eps-1-1-high")
        report = self.check("--exit-on-changes", code=3)["agents"]
        self.assertEqual(report["claude"]["blocked"]["successors_available"],
                         [{"blocked": "alpha-1-0", "successor": "alpha-1-2", "via": "family"}])
        self.assertEqual(report["agy"]["blocked"]["successors_available"],
                         [{"blocked": "eps-1-0", "successor": "eps-1-1", "via": "family"}])
        self.configure('[blocked_models]\nclaude = ["alpha-1-0", "alpha-1-2"]\n')
        self.assertEqual(self.check()["agents"]["claude"]["blocked"]["successors_available"],
                         [{"blocked": "alpha-1-0", "successor": "alpha-1-1", "via": "family"}])

    def test_alias_successor_only_for_its_own_name_and_never_backwards(self):
        self.configure('[blocked_models]\nclaude = "alpha-opus-5-2"\n')
        for target, expected in (("alpha-opus-5-2", []), ("alpha-opus-5-1", []), ("alpha-opus-5-2-20260101", []),
                                 ("mega-opus-1", [{"blocked": "alpha-opus-5-2", "successor": "mega-opus-1", "via": "alias",
                                                   "alias": "opus"}])):
            with self.subTest(target=target):
                self.claude({"alpha-opus-5-2": "", target: ""}, {"opus": target, "sonnet": "beta-2-0"})
                self.assertEqual(self.check()["agents"]["claude"]["blocked"]["successors_available"], expected)

    def test_active_and_stale_blocks(self):
        self.claude({"alpha-1-0": ""}, hidden=["alpha-0-9"])
        self.configure('[blocked_models]\nclaude = ["alpha-1-0", "alpha-0-9", "alpha-0-1"]\nagy = ["eps-1-0", "eps-1-0-max"]\n')
        agents = self.check()["agents"]
        self.assertEqual((agents["claude"]["blocked"]["active_blocks"], agents["claude"]["blocked"]["stale_blocks"]),
                         (["alpha-1-0", "alpha-0-9"], ["alpha-0-1"]), "a model the client still knows needs its block")
        self.assertEqual((agents["agy"]["blocked"]["active_blocks"], agents["agy"]["blocked"]["stale_blocks"]),
                         (["eps-1-0"], ["eps-1-0-max"]))

    def test_conductor_models(self):
        for text, issue in (('claude = "opus"', "blocked"), ('claude = "alpha-1-0"', "blocked"),
                            ('claude = "alpha-7"', "missing"), ('codex = "delta-2"', "missing"),
                            ('agy = "eps-1-0-max"', "missing"), ('claude = "sonnet"', None), ('claude = "opusplan"', None),
                            ('agy = "eps-1-0"', None), ('agy = "eps-1-0-high"', None), ('codex = "delta-3"', None)):
            with self.subTest(text=text):
                self.configure('[blocked_models]\nclaude = "alpha-1-0"\n[conductor_models]\n' + text + "\n")
                issues = self.check("--exit-on-changes", code=3 if issue else 0)["config_issues"]
                self.assertEqual([(item["setting"].split(".")[0], item["issue"]) for item in issues],
                                 [("conductor_models", issue)] if issue else [])

    def test_the_effort_of_a_conductor_counts_as_at_the_start(self):
        self.agy("alpha-1-0-low", "alpha-1-0-high", "alpha-1-0-xhigh")
        for model, effort, issue in (("alpha-1-0-xhigh", "high", None), ("alpha-1-0-low", "high", None),
                                     ("alpha-1-0-high", "low", "blocked"), ("alpha-1-0", "high", "blocked"),
                                     ("alpha-1-0", "low", None)):
            with self.subTest(model=model, effort=effort):
                self.configure(f'[blocked_models]\nagy = ["alpha-1-0-high"]\n[conductor_models]\nagy = "{model}"\n'
                               f'[conductor_efforts]\nagy = "{effort}"\n')
                issues = self.check("--exit-on-changes", code=3 if issue else 0)["config_issues"]
                self.assertEqual(issues, [{"setting": "conductor_models.agy", "agent": "agy", "model": model,
                                           "issue": issue}] if issue else [])

    def role_issues(self, text):
        self.configure('[blocked_models]\nclaude = "alpha-1-0"\nagy = "beta-2-0"\n[roles]\ncode = ' + json.dumps(text) + "\n")
        return [(item["setting"], item["agent"], item["model"], item["issue"]) for item in self.check()["config_issues"]]

    def test_roles_that_recommend_a_blocked_or_older_model(self):
        self.codex({"gamma-6.3-pro": "", "gamma-6.2-pro": ""})
        blocked, old = [("roles.code", "claude", "alpha-1-0", "blocked")], [("roles.code", "codex", "gamma-6.2-pro", "legacy")]
        for text, expected in (
                ("claude (alpha-1-0 for large builds)", blocked), ("claude, --model ALPHA-1-0.", blocked),
                ("nicht nur alpha-1-0", blocked), ("claude, nicht agy; alpha-1-0", blocked),
                ("no limits, alpha-1-0", blocked), ("alpha-1-0 is not blocked", blocked),
                ("not beta-9, but alpha-1-0", blocked), ("codex gamma-6.2-pro", old), ("codex gamma-6.3-pro", []),
                ("claude (alpha-1-1, x-alpha-1-0, alpha-1-0-high, alpha-1-00, alpha-1-0.5)", []),
                ("claude (beta-2-0)", []), ("agy beta-2-0", [("roles.code", "agy", "beta-2-0", "blocked")]), ("beta-2-0", [])):
            with self.subTest(text=text):
                self.assertEqual(self.role_issues(text), expected)

    def test_roles_that_rule_a_model_out_are_no_conflict(self):
        self.codex({"gamma-6.3-pro": "", "gamma-6.2-pro": ""})
        for text in ("claude, nicht alpha-1-0", "claude (not alpha-1-0)", "never use alpha-1-0", "kein alpha-1-0",
                     "alpha-1-0 ist aussortiert", "alpha-1-0 ist gerade aussortiert", "alpha-1-0 (gesperrt)",
                     "alpha-1-0 is blocked", "avoid alpha-1-0", "alpha-1-0 nicht mehr verwenden", "gesperrt: alpha-1-0",
                     "nie alpha-1-0 oder gamma-6.2-pro", "never alpha-1-0, gamma-6.2-pro",
                     "alpha-1-0 und gamma-6.2-pro sind aussortiert", "nicht alpha-1-0, sondern gamma-6.3-pro"):
            with self.subTest(text=text):
                self.assertEqual(self.role_issues(text), [])

    def test_catalog_age(self):
        agents = self.check()["agents"]
        self.assertEqual({kind: block["catalog_age"]["source"] for kind, block in agents.items()},
                         {"agy": "cache", "claude": "model-catalog", "codex": "models_cache.json"})
        self.assertEqual(runs.epoch(agents["claude"]["catalog_age"]["fetched_at"]), 1_700_000_000, "milliseconds")
        self.assertEqual(agents["codex"]["catalog_age"]["fetched_at"], runs.iso(runs.epoch("2026-01-02T03:04:05Z")))

    def test_the_check_leaves_the_cache_of_the_run_alone(self):
        cache = core.runtime(self.bus, "models-cache.json")
        os.unlink(cache)
        live = [{"slug": "eps-1-0-low", "display_name": "x", "efforts": []}]
        with mock.patch.object(core, "agy_models_live", return_value=live):
            self.assertEqual(self.check()["agents"]["agy"]["catalog_age"]["source"], "live")
            self.assertFalse(os.path.exists(cache))
            core.models_report(self.bus)
        self.assertTrue(os.path.exists(cache))

    def test_own_snapshot_file_and_no_foreign_file_is_overwritten(self):
        own = self.write(os.path.join(self.tmp, "own.json"), "")   # as mktemp leaves it
        self.assertTrue(self.check("--save", f"--snapshot={own}")["snapshot_saved"])
        self.assertTrue(self.check("--snapshot", own)["snapshot_exists"])
        self.assertFalse(os.path.exists(self.snapshot))
        for text in ("export PATH\n", '{"agents": {}}', '{"format": 1, "agents": {"claude": [1]}}'):
            foreign = self.write(os.path.join(self.tmp, "foreign"), text)
            with self.subTest(text=text):
                code, _, err = self.main("--models", "--check", "--save", "--snapshot", foreign)
                self.assertEqual(code, 2)
                self.assertIn("no readable model snapshot", err)
                with open(foreign, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), text)
        with mock.patch.dict(os.environ, AH01_DRY_RUN="1"):
            self.assertFalse(self.check("--save")["snapshot_saved"])
        self.assertFalse(os.path.exists(self.snapshot))

    def refused(self, *argv, message="no readable model snapshot"):
        code, out, err = self.main("--models", "--check", *argv)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(message, err)

    def text(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def while_reading(self, action):
        """The catalogs are read as always, and `action` happens in the meantime."""
        real = core.model_catalogs

        def catalogs(*args, **kwargs):
            blocks = real(*args, **kwargs)
            action()
            return blocks
        return mock.patch.object(core, "model_catalogs", catalogs)

    def test_a_file_that_appears_during_the_check_is_kept(self):
        path = os.path.join(self.tmp, "new.json")
        for text in ("review notes\n", ""):
            with self.subTest(text=text), self.while_reading(lambda text=text: self.write(path, text)):
                self.refused("--save", "--snapshot", path, message="changed in the meantime")
                self.assertEqual(self.text(path), text)
            os.unlink(path)
        target = self.write(os.path.join(self.tmp, "target"), "review notes\n")
        with self.while_reading(lambda: os.symlink(target, path)):
            self.refused("--save", "--snapshot", path, message="changed in the meantime")
        self.assertTrue(os.path.islink(path))
        self.assertEqual(self.text(target), "review notes\n")
        self.assertFalse([name for name in os.listdir(self.tmp) if name.endswith(".tmp")])

    def test_a_snapshot_that_changes_during_the_check_is_kept(self):
        path = os.path.join(self.tmp, "own.json")
        target = self.write(os.path.join(self.tmp, "target"), "review notes\n")

        def replace():
            os.unlink(path)
            self.write(path, "review notes\n")

        def link():
            os.unlink(path)
            os.symlink(target, path)

        for before in ("", None):   # an empty file, a real snapshot
            for name, action in (("written", lambda: self.write(path, "review notes\n")), ("replaced", replace),
                                 ("link", link)):
                with self.subTest(before=before, action=name):
                    if os.path.lexists(path):
                        os.unlink(path)
                    if before is None:
                        self.check("--save", "--snapshot", path)
                    else:
                        self.write(path, before)
                    with self.while_reading(action):
                        self.refused("--save", "--snapshot", path, message="changed in the meantime")
                    self.assertEqual(self.text(path), "review notes\n")
                    self.assertEqual(os.path.islink(path), name == "link")
        os.unlink(path)
        self.check("--save", "--snapshot", path)
        with self.while_reading(lambda: os.unlink(path)):
            self.refused("--save", "--snapshot", path, message="changed in the meantime")
        self.assertFalse(os.path.lexists(path))
        self.assertFalse([name for name in os.listdir(self.tmp) if name.endswith(".tmp")])

    def test_a_change_right_before_the_replace_is_noticed(self):
        path = self.write(os.path.join(self.tmp, "own.json"), "")
        real = core.tempfile.mkstemp

        def mkstemp(*args, **kwargs):
            if kwargs.get("prefix") == "own.json.":
                self.write(path, "review notes\n")
            return real(*args, **kwargs)
        with mock.patch.object(core.tempfile, "mkstemp", mkstemp):
            self.refused("--save", "--snapshot", path, message="changed in the meantime")
        self.assertEqual(self.text(path), "review notes\n")
        self.assertFalse([name for name in os.listdir(self.tmp) if name.endswith(".tmp")])

    def test_a_link_is_no_snapshot_file(self):
        saved = os.path.join(self.tmp, "saved.json")
        self.check("--save", "--snapshot", saved)
        link = os.path.join(self.tmp, "link.json")
        for name, text in (("extra key", '{"format": 1, "saved_at": "x", "agents": {}, "notes": "keep me"}'),
                           ("no time", '{"format": 1, "agents": {}}'), ("empty", ""), ("own", self.text(saved)),
                           ("dangling", None)):
            target = os.path.join(self.tmp, "target.json")
            if text is None:
                os.unlink(target)
            else:
                self.write(target, text)
            os.symlink(target, link)
            for save in ([], ["--save"]):
                with self.subTest(name=name, save=save):
                    self.refused("--snapshot", link, *save)
                    self.assertTrue(os.path.islink(link))
                    self.assertEqual(self.text(target) if os.path.exists(target) else None, text)
            os.unlink(link)
        folder = os.path.join(self.tmp, "folder")   # only the file itself must be no link
        os.symlink(self.tmp, folder)
        self.assertTrue(self.check("--save", "--snapshot", os.path.join(folder, "saved.json"))["snapshot_saved"])

    def test_only_the_exact_format_is_an_own_snapshot(self):
        foreign = os.path.join(self.tmp, "foreign.json")
        for text in ('{"format": 1, "agents": {}, "notes": "keep me"}', '{"format": 1, "agents": {}}',
                     '{"format": 1, "saved_at": "x", "agents": {}, "notes": "keep me"}',
                     '{"format": 1, "saved_at": "", "agents": {}}', '{"format": 1, "saved_at": 5, "agents": {}}',
                     '{"format": 2, "saved_at": "x", "agents": {}}', '{"format": true, "saved_at": "x", "agents": {}}',
                     '{"format": 1, "saved_at": "x", "agents": []}', "[]", " \n"):
            self.write(foreign, text)
            for save in ([], ["--save"]):
                with self.subTest(text=text, save=save):
                    self.refused("--snapshot", foreign, *save)
                    self.assertEqual(self.text(foreign), text)

    def test_a_missing_snapshot_path_swallows_no_option(self):
        folder = os.path.join(self.tmp, "folder")
        os.mkdir(folder)
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(folder)
        for argv in (["--save", "--snapshot", "--exit-on-changes"], ["--snapshot", "--save"], ["--snapshot", "-h"],
                     ["--save", "--snapshot", "-my-snap.json"]):
            with self.subTest(argv=argv):
                self.refused(*argv, message="--snapshot expects the path of a file")
                self.assertEqual(os.listdir(folder), [])
        self.assertTrue(self.check("--save", "--snapshot=-my-snap.json")["snapshot_saved"])
        self.assertTrue(self.check("--save", "--snapshot", "./-my-snap.json")["snapshot_exists"])
        self.assertEqual(os.listdir(folder), ["-my-snap.json"])

    def test_options_and_help(self):
        for argv, message in ((["--chekc"], "--chekc"), (["--save"], "--check"), (["--json", "--exit-on-changes"], "--check"),
                              (["--check", "--snapshot"], "--snapshot"), (["--check", "--snapshot="], "--snapshot"),
                              (["--check", "extra"], "extra")):
            with self.subTest(argv=argv):
                code, out, err = self.main("--models", *argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
        plain = self.main("--models")
        self.assertEqual((plain[0], json.loads(plain[1])), (0, core.models_report(self.bus)))
        self.assertEqual(self.main("--models", "--json"), plain)
        for lang, word in (("en", "Usage: ah01 --models"), ("de", "Aufruf: ah01 --models")):
            for flag in ("--help", "-h"):
                result = self.cli("--models", flag, env={"AH01_LANG": lang})
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertTrue(result.stdout.startswith(word), result.stdout)

    def test_text_in_both_languages(self):
        self.check("--save")
        self.claude({"alpha-1-0": "", "alpha-1-1": ""}, {"opus": "alpha-1-1"})
        self.configure('[blocked_models]\nclaude = ["alpha-1-0", "alpha-0-1"]\n[roles]\ncode = "claude alpha-1-0"\n')
        env = {"BUS_DIR": self.bus}
        for lang, parts in (
                ("en", ("  Current: alpha-1-1\n", "  New: alpha-1-1\n", "  Removed: beta-2-0\n",
                        "  Blocked: alpha-1-0, alpha-0-1\n", "  Successor available: alpha-1-1 (for alpha-1-0)",
                        "  Block without a model in the catalog: alpha-0-1\n", "  Older generation: alpha-1-0\n",
                        "  roles.code names alpha-1-0, which is blocked for claude\n", "Something needs a look.")),
                ("de", ("  Aktuell: alpha-1-1\n", "  Neu: alpha-1-1\n", "  Entfernt: beta-2-0\n",
                        "  Gesperrt: alpha-1-0, alpha-0-1\n", "  Nachfolger verfügbar: alpha-1-1 (für alpha-1-0)",
                        "  Sperre ohne Modell im Katalog: alpha-0-1\n", "  Altmodelle: alpha-1-0\n",
                        "  roles.code nennt alpha-1-0, das für claude gesperrt ist\n", "Es gibt etwas zu prüfen."))):
            with self.subTest(lang=lang):
                result = self.cli("--models", "--check", "--exit-on-changes", env=dict(env, AH01_LANG=lang))
                self.assertEqual((result.returncode, result.stderr), (3, ""))
                for part in parts:
                    self.assertIn(part, result.stdout)
                self.assertNotIn("\u2013", result.stdout)
                self.assertNotIn("\u2014", result.stdout)


if __name__ == "__main__":
    unittest.main()
