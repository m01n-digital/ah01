"""Local HTTP interface for the active conductors in a running Rex server."""
import hashlib
import json
import mmap
import os
import plistlib
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import threading
import unicodedata
import zlib
from dataclasses import dataclass
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.parsers.expat import ExpatError

from . import __version__, _platform, agents, config, core, gallery, protocol, runs
from .host_rex import RexHost
from .i18n import t

TRANSCRIPT_BYTES = 8 * 1024 * 1024
BODY_BYTES = 65536
THEME_BYTES = 4 * 1024 * 1024
THEME_BUNDLE = Path("Rex.app/Contents/Resources/SuperUI_SuperDesignTokens.bundle/Contents/Resources/themes.json")
DEFAULT_THEME = dict(source="default", id="default-dark", name="Default Dark", appearance="dark",
                     interface_style="default", background="#0b0b0f", foreground="#f2f2f7",
                     cursor="#0a84ff", cursor_text="#0b0b0f", selection_bg="#284971", selection_fg="#ffffff",
                     accent="#0a84ff", ansi=["#242429", "#ff6961", "#30d158", "#ffd60a", "#0a84ff",
                                             "#bf5af2", "#64d2ff", "#d1d1d6", "#636366", "#ff918a",
                                             "#77e994", "#ffe66e", "#70b7ff", "#d897ff", "#9ae6ff", "#f2f2f7"])
START_COMMANDS = {*protocol.START_PROMPTS.values(), *protocol.SOLO_START_PROMPTS.values(), *protocol.HANDOVER_PROMPTS.values(), "▶ Take over handover"}
ASSETS = Path(__file__).with_name("web_assets")
LOOPBACK = ("127.0.0.1", "::1", "localhost")
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".webmanifest": "application/manifest+json; charset=utf-8", ".json": "application/json; charset=utf-8"}
MEDIA_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
              ".gif": "image/gif", ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
              ".webm": "video/webm", ".mkv": "video/x-matroska"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
# Pictures sent from the phone: one per request, kept per run in <bus>/uploads.
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
UPLOAD_SERVE_BYTES = 64 * 1024 * 1024
UPLOAD_DIR = "uploads"
UPLOAD_MAX_FILES = 100
UPLOAD_MAX_TOTAL = 200 * 1024 * 1024
UPLOAD_MAX_PER_MESSAGE = 10
UPLOAD_MAX_SIDE = 2048
UPLOAD_TIMEOUT = 60
UPLOAD_NAME = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}\.(?:png|jpg|webp|gif)")
# Protocol marker in the prompt, never translated: the agent reads the path, the web view the picture.
UPLOAD_MARKER = "[Uploaded image]"
UPLOAD_LINE = re.compile(r"\[Uploaded image\][ \t]+((?:/|[A-Za-z]:[\\/]|\\\\)[^\x00-\x1f]+?)[ \t]*")
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis", b"hevm", b"hevs"}
UPLOAD_SUFFIX = {"png": ".png", "jpeg": ".jpg", "gif": ".gif", "webp": ".webp"}
UPLOAD_LOCK = threading.Lock()
INTERNAL = re.compile(r"<(ADDITIONAL_METADATA|SYSTEM_MESSAGE|USER_SETTINGS_CHANGE|system-reminder|"
                      r"environment_context|permissions instructions|subagent_notification)\b[^>]*>.*?(?:</\1>|$)",
                      re.I | re.S)
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
RULE_RUN = re.compile("[\u2500\u2501\u2550\u2504\u2505\u2508\u2509\u254c\u254d]{10,}")
RULE_LINES = re.compile(r"(?m)^[ \t]*---[ \t]*(?:\n[ \t]*---[ \t]*)+$")


def clean_capture(text):
    """Strip ANSI codes and shrink long horizontal rules that would wrap into walls on a phone."""
    return RULE_LINES.sub("---", RULE_RUN.sub("---", ANSI.sub("", text)))


def regular_bytes(path, limit, tail=False):
    """Bound both the read and the file type, including special files swapped in during open."""
    try:
        with os.fdopen(_platform.open_regular(path), "rb") as stream:
            info = os.fstat(stream.fileno())
            start = max(0, info.st_size - limit)
            if start:
                if not tail:
                    return None
                stream.seek(start - 1)
                stream.readline(limit + 1)  # start at a complete JSONL record
            offset = stream.tell()
            return offset, stream.read(max(0, info.st_size - offset))
    except (OSError, ValueError):
        return None


def read_object(path):
    data = regular_bytes(path, runs.MAX_MANIFEST_BYTES)
    if data:
        try:
            obj = json.loads(data[1])
            if isinstance(obj, dict):
                return obj
        except (ValueError, RecursionError):
            pass
    return None


def read_preferences(path):
    data = regular_bytes(path, THEME_BYTES)
    if data:
        try:
            prefs = plistlib.loads(data[1])
            if isinstance(prefs, dict):
                return prefs
        except (plistlib.InvalidFileException, ExpatError, ValueError, TypeError, IndexError,
                KeyError, OverflowError, RecursionError, AttributeError):
            pass
    return None


def find_theme(raw, theme_id, palette_key):
    if isinstance(raw, (str, bytes)):
        try:
            themes = json.loads(raw)
        except (ValueError, RecursionError):
            return None
        if isinstance(themes, list):
            return next((item for item in themes if isinstance(item, dict) and item.get("id") == theme_id
                         and isinstance(item.get(palette_key), dict)), None)
    return None


@lru_cache(maxsize=4)
def bundled_theme(path, theme_id, file_version):
    # Cache the matching entry only. An updated or replaced bundle gets a new key.
    data = regular_bytes(path, THEME_BYTES)
    return find_theme(data[1], theme_id, "source") if data else None


def hex_color(value, fallback):
    if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
        return value.lower()
    if isinstance(value, dict):
        channels = [value.get(key) for key in ("red", "green", "blue")]
        if all(type(n) in (int, float) and -float("inf") < n < float("inf") for n in channels):
            return "#" + "".join(f"{round(255 * max(0, min(1, n))):02x}" for n in channels)
    return fallback


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(weight * (n / 12.92 if n <= .04045 else ((n + .055) / 1.055) ** 2.4)
               for weight, n in zip((.2126, .7152, .0722), channels))


def rex_theme(preferences=None, bundles=None):
    """Read the current local appearance. Explicit paths also support isolated fixtures."""
    if sys.platform != "darwin" and preferences is None:
        return DEFAULT_THEME.copy()
    if preferences is None:
        preferences = Path.home() / "Library/Preferences/com.superlogical.rex.plist"
    prefs = read_preferences(preferences)
    if not prefs:
        return DEFAULT_THEME.copy()
    appearance = prefs.get("Workspace.appearance")
    if appearance not in ("dark", "light"):
        system = read_preferences(preferences.with_name(".GlobalPreferences.plist"))
        appearance = "dark" if system is None or system.get("AppleInterfaceStyle") == "Dark" else "light"
    theme_id = prefs.get("Workspace." + appearance + "ThemeID")
    if not isinstance(theme_id, str) or not theme_id:
        return DEFAULT_THEME.copy()
    key = "palette"
    theme = find_theme(prefs.get("Workspace.customThemes"), theme_id, key)
    if theme is None:
        key = "source"
        if bundles is None:
            bundles = (Path("/Applications") / THEME_BUNDLE, Path.home() / "Applications" / THEME_BUNDLE)
        for path in bundles:
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                theme = bundled_theme(path, theme_id, (info.st_ino, info.st_mtime_ns, info.st_size))
                if theme:
                    break
    if theme is None:
        return DEFAULT_THEME.copy()
    return normalized_theme(theme_id, theme, theme[key], appearance, prefs.get("Workspace.interfaceStyle"))


def normalized_theme(theme_id, theme, palette, appearance, style):
    name = theme.get("name")
    result = dict(source="rex", id=theme_id, name=name if isinstance(name, str) and name else theme_id,
                  appearance=appearance, interface_style=style if isinstance(style, str) and style else "useTheme")
    for field, rex_key in (("background", "background"), ("foreground", "foreground"), ("cursor", "cursor"),
                           ("cursor_text", "cursorText"), ("selection_bg", "selectionBackground"),
                           ("selection_fg", "selectionForeground")):
        result[field] = hex_color(palette.get(rex_key), DEFAULT_THEME[field])
    ansi = palette.get("ansi")
    ansi = ansi if isinstance(ansi, list) else []
    result["ansi"] = [hex_color(ansi[i], default) if i < len(ansi) else default
                      for i, default in enumerate(DEFAULT_THEME["ansi"])]
    background = luminance(result["background"]) + .05
    result["accent"] = DEFAULT_THEME["accent"]
    for accent in (result["ansi"][4], result["cursor"]):
        light = luminance(accent) + .05
        if max(background, light) / min(background, light) >= 3:
            result["accent"] = accent
            break
    return result


