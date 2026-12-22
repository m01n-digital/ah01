"""Gallery storage, conversion, graphics, terminal lifecycle and Rex pane integration."""
import base64
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import time
import unittest
from unittest import mock
import zlib

if sys.platform != "win32":
    import fcntl
    import pty
    import termios

from tests.helpers import IsolatedCase
from ah01 import gallery, host_rex, runs


def png(red=180):
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, red, 0, 0]))) + chunk(b"IEND", b""))


class ManifestTests(IsolatedCase):
    def test_parallel_modifications_keep_every_item_and_private_modes(self):
        path = gallery.resolve_path()
        with ThreadPoolExecutor(max_workers=12) as workers:
            list(workers.map(lambda i: gallery.update_manifest(path, {f"/draft/{i}.png": "image"}), range(32)))
        data = gallery.read_manifest(path)
        self.assertEqual((data["revision"], len(data["items"])), (32, 32))
        if sys.platform != "win32":
            self.assertEqual(Path(path).stat().st_mode & 0o777, 0o600)
            self.assertEqual(Path(path).parent.stat().st_mode & 0o777, 0o700)

    def test_directory_dedupe_order_and_manifest_updates(self):
        root = Path(self.tmp).resolve()
        folder = root / "media"
        folder.mkdir()
        for name in ["b.WEBP", "a.MOV", "notes.txt"]:
            (folder / name).touch()
        (folder / "nested").mkdir()
        (folder / "nested" / "skip.gif").touch()
        alias = root / "alias.mov"
        alias.symlink_to(folder / "a.MOV")
        video, image = str(folder / "a.MOV"), str(folder / "b.WEBP")
        path = gallery.resolve_path(env={"BUS_DIR": str(root)})
        self.assertEqual(path, str(root / "gallery.json"))
        media = gallery.media_paths([folder, alias])
        self.assertEqual(list(media.items()), [(video, "video"), (image, "image")])
        gallery.update_manifest(path, media, "first")
        gallery.update_manifest(path, gallery.media_paths([image, alias]))
        data = gallery.read_manifest(path)
        self.assertEqual([i["caption"] for i in data["items"]], ["first", "first"])
        self.assertEqual((data["current"], data["revision"]), (1, 2))
        gallery.update_manifest(path, {video: "video"}, "")
        self.assertEqual(gallery.read_manifest(path)["items"][0]["caption"], "")
        gallery.update_manifest(path, {image: "image"}, "new", True)
        data = gallery.read_manifest(path)
        self.assertEqual((data["current"], len(data["items"]), data["items"][0]["caption"]), (0, 1, "new"))
        gallery.update_manifest(path, replace=True)
        self.assertEqual(gallery.read_manifest(path), {"version": 1, "revision": 5, "current": 0, "items": [], "review": None})
        Path(path).write_text("personal notes")
        with self.assertRaises(ValueError):
            gallery.update_manifest(path, replace=True)
        self.assertEqual(Path(path).read_text(), "personal notes")

    def test_formats_and_no_open(self):
        for suffix in ["png", "jpg", "jpeg", "webp", "gif", "mp4", "mov", "webm", "mkv", "m4v"]:
            path = Path(self.tmp).resolve() / ("a." + suffix)
            path.touch()
            expected = "video" if suffix in ("mp4", "mov", "webm", "mkv", "m4v") else "image"
            self.assertEqual(gallery.media_paths([path]), {str(path): expected})
        with mock.patch.dict(os.environ, {"REX_BLOCK": "block:here", "BUS_DIR": self.tmp}), \
                mock.patch.object(gallery, "open_or_toggle_pane_rex") as opener, mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(gallery.main("--show", ["--no-open", str(path)]), 0)
            opener.assert_not_called()


    def test_show_in_a_run_counts_as_work_and_outside_of_one_writes_nothing(self):
        image = Path(self.tmp).resolve() / "shot.png"
        image.touch()
        run_id, bus = runs.create_run(self.state, "demo")
        runs.write_manifest(bus, runs.new_manifest(run_id, "demo", "demo", None, {}, self.tmp, "claude", 1.0))
        os.makedirs(os.path.join(bus, runs.RUNTIME), exist_ok=True)
        activity = runs.runtime_path(bus, runs.ACTIVITY_FILE)
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(gallery.main("--show", ["--no-open", str(image)]), 0)   # no run: default gallery
            self.assertFalse(os.path.exists(activity))
            with mock.patch.dict(os.environ, {"BUS_DIR": bus}):
                self.assertEqual(gallery.main("--show", ["--no-open", str(image)]), 0)
        self.assertTrue(os.path.exists(activity))


