"""Run-scoped media manifests and the Kitty Graphics viewer behind --show and --gallery."""
import base64
import contextlib
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

from . import board, core, host_rex, protocol, runs
from .i18n import language, t

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
VIDEOS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
DELETE = b"\x1b_Ga=d,d=A,q=2;\x1b\\"
CLEAR = DELETE + b"\x1b[2J\x1b[H"
PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


def clean(text):
    return "".join(ch if ch.isprintable() else "?" for ch in str(text))


def print_line(text, stream=None):
    stream = sys.stdout if stream is None else stream
    text = clean(text)
    if stream.isatty():
        text = board.fit(text, shutil.get_terminal_size().columns)
    print(text, file=stream)


def galleries_dir(env=None):
    return os.path.join(runs.state_dir(env), "galleries")


def resolve_path(explicit=None, env=None, host=None, ctx=None):
    env = os.environ if env is None else env
    if explicit:
        return os.path.realpath(os.path.expanduser(explicit))
    bus = board._bus_dir(env, host, ctx)
    if bus:
        return os.path.realpath(os.path.join(bus, protocol.GALLERY_FILE))
    return os.path.realpath(os.path.join(galleries_dir(env), "default.json"))


def state_file(block, env=None, suffix="json"):
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", block)
    return os.path.join(galleries_dir(env), f"pane-{safe}.{suffix}")


def read_manifest(path):
    try:
        with open(path, encoding="utf-8") as source:
            data = json.load(source)
    except FileNotFoundError:
        return {"version": 1, "revision": 0, "current": 0, "items": []}
    except (UnicodeError, ValueError):
        raise ValueError(t("Invalid gallery manifest.")) from None
    if not (isinstance(data, dict) and data.get("version") == 1
            and type(data.get("revision")) is int and data["revision"] >= 0
            and isinstance(data.get("items"), list) and type(data.get("current")) is int
            and 0 <= data["current"] < max(1, len(data["items"]))):
        raise ValueError(t("Invalid gallery manifest."))
    for item in data["items"]:
        if not (isinstance(item, dict) and isinstance(item.get("path"), str)
                and os.path.isabs(item["path"]) and "\x00" not in item["path"]
                and isinstance(item.get("caption"), str)
                and ((item.get("kind") == "image" and Path(item["path"]).suffix.lower() in IMAGES)
                     or (item.get("kind") == "video" and Path(item["path"]).suffix.lower() in VIDEOS))):
            raise ValueError(t("Invalid gallery manifest."))
    return data


def media_paths(arguments):
    result = {}
    for arg in arguments:
        path = Path(arg).expanduser()
        directory = path.is_dir()
        for entry in sorted(path.iterdir()) if directory else [path]:
            real = Path(os.path.realpath(entry))
            suffix = real.suffix.lower()
            if suffix in (IMAGES | VIDEOS) and real.is_file():
                result[str(real)] = "video" if suffix in VIDEOS else "image"
            elif not directory:
                raise ValueError(t("Missing or unsupported media file: {path}", path=path))
    if not result:
        raise ValueError(t("No supported media files found."))
    return result


def update_manifest(path, media=None, caption=None, replace=False, env=None):
    """Hold the same lock from read through replace. With no changes, only initialize if missing."""
    if os.path.dirname(path) == os.path.realpath(galleries_dir(env)):
        board.private_dir(galleries_dir(env))
    with board.locked(path, env):
        data = read_manifest(path)
        if not (media or replace) and os.path.exists(path):
            return
        if replace:
            data["items"] = []
            data["current"] = 0
        positions = {item["path"]: i for i, item in enumerate(data["items"])}
        for name, kind in (media or {}).items():
            if name not in positions:
                positions[name] = len(data["items"])
                data["items"].append({"path": name, "kind": kind, "caption": "",
                                      "added_at": datetime.now(timezone.utc).isoformat()})
            if caption is not None:
                data["items"][positions[name]]["caption"] = caption
        if media:
            data["current"] = positions[next(iter(media))]
        if media or replace:
            data["revision"] += 1
        runs.write_atomic(path, json.dumps(data, indent=2) + "\n")


