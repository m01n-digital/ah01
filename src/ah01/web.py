"""Local HTTP interface for the active conductors in a running Rex server."""
import hashlib
import json
import os
import plistlib
import re
import shutil
import signal
import socket
import stat
import sys
import time
import threading
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit
from xml.parsers.expat import ExpatError

from . import __version__, agents, config, core, gallery, protocol, runs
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
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; "
       "connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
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
        with open(path, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None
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
    agent = next((core.AGENT_MAP[name] for field in ("name", "invoked_path", "argv0")
                  if (name := os.path.basename(foreground.get(field) or "").lower()) in core.AGENT_MAP), None)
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
    preview = dict(role=last["role"], text=shown[:240], timestamp=last["timestamp"]) if last else None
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
    # Gallery registration stores canonical absolute paths. Pin every parent while
    # descending so neither a directory swap nor a leaf symlink can redirect the read.
    parts = path.parts
    if not path.is_absolute() or ".." in parts or path.suffix.lower() not in protocol.IMAGES | protocol.VIDEOS:
        raise missing()
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        parent = os.open(parts[0], flags | os.O_DIRECTORY)
        try:
            for part in parts[1:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=parent)
                os.close(parent)
                parent = child
            fd = os.open(parts[-1], flags, dir_fd=parent)
        finally:
            os.close(parent)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise missing()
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
                 if cfg.is_enabled(kind) and (agents.find_agent_binary(kind) or shutil.which(kind))]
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

    def json_body(self):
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
        if self.headers.get_content_type() != "application/json":
            raise Failure(400, t("Expected a JSON object."))
        sizes = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") or len(sizes) != 1 or not re.fullmatch(r"[0-9]+", sizes[0]):
            raise Failure(400, t("Invalid body length."))
        length = sizes[0].lstrip("0") or "0"
        if len(length) > len(str(BODY_BYTES)) or int(length) > BODY_BYTES:
            raise Failure(413, t("Request body too large."))
        try:
            raw = self.rfile.read(int(length))
            body = json.loads(raw.decode("utf-8")) if len(raw) == int(length) else None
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
        match = re.fullmatch(r"/api/conductors/([^/]+)/(messages|send|gallery|gallery/review|gallery/([0-9]+)/media)", path)
        if not match or post != (match[2] in ("send", "gallery/review")):
            raise missing()
        wid = unquote(match[1])
        body = self.json_body() if post else None
        target = next(targets(host, roots, wid), None)
        if not target:
            raise missing()
        if match[2] == "gallery":
            return self.reply(200, gallery_payload(wid, read_gallery(target.bus / protocol.GALLERY_FILE)))
        if match[3] is not None:
            return self.media(target, match[3], query)
        if match[2] == "gallery/review":
            return self.reply(200, review_gallery(host, roots, target, body))
        if match[2] == "send":
            value = body.get("text")
            if not isinstance(value, str) or not value.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value):
                raise Failure(400, t("Expected a JSON object with non-empty text."))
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
                host.prompt(current.ctx, current.block_id, value)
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

    def dispatch(self, post):
        try:
            self.route(post)
        except Failure as exc:
            self.reply(exc.status, {"error": exc.message})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except (core.HostError, OSError):
            self.reply(502, {"error": t("Rex request failed.")})

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)


def create_server(address, port, roots, host=None, assets=ASSETS, theme_loader=rex_theme, *,
                  model_loader=core.models_report, launcher=None, ready_timeout=5):
    class Server(ThreadingHTTPServer):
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
