"""Gallery storage, conversion, graphics, terminal lifecycle and Rex pane integration."""
import base64
from concurrent.futures import ThreadPoolExecutor
import fcntl
import io
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import sys
import termios
import time
from unittest import mock
import zlib

from tests.helpers import IsolatedCase
from ah01 import gallery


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
        self.assertEqual(gallery.read_manifest(path), {"version": 1, "revision": 5, "current": 0, "items": []})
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


class ViewerTests(IsolatedCase):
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

            with mock.patch.object(gallery.sys, "platform", "linux"), mock.patch("shutil.which", side_effect=lambda x: x), \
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
        path = Path(self.tmp) / "film\x1b[2J\x7f.mkv"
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


class PaneTests(IsolatedCase):
    def test_env_launcher_with_language_option_uses_untruncated_arguments(self):
        host = mock.Mock()
        host.block_call.return_value = {"foreground": {"pid": 123}}
        command = "env AH01_STATE_DIR=/data /venv/bin/ah01 --lang de --gallery /media/gallery.json"
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, command)) as ps:
            self.assertTrue(gallery.viewer_running(host, {}, "block:g", os.environ))
            self.assertEqual(ps.call_args.args[0], ["ps", "-ww", "-o", "args=", "-p", "123"])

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

    def test_replace_two_orphans_in_place_without_wait(self):
        host = self.pane_host(("old", " GALLERY "), ("extra", "gallery"))
        with mock.patch.object(gallery, "wait_for_viewer") as wait:
            self.open_pane(host)
            wait.assert_not_called()
        args = host.rex_json.call_args.args[0]
        self.assertEqual(args, ["split", "-s", "s", "-b", "old", "--split=above", "--focus=false",
                                "--label", "gallery"])
        self.assertEqual([call.args[1] for call in host.close.call_args_list], ["extra", "old"])

    def test_replace_failure_closes_only_new_pane(self):
        host = self.pane_host(("old", "gallery"))
        host.close.side_effect = [gallery.core.HostError("busy"), None]
        with self.assertRaisesRegex(gallery.core.HostError, "could not be replaced"):
            self.open_pane(host)
        self.assertEqual([call.args[1] for call in host.close.call_args_list], ["old", "new"])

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

    def test_worker_resizing_is_best_effort(self):
        from tests.helpers import worker_grid
        host = self.pane_host(("w1", "one"), ("w2", "two"))
        host.rects_of.return_value = worker_grid(2)
        host.api_call.side_effect = gallery.core.HostError("resize failed")
        self.assertEqual(self.open_pane(host), 0)
        host.api_call.assert_called_once_with(host.context.return_value, "session.resize_pane", {
            "direction": "vertical", "before_block_id": "w1", "after_block_id": "w2", "ratio": 0.6867},
            timeout=2.0)
