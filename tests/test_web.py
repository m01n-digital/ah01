"""Exercise the HTTP contract over loopback with isolated run storage and a recorded Rex adapter."""
import hashlib
import io
import json
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import threading
import time
from functools import partial
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from tests.helpers import Completed, FakeRex, IsolatedCase
from ah01 import __version__, gallery, protocol, runs, web

NODE = shutil.which("node")


class SoloWebTest(IsolatedCase):
    def test_readiness_is_not_a_user_question(self):
        for prompt in protocol.SOLO_START_PROMPTS.values():
            self.assertIn(prompt, web.START_COMMANDS)
            self.assertTrue(protocol.is_start_prompt(prompt))
            for prefix in ("", "[AH01 Solo | Bus: example]\nRules\n\n"):
                row = dict(type="USER_INPUT", content=prefix + prompt)
                self.assertIsNone(web.visible_message(row, "agy")[0])
                row["content"] = prefix + "Check the change"
                self.assertEqual(web.visible_message(row, "agy")[0]["text"], "Check the change")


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
        self.preferences = Path(self.home, "rex.plist")
        self.bundles = [Path(self.tmp, f"themes-{i}.json") for i in range(2)]
        self.server = web.create_server("127.0.0.1", 0, [self.root], self.adapter, self.assets,
                                        theme_loader=partial(web.rex_theme, self.preferences, self.bundles))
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
            self.assertIn("media-src 'self';", headers["Content-Security-Policy"])
            if name != "main.css":
                self.assertEqual(headers["Cache-Control"], "no-cache")
            if name == "sw.js":
                self.assertEqual(headers["Service-Worker-Allowed"], "/")
        (self.assets / "secret.css").symlink_to(self.assets / "index.html")
        (self.assets / "invalid.txt").write_text("private")
        for name in ("../index.html", "%2e%2e%2findex.html", "%5cindex.html", "secret.css", "invalid.txt",
                     "missing.svg", "%2Findex.html"):
            self.request("/assets/" + name, status=404)
        self.request("/api/conductors", headers={"Host": "foreign.example"}, status=403)

    def json_post(self, url, body, status=200):
        return self.request(url, json.dumps(body).encode(), self.headers, status)[0]

    def add_media(self):
        image = Path(self.tmp, "sample.png").resolve()
        video = image.with_suffix(".mp4")
        image.write_bytes(gallery.PNG_HEADER)
        video.write_bytes(bytes(range(256)) * 516)
        path = self.bus / protocol.GALLERY_FILE
        gallery.update_manifest(path, gallery.media_paths([image, video]), caption="Sample")
        return path, image, video

    def test_gallery_snapshot_and_conductor_fields(self):
        self.manifest["cwd"] = self.home
        self.save_manifest()
        empty = self.request(self.chat + "gallery")[0]
        self.assertEqual(empty, dict(window_id=self.wid, revision=0, current=0, review=None, items=[],
                                     summary=dict(total=0, up=0, down=0, neutral=0, notes=0)))
        self.request("/api/conductors/window:gone/gallery", status=404)
        path, image, video = self.add_media()
        video.unlink()
        gallery.set_vote(path, image, "up")
        gallery.set_note(path, image, "Yes")
        gallery.complete_review(path)
        data = self.request(self.chat + "gallery")[0]
        self.assertNotIn(str(image.parent), json.dumps(data))
        self.assertEqual(data["summary"], dict(total=2, up=1, down=0, neutral=1, notes=1))
        self.assertEqual(data["summary"], data["review"]["summary"])
        first = data["items"][0]
        self.assertEqual(first, dict(index=0, id=hashlib.sha256(str(image).encode()).hexdigest()[:16],
                                     kind="image", name=image.name, caption="Sample", vote="up", note="Yes",
                                     missing=False, media_url=first["media_url"]))
        self.assertRegex(first["media_url"], r"^/api/conductors/window%3Amain/gallery/0/media\?rev=4&v=[a-f0-9]{8}$")
        self.assertTrue(data["items"][1]["missing"])
        for info in (self.request("/api/conductors")[0]["conductors"][0],
                     self.request(self.chat + "messages")[0]["conductor"]):
            self.assertEqual((info["gallery_count"], info["gallery_review_done"], info["cwd"]), (2, True, self.home))
        self.request(data["items"][1]["media_url"], status=404)

    def test_gallery_rejects_bad_manifests_on_read_and_edit(self):
        path, image, _ = self.add_media()
        valid = path.read_bytes()
        path.unlink()
        outside = Path(self.tmp, "outside.json")
        outside.write_bytes(valid)
        path.symlink_to(outside)
        for content in (None, b"", b"{}", valid + b" " * protocol.BOARD_SCAN_BYTES):
            if content is not None:
                path.unlink()
                path.write_bytes(content)
            self.request(self.chat + "gallery", status=400)
            self.request(self.chat + "gallery/0/media", status=400)
            self.json_post(self.chat + "gallery/review", dict(action="complete"), 400)
            info = self.request("/api/conductors")[0]["conductors"][0]
            self.assertEqual((info["gallery_count"], info["gallery_review_done"]), (0, False))
        self.assertEqual(outside.read_bytes(), valid)
        data = json.loads(valid)
        data["items"][0]["path"] = str(image.with_suffix(".svg"))
        path.write_text(json.dumps(data))
        self.request(self.chat + "gallery/0/media", status=400)

    def test_media_streams_and_ranges(self):
        _, image, video = self.add_media()
        img, movie = [item["media_url"] for item in self.request(self.chat + "gallery")[0]["items"]]
        for url, path, mime in ((img, image, "image/png"), (movie, video, "video/mp4")):
            body, headers = self.request(url)
            self.assertEqual((body, headers.get_content_type()), (path.read_bytes(), mime))
            self.assertEqual((headers["Accept-Ranges"], headers["Content-Disposition"]), ("bytes", "inline"))
        raw = video.read_bytes()
        for value, start, end in [("1-70000", 1, 70000), ("65535-", 65535, len(raw)-1),
                                  ("-3", len(raw)-3, len(raw)-1), ("-999999", 0, len(raw)-1),
                                  ("131070-999999", 131070, len(raw)-1)]:
            body, headers = self.request(movie, headers={"Range": "bytes=" + value}, status=206)
            self.assertEqual(body, raw[start:end+1])
            self.assertEqual(headers["Content-Range"], f"bytes {start}-{end}/{len(raw)}")
            self.assertEqual(int(headers["Content-Length"]), end-start+1)
        for value in ("bytes=7-1", "bytes=999999-", "bytes=-0", "bytes=-", "bytes=a-1", "items=1-3", "bytes=0-1,3-4"):
            _, headers = self.request(movie, headers={"Range": value}, status=416)
            self.assertEqual(headers["Content-Range"], f"bytes */{len(raw)}")
        video.write_bytes(b"")
        self.request(movie, status=404)
        movie = self.request(self.chat + "gallery")[0]["items"][1]["media_url"]
        self.assertEqual(self.request(movie)[0], b"")
        self.request(movie, headers={"Range": "bytes=0-"}, status=416)

    def test_issued_media_url_keeps_its_file_after_removals(self):
        first = Path(self.tmp, "a.png").resolve()
        kept, other = first.with_name("c.mp4"), first.with_name("d.mp4")
        first.write_bytes(gallery.PNG_HEADER)
        kept.write_bytes(b"C" * 70000)
        other.write_bytes(b"D" * 90000)
        path = self.bus / protocol.GALLERY_FILE
        gallery.update_manifest(path, gallery.media_paths([first, kept, other]))
        urls = [item["media_url"] for item in self.request(self.chat + "gallery")[0]["items"]]
        self.assertIn("/gallery/1/media?", urls[1])
        version = urls[1].rpartition("v=")[2]

        def serves_kept(url):
            body, headers = self.request(url)
            self.assertEqual((body, headers.get_content_type()), (kept.read_bytes(), "video/mp4"))
            body, headers = self.request(url, headers={"Range": "bytes=65536-"}, status=206)
            self.assertEqual((body, headers["Content-Range"]), (b"C" * 4464, "bytes 65536-69999/70000"))

        serves_kept(urls[1])
        gallery.remove_items(path, [first])
        # Index 1 now belongs to the other video. The issued URL still names its own file.
        self.assertEqual(self.request(self.chat + "gallery/1/media")[0], other.read_bytes())
        serves_kept(urls[1])
        self.assertEqual(self.request(urls[2])[0], other.read_bytes())
        self.request(urls[0], status=404)
        fresh = [item["media_url"] for item in self.request(self.chat + "gallery")[0]["items"]]
        self.assertIn("/gallery/0/media?", fresh[0])
        serves_kept(fresh[0])
        for query in ("v=", "v=" + version + "&v=" + version, "v=00000000", "&".join(["v=" + version] * 40)):
            self.request(self.chat + "gallery/0/media?" + query, status=404)
        os.utime(kept, ns=(1, 1))
        for url in (urls[1], fresh[0]):
            self.request(url, status=404)
            self.request(url, headers={"Range": "bytes=0-"}, status=404)
        serves_kept(self.request(self.chat + "gallery")[0]["items"][0]["media_url"])
        gallery.remove_items(path, [kept])
        for url in (urls[1], fresh[0]):
            self.request(url, status=404)
            self.request(url, headers={"Range": "bytes=0-"}, status=404)
        self.assertEqual(self.request(urls[2])[0], other.read_bytes())

    def test_media_only_serves_registered_regular_files_within_limits(self):
        path, image, video = self.add_media()
        secret = image.with_name("other.png")
        secret.write_bytes(b"other")
        for idx in ("2", "-1", "+0", "%2e%2e", "%2Fetc", "1.0", "other.png", "9" * 5000):
            self.request(self.chat + "gallery/" + idx + "/media", status=404)
        media = self.chat + "gallery/0/media"
        self.assertEqual(self.request(media + "?path=other.png")[0], gallery.PNG_HEADER)
        for file, url, limit in ((image, media, 64), (video, self.chat + "gallery/1/media", 512)):
            with file.open("wb") as handle:
                handle.truncate(limit * 1024 * 1024 + 1)
            self.request(url, headers={"Range": "bytes=0-0"}, status=413)
        image.unlink()
        image.symlink_to(secret)
        self.request(media, status=404)
        image.unlink()
        os.mkfifo(image)
        self.request(media, status=404)
        alias = image.parent / "alias"
        alias.symlink_to(image.parent, target_is_directory=True)
        data = json.loads(path.read_bytes())
        for reference in (str(alias / secret.name), str(image.parent) + "/alias/../other.png"):
            data["items"][0]["path"] = reference
            path.write_text(json.dumps(data))
            self.request(media, status=404)

    def test_review_is_deterministic_and_revision_checked(self):
        url = self.chat + "gallery/review"
        self.json_post(url, dict(action="complete"), 400)
        path, _, _ = self.add_media()
        for revision, vote in enumerate(("up", "up", "down", "clear", "up", None), start=1):
            data = self.json_post(url, dict(action="vote", index=1, vote=vote, revision=revision))
            self.assertEqual((data["revision"], data["current"], data["items"][1]["vote"]),
                             (revision + 1, 1, None if vote == "clear" else vote))
            self.assertEqual("voted_at" in json.loads(path.read_bytes())["items"][1], vote in ("up", "down"))
        for body in (dict(action="vote", index=1, vote="up"), dict(action="note", index=0, note="later"),
                     dict(action="complete")):
            self.json_post(url, dict(body, revision=1), 409)
        for body in (dict(action="vote", index=True, vote="up"), dict(action="vote", index=2, vote="up"),
                     dict(action="vote", index=0, vote="bad"), dict(action="vote", index=0),
                     dict(action="note", index=0, note=None), dict(action="note", index=-1, note="n"),
                     dict(action="complete", revision=True), dict(action="complete", revision="1"), dict(action=[])):
            self.json_post(url, body, 400)
        data = self.json_post(url, dict(action="note", index=0, note="A\nB " + "z" * 400))
        self.assertEqual(data["items"][0]["note"], "A B " + "z" * 296)
        self.assertEqual(data.pop("ok"), True)
        self.assertEqual(data, self.request(self.chat + "gallery")[0])
        self.json_post(url, dict(action="note", index=0, note=""))
        self.assertNotIn("note", json.loads(path.read_bytes())["items"][0])

    def test_null_review_revision_uses_current_gallery(self):
        self.add_media()
        url = self.chat + "gallery/review"
        actions = [dict(action="vote", index=1, vote="up"), dict(action="note", index=1, note="Good"),
                   dict(action="complete")]
        with patch.object(self.adapter, "handover_state", return_value={"idle": False}):
            for revision, action in enumerate(actions, start=2):
                result = self.json_post(url, dict(action, revision=None))
                self.assertEqual(result["revision"], revision)
        self.assertEqual(result["review"]["summary"], dict(total=2, up=1, down=0, neutral=1, notes=1))

    def test_concurrent_reviews_preserve_one_revision(self):
        self.add_media()
        replies = []
        barrier = threading.Barrier(2)
        def vote(value):
            req = Request(self.base + self.chat + "gallery/review", data=json.dumps(
                dict(action="vote", index=1, vote=value, revision=1)).encode(), headers=self.headers)
            barrier.wait(timeout=5)
            try:
                with urlopen(req, timeout=5) as response:
                    replies.append(response.status)
            except HTTPError as error:
                replies.append(error.code)
                error.close()
        threads = [threading.Thread(target=vote, args=(value,)) for value in ("up", "down")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertCountEqual(replies, [200, 409])
        self.assertEqual(self.request(self.chat + "gallery")[0]["revision"], 2)

    def test_review_wakes_only_idle_foreground_and_survives_delivery_failure(self):
        path, _, _ = self.add_media()
        idle = dict(idle=True, working_visible=False, pending_input=[], error=None)
        url = self.chat + "gallery/review"
        for state in (dict(idle=False), dict(working_visible=True), dict(pending_input=["draft"]), dict(error="busy"), {}):
            with patch.object(self.adapter, "handover_state", return_value=idle | state if state else {}):
                result = self.json_post(url, dict(action="complete"))
            self.assertEqual(result["delivery"], "saved")
            self.assertTrue(result["review"]["completed_at"])
            self.assertEqual(result["review"], json.loads(path.read_bytes())["review"])
        self.rex.answers[("block", "call", "process")] = {"foreground": {"name": "zsh"}}
        with patch.object(self.adapter, "handover_state", return_value=idle) as handover:
            self.assertEqual(self.json_post(url, dict(action="complete"))["delivery"], "saved")
            handover.assert_not_called()
        self.assertFalse(self.rex.sent("api", "call", "block.event"))
        self.rex.answers[("block", "call", "process")] = {"foreground": {"name": "agy"}}
        with patch.object(self.adapter, "handover_state", return_value=idle):
            sent = self.json_post(url, dict(action="complete"))
            self.assertEqual(sent["delivery"], "sent")
            event = json.loads(self.rex.sent("api", "call", "block.event")[0][-1])
            self.assertEqual(event["event"]["payload"]["text"], gallery.review_trigger(path, sent["summary"]))
            self.rex.answers[("api", "call", "block.event")] = Completed(returncode=1)
            self.assertEqual(self.json_post(url, dict(action="complete"))["delivery"], "saved")
        changed = self.json_post(url, dict(action="vote", vote="up", index=0))
        self.assertIsNone(changed["review"])

    def test_new_post_routes_share_request_guards(self):
        for url in (self.chat + "gallery/review", "/api/conductors"):
            for headers, body, status in [
                ({}, b"{}", 403), ({"Origin": "https://foreign.example"}, b"{}", 403),
                ({"Host": "foreign.example"}, b"{}", 403), ({"Content-Type": "text/plain"}, b"{}", 400),
                ({}, b"[]", 400), ({}, b"{", 400), ({}, b"x" * 65537, 413),
            ]:
                actual = {} if status == 403 and not headers else self.headers | headers
                self.request(url, body, actual, status)
        self.assertFalse(self.rex.calls)

    def start_fixture(self):
        locations = patch.dict(web.agents._CANDIDATES, {agent: () for agent in web.agents.VALID_AGENTS})
        locations.start()
        self.addCleanup(locations.stop)
        self.fake_bin("agy")
        self.fake_bin("claude")
        self.server.launcher = "/opt/example/ah01"
        self.server.ready_timeout = 0
        self.server.model_loader = Mock(return_value=dict(
            agy=dict(default_model="fast", efforts=["medium"], models=[dict(slug="fast", display_name="Fast",
                                                                            efforts=["medium"])]),
            claude=dict(default_effort="high", efforts=["high"], models=[dict(slug="sonnet", efforts=["high"])])))
        self.rex.answers[("window", "new")] = dict(window_id="window:fresh", block_ids=["block:fresh"])
        self.rex.answers[("new", "-c")] = dict(session_id="session:new", initial_windows=[
            dict(window_id="window:fresh", block_ids=["block:fresh"])])

    def test_start_options_live_agents_models_sessions_and_recent_directories(self):
        self.start_fixture()
        self.write(self.config_file, 'default_conductor = "codex"\n')
        self.rex.answers[("ls", "--json")]["sessions"].reverse()
        self.rex.answers[("ls", "--json")]["sessions"][0]["window_count"] = 3
        extra = self.root / "more"
        self.server.roots.append(extra)
        for i in range(15):
            folder = Path(self.tmp, f"project-{i}")
            folder.mkdir()
            self.write(str(extra / "runs" / str(i) / "manifest.json"), json.dumps(dict(
                cwd=str(folder), created_at=f"2025-04-{i+1:02d}T00:00:00Z")))
        alias = Path(self.tmp, "alias")
        alias.symlink_to(folder)
        self.manifest.update(cwd=str(alias), updated_at="2025-06-01T00:00:00Z")
        self.save_manifest()
        self.write(str(extra / "runs" / "missing" / "manifest.json"), json.dumps(dict(cwd=str(folder / "missing"))))
        url = "/api/new-conductor-options"
        opts = self.request(url)[0]
        self.assertEqual((opts["default_agent"], opts["default_session_id"]), ("agy", "session:a"))
        self.assertEqual(opts["sessions"][0], dict(id="session:b", label="Second", window_count=3))
        self.assertEqual(opts["home_dir"], self.home)
        self.assertEqual(opts["default_cwd"], str(folder.resolve()))
        self.assertEqual([item["name"] for item in opts["recent_cwds"]], [f"project-{i}" for i in range(14, 2, -1)])
        self.assertTrue(opts["recent_cwds"][0]["last_used"])
        self.assertEqual([a["id"] for a in opts["agents"]], ["agy", "claude"])
        self.assertEqual(opts["agents"][0], dict(id="agy", label="Antigravity (agy)", efforts=["medium"],
                         default_model="fast", default_effort="", models=[dict(slug="fast", label="Fast", efforts=["medium"])]))
        self.assertEqual(opts["agents"][1]["models"][0]["label"], "sonnet")
        self.write(self.config_file, 'default_conductor = "claude"\n')
        self.assertEqual(self.request(url)[0]["default_agent"], "claude")
        self.server.model_loader.assert_called_once_with()
        self.server.models_expire = 0
        self.assertEqual(len(self.request(url)[0]["agents"]), 2)
        self.assertEqual(self.server.model_loader.call_count, 2)
        self.write(self.config_file, 'enabled_agents = ["claude", "codex"]\n')
        self.assertEqual([a["id"] for a in self.request(url)[0]["agents"]], ["claude"])
        Path(self.bin, "claude").unlink()
        self.assertEqual(self.request(url)[0]["default_agent"], "")
        self.assertEqual(self.request(url)[0]["agents"], [])

    def test_one_tap_start_existing_and_automatic_new_session(self):
        self.start_fixture()
        url = "/api/conductors"
        cwd = str(Path(self.home).resolve())
        command = ["--json", "--", self.server.launcher, "--agent", "agy"]
        data = self.json_post(url, {}, 201)
        self.assertEqual(data, dict(ok=True, window_id="window:fresh", block_id="block:fresh", session_id="session:a",
                                    ready=False, conductor=None))
        self.assertEqual(self.rex.sent("window", "new")[0][2:],
                         ["window", "new", "-s", "session:a", "-c", cwd, "--focus=false", *command])
        self.rex.answers[("ls", "--json")] = {"sessions": []}
        result = self.json_post(url, {"prompt": "ignored"}, 201)
        self.assertEqual(result["session_id"], "session:new")
        self.assertEqual(self.rex.sent("new", "-c")[-1][2:], ["new", "-c", cwd, *command])
        self.assertFalse(self.rex.sent("api", "call", "block.event"))
        self.server.model_loader.assert_not_called()

    def test_empty_and_null_start_fields_match_omitted_fields(self):
        self.start_fixture()
        fields = ("agent", "cwd", "session_id", "session_mode", "session_name", "window_name", "model", "effort")
        url = "/api/conductors"
        for existing in (True, False):
            if not existing:
                self.rex.answers[("ls", "--json")] = {"sessions": []}
            baseline = self.json_post(url, {}, 201)
            argv = self.rex.sent("new", "-c")[-1]
            for value in ("", None):
                bodies = [dict.fromkeys(fields, value)]
                if existing:
                    bodies.append(dict(session_mode="existing", session_id=value))
                for body in bodies:
                    with self.subTest(existing=existing, body=body):
                        with patch.object(self.adapter, "rex_json", wraps=self.adapter.rex_json) as rex_json:
                            self.assertEqual(self.json_post(url, body, 201), baseline)
                        self.assertEqual(self.rex.sent("new", "-c")[-1], argv)
                        separator = argv.index("--json")
                        rex_json.assert_any_call(argv[2:separator], argv[separator+2:], timeout=5.0)

    def test_claude_discovery_outside_path(self):
        self.start_fixture()
        Path(self.bin, "claude").unlink()
        self.write(self.config_file, 'enabled_agents = ["claude"]\n')
        executable = Path(self.home, ".local/share/claude/versions/1.2.3")
        executable.parent.mkdir(parents=True)
        executable.touch(mode=0o700)
        self.assertIsNone(shutil.which("claude"))
        self.assertEqual(self.request("/api/new-conductor-options")[0]["default_agent"], "claude")
        self.json_post("/api/conductors", {}, 201)
        self.assertEqual(self.rex.sent("new", "-c")[-1][-2:], ["--agent", "claude"])

    def test_explicit_new_session_names_options_and_ready_poll(self):
        self.start_fixture()
        self.server.ready_timeout = 1
        def launch(argv):
            self.windows.append(dict(window_id="window:fresh", label="Fresh", layers=[dict(blocks=[
                dict(block_id="block:fresh", label="conductor")])]))
            self.manifest.update(window_id="window:fresh", conductor_block_id="block:fresh")
            self.bind(self.root, self.bus, "window:fresh")
            self.save_manifest()
            return dict(session_id="session:a", initial_windows=[dict(window_id="window:fresh", block_ids=["block:fresh"])])
        self.rex.answers[("new", "-c")] = launch
        payload = dict(agent="claude", cwd="~", window_name=" Task ", session_mode="new", session_name=" Build ",
                       effort="HIGH", model="model-1.0:v/test", prompt="ignore this")
        result = self.json_post("/api/conductors", payload, 201)
        self.assertTrue(result["ready"])
        self.assertEqual(result["conductor"]["window_id"], "window:fresh")
        self.assertEqual(self.rex.sent("new", "-c")[-1][2:], ["new", "-c", str(Path(self.home).resolve()),
                         "--window", "Task", "Build", "--json", "--", self.server.launcher, "--agent", "claude",
                         "--model", "model-1.0:v/test", "--effort", "high"])
        self.assertEqual(len(self.rex.sent("new", "-c")), 1)

    def test_start_rejects_invalid_arguments_before_launch(self):
        self.start_fixture()
        self.fake_bin("codex")
        for key, values in dict(agent=("codex", "-x", False), model=("--help", "a b", "a\nb", 3),
                                cwd=("/no/such/directory", "a\x00b", "a\nb", 0),
                                session_id=("session:unknown", "--json"), effort=("wrong", [], "--high"),
                                session_mode=("weird", "replace"), session_name=(" -x ", "a\nb", "a"*65),
                                window_name=(" -- ", "a\tb", "a"*65)).items():
            for value in values:
                with self.subTest(key=key, value=value):
                    self.json_post("/api/conductors", {key: value}, 400)
        Path(self.bin, "agy").unlink()
        self.json_post("/api/conductors", {"agent": "agy"}, 400)
        self.write(self.config_file, 'enabled_agents = ["codex"]\n')
        self.json_post("/api/conductors", {}, 400)
        self.assertFalse(self.rex.sent("new", "-c"))

    def theme(self):
        result, headers = self.request("/api/theme")
        self.assertEqual(headers.get_content_type(), "application/json")
        self.assertEqual(headers["Content-Security-Policy"], web.CSP)
        fields = ("background", "foreground", "cursor", "cursor_text", "selection_bg", "selection_fg", "accent")
        self.assertEqual(set(result), {"source", "id", "name", "appearance", "interface_style", "ansi", *fields})
        self.assertEqual(len(result["ansi"]), 16)
        for color in [*result["ansi"], *(result[k] for k in fields)]:
            self.assertRegex(color, r"^#[0-9a-f]{6}\Z")
        return result

    def test_theme_bundled_and_system_appearance(self):
        dark = dict(id="night", name="Night", source=dict(background="#000000", foreground="#ABCDEF",
                    cursor="#7890ab", cursorText="#012345", selectionBackground="#234567",
                    selectionForeground="#456789", ansi=["#00ff00"] * 20))
        light = dict(id="day", name="Day", source=dict(background="#ffffff"))
        self.bundles[1].write_text(json.dumps([dark, light]))
        prefs = {"Workspace.darkThemeID": "night", "Workspace.lightThemeID": "day",
                 "Workspace.interfaceStyle": "modern"}
        for mode, system_style, expected in [("light", None, "day"), ("dark", None, "night"),
                                              ("system", "Dark", "night"), ("system", "", "day"),
                                              ("system", None, "night")]:
            with self.subTest(mode=mode, system=system_style):
                self.preferences.write_bytes(plistlib.dumps({**prefs, "Workspace.appearance": mode}))
                system = self.preferences.with_name(".GlobalPreferences.plist")
                if system_style is None:
                    system.unlink(missing_ok=True)
                else:
                    system.write_bytes(plistlib.dumps({"AppleInterfaceStyle": system_style} if system_style else {}))
                theme = self.theme()
                self.assertEqual((theme["id"], theme["appearance"], theme["interface_style"]),
                                 (expected, "light" if expected == "day" else "dark", "modern"))
                if expected == "night":
                    self.assertEqual([theme[k] for k in ("source", "name", "foreground", "cursor_text",
                                     "selection_bg", "selection_fg", "ansi", "accent")],
                                     ["rex", "Night", "#abcdef", "#012345", "#234567", "#456789",
                                      ["#00ff00"] * 16, "#00ff00"])
        self.bundles[0].write_text(json.dumps([{**dark, "name": "First"}]))
        self.assertEqual(self.theme()["name"], "First")
        self.bundles[0].write_text(json.dumps([{**dark, "name": "Updated"}]))
        self.assertEqual(self.theme()["name"], "Updated")

    def test_theme_custom_priority_and_color_fallbacks(self):
        palette = dict(background="#000000", foreground=dict(red=-1, green=.5, blue=1.5, alpha=1),
                       cursor="#AAFFEE", selectionBackground="#fff; color:red", selectionForeground={},
                       ansi=["#112233", None, {}, "#ABCDEF", "#000000"])
        raw = json.dumps([dict(id="custom", name="Custom", palette=palette)])
        self.bundles[0].write_text(json.dumps([dict(id="custom", name="Bundled", source={})]))
        for custom in (raw.encode(), raw):
            self.preferences.write_bytes(plistlib.dumps({"Workspace.darkThemeID": "custom",
                    "Workspace.customThemes": custom}, fmt=plistlib.FMT_BINARY))
            theme = self.theme()
            self.assertEqual([theme[k] for k in ("name", "interface_style", "foreground", "accent")],
                             ["Custom", "useTheme", "#0080ff", "#aaffee"])
            self.assertEqual(theme["selection_bg"], web.DEFAULT_THEME["selection_bg"])
            self.assertEqual(theme["ansi"][5:], web.DEFAULT_THEME["ansi"][5:])
            self.assertEqual(theme["ansi"][:5], ["#112233", *web.DEFAULT_THEME["ansi"][1:3], "#abcdef", "#000000"])

    def test_theme_missing_invalid_and_host_check(self):
        self.request("/api/theme", headers={"Host": "foreign.example"}, status=403)
        self.assertEqual(self.theme(), web.DEFAULT_THEME)
        self.preferences.write_bytes(b"<?xml version='1.0'?><plist><dict>")
        self.assertEqual(self.theme(), web.DEFAULT_THEME)
        self.preferences.write_bytes(plistlib.dumps({"Workspace.darkThemeID": "unknown",
                                                    "Workspace.customThemes": "invalid"}))
        self.bundles[0].write_bytes(b"{")
        valid = Path(self.tmp, "elsewhere.json")
        valid.write_text(json.dumps([dict(id="unknown", source={})]))
        self.bundles[1].symlink_to(valid)
        self.assertEqual(self.theme(), web.DEFAULT_THEME)
        self.bundles[0].write_bytes(valid.read_bytes() + b" " * web.THEME_BYTES)
        self.assertEqual(self.theme(), web.DEFAULT_THEME)
        with patch.object(sys, "platform", "linux"), patch.object(web, "regular_bytes") as read:
            self.assertEqual(web.rex_theme(), web.DEFAULT_THEME)
            read.assert_not_called()
        self.assertFalse(self.rex.calls)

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

    def test_stitched_handover_history_and_active_destination(self):
        folder = self.runtime / ".ctx"
        old = self.rows("agy", [dict(type="USER_INPUT", content="Question"),
                                dict(type="PLANNER_RESPONSE", content="Previous answer", model="old-model")])
        old_ctx = folder / "_conductor-block_main.json"
        entry = json.loads(old_ctx.read_bytes())
        entry["measured_at"] = "2025-01-03T12:00:00Z"
        old_ctx.write_text(json.dumps(entry))
        # The same transcript in an earlier legacy context must appear only once.
        (folder / "_dirigent-block_alias.json").write_text(json.dumps(
            dict(pane_id="block:alias", role="dirigent", agent="agy", transcript_path=str(old),
                 measured_at="2025-01-02T11:00:00Z")))
        hidden = Path(self.tmp, "worker.jsonl")
        hidden.write_text(json.dumps(dict(type="USER_INPUT", content="Worker message")))
        for filename, role in [("_conductor-block_worker", "worker"), ("worker", "")]:
            (folder / (filename + ".json")).write_text(json.dumps(
                dict(block_id="block:worker", role=role, agent="agy", transcript_path=str(hidden))))
        (folder / "_dirigent-block_link.json").symlink_to(folder / "worker.json")

        old_bid = self.bid
        self.bid = "block:next"
        self.blocks.append(dict(block_id=self.bid, label="successor"))
        self.manifest.update(conductor_block_id=self.bid, agent="codex")
        self.save_manifest()

        def chat(limit=80):
            data = self.request(self.chat + f"messages?limit={limit}")[0]
            self.assertEqual(data["source"], "transcript")
            return data["messages"]

        def preview():
            return self.request("/api/conductors")[0]["conductors"][0]["last_message"]

        start = dict(type="event_msg", payload=dict(type="user_message", message="▶ Take over the handover"))
        for rows in (None, [], [start]):
            if rows is not None:
                self.rows("codex", rows, "new.jsonl")
            previous = chat()
            self.assertEqual([(m["text"], m["block_id"]) for m in previous],
                             [("Question", old_bid), ("Previous answer", old_bid)])
            last = preview()
            self.assertEqual((last["role"], last["text"]), ("assistant", "Previous answer"))
        self.assertEqual(self.post("Continue")["block_id"], self.bid)
        question = "What does ▶ Take over handover do?"
        self.rows("codex", [start, dict(type="event_msg", timestamp="2025-01-01T11:00:00Z",
                                        payload=dict(type="user_message", message=question))], "new.jsonl")
        messages = chat()
        self.assertEqual(messages[:2], previous)
        self.assertEqual(messages[2], dict(id="handover-main-next", role="system", kind="handover", text="",
                                           block_id=self.bid, timestamp=messages[3]["timestamp"]))
        self.assertTrue(messages[2]["timestamp"])
        self.assertEqual([(m["text"], m["block_id"]) for m in messages[3:]], [(question, self.bid)])
        self.assertEqual(chat(2), messages[1:])
        self.assertEqual(chat(1), messages[-1:])
        self.assertEqual(preview()["role"], "user")

    def test_predecessor_order_and_empty_sessions(self):
        folder = self.runtime / ".ctx"
        for bid, day in [("z", 1), ("a", 3), ("silent", 2)]:
            path = Path(self.tmp, bid + ".jsonl")
            body = "▶ Dirigent bereitmachen" if bid == "silent" else bid
            path.write_text(json.dumps(dict(type="user", message=dict(role="user", content=body))))
            (folder / f"_dirigent-block_{bid}.json").write_text(json.dumps(
                dict(role="dirigent", agent="claude", transcript_path=str(path),
                     measured_at=f"2025-01-0{day}T10:00:00Z")))
        # Active block shares a predecessor's transcript and owns its messages.
        self.rows("agy", [dict(type="USER_INPUT", content="▶ Handover übernehmen"),
                          dict(type="PLANNER_RESPONSE", content="Current")])
        active = json.loads((folder / "_conductor-block_main.json").read_bytes())
        (folder / "_conductor-block_duplicate.json").write_text(json.dumps({**active, "block_id": "block:duplicate"}))
        messages = self.request(self.chat + "messages")[0]["messages"]
        self.assertEqual([(m["role"], m["text"], m["block_id"]) for m in messages], [
            ("user", "z", "block:z"), ("system", "", "block:a"), ("user", "a", "block:a"),
            ("system", "", self.bid), ("assistant", "Current", self.bid)])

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

    def test_runtime_prefers_dir_with_ctx_over_stray_runtime(self):
        shutil.rmtree(self.runtime)
        self.runtime.mkdir()
        (self.runtime / "quota.json").write_text("{}")
        real = self.bus / ".laufzeit"
        (real / ".ctx").mkdir(parents=True)
        (real / "workers.json").write_text(json.dumps({"block:w": {}}))
        path = Path(self.tmp, "transcript.jsonl")
        path.write_text(json.dumps(dict(type="PLANNER_RESPONSE", content="Real answer")) + "\n")
        entry = dict(agent="agy", block_id=self.bid, transcript_path=str(path))
        key = runs.ctx_key("conductor", "", self.bid)
        (real / ".ctx" / (key + ".json")).write_text(json.dumps(entry))
        self.assertEqual(web.runtime_dir(self.bus), real)
        items = self.request("/api/conductors")[0]["conductors"]
        self.assertEqual((len(items), items[0]["worker_count"]), (1, 1))
        data = self.request(self.chat + "messages")[0]
        self.assertEqual(data["source"], "transcript")
        self.assertEqual([m["text"] for m in data["messages"]], ["Real answer"])

    def test_runtime_dir_edge_cases(self):
        bus = Path(self.tmp, "edge-bus")
        bus.mkdir()
        self.assertEqual(web.runtime_dir(bus), bus / ".runtime")
        (bus / ".runtime" / ".ctx").mkdir(parents=True)
        (bus / "other" / ".ctx").mkdir(parents=True)
        self.assertEqual(web.runtime_dir(bus), bus / ".runtime")
        shutil.rmtree(bus / ".runtime" / ".ctx")
        self.assertEqual(web.runtime_dir(bus), bus / "other")
        (bus / "second" / ".ctx").mkdir(parents=True)
        self.assertIsNone(web.runtime_dir(bus))
        shutil.rmtree(bus / "other")
        shutil.rmtree(bus / "second")
        self.assertEqual(web.runtime_dir(bus), bus / ".runtime")
        outside = Path(self.tmp, "outside")
        (outside / ".ctx").mkdir(parents=True)
        (bus / "link").symlink_to(outside, target_is_directory=True)
        self.assertEqual(web.runtime_dir(bus), bus / ".runtime")

    def test_runtime_dir_ignores_symlinked_ctx(self):
        outside = Path(self.tmp, "outside-ctx")
        outside.mkdir()
        bus = Path(self.tmp, "ctx-link-bus")
        (bus / ".runtime").mkdir(parents=True)
        (bus / ".runtime" / ".ctx").symlink_to(outside, target_is_directory=True)
        (bus / "valid" / ".ctx").mkdir(parents=True)
        self.assertEqual(web.runtime_dir(bus), bus / "valid")
        other = Path(self.tmp, "ctx-link-sibling")
        (other / ".runtime" / ".ctx").mkdir(parents=True)
        (other / "linked").mkdir()
        (other / "linked" / ".ctx").symlink_to(outside, target_is_directory=True)
        self.assertEqual(web.runtime_dir(other), other / ".runtime")
        shutil.rmtree(other / ".runtime")
        (other / "valid" / ".ctx").mkdir(parents=True)
        self.assertEqual(web.runtime_dir(other), other / "valid")

    def test_symlinked_runtime_is_rejected_without_reading_registry(self):
        outside = Path(self.tmp, "outside-runtime")
        outside.mkdir()
        (outside / "workers.json").write_text(json.dumps({"block:w": {}}))
        shutil.rmtree(self.runtime)
        self.runtime.symlink_to(outside, target_is_directory=True)
        read = web.read_object
        seen = []
        with patch.object(web, "read_object", side_effect=lambda path, *a, **k: (seen.append(Path(path)), read(path, *a, **k))[1]):
            self.assertEqual(self.request("/api/conductors")[0]["conductors"], [])
        self.assertNotIn(outside / "workers.json", seen)
        self.assertNotIn(self.runtime / "workers.json", seen)

    def test_clean_capture_is_linear_and_strips_escapes(self):
        for hostile in ("\x1b]" * 20000, "\x1b]" + "a" * 50000, "\x1b[" * 20000, "\x1b[" + "0" * 50000,
                        "\u2500" * 9 + " " * 20000, "---\n" * 20000 + "x", "--- " + " " * 50000 + "x\n" * 5000,
                        ("\u2500" * 9 + " ") * 5000):
            start = time.monotonic()
            web.clean_capture(hostile)
            self.assertLess(time.monotonic() - start, 0.5)
        self.assertEqual(web.clean_capture("\x1b[1;32mA\x1b[0m\x1b]0;t\x07B\x1b]8;;u\x1b\\C"), "ABC")

    def test_capture_fallback_shrinks_long_rules(self):
        self.rex.answers[("capture",)] = (
            "\x1b[32mTitle\x1b[0m\n" + "\u2500" * 40 + "\n" + "\u2501" * 12 + "\n  " + "\u2550" * 10
            + "  \nbody\n\u251c\u2500\u2500 item\n\u2514\u2500\u2500 last\na \u2500\u2500> b\n"
            + "\u2500" * 9 + "\n")
        text = self.request(self.chat + "messages")[0]["messages"][0]["text"]
        self.assertEqual(text, "Title\n---\nbody\n\u251c\u2500\u2500 item\n\u2514\u2500\u2500 last\na \u2500\u2500> b\n"
                         + "\u2500" * 9)
        self.assertEqual(web.clean_capture("x\n---\n\n---\ny"), "x\n---\n\n---\ny")
        self.assertEqual(web.clean_capture("\u2500" * 10 + "\u2500" * 5 + " mid " + "\u2550" * 10), "--- mid ---")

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

    def test_details_split_edge_cases(self):
        if not NODE:
            self.skipTest("node not available")
        app_js = Path(web.__file__).resolve().parent / "web_assets" / "app.js"
        script = r"""
const { splitDetails, listPreviewSource } = require(process.argv[1]);
const assert = require("assert");
const ok = (text, summary, body) => {
  const got = splitDetails(text);
  assert.ok(got, text);
  assert.deepStrictEqual([got.summary, got.label, got.body], [summary, "Details", body], text);
};
ok("Kurz.\n\nDetails:\n- a\n- b", "Kurz.", "- a\n- b");
ok("Kurz.\n**Details:**\nText", "Kurz.", "Text");
ok("Kurz.\n**Details**:\nText", "Kurz.", "Text");
ok("Kurz.\n## Details\nText", "Kurz.", "Text");
ok("Kurz.\n### details:\nText", "Kurz.", "Text");
ok("Kurz.\r\nDetails\r\nText", "Kurz.", "Text");
ok("Kurz.\n```\nx\n```\nDetails:\nText", "Kurz.\n```\nx\n```", "Text");
ok("Kurz.\nDetails:\nA\nDetails:\nB", "Kurz.", "A\nDetails:\nB");
ok("Kurz.\nDetails:\n<img src=x onerror=alert(1)>", "Kurz.", "<img src=x onerror=alert(1)>");
ok("Kurz.\n---\nDetails:\nText", "Kurz.", "Text");
ok("Kurz.\n\n***\n\n## Details:\nText", "Kurz.", "Text");
ok("Kurz.\n### Details\nText", "Kurz.", "Text");
ok("Kurz.\n````\n```\nDetails:\n```\n````\nDetails:\nText", "Kurz.\n````\n```\nDetails:\n```\n````", "Text");
ok("Kurz.\n~~~\nx\n~~~\nDetails:\nText", "Kurz.\n~~~\nx\n~~~", "Text");
for (const text of [
  "Kurz.\n````\nx\n```\nDetails:\ny\n````\nEnde",
  "Kurz.\n~~~\nDetails:\nx\n~~~\nEnde",
  "Kurz.\n  ```\nDetails:\nx\n  ```\nEnde",
  "Kurz.\n   ~~~ js\nDetails:\nx",
  "Kurz.\n**Details\nText",
  "Kurz.\nDetails::\nText",
  "Kurz.\n**Details:\nText",
  "Kurz.\n# Details\nText",
  "---\nDetails:\nText",
  "Kurz.\n```\nDetails:\nx\n```\nEnde",
  "Details:\nText ohne Kurzfassung",
  "\n  \nDetails:\nText",
  "Kurz.\nDetails:\n   ",
  "Kurz.\nDetails: mehr",
  "Kurz. Details: mehr",
  "Kurz.\nMehr Details:\nText",
  "",
]) {
  assert.strictEqual(splitDetails(text), null, JSON.stringify(text));
}
assert.strictEqual(listPreviewSource({ role: "assistant", text: "Kurz.\nDetails:\nlang" }), "Kurz.");
assert.strictEqual(listPreviewSource({ role: "user", text: "Kurz.\nDetails:\nlang" }), "Kurz.\nDetails:\nlang");
"""
        proc = subprocess.run([NODE, "-e", script, str(app_js)], capture_output=True, text=True, timeout=5)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)

    def test_details_shell_cache_matches_html(self):
        assets = Path(web.__file__).resolve().parent / "web_assets"
        index, worker = [(assets / name).read_text() for name in ("index.html", "sw.js")]
        for url in ("/assets/style.css?v=5", "/assets/app.js?v=5"):
            self.assertIn(url, index)
            self.assertIn(url, worker)
        self.assertIn("ah01-web-shell-v5", worker)
        app = (assets / "app.js").read_text()
        self.assertIn('details.className = "msg-details"', app)
        self.assertIn("role === \"assistant\" ? splitDetails", app)

    def test_details_app_state_guards(self):
        app = (Path(web.__file__).resolve().parent / "web_assets" / "app.js").read_text()
        self.assertIn('return id && state.selectedId ? state.selectedId + "\\u0001" + id : null;', app)
        self.assertIn("function pruneOpenDetails(conductors)", app)
        self.assertIn("pruneOpenDetails(list);", app)
        self.assertIn("pruneOpenDetails(null);", app)
        self.assertIn("if (key !== null) {", app)

    def test_details_summary_of_and_preview(self):
        full = "Kurz."
        self.assertEqual(web.summary_of("Kurz.\n\nDetails:\nmehr"), full)
        self.assertEqual(web.summary_of("Kurz.\n---\n**Details:**\nmehr"), full)
        self.assertEqual(web.summary_of("Kurz.\n## Details\nmehr"), full)
        for text in ("Kurz.\n**Details\nx", "Kurz.\nDetails::\nx", "Details:\nx", "Kurz.\nDetails:\n ",
                     "Kurz.\n```\nDetails:\nx\n```", "Kurz.\n~~~\nDetails:\nx\n~~~\nEnde",
                     "Kurz.\n````\nx\n```\nDetails:\ny\n````"):
            self.assertEqual(web.summary_of(text), text, text)
        self.assertEqual(web.summary_of("Kurz.\n````\n```\nDetails:\n```\n````\nDetails:\nx"),
                         "Kurz.\n````\n```\nDetails:\n```\n````")
        for size in (230, 234, 240, 250):
            summary = "k" * size
            shown = web.summary_of(summary + "\n\nDetails:\nmehr")[:240]
            self.assertEqual(shown, summary[:240])
            self.assertNotIn("Det", shown)