class ReviewTests(IsolatedCase):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp).resolve()
        folder = root / "drafts"
        folder.mkdir()
        self.a, self.b, self.c = map(str, (folder / "a.png", folder / "b.png", root / "c.png"))
        for name in (self.a, self.b, self.c):
            Path(name).touch()
        self.path = gallery.resolve_path()
        gallery.update_manifest(self.path, gallery.media_paths([self.a, self.b, self.c]))

    def data(self):
        return gallery.read_manifest(self.path)

    def test_legacy_and_invalid_manifests(self):
        legacy = self.data()
        del legacy["review"]
        path = Path(self.path)
        path.write_text(json.dumps(legacy))
        self.assertEqual(self.data(), legacy)
        self.assertFalse(gallery.protocol.gallery_review_summary(path)["completed"])
        for field, bad in (("vote", []), ("vote", "neutral"), ("note", 1), ("voted_at", "yesterday"),
                           ("review", []), ("review", {}), ("review", {"revision": False})):
            with self.subTest(field=field, value=bad):
                data = json.loads(json.dumps(legacy))
                (data if field == "review" else data["items"][0])[field] = bad
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    self.data()
                self.assertIsNone(gallery.protocol.gallery_review_summary(path))
        path.write_text(json.dumps(legacy))
        complete, counts = gallery.complete_review(path)
        for change in ({"revision": 0}, {"completed_at": "not a timestamp"},
                       {"summary": {**counts, "up": False}}, {"summary": {**counts, "up": 1}}):
            invalid = dict(complete, review={**complete["review"], **change})
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                self.data()
            self.assertIsNone(gallery.protocol.gallery_review_summary(path))
        path.write_bytes(b" " * (1024 * 1024) + json.dumps(legacy).encode())
        self.assertIsNone(gallery.protocol.gallery_review_summary(path))
        path.unlink()
        self.assertIsNone(gallery.protocol.gallery_review_summary(path))

    def test_votes_notes_completion_and_new_round(self):
        p = self.path
        def finish(up, down, notes):
            data, summary = gallery.complete_review(p)
            self.assertEqual(summary, dict(total=3, up=up, down=down, neutral=3-up-down, notes=notes))
            self.assertEqual(data["review"]["summary"], summary)
            self.assertEqual(gallery.protocol.gallery_review_summary(p)["review_revision"], data["revision"])
            return data["revision"]

        first = finish(0, 0, 0)
        gallery.set_vote(p, self.b, "up", 1)
        self.assertEqual(self.data()["current"], 1)
        self.assertIsNone(self.data()["review"])
        gallery.set_vote(p, self.b, "up")
        self.assertNotIn("vote", self.data()["items"][1])
        self.assertNotIn("voted_at", self.data()["items"][1])
        for target in (self.a, self.b):
            gallery.set_vote(p, target, "up")
        gallery.set_note(p, self.b, "  Grüße\r\n\t" + "b" * 400)
        item = self.data()["items"][1]
        self.assertEqual(item["note"], "Grüße " + "b" * 294)
        second = finish(2, 0, 1)
        self.assertGreater(second, first)
        gallery.update_manifest(p, {self.b: "image"}, "caption")
        self.assertEqual(self.data()["review"]["revision"], second)
        self.assertEqual(self.data()["items"][1], dict(item, caption="caption"))
        gallery.set_vote(p, self.a, "down")
        gallery.set_vote(p, self.b, "down")
        gallery.set_vote(p, self.c, "down")
        gallery.set_note(p, self.b, " ")
        self.assertNotIn("note", self.data()["items"][1])
        finish(0, 3, 0)
        gallery.update_manifest(p, {"/new.png": "image"})
        self.assertIsNone(self.data()["review"])
        self.assertEqual(self.data()["items"][1]["vote"], "down")
        with self.assertRaises(ValueError):
            gallery.complete_review(p, expected_revision=second)
        gallery.complete_review(p)
        gallery.update_manifest(p, {self.b: "image"}, replace=True)
        self.assertIsNone(self.data()["review"])
        self.assertNotIn("vote", self.data()["items"][0])

    def test_remove_and_prune_change_only_manifest(self):
        p = self.path
        gallery.complete_review(p, current_index=2)
        before = self.data()
        self.assertEqual(gallery.remove_items(p, ["/unknown.png"]), 0)
        self.assertEqual(gallery.prune_items(p), 0)
        self.assertEqual(self.data(), before)
        self.assertEqual(gallery.remove_items(p, [Path(self.a).parent]), 2)
        self.assertTrue(all(Path(x).exists() for x in (self.a, self.b)))
        self.assertIsNone(self.data()["review"])
        self.assertEqual(self.data()["current"], 0)
        gallery.update_manifest(p, gallery.media_paths([self.a, self.b]))
        Path(self.a).unlink()
        gallery.set_vote(p, self.b, "down")
        self.assertEqual(gallery.prune_items(p), 1)
        self.assertEqual(gallery.prune_items(p, downvoted=True), 1)
        self.assertTrue(Path(self.b).exists())
        self.assertEqual(gallery.remove_items(p, [self.c]), 1)
        with self.assertRaises(ValueError):
            gallery.complete_review(p)
        self.assertIsNone(gallery.protocol.gallery_review_summary(p))

    def test_remove_without_path_prints_multiline_usage(self):
        result = self.cli("--gallery", "remove")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, gallery.usage() + "\n")
        self.assertGreater(len(result.stderr.splitlines()), 1)

    def test_cli_feedback_cleanup_and_crowding(self):
        p = self.path
        gallery.update_manifest(p, {self.a: "image"}, "A")
        listed = self.cli("--gallery", "list", p)
        self.assertEqual(listed.stdout, f"{self.a} · A\n{self.b}\n{self.c}\n")
        gallery.set_vote(p, self.a, "up")
        gallery.set_note(p, self.a, "Yes")
        self.assertIn(f"{self.a} · A · ▲ · Note: Yes\n", self.cli("--gallery", "list", p).stdout)
        gallery.complete_review(p)
        data = json.loads(self.cli("--gallery", "list", "--json", p).stdout)
        self.assertEqual((data["path"], data["summary"], data["items"]),
                         (p, data["review"]["summary"], self.data()["items"]))
        self.assertEqual(self.cli("--gallery", "remove", self.b, "--file", p).stdout, "1\n")
        Path(self.c).unlink()
        self.assertEqual(self.cli("--gallery", "prune", p).stdout, "1\n")
        gallery.set_vote(p, self.a, "down")
        self.assertEqual(self.cli("--gallery", "prune", "--downvoted", p).stdout, "1\n")
        self.assertTrue(Path(self.a).exists())
        folder = Path(self.a).parent
        for i in range(11):
            (folder / f"{i}.png").touch()
        for flags, crowded in ((["--replace"], False), ([], True)):
            res = self.cli("--show", "--no-open", *flags, str(folder))
            self.assertEqual(res.returncode, 0)
            self.assertEqual("--show --replace" in res.stderr, crowded)
            if crowded:
                self.assertIn("13", res.stderr)


