"""Tests of pi_agent.py: Pi's models.json is read without keys, auth.json is never opened, and a model is
always resolved to an explicit provider."""
import json
import os
from unittest import mock

from tests.helpers import IsolatedCase

from ah01 import pi_agent

SECRET = "sk-test-secret-value"
MODELS = {
    "providers": {
        "ollama": {
            "baseUrl": "http://user:" + SECRET + "@127.0.0.1:11434/v1", "apiKey": SECRET,
            "headers": {"Authorization": "Bearer " + SECRET}, "api": "openai-completions",
            "models": [
                {"id": "qwen3:32b", "name": "Qwen 3 32B", "contextWindow": 65536, "maxTokens": 8192,
                 "reasoning": True, "input": ["text", "image", "audio"], "apiKey": SECRET},
                {"id": "shared", "contextWindow": 32768},
            ],
        },
        "mlx": {"apiKey": SECRET, "models": [{"id": "org/model-4bit", "name": "\x1b[31mMLX\x07 model"},
                                             {"id": "shared"}, {"id": "-bad"}, {"name": "no id"}, "text"]},
        "bad/provider": {"models": [{"id": "x"}]},
        "nomodels": {"apiKey": SECRET},
    },
}


class PiCase(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.agent_dir = os.path.join(self.home, ".pi", "agent")
        os.makedirs(self.agent_dir)
        self.auth = self.write(os.path.join(self.agent_dir, "auth.json"), json.dumps({"ollama": SECRET}))

    def models(self, data=MODELS):
        text = data if isinstance(data, str) else json.dumps(data)
        return self.write(os.path.join(self.agent_dir, "models.json"), text)


class AgentDirTest(PiCase):
    def test_default_and_explicit_folder(self):
        self.assertEqual(pi_agent.models_path(), os.path.join(self.agent_dir, "models.json"))
        os.environ["PI_CODING_AGENT_DIR"] = "~/elsewhere"
        self.assertEqual(pi_agent.agent_dir(), os.path.join(self.home, "elsewhere"))
        self.assertEqual(pi_agent.agent_dir({"HOME": "/h", "PI_CODING_AGENT_DIR": "/opt/pi"}), "/opt/pi")
        self.assertEqual(pi_agent.agent_dir({"HOME": "/h", "PI_CODING_AGENT_DIR": "  "}), "/h/.pi/agent")


class ReadModelsTest(PiCase):
    def test_only_plain_facts_are_kept_and_no_key_reaches_the_result(self):
        self.models()
        models, problem = pi_agent.read_models()
        self.assertEqual(problem, "")
        self.assertEqual([m["slug"] for m in models], ["ollama/qwen3:32b", "ollama/shared", "mlx/org/model-4bit",
                                                       "mlx/shared"])
        first = models[0]
        self.assertEqual(set(first), {"provider", "id", "slug", "display_name", "context_window", "max_tokens",
                                      "reasoning", "input"})
        self.assertEqual((first["display_name"], first["context_window"], first["max_tokens"], first["reasoning"],
                          first["input"]), ("Qwen 3 32B", 65536, 8192, True, ["text", "image"]))
        self.assertEqual(models[2]["display_name"], "[31mMLX model")   # no control characters
        self.assertEqual((models[1]["display_name"], models[1]["context_window"]), ("shared", 32768))
        self.assertNotIn(SECRET, json.dumps(models))
        self.assertNotIn("11434", json.dumps(models))

    def test_auth_json_is_never_opened(self):
        self.models()
        opened = []
        real_open = os.open

        def spy(path, *args, **kwargs):
            opened.append(str(path))
            return real_open(path, *args, **kwargs)

        with mock.patch("os.open", side_effect=spy), mock.patch("builtins.open", side_effect=AssertionError):
            pi_agent.read_models()
            pi_agent.resolve("qwen3:32b", pi_agent.read_models()[0])
        self.assertTrue(opened)
        self.assertFalse([path for path in opened if "auth" in os.path.basename(path)])

    def test_missing_unreadable_and_invalid(self):
        self.assertEqual(pi_agent.read_models(), ([], "missing"))
        for text in ("{not json", "[]", '{"providers": []}', "\xff"):
            with self.subTest(text=text):
                self.models(text)
                self.assertEqual(pi_agent.read_models(), ([], "invalid"))
        os.remove(os.path.join(self.agent_dir, "models.json"))
        os.makedirs(os.path.join(self.agent_dir, "models.json"))
        self.assertEqual(pi_agent.read_models(), ([], "unreadable"))

    def test_a_fifo_or_an_oversized_file_is_refused_without_waiting(self):
        path = os.path.join(self.agent_dir, "models.json")
        os.mkfifo(path)
        self.assertEqual(pi_agent.read_models(), ([], "unreadable"))
        os.remove(path)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"providers": {}, "pad": "' + "x" * pi_agent.MODELS_MAX_BYTES + '"}')
        self.assertEqual(pi_agent.read_models(), ([], "unreadable"))


class ResolveTest(PiCase):
    def setUp(self):
        super().setUp()
        self.models()
        self.known = pi_agent.read_models()[0]

    def test_provider_and_id_are_split_at_the_first_slash(self):
        self.assertEqual(pi_agent.resolve("ollama/qwen3:32b", []), ("ollama", "qwen3:32b"))
        self.assertEqual(pi_agent.resolve("mlx/org/model-4bit", []), ("mlx", "org/model-4bit"))
        self.assertEqual(pi_agent.resolve(" anthropic/claude-x ", []), ("anthropic", "claude-x"))

    def test_a_bare_id_must_be_unique_in_models_json(self):
        self.assertEqual(pi_agent.resolve("qwen3:32b", self.known), ("ollama", "qwen3:32b"))
        with self.assertRaisesRegex(ValueError, r"several providers .*\(mlx, ollama\)"):
            pi_agent.resolve("shared", self.known)
        with self.assertRaisesRegex(ValueError, r"names no provider .*ollama/unknown"):
            pi_agent.resolve("unknown", self.known)

    def test_no_model_name_is_refused(self):
        for bad in ("", "/x", "x/", "-m", "a b", "a\x1b[31m", None, 3, "x" * 201):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "no Pi model name"):
                pi_agent.resolve(bad, self.known)

    def test_context_window_is_never_guessed(self):
        self.assertEqual(pi_agent.context_window("ollama", "qwen3:32b", self.known), 65536)
        self.assertIsNone(pi_agent.context_window("mlx", "org/model-4bit", self.known))
        self.assertIsNone(pi_agent.context_window("anthropic", "claude-x", self.known))

    def test_thinking(self):
        self.assertEqual([pi_agent.thinking(e) for e in ("low", "xhigh", "max", "ultra", "", None)],
                         ["low", "xhigh", "max", "max", None, None])
