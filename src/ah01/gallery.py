"""Run-scoped media manifests and the Kitty Graphics viewer behind --show and --gallery."""
import base64
import contextlib
from datetime import datetime, timezone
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
import time

from . import _platform, _win_console, board, core, host_rex, protocol, runs
from .i18n import language, t

if not _platform.IS_WINDOWS:   # there view uses _win_console
    import fcntl
    import termios
    import tty

IMAGES, VIDEOS = protocol.IMAGES, protocol.VIDEOS
GALLERY_COMMANDS = {"list", "clear", "remove", "prune"}
GALLERY_CROWDED_THRESHOLD = protocol.GALLERY_CROWDED_THRESHOLD
DELETE = b"\x1b_Ga=d,d=A,q=2;\x1b\\"
CLEAR = DELETE + b"\x1b[2J\x1b[H"
# Asked at the start on Windows: does the terminal draw Kitty graphics, the size of the window and of a cell in
# pixels, and at last the cursor position, which every terminal answers.
TERMINAL_QUERY = b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\\x1b[14t\x1b[16t\x1b[6n"
TERMINAL_ANSWER = re.compile(rb"\x1b_Gi=31;[^\x1b]*\x1b\\|\x1b\[[46];\d+;\d+t|\x1b\[\d+;\d+R")
GRAPHICS_ANSWER = re.compile(rb"\x1b_Gi=31;([^\x1b]*)\x1b\\")
ANSWER_WAIT_S = 2.0     # for the cursor position
GRAPHICS_WAIT_S = 0.5   # and then, in case it overtook the answer about the graphics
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
        with _platform.retry_sharing(open, path, encoding="utf-8") as source:
            return protocol.validate_gallery(json.load(source))
    except FileNotFoundError:
        return {"version": 1, "revision": 0, "current": 0, "items": []}
    except (RecursionError, ValueError):
        raise ValueError(t("Invalid gallery manifest.")) from None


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
            return data
        if replace:
            data["review"] = None
            data["items"] = []
            data["current"] = 0
        positions = {item["path"]: i for i, item in enumerate(data["items"])}
        for name, kind in (media or {}).items():
            if name not in positions:
                data["review"] = None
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
        return data


def _save_edit(path, data, current_index, limit=None):
    if current_index is not None:
        data["current"] = current_index
    data["current"] = max(0, min(data["current"], len(data["items"]) - 1))
    data["revision"] += 1
    text = json.dumps(data, indent=2) + "\n"
    if limit is not None and len(text) > limit:  # json.dumps emits ASCII
        raise ValueError(t("Gallery manifest too large."))
    runs.write_atomic(path, text)


class RevisionConflict(ValueError):
    pass


def check_revision(data, expected_revision):
    if expected_revision is not None and data["revision"] != expected_revision:
        raise RevisionConflict(t("Gallery changed. Check the selection before finishing."))


@contextlib.contextmanager
def _edit_item(path, item_path, current_index, env, expected_revision, reader, limit):
    with board.locked(path, env):
        data = reader(path)
        check_revision(data, expected_revision)
        if type(item_path) is int:
            index = current_index = item_path
        else:
            name = os.path.realpath(os.path.expanduser(item_path))
            index = next((i for i, item in enumerate(data["items"])
                          if item["path"] == name or os.path.realpath(item["path"]) == name), -1)
        if not 0 <= index < len(data["items"]):
            raise ValueError(t("Item is no longer in the gallery."))
        yield data["items"][index]
        data["review"] = None
        _save_edit(path, data, index if current_index is not None else None, limit)


def set_vote(path, item_path, vote, current_index=None, env=None, *, toggle=True,
             expected_revision=None, reader=read_manifest, limit=None):
    if vote not in (None, "up", "down"):
        raise ValueError(t("Invalid gallery vote."))
    with _edit_item(path, item_path, current_index, env, expected_revision, reader, limit) as item:
        if vote is None or (toggle and item.get("vote") == vote):
            item.pop("vote", None)
            item.pop("voted_at", None)
        else:
            item.update(vote=vote, voted_at=datetime.now(timezone.utc).isoformat())
        return item.get("vote")


def set_note(path, item_path, note, current_index=None, env=None, *, expected_revision=None,
             reader=read_manifest, limit=None):
    with _edit_item(path, item_path, current_index, env, expected_revision, reader, limit) as item:
        note = protocol.gallery_note(note)
        if note:
            item["note"] = note
        else:
            item.pop("note", None)


def _remove_matching(path, matches, current_index, env):
    with board.locked(path, env):
        data = read_manifest(path)
        kept = [item for item in data["items"] if not matches(item)]
        removed = len(data["items"]) - len(kept)
        if removed:
            data.update(items=kept, review=None)
            _save_edit(path, data, current_index)
        return removed


def remove_items(path, item_paths, current_index=None, env=None):
    targets = {Path(os.path.realpath(os.path.expanduser(p))) for p in item_paths}
    folders = {p for p in targets if p.is_dir()}

    def matches(item):
        name = Path(os.path.realpath(item["path"]))
        return name in targets or any(parent in folders for parent in name.parents)

    return _remove_matching(path, matches, current_index, env)


def prune_items(path, downvoted=False, env=None):
    def matches(item):
        return not os.path.isfile(item["path"]) or (downvoted and item.get("vote") == "down")
    return _remove_matching(path, matches, None, env)


def complete_review(path, current_index=None, env=None, *, expected_revision=None, reader=read_manifest, limit=None):
    with board.locked(path, env):
        data = reader(path)
        check_revision(data, expected_revision)
        if not data["items"]:
            raise ValueError(t("Gallery is empty."))
        summary = protocol.gallery_counts(data["items"])
        data["review"] = {"revision": data["revision"] + 1, "completed_at": datetime.now(timezone.utc).isoformat(),
                          "summary": summary}
        _save_edit(path, data, current_index, limit)
        return data, summary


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
        # On Windows "convert" is the file system converter of the system, not ImageMagick.
        for tool in ("magick",) if _platform.IS_WINDOWS else ("magick", "convert"):
            yield [tool, path + "[0]", "png:" + dest]
    for seek in (["-ss", "0.5"], []) if video else ([],):
        yield ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-protocol_whitelist", "file,pipe",
               *seek, "-i", path, "-frames:v", "1", dest]


def converter(argv):
    """The command as it can be started, or None if the program is missing. On Windows only a real program on
    PATH counts: never one in the current directory, and no .cmd, which would interpret the file name."""
    if not _platform.IS_WINDOWS:
        return argv if shutil.which(argv[0]) else None
    found = _platform.find_exe(argv[0])
    return [found, *argv[1:]] if found and found.lower().endswith(".exe") else None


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
            argv = converter(argv)
            if not argv:
                continue
            # A converter without a window of its own must not touch the console the viewer reads from.
            options = {}
            if _platform.IS_WINDOWS:
                options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            try:
                subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, check=True, timeout=20, **options)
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
        self.completed = False

    @property
    def item(self):
        return self.items[self.index] if self.items else None

    def refresh(self, manifest):
        changed = manifest["revision"] != self.revision
        if changed:
            self.items = manifest["items"]
            self.completed = bool(manifest.get("review"))
            self.index = manifest["current"]
            self.revision = manifest["revision"]
        stamp = signature(self.item["path"]) if self.item else None
        dirty = changed or self.stamp != stamp
        self.stamp = stamp
        return dirty


def draw(selection, size, cache, message, out, graphics=True):
    """Draws the current item. graphics=False: the terminal shows no images, a text takes their place."""
    rows, cols, _, _ = size
    item = selection.item
    out.write(CLEAR)

    def line(row, text, center=False, vote=None):
        text = board.fit(clean(text), cols)
        col = 1 + (cols - board.width(text)) // 2 if center else 1
        if vote:
            marker, color = ("▲", 32) if vote == "up" else ("▼", 31)
            text = text.replace(marker, f"\x1b[{color}m{marker}\x1b[0m", 1)
        out.write(f"\x1b[{row};{col}H{text}".encode())

    info = ""
    card = t("Gallery is empty.")
    if item:
        name = os.path.basename(item["path"])
        video = item["kind"] == "video"
        status = t("Video · o to play") if video else ""
        info = " · ".join(x for x in (f"[{selection.index + 1}/{len(selection.items)}]",
                                       {"up": "▲", "down": "▼"}.get(item.get("vote")),
                                       "✓" if selection.completed else "", status, name,
                                       t("Note: {note}", note=item["note"]) if item.get("note") else "",
                                       item["caption"]) if x)
        try:
            # A missing file is reported by preview() in any case.
            preview = cache.preview(item, selection.stamp) if graphics or selection.stamp is None else None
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
            elif not graphics:
                card = t("This terminal shows no images. Press o to open the file.")
            else:
                card = t("No image preview. Install an image converter or press o.")
        except (OSError, ValueError) as exc:
            card = str(exc)
    if card and rows > 2:
        line(max(1, (rows - 1) // 2), card, center=True)
    if rows >= 2:
        line(rows - 1, info, vote=item.get("vote") if item else None)
    line(rows, message or t("←/→ browse · ↑/↓ vote · c note · x remove · Enter done · o open · q close"))
    out.flush()


def open_external(path):
    """Opens the file in its default program. Returns the opener to wait for, None on Windows."""
    if _platform.IS_WINDOWS:
        os.startfile(path)
        return None
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    return subprocess.Popen([opener, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


def note_line(note, rows, cols):
    """The open note prompt on the bottom row. Long notes scroll so the end stays visible."""
    label = t("Note: {note}", note="")
    start = 0
    width = board.width(label + note)
    while width >= cols and start < len(note):
        width -= board.width(note[start])
        start += 1
    visible = board.fit(label + note[start:], max(1, cols - 1))
    return f"\x1b[{max(1, rows)};1H\x1b[2K{visible}".encode()


def review_trigger(path, summary):
    notes = t(", {notes} note(s)", **summary) if summary["notes"] else ""
    return t("▶ Gallery review complete ({up} ▲, {down} ▼, {neutral} neutral{notes}): inspect {file}",
             up=summary["up"], down=summary["down"], neutral=summary["neutral"], notes=notes, file=clean(path))


def notify_conductor_review(path, summary, env=None, host=None):
    env = os.environ if env is None else env
    saved = ("saved", t("✓ Review saved ({up} ▲, {down} ▼) · ready for the next step", **summary))
    if not (env.get("REX_BLOCK") or env.get("REX_SESSION")):
        return saved
    try:
        host = host or host_rex.RexHost(env=env)
        ctx = host.context()
        if not all(ctx.get(k) for k in ("block_id", "window_id", "session_id")):
            return saved
        candidates = [b["block_id"] for b in host.blocks_of(host.window(ctx))
                      if core.is_conductor_label(b.get("label"), env=env)]
        if len(candidates) != 1 or candidates[0] in (ctx["block_id"], env.get("REX_BLOCK")):
            return saved
        conductor = candidates[0]
        state = host.handover_state(ctx, conductor)
        if not (state.get("idle") is True and state.get("working_visible") is False
                and state.get("pending_input") == [] and "error" in state and not state["error"]):
            return saved
        host.prompt(ctx, conductor, review_trigger(path, summary))
    except Exception:  # Notification is best effort; the completed review is already durable.
        return saved
    return "sent", t("✓ Review sent to the active client ({up} ▲, {down} ▼)", **summary)


def close_own_gallery_pane(block, env=None, host=None):
    """Closes the Rex block this gallery runs in, but only when Rex itself reports that block's label
    as a gallery label. A hand-started `ah01 --gallery` in a shell or conductor pane is never closed.
    Best effort: every failure is swallowed, ending the viewer must never crash. True if closed."""
    env = os.environ if env is None else env
    if not block or (env.get("REX_BLOCK") or "").strip() != block:
        return False
    saved = None
    try:
        host = host or host_rex.RexHost(env=env)
        # Ending the viewer never starts a Rex server: every call below answers from a running one or fails.
        saved = getattr(host, "autostart", None)
        if saved is not None:
            host.autostart = False
        ctx = host.context()
        if ctx.get("block_id") != block or not ctx.get("session_id") or not ctx.get("window_id"):
            return False
        own = next((b for b in host.blocks_of(host.window(ctx)) if b.get("block_id") == block), None)
        if own is None or (own.get("label") or "").strip().lower() not in core.GALLERY_LABELS:
            return False
        host.close(ctx, block)
    except Exception:  # Closing is a courtesy after the terminal is already restored.
        return False
    finally:
        if saved is not None:
            host.autostart = saved
    return True


def ask_terminal(console):
    """(does the terminal draw images?, (width, height) of a cell in pixels or None, keys typed meanwhile)."""
    reply = console.query_terminal(TERMINAL_QUERY, ANSWER_WAIT_S)
    if not GRAPHICS_ANSWER.search(reply):
        reply += console.query_terminal(b"", GRAPHICS_WAIT_S, GRAPHICS_ANSWER)
    graphics, cell = GRAPHICS_ANSWER.search(reply), None
    sizes = {kind: (int(width), int(height)) for kind, height, width in
             re.findall(rb"\x1b\[([46]);(\d+);(\d+)t", reply)}
    if all(sizes.get(b"6", (0, 0))):
        cell = sizes[b"6"]
    elif all(sizes.get(b"4", (0, 0))):
        cols, rows = console.terminal_size()
        cell = sizes[b"4"][0] / max(1, cols), sizes[b"4"][1] / max(1, rows)
    return bool(graphics and graphics[1] == b"OK"), cell, TERMINAL_ANSWER.sub(b"", reply)


def terminal_geometry(fd, console=None, cell=None):
    """(rows, columns, width, height) of the terminal, the last two in pixels and 0 if unknown."""
    if console:
        cols, rows = console.terminal_size()
        width, height = cell or (0, 0)
        px, py = round(cols * width), round(rows * height)
    else:
        rows, cols, px, py = struct.unpack("4H", fcntl.ioctl(fd, termios.TIOCGWINSZ, bytes(8)))
    return max(1, rows), max(1, cols), px, py


def view(path, host=None, env=None):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError(t("Open the gallery in a terminal."))
    console = None
    if _platform.IS_WINDOWS:
        try:
            console = _win_console.ConsoleSession()
        except OSError:    # NUL counts as a terminal there
            raise ValueError(t("Open the gallery in a terminal.")) from None
    fd, out = sys.stdin.fileno(), sys.stdout.buffer
    original = None if console else termios.tcgetattr(fd)
    graphics, cell = True, None
    block = board.own_block()
    state = state_file(block) if block else None
    target = state_file(block, suffix="target") if block else None
    selection, keys = Selection(), board.InputBuffer()
    manifest, file_stamp, size = None, None, None
    dirty, message, stopped, quit_by_user = True, "", False, False
    opening = []
    # Open note prompt: never blocks the loop, so new manifests and resizes still arrive.
    note_edit = None

    def close_note():
        nonlocal note_edit
        note_edit = None
        out.write(b"\x1b[?25l")

    def sync():
        nonlocal manifest, file_stamp, selection
        # Stat first: a replacement during the read is picked up again on the next tick.
        file_stamp = signature(path)
        try:
            manifest = read_manifest(path)
        except (OSError, ValueError):
            # Like the main loop: an unreadable manifest shows an empty gallery, never the old image.
            manifest, selection = {"revision": None, "items": [], "current": 0}, Selection()
            raise
        selection.refresh(manifest)

    def drop_typed_input():
        """Keys typed for a note that was closed from outside must never act on the new images."""
        nonlocal keys
        keys = board.InputBuffer()
        if console:
            console.flush_input()
            return
        with contextlib.suppress(termios.error, OSError):
            termios.tcflush(fd, termios.TCIFLUSH)

    def stop(*_):
        nonlocal stopped
        stopped = True

    def report():
        if state:
            board.private_dir(galleries_dir())
            runs.write_atomic(state, json.dumps({"file": path, "pid": os.getpid()}))

    # The console comes first and so ends last: Windows waits for it when the terminal is closed.
    with console or contextlib.nullcontext(), tempfile.TemporaryDirectory(prefix="ah01-gallery-") as temp, \
            contextlib.ExitStack() as cleanup:
        for sig in () if console else (signal.SIGTERM, signal.SIGHUP):
            cleanup.callback(signal.signal, sig, signal.signal(sig, stop))
        cache = PreviewCache(temp)
        try:
            report()
            if not console:
                tty.setraw(fd)
            out.write(b"\x1b[?1049h\x1b[?25l")
            if console:
                graphics, cell, typed = ask_terminal(console)
                keys.feed(typed)
            while not (stopped or (console and console.closed)):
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
                if note_edit and (path != note_edit["manifest"] or manifest["revision"] != note_edit["revision"]):
                    # A stale draft must never land on a changed gallery: drop it and show the new state.
                    if note_edit["text"] != note_edit["initial"]:
                        discarded = t("Gallery updated; unsaved note discarded.")
                        message = f"{discarded} {message}" if message else discarded
                    close_note()
                    drop_typed_input()
                    dirty = True
                dirty = selection.refresh(manifest) or dirty
                geometry = terminal_geometry(fd, console, cell)
                for proc in opening[:]:
                    if proc.poll() is not None:
                        opening.remove(proc)
                        if proc.returncode:
                            message, dirty = t("The system viewer could not open the file."), True
                if dirty or geometry != size:
                    draw(selection, geometry, cache, message, out, graphics)
                    dirty, size = False, geometry
                    if note_edit:
                        note_edit["drawn"] = None
                if note_edit and note_edit["drawn"] != (geometry, note_edit["text"]):
                    # Typing redraws only this row; the image is sent again only by draw() above.
                    note_edit["drawn"] = geometry, note_edit["text"]
                    out.write(note_line(note_edit["text"], *geometry[:2]) + b"\x1b[?25h")
                    out.flush()
                if console and not keys.pending():
                    keys.feed(console.read_bytes(0.25)[0])    # a resize shows in the geometry above
                    if not keys.pending():
                        continue
                elif not keys.pending() and not select.select([fd], [], [], 0.25)[0]:
                    continue
                event, key = board.read_key_or_mouse(console or fd, keys)
                if note_edit and event != "eof":
                    if event != "key":
                        continue
                    text = note_edit["text"]
                    if key in ("ESC", "\x03"):  # Cancels only the note, never the gallery.
                        close_note()
                        message, dirty = "", True
                    elif key in ("\r", "\n"):
                        wanted = board.read_state(target).get("file") if target else None
                        if isinstance(wanted, str) and os.path.isabs(wanted) and wanted != path:
                            # Switched to another gallery right before Enter: the next tick drops the
                            # draft and the typed input, then shows the new manifest. Nothing is saved.
                            continue
                        saved = False
                        try:
                            set_note(path, note_edit["path"], text, selection.index,
                                     expected_revision=note_edit["revision"])
                            feedback, saved = t("Note saved."), True
                        except RevisionConflict:
                            feedback = t("Gallery changed; note not saved.")
                        except (OSError, ValueError) as exc:
                            feedback = str(exc)
                        close_note()
                        if not saved:  # Keys typed after Enter were meant for the old image.
                            drop_typed_input()
                        with contextlib.suppress(OSError, ValueError):
                            sync()
                        message, dirty = feedback, True
                    elif key in ("\x08", "\x7f"):
                        note_edit["text"] = text[:-1]
                    elif key == "\x15":
                        note_edit["text"] = ""
                    elif len(key) == 1 and key.isprintable() and len(text) < 300:
                        note_edit["text"] = text + key
                    continue
                if event == "eof" or key in ("q", "\x03"):
                    quit_by_user = event != "eof"
                    break
                if key == "ESC":  # Never closes the gallery; only dismisses a status message.
                    if message:
                        message, dirty = "", True
                    continue
                if not selection.item and key in ("s", "\r", "\n"):
                    message, dirty = t("Gallery is empty."), True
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
                elif key == "c":
                    initial = selection.item.get("note") or ""
                    note_edit = {"manifest": path, "path": path_now, "revision": selection.revision,
                                 "initial": initial, "text": initial, "drawn": None}
                    continue
                elif key in ("UP", "+", "u", "DOWN", "-", "d", "x", "\r", "\n", "s"):
                    try:
                        if key == "x":
                            if remove_items(path, [path_now], selection.index):
                                feedback = t("Removed from gallery (file kept).")
                        elif key in ("\r", "\n", "s"):
                            _, summary = complete_review(path, selection.index, expected_revision=selection.revision)
                        else:
                            up = key in ("UP", "+", "u")
                            vote = set_vote(path, path_now, "up" if up else "down", selection.index)
                            if vote:
                                feedback = t("▲ Upvote saved.") if up else t("▼ Downvote saved.")
                            else:
                                feedback = t("Vote removed.")
                        sync()
                        if key in ("\r", "\n", "s"):
                            _, feedback = notify_conductor_review(path, summary)
                    except (OSError, ValueError) as exc:
                        feedback = str(exc)
                        with contextlib.suppress(OSError, ValueError):
                            sync()
                elif key == "r":
                    cache.discard(path_now)
                elif key == "o":
                    try:
                        opener = open_external(path_now)
                        if opener:
                            opening.append(opener)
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
                if not console:    # that one restores itself at the end of the with block
                    with contextlib.suppress(termios.error):
                        termios.tcsetattr(fd, termios.TCSADRAIN, original)
                if state and board.read_state(state).get("pid") == os.getpid():
                    _platform.retry_sharing(Path(state).unlink, missing_ok=True)
                    _platform.retry_sharing(Path(target).unlink, missing_ok=True)
    if quit_by_user:
        close_own_gallery_pane(block, env, host)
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
        if _platform.IS_WINDOWS:
            command = _win_console.process_cmdline(pid)
            return board.viewer_file_from_command(command, "--gallery", GALLERY_COMMANDS) is not None
        result = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True,
                                text=True, timeout=2.0)
    except (core.HostError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return False
    return board.viewer_file_from_command(result.stdout, "--gallery", GALLERY_COMMANDS) is not None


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
        state_dir = "AH01_STATE_DIR=" + runs.state_dir(env)
        command = [launcher or core.launcher_path(), "--lang", language(env), "--gallery", path]
        if _platform.IS_WINDOWS:
            args += ["--env", state_dir]    # there is no program `env`
        else:
            command = ["env", state_dir, *command]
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
       ah01 --gallery --open-pane | --toggle-pane | --path | clear [FILE]
       ah01 --gallery list [--json] [FILE]
       ah01 --gallery remove PATH... [--file FILE]
       ah01 --gallery prune [--downvoted] [FILE]

Append files or directories with `ah01 --show PATH...` and jump to the first named item;
`ah01 --show --replace PATH...` starts a new selection. All actions only touch the manifest
(default `$BUS_DIR/gallery.json`), never the original files on disk.
Inspect votes and notes via `ah01 --gallery list --json` (or `$BUS_DIR/gallery.json`), and tidy
entries with `remove`, `prune --downvoted` or `clear`.

Keys in the gallery:
  ←/→, h/l, Space   browse items (Home/g first, End/G last)
  ↑/↓               vote (▲ upvote, ▼ downvote)
  c                 add or edit a note
  x                 remove item from gallery (original file stays on disk)
  Enter or s        finish review and notify the conductor
  o                 open externally     r   reload     q or Ctrl+C   close""")


# Read-only gallery actions a worker may run: listing the manifest, printing its path, the help.
WORKER_READ_ONLY = {"list", "--path"}


class WorkerRefused(Exception):
    """A gallery action that writes the manifest or opens a pane was called by an ah01 worker."""


def require_conductor_for_gallery(env=None, action="--show"):
    """Hard worker lock: --show and every writing or pane-opening --gallery action (remove, prune, clear,
    voting in the viewer, --open-pane, --toggle-pane) belong to the conductor and the user. With
    AH01_WORKER set it raises WorkerRefused; only `--gallery list` and `--gallery --path` stay open."""
    env = os.environ if env is None else env
    worker = (env.get("AH01_WORKER") or "").strip()
    if worker:
        raise WorkerRefused(t("Refused: ah01 {action} cannot be run from an ah01 worker ({worker}). Only the "
                              "conductor fills and tidies the gallery; name the checked image paths in your report.",
                              action=action, worker=worker))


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
    data = update_manifest(path, media, caption, replace)
    board.note_activity(path)   # pictures shown in a run: real work in it
    if not replace and len(data["items"]) > GALLERY_CROWDED_THRESHOLD:
        print_line(t("Gallery has {total} items. Start a round with --show --replace or tidy it with --gallery remove/clear.",
                     total=len(data["items"])), sys.stderr)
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
        verb = args[0] if args and args[0] in GALLERY_COMMANDS | {"--open-pane", "--toggle-pane", "--path"} else ""
        if command == "--show":
            require_conductor_for_gallery(action="--show")
            return show(args)
        if verb not in WORKER_READ_ONLY:
            require_conductor_for_gallery(action=" ".join(filter(None, ("--gallery", verb))))
        rest = args[1:] if verb else args
        if verb == "remove":
            explicit = None
            paths = []
            args_iter = iter(rest)
            for arg in args_iter:
                if arg == "--":
                    paths.extend(args_iter)
                    break
                if arg == "--file":
                    explicit = next(args_iter, None)
                    if not explicit:
                        raise ValueError(t("Option {name} expects a value.", name=arg))
                elif arg.startswith("-"):
                    raise ValueError(t("Unknown gallery option: {option}", option=arg))
                else:
                    paths.append(arg)
            if not paths:
                print(usage(), file=sys.stderr)
                return 2
            print(remove_items(resolve_path(explicit), paths))
            return 0
        json_output = verb == "list" and "--json" in rest
        downvoted = verb == "prune" and "--downvoted" in rest
        if json_output or downvoted:
            rest = rest.copy()
            rest.remove("--json" if json_output else "--downvoted")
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
        elif verb == "prune":
            print(prune_items(path, downvoted))
        elif verb == "list":
            data = read_manifest(path)
            if json_output:
                print(json.dumps({"path": path, "review": data.get("review"),
                                  "summary": protocol.gallery_counts(data["items"]), "items": data["items"]}))
            else:
                for item in data["items"]:
                    vote = {"up": "▲", "down": "▼"}.get(item.get("vote"))
                    note = t("Note: {note}", note=item["note"]) if item.get("note") else None
                    print_line(" · ".join(v for v in (item["path"], item["caption"], vote, note) if v))
        else:
            update_manifest(path)
            return view(path)
        return 0
    except (ValueError, OSError, core.HostError, WorkerRefused) as exc:
        print_line(exc, sys.stderr)
        return 2 if isinstance(exc, (ValueError, WorkerRefused)) else 1