def signature(path):
    try:
        st = os.stat(path)
        if stat.S_ISREG(st.st_mode):
            return st.st_mtime_ns, st.st_size
    except OSError:
        pass
    return None


def png_size(source):
    header = source.read(24)
    if len(header) != 24 or header[:16] != PNG_HEADER:
        raise ValueError(t("Invalid PNG header."))
    width, height = struct.unpack(">II", header[16:])
    if not width or not height:
        raise ValueError(t("Invalid PNG header."))
    return width, height


def conversion_commands(path, dest, video):
    if not video:
        if sys.platform == "darwin":
            yield ["sips", "-s", "format", "png", path, "--out", dest]
        for tool in ("magick", "convert"):
            yield [tool, path + "[0]", "png:" + dest]
    for seek in (["-ss", "0.5"], []) if video else ([],):
        yield ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-protocol_whitelist", "file,pipe",
               *seek, "-i", path, "-frames:v", "1", dest]


class PreviewCache:
    def __init__(self, folder):
        self.folder = folder
        self.entries = {}

    def discard(self, path):
        entry = self.entries.pop(path, None)
        if entry and entry[1]:
            Path(entry[1]).unlink(missing_ok=True)

    def preview(self, item, stamp):
        path, video = item["path"], item["kind"] == "video"
        if stamp is None:
            raise ValueError(t("Media file is missing or unreadable."))
        if not video and Path(path).suffix.lower() == ".png":
            return path
        cached = self.entries.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        self.discard(path)
        fd, dest = tempfile.mkstemp(suffix=".png", dir=self.folder)
        os.close(fd)
        for argv in conversion_commands(path, dest, video):
            if not shutil.which(argv[0]):
                continue
            try:
                subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=True, timeout=20)
                with open(dest, "rb") as png:
                    png_size(png)
                self.entries[path] = (stamp, dest)
                return dest
            except (OSError, ValueError, subprocess.SubprocessError):
                Path(dest).unlink(missing_ok=True)
        if not video:
            try:
                from PIL import Image
                with Image.open(path) as image:
                    image.convert("RGBA").save(dest)
                self.entries[path] = (stamp, dest)
                return dest
            except Exception:  # Pillow plugins also raise format-specific decoder errors.
                pass
        Path(dest).unlink(missing_ok=True)
        self.entries[path] = (stamp, None)
        return None


def placement(size, width, height):
    rows, cols, px, py = size
    area = rows - 2
    cw, ch = (px / cols, py / rows) if px and py else (8, 16)
    if width * area * ch >= height * cols * cw:
        nr = min(area, math.ceil(cols * cw * height / width / ch))
        return 1 + (area - nr) // 2, 1, f"c={cols}"
    nc = min(cols, math.ceil(area * ch * width / height / cw))
    return 1, 1 + (cols - nc) // 2, f"r={area}"


def transmit(source, axis, out):
    """Stream in 3072-byte groups, i.e. at most 4096 base64 bytes per Kitty chunk."""
    prefix = f"a=T,i=1,q=2,C=1,t=d,f=100,{axis},".encode()
    data = source.read(3072)
    while data:
        following = source.read(3072)
        more = b"1" if following else b"0"
        out.write(b"\x1b_G" + prefix + b"m=" + more + b";" + base64.b64encode(data) + b"\x1b\\")
        prefix, data = b"", following


class Selection:
    def __init__(self):
        self.revision = None
        self.items = []
        self.index = 0
        self.stamp = None

    @property
    def item(self):
        return self.items[self.index] if self.items else None

    def refresh(self, manifest):
        changed = manifest["revision"] != self.revision
        if changed:
            self.items = manifest["items"]
            self.index = manifest["current"]
            self.revision = manifest["revision"]
        stamp = signature(self.item["path"]) if self.item else None
        dirty = changed or self.stamp != stamp
        self.stamp = stamp
        return dirty


