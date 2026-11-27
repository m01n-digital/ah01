"""Exercise the HTTP contract over loopback with isolated run storage and a recorded Rex adapter."""
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from tests.helpers import Completed, FakeRex, IsolatedCase
from ah01 import __version__, runs, web

NODE = shutil.which("node")


class WebTest(IsolatedCase):
    def setUp(self):
        super().setUp()
        self.root = Path(self.state)
        self.bus = self.root / "runs" / "sample"
        self.runtime = self.bus / ".runtime"
        (self.runtime / ".ctx").mkdir(parents=True)
        self.wid, self.bid = "window:main", "block:main"
        self.bind(self.root, self.bus, self.wid)
        self.manifest = dict(run_id="sample", window_id=self.wid, session_id="session:a",
                             conductor_block_id=self.bid, agent="agy", status="active",
                             created_at="2025-01-01T12:00:00Z")
        self.save_manifest()
        self.blocks = [dict(block_id=self.bid, label="conductor")]
        self.windows = [dict(window_id=self.wid, label="Project", layers=[dict(blocks=self.blocks)]),
                        dict(window_id="window:workers", layers=[dict(blocks=[dict(block_id="block:w")])])]
        self.other = []
        self.rex = FakeRex({
            ("ls", "--json"): {"sessions": [dict(session_id="session:a", label="First"),
                                            dict(session_id="session:b", label="Second")]},
            ("session", "inspect", "session:a"): {"windows": self.windows},
            ("session", "inspect", "session:b"): {"windows": self.other},
            ("block", "call", "process"): {"foreground": {"name": "Python", "argv0": "agy"}},
            ("block", "call", "program_status"): {"records": [{"state": "working"}]},
            ("capture",): "\x1b[32mReady\x1b[0m\n",
            ("api", "call", "block.event"): {},
            ("send-key",): "",
        })
        self.adapter = web.RexHost(run=self.rex, sleep=lambda s: None)
        self.assets = Path(self.tmp, "assets")
        self.assets.mkdir()
        for name in ["index.html", "manifest.webmanifest", "sw.js", "main.css"]:
            (self.assets / name).write_text(name)
        self.server = web.create_server("127.0.0.1", 0, [self.root], self.adapter, self.assets)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.chat = "/api/conductors/window%3Amain/"
        self.headers = {"Content-Type": "application/json", "X-Requested-With": "ah01-web"}

    def bind(self, root, bus, wid):
        runs.write_binding(str(root), wid, bus.name, str(bus), "session:a")

    def save_manifest(self):
        runs.write_manifest(str(self.bus), self.manifest)

    def request(self, path, data=None, headers=None, status=200):
        req = Request(self.base + path, data=data, headers=headers or {})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            self.assertEqual(response.status, status, (path, body[:500]))
            self.assertEqual(response.headers["X-Frame-Options"], "DENY")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
            if path.startswith("/api/"):
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            if response.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return body, response.headers

    def post(self, text, status=200, **headers):
        return self.request(self.chat + "send", json.dumps({"text": text}).encode(),
                            self.headers | headers, status)[0]

    def rows(self, agent, rows, name="transcript.jsonl"):
        path = Path(self.tmp, name)
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
        self.rex.answers[("block", "call", "process")] = {"foreground": {"name": agent}}
        entry = dict(agent=agent, block_id=self.bid, percent_used=32.5, status="ok")
        entry["rollout_path" if agent == "codex" else "transcript_path"] = str(path)
        key = runs.ctx_key("conductor", "", self.bid)
        (self.runtime / ".ctx" / (key + ".json")).write_text(json.dumps(entry))
        return path

    def test_assets_health_and_headers(self):
        self.assertEqual(self.request("/api/health")[0], {"ok": True, "version": __version__})
        for path, name, mime in [("/", "index.html", "text/html"), ("/assets/main.css", "main.css", "text/css"),
                                 ("/manifest.webmanifest", "manifest.webmanifest", "application/manifest+json"),
                                 ("/sw.js", "sw.js", "application/javascript")]:
            body, headers = self.request(path)
            self.assertEqual(body, name.encode())
            self.assertEqual(headers.get_content_type(), mime)
            self.assertEqual(headers["Content-Security-Policy"], web.CSP)
            if name == "sw.js":
                self.assertEqual(headers["Service-Worker-Allowed"], "/")
                self.assertEqual(headers["Cache-Control"], "no-cache")
        (self.assets / "secret.css").symlink_to(self.assets / "index.html")
        (self.assets / "invalid.txt").write_text("private")
        for name in ("../index.html", "%2e%2e%2findex.html", "%5cindex.html", "secret.css", "invalid.txt",
                     "missing.svg", "%2Findex.html"):
            self.request("/assets/" + name, status=404)
        self.request("/api/conductors", headers={"Host": "foreign.example"}, status=403)

    def test_discovery_handover_and_rejected_targets(self):
        (self.runtime / "workers.json").write_text(json.dumps({"block:w": {}, "block:gone": {}}))
        first = self.request("/api/conductors")[0]["conductors"]
        self.assertEqual(len(first), 1)
        self.assertEqual((first[0]["id"], first[0]["block_id"], first[0]["worker_count"],
                          first[0]["context_percent"]), (self.wid, self.bid, 1, None))
        self.assertTrue(first[0]["updated_at"])
        self.blocks.extend([dict(block_id="block:w", label="worker"), dict(block_id="block:next", label="new"),
                            dict(block_id="block:b", label="board"), dict(block_id="block:g", label="gallery")])
        self.blocks[0]["label"] = "alt · Project"
        self.manifest["conductor_block_id"] = "block:next"
        self.save_manifest()
        self.assertEqual(self.post("line one\nline two"), dict(ok=True, block_id="block:next", window_id=self.wid))
        paste = json.loads(self.rex.sent("api", "call", "block.event")[0][-1])
        self.assertEqual(paste["event"]["payload"]["text"], "line one\nline two")
        self.assertEqual(paste["block_id"], "block:next")
        self.assertTrue(self.rex.sent("send-key", "block:next", "enter"))
        self.assertTrue(all(call[1] == "--autostart=false" for call in self.rex.calls))
        for bid in ("block:w", "block:b", "block:g", self.bid, "block:gone"):
            self.manifest["conductor_block_id"] = bid
            self.save_manifest()
            self.post("hi", 404)
        for wid in ("block:w", "window:workers", "window:gone"):
            self.request(f"/api/conductors/{wid}/send", b'{"text":"hello"}', self.headers, 404)
            self.request(f"/api/conductors/{wid}/messages", status=404)
        self.manifest.update(conductor_block_id="block:next", status="archived")
        self.save_manifest()
        self.post("hi", 404)
        self.assertEqual(len(self.rex.sent("api", "call", "block.event")), 1)

    def test_extra_state_and_legacy_schema_in_second_session(self):
        extra = Path(self.tmp, "extra")
        os.environ["AH01_WEB_EXTRA_STATE_DIRS"] = os.pathsep.join((str(extra), self.state))
        self.server.roots = web.state_roots([extra])
        self.assertEqual(len(self.server.roots), 2)
        bus = extra / "runs" / "second"
        runtime = bus / ".data"
        ctx_dir = runtime / ".ctx"
        ctx_dir.mkdir(parents=True)
        wid, bid = "window:second", "block:second"
        (extra / "bindings").mkdir()
        (extra / "bindings" / "rex-window_second.json").write_text(json.dumps(
            dict(bus_dir=str(bus), tab_id=wid, session_id="session:b")))
        runs.write_manifest(str(bus), dict(tab_id=wid, regie_pane_id=bid, agent="agy"))
        (ctx_dir / "_dirigent-block_second.json").write_text(json.dumps(dict(pane_id=bid, percent_used=20)))
        self.other.append(dict(window_id=wid, layers=[dict(blocks=[dict(block_id=bid)])]))
        items = self.request("/api/conductors")[0]["conductors"]
        second = next(item for item in items if item["id"] == wid)
        self.assertEqual((len(items), second["session_label"], second["context_percent"]), (2, "Second", 20.0))

    def test_handover_during_post_and_conflicting_bindings(self):
        def switch(argv):
            self.manifest["conductor_block_id"] = "block:successor"
            self.blocks.append(dict(block_id="block:successor", label="next"))
            self.save_manifest()
            return {"windows": self.windows}

        original = self.rex.answers[("session", "inspect", "session:a")]
        def handover_if_locked(argv):
            inspections = self.rex.sent("session", "inspect", "session:a")
            return switch(argv) if len(inspections) == 2 else original

        self.rex.answers[("session", "inspect", "session:a")] = handover_if_locked
        self.assertEqual(self.post("after handover")["block_id"], "block:successor")
        other = Path(self.tmp, "other")
        second = other / "runs" / self.bus.name
        second.mkdir(parents=True)
        self.bind(other, second, self.wid)
        runs.write_manifest(str(second), self.manifest)
        self.server.roots.append(other)
        self.post("ambiguous run", 404)
        self.assertEqual(len(self.rex.sent("api", "call", "block.event")), 1)

    def test_live_process_and_failures(self):
        self.rex.answers[("block", "call", "process")] = {"foreground": {"name": "zsh"}}
        self.post("hello", 404)
        self.assertEqual(self.request("/api/conductors")[0]["conductors"], [])
        self.rex.answers[("block", "call", "process")] = Completed(returncode=1)
        self.assertEqual(self.request("/api/conductors")[0]["conductors"][0]["status"], "unknown")
        self.post("hello", 502)
        self.assertFalse(self.rex.sent("api", "call", "block.event"))
        self.rex.answers[("block", "call", "process")] = {"foreground": {"argv0": "agy"}}
        self.rex.answers[("api", "call", "block.event")] = Completed(returncode=1)
        self.post("hello", 502)
        self.assertFalse(self.rex.sent("send-key"))

    def test_post_validation(self):
        url = self.chat + "send"
        for body, headers, status in [
            (b'{"text":"ok"}', {"Content-Type": "application/json"}, 403),
            (b"{}", self.headers | {"Origin": "https://other.example"}, 403),
            (b"{}", self.headers | {"Origin": "http://127.0.0.1:2"}, 403),
            (b"{}", self.headers, 400), (b"[]", self.headers, 400), (b"{", self.headers, 400),
            (b'{"text":3}', self.headers, 400), (b'{"text":"  "}', self.headers, 400),
            (b'{"text":"ok"}', self.headers | {"Content-Type": "text/plain"}, 400),
            (b"x" * 65537, self.headers, 413),
        ]:
            self.assertIn("error", self.request(url, body, headers, status)[0])
        self.assertFalse(self.rex.sent("api", "call", "block.event"))
        self.post("allowed", Origin=self.base)
        self.post("allowed", Host="test.tailnet.ts.net", Origin="https://test.tailnet.ts.net")
        self.post("forwarded port", Host="localhost:9080", Origin="http://localhost:9080")
        self.post("allowed", Origin="https://proxy.example:443", **{"X-Forwarded-Host": "proxy.example"})

    def test_full_agy_transcript_and_capture(self):
        path = self.rows("agy", [dict(type="PLANNER_RESPONSE", content="short")])
        full = path.with_name("transcript_full.jsonl")
        rows = [dict(type="USER_INPUT", content="<USER_REQUEST>Question</USER_REQUEST><ADDITIONAL_METADATA>"
                     "hidden</ADDITIONAL_METADATA>", created_at="2025-01-01T10:00:00Z"),
                dict(type="PLANNER_RESPONSE", content="hidden", tool_calls=["call"]),
                dict(type="USER_INPUT", content="<SYSTEM_MESSAGE>hidden</SYSTEM_MESSAGE>"),
                dict(type="USER_INPUT", content="<USER_SETTINGS_CHANGE>config</USER_SETTINGS_CHANGE>"),
                dict(type="PLANNER_RESPONSE", content="long " * 100, model="example")]
        full.write_text("\n".join(json.dumps(row) for row in rows) + "\n{")
        data = self.request(self.chat + "messages")[0]
        msgs = data["messages"]
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual([m["text"] for m in msgs], ["Question", ("long " * 100).strip()])
        self.assertTrue(msgs[0]["timestamp"])
        self.assertEqual(len(data["conductor"]["last_message"]["text"]), 240)
        self.assertEqual(data["source"], "transcript")
        latest = self.request(self.chat + "messages?limit=0")[0]["messages"]
        self.assertEqual(latest, msgs[-1:])
        full.unlink()
        self.assertEqual(self.request(self.chat + "messages")[0]["messages"][0]["text"], "short")
        path.unlink()
        data = self.request(self.chat + "messages")[0]
        self.assertEqual((data["source"], data["messages"][0]["text"]), ("capture", "Ready"))

    def test_claude_and_codex_filtering(self):
        def claude(role, content, **meta):
            return dict(type=role, message=dict(role=role, content=content), **meta)
        self.rows("claude", [
            claude("user", "skip", isMeta=True), claude("user", "skip", isCompactSummary=True),
            claude("user", [{"type": "tool_result", "content": "skip"}]),
            claude("user", "<system-reminder>skip</system-reminder>Hello"),
            claude("assistant", [{"type": "text", "text": "Hi"}, {"type": "thinking", "thinking": "skip"},
                                 {"type": "tool_use", "name": "skip"}])])
        self.assertEqual([m["text"] for m in self.request(self.chat + "messages")[0]["messages"]], ["Hello", "Hi"])
        def codex(kind, payload_type, **extra):
            return dict(type=kind, payload=dict(type=payload_type, **extra))
        self.rows("codex", [
            codex("event_msg", "user_message", message="<environment_context>skip</environment_context>"),
            codex("turn_context", "", model="test-model"),
            codex("event_msg", "user_message", message="Hello"),
            codex("response_item", "message", role="user", content="duplicate"),
            codex("event_msg", "agent_message", message="duplicate"),
            codex("response_item", "function_call", content="skip"),
            codex("response_item", "message", role="assistant", phase="final_answer",
                  content=[{"type": "output_text", "text": "Hi"}, {"type": "reasoning", "text": "skip"}])])
        self.assertEqual([m["text"] for m in self.request(self.chat + "messages")[0]["messages"]], ["Hello", "Hi"])
        self.assertEqual(self.request("/api/conductors")[0]["conductors"][0]["model"], "test-model")

    def test_tail_limit_and_corrupt_records(self):
        rows = [dict(type="USER_INPUT", content=f"message {i}") for i in range(550)]
        path = self.rows("agy", rows)
        self.assertEqual(len(self.request(self.chat + "messages?limit=600")[0]["messages"]), 500)
        self.assertEqual(len(self.request(self.chat + "messages?limit=bad")[0]["messages"]), 80)
        original = self.request(self.chat + "messages?limit=1")[0]["messages"][0]
        with patch.object(web, "TRANSCRIPT_BYTES", 120):
            self.assertEqual(self.request(self.chat + "messages?limit=1")[0]["messages"], [original])
        path.write_bytes(b"broken\n[]\n{}\n\xff\n")
        data = self.request(self.chat + "messages")[0]
        self.assertEqual((data["source"], data["messages"]), ("transcript", []))

    def test_cli_options_and_bind_warning(self):
        with patch.object(web, "create_server", side_effect=OSError("test")) as start:
            with patch.object(sys, "stderr", new_callable=io.StringIO) as err:
                for value in ("-1", "65536", "no-port"):
                    self.assertEqual(web.main(["--port", value]), 2)
                start.assert_not_called()
                self.assertEqual(web.main([]), 1)
                self.assertEqual(start.call_args.args[:2], ("127.0.0.1", 8787))
                self.assertNotIn("no authentication", err.getvalue())
                self.assertEqual(web.main(["--host", "0.0.0.0", "--port=65535", "--state-dir", self.tmp,
                                           "--state-dir", self.home]), 1)
                self.assertEqual(start.call_args.args[:2], ("0.0.0.0", 65535))
                self.assertEqual(start.call_args.args[2], web.state_roots([self.tmp, self.home]))
                self.assertIn("no authentication", err.getvalue())
                self.assertIn("tailscale serve", err.getvalue())

    def test_cli_lifecycle(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            proc = subprocess.Popen([sys.executable, "-m", "ah01", "--web", "--port", "0"],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.clean_env())
            try:
                line = proc.stdout.readline()
                url = line.split(" at ")[1].split()[0]
                self.assertTrue(url.startswith("http://127.0.0.1:"))
                with urlopen(url + "api/health", timeout=5) as response:
                    self.assertEqual(json.load(response)["ok"], True)
                proc.send_signal(sig)
                out, err = proc.communicate(timeout=5)
                self.assertEqual((proc.returncode, err), (0, ""))
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()

    def test_markdown_link_parser_regression(self):
        if not NODE:
            self.skipTest("node not available")
        app_js = Path(web.__file__).resolve().parent / "web_assets" / "app.js"
        script = r"""
const { parseInlineTokens } = require(process.argv[1]);
const assert = require("assert");
const cases = [
  ["[a](https://example.com)", "https://example.com/"],
  ["[a](https://example.com/Foo_(bar))", "https://example.com/Foo_(bar)"],
  ["[a](https://example.com/(a)(b)/c)", "https://example.com/(a)(b)/c"],
];
for (const [input, expectedHref] of cases) {
  const tokens = parseInlineTokens(input);
  assert.strictEqual(tokens.length, 1, input);
  assert.strictEqual(tokens[0].type, "link", input);
  assert.strictEqual(tokens[0].href, expectedHref, input);
}
const unclosed = "[x](" + "a".repeat(5000);
let start = process.hrtime.bigint();
let tokens = parseInlineTokens(unclosed);
let elapsedMs = Number(process.hrtime.bigint() - start) / 1e6;
assert.ok(elapsedMs < 200, `slow parse (unclosed): ${elapsedMs}ms`);
assert.ok(!tokens.some((tok) => tok.type === "link"));

const unclosedUrl = "See [Doc](https://example.com/" + "a".repeat(200);
start = process.hrtime.bigint();
tokens = parseInlineTokens(unclosedUrl);
elapsedMs = Number(process.hrtime.bigint() - start) / 1e6;
assert.ok(elapsedMs < 200, `slow parse (unclosedUrl): ${elapsedMs}ms`);
assert.ok(!tokens.some((tok) => tok.type === "link" && tok.children.some((c) => c.value === "Doc")));

const unsafe = parseInlineTokens("[bad](javascript:alert(1))");
assert.ok(!unsafe.some((tok) => tok.type === "link"));
assert.strictEqual(unsafe.map((tok) => tok.value || "").join(""), "bad");
"""
        proc = subprocess.run([NODE, "-e", script, str(app_js)], capture_output=True, text=True, timeout=5)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