class ViewerTests(IsolatedCase):
    def test_vote_color_preserves_cell_width(self):
        selection = gallery.Selection()
        selection.refresh({"revision": 1, "current": 0, "items": [
            {"path": "/draft/猫猫猫猫.png", "kind": "image", "caption": "", "vote": "up"}]})
        display = io.BytesIO()
        gallery.draw(selection, (4, 18, 0, 0), gallery.PreviewCache(self.tmp), "", display)
        line = display.getvalue().decode().split("\x1b[3;1H")[1].split("\x1b[4;1H")[0]
        plain = line.replace("\x1b[32m▲\x1b[0m", "▲")
        self.assertEqual(plain, gallery.board.fit("[1/1] · ▲ · 猫猫猫猫.png", 18))

    def test_png_geometry_and_stream_chunks(self):
        self.assertEqual(gallery.png_size(io.BytesIO(png())), (1, 1))
        for bad in [b"", png().replace(b"IHDR", b"IDAT"), png().replace(b"\0\0\0\1", bytes(4))]:
            with self.assertRaises(ValueError):
                gallery.png_size(io.BytesIO(bad))
        self.assertEqual(gallery.placement((22, 80, 800, 440), 400, 100), (6, 1, "c=80"))
        self.assertEqual(gallery.placement((22, 80, 800, 440), 100, 400), (1, 36, "r=20"))
        for length in (3072, 6100, 6144, 6500):
            data = b"a" * length
            out = io.BytesIO()
            gallery.transmit(io.BytesIO(data), "r=7", out)
            chunks = out.getvalue().split(b"\x1b\\")[:-1]
            self.assertTrue(chunks[0].startswith(b"\x1b_Ga=T,i=1,q=2,C=1,t=d,f=100,r=7,"))
            pieces = []
            for i, chunk in enumerate(chunks):
                control, payload = chunk.split(b";")
                self.assertTrue(control.endswith(b"m=0" if i == len(chunks)-1 else b"m=1"))
                self.assertLessEqual(len(payload), 4096)
                pieces.append(base64.b64decode(payload, validate=True))
            self.assertEqual(b"".join(pieces), data)

    def test_converter_fallback_cache_and_video_seek_retry(self):
        cache = gallery.PreviewCache(self.tmp)
        for kind, suffix in (("image", ".jpg"), ("video", ".mp4")):
            path = str(Path(self.tmp) / ("draft" + suffix))
            Path(path).touch()
            item = {"path": path, "kind": kind}
            attempted = []

            def convert(argv, **kwargs):
                attempted.append(argv[0])
                if argv[0] == "magick" or "-ss" in argv:
                    raise subprocess.CalledProcessError(1, argv)
                Path(argv[-1].removeprefix("png:")).write_bytes(png())

            with mock.patch.object(gallery.sys, "platform", "linux"), \
                    mock.patch.object(gallery._platform, "IS_WINDOWS", False), mock.patch("shutil.which", side_effect=lambda x: x), \
                    mock.patch("subprocess.run", side_effect=convert):
                result = cache.preview(item, (1, 2))
                self.assertEqual(Path(result).read_bytes(), png())
                self.assertEqual(result, cache.preview(item, (1, 2)))
                self.assertEqual(attempted, ["magick", "convert"] if kind == "image" else ["ffmpeg"] * 2)
                self.assertNotEqual(cache.preview(item, (2, 2)), result)
                self.assertFalse(Path(result).exists())
                cache.discard(path)
                self.assertNotIn(path, cache.entries)

    def test_empty_missing_and_video_placeholder_are_safe_and_clipped(self):
        cache = gallery.PreviewCache(self.tmp)
        path = Path(self.tmp) / ("film.mkv" if sys.platform == "win32" else "film\x1b[2J\x7f.mkv")
        path.touch()
        item = {"kind": "video", "caption": "\n\x85tab\t", "path": str(path)}
        selection = gallery.Selection()
        selection.refresh({"revision": 1, "current": 0, "items": [item]})
        with mock.patch("shutil.which", return_value=None):
            display = io.BytesIO()
            gallery.draw(selection, (12, 84, 0, 0), cache, "", display)
            output = display.getvalue().decode()
            self.assertIn("Press o to play externally", output)
            self.assertIn("Video · o to play", output)
            self.assertNotIn("film\x1b", output)
            self.assertNotIn("\x7f", output)
            self.assertNotIn("\x85", output)
            self.assertNotIn("\n", output)
        path.unlink()
        self.assertTrue(selection.refresh({"revision": 1}))
        display = io.BytesIO()
        gallery.draw(selection, (12, 35, 0, 0), cache, "", display)
        self.assertIn("Media file is missing or unreadabl…".encode(), display.getvalue())
        self.assertEqual(gallery.board.width(gallery.board.fit(gallery.clean("漢字abc"), 4)), 3)

    def test_external_open_uses_literal_absolute_argument_and_detached_io(self):
        path = "/media/a file; $x.mp4"
        with mock.patch("subprocess.Popen") as launch:
            gallery.open_external(path)
        args, kwargs = launch.call_args
        self.assertEqual(args[0], ["open" if sys.platform == "darwin" else "xdg-open", path])
        self.assertFalse(kwargs.get("shell", False))
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(kwargs[stream], subprocess.DEVNULL)

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_live_pty_selection_revision_image_replacement_and_exit(self):
        a, b = [Path(self.tmp).resolve() / name for name in ("first.png", "second.png")]
        for path in (a, b):
            path.write_bytes(png())
        manifest = gallery.resolve_path()
        gallery.update_manifest(manifest, gallery.media_paths([a, b]))
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("4H", 24, 80, 640, 384))
        original = termios.tcgetattr(slave)
        proc = subprocess.Popen([sys.executable, "-m", "ah01", "--gallery", manifest], stdin=slave,
                                stdout=slave, stderr=slave, env=self.clean_env(REX_BLOCK="block:test"))
        self.addCleanup(lambda: (proc.kill(), proc.wait()) if proc.poll() is None else None)

        def until(marker):
            data = bytearray()
            deadline = time.monotonic() + 4
            while marker not in data and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    data.extend(os.read(master, 65536))
            self.assertIn(marker, data)
            return data

        until(b"first.png")
        self.assertEqual(json.loads(Path(gallery.state_file("block:test")).read_text())["file"], manifest)
        os.write(master, b"\x1b[F")
        until(b"second.png")
        os.write(master, b"\x1b[A")
        output = until(b"Upvote saved")
        self.assertIn(b"[2/2]", output)
        self.assertIn("\x1b[32m▲\x1b[0m".encode(), output)
        os.write(master, b"\x1b[B")
        output = until(b"Downvote saved")
        self.assertIn("\x1b[31m▼\x1b[0m".encode(), output)
        os.write(master, "cGrünx\x7f\r".encode())
        until(b"Note saved")
        self.assertEqual(gallery.read_manifest(manifest)["items"][1]["note"], "Grün")
        os.write(master, b"c")
        until("Note: Grün".encode())
        os.write(master, b"\x15cancel\x1b")
        until(b"\x1b[?25l")
        self.assertEqual(gallery.read_manifest(manifest)["items"][1]["note"], "Grün")
        os.write(master, b"\r")
        until(b"Review saved")
        self.assertEqual(gallery.read_manifest(manifest)["review"]["summary"]["down"], 1)
        os.write(master, b"x")
        until(b"Removed from gallery")
        self.assertTrue(b.exists())
        self.assertEqual(gallery.read_manifest(manifest)["current"], 0)
        gallery.update_manifest(manifest, gallery.media_paths([a]), "updated")
        until(b"updated")
        a.write_bytes(png(33))
        until(base64.b64encode(png(33)))
        a.unlink()
        until(b"missing or unreadable")
        gallery.update_manifest(manifest, replace=True)
        until(b"Gallery is empty")
        os.write(master, b"q")
        until(gallery.DELETE + b"\x1b[0m\x1b[?25h\x1b[?1049l")
        self.assertEqual(proc.wait(timeout=2), 0)
        self.assertEqual(original[3] & (termios.ICANON | termios.ECHO),
                         termios.tcgetattr(slave)[3] & (termios.ICANON | termios.ECHO))
        self.assertFalse(Path(gallery.state_file("block:test")).exists())


@unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
class NoteModeTests(IsolatedCase):
    """The open note prompt (c) must never block new manifests, target switches or resizes."""
    DISCARDED = b"Gallery updated; unsaved note discarded."

    def start(self, names=("first.png", "second.png")):
        files = [Path(self.tmp).resolve() / name for name in names]
        for path in files:
            path.write_bytes(png())
        manifest = gallery.resolve_path()
        gallery.update_manifest(manifest, gallery.media_paths(files))
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("4H", 24, 80, 640, 384))
        proc = subprocess.Popen([sys.executable, "-m", "ah01", "--gallery", manifest], stdin=slave,
                                stdout=slave, stderr=slave, env=self.clean_env(REX_BLOCK="block:note"))
        self.addCleanup(lambda: (proc.kill(), proc.wait()) if proc.poll() is None else None)
        self.master, self.slave, self.proc = master, slave, proc
        self.until(b"first.png")
        return manifest, files

    def until(self, *markers):
        """Reads until every marker has appeared; returns all output read for them."""
        data = bytearray()
        deadline = time.monotonic() + 4
        while not all(m in data for m in markers) and time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.1)[0]:
                data.extend(os.read(self.master, 65536))
        for marker in markers:
            self.assertIn(marker, data)
        return data

    def open_note(self, text):
        os.write(self.master, b"c" + text.encode())
        output = self.until(f"Note: {text}".encode())
        self.assertIn(b"\x1b[?25h", output)

    def quit(self):
        os.write(self.master, b"q")
        self.until(gallery.DELETE + b"\x1b[0m\x1b[?25h\x1b[?1049l")
        self.assertEqual(self.proc.wait(timeout=2), 0)

    def test_replace_during_open_note_discards_draft_and_shows_new_images(self):
        manifest, _ = self.start()
        self.open_note("Entwurf")
        fresh = Path(self.tmp).resolve() / "fresh.png"
        fresh.write_bytes(png(90))
        gallery.update_manifest(manifest, gallery.media_paths([fresh]), replace=True)
        output = self.until(b"fresh.png", self.DISCARDED)
        self.assertIn(b"\x1b[?25l", output)
        self.assertIn(base64.b64encode(png(90)), output)
        data = gallery.read_manifest(manifest)
        self.assertEqual([Path(item["path"]).name for item in data["items"]], ["fresh.png"])
        self.assertNotIn("note", data["items"][0])
        os.write(self.master, b"\r")  # Enter now finishes the review, it is no longer a stale note.
        self.until(b"Review saved")
        self.assertTrue(all("note" not in item for item in gallery.read_manifest(manifest)["items"]))
        self.quit()

    def test_append_during_open_note_shows_new_image_and_unchanged_draft_is_silent(self):
        manifest, files = self.start()
        self.open_note("Skizze")
        third = Path(self.tmp).resolve() / "third.png"
        third.write_bytes(png())
        gallery.update_manifest(manifest, gallery.media_paths([third]))
        output = self.until(b"[3/3]", self.DISCARDED)
        self.assertIn(b"third.png", output)
        self.assertIn(b"\x1b[?25l", output)
        self.assertTrue(all("note" not in item for item in gallery.read_manifest(manifest)["items"]))
        os.write(self.master, b"c")  # Unchanged draft: reload without a discard message.
        self.until(b"\x1b[?25h")
        fourth = Path(self.tmp).resolve() / "fourth.png"
        fourth.write_bytes(png())
        gallery.update_manifest(manifest, gallery.media_paths([fourth]))
        output = self.until(b"[4/4]", b"q close")
        self.assertIn(b"\x1b[?25l", output)
        self.assertNotIn(self.DISCARDED, output)
        self.quit()

    def test_target_switch_during_open_note_loads_other_manifest(self):
        manifest, _ = self.start()
        self.open_note("Alt")
        other_file = Path(self.tmp).resolve() / "elsewhere.png"
        other_file.write_bytes(png())
        other = str(Path(self.tmp).resolve() / "other.json")
        gallery.update_manifest(other, gallery.media_paths([other_file]))
        gallery.runs.write_atomic(gallery.state_file("block:note", suffix="target"), json.dumps({"file": other}))
        output = self.until(b"elsewhere.png", self.DISCARDED)
        self.assertIn(b"\x1b[?25l", output)
        self.assertEqual(json.loads(Path(gallery.state_file("block:note")).read_text())["file"], other)
        for path in (manifest, other):
            self.assertTrue(all("note" not in item for item in gallery.read_manifest(path)["items"]))
        self.quit()

    def test_resize_during_open_note_redraws_image_info_and_prompt(self):
        manifest, _ = self.start()
        self.open_note("Halb")
        fcntl.ioctl(self.slave, termios.TIOCSWINSZ, struct.pack("4H", 30, 100, 800, 480))
        output = self.until(b"\x1b[30;1H\x1b[2KNote: Halb\x1b[?25h")
        self.assertIn(b"\x1b_Ga=T", output)  # Image sent again for the new size.
        self.assertIn(b"\x1b[29;1H[1/2]", output)  # Info row at the new bottom.
        self.assertIn(b"first.png", output)
        os.write(self.master, b"fertig\r")
        self.until(b"Note saved")
        self.assertEqual(gallery.read_manifest(manifest)["items"][0]["note"], "Halbfertig")
        self.quit()

    def drain(self, seconds):
        """Everything the viewer writes in the given time."""
        data = bytearray()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if select.select([self.master], [], [], 0.05)[0]:
                data.extend(os.read(self.master, 65536))
        return bytes(data)

    def test_typed_input_before_replace_never_acts_on_new_image(self):
        manifest, _ = self.start()
        self.open_note("Start")
        fresh = Path(self.tmp).resolve() / "fresh.png"
        fresh.write_bytes(png(90))
        time.sleep(0.04)
        os.write(self.master, b"a" * 250 + b"x")  # One write, as from fast typing or dictation.
        gallery.update_manifest(manifest, gallery.media_paths([fresh]), replace=True)
        output = self.until(b"fresh.png", self.DISCARDED) + self.drain(0.6)
        self.assertNotIn(b"Removed from gallery", output)
        data = gallery.read_manifest(manifest)
        self.assertEqual([Path(item["path"]).name for item in data["items"]], ["fresh.png"])
        self.assertNotIn("note", data["items"][0])
        os.write(self.master, b"\x1b[A")  # A key pressed after the new image is shown still works.
        self.until(b"Upvote saved")
        self.assertEqual(gallery.read_manifest(manifest)["items"][0].get("vote"), "up")
        self.quit()

    def test_typed_input_after_conflicting_enter_never_acts_on_new_image(self):
        manifest, _ = self.start()
        self.open_note("ALT")
        fresh = Path(self.tmp).resolve() / "fresh.png"
        fresh.write_bytes(png(90))
        time.sleep(0.04)
        gallery.update_manifest(manifest, gallery.media_paths([fresh]), replace=True)
        os.write(self.master, b"\rx")  # Enter meets the revision conflict, x is already buffered.
        output = self.until(b"Gallery changed; note not saved.", b"fresh.png") + self.drain(0.6)
        self.assertNotIn(b"Removed from gallery", output)
        data = gallery.read_manifest(manifest)
        self.assertEqual([Path(item["path"]).name for item in data["items"]], ["fresh.png"])
        self.assertNotIn("note", data["items"][0])
        os.write(self.master, b"\x1b[A")  # A key pressed after the new image is shown still works.
        self.until(b"Upvote saved")
        self.assertEqual(gallery.read_manifest(manifest)["items"][0].get("vote"), "up")
        self.quit()

    def test_enter_right_after_target_switch_saves_nothing_in_old_manifest(self):
        manifest, _ = self.start()
        other_file = Path(self.tmp).resolve() / "elsewhere.png"
        other_file.write_bytes(png())
        other = str(Path(self.tmp).resolve() / "other.json")
        gallery.update_manifest(other, gallery.media_paths([other_file]))
        self.open_note("ALT")
        time.sleep(0.04)
        gallery.runs.write_atomic(gallery.state_file("block:note", suffix="target"), json.dumps({"file": other}))
        os.write(self.master, b"\r")
        output = self.until(b"elsewhere.png", self.DISCARDED) + self.drain(0.4)
        self.assertIn(b"\x1b[?25l", output)
        self.assertNotIn(b"Note saved", output)
        for path in (manifest, other):
            self.assertTrue(all("note" not in item for item in gallery.read_manifest(path)["items"]))
        self.assertEqual(json.loads(Path(gallery.state_file("block:note")).read_text())["file"], other)
        self.quit()

    def test_corrupt_manifest_right_before_enter_drops_old_image(self):
        manifest, _ = self.start()
        self.open_note("ALT")
        time.sleep(0.04)
        Path(manifest).write_text("{", encoding="utf-8")
        os.write(self.master, b"\r")
        self.until(b"Invalid gallery manifest.")
        self.drain(0.8)
        os.write(self.master, b"c")  # The old image is gone: no note can be opened for it.
        output = self.drain(0.6)
        self.assertNotIn(b"Note:", output)
        self.assertNotIn(b"\x1b[?25h", output)
        self.assertEqual(Path(manifest).read_text(encoding="utf-8"), "{")
        self.quit()

    def test_conflict_right_before_save_keeps_new_gallery_and_drops_note(self):
        manifest = gallery.resolve_path()
        one, late = Path(self.tmp).resolve() / "one.png", Path(self.tmp).resolve() / "late.png"
        for path in (one, late):
            path.write_bytes(png())
        gallery.update_manifest(manifest, gallery.media_paths([one]))
        slave = QuitTests.open_pty(self)
        original = gallery.set_note

        def racing(*args, **kwargs):  # Another --show lands between the last tick and the save.
            gallery.update_manifest(manifest, gallery.media_paths([late]))
            return original(*args, **kwargs)
        script = iter([("key", "c"), ("key", "N"), ("key", "\r"), ("key", "q")])
        with open(slave, "r", closefd=False) as stdin, open(slave, "w", closefd=False) as stdout, \
                mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout), \
                mock.patch.object(gallery.board, "read_key_or_mouse", side_effect=lambda fd, buf: next(script)), \
                mock.patch.object(gallery.board, "InputBuffer") as buffer, \
                mock.patch.object(gallery.board, "own_block", return_value=None), \
                mock.patch.object(gallery, "set_note", side_effect=racing) as saver, \
                mock.patch.object(gallery, "draw") as draw:
            buffer.return_value.pending.return_value = True
            self.assertEqual(gallery.view(manifest), 0)
        self.assertEqual(saver.call_args.kwargs["expected_revision"], 1)
        data = gallery.read_manifest(manifest)
        self.assertEqual([Path(item["path"]).name for item in data["items"]], ["one.png", "late.png"])
        self.assertTrue(all("note" not in item for item in data["items"]))
        self.assertEqual(draw.call_args.args[3], "Gallery changed; note not saved.")
        self.assertEqual(len(draw.call_args.args[0].items), 2)