def draw(selection, size, cache, message, out):
    rows, cols, _, _ = size
    item = selection.item
    out.write(CLEAR)

    def line(row, text, center=False):
        text = board.fit(clean(text), cols)
        col = 1 + (cols - board.width(text)) // 2 if center else 1
        out.write(f"\x1b[{row};{col}H{text}".encode())

    info = ""
    card = t("Gallery is empty.")
    if item:
        name = os.path.basename(item["path"])
        video = item["kind"] == "video"
        status = t("Video · o to play") if video else ""
        info = " · ".join(x for x in (f"[{selection.index + 1}/{len(selection.items)}]", status,
                                       name, item["caption"]) if x)
        try:
            preview = cache.preview(item, selection.stamp)
            if preview:
                with open(preview, "rb") as source:
                    w, h = png_size(source)
                    if rows > 2:
                        row, col, axis = placement(size, w, h)
                        out.write(f"\x1b[{row};{col}H".encode())
                        source.seek(0)
                        transmit(source, axis, out)
                card = ""
            elif video:
                card = t("Video: {name} · Press o to play externally", name=name)
            else:
                card = t("No image preview. Install an image converter or press o.")
        except (OSError, ValueError) as exc:
            card = str(exc)
    if card and rows > 2:
        line(max(1, (rows - 1) // 2), card, center=True)
    if rows >= 2:
        line(rows - 1, info)
    line(rows, message or t("←/→ browse · o open · r reload · q close"))
    out.flush()


def open_external(path):
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    return subprocess.Popen([opener, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


def view(path):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError(t("Open the gallery in a terminal."))
    fd, out = sys.stdin.fileno(), sys.stdout.buffer
    original = termios.tcgetattr(fd)
    block = board.own_block()
    state = state_file(block) if block else None
    target = state_file(block, suffix="target") if block else None
    selection, keys = Selection(), board.InputBuffer()
    manifest, file_stamp, size = None, None, None
    dirty, message, stopped = True, "", False
    opening = []

    def stop(*_):
        nonlocal stopped
        stopped = True

    def report():
        if state:
            board.private_dir(galleries_dir())
            runs.write_atomic(state, json.dumps({"file": path, "pid": os.getpid()}))

    with tempfile.TemporaryDirectory(prefix="ah01-gallery-") as temp, contextlib.ExitStack() as cleanup:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            cleanup.callback(signal.signal, sig, signal.signal(sig, stop))
        cache = PreviewCache(temp)
        try:
            report()
            tty.setraw(fd)
            out.write(b"\x1b[?1049h\x1b[?25l")
            while not stopped:
                if target:
                    wanted = board.read_state(target).get("file")
                    if isinstance(wanted, str) and os.path.isabs(wanted) and wanted != path:
                        path, selection, manifest = wanted, Selection(), None
                        report()
                stamp = signature(path)
                if manifest is None or stamp != file_stamp:
                    try:
                        manifest = read_manifest(path)
                        message = ""
                    except (OSError, ValueError) as exc:
                        manifest = {"revision": None, "items": [], "current": 0}
                        selection, message = Selection(), str(exc)
                    file_stamp, dirty = stamp, True
                dirty = selection.refresh(manifest) or dirty
                rows, cols, px, py = struct.unpack("4H", fcntl.ioctl(fd, termios.TIOCGWINSZ, bytes(8)))
                geometry = max(1, rows), max(1, cols), px, py
                for proc in opening[:]:
                    if proc.poll() is not None:
                        opening.remove(proc)
                        if proc.returncode:
                            message, dirty = t("The system viewer could not open the file."), True
                if dirty or geometry != size:
                    draw(selection, geometry, cache, message, out)
                    dirty, size = False, geometry
                if not keys.pending() and not select.select([fd], [], [], 0.25)[0]:
                    continue
                event, key = board.read_key_or_mouse(fd, keys)
                if event == "eof" or key in ("q", "ESC", "\x03"):
                    break
                if not selection.item or event != "key":
                    continue
                path_now = selection.item["path"]
                count = len(selection.items)
                feedback = ""
                if key in ("LEFT", "h"):
                    selection.index = (selection.index - 1) % count
                elif key in ("RIGHT", "l", " "):
                    selection.index = (selection.index + 1) % count
                elif key in ("HOME", "g"):
                    selection.index = 0
                elif key in ("END", "G"):
                    selection.index = count - 1
                elif key == "r":
                    cache.discard(path_now)
                elif key == "o":
                    try:
                        opening.append(open_external(path_now))
                    except OSError as exc:
                        feedback = str(exc)
                else:
                    continue
                message, dirty = feedback, True
        finally:
            try:
                out.write(DELETE + b"\x1b[0m\x1b[?25h\x1b[?1049l")
                out.flush()
            finally:
                # Restore even when the Rex block is being closed and its PTY has gone away.
                with contextlib.suppress(termios.error):
                    termios.tcsetattr(fd, termios.TCSADRAIN, original)
                if state and board.read_state(state).get("pid") == os.getpid():
                    Path(state).unlink(missing_ok=True)
                    Path(target).unlink(missing_ok=True)
    return 0


def wait_for_viewer(block, env, path=None):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        state = board.read_state(state_file(block, env))
        if runs.pid_alive(state.get("pid")) and (path is None or state.get("file") == path):
            return
        time.sleep(0.05)
    raise core.HostError(t("The gallery pane did not confirm the selected manifest."))


def viewer_running(host, ctx, block, env):
    if runs.pid_alive(board.read_state(state_file(block, env)).get("pid")):
        return True
    # During startup the foreground process can precede its first state file.
    try:
        foreground = host.block_call(ctx, block, "process").get("foreground") or {}
        pid = int(foreground["pid"])
        result = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True,
                                text=True, timeout=2.0)
    except (core.HostError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return False
    return board.viewer_file_from_command(result.stdout, "--gallery", {"list", "clear"}) is not None


def open_or_toggle_pane_rex(toggle=False, explicit_file=None, host=None, env=None, launcher=None):
    env = os.environ if env is None else env
    if not (env.get("REX_BLOCK") or env.get("REX_SESSION")):
        raise ValueError(t("No active Rex window. Use ah01 --gallery in a terminal."))
    host = host or host_rex.RexHost(env=env)
    ctx = host.context()
    window_id = ctx.get("window_id")
    if not window_id or not ctx.get("session_id"):
        raise ValueError(t("No active Rex window. Use ah01 --gallery in a terminal."))
    # Window scope, independent of the manifest: two simultaneous --show calls can only split once.
    pane_lock = state_file(window_id, env, "window")
    with board.locked(pane_lock, env):
        win = host.window(ctx)
        labels = {b["block_id"]: (b.get("label") or "").strip().lower() for b in host.blocks_of(win)}
        existing = [b for b in labels if labels[b] in core.GALLERY_LABELS]
        if existing and not toggle and ctx.get("block_id") in existing:
            raise core.HostError(t("This block itself carries the gallery label. Start ah01 --gallery here."))
        primary = None
        running = False
        if existing:
            primary = existing[0]
            if not toggle or len(existing) > 1:
                for block in existing:
                    if viewer_running(host, ctx, block, env):
                        primary, running = block, True
                        break
            for block in existing:
                if block != primary:
                    board._close_quietly(host, ctx, block)
            if toggle:
                host.close(ctx, primary)
                return 0
        path = resolve_path(explicit_file, env, host, ctx)
        update_manifest(path, env=env)
        if running:
            board.private_dir(galleries_dir(env))
            runs.write_atomic(state_file(primary, env, "target"), json.dumps({"file": path}))
            try:
                wait_for_viewer(primary, env, path)
                return 0
            except core.HostError:
                pass  # The viewer stopped responding. Replace it at the same position.
        conductor = next((b for b in labels if core.is_conductor_label(labels[b], env=env)), None)
        conductor = conductor or ctx.get("block_id") or win.get("focused_block_id")
        if not conductor:
            raise ValueError(t("The Rex window has no block for the gallery."))
        board_id = next((b for b in labels if labels[b] in core.BOARD_LABELS), None)
        if primary:
            args = ["split", "-s", ctx["session_id"], "-b", primary, "--split=above"]
            equalize = []
        else:
            plan = core.plan_split(host.rects_of(win), conductor, board_id, what="gallery")
            args = ["split", "-s", ctx["session_id"], "-b", plan["anchor"], "--split=" + plan["direction"],
                    "--ratio", host_rex.ratio_cli(plan["new_share"])]
            equalize = plan["equalize"]
        command = ["env", "AH01_STATE_DIR=" + runs.state_dir(env), launcher or core.launcher_path(),
                   "--lang", language(env), "--gallery", path]
        args += ["--focus=false", "--label", "gallery"]
        result = host.rex_json(args, command, timeout=5.0)
        if not isinstance(result, dict) or not result.get("block_ids"):
            raise core.HostError(t("Rex returned no gallery block ID."))
        if primary:
            try:
                host.close(ctx, primary)
            except core.HostError as exc:
                # Rex returns [new block, anchor]. Only the first one is ours.
                board._close_quietly(host, ctx, result["block_ids"][0])
                raise core.HostError(t("The gallery block {block} could not be replaced ({error}).",
                                       block=primary, error=exc)) from exc
        for upper, lower, lower_share in equalize:
            try:
                host.api_call(ctx, "session.resize_pane", {
                    "direction": "vertical", "before_block_id": upper, "after_block_id": lower,
                    "ratio": host_rex.ratio_api("below", lower_share)}, timeout=2.0)
            except core.HostError:
                break
    return 0


def usage():
    return t("""Usage: ah01 --show [--replace] [--caption TEXT] [--no-open] PATH...
       ah01 --gallery [FILE]
       ah01 --gallery --open-pane | --toggle-pane | --path | list | clear [FILE]

Append files or directories and jump to the first named item. --replace starts a new selection.
Browse with ←/→, h/l or Space. Home/g and End/G jump to the ends. Press o to open, r to reload,
or q, Esc or Ctrl+C to close.""")


def show(args):
    paths = []
    replace = no_open = False
    caption = None
    args = iter(args)
    for arg in args:
        if arg == "--":
            paths.extend(args)
            break
        if arg == "--replace":
            replace = True
        elif arg == "--no-open":
            no_open = True
        elif arg == "--caption":
            caption = next(args, None)
            if caption is None:
                raise ValueError(t("Option {name} expects a value.", name=arg))
        elif arg.startswith("--caption="):
            caption = arg.partition("=")[2]
        elif arg.startswith("-"):
            raise ValueError(t("Unknown gallery option: {option}", option=arg))
        else:
            paths.append(arg)
    media = media_paths(paths)
    path = resolve_path()
    update_manifest(path, media, caption, replace)
    if not no_open:
        if os.environ.get("REX_BLOCK") or os.environ.get("REX_SESSION"):
            return open_or_toggle_pane_rex(explicit_file=path)
        if sys.stdin.isatty() and sys.stdout.isatty():
            return view(path)
    print_line(path)
    return 0


def main(command, args):
    try:
        if args in (["--help"], ["-h"]):
            print(usage())
            return 0
        if command == "--show":
            return show(args)
        verb = args[0] if args and args[0] in ("--open-pane", "--toggle-pane", "--path", "list", "clear") else ""
        rest = args[1:] if verb else args
        if len(rest) > 1 or (rest and rest[0].startswith("-")):
            print(usage(), file=sys.stderr)
            return 2
        explicit = rest[0] if rest else None
        if verb in ("--open-pane", "--toggle-pane"):
            return open_or_toggle_pane_rex(verb == "--toggle-pane", explicit)
        path = resolve_path(explicit)
        if verb == "--path":
            print_line(path)
        elif verb == "clear":
            update_manifest(path, replace=True)
        elif verb == "list":
            for item in read_manifest(path)["items"]:
                print_line(item["path"] + (" · " + item["caption"] if item["caption"] else ""))
        else:
            update_manifest(path)
            return view(path)
        return 0
    except (ValueError, OSError, core.HostError) as exc:
        print_line(exc, sys.stderr)
        return 2 if isinstance(exc, ValueError) else 1