def timestamp(value):
    try:
        seconds = runs.epoch(value)
        if seconds is not None:
            return runs.iso(seconds / 1000 if seconds > 10**11 else seconds)
    except (OverflowError, ValueError, OSError):
        pass
    return ""


def text_parts(content, kinds):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p["text"] for p in content if isinstance(p, dict) and
                         p.get("type") in kinds and isinstance(p.get("text"), str))
    return ""


def visible_message(row, agent):
    kind = row.get("type")
    model = row.get("model")
    role, body = "", ""
    if agent == "agy":
        if kind == "USER_INPUT":
            role = "user"
        elif kind == "PLANNER_RESPONSE" and not row.get("tool_calls"):
            role = "assistant"
        body = text_parts(row.get("content"), ("text",))
        if role == "user" and "<USER_REQUEST>" in body:
            body = "\n".join(re.findall(r"<USER_REQUEST>(.*?)</USER_REQUEST>", body, re.S))
    elif agent == "claude":
        msg = row.get("message")
        if isinstance(msg, dict) and msg.get("role") == kind and not (
                row.get("isMeta") or row.get("isCompactSummary") or row.get("isSidechain")):
            role, model = kind, msg.get("model")
            body = text_parts(msg.get("content"), ("text",))
    elif agent == "codex":
        payload = row.get("payload")
        if isinstance(payload, dict):
            model = payload.get("model") or model
            if kind == "event_msg" and payload.get("type") == "user_message":
                role, body = "user", text_parts(payload.get("message"), ("text",))
            elif (kind == "response_item" and payload.get("type") == "message"
                  and payload.get("role") == "assistant" and payload.get("recipient") in (None, "all")
                  and payload.get("channel") in (None, "commentary", "final")
                  and payload.get("phase") in (None, "commentary", *core.CODEX_FINAL_PHASES)):
                role, body = "assistant", text_parts(payload.get("content"), ("output_text", "text"))
    model = model if isinstance(model, str) else ""
    if role not in ("assistant", "user"):
        return None, model
    if role == "user":
        body = protocol.strip_solo_card(INTERNAL.sub("", body).strip())
        if body in START_COMMANDS:
            return None, model
        if body.startswith(("# AGENTS.md instructions", "<INSTRUCTIONS>", "<turn_aborted>",
                            "<collaboration_mode>", "<user_shell_command>", "[AH01 |",
                            "[SYSTEM WARNING:", "[SYSTEM-WARNUNG:", "[SYSTEM INSTRUCTION",
                            "[SYSTEM-ANWEISUNG", "[Request interrupted by user")):
            return None, model
    body = body.strip()
    if not body:
        return None, model
    stamp = row.get("timestamp") or row.get("created_at") or row.get("createdAt")
    return dict(role=role, text=body, model=model, timestamp=timestamp(stamp)), model


def transcript(entry, agent, limit, block_id, seen):
    """Return visible messages (None for an unreadable transcript) and the last reported model."""
    for key in ("transcript_path", "rollout_path"):
        name = entry.get(key)
        if not isinstance(name, str) or not os.path.isabs(name):
            continue
        path = Path(name)
        files = [path]
        if agent == "agy" and path.name == "transcript.jsonl":
            files.insert(0, path.with_name("transcript_full.jsonl"))
        for file in files:
            try:
                resolved = file.resolve(strict=True)
            except (OSError, RuntimeError, ValueError):
                continue
            if resolved in seen:
                return None, ""
            data = regular_bytes(file, TRANSCRIPT_BYTES, tail=True)
            if data is None:
                continue
            seen.add(resolved)
            start, raw = data
            end = start + len(raw)
            messages, model = [], ""
            for line in reversed(raw.splitlines(keepends=True)):
                end -= len(line)
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                msg, reported = visible_message(row, agent)
                model = model or reported
                if msg and len(messages) < limit:
                    msg["block_id"] = block_id
                    prefix = f"{block_id}:{end}:".encode("utf-8", "surrogatepass")
                    msg["id"] = hashlib.sha256(prefix + line.rstrip(b"\r\n")).hexdigest()[:24]
                    messages.append(msg)
                if len(messages) == limit and (model or agent != "codex"):
                    break
            return messages[::-1], model
    return None, ""


DETAILS_HEAD = re.compile(r"^ {0,3}(?:(?:#{2,3}[ \t]+)?Details[ \t]*:?|\*\*Details(?:[ \t]*:\*\*|\*\*[ \t]*:?))[ \t]*$", re.I)
DETAILS_RULE = re.compile(r"^[ \t]*(?:---|\*\*\*|___)[ \t]*$")


def summary_of(text):
    """The text above a valid "Details" header (same rules as the web UI), else the text itself."""
    lines, fence = text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), None
    for number, line in enumerate(lines):
        if fence:
            close = re.match(r"^ {0,3}(`+|~+)[ \t]*$", line)
            if close and close[1][0] == fence[0] and len(close[1]) >= fence[1]:
                fence = None
            continue
        opened = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if opened and not (opened[1][0] == "`" and "`" in opened[2]):
            fence = (opened[1][0], len(opened[1]))
            continue
        if not DETAILS_HEAD.match(line):
            continue
        above = lines[:number]
        while above and not above[-1].strip():
            above.pop()
        if above and DETAILS_RULE.match(above[-1]):
            above.pop()
        summary = "\n".join(above).strip()
        return summary if summary and "\n".join(lines[number + 1:]).strip() else text
    return text


def state_roots(extra):
    paths = (runs.state_dir(), *extra, *os.getenv("AH01_WEB_EXTRA_STATE_DIRS", "").split(os.pathsep))
    return list(dict.fromkeys(Path(p).expanduser().resolve() for p in paths if p))


def bindings(roots):
    result = {}
    for root in roots:
        for path in sorted((root / "bindings").glob("*.json")):
            obj = read_object(path) or {}
            wid = obj.get("window_id") or obj.get("tab_id")
            bus = obj.get("bus_dir")
            if isinstance(wid, str) and wid.startswith("window:") and isinstance(bus, str) and os.path.isabs(bus):
                result.setdefault(wid, []).append((Path(bus), obj))
    return result


def is_real_dir(path):
    return path.is_dir() and not path.is_symlink()


def runtime_dir(bus):
    current = bus / runs.RUNTIME
    if is_real_dir(current) and is_real_dir(current / runs.CTX_DIR):
        return current
    try:
        matches = [p for p in bus.iterdir() if is_real_dir(p) and is_real_dir(p / runs.CTX_DIR)]
    except OSError:
        return None
    if len(matches) > 1:
        return None
    return matches[0] if matches else current


@dataclass
class Target:
    bus: Path
    binding: dict
    manifest: dict
    block_id: str
    worker_count: int
    entry: dict
    entry_path: Path | None
    ctx_dir: Path
    worker_ids: set
    ctx: dict
    title: str
    session_label: str


def candidate(bus, binding, session, window, live_ids):
    manifest = read_object(bus / runs.MANIFEST)
    if not manifest or manifest.get("status") == "archived" or manifest.get("archived_at"):
        return None
    sid, wid = session["session_id"], window["window_id"]
    if (any(v and v != sid for v in (binding.get("session_id"), manifest.get("session_id")))
            or any(v and v != wid for v in (manifest.get("window_id"), manifest.get("tab_id")))
            or binding.get("run_id") and manifest.get("run_id") and binding["run_id"] != manifest["run_id"]):
        return None
    bid = manifest.get("conductor_block_id", manifest.get("regie_pane_id"))
    if not isinstance(bid, str) or not bid.startswith("block:"):
        return None
    block = next((b for b in RexHost.blocks_of(window) if b.get("block_id") == bid), None)
    if not block:
        return None
    label = (block.get("label") or "").strip().lower()
    if label in core.VIEWER_LABELS or core.is_retired_conductor_label(label):
        return None
    runtime = runtime_dir(bus)
    if runtime is None or runtime.is_symlink():
        return None
    registry = runtime / "workers.json"
    workers = read_object(registry)
    if workers is None and os.path.lexists(registry):
        return None
    workers = workers or {}
    if bid in workers:
        return None
    key = runs.ctx_key("conductor", "", bid)
    ctx_dir = runtime / runs.CTX_DIR
    entry, entry_path = {}, None
    if not (runtime.is_symlink() or ctx_dir.is_symlink()):
        for filename in (key, key.replace("_conductor-", "_dirigent-", 1)):
            path = ctx_dir / (filename + ".json")
            record = read_object(path)
            if (record and record.get("role", "") in ("", "conductor", "dirigent", "solo")
                    and (record.get("block_id") or record.get("pane_id") or bid) == bid):
                entry, entry_path = record, path
                break
    ctx = dict(session_id=sid, window_id=wid, block_id=bid, bus_dir=str(bus))
    title = window.get("label") or runs.topic_of(bus) or manifest.get("project") or wid
    return Target(bus, binding, manifest, bid, len(live_ids.intersection(workers)), entry, entry_path,
                  ctx_dir, set(workers), ctx,
                  title, session.get("label") or sid)