class QuitTests(IsolatedCase):
    """In-process view() on a pty with scripted keys: Esc handling and closing the own gallery pane."""

    def open_pty(self):
        """A pty whose master is drained in the background, else tcsetattr(TCSADRAIN) blocks."""
        import threading
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("4H", 24, 80, 640, 384))
        done = threading.Event()

        def drain():
            while not done.is_set():
                if select.select([master], [], [], 0.05)[0]:
                    try:
                        os.read(master, 65536)
                    except OSError:
                        return
        thread = threading.Thread(target=drain, daemon=True)
        thread.start()

        def close():
            done.set()
            thread.join(2)
            os.close(master)
            os.close(slave)
        self.addCleanup(close)
        return slave

    def run_view(self, keys, label="gallery", env_block="g", host_error=None):
        manifest = gallery.resolve_path()
        item = Path(self.tmp).resolve() / "one.png"
        item.write_bytes(png())
        gallery.update_manifest(manifest, gallery.media_paths([item]))
        slave = self.open_pty()
        host = mock.Mock()
        host.context.return_value = {"session_id": "s", "window_id": "w", "block_id": "g"}
        host.blocks_of.return_value = [{"block_id": "g", "label": label}, {"block_id": "c", "label": "ah01"}]
        if host_error:
            host.close.side_effect = host_error
        script = iter(keys)
        env = {"REX_BLOCK": env_block} if env_block else {}
        with open(slave, "r", closefd=False) as stdin, open(slave, "w", closefd=False) as stdout, \
                mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout), \
                mock.patch.object(gallery.board, "read_key_or_mouse", side_effect=lambda fd, buf: next(script)), \
                mock.patch.object(gallery.board, "InputBuffer") as buffer, \
                mock.patch.object(gallery.board, "own_block", return_value=env_block), \
                mock.patch.object(gallery, "draw") as draw:
            buffer.return_value.pending.return_value = True
            code = gallery.view(manifest, host=host, env=env)
        return code, host, draw, script

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_esc_keeps_gallery_open_and_clears_message_then_q_closes_pane(self):
        keys = [("key", "ESC"), ("key", "x"), ("key", "ESC"), ("key", "ESC"), ("key", "q")]
        code, host, draw, script = self.run_view(keys)
        self.assertEqual(code, 0)
        self.assertEqual(list(script), [])
        messages = [call.args[3] for call in draw.call_args_list]
        self.assertIn("Removed from gallery (file kept).", messages)
        self.assertEqual(messages[-1], "")
        host.close.assert_called_once_with(host.context.return_value, "g")

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_ctrl_c_closes_own_gallery_pane_once(self):
        _, host, _, _ = self.run_view([("key", "\x03")])
        host.close.assert_called_once_with(host.context.return_value, "g")

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_foreign_label_or_no_rex_never_closes(self):
        for label in ("shell", "", "ah01 · topic", "ah01"):
            with self.subTest(label=label):
                _, host, _, _ = self.run_view([("key", "q")], label=label)
                host.close.assert_not_called()
        _, host, _, _ = self.run_view([("key", "q")], env_block="")
        host.close.assert_not_called()
        host.context.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_eof_never_closes(self):
        code, host, _, _ = self.run_view([("eof", None)])
        self.assertEqual(code, 0)
        host.close.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_sigterm_never_closes(self):
        import signal

        def killed(fd, buffer):
            signal.raise_signal(signal.SIGTERM)
            return ("key", "ESC")
        manifest = gallery.resolve_path()
        host = mock.Mock()
        slave = self.open_pty()
        with open(slave, "r", closefd=False) as stdin, open(slave, "w", closefd=False) as stdout, \
                mock.patch.object(sys, "stdin", stdin), mock.patch.object(sys, "stdout", stdout), \
                mock.patch.object(gallery.board, "read_key_or_mouse", side_effect=killed), \
                mock.patch.object(gallery.board, "InputBuffer") as buffer, \
                mock.patch.object(gallery.board, "own_block", return_value="g"), mock.patch.object(gallery, "draw"):
            buffer.return_value.pending.return_value = True
            self.assertEqual(gallery.view(manifest, host=host, env={"REX_BLOCK": "g"}), 0)
        host.close.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "requires pty.openpty and termios")
    def test_close_failure_is_silent(self):
        for error in (gallery.core.HostError("busy"), OSError("gone")):
            with self.subTest(error=error):
                code, host, _, _ = self.run_view([("key", "q")], host_error=error)
                self.assertEqual(code, 0)
                host.close.assert_called_once()

    def test_close_own_gallery_pane_guards(self):
        host = mock.Mock()
        host.context.return_value = {"session_id": "s", "window_id": "w", "block_id": "other"}
        host.blocks_of.return_value = [{"block_id": "g", "label": "gallery"}]
        self.assertFalse(gallery.close_own_gallery_pane("g", {"REX_BLOCK": "g"}, host))
        self.assertFalse(gallery.close_own_gallery_pane("", {"REX_BLOCK": "g"}, host))
        self.assertFalse(gallery.close_own_gallery_pane("g", {"REX_BLOCK": "x"}, host))
        host.close.assert_not_called()
        host.context.return_value["block_id"] = "g"
        self.assertTrue(gallery.close_own_gallery_pane("g", {"REX_BLOCK": "g"}, host))
        host.close.assert_called_once()

    def test_close_own_gallery_pane_never_starts_a_rex_server(self):
        """A real RexHost: every rex call up to and including the close carries --autostart=false."""
        calls = []
        inspect = {"windows": [{"window_id": "w", "layers": [{"blocks": [{"block_id": "g", "label": "gallery"}]}]}]}

        def fake_run(argv, **_):
            calls.append(list(argv))
            if "whoami" in argv:
                out = {"session_id": "s", "window_id": "w", "block_id": "g"}
            elif "inspect" in argv:
                out = inspect
            else:
                out = {}
            return subprocess.CompletedProcess(argv, 0, json.dumps(out), "")

        env = {"REX_BLOCK": "g"}
        host = host_rex.RexHost(env=env, run=fake_run)
        self.assertTrue(gallery.close_own_gallery_pane("g", env, host))
        self.assertTrue(host.autostart)  # the caller's host is left as it was
        words = [c for c in calls if c[0] == "rex"]
        self.assertTrue(any("whoami" in c for c in words))
        self.assertTrue(any("inspect" in c for c in words))
        self.assertTrue(any("close" in c for c in words))
        for argv in words:
            with self.subTest(argv=argv):
                self.assertEqual(argv[1], "--autostart=false")
        # Without a host of its own the function builds one, and that one is switched off as well.
        calls.clear()
        real = host_rex.RexHost
        with mock.patch.object(host_rex, "RexHost", lambda env=None: real(env=env, run=fake_run)):
            self.assertTrue(gallery.close_own_gallery_pane("g", env))
        self.assertTrue(calls)
        for argv in calls:
            self.assertEqual(argv[1], "--autostart=false")

    def test_usage_names_q_and_ctrl_c_but_not_esc_in_en_and_de(self):
        self.assertIn("q or Ctrl+C   close", gallery.usage())
        self.assertNotIn("Esc", gallery.usage())
        from ah01 import i18n
        with mock.patch.object(i18n, "language", return_value="de"), \
                mock.patch.object(gallery, "language", return_value="de", create=True):
            de = gallery.usage()
        self.assertIn("q oder Strg+C   schließen", de)
        self.assertNotIn("Esc", de)