def conductor_sessions(target, active_agent):
    """Newest first. A full active transcript needs no scan of earlier context files."""
    yield target.block_id, target.entry, active_agent
    folder = target.ctx_dir
    if folder.is_symlink() or folder.parent.is_symlink():
        return
    previous = []
    for path in folder.glob("_*.json"):
        if path == target.entry_path or not path.name.startswith(("_conductor-", "_dirigent-")):
            continue
        entry = read_object(path)
        if not entry or entry.get("role", "") not in ("", "conductor", "dirigent", "solo"):
            continue
        suffix = path.stem.partition("-")[2]
        filename_id = "block:" + suffix[6:] if suffix.startswith("block_") else ""
        bid = entry.get("block_id") or entry.get("pane_id") or filename_id
        if not isinstance(bid, str) or not bid.startswith("block:") or bid in target.worker_ids:
            continue
        if filename_id and runs.ctx_key("conductor", "", bid) != "_conductor-" + suffix:
            continue
        try:
            measured = runs.epoch(entry.get("measured_at"))
            if measured is None:
                measured = path.lstat().st_mtime
            elif measured > 10**11:
                measured /= 1000
        except (OSError, OverflowError):
            continue
        previous.append((bid == target.block_id, measured, path.name, bid, entry))
    for active, _, _, bid, entry in sorted(previous, reverse=True):
        yield bid, entry, active_agent if active else entry.get("agent") or active_agent


def upload_folders(bus):
    folder = os.path.join(str(bus), UPLOAD_DIR)
    return {os.path.normpath(folder), os.path.realpath(folder)}


def extract_uploads(msg, bus, wid, present):
    """Turn the marker lines of pictures sent through the web view into attachments. Only files in the
    upload folder of this very run count; any other path stays plain text."""
    if msg.get("role") != "user" or UPLOAD_MARKER not in msg.get("text", ""):
        return msg
    folders, kept, names = upload_folders(bus), [], []
    for line in msg["text"].split("\n"):
        match = UPLOAD_LINE.fullmatch(line.strip())
        if match:
            path = match[1]
            folder, name = os.path.split(path)
            if os.path.normpath(path) == path and folder in folders and UPLOAD_NAME.fullmatch(name):
                if name not in names:
                    names.append(name)
                continue
        kept.append(line)
    if names:
        base = "/api/conductors/" + quote(wid, safe="") + "/uploads/"
        msg["text"] = "\n".join(kept).strip()
        msg["attachments"] = [dict(name=name, url=base + name, missing=not present(name)) for name in names]
    return msg


def upload_presence(bus):
    """A cached check whether a named upload is still a regular file in this run's upload folder."""
    cache = {}

    def present(name):
        if name not in cache:
            try:
                with open_uploads(bus, create=False) as folder:
                    cache[name] = stat.S_ISREG(_platform.stat_entry(folder, name).st_mode)
            except OSError:
                cache[name] = False
        return cache[name]
    return present


def chat_history(target, agent, limit):
    batches, seen = [], set()
    readable, current_model = False, ""
    for bid, entry, session_agent in conductor_sessions(target, agent):
        batch, model = transcript(entry, session_agent, limit, bid, seen)
        if bid == target.block_id:
            current_model = current_model or model
        if batch is None:
            continue
        readable = True
        if batch:
            batches.append((batch, entry))
            limit -= len(batch)
            if limit == 0:
                break
    messages = []
    for batch, entry in reversed(batches):
        first = batch[0]
        if messages and messages[-1]["block_id"] != first["block_id"]:
            old = messages[-1]["block_id"].removeprefix("block:")[-12:]
            new = first["block_id"].removeprefix("block:")[-12:]
            messages.append(dict(id=f"handover-{old}-{new}", role="system", kind="handover", text="",
                                 timestamp=first["timestamp"] or timestamp(entry.get("measured_at")),
                                 block_id=first["block_id"]))
        messages.extend(batch)
    present, wid = upload_presence(target.bus), target.ctx["window_id"]
    for msg in messages:
        extract_uploads(msg, target.bus, wid, present)
    return messages if readable else None, current_model


def rex_sessions(host):
    listing = host.rex_json(["ls"])
    if not isinstance(listing, dict) or not isinstance(listing.get("sessions"), list):
        raise core.HostError(t("Invalid Rex session list."))
    return listing["sessions"]


def session_windows(host, sid):
    layout = host.rex_json(["session", "inspect", sid])
    if not isinstance(layout, dict) or not isinstance(layout.get("windows"), list):
        raise core.HostError(t("Invalid Rex session list."))
    return layout["windows"]


def window_targets(known, session, windows, only=None):
    live_ids = {b.get("block_id") for w in windows for b in RexHost.blocks_of(w)}
    for w in windows:
        wid = w["window_id"]
        if only is not None and only != wid:
            continue
        found = {}
        for bus, binding in known.get(wid, []):
            target = candidate(bus, binding, session, w, live_ids)
            if target:
                found[bus] = target
        if len(found) == 1:
            yield next(iter(found.values()))


def targets(host, roots, only=None):
    known = bindings(roots)
    if only is not None and only not in known:
        return
    for session in rex_sessions(host):
        sid = session.get("session_id") if isinstance(session, dict) else None
        if not sid:
            continue
        if only is not None and all(binding.get("session_id") not in (None, "", sid)
                                    for _, binding in known[only]):
            continue
        try:
            windows = session_windows(host, sid)
        except core.HostError:
            if only and any(b.get("session_id") == sid for _, b in known.get(only, [])):
                raise
            continue
        yield from window_targets(known, session, windows, only)


def live_state(host, target):
    data, errors = host.query(target.ctx, target.block_id)
    proc = data.get("process")
    foreground = (proc or {}).get("foreground") or {}
    agent = next((kind for field in ("name", "invoked_path", "argv0")
                  if (kind := agents.agent_of_program(foreground.get(field)))), None)
    records = (data.get("program_status") or {}).get("records") or []
    record = records[0] if records and isinstance(records[0], dict) else {}
    status = record.get("state")
    if errors or status not in ("idle", "done", "working", "blocked"):
        status = "unknown"
    return agent, proc is not None, status, record.get("updated_at")


def describe(host, target, limit):
    foreground, inspected, status, updated = live_state(host, target)
    if inspected and not foreground:
        return None
    entry, manifest = target.entry, target.manifest
    agent = foreground or entry.get("agent") or manifest.get("agent")
    if agent not in core.VALID_AGENTS:
        agent = "unknown"
    messages, reported = chat_history(target, agent, limit)
    model = entry.get("model") or manifest.get("model") or reported or ""
    last = messages[-1] if messages else {}
    shown = summary_of(last["text"]) if last and last["role"] == "assistant" else last and last["text"]
    preview = dict(role=last["role"], text=shown[:240], timestamp=last["timestamp"],
                   attachments_count=len(last.get("attachments") or ())) if last else None
    percent = entry.get("percent_used")
    if (type(percent) not in (float, int) or not 0 <= percent <= sys.float_info.max
            or entry.get("status") == "unknown"):
        percent = None
    stamps = [timestamp(v) for v in (last.get("timestamp"), updated, entry.get("measured_at"),
                                     manifest.get("updated_at"), manifest.get("created_at"), target.binding.get("updated_at"))]
    latest = max(filter(None, stamps), key=runs.epoch, default="")
    if not latest:
        latest = runs.iso((target.bus / runs.MANIFEST).stat().st_mtime)
    wid = target.ctx["window_id"]
    try:
        data = read_gallery(target.bus / protocol.GALLERY_FILE)
    except Failure:
        data = {"items": []}
    info = dict(id=wid, block_id=target.block_id, window_id=wid, session_id=target.ctx["session_id"],
                session_label=target.session_label, title=target.title, agent=agent, model=model,
                status=status, context_percent=float(percent) if percent is not None else None,
                worker_count=target.worker_count, last_message=preview, updated_at=latest,
                gallery_count=len(data["items"]), gallery_review_done=bool(data.get("review")),
                cwd=manifest["cwd"] if isinstance(manifest.get("cwd"), str) else "")
    return info, messages, bool(foreground)


def same_origin(origin, hosts):
    try:
        parsed = urlsplit(origin)
        if parsed.scheme not in ("https", "http") or parsed.path or parsed.query or parsed.fragment:
            return False
        if parsed.username is not None or not parsed.hostname or re.search(r"[\s,\\]", origin):
            return False
        default = 443 if parsed.scheme == "https" else 80
        port = default if parsed.port is None else parsed.port
        for name in hosts:
            if not name or re.search(r"[\s,/@\\?#]", name):
                continue
            host = urlsplit("//" + name)
            if parsed.hostname == host.hostname and port == (default if host.port is None else host.port):
                return True
    except ValueError:
        pass
    return False


class Failure(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def missing():
    return Failure(404, t("Resource not found."))


def read_gallery(path):
    raw = regular_bytes(path, protocol.BOARD_SCAN_BYTES)
    if raw is None:
        if not os.path.lexists(path):
            return dict(version=1, revision=0, current=0, review=None, items=[])
    else:
        try:
            return protocol.validate_gallery(json.loads(raw[1]))
        except (ValueError, RecursionError):
            pass
    raise Failure(400, t("Invalid gallery manifest."))


def media_version(name, modified):
    """Path digest and the file version that a media URL carries as `v`."""
    digest = hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()
    return digest, hashlib.sha256(f"{digest}:{modified}".encode()).hexdigest()[:8]


def media_stamp(name):
    path = Path(name)
    try:
        info = path.lstat()
        present = stat.S_ISREG(info.st_mode) and os.path.realpath(path) == str(path)
        modified = info.st_mtime_ns
    except (OSError, ValueError):
        present, modified = False, 0
    return (*media_version(name, modified), present)


def gallery_payload(wid, data):
    items = []
    base = "/api/conductors/" + quote(wid, safe="") + "/gallery/"
    for index, item in enumerate(data["items"]):
        path = Path(item["path"])
        digest, version, present = media_stamp(item["path"])
        items.append(dict(index=index, id=digest[:16], kind=item["kind"], name=path.name,
                          caption=item["caption"], vote=item.get("vote"), note=item.get("note") or "",
                          missing=not present, media_url=f"{base}{index}/media?rev={data['revision']}&v={version}"))
    counts = protocol.gallery_counts(data["items"])
    review = data.get("review")
    if review:
        review = dict(revision=review["revision"], completed_at=review["completed_at"], summary=counts)
    return dict(window_id=wid, revision=data["revision"], current=data["current"],
                review=review, summary=counts, items=items)


def open_media(path):
    # Check every component of the canonical gallery path. POSIX also pins the parents.
    parts = path.parts
    if not path.is_absolute() or ".." in parts or path.suffix.lower() not in protocol.IMAGES | protocol.VIDEOS:
        raise missing()
    try:
        parent = _platform.open_dir(parts[0])
        try:
            for part in parts[1:-1]:
                child = _platform.open_dir(part, parent)
                parent.close()
                parent = child
            fd = _platform.open_regular(parts[-1], dir_handle=parent)
        finally:
            parent.close()
        return os.fdopen(fd, "rb")
    except (OSError, ValueError):
        raise missing() from None


def bounded_decimal(digits, ceiling):
    digits = digits.lstrip("0") or "0"
    if len(digits) > len(str(ceiling)):
        return ceiling
    return min(int(digits), ceiling)


def byte_range(headers, size):
    if not headers:
        return 0, size
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", headers[0]) if len(headers) == 1 else None
    if match and size:
        start, end = match.groups()
        if start:
            first = bounded_decimal(start, size)
            last = bounded_decimal(end, size - 1) if end else size - 1
            if first <= last:
                return first, last - first + 1
        elif end:
            count = bounded_decimal(end, size)
            if count:
                return size - count, count
    raise Failure(416, t("Invalid media range."))


def notify_review(host, roots, target, path, summary):
    try:
        with runs.locked_run(target.bus) as locked:
            current = next(targets(host, roots, target.ctx["window_id"]), None) if locked else None
            if current and current.bus == target.bus:
                agent, inspected, _, _ = live_state(host, current)
                if agent and inspected:
                    state = host.handover_state(current.ctx, current.block_id)
                    if (state.get("idle") is True and state.get("working_visible") is False
                            and state.get("pending_input") == [] and "error" in state and not state["error"]):
                        host.prompt(current.ctx, current.block_id, gallery.review_trigger(path, summary))
                        return "sent", t("✓ Review sent to the active client ({up} ▲, {down} ▼)", **summary)
    except Exception:
        pass  # The review was committed before delivery.
    return "saved", t("✓ Review saved ({up} ▲, {down} ▼) · ready for the next step", **summary)


def review_gallery(host, roots, target, body):
    path = target.bus / protocol.GALLERY_FILE
    action, index = body.get("action"), body.get("index")
    revision = body.get("revision")
    if ((revision is not None and type(revision) is not int)
            or (action in ("note", "vote") and type(index) is not int)):
        raise Failure(400, t("Invalid gallery review request."))
    # Keep the locked snapshot for the response even if another edit commits next.
    def read_for_edit(path):
        nonlocal data
        data = read_gallery(path)
        return data

    data, extra = None, {}
    edit = dict(expected_revision=revision, reader=read_for_edit, limit=protocol.BOARD_SCAN_BYTES)
    try:
        if action == "vote" and "vote" in body and body["vote"] in ("up", "down", "clear", None):
            vote = None if body["vote"] == "clear" else body["vote"]
            gallery.set_vote(path, index, vote, toggle=False, **edit)
        elif action == "note" and isinstance(body.get("note"), str):
            gallery.set_note(path, index, body["note"], **edit)
        elif action == "complete":
            data, summary = gallery.complete_review(path, **edit)
            extra["delivery"], extra["message"] = notify_review(host, roots, target, path, summary)
        else:
            raise Failure(400, t("Invalid gallery review request."))
    except gallery.RevisionConflict as exc:
        raise Failure(409, str(exc)) from None
    except ValueError as exc:
        raise Failure(400, str(exc)) from None
    except TimeoutError:
        raise Failure(503, t("Gallery is busy. Try again.")) from None
    return dict(gallery_payload(target.ctx["window_id"], data), ok=True, **extra)


def input_string(value):
    return isinstance(value, str) and all(unicodedata.category(c) not in ("Cc", "Cs") for c in value)


def image_kind(head):
    """The picture format named by the leading bytes. Client type and file name are never trusted."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        box = int.from_bytes(head[:4], "big")
        brands = [head[8:12]] + [head[i:i + 4] for i in range(16, min(box, len(head), 64) - 3, 4)]
        if HEIF_BRANDS.intersection(brands):
            return "heic"
    return None


def png_size(data):
    """(width, height) of a complete PNG: IHDR first, image data, then IEND, every chunk whole and every
    critical chunk with a matching checksum."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos, size, pixels = 8, None, False
    while pos + 12 <= len(data):
        length = int.from_bytes(data[pos:pos + 4], "big")
        kind, end = data[pos + 4:pos + 8], pos + 12 + length
        if length > 0x7FFFFFFF or end > len(data):
            return None
        if 65 <= kind[0] <= 90 and zlib.crc32(data[pos + 4:end - 4]) != int.from_bytes(data[end - 4:end], "big"):
            return None
        if size is None:
            width, height = (int.from_bytes(data[at:at + 4], "big") for at in (pos + 8, pos + 12))
            if kind != b"IHDR" or length != 13 or not 0 < width <= 0x7FFFFFFF or not 0 < height <= 0x7FFFFFFF:
                return None
            size = width, height
        elif kind == b"IDAT":
            pixels = pixels or length > 0
        elif kind == b"IEND":
            return size if pixels and length == 0 else None
        pos = end
    return None


JPEG_FRAMES = set(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def jpeg_size(data):
    """(width, height) of a complete JPEG: a frame header with both sides, a scan with data, then EOI."""
    if data[:2] != b"\xff\xd8":
        return None
    pos, size = 2, None
    while True:
        pos = data.find(b"\xff", pos)  # like libjpeg, stray bytes between segments are skipped
        while 0 <= pos < len(data) - 1 and data[pos + 1] == 0xFF:
            pos += 1
        if pos < 0 or pos + 4 > len(data):
            return None
        marker = data[pos + 1]
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        if marker in (0x00, 0xD8, 0xD9):
            return None
        length = int.from_bytes(data[pos + 2:pos + 4], "big")
        end = pos + 2 + length
        if length < 2 or end > len(data):
            return None
        if marker in JPEG_FRAMES:
            if length < 8 or size is not None:
                return None
            height, width = int.from_bytes(data[pos + 5:pos + 7], "big"), int.from_bytes(data[pos + 7:pos + 9], "big")
            components = data[pos + 9]
            if not width or not height or not components or length != 8 + 3 * components:
                return None
            size = width, height
        elif marker == 0xDA:
            if size is None or length < 8 or length != 6 + 2 * data[pos + 4]:
                return None
            return size if data.find(b"\xff\xd9", end) > end else None
        pos = end


def gif_size(data):
    """(width, height) of a complete GIF: a screen with both sides, at least one frame with image data,
    every block whole, then the trailer."""
    if data[:6] not in (b"GIF87a", b"GIF89a") or len(data) < 13:
        return None
    size = int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if not all(size):
        return None
    pos = 13 + (3 << ((data[10] & 7) + 1) if data[10] & 0x80 else 0)
    frames = 0
    while pos < len(data):
        block = data[pos]
        if block == 0x3B:
            return size if frames else None
        if block == 0x21:
            pos += 2
        elif block == 0x2C:
            if pos + 11 > len(data):
                return None
            flags = data[pos + 9]
            if not all(int.from_bytes(data[at:at + 2], "little") for at in (pos + 5, pos + 7)):
                return None
            pos += 10 + (3 << ((flags & 7) + 1) if flags & 0x80 else 0)
            if pos >= len(data) or not 0 < data[pos] < 12:  # LZW minimum code size
                return None
            pos += 1
        else:
            return None
        payload = 0
        while True:
            if pos >= len(data) or pos + 1 + data[pos] > len(data):
                return None
            count = data[pos]
            pos += 1 + count
            payload += count
            if not count:
                break
        if block == 0x2C:
            if not payload:
                return None
            frames += 1
    return None


def webp_size(data):
    """(width, height) of a complete WebP: a RIFF size within the file, whole chunks, a VP8, VP8L or
    VP8X header with both sides and at least one image chunk."""
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    end = 8 + int.from_bytes(data[4:8], "little")
    if end < 20 or end > len(data):
        return None
    pos, size, image = 12, None, False
    while pos + 8 <= end:
        fourcc, length = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        body = pos + 8
        if body + length > end:
            return None
        if fourcc == b"VP8 ":
            # Key frame flag, start code, then 14-bit width and height.
            if length < 10 or data[body] & 1 or data[body + 3:body + 6] != b"\x9d\x01\x2a":
                return None
            frame = tuple(int.from_bytes(data[at:at + 2], "little") & 0x3FFF for at in (body + 6, body + 8))
            if not all(frame):
                return None
        elif fourcc == b"VP8L":
            bits = int.from_bytes(data[body + 1:body + 5], "little")
            if length < 5 or data[body] != 0x2F or bits >> 29:
                return None
            frame = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        elif fourcc == b"VP8X" and size is None and pos == 12:
            if length < 10:
                return None
            size = tuple(int.from_bytes(data[at:at + 3], "little") + 1 for at in (body + 4, body + 7))
            frame = None
        elif fourcc == b"ANMF" and size is not None:
            if length < 24:
                return None
            frame = size
        elif pos == 12:
            return None
        else:
            frame = None
        if frame:
            size, image = size or frame, True
        pos = body + length + (length & 1)
    return size if image else None


IMAGE_SIZE = dict(png=png_size, jpeg=jpeg_size, gif=gif_size, webp=webp_size)


def image_size(path, kind):
    """(width, height) of a complete, well-formed PNG, JPEG, GIF or WebP file, else None. Pure Python, so the
    same check runs on every platform, before sips or any converter is asked."""
    try:
        with open(path, "rb") as stream:
            with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
                return IMAGE_SIZE[kind](data)
    except (OSError, ValueError, IndexError, KeyError):
        return None


def open_uploads(bus, create) -> _platform.DirHandle:
    """Neither the run folder nor its upload folder may be a link."""
    with _platform.open_dir(bus) as parent:
        folder = _platform.open_dir(UPLOAD_DIR, parent, create=create)
    if create:
        try:
            _platform.fchmod_if_supported(folder, 0o700)
        except OSError:
            folder.close()
            raise
    return folder


def upload_usage(folder):
    count = total = 0
    for name in _platform.listdir(folder):
        if UPLOAD_NAME.fullmatch(name):
            try:
                info = _platform.stat_entry(folder, name)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode):
                count, total = count + 1, total + info.st_size
    return count, total


def quota_failure():
    return Failure(413, t("This run has reached its limit of {count} images or {size} MB.",
                          count=UPLOAD_MAX_FILES, size=UPLOAD_MAX_TOTAL // (1024 * 1024)))


def tool_output(command, timeout=60):
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, **_platform.UTF8_SUBPROCESS,
                              timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return done.stdout if done.returncode == 0 else None


def sips_size(path):
    out = tool_output(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path], timeout=15)
    found = dict(re.findall(r"(pixelWidth|pixelHeight):\s*([0-9]+)", out or ""))
    if "pixelWidth" in found and "pixelHeight" in found:
        return int(found["pixelWidth"]), int(found["pixelHeight"])
    return None


def sips_available():
    return sys.platform == "darwin" and shutil.which("sips")


def converted(path, kind):
    """Check a converter's output like an upload: a regular file of the expected format within the size limit
    that is a complete picture, and that sips can read where it exists."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_UPLOAD_BYTES:
            return False
        with open(path, "rb") as stream:
            if image_kind(stream.read(64)) != kind:
                return False
    except OSError:
        return False
    return image_size(path, kind) is not None and (not sips_available() or sips_size(path) is not None)


def damaged():
    return Failure(415, t("The image is damaged or incomplete. Send another image."))


def prepare_image(path, kind):
    """Return (path, kind) of the picture to keep. Every PNG, JPEG, GIF and WebP must be a complete picture
    (and readable by sips on macOS); HEIC becomes JPEG, and on macOS large JPEG and PNG photos shrink to
    UPLOAD_MAX_SIDE. Converter output passes the same check. Anything else is refused with 415 and the
    caller stores nothing."""
    folder = os.path.dirname(path)
    sips = sips_available()
    if kind != "heic" and image_size(path, kind) is None:
        raise damaged()
    if kind == "webp" or (kind != "heic" and not sips):
        return path, kind
    size = sips_size(path) if sips else None
    if kind != "heic" and size is None:
        raise damaged()  # never kept as a "small" picture just because sips could not read its size
    large = bool(size) and max(size) > UPLOAD_MAX_SIDE
    if kind == "gif" or (kind in ("png", "jpeg") and not large):
        return path, kind
    if kind in ("png", "jpeg"):
        out = os.path.join(folder, "scaled" + UPLOAD_SUFFIX[kind])
        command = ["sips", "-Z", str(UPLOAD_MAX_SIDE), path, "--out", out]
        if kind == "jpeg":
            command[1:1] = ["-s", "format", "jpeg", "-s", "formatOptions", "85"]
        if tool_output(command) is None or not converted(out, kind):
            raise Failure(415, t("The image could not be made smaller. Send a smaller image."))
        return out, kind
    out = os.path.join(folder, "converted.jpg")
    commands = []
    if sips:
        commands.append(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "85",
                         *(["-Z", str(UPLOAD_MAX_SIDE)] if large else []), path, "--out", out])
    # Windows convert.exe is a filesystem utility.
    tools = ("magick",) if _platform.IS_WINDOWS else ("magick", "convert")
    for tool in tools:
        binary = _platform.find_exe(tool)
        if binary:
            commands.append([binary, path + "[0]", "-auto-orient", "-resize",
                             f"{UPLOAD_MAX_SIDE}x{UPLOAD_MAX_SIDE}>", "-quality", "85", "jpg:" + out])
    for command in commands:
        if tool_output(command) is not None and converted(out, "jpeg"):
            return out, "jpeg"
    if not commands:
        raise Failure(415, t("HEIC photos cannot be converted on this computer. Send the photo as JPEG or PNG."))
    raise Failure(415, t("The photo could not be converted. Send it as JPEG or PNG."))


def publish_upload(bus, source, kind):
    """Copy the finished picture into the run's upload folder: written under a temporary name, then
    renamed, so a reader never sees half a file. Returns the new name and size."""
    with open_uploads(bus, create=True) as folder:
        with UPLOAD_LOCK:
            count, total = upload_usage(folder)
            size = os.path.getsize(source)
            if count >= UPLOAD_MAX_FILES or total + size > UPLOAD_MAX_TOTAL:
                raise quota_failure()
            while True:
                name = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(4) + UPLOAD_SUFFIX[kind]
                try:
                    _platform.stat_entry(folder, name)
                except FileNotFoundError:
                    break
            temp = "." + name + ".part"
            out = _platform.open_in_dir(folder, temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            try:
                with os.fdopen(out, "wb") as target, open(source, "rb") as stream:
                    shutil.copyfileobj(stream, target, 65536)
                    target.flush()
                    os.fsync(target.fileno())
                _platform.replace_in_dir(folder, temp, name)
            except BaseException:
                try:
                    _platform.unlink_in_dir(folder, temp)
                except OSError:
                    pass
                raise
        return name, size


def upload_paths(bus, names):
    """Absolute paths of uploads that exist as regular files in this run, else a Failure."""
    if (not isinstance(names, list) or len(names) > UPLOAD_MAX_PER_MESSAGE
            or not all(isinstance(n, str) and UPLOAD_NAME.fullmatch(n) for n in names)):
        raise Failure(400, t("Invalid image list. Send at most {count} images per message.",
                             count=UPLOAD_MAX_PER_MESSAGE))
    names = list(dict.fromkeys(names))
    if not names:
        return []
    try:
        with open_uploads(bus, create=False) as folder:
            for name in names:
                os.close(_platform.open_regular(name, dir_handle=folder))
    except OSError:
        raise Failure(404, t("An attached image is no longer available. Remove it and try again.")) from None
    return [os.path.join(str(bus), UPLOAD_DIR, name) for name in names]


def prompt_with_uploads(text, paths):
    lines = "\n".join(f"{UPLOAD_MARKER} {path}" for path in paths)
    if not paths:
        return text
    return text.rstrip() + "\n\n" + lines if text.strip() else lines


def recent_cwds(roots):
    recent = {}
    for root in roots:
        # Include both exported manifests and the native run store.
        manifests = (path for filename in ("manifest.json", runs.MANIFEST)
                     for path in (root / "runs").glob("*/" + filename))
        for path in manifests:
            manifest = read_object(path) or {}
            cwd = manifest.get("cwd")
            if not input_string(cwd) or not os.path.isabs(cwd):
                continue
            try:
                cwd = os.path.realpath(cwd)
                if not os.path.isdir(cwd):
                    continue
                moment = runs.epoch(manifest.get("updated_at")) or runs.epoch(manifest.get("created_at"))
                if moment is None:
                    moment = path.stat().st_mtime
                elif moment > 10**11:
                    moment /= 1000
                if cwd not in recent or recent[cwd][0] < moment:
                    recent[cwd] = (moment, runs.iso(moment))
            except (OSError, ValueError, OverflowError):
                continue
    paths = sorted(recent, key=lambda cwd: (-recent[cwd][0], cwd))[:12]
    return [dict(path=cwd, name=Path(cwd).name or cwd, last_used=recent[cwd][1]) for cwd in paths] or [
        dict(path=str(Path.home()), name=Path.home().name, last_used="")]


def start_sessions(host, roots):
    known = bindings(roots)
    sessions, active = [], ""
    for session in rex_sessions(host):
        sid = session.get("session_id") if isinstance(session, dict) else None
        if not isinstance(sid, str) or not sid:
            continue
        count = session.get("window_count")
        if type(count) is not int or not active:
            try:
                windows = session_windows(host, sid)
                if type(count) is not int:
                    count = len(windows)
                if not active and any(live_state(host, target)[0] for target in window_targets(known, session, windows)):
                    active = sid
            except core.HostError:
                pass  # A session can close between listing and inspection.
        sessions.append(dict(id=sid, label=session.get("label") or sid,
                             window_count=count if type(count) is int else 0))
    return sessions, active or (sessions[0]["id"] if sessions else "")


def start_options(server, with_models=True):
    cfg = config.load()
    available = [kind for kind in agents.RECOMMENDED_CONDUCTORS
                 if cfg.is_enabled(kind) and (agents.find_agent_binary(kind) or _platform.find_exe(kind))]
    preferred = config.default_conductor(cfg)
    default = preferred if preferred in available else next(iter(available), "")
    catalog = {}
    if available and with_models:
        with server.models_lock:
            if time.monotonic() >= server.models_expire:
                server.models = server.model_loader()
                server.models_expire = time.monotonic() + 60
            catalog = server.models
    choices = []
    for kind in available:
        spec = catalog.get(kind, {})
        choices.append(dict(id=kind, label=f"{agents.AGENT_TITLES[kind]} ({kind})",
                            default_model=spec.get("default_model") or "", default_effort=spec.get("default_effort") or "",
                            efforts=spec.get("efforts", []),
                            models=[dict(slug=m["slug"], label=m.get("display_name") or m["slug"],
                                         efforts=m.get("efforts", [])) for m in spec.get("models", [])]))
    sessions, default_sid = start_sessions(server.rex, server.roots)
    recent = recent_cwds(server.roots)
    return dict(default_cwd=recent[0]["path"], default_session_id=default_sid,
                home_dir=str(Path.home()), default_agent=default, agents=choices, sessions=sessions, recent_cwds=recent)


def start_field(body, key, default=""):
    value = body.get(key)
    if value is None or value == "":
        value = default
    if not input_string(value):
        raise Failure(400, t("Invalid start option: {field}.", field=key))
    return value


def start_name(body, key):
    name = start_field(body, key).strip()
    if len(name) > 64 or name.startswith("-"):
        raise Failure(400, t("Invalid start option: {field}.", field=key))
    return name


def start_conductor(server, body):
    options = start_options(server, with_models=False)
    agent = start_field(body, "agent", options["default_agent"])
    if agent not in [item["id"] for item in options["agents"]]:
        raise Failure(400, t("Select an available conductor."))
    directory = start_field(body, "cwd", options["default_cwd"])
    try:
        cwd = Path(directory).expanduser().resolve(strict=True)
        if not directory or not cwd.is_dir():
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise Failure(400, t("Select an existing directory.")) from None
    model = start_field(body, "model")
    if model and (model.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._:/-]+", model)):
        raise Failure(400, t("Invalid start option: {field}.", field="model"))
    try:
        effort = core.normalize_effort(start_field(body, "effort"))
    except core.UsageError:
        raise Failure(400, t("Invalid start option: {field}.", field="effort")) from None
    try:   # the start in the new pane refuses a blocked model as well, but nobody would see its message
        core.require_model_allowed(agent, *core.conductor_settings(agent, model, effort))
    except core.UsageError as exc:
        raise Failure(400, str(exc)) from None
    command = [server.launcher or core.launcher_path(), "--agent", agent]
    if model:
        command.extend(["--model", model])
    if effort:
        command.extend(["--effort", effort])
    sid = start_field(body, "session_id", options["default_session_id"])
    mode = start_field(body, "session_mode", "existing" if sid or options["sessions"] else "new")
    window_name = start_name(body, "window_name")
    session_name = start_name(body, "session_name")
    if mode == "existing":
        if sid not in [s["id"] for s in options["sessions"]]:
            raise Failure(400, t("Select an existing Rex session."))
        args = ["window", "new", "-s", sid, "-c", str(cwd), "--focus=false"]
        if window_name:
            args.append(window_name)
    elif mode == "new":
        args = ["new", "-c", str(cwd)]
        if window_name:
            args.extend(["--window", window_name])
        if session_name:
            args.append(session_name)
    else:
        raise Failure(400, t("Invalid start option: {field}.", field="session_mode"))
    result = server.rex.rex_json(args, command, timeout=5.0)
    try:
        if mode == "new":
            sid = result["session_id"]
            result = result["initial_windows"][0]
        wid, bid = result["window_id"], result["block_ids"][0]
        if not all(isinstance(v, str) and v for v in (sid, wid, bid)):
            raise ValueError
    except (ValueError, KeyError, IndexError, TypeError):
        raise Failure(502, t("Rex returned incomplete start information.")) from None
    deadline = time.monotonic() + server.ready_timeout
    conductor = None
    while True:
        try:
            target = next(targets(server.rex, server.roots, wid), None)
            if target and target.ctx["session_id"] == sid and target.block_id == bid:
                described = describe(server.rex, target, 1)
                if described and described[2]:
                    conductor = described[0]
        except (core.HostError, OSError):
            pass  # Creation succeeded. Discovery can temporarily fail during startup.
        remaining = deadline - time.monotonic()
        if conductor or remaining <= 0:
            break
        time.sleep(min(.25, remaining))
    return dict(ok=True, session_id=sid, window_id=wid, block_id=bid, ready=bool(conductor), conductor=conductor)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, format, *args):
        pass  # request paths and terminal data stay out of server logs

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        path = getattr(self, "path", "").partition("?")[0]
        if path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        elif path in ("/", "/manifest.webmanifest", "/sw.js"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def reply(self, status, data, mime="application/json; charset=utf-8", service_worker=False):
        if not isinstance(data, bytes):
            data = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if service_worker:
            self.send_header("Service-Worker-Allowed", "/")
        self.end_headers()
        self.wfile.write(data)

    def asset(self, name, service_worker=False):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or ".." in name or Path(name).suffix not in MIME:
            raise missing()
        data = regular_bytes(self.server.assets / name, 32 * 1024 * 1024)
        if data is None:
            raise missing()
        self.reply(200, data[1], MIME[Path(name).suffix], service_worker)

    def media(self, target, index, query):
        items = read_gallery(target.bus / protocol.GALLERY_FILE)["items"]
        index = bounded_decimal(index, len(items))
        try:
            wanted = parse_qs(query, keep_blank_values=True, max_num_fields=32).get("v")
        except ValueError:
            raise missing() from None
        item = items[index] if index < len(items) else None
        if wanted is not None:
            # An issued URL names one file version. Removing an earlier item shifts the index, so
            # the version decides: the same file from its new place, or nothing at all.
            if not item or [media_stamp(item["path"])[1]] != wanted:
                found = [entry for entry in items if [media_stamp(entry["path"])[1]] == wanted]
                item = found[0] if len(found) == 1 else None
        if not item:
            raise missing()
        path = Path(item["path"])
        with open_media(path) as stream:
            info = os.fstat(stream.fileno())
            if wanted is not None and [media_version(item["path"], info.st_mtime_ns)[1]] != wanted:
                raise missing()  # replaced between the lookup and the open
            suffix = path.suffix.lower()
            if info.st_size > (512 if suffix in protocol.VIDEOS else 64) * 1024 * 1024:
                raise Failure(413, t("Media file too large."))
            ranges = self.headers.get_all("Range")
            try:
                start, count = byte_range(ranges, info.st_size)
            except Failure as exc:
                self.send_response(exc.status)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes */{info.st_size}")
                self.send_header("Content-Disposition", "inline")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            stream.seek(start)
            self.send_response(206 if ranges else 200)
            self.send_header("Accept-Ranges", "bytes")
            if ranges:
                self.send_header("Content-Range", f"bytes {start}-{start + count - 1}/{info.st_size}")
            self.send_header("Content-Type", MEDIA_MIME[suffix])
            self.send_header("Content-Length", str(count))
            self.send_header("Content-Disposition", "inline")
            self.end_headers()
            try:
                while count:
                    chunk = stream.read(min(count, 65536))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    count -= len(chunk)
            except OSError:
                self.close_connection = True  # Headers already went out; abort this transfer.

    def check_post_guards(self, limit, content_type=None, minimum=0, too_large=None):
        """Shared checks of every POST before any body byte is read. Returns the body length."""
        if self.headers.get_all("X-Requested-With") != ["ah01-web"]:
            raise Failure(403, t("Request header rejected."))
        origins = self.headers.get_all("Origin") or []
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1:
            raise Failure(403, t("Request host rejected."))
        if self.client_address[0] in ("127.0.0.1", "::1"):
            forwarded = self.headers.get_all("X-Forwarded-Host")
            if forwarded and len(forwarded) == 1:
                hosts.append(forwarded[0])
        if origins and (len(origins) != 1 or not same_origin(origins[0], hosts)):
            raise Failure(403, t("Request origin rejected."))
        if content_type and self.headers.get_content_type() != content_type:
            raise Failure(400, t("Expected a JSON object."))
        sizes = self.headers.get_all("Content-Length") or []
        # Any Transfer-Encoding header counts, even an empty one or an empty first of several.
        chunked = self.headers.get_all("Transfer-Encoding") is not None
        if chunked or len(sizes) != 1 or not re.fullmatch(r"[0-9]+", sizes[0]):
            raise Failure(400, t("Invalid body length."))
        length = sizes[0].lstrip("0") or "0"
        if len(length) > len(str(limit)) or int(length) > limit:
            raise Failure(413, too_large or t("Request body too large."))
        if int(length) < minimum:
            raise Failure(400, t("Invalid body length."))
        return int(length)

    def receive_upload(self, host, target, wid, length):
        """Store one picture from the request body in the run's upload folder."""
        foreground, inspected, _, _ = live_state(host, target)
        if not inspected:
            raise core.HostError(t("Could not verify the foreground process."))
        if not foreground:
            raise missing()
        try:
            with open_uploads(target.bus, create=True) as folder:
                count, total = upload_usage(folder)
        except OSError:
            raise Failure(500, t("The image could not be saved.")) from None
        if count >= UPLOAD_MAX_FILES or total + length > UPLOAD_MAX_TOTAL:
            raise quota_failure()
        work = tempfile.mkdtemp(prefix="ah01-upload-")
        self.connection.settimeout(UPLOAD_TIMEOUT)
        try:
            source, kind, remaining = os.path.join(work, "received"), None, length
            with open(source, "xb") as out:
                while remaining:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        raise Failure(400, t("The upload was interrupted. Try again."))
                    if kind is None:
                        kind = image_kind(chunk[:64])
                        if kind is None:
                            raise Failure(415, t("Only images can be sent: PNG, JPEG, GIF, WebP or HEIC."))
                    out.write(chunk)
                    remaining -= len(chunk)
            path, kind = prepare_image(source, kind)
            try:
                name, size = publish_upload(target.bus, path, kind)
            except OSError:
                raise Failure(500, t("The image could not be saved.")) from None
        finally:
            self.connection.settimeout(10)
            shutil.rmtree(work, ignore_errors=True)
        url = "/api/conductors/" + quote(wid, safe="") + "/uploads/" + name
        self.reply(201, dict(ok=True, name=name, url=url, mime=MEDIA_MIME[UPLOAD_SUFFIX[kind]], size=size))

    def serve_upload(self, target, name):
        if not UPLOAD_NAME.fullmatch(name):
            raise missing()
        try:
            with open_uploads(target.bus, create=False) as folder:
                fd = _platform.open_regular(name, dir_handle=folder)
        except OSError:
            raise missing() from None
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if info.st_size > UPLOAD_SERVE_BYTES:
                raise Failure(413, t("Media file too large."))
            self.send_response(200)
            self.send_header("Content-Type", MEDIA_MIME[os.path.splitext(name)[1]])
            self.send_header("Content-Length", str(info.st_size))
            self.send_header("Content-Disposition", "inline")
            self.end_headers()
            count = info.st_size
            try:
                while count:
                    chunk = stream.read(min(count, 65536))
                    if not chunk:
                        self.close_connection = True
                        break
                    self.wfile.write(chunk)
                    count -= len(chunk)
            except OSError:
                self.close_connection = True

    def json_body(self):
        length = self.check_post_guards(BODY_BYTES, "application/json")
        try:
            raw = self.rfile.read(length)
            body = json.loads(raw.decode("utf-8")) if len(raw) == length else None
            if isinstance(body, dict):
                json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
                return body
        except (ValueError, RecursionError):
            pass
        raise Failure(400, t("Expected a JSON object."))

    def route(self, post):
        path, _, query = self.path.partition("?")
        # A loopback listener also checks Host to keep DNS rebinding away from private transcripts.
        if self.server.loopback:
            hosts = self.headers.get_all("Host") or []
            try:
                hostname = urlsplit("//" + hosts[0]).hostname if len(hosts) == 1 else None
            except ValueError:
                hostname = None
            # A proxy can forward its public authority in X-Forwarded-Host while using
            # loopback as its upstream Host. Serve can also preserve its tailnet hostname.
            if hostname not in LOOPBACK and not (hostname and hostname.endswith(".ts.net")):
                raise Failure(403, t("Request host rejected."))
        if not post:
            if path in ("/", "/manifest.webmanifest", "/sw.js"):
                return self.asset("index.html" if path == "/" else path[1:], path == "/sw.js")
            if path.startswith("/assets/"):
                return self.asset(unquote(path[len("/assets/"):]))
            if path == "/api/health":
                return self.reply(200, {"ok": True, "version": __version__})
            if path == "/api/theme":
                return self.reply(200, self.server.theme_loader())
        host, roots = self.server.rex, self.server.roots
        if not post and path == "/api/new-conductor-options":
            return self.reply(200, start_options(self.server))
        if post and path == "/api/conductors":
            return self.reply(201, start_conductor(self.server, self.json_body()))
        if not post and path == "/api/conductors":
            items = []
            for target in targets(host, roots):
                result = describe(host, target, 1)
                if result:
                    items.append(result[0])
            items.sort(key=lambda c: (c["status"] not in ("working", "blocked"),
                                      -(runs.epoch(c["updated_at"]) or 0),
                                      c["session_label"], c["title"], c["id"]))
            return self.reply(200, {"conductors": items, "server_time": runs.iso(time.time())})
        match = re.fullmatch(r"/api/conductors/([^/]+)/(messages|send|uploads|uploads/([^/]+)|gallery|"
                             r"gallery/review|gallery/([0-9]+)/media)", path)
        if not match or post != (match[2] in ("send", "uploads", "gallery/review")):
            raise missing()
        wid = unquote(match[1])
        length = None
        if match[2] == "uploads":
            # Headers first, then the conductor, and only then the picture itself.
            length = self.check_post_guards(MAX_UPLOAD_BYTES, minimum=1, too_large=t(
                "Images can be at most {size} MB.", size=MAX_UPLOAD_BYTES // (1024 * 1024)))
        body = self.json_body() if post and match[2] != "uploads" else None
        target = next(targets(host, roots, wid), None)
        if not target:
            raise missing()
        if match[2] == "uploads":
            return self.receive_upload(host, target, wid, length)
        if match[3] is not None:
            return self.serve_upload(target, match[3])
        if match[2] == "gallery":
            return self.reply(200, gallery_payload(wid, read_gallery(target.bus / protocol.GALLERY_FILE)))
        if match[4] is not None:
            return self.media(target, match[4], query)
        if match[2] == "gallery/review":
            return self.reply(200, review_gallery(host, roots, target, body))
        if match[2] == "send":
            names = body.get("uploads")
            names = [] if names is None else names
            value = body.get("text", "" if names else None)
            if not isinstance(value, str) or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value) or not (
                    value.strip() or (isinstance(names, list) and names)):
                raise Failure(400, t("Expected a JSON object with non-empty text."))
            upload_paths(target.bus, names)  # reject bad names before the lock
            # Serialize against handover and concurrent pastes, through the separate Enter event.
            with runs.locked_run(target.bus) as locked:
                current = next(targets(host, roots, wid), None) if locked else None
                if not current or current.bus != target.bus:
                    raise missing()
                foreground, inspected, _, _ = live_state(host, current)
                if not inspected:
                    raise core.HostError(t("Could not verify the foreground process."))
                if not foreground:
                    raise missing()
                # Paths come from this run's own upload folder, checked again under the run lock.
                host.prompt(current.ctx, current.block_id, prompt_with_uploads(value, upload_paths(current.bus, names)))
            return self.reply(200, {"ok": True, "block_id": current.block_id, "window_id": wid})
        try:
            limit = int(parse_qs(query, max_num_fields=32).get("limit", [80])[0])
        except ValueError:
            limit = 80
        result = describe(host, target, min(500, max(1, limit)))
        if not result:
            raise missing()
        info, messages, verified = result
        source = "transcript"
        if messages is None:
            if not verified:
                raise core.HostError(t("Could not verify the foreground process."))
            source = "capture"
            body = clean_capture("\n".join(host.read(target.ctx, target.block_id, lines=120))).strip()
            messages = []
            if body:
                messages.append(dict(id=hashlib.sha256(body.encode()).hexdigest()[:24], role="assistant",
                                     text=body, timestamp="", model=info["model"], block_id=target.block_id))
        self.reply(200, dict(conductor=info, messages=messages, source=source))

    def finish_rejected_post(self):
        # On Windows, closing with unread data can reset the connection and lose
        # the response. The body may still be in flight after the headers arrived.
        # Send EOF first, then discard a bounded amount until the peer closes.
        try:
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + 0.25
            remaining = 2 * BODY_BYTES
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                self.connection.settimeout(timeout)
                chunk = self.connection.recv(min(remaining, BODY_BYTES))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass

    def dispatch(self, post):
        try:
            self.route(post)
        except Failure as exc:
            if post:
                self.close_connection = True  # a refused body may still be unread
            self.reply(exc.status, {"error": exc.message})
            if post and _platform.IS_WINDOWS:
                self.finish_rejected_post()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except (core.HostError, OSError):
            if post:
                self.close_connection = True
            self.reply(502, {"error": t("Rex request failed.")})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)


def create_server(address, port, roots, host=None, assets=ASSETS, theme_loader=rex_theme, *,
                  model_loader=core.models_report, launcher=None, ready_timeout=5):
    class Server(ThreadingHTTPServer):
        allow_reuse_address = not _platform.IS_WINDOWS
        address_family = socket.AF_INET6 if ":" in address else socket.AF_INET

    server = Server((address, port), Handler)
    server.rex = host if host is not None else RexHost()
    server.rex.autostart = False
    server.loopback = address.lower() in LOOPBACK
    server.roots, server.assets = roots, Path(assets)
    server.theme_loader = theme_loader
    server.model_loader, server.models_lock, server.models_expire = model_loader, threading.Lock(), 0
    server.launcher, server.ready_timeout = launcher, ready_timeout
    return server


def main(argv):
    address, port, extra, i = "127.0.0.1", 8787, [], 0
    while i < len(argv):
        name = argv[i].split("=", 1)[0]
        if argv[i] in ("--help", "-h"):
            print(t("Usage: ah01 --web [--host HOST] [--port PORT] [--state-dir PATH]...\n"
                    "Serve conductor chats on 127.0.0.1:8787 by default. Port 0 selects a free port.\n"
                    "Repeat --state-dir to include additional run storage."))
            return 0
        if name not in ("--host", "--port", "--state-dir"):
            print(t("Unknown option: {name}", name=name), file=sys.stderr)
            return 2
        try:
            value, i = core.option_value(argv, i, name)
        except core.UsageError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if not value or value.startswith("--"):
            print(t("Option {name} expects a value.", name=name), file=sys.stderr)
            return 2
        if name == "--host":
            address = value
        elif name == "--state-dir":
            extra.append(value)
        else:
            try:
                port = int(value)
            except ValueError:
                port = -1
            if not 0 <= port <= 65535:
                print(t("Port must be between 0 and 65535."), file=sys.stderr)
                return 2
    if address.lower() not in LOOPBACK:
        print(t("Warning: this server has no authentication. Use 127.0.0.1 with a tunnel or VPN "
                "(for example, tailscale serve)."), file=sys.stderr, flush=True)
    try:
        server = create_server(address, port, state_roots(extra))
    except OSError as exc:
        print(t("Could not start the web server: {error}", error=exc), file=sys.stderr)
        return 1
    with server:
        pretty = "[" + address + "]" if ":" in address else address
        url = f"http://{pretty}:{server.server_port}/"

        def stop(signum, frame):
            raise KeyboardInterrupt

        previous = signal.signal(signal.SIGTERM, stop)
        interrupt = signal.signal(signal.SIGINT, stop)
        try:
            print(t("Conductor chat at {url} (Ctrl+C to stop).", url=url), flush=True)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            signal.signal(signal.SIGTERM, previous)
            signal.signal(signal.SIGINT, interrupt)
    return 0