class PaneTests(IsolatedCase):
    def test_env_launcher_with_language_option_uses_untruncated_arguments(self):
        host = mock.Mock()
        host.block_call.return_value = {"foreground": {"pid": 123}}
        command = "env AH01_STATE_DIR=/data /venv/bin/ah01 --lang de --gallery /media/gallery.json"
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, command)) as ps:
            self.assertTrue(gallery.viewer_running(host, {}, "block:g", os.environ))
            self.assertEqual(ps.call_args.args[0], ["ps", "-ww", "-o", "args=", "-p", "123"])

    def test_notify_only_unambiguously_idle_conductor(self):
        host = self.pane_host(("g", "gallery"))
        host.context.return_value["block_id"] = "g"
        env = {"REX_BLOCK": "g"}
        summary = dict(up=1, down=0, neutral=2, notes=1, total=3)
        ready = dict(idle=True, working_visible=False, pending_input=[], error=None)
        def notify(environment=env):
            return gallery.notify_conductor_review("/gallery.json", summary, environment, host)[0]
        for override in ({"idle": False}, {"working_visible": True}, {"pending_input": ["draft"]}, {"error": "offline"}):
            host.handover_state.return_value = dict(ready, **override)
            self.assertEqual(notify(), "saved")
        host.handover_state.return_value = ready
        self.assertEqual(notify({}), "saved")
        self.assertEqual(notify({"REX_BLOCK": "c"}), "saved")
        host.prompt.assert_not_called()
        self.assertEqual(notify(), "sent")
        args = host.prompt.call_args.args
        self.assertEqual(args[:2], (host.context.return_value, "c"))
        self.assertIn("1 ▲, 0 ▼, 2 neutral", args[2])
        host.prompt.side_effect = gallery.core.HostError("offline")
        self.assertEqual(notify(), "saved")
        host.handover_state.side_effect = gallery.core.HostError("capture failed")
        self.assertEqual(notify(), "saved")
        self.assertEqual(host.prompt.call_count, 2)

    def test_cleanup_commands_are_never_classified_as_viewers(self):
        from ah01 import park
        for args in ("remove a.png", "prune", "prune --downvoted", "list --json"):
            cmd = "ah01 --gallery " + args
            self.assertIsNone(park.gallery_file_from_command(cmd))
            host = mock.Mock()
            host.block_call.return_value = {"foreground": {"pid": 123}}
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, cmd)):
                self.assertFalse(gallery.viewer_running(host, {}, "g", os.environ))

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_split_at_worker_limit_reuse_switch_and_toggle(self):
        host = mock.Mock()
        env = dict(os.environ, REX_BLOCK="c", BUS_DIR=self.tmp)
        blocks = [{"block_id": "c", "label": "ah01"}, {"block_id": "b", "label": "board"}]
        blocks.extend({"block_id": str(i), "label": "worker" + str(i)} for i in range(6))
        from tests.helpers import worker_grid
        host.context.return_value = {"session_id": "s", "window_id": "w", "block_id": "c", "bus_dir": self.tmp}
        host.blocks_of.return_value = blocks
        host.rects_of.return_value = worker_grid(6)
        host.rex_json.return_value = {"block_ids": ["g", "b"]}
        self.assertEqual(gallery.open_or_toggle_pane_rex(host=host, env=env), 0)
        args, command = host.rex_json.call_args.args
        self.assertIn("--focus=false", args)
        self.assertEqual(args[args.index("-b") + 1], "b")
        self.assertEqual(command[-2:], ["--gallery", gallery.resolve_path(env=env)])
        blocks.append({"block_id": "g", "label": "gallery"})
        another = str(Path(self.tmp).resolve() / "two.json")
        self.write(gallery.state_file("g", env), json.dumps({"file": another, "pid": os.getpid()}))
        self.assertEqual(gallery.open_or_toggle_pane_rex(explicit_file=another, host=host, env=env), 0)
        self.assertEqual(json.loads(Path(gallery.state_file("g", env, "target")).read_text())["file"], another)
        host.rex_json.assert_called_once()
        self.assertEqual(gallery.open_or_toggle_pane_rex(toggle=True, host=host, env=env), 0)
        host.close.assert_called_once_with(host.context.return_value, "g")

    def pane_host(self, *labels):
        host = mock.Mock()
        host.context.return_value = {"session_id": "s", "window_id": "win", "block_id": "c"}
        host.blocks_of.return_value = [{"block_id": block, "label": label} for block, label in
                                      [("c", "ah01"), ("b", "board"), *labels]]
        host.block_call.return_value = {"foreground": {"name": "sleep"}}
        host.rex_json.return_value = {"block_ids": ["new", "old"]}
        return host

    def open_pane(self, host, **kwargs):
        return gallery.open_or_toggle_pane_rex(host=host, env=dict(os.environ, REX_BLOCK="c"),
                                               explicit_file=str(Path(self.tmp) / "gallery.json"), **kwargs)

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_replace_two_orphans_in_place_without_wait(self):
        host = self.pane_host(("old", " GALLERY "), ("extra", "gallery"))
        with mock.patch.object(gallery, "wait_for_viewer") as wait:
            self.open_pane(host)
            wait.assert_not_called()
        args = host.rex_json.call_args.args[0]
        self.assertEqual(args, ["split", "-s", "s", "-b", "old", "--split=above", "--focus=false",
                                "--label", "gallery"])
        self.assertEqual([call.args[1] for call in host.close.call_args_list], ["extra", "old"])

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_replace_failure_closes_only_new_pane(self):
        host = self.pane_host(("old", "gallery"))
        host.close.side_effect = [gallery.core.HostError("busy"), None]
        with self.assertRaisesRegex(gallery.core.HostError, "could not be replaced"):
            self.open_pane(host)
        self.assertEqual([call.args[1] for call in host.close.call_args_list], ["old", "new"])

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_toggle_orphan_and_protect_self(self):
        host = self.pane_host(("old", "gallery"))
        host.context.return_value["block_id"] = "old"
        with self.assertRaisesRegex(gallery.core.HostError, "itself"):
            self.open_pane(host)
        host.rex_json.assert_not_called()
        host.close.assert_not_called()
        with mock.patch.object(gallery, "wait_for_viewer") as wait:
            self.open_pane(host, toggle=True)
            wait.assert_not_called()
        host.close.assert_called_once_with(host.context.return_value, "old")

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_duplicate_prefers_live_viewer_in_either_order(self):
        self.write(gallery.state_file("live"), json.dumps({"file": "previous", "pid": os.getpid()}))
        for order in (("old", "live"), ("live", "old")):
            host = self.pane_host(*[(b, "gallery") for b in order])
            with mock.patch.object(gallery, "wait_for_viewer") as wait:
                self.open_pane(host)
            target = json.loads(Path(gallery.state_file("live", suffix="target")).read_text())["file"]
            self.assertEqual(wait.call_args.args[::2], ("live", target))
            host.close.assert_called_once_with(host.context.return_value, "old")
            host.rex_json.assert_not_called()

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_starting_viewer_gets_mailbox_and_unresponsive_viewer_is_replaced(self):
        host = self.pane_host(("old", "gallery"))
        host.block_call.return_value = {"foreground": {"pid": 123}}
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout="python -m ah01 --gallery /a")), \
                mock.patch.object(gallery, "wait_for_viewer") as wait:
            self.open_pane(host)
            host.rex_json.assert_not_called()
            wait.side_effect = gallery.core.HostError("unresponsive")
            self.open_pane(host)
        host.close.assert_called_once_with(host.context.return_value, "old")

    @unittest.skipIf(sys.platform == "win32", "gallery viewer requires POSIX terminal support")
    def test_worker_resizing_is_best_effort(self):
        from tests.helpers import worker_grid
        host = self.pane_host(("w1", "one"), ("w2", "two"))
        host.rects_of.return_value = worker_grid(2)
        host.api_call.side_effect = gallery.core.HostError("resize failed")
        self.assertEqual(self.open_pane(host), 0)
        host.api_call.assert_called_once_with(host.context.return_value, "session.resize_pane", {
            "direction": "vertical", "before_block_id": "w1", "after_block_id": "w2", "ratio": 0.6867},
            timeout=2.0)
